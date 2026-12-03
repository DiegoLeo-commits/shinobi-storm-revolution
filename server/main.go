package main

import (
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"log"
	"math"
	"net/http"
	"os"
	"os/signal"
	"sort"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/gorilla/websocket"
)

const (
	writeWait      = 10 * time.Second
	pongWait       = 60 * time.Second
	pingPeriod     = 25 * time.Second
	maxMessageSize = 32 * 1024

	maxChatRunes       = 500
	maxPlayerNameRunes = 40
	maxRoomNameRunes   = 60
	maxRoomPlayers     = 16
	maxMapNameRunes    = 40
	maxAnimRunes       = 24

	// Player state is best-effort: clients send it every frame, the server
	// keeps only one sample per stateInterval to cap fan-out traffic.
	stateInterval = 40 * time.Millisecond
	coordLimit    = 100.0 // meters from the room origin
	animIdle      = "idle"
	defaultMap    = "hd2d_forest"
	defaultCamera = "2.5d"

	roomCodeAlphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
	roomCodeLength   = 5
	idAlphabet       = "abcdefghijklmnopqrstuvwxyz0123456789"
	idLength         = 10
)

type clientMsg struct {
	Type       string                 `json:"type"`
	Room       string                 `json:"room,omitempty"`
	Name       string                 `json:"name,omitempty"`
	Player     string                 `json:"player,omitempty"`
	Character  string                 `json:"character,omitempty"`
	Message    string                 `json:"message,omitempty"`
	Track      map[string]interface{} `json:"track,omitempty"`
	Map        string                 `json:"map,omitempty"`
	CameraMode string                 `json:"camera_mode,omitempty"`
	X          float64                `json:"x,omitempty"`
	Y          float64                `json:"y,omitempty"`
	Facing     float64                `json:"facing,omitempty"`
	Anim       string                 `json:"anim,omitempty"`
}

// player is one live WebSocket connection. Only the writeLoop goroutine writes
// to conn; every other goroutine enqueues on send instead.
type player struct {
	ID        string
	conn      *websocket.Conn
	send      chan []byte
	done      chan struct{}
	closeOnce sync.Once
	lastState time.Time // only touched by the connection's read loop
}

// member is the immutable room-facing profile for a player. Keeping it out of
// player means broadcasts never race with profile updates.
type member struct {
	ID        string
	Name      string
	Character string
}

// playerState is one quantized sample of a player's presence in the room map.
// Guarded by room.mu.
type playerState struct {
	X      float64
	Y      float64
	Facing float64
	Anim   string
}

type room struct {
	Code       string
	Name       string
	Host       string
	Map        string
	CameraMode string
	Players    map[string]*member
	States     map[string]playerState
	Track      map[string]interface{}
	mu         sync.RWMutex
}

type hub struct {
	mu      sync.RWMutex
	rooms   map[string]*room
	players map[string]*player
}

var upgrader = websocket.Upgrader{
	HandshakeTimeout: 10 * time.Second,
	// The Godot client is native and usually sends no Origin header.
	CheckOrigin: func(r *http.Request) bool { return true },
}

func main() {
	h := newHub()
	port := os.Getenv("PORT")
	if port == "" {
		port = "8080"
	}

	srv := &http.Server{
		Addr:              ":" + port,
		Handler:           h.routes(),
		ReadHeaderTimeout: 5 * time.Second,
		IdleTimeout:       60 * time.Second,
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	go func() {
		<-ctx.Done()
		log.Printf("EGO UNIVERSE room server shutting down")
		shutdownCtx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		_ = srv.Shutdown(shutdownCtx)
		h.closeAll()
	}()

	log.Printf("EGO UNIVERSE room server listening on :%s", port)
	if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
		log.Fatal(err)
	}
}

func newHub() *hub {
	return &hub{
		rooms:   map[string]*room{},
		players: map[string]*player{},
	}
}

