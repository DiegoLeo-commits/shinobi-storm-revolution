# Shinobi Storm: Revolution

Servidor de salas WebSocket para el cliente del juego. El repositorio también
contiene el runtime de recompilación y las herramientas del proyecto fan; no
incluye assets ni código original del juego.

## Servicio

`server/` implementa el servicio en Go. Sincroniza salas, jugadores, estado,
pista y chat; **no retransmite audio**: cada cliente reproduce su propia música.

| Endpoint | Uso |
| --- | --- |
| `GET /healthz` | Estado en JSON (`ok`, `service`, `rooms`, `players`) |
| `GET /ws` | Conexión WebSocket |

En producción: `wss://ego-universe-rooms.onrender.com/ws`.

## Mantener vivo el servidor

El plan Free de Render suspende el servicio tras un periodo de inactividad. El
workflow `.github/workflows/keepalive.yml` ejecuta cada 10 minutos una petición
`GET` a `/healthz`:

```sh
curl --fail --silent --show-error --max-time 25 \
  "https://ego-universe-rooms.onrender.com/healthz"
```

También puede lanzarse a mano desde la pestaña Actions (`workflow_dispatch`).
No requiere secretos: solo comprueba que el servicio responde.

## Despliegue en Render

`render.yaml` define el servicio web `ego-universe-rooms`:

- runtime Docker con contexto `server/`;
- plan `free`;
- health check en `/healthz`;
- `PORT` la inyecta Render en tiempo de ejecución (el servidor usa `8080` si no
  está definida).

Render termina el TLS; el cliente debe usar `wss://`. Pasos: conectar el
repositorio, crear el Blueprint desde `render.yaml` y desplegar. No hay secretos
ni servicios adicionales.

## Límites

- Salas y jugadores viven en memoria: se pierden al reiniciar, redesplegar,
  fallar o suspenderse el servicio.
- Máximo 16 jugadores por sala.
- Mensajes WebSocket de hasta 32 KiB; chat de 500 caracteres, nombres de 40 y
  nombres de sala de 60.
- Código de sala de 5 caracteres.
- Sin persistencia ni estado compartido entre instancias.

Para salas persistentes habría que mover el estado a Redis o Postgres; el audio
nunca pasa por el servidor.

## Documentación

- [`server/README.md`](server/README.md): instalación local, tests, protocolo y
  límites.
- [`render.yaml`](render.yaml): configuración de Render.
- [`docs/LEGAL.md`](docs/LEGAL.md): aviso legal.
