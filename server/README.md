# EGO UNIVERSE room server

WebSocket room/lobby service for the Godot client. It never proxies audio:
the server synchronizes room membership and track metadata; each client plays
its own local/InnerTube-resolved audio.

Full local/Render deployment guide: [`docs/online.md`](../docs/online.md).

## Local

```bash
cd server
go test -race ./...
go build ./...
PORT=8080 go run .
```

Use `ws://127.0.0.1:8080/ws` in the game's **Servidor WebSocket** field and
`http://127.0.0.1:8080/healthz` for the health check.

## Render

The included `render.yaml` deploys a Docker web service from `server/` with
health check `/healthz`. Render injects `PORT`; the server listens on it.
Render terminates TLS, so use `wss://<service>.onrender.com/ws` in the game.
Rooms are kept in memory and reset on every restart, redeploy, crash, or Free
plan spin-down. For persistent/elastic rooms, move the room state to Redis or
Postgres as described in `docs/online.md`; never move audio through the server.

## Protocol

Client messages: `create_room`, `join_room`, `track`, `chat`, `leave`.
Server messages: `welcome`, `room`, `chat`, `error`.

`room` carries the full state: `{code, name, host, players[], track}`. Only the
host can change `track`; the server broadcasts a new `room` to every member.