func (h *hub) routes() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("/healthz", h.health)
	mux.HandleFunc("/ws", h.websocket)
	return mux
}

func (h *hub) health(w http.ResponseWriter, r *http.Request) {
	h.mu.RLock()
	rooms := len(h.rooms)
	players := len(h.players)
	h.mu.RUnlock()

	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(map[string]interface{}{
		"ok":      true,
		"service": "ego-universe-rooms",
		"rooms":   rooms,
		"players": players,
	})
}

func (h *hub) websocket(w http.ResponseWriter, r *http.Request) {
	conn, err := upgrader.Upgrade(w, r, nil)
	if err != nil {
		return
	}

	p := h.addPlayer(conn)
	go p.writeLoop()
	defer h.disconnect(p)

	p.sendJSON(map[string]interface{}{"type": "welcome", "player_id": p.ID})

	conn.SetReadLimit(maxMessageSize)
	_ = conn.SetReadDeadline(time.Now().Add(pongWait))
	conn.SetPongHandler(func(string) error {
		return conn.SetReadDeadline(time.Now().Add(pongWait))
	})

	for {
		_, raw, err := conn.ReadMessage()
		if err != nil {
			return
		}
		_ = conn.SetReadDeadline(time.Now().Add(pongWait))

		var msg clientMsg
		if err := json.Unmarshal(raw, &msg); err != nil {
			p.sendError("Mensaje inválido")
			continue
		}
		if !h.handle(p, msg) {
			// WriteControl is safe to call alongside the writer goroutine.
			_ = conn.WriteControl(
				websocket.CloseMessage,
				websocket.FormatCloseMessage(websocket.CloseNormalClosure, ""),
				time.Now().Add(writeWait),
			)
			return
		}
	}
}

func (h *hub) addPlayer(conn *websocket.Conn) *player {
	p := &player{
		conn: conn,
		send: make(chan []byte, 64),
		done: make(chan struct{}),
	}

	h.mu.Lock()
	for {
		p.ID = randomString(idLength, idAlphabet)
		if _, exists := h.players[p.ID]; !exists {
			break
		}
	}
	h.players[p.ID] = p
	h.mu.Unlock()
	return p
}

// handle returns false when the connection should be closed after this message.
func (h *hub) handle(p *player, msg clientMsg) bool {
	switch msg.Type {
	case "create_room":
		h.createRoom(p, msg)
	case "join_room":
		h.joinRoom(p, msg)
	case "map":
		h.setMap(p, msg)
	case "camera_mode":
		h.setCameraMode(p, msg)
	case "track":
		h.setTrack(p, msg)
	case "state":
		h.setState(p, msg)
	case "chat":
		h.chat(p, msg)
	case "leave":
		return false
	case "":
		p.sendError("Falta el tipo de mensaje")
	default:
		p.sendError("Tipo de mensaje desconocido")
	}
	return true
}

func (h *hub) createRoom(p *player, msg clientMsg) {
	name := limitText(msg.Name, maxRoomNameRunes)
	if name == "" {
		name = "Sala EGO"
	}
	profile := newMember(p.ID, msg)

	h.mu.Lock()
	old := h.detachLocked(p.ID)
	code := h.newCodeLocked()
	r := &room{
		Code:       code,
		Name:       name,
		Host:       p.ID,
		Map:        sanitizeMapID(msg.Map),
		CameraMode: sanitizeCameraMode(msg.CameraMode),
		Players:    map[string]*member{p.ID: profile},
		States:     map[string]playerState{p.ID: {Anim: animIdle}},
	}
	h.rooms[code] = r
	h.mu.Unlock()

	if old != nil {
		h.broadcastRoom(old)
	}
	h.broadcastRoom(r)
	log.Printf("room created %s by %s", code, p.ID)
}

