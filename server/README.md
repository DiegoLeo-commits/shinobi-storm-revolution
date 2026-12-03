# Servidor de salas EGO Universe

Servicio WebSocket en Go para las salas del cliente Godot. Sincroniza
miembros, estado de los jugadores, pista y chat. No retransmite audio: cada
cliente reproduce su propia música.

## Instalación local

```sh
cd server
go build ./...
PORT=8080 go run .
```

Cliente WebSocket: `ws://127.0.0.1:8080/ws`.

Health check: `http://127.0.0.1:8080/healthz`.

## Tests

```sh
cd server
go test -race ./...
```

## Despliegue

El [`render.yaml`](../render.yaml) de la raíz crea el servicio Docker
`ego-universe-rooms` desde `server/`, con health check en `/healthz`. Render
inyecta `PORT` y termina el TLS, así que el cliente usa
`wss://<servicio>.onrender.com/ws`.

Las salas se guardan en memoria y se reinician en cada arranque, redespliegue,
caída o suspensión del plan Free. Para persistencia habría que mover el estado
a Redis o Postgres; el audio nunca pasa por el servidor.

## Protocolo

Mensajes JSON con un campo `type`.

| Cliente | Campos |
| --- | --- |
| `create_room` | `name`, `map`, `player`, `character` (opcionales) |
| `join_room` | `room`, `player`, `character` |
| `state` | `x`, `y`, `facing`, `anim` |
| `map` | `map` (slug; solo el host) |
| `camera_mode` | `camera_mode` (`aerial`, `2d`, `2.5d`; solo el host) |
| `track` | `track` (cualquier miembro; local o `source: youtube` + `video_id`) |
| `chat` | `message` |
| `leave` | — |

| Servidor | Contenido |
| --- | --- |
| `welcome` | `player_id` |
| `room` | Estado completo: `code`, `name`, `host`, `map`, `camera_mode`, `players[]`, `track` |
| `state` | `player_id`, `x`, `y`, `facing`, `anim` |
| `chat` | `player_id`, `message` |
| `error` | `message` |

Cada `room` incluye a todos los jugadores con su posición y animación. Solo el
host puede cambiar `map` y `camera_mode`; cualquier miembro puede cambiar `track`. El servidor
sanea los slugs de mapa, añade `server_ms` al track y retransmite la sala
completa a todos los miembros. El audio nunca pasa por el servidor.

## Límites

- 16 jugadores por sala.
- Mensajes de hasta 32 KiB.
- Chat de 500 caracteres; nombres de jugador y personaje de 40; nombre de sala
  de 60.
- Coordenadas acotadas a ±100 y estado limitado a una muestra cada 40 ms.
- Código de sala de 5 caracteres; sin persistencia entre instancias.
