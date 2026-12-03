package main

import (
	"encoding/json"
	"math"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

type testClient struct {
	t    *testing.T
	conn *websocket.Conn
	id   string
}

func newTestServer(t *testing.T) (*hub, *httptest.Server) {
	t.Helper()
	h := newHub()
	srv := httptest.NewServer(h.routes())
	t.Cleanup(func() {
		h.closeAll()
		srv.Close()
	})
	return h, srv
}

func dial(t *testing.T, srv *httptest.Server) *testClient {
	t.Helper()
	url := "ws" + strings.TrimPrefix(srv.URL, "http") + "/ws"
	conn, resp, err := websocket.DefaultDialer.Dial(url, nil)
	if err != nil {
		t.Fatalf("dial %s: %v", url, err)
	}
	if resp != nil && resp.Body != nil {
		_ = resp.Body.Close()
	}
	t.Cleanup(func() { _ = conn.Close() })

	c := &testClient{t: t, conn: conn}
	welcome := c.readType("welcome")
	c.id, _ = welcome["player_id"].(string)
	if c.id == "" {
		t.Fatal("welcome did not include player_id")
	}
	return c
}

func (c *testClient) send(value map[string]interface{}) {
	c.t.Helper()
	payload, err := json.Marshal(value)
	if err != nil {
		c.t.Fatalf("marshal: %v", err)
	}
	c.sendRaw(string(payload))
}

func (c *testClient) sendRaw(payload string) {
	c.t.Helper()
	if err := c.conn.WriteMessage(websocket.TextMessage, []byte(payload)); err != nil {
		c.t.Fatalf("write: %v", err)
	}
}

func (c *testClient) readType(want string) map[string]interface{} {
	c.t.Helper()
	_ = c.conn.SetReadDeadline(time.Now().Add(2 * time.Second))
	for {
		_, raw, err := c.conn.ReadMessage()
		if err != nil {
			c.t.Fatalf("waiting for %q (player %s): %v", want, c.id, err)
		}
		var msg map[string]interface{}
		if err := json.Unmarshal(raw, &msg); err != nil {
			c.t.Fatalf("server sent invalid JSON %q: %v", raw, err)
		}
		if msg["type"] == want {
			return msg
		}
	}
}

func roomPayload(t *testing.T, msg map[string]interface{}) map[string]interface{} {
	t.Helper()
	room, ok := msg["room"].(map[string]interface{})
	if !ok {
		t.Fatalf("message has no room object: %#v", msg)
	}
	return room
}

func playersOf(t *testing.T, room map[string]interface{}) []interface{} {
	t.Helper()
	players, ok := room["players"].([]interface{})
	if !ok {
		t.Fatalf("room has no players array: %#v", room)
	}
	return players
}

func roomForPlayer(t *testing.T, h *hub, id string) *room {
	t.Helper()
	h.mu.RLock()
	defer h.mu.RUnlock()
	r := h.roomForPlayerLocked(id)
	if r == nil {
		t.Fatalf("player %s is not in a room", id)
	}
	return r
}

func hubCounts(h *hub) (rooms, players int) {
	h.mu.RLock()
	defer h.mu.RUnlock()
	return len(h.rooms), len(h.players)
}

func waitFor(t *testing.T, label string, condition func() bool) {
	t.Helper()
	deadline := time.Now().Add(2 * time.Second)
	for time.Now().Before(deadline) {
		if condition() {
			return
		}
		time.Sleep(10 * time.Millisecond)
	}
	t.Fatalf("timed out waiting for %s", label)
}

func TestHealthz(t *testing.T) {
	_, srv := newTestServer(t)

	resp, err := http.Get(srv.URL + "/healthz")
	if err != nil {
		t.Fatalf("GET /healthz: %v", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("health status = %d, want 200", resp.StatusCode)
	}

	var body map[string]interface{}
	if err := json.NewDecoder(resp.Body).Decode(&body); err != nil {
		t.Fatalf("decode health body: %v", err)
	}
	if body["ok"] != true || body["service"] != "ego-universe-rooms" {
		t.Fatalf("unexpected health body: %#v", body)
	}
}

func TestCreateJoinTrackChatLeave(t *testing.T) {
	_, srv := newTestServer(t)

	host := dial(t, srv)
	host.send(map[string]interface{}{
		"type": "create_room", "name": "Equipo 7", "player": "Diego", "character": "2nrx",
	})
	hostRoom := roomPayload(t, host.readType("room"))
	code, _ := hostRoom["code"].(string)
	if len(code) != roomCodeLength {
		t.Fatalf("room code = %q, want %d characters", code, roomCodeLength)
	}
	if hostRoom["host"] != host.id {
		t.Fatalf("host = %v, want %s", hostRoom["host"], host.id)
	}
	if got := len(playersOf(t, hostRoom)); got != 1 {
		t.Fatalf("players after create = %d, want 1", got)
	}

	guest := dial(t, srv)
	guest.send(map[string]interface{}{
		"type": "join_room", "room": strings.ToLower(code), "player": "Naruto", "character": "2nrx",
	})
	guestRoom := roomPayload(t, guest.readType("room"))
	hostRoom = roomPayload(t, host.readType("room"))
	if got := len(playersOf(t, guestRoom)); got != 2 {
		t.Fatalf("guest sees %d players, want 2", got)
	}
	if got := len(playersOf(t, hostRoom)); got != 2 {
		t.Fatalf("host sees %d players, want 2", got)
	}

	// Any member can change the track; the server broadcasts the new room to
	// every member so they all play the same local song.
	guest.send(map[string]interface{}{"type": "track", "track": map[string]interface{}{"title": "Haruka Kanata"}})
	guestTrack := roomPayload(t, guest.readType("room"))
	hostTrack := roomPayload(t, host.readType("room"))
	for name, payload := range map[string]map[string]interface{}{"host": hostTrack, "guest": guestTrack} {
		track, _ := payload["track"].(map[string]interface{})
		if track["title"] != "Haruka Kanata" {
			t.Fatalf("%s track after guest change = %#v", name, track)
		}
		if _, ok := track["server_ms"]; !ok {
			t.Fatalf("%s track has no server timestamp: %#v", name, track)
		}
	}

	// The host can also change it.
	host.send(map[string]interface{}{"type": "track", "track": map[string]interface{}{"title": "Silhouette"}})
	hostTrack = roomPayload(t, host.readType("room"))
	guestTrack = roomPayload(t, guest.readType("room"))
	for name, payload := range map[string]map[string]interface{}{"host": hostTrack, "guest": guestTrack} {
		track, _ := payload["track"].(map[string]interface{})
		if track["title"] != "Silhouette" {
			t.Fatalf("%s track after host change = %#v", name, track)
		}
	}

	// Chat goes to every member.
	guest.send(map[string]interface{}{"type": "chat", "message": "  hola  "})
	for name, client := range map[string]*testClient{"host": host, "guest": guest} {
		chat := client.readType("chat")
		if chat["message"] != "hola" {
			t.Fatalf("%s chat message = %#v", name, chat["message"])
		}
		if chat["player_id"] != guest.id {
			t.Fatalf("%s chat sender = %#v, want %s", name, chat["player_id"], guest.id)
		}
	}

	// Leaving removes the player and rebroadcasts the room.
	guest.send(map[string]interface{}{"type": "leave"})
	remaining := roomPayload(t, host.readType("room"))
	if got := len(playersOf(t, remaining)); got != 1 {
		t.Fatalf("players after leave = %d, want 1", got)
	}
	if remaining["host"] != host.id {
		t.Fatalf("host after guest leave = %v, want %s", remaining["host"], host.id)
	}
}

func TestYoutubeTrackSurvivesPeriodicLocalSync(t *testing.T) {
	h, srv := newTestServer(t)

	host := dial(t, srv)
	host.send(map[string]interface{}{"type": "create_room", "name": "YT", "player": "Diego", "character": "2nrx"})
	code := roomPayload(t, host.readType("room"))["code"]

	guest := dial(t, srv)
	guest.send(map[string]interface{}{"type": "join_room", "room": code, "player": "Naruto", "character": "2nrx"})
	guest.readType("room")
	host.readType("room")

	guest.send(map[string]interface{}{"type": "track", "track": map[string]interface{}{
		"source": "youtube", "video_id": "abc123", "title": "Video", "artist": "Canal",
		"position": 0.0, "state": "playing",
	}})
	roomPayload(t, guest.readType("room"))
	roomPayload(t, host.readType("room"))

	// A periodic local-mix sync from another client must not replace it.
	host.send(map[string]interface{}{"type": "track", "track": map[string]interface{}{
		"source": "local", "index": 4, "title": "Local", "sync": true,
	}})
	waitFor(t, "sync to reach the hub", func() bool {
		r := roomForPlayer(t, h, host.id)
		r.mu.RLock()
		defer r.mu.RUnlock()
		source, _ := r.Track["source"].(string)
		return source == "youtube"
	})
	time.Sleep(50 * time.Millisecond)
	r := roomForPlayer(t, h, host.id)
	r.mu.RLock()
	if source, _ := r.Track["source"].(string); source != "youtube" {
		r.mu.RUnlock()
		t.Fatalf("periodic sync replaced youtube track: %q", source)
	}
	if _, leaked := r.Track["sync"]; leaked {
		r.mu.RUnlock()
		t.Fatal("sync flag leaked into room snapshot")
	}
	r.mu.RUnlock()

	// An explicit local pick still wins.
	guest.send(map[string]interface{}{"type": "track", "track": map[string]interface{}{
		"source": "local", "index": 2, "title": "Local pick",
	}})
	localRoom := roomPayload(t, host.readType("room"))
	if track, _ := localRoom["track"].(map[string]interface{}); track["source"] != "local" {
		t.Fatalf("explicit local track = %#v", track)
	}
}

func TestHostChangesMapAndGuestsCannot(t *testing.T) {
	h, srv := newTestServer(t)

	host := dial(t, srv)
	host.send(map[string]interface{}{
		"type": "create_room", "name": "Mapa", "player": "Diego", "character": "2nrx",
		"map": "open_cyber_city",
	})
	hostRoom := roomPayload(t, host.readType("room"))
	code, _ := hostRoom["code"].(string)
	if hostRoom["map"] != "open_cyber_city" {
		t.Fatalf("created map = %#v, want open_cyber_city", hostRoom["map"])
	}

	guest := dial(t, srv)
	guest.send(map[string]interface{}{"type": "join_room", "room": code, "player": "Naruto", "character": "2nrx"})
	guest.readType("room")
	host.readType("room")

	// Guests can inspect the map but only the host may change it.
	guest.send(map[string]interface{}{"type": "map", "map": "open_aurora_city"})
	errMsg := guest.readType("error")
	if message, _ := errMsg["message"].(string); !strings.Contains(message, "host") {
		t.Fatalf("unexpected map error: %q", message)
	}
	r := roomForPlayer(t, h, host.id)
	r.mu.RLock()
	stored := r.Map
	r.mu.RUnlock()
	if stored != "open_cyber_city" {
		t.Fatalf("guest changed the map: %q", stored)
	}

	// The host changes it; the sanitized slug reaches every snapshot.
	host.send(map[string]interface{}{"type": "map", "map": " Open Aurora City!! "})
	hostMap := roomPayload(t, host.readType("room"))
	guestMap := roomPayload(t, guest.readType("room"))
	for name, payload := range map[string]map[string]interface{}{"host": hostMap, "guest": guestMap} {
		if payload["map"] != "openauroracity" {
			t.Fatalf("%s map = %#v, want sanitized openauroracity", name, payload["map"])
		}
	}

	// A late join receives the current map in its room snapshot.
	late := dial(t, srv)
	late.send(map[string]interface{}{"type": "join_room", "room": code, "player": "Sasuke", "character": "2nrx"})
	lateRoom := roomPayload(t, late.readType("room"))
	if lateRoom["map"] != "openauroracity" {
		t.Fatalf("late join map = %#v", lateRoom["map"])
	}
}

func TestHostChoosesCameraModeAndGuestsCannot(t *testing.T) {
	h, srv := newTestServer(t)

	host := dial(t, srv)
	host.send(map[string]interface{}{
		"type": "create_room", "name": "Cámara", "player": "Diego", "character": "2nrx",
		"map": "open_neon_skyline", "camera_mode": "2d",
	})
	hostRoom := roomPayload(t, host.readType("room"))
	code, _ := hostRoom["code"].(string)
	if hostRoom["camera_mode"] != "2d" {
		t.Fatalf("created camera = %#v, want 2d", hostRoom["camera_mode"])
	}

	guest := dial(t, srv)
	guest.send(map[string]interface{}{"type": "join_room", "room": code, "player": "Naruto", "character": "2nrx"})
	guest.readType("room")
	host.readType("room")

	guest.send(map[string]interface{}{"type": "camera_mode", "camera_mode": "aerial"})
	errMsg := guest.readType("error")
	if message, _ := errMsg["message"].(string); !strings.Contains(message, "host") {
		t.Fatalf("unexpected camera error: %q", message)
	}
	r := roomForPlayer(t, h, host.id)
	r.mu.RLock()
	stored := r.CameraMode
	r.mu.RUnlock()
	if stored != "2d" {
		t.Fatalf("guest changed camera: %q", stored)
	}

	host.send(map[string]interface{}{"type": "camera_mode", "camera_mode": " AERIAL "})
	hostCam := roomPayload(t, host.readType("room"))
	guestCam := roomPayload(t, guest.readType("room"))
	for name, payload := range map[string]map[string]interface{}{"host": hostCam, "guest": guestCam} {
		if payload["camera_mode"] != "aerial" {
			t.Fatalf("%s camera = %#v, want aerial", name, payload["camera_mode"])
		}
	}

	late := dial(t, srv)
	late.send(map[string]interface{}{"type": "join_room", "room": code, "player": "Sasuke", "character": "2nrx"})
	lateRoom := roomPayload(t, late.readType("room"))
	if lateRoom["camera_mode"] != "aerial" {
		t.Fatalf("late join camera = %#v", lateRoom["camera_mode"])
	}
}

func TestPlayerStateBroadcastAndSnapshot(t *testing.T) {
	_, srv := newTestServer(t)

	host := dial(t, srv)
	host.send(map[string]interface{}{
		"type": "create_room", "name": "Mapa", "player": "Diego", "character": "2nrx",
		"map": "open_cyber_city",
	})
	hostRoom := roomPayload(t, host.readType("room"))
	code := hostRoom["code"]
	if hostRoom["map"] != "open_cyber_city" {
		t.Fatalf("room map = %#v, want open_cyber_city", hostRoom["map"])
	}

	guest := dial(t, srv)
	guest.send(map[string]interface{}{"type": "join_room", "room": code, "player": "Naruto", "character": "2nrx"})
	guest.readType("room")
	host.readType("room")

	host.send(map[string]interface{}{"type": "state", "x": 1.234, "y": -2.345, "facing": 0.5, "anim": "walk"})
	state := guest.readType("state")
	if state["player_id"] != host.id {
		t.Fatalf("state player = %#v, want %s", state["player_id"], host.id)
	}
	if state["x"] != 1.23 || state["y"] != -2.35 || state["facing"] != 0.5 || state["anim"] != "walk" {
		t.Fatalf("quantized state = %#v", state)
	}

	// Out-of-range coordinates are clamped, facing is wrapped and unknown
	// animation names become idle.
	time.Sleep(stateInterval + 10*time.Millisecond)
	host.send(map[string]interface{}{"type": "state", "x": 500.0, "y": -500.0, "facing": 4 * math.Pi, "anim": "DANCE!!"})
	clamped := guest.readType("state")
	if clamped["x"] != coordLimit || clamped["y"] != -coordLimit || clamped["facing"] != 0.0 || clamped["anim"] != "idle" {
		t.Fatalf("clamped state = %#v", clamped)
	}

	// A player joining later receives the current pose in the room snapshot.
	late := dial(t, srv)
	late.send(map[string]interface{}{"type": "join_room", "room": code, "player": "Sasuke", "character": "2nrx"})
	lateRoom := roomPayload(t, late.readType("room"))
	found := false
	for _, value := range playersOf(t, lateRoom) {
		player, _ := value.(map[string]interface{})
		if player["id"] != host.id {
			continue
		}
		found = true
		if player["x"] != coordLimit || player["y"] != -coordLimit || player["anim"] != "idle" {
			t.Fatalf("snapshot pose = %#v", player)
		}
	}
	if !found {
		t.Fatal("host missing from late join snapshot")
	}
}

func TestStateSanitizers(t *testing.T) {
	if got := sanitizeMapID(" Open Cyber City!! "); got != "opencybercity" {
		t.Fatalf("sanitizeMapID = %q", got)
	}
	if got := sanitizeMapID(""); got != defaultMap {
		t.Fatalf("empty map = %q, want %q", got, defaultMap)
	}
	if got := sanitizeCameraMode(" AERIAL "); got != "aerial" {
		t.Fatalf("sanitizeCameraMode = %q", got)
	}
	if got := sanitizeCameraMode("orbit"); got != defaultCamera {
		t.Fatalf("invalid camera = %q, want %q", got, defaultCamera)
	}
	if got := normalizeAnim(" RUN "); got != "run" {
		t.Fatalf("normalizeAnim RUN = %q", got)
	}
	if got := normalizeAnim("emote:Victory Dance"); got != "emote:victorydance" {
		t.Fatalf("normalizeAnim emote = %q", got)
	}
	if got := normalizeAnim("explode"); got != animIdle {
		t.Fatalf("normalizeAnim invalid = %q", got)
	}
	x, y, facing := quantizeState(math.NaN(), math.Inf(1), -4*math.Pi)
	if x != 0 || y != 0 || facing != 0 {
		t.Fatalf("quantizeState = %v %v %v", x, y, facing)
	}
}

func TestStateThrottleDropsExtraSamples(t *testing.T) {
	h, srv := newTestServer(t)

	c := dial(t, srv)
	c.send(map[string]interface{}{"type": "create_room", "name": "Sala", "player": "Diego", "character": "2nrx"})
	c.readType("room")

	h.mu.RLock()
	p := h.players[c.id]
	h.mu.RUnlock()

	// The second sample arrives inside stateInterval, so only the first may
	// reach the room state/broadcast.
	h.setState(p, clientMsg{Type: "state", X: 1, Y: 2, Anim: "walk"})
	h.setState(p, clientMsg{Type: "state", X: 9, Y: 9, Anim: "run"})

	r := roomForPlayer(t, h, c.id)
	r.mu.RLock()
	state := r.States[c.id]
	r.mu.RUnlock()
	if state.X != 1 || state.Y != 2 || state.Anim != "walk" {
		t.Fatalf("throttled state = %#v, want first sample", state)
	}
}

func TestMalformedMessagesDoNotBreakConnection(t *testing.T) {
	_, srv := newTestServer(t)
	c := dial(t, srv)

	c.sendRaw("{not json")
	if msg := c.readType("error"); msg["message"] != "Mensaje inválido" {
		t.Fatalf("invalid JSON error = %#v", msg["message"])
	}

	c.send(map[string]interface{}{"type": "wat"})
	if msg := c.readType("error"); msg["message"] != "Tipo de mensaje desconocido" {
		t.Fatalf("unknown type error = %#v", msg["message"])
	}

	c.send(map[string]interface{}{"type": "chat", "message": "hola"})
	if msg := c.readType("error"); msg["message"] != "No estás en una sala" {
		t.Fatalf("chat outside room error = %#v", msg["message"])
	}

	c.send(map[string]interface{}{"type": "create_room", "name": "Sala", "player": "Diego", "character": "2nrx"})
	if room := roomPayload(t, c.readType("room")); room["name"] != "Sala" {
		t.Fatalf("room after malformed messages = %#v", room)
	}
}

func TestHostLeavesAndGuestBecomesHost(t *testing.T) {
	_, srv := newTestServer(t)

	host := dial(t, srv)
	host.send(map[string]interface{}{"type": "create_room", "name": "Sala", "player": "Diego", "character": "2nrx"})
	code := roomPayload(t, host.readType("room"))["code"]

	guest := dial(t, srv)
	guest.send(map[string]interface{}{"type": "join_room", "room": code, "player": "Naruto", "character": "2nrx"})
	guest.readType("room")
	host.readType("room")

	host.send(map[string]interface{}{"type": "leave"})
	updated := roomPayload(t, guest.readType("room"))
	if updated["host"] != guest.id {
		t.Fatalf("host after migration = %v, want %s", updated["host"], guest.id)
	}
	if got := len(playersOf(t, updated)); got != 1 {
		t.Fatalf("players after host leave = %d, want 1", got)
	}
}

func TestCreatingAnotherRoomMovesThePlayer(t *testing.T) {
	h, srv := newTestServer(t)

	host := dial(t, srv)
	host.send(map[string]interface{}{"type": "create_room", "name": "Sala A", "player": "Diego", "character": "2nrx"})
	first := roomPayload(t, host.readType("room"))

	guest := dial(t, srv)
	guest.send(map[string]interface{}{"type": "join_room", "room": first["code"], "player": "Naruto", "character": "2nrx"})
	guest.readType("room")
	host.readType("room")

	host.send(map[string]interface{}{"type": "create_room", "name": "Sala B", "player": "Diego", "character": "2nrx"})
	second := roomPayload(t, host.readType("room"))
	if second["name"] != "Sala B" || second["code"] == first["code"] {
		t.Fatalf("new room = %#v", second)
	}

	// The old room keeps the guest and migrates host ownership to them.
	old := roomPayload(t, guest.readType("room"))
	if old["code"] != first["code"] {
		t.Fatalf("guest room = %#v, want code %v", old, first["code"])
	}
	if old["host"] != guest.id {
		t.Fatalf("old room host = %v, want %s", old["host"], guest.id)
	}

	if rooms, players := hubCounts(h); rooms != 2 || players != 2 {
		t.Fatalf("hub has %d rooms / %d players, want 2 / 2", rooms, players)
	}
}

func TestAbruptDisconnectRemovesLastPlayerAndRoom(t *testing.T) {
	h, srv := newTestServer(t)

	c := dial(t, srv)
	c.send(map[string]interface{}{"type": "create_room", "name": "Sala", "player": "Diego", "character": "2nrx"})
	c.readType("room")

	_ = c.conn.Close()
	waitFor(t, "room and player cleanup", func() bool {
		rooms, players := hubCounts(h)
		return rooms == 0 && players == 0
	})
}