func (h *hub) joinRoom(p *player, msg clientMsg) {
	code := strings.ToUpper(strings.TrimSpace(msg.Room))
	if code == "" {
		p.sendError("Falta el código de sala")
		return
	}
	profile := newMember(p.ID, msg)

	h.mu.Lock()
	r := h.rooms[code]
	if r == nil {
		h.mu.Unlock()
		p.sendError("La sala no existe")
		return
	}

	r.mu.RLock()
	_, alreadyMember := r.Players[p.ID]
	full := len(r.Players) >= maxRoomPlayers
	r.mu.RUnlock()

	if alreadyMember {
		r.mu.Lock()
		r.Players[p.ID] = profile
		if _, ok := r.States[p.ID]; !ok {
			r.States[p.ID] = playerState{Anim: animIdle}
		}
		r.mu.Unlock()
		h.mu.Unlock()
		h.broadcastRoom(r)
		log.Printf("room join %s by %s (refresh)", code, p.ID)
		return
	}
	if full {
		h.mu.Unlock()
		p.sendError("La sala está llena")
		return
	}

	// A client belongs to at most one room, so leave the previous one before
	// joining the new one. Holding h.mu keeps r (and the old room) stable.
	old := h.detachLocked(p.ID)
	r.mu.Lock()
	r.Players[p.ID] = profile
	if r.States == nil {
		r.States = map[string]playerState{}
	}
	if _, ok := r.States[p.ID]; !ok {
		r.States[p.ID] = playerState{Anim: animIdle}
	}
	if r.Host == "" {
		r.Host = p.ID
	}
	r.mu.Unlock()
	h.mu.Unlock()

	if old != nil && old != r {
		h.broadcastRoom(old)
	}
	h.broadcastRoom(r)
	log.Printf("room join %s by %s", code, p.ID)
}

// setTrack accepts a track choice from any room member. Audio is never
// uploaded: the server only stores and fans out the metadata so every client
// can play the same local song.
func (h *hub) setTrack(p *player, msg clientMsg) {
	h.mu.RLock()
	r := h.roomForPlayerLocked(p.ID)
	if r != nil {
		r.mu.Lock()
		// Timestamp the authoritative track state on the server. Clients use
		// it only for drift diagnostics; playback remains local.
		track := make(map[string]interface{}, len(msg.Track)+1)
		for k, v := range msg.Track {
			track[k] = v
		}
		// Periodic local-mix sync must never overwrite a room that is playing a
		// YouTube track. Explicit local picks arrive without sync=true.
		if sync, _ := track["sync"].(bool); sync {
			if currentSource, _ := r.Track["source"].(string); currentSource == "youtube" {
				r.mu.Unlock()
				h.mu.RUnlock()
				return
			}
		}
		delete(track, "sync")
		track["server_ms"] = time.Now().UnixMilli()
		r.Track = track
		r.mu.Unlock()
	}
	h.mu.RUnlock()

	if r == nil {
		p.sendError("No estás en una sala")
		return
	}
	h.broadcastRoom(r)
}

// setMap changes the room backdrop. The host owns the stage, so guests get an
// error and the stored map stays untouched. The slug is sanitized exactly as
// it is on room creation.
func (h *hub) setMap(p *player, msg clientMsg) {
	mapID := sanitizeMapID(msg.Map)

	h.mu.RLock()
	r := h.roomForPlayerLocked(p.ID)
	isHost := false
	if r != nil {
		r.mu.Lock()
		isHost = r.Host == p.ID
		if isHost {
			r.Map = mapID
		}
		r.mu.Unlock()
	}
	h.mu.RUnlock()

	switch {
	case r == nil:
		p.sendError("No estás en una sala")
	case !isHost:
		p.sendError("Solo el host elige el mapa")
	default:
		h.broadcastRoom(r)
	}
}

