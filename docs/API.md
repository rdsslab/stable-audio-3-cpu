# API HTTP

La API sirve para generar audio desde otros programas, scripts o agentes de IA. Es pequeña a propósito: ejecuta un trabajo cada vez, no usa base de datos y solo depende de la biblioteca estándar de Python.

## Arrancar el servidor

```bash
docker run -d --name sa3-api --user "$(id -u):$(id -g)" \
  -p 127.0.0.1:8000:8000 -v sa3-modelos:/data -v "$PWD":/salida \
  edwinspire/stable-audio-3-cpu serve
```

- `-p 127.0.0.1:8000:8000` hace que solo se pueda usar desde tu propia máquina.
- Cada audio queda también en la carpeta montada en `/salida`, con el nombre `sa3-<id>.wav`.
- `docker logs -f sa3-api` muestra el progreso. `docker rm -f sa3-api` detiene y borra el servidor.

Comprobar que responde:

```bash
curl -s http://127.0.0.1:8000/health
```

```json
{
  "status": "ok",
  "version": "v1.0.0",
  "running": false,
  "queued": 0
}
```

### Variables de entorno del servidor

| Variable | Por defecto | Uso |
|---|---|---|
| `SA3_API_TOKEN` | sin token | Si se define, todas las rutas menos `/health` exigen la cabecera `Authorization: Bearer <token>`. |
| `SA3_THREADS` | 8 | Hilos de CPU para los trabajos que no indiquen `threads`. Pon tus núcleos físicos. |
| `SA3_LOW_MEMORY` | desactivado | Con `1`, el codificador de texto gasta menos memoria. |
| `SA3_MAX_QUEUE` | 8 | Trabajos que pueden esperar en cola. Si se llena, la API responde 429. |
| `SA3_JOB_TIMEOUT` | 1800 | Segundos máximos por trabajo. |
| `SA3_KEEP_JOBS` | 200 | Trabajos que recuerda la lista. Los archivos no se borran. |
| `SA3_PORT` | 8000 | Puerto dentro del contenedor. También vale `serve --port N`. |
| `SA3_HOST` | 0.0.0.0 | Dirección de escucha dentro del contenedor. También vale `serve --host DIRECCIÓN`. |
| `SA3_OUTPUT_DIR` | /salida | Carpeta donde se escriben los WAV. |

## Rutas

| Método y ruta | Qué hace |
|---|---|
| `GET /health` | Estado del servicio. No pide token. |
| `GET /` | Descripción de la API: rutas, parámetros y límites. |
| `POST /v1/generate` | Genera el audio y lo devuelve en la misma respuesta. |
| `POST /v1/jobs` | Encola un trabajo y responde al instante con su identificador. |
| `GET /v1/jobs` | Lista los trabajos, del más reciente al más antiguo. |
| `GET /v1/jobs/{id}` | Estado de un trabajo. |
| `GET /v1/jobs/{id}/audio` | Descarga el WAV de un trabajo terminado. |

## Parámetros de generación

`POST /v1/generate` y `POST /v1/jobs` reciben un objeto JSON con estos campos. Solo `prompt` es obligatorio. Un campo desconocido produce un error 400.

| Campo | Tipo | Por defecto | Valores | Descripción |
|---|---|---|---|---|
| `prompt` | texto | obligatorio | 1 a 2000 caracteres | Descripción del audio. Escríbela en inglés, como en la guía oficial. |
| `model` | texto | `sm-music` | `sm-music`, `sm-sfx`, `medium` | Modelo: música, efectos de sonido o el modelo grande. |
| `decoder` | texto | `same-s` | `same-s`, `same-l` | Decodificador de audio. |
| `seconds` | número | 30 | 1 a 120; con `medium`, 1 a 380 | Duración del audio. |
| `seed` | entero | aleatoria | 0 a 2147483647 | Con la misma semilla y los mismos parámetros sale el mismo audio. |
| `steps` | entero | 8 | 1 a 100 | Pasos de generación. |
| `cfg` | número | 1.0 | 0 a 20 | Fuerza con la que sigue el prompt. Con un valor distinto de 1 tarda más. |
| `negative_prompt` | texto | ninguno | hasta 2000 caracteres | Lo que no quieres oír. Solo se usa si `cfg` no es 1. |
| `threads` | entero | `SA3_THREADS` | 1 a 256 | Hilos de CPU para este trabajo. |

## Generar y recibir el audio: `POST /v1/generate`

La petición espera hasta que el audio está listo. Es la forma más simple desde un script.

```bash
curl -sS -f -o pista.wav -X POST http://127.0.0.1:8000/v1/generate \
  -H 'Content-Type: application/json' \
  -d '{"prompt": "TrackType: Music, VocalType: Instrumental, Genre: Lo-Fi Hip Hop, mellow electric piano, warm bass, 85 BPM", "seconds": 60, "seed": 7}'
```

Respuesta `200` con el archivo WAV y estas cabeceras:

```text
Content-Type: audio/wav
Content-Disposition: attachment; filename="sa3-20261229-062003-4622ac.wav"
X-SA3-Job-Id: 20261229-062003-4622ac
X-SA3-Seed: 7
```

Con `-f`, curl no guarda nada si hay un error y devuelve el código 22. Quita `-f -o pista.wav` para leer el mensaje de error.

Si hay otros trabajos delante, la petición espera su turno. Si el cliente corta la conexión, el trabajo sigue y el archivo queda en `/salida`.

## Trabajos en segundo plano

Conviene usarlos cuando el cliente no puede mantener una petición abierta uno o dos minutos.

**1. Crear el trabajo**