// setCameraMode changes the room camera preset. The host owns the room view;
// guests receive the new room snapshot. Mode ids are a small fixed set.
func (h *hub) setCameraMode(p *player, msg clientMsg) {
	mode := sanitizeCameraMode(msg.CameraMode)

	h.mu.RLock()
	r := h.roomForPlayerLocked(p.ID)
	isHost := false
	if r != nil {
		r.mu.Lock()
		isHost = r.Host == p.ID
		if isHost {
			r.CameraMode = mode
		}
		r.mu.Unlock()
	}
	h.mu.RUnlock()

	switch {
	case r == nil:
		p.sendError("No estás en una sala")
	case !isHost:
		p.sendError("Solo el host elige la cámara")
	default:
		h.broadcastRoom(r)
	}
}

// setState stores and rebroadcasts a throttled, quantized movement sample.
// Clients send this every frame; dropping excess samples keeps the fan-out
// bounded without losing the newest pose for long.
func (h *hub) setState(p *player, msg clientMsg) {
	now := time.Now()
	if !p.lastState.IsZero() && now.Sub(p.lastState) < stateInterval {
		return
	}

	x, y, facing := quantizeState(msg.X, msg.Y, msg.Facing)
	anim := normalizeAnim(msg.Anim)

	h.mu.RLock()
	r := h.roomForPlayerLocked(p.ID)
	if r == nil {
		h.mu.RUnlock()
		p.sendError("No estás en una sala")
		return
	}
	r.mu.Lock()
	r.States[p.ID] = playerState{X: x, Y: y, Facing: facing, Anim: anim}
	r.mu.Unlock()
	h.mu.RUnlock()

	p.lastState = now
	h.broadcast(r, map[string]interface{}{
		"type":      "state",
		"player_id": p.ID,
		"x":         x,
		"y":         y,
		"facing":    facing,
		"anim":      anim,
	})
}

func (h *hub) chat(p *player, msg clientMsg) {
	text := limitText(msg.Message, maxChatRunes)
	if text == "" {
		return
	}

	h.mu.RLock()
	r := h.roomForPlayerLocked(p.ID)
	h.mu.RUnlock()
	if r == nil {
		p.sendError("No estás en una sala")
		return
	}
	h.broadcast(r, map[string]interface{}{"type": "chat", "player_id": p.ID, "message": text})
}

func (h *hub) disconnect(p *player) {
	var changed []*room

	h.mu.Lock()
	if _, exists := h.players[p.ID]; !exists {
		h.mu.Unlock()
		p.close()
		return
	}
	delete(h.players, p.ID)

	for code, r := range h.rooms {
		r.mu.Lock()
		if _, exists := r.Players[p.ID]; !exists {
			r.mu.Unlock()
			continue
		}
		delete(r.Players, p.ID)
		delete(r.States, p.ID)
		if len(r.Players) == 0 {
			delete(h.rooms, code)
		} else {
			if r.Host == p.ID {
				r.Host = firstPlayerIDLocked(r.Players)
			}
			changed = append(changed, r)
		}
		r.mu.Unlock()
	}
	h.mu.Unlock()

	p.close()
	for _, r := range changed {
		h.broadcastRoom(r)
	}
	log.Printf("player disconnected %s", p.ID)
}

func (h *hub) closeAll() {
	h.mu.RLock()
	players := make([]*player, 0, len(h.players))
	for _, p := range h.players {
		players = append(players, p)
	}
	h.mu.RUnlock()

	for _, p := range players {
		_ = p.conn.WriteControl(
			websocket.CloseMessage,
			websocket.FormatCloseMessage(websocket.CloseGoingAway, "server shutting down"),
			time.Now().Add(writeWait),
		)
		p.close()
	}
}

// detachLocked removes id from its current room. h.mu must be held for writing.
// Returns the room to rebroadcast, or nil if no room remains.
func (h *hub) detachLocked(id string) *room {
	for code, r := range h.rooms {
		r.mu.Lock()
		if _, exists := r.Players[id]; !exists {
			r.mu.Unlock()
			continue
		}
		delete(r.Players, id)
		delete(r.States, id)
		if len(r.Players) == 0 {
			delete(h.rooms, code)
			r.mu.Unlock()
			return nil
		}
		if r.Host == id {
			r.Host = firstPlayerIDLocked(r.Players)
		}
		r.mu.Unlock()
		return r
	}
	return nil
}

// roomForPlayerLocked returns the room containing id. h.mu must be held (read
// or write). The returned room can be removed concurrently after the lock is
// released; broadcasts then simply reach no recipients.
func (h *hub) roomForPlayerLocked(id string) *room {
	for _, r := range h.rooms {
		r.mu.RLock()
		_, exists := r.Players[id]
		r.mu.RUnlock()
		if exists {
			return r
		}
	}
	return nil
}

func (h *hub) broadcastRoom(r *room) {
	r.mu.RLock()
	players := make([]map[string]interface{}, 0, len(r.Players))
	for _, m := range r.Players {
		state := r.States[m.ID]
		if state.Anim == "" {
			state.Anim = animIdle
		}
		players = append(players, map[string]interface{}{
			"id":        m.ID,
			"name":      m.Name,
			"character": m.Character,
			"x":         state.X,
			"y":         state.Y,
			"facing":    state.Facing,
			"anim":      state.Anim,
		})
	}
	sort.Slice(players, func(i, j int) bool {
		return players[i]["id"].(string) < players[j]["id"].(string)
	})
	roomPayload := map[string]interface{}{
		"code":        r.Code,
		"name":        r.Name,
		"host":        r.Host,
		"map":         r.Map,
		"camera_mode": r.CameraMode,
		"players":     players,
		"track":       r.Track,
	}
	r.mu.RUnlock()

	h.broadcast(r, map[string]interface{}{"type": "room", "room": roomPayload})
}

func (h *hub) broadcast(r *room, msg map[string]interface{}) {
	payload, err := json.Marshal(msg)
	if err != nil {
		log.Printf("marshal broadcast: %v", err)
		return
	}

	h.mu.RLock()
	r.mu.RLock()
	recipients := make([]*player, 0, len(r.Players))
	for id := range r.Players {
		if p := h.players[id]; p != nil {
			recipients = append(recipients, p)
		}
	}
	r.mu.RUnlock()
	h.mu.RUnlock()

	for _, p := range recipients {
		p.enqueue(payload)
	}
}

func (p *player) enqueue(payload []byte) {
	select {
	case <-p.done:
		return
	default:
	}

	select {
	case p.send <- payload:
	default:
		// A client that cannot keep up must not stall its whole room.
		log.Printf("player %s send queue full, disconnecting", p.ID)
		p.close()
	}
}

func (p *player) sendJSON(value map[string]interface{}) {
	payload, err := json.Marshal(value)
	if err != nil {
		log.Printf("marshal message for %s: %v", p.ID, err)
		return
	}
	p.enqueue(payload)
}

func (p *player) sendError(message string) {
	p.sendJSON(map[string]interface{}{"type": "error", "message": message})
}

func (p *player) writeLoop() {
	ticker := time.NewTicker(pingPeriod)
	defer ticker.Stop()
	defer p.close()

	for {
		select {
		case payload := <-p.send:
			if err := writeMessage(p.conn, websocket.TextMessage, payload); err != nil {
				return
			}
		case <-ticker.C:
			if err := writeMessage(p.conn, websocket.PingMessage, nil); err != nil {
				return
			}
		case <-p.done:
			return
		}
	}
}

func (p *player) close() {
	p.closeOnce.Do(func() {
		close(p.done)
		_ = p.conn.Close()
	})
}

func writeMessage(conn *websocket.Conn, messageType int, payload []byte) error {
	_ = conn.SetWriteDeadline(time.Now().Add(writeWait))
	return conn.WriteMessage(messageType, payload)
}