```bash
curl -s -X POST http://127.0.0.1:8000/v1/jobs \
  -H 'Content-Type: application/json' \
  -d '{"prompt": "Genre: Corporate Pop, bright acoustic guitar, claps, piano, uplifting, 110 BPM", "seconds": 60}'
```

Respuesta `202`:

```json
{
  "id": "20261229-062050-d78965",
  "status": "queued",
  "created_at": "2026-12-29T06:20:50Z",
  "started_at": null,
  "finished_at": null,
  "elapsed_seconds": null,
  "params": {
    "prompt": "Genre: Corporate Pop, bright acoustic guitar, claps, piano, uplifting, 110 BPM",
    "model": "sm-music",
    "decoder": "same-s",
    "seconds": 60,
    "steps": 8,
    "seed": 1830201174,
    "cfg": 1.0,
    "negative_prompt": null,
    "threads": null
  },
  "file": "sa3-20261229-062050-d78965.wav",
  "error": null,
  "audio_url": null
}
```

**2. Consultar el estado** hasta que `status` sea `done` o `error`

```bash
curl -s http://127.0.0.1:8000/v1/jobs/20261229-062050-d78965
```

| `status` | Significado |
|---|---|
| `queued` | En cola. |
| `running` | Generando. |
| `done` | Terminado. `audio_url` indica dónde descargarlo y `elapsed_seconds` cuánto tardó. |
| `error` | Falló. `error` contiene `code`, `message` y `log_tail`, las últimas líneas del generador. |

**3. Descargar el audio**

```bash
curl -sS -f -o pista.wav http://127.0.0.1:8000/v1/jobs/20261229-062050-d78965/audio
```

`GET /v1/jobs` devuelve `{"jobs": [...]}` con todos los trabajos que el servidor recuerda.

## Errores

Los errores de la API tienen esta forma:

```json
{
  "error": {
    "code": "invalid_request",
    "message": "'seconds' debe ser un número entre 1 y 120"
  }
}
```

| HTTP | `code` | Cuándo ocurre |
|---|---|---|
| 400 | `invalid_request` | Falta `prompt`, hay un campo desconocido o un valor está fuera de sus límites. |
| 400 | `invalid_json` | El cuerpo no es JSON válido. |
| 401 | `unauthorized` | Falta el token o no coincide con `SA3_API_TOKEN`. |
| 404 | `not_found` | La ruta o el trabajo no existen. |
| 404 | `file_missing` | El trabajo terminó, pero el WAV ya no está en `/salida`. |
| 405 | `method_not_allowed` | Método equivocado. La cabecera `Allow` indica los admitidos. |
| 409 | `not_ready` | Se pidió el audio de un trabajo que aún no ha terminado. |
| 409 | `generation_failed`, `out_of_memory`, `timeout` | Se pidió el audio de un trabajo que falló. |
| 411 | `length_required` | Falta la cabecera `Content-Length`. |
| 413 | `too_large` | El cuerpo pasa de 64 KB. |
| 429 | `queue_full` | La cola está llena. La cabecera `Retry-After` indica cuándo reintentar. |
| 500 | `generation_failed` | En `/v1/generate`: el generador falló. Incluye `job_id` y `log_tail`. |
| 500 | `out_of_memory` | En `/v1/generate`: el sistema mató al generador, casi siempre por falta de memoria. Prueba `SA3_LOW_MEMORY=1`. |
| 500 | `internal_error` | Error inesperado del servidor. |
| 504 | `timeout` | En `/v1/generate`: el trabajo superó `SA3_JOB_TIMEOUT`. |

## Con token

```bash
docker run -d --name sa3-api --user "$(id -u):$(id -g)" \
  -p 127.0.0.1:8000:8000 -v sa3-modelos:/data -v "$PWD":/salida \
  -e SA3_API_TOKEN=cambia-este-valor \
  edwinspire/stable-audio-3-cpu serve
```

```bash
curl -s http://127.0.0.1:8000/v1/jobs -H 'Authorization: Bearer cambia-este-valor'
```

## Desde Python

[`examples/cliente_api.py`](https://github.com/rdsslab/stable-audio-3-cpu/blob/main/examples/cliente_api.py) crea un trabajo, espera y guarda el WAV. Solo usa la biblioteca estándar:

```bash
python3 examples/cliente_api.py --seconds 60 --out pista.wav \
  --prompt "Genre: Ambient, soft pads, gentle piano, calm, 95 BPM"
```

## Desde un agente de IA

- `GET /` devuelve en JSON las rutas, los parámetros, sus valores por defecto y sus límites. Con eso un agente puede usar la API sin leer esta página.
- Si las herramientas del agente tienen límite de tiempo, usa los trabajos en segundo plano: crear, consultar cada pocos segundos y descargar.
- Si el agente tiene terminal, también puede ejecutar el contenedor directamente con las opciones del CLI.

## Funcionamiento y límites

- Los trabajos se ejecutan de uno en uno, por orden de llegada.
- La lista de trabajos está en memoria y se pierde al reiniciar el contenedor. Los WAV siguen en `/salida`.
- No hay forma de cancelar un trabajo salvo reiniciar el contenedor.
- La API solo genera a partir de texto. Para partir de un audio existente (`--init-audio`) usa el CLI.
- No envía cabeceras CORS, así que una página web de otro origen no puede llamarla desde el navegador.

## Seguridad

La API no cifra el tráfico ni limita el número de peticiones. Publícala solo en `127.0.0.1`, como en los ejemplos. Si otras máquinas de tu red tienen que usarla, define `SA3_API_TOKEN`. No la expongas directamente a Internet.