func newMember(id string, msg clientMsg) *member {
	name := limitText(msg.Player, maxPlayerNameRunes)
	if name == "" {
		name = "Jugador"
	}
	character := limitText(msg.Character, maxPlayerNameRunes)
	if character == "" {
		character = "2nrx"
	}
	return &member{ID: id, Name: name, Character: character}
}

func (h *hub) newCodeLocked() string {
	for {
		code := randomString(roomCodeLength, roomCodeAlphabet)
		if _, exists := h.rooms[code]; !exists {
			return code
		}
	}
}

func firstPlayerIDLocked(players map[string]*member) string {
	ids := make([]string, 0, len(players))
	for id := range players {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	return ids[0]
}

func limitText(value string, maxRunes int) string {
	runes := []rune(strings.TrimSpace(value))
	if len(runes) > maxRunes {
		runes = runes[:maxRunes]
	}
	return string(runes)
}

// sanitizeCameraMode accepts only the three room camera presets.
func sanitizeCameraMode(value string) string {
	switch strings.ToLower(strings.TrimSpace(value)) {
	case "aerial", "2d", "2.5d":
		return strings.ToLower(strings.TrimSpace(value))
	default:
		return defaultCamera
	}
}

// sanitizeMapID keeps map ids to the simple slugs the client resolves under
// assets/maps/open/. Unknown ids are still allowed so new illustrated maps
// need no server deploy; the client falls back to its default background.
func sanitizeMapID(value string) string {
	var b strings.Builder
	for _, r := range strings.ToLower(strings.TrimSpace(value)) {
		if (r >= 'a' && r <= 'z') || (r >= '0' && r <= '9') || r == '_' {
			b.WriteRune(r)
		}
	}
	id := limitText(b.String(), maxMapNameRunes)
	if id == "" {
		return defaultMap
	}
	return id
}

// normalizeAnim accepts the fixed locomotion states plus an "emote:<name>"
// suffix. Anything else becomes idle so remote clients never receive arbitrary text.
func normalizeAnim(value string) string {
	value = strings.ToLower(strings.TrimSpace(value))
	switch value {
	case "idle", "walk", "run":
		return value
	}
	if strings.HasPrefix(value, "emote:") {
		var b strings.Builder
		for _, r := range value[len("emote:"):] {
			if (r >= 'a' && r <= 'z') || (r >= '0' && r <= '9') || r == '_' {
				b.WriteRune(r)
			}
		}
		name := limitText(b.String(), maxAnimRunes)
		if name != "" {
			return "emote:" + name
		}
	}
	return animIdle
}

func quantizeState(x, y, facing float64) (float64, float64, float64) {
	return quantizeCoord(x), quantizeCoord(y), quantizeFacing(facing)
}

func quantizeCoord(value float64) float64 {
	if math.IsNaN(value) || math.IsInf(value, 0) {
		return 0
	}
	if value > coordLimit {
		value = coordLimit
	} else if value < -coordLimit {
		value = -coordLimit
	}
	return math.Round(value*100) / 100
}

func quantizeFacing(value float64) float64 {
	if math.IsNaN(value) || math.IsInf(value, 0) {
		return 0
	}
	value = math.Mod(value, 2*math.Pi)
	if value > math.Pi {
		value -= 2 * math.Pi
	} else if value < -math.Pi {
		value += 2 * math.Pi
	}
	return math.Round(value*1000) / 1000
}

func randomString(length int, alphabet string) string {
	out := make([]byte, length)
	// Reject bytes that would bias the modulo when len(alphabet) does not
	// divide 256 evenly.
	limit := 256 - (256 % len(alphabet))
	buf := make([]byte, 32)
	for i := 0; i < length; {
		if _, err := rand.Read(buf); err != nil {
			panic("crypto/rand unavailable: " + err.Error())
		}
		for _, b := range buf {
			if int(b) < limit {
				out[i] = alphabet[int(b)%len(alphabet)]
				i++
				if i == length {
					break
				}
			}
		}
	}
	return string(out)
}
