# stable-audio-3-cpu

[![Construir y publicar en Docker Hub](https://github.com/rdsslab/stable-audio-3-cpu/actions/workflows/docker-publish.yml/badge.svg)](https://github.com/rdsslab/stable-audio-3-cpu/actions/workflows/docker-publish.yml)

Imagen Docker **no oficial** de [Stable Audio 3](https://github.com/Stability-AI/stable-audio-3) para generar música y efectos de sonido con IA **en CPU, sin GPU**. Se maneja por línea de comandos o por una API HTTP.

- **Imagen:** [`edwinspire/stable-audio-3-cpu`](https://hub.docker.com/r/edwinspire/stable-audio-3-cpu), para `linux/amd64`. Unos 110 MB de descarga y 325 MB en disco.
- **Código:** <https://github.com/rdsslab/stable-audio-3-cpu>
- **Salida:** WAV estéreo de 44,1 kHz y 16 bits, hasta 120 s por pista con los modelos pequeños.
- **Modelos:** no van dentro de la imagen. Se descargan de Hugging Face la primera vez (1,2 GB) y quedan en un volumen.

## Inicio rápido

```bash
docker run --rm --user "$(id -u):$(id -g)" \
  -v sa3-modelos:/data -v "$PWD":/salida \
  edwinspire/stable-audio-3-cpu \
  --dit sm-music --decoder same-s --seconds 60 --out pista.wav \
  --prompt "TrackType: Music, VocalType: Instrumental, Genre: Lo-Fi Hip Hop, mellow electric piano, warm bass, laid-back drums, relaxed and positive, 85 BPM"
```

Al terminar, `pista.wav` está en la carpeta actual.

- La primera ejecución descarga los modelos al volumen `sa3-modelos`. Las siguientes los reutilizan.
- Indica siempre `--dit`, `--decoder` y `--prompt`. Si falta alguno, el programa lo pregunta por teclado y, dentro del contenedor, termina con `EOFError`.
- `--user` hace que el archivo sea tuyo y no de root. Usa siempre el mismo usuario con el mismo volumen. Con Podman o con Docker sin root, quita `--user`.

Para no escribir todo cada vez, añade esta función a `~/.bashrc`:

```bash
sa3() { docker run --rm --user "$(id -u):$(id -g)" -v sa3-modelos:/data -v "$PWD":/salida edwinspire/stable-audio-3-cpu "$@"; }
```

```bash
sa3 --dit sm-music --decoder same-s --seconds 120 --seed 2 --out otra.wav --prompt "..."
```

## Opciones principales

Los argumentos se pasan sin cambios al CLI oficial. `--help` las muestra todas.

| Opción | Por defecto | Qué hace |
|---|---|---|
| `--prompt` | (obligatoria) | Descripción del audio. Escríbela en inglés, como en la guía oficial. |
| `--dit` | (obligatoria) | Modelo: `sm-music` (música), `sm-sfx` (efectos de sonido) o `medium` (más grande y lento, hasta 380 s). |
| `--decoder` | (obligatoria) | `same-s`, el habitual y más rápido, o `same-l`, más grande y lento, pensado para `medium`. |
| `--seconds` | 30 | Duración. Máximo 120 con `sm-music` y `sm-sfx`. Para música conviene pedir 20 s o más. |
| `--seed` | aleatoria | Con la misma semilla y las mismas opciones sale el mismo audio. Se muestra al terminar. |
| `--steps` | 8 | Pasos de generación. El modelo está ajustado para 8. |
| `--cfg` | 1.0 | Fuerza con la que sigue el prompt. Con un valor distinto de 1 tarda más. |
| `--negative-prompt` | | Lo que no quieres oír. Solo se usa si `--cfg` no es 1. |
| `--threads` | 8 | Hilos de CPU. Pon tu número de núcleos físicos. |
| `--out` | nombre automático | Archivo de salida. Un nombre sin ruta se guarda en `/salida`. |

`--play` no sirve dentro del contenedor porque no hay tarjeta de sonido.

### Cómo escribir el prompt

Indica género, instrumentos, ambiente y tempo en BPM. Las etiquetas `TrackType: Music, VocalType: Instrumental` ayudan a obtener música sin voz. Para efectos de sonido usa `--dit sm-sfx`, la etiqueta `TrackType: SFX` y pocos segundos. Hay más consejos en la [guía oficial de prompts](https://github.com/Stability-AI/stable-audio-3/blob/main/docs/guides/prompting.md) y recetas listas en [docs/EJEMPLOS.md](https://github.com/rdsslab/stable-audio-3-cpu/blob/main/docs/EJEMPLOS.md).

## API HTTP

```bash
docker run -d --name sa3-api --user "$(id -u):$(id -g)" \
  -p 127.0.0.1:8000:8000 -v sa3-modelos:/data -v "$PWD":/salida \
  edwinspire/stable-audio-3-cpu serve
```

```bash
curl -sS -f -o pista.wav -X POST http://127.0.0.1:8000/v1/generate \
  -H 'Content-Type: application/json' \
  -d '{"prompt": "Genre: Lo-Fi Hip Hop, mellow electric piano, warm bass, 85 BPM", "seconds": 60}'
```

La API también tiene trabajos en segundo plano, cola y token opcional. Todo está en [docs/API.md](https://github.com/rdsslab/stable-audio-3-cpu/blob/main/docs/API.md). Para arrancarla con Docker Compose, usa [compose.yaml](https://github.com/rdsslab/stable-audio-3-cpu/blob/main/compose.yaml).

## Carpetas, puerto y variables

| Elemento | Uso |
|---|---|
| `/data` | Modelos y cachés. Monta un volumen: `-v sa3-modelos:/data`. Ocupa 1,7 GB con `sm-music`; `sm-sfx` añade 1 GB más. |
| `/salida` | Archivos WAV generados. Monta una carpeta: `-v "$PWD":/salida`. |
| Puerto `8000` | API HTTP, solo con `serve`. |
| `SA3_LOW_MEMORY=1` | Carga el codificador de texto sin el acelerador XNNPACK. Gasta menos memoria y esa etapa puede ir más lenta (4,5 s en las pruebas). |
| `HF_TOKEN` | Token de Hugging Face de solo lectura. Opcional: sirve si la descarga anónima va lenta o falla. |
| `SA3_API_TOKEN`, `SA3_THREADS`, `SA3_PORT`, `SA3_MAX_QUEUE`, `SA3_JOB_TIMEOUT` | Opciones de la API, descritas en `docs/API.md`. |

## Etiquetas de la imagen

| Etiqueta | Contenido |
|---|---|
| `latest` | El último cambio de la rama `main`. |
| `X.Y.Z` y `X.Y` | Una versión etiquetada en GitHub como `vX.Y.Z`. |
| `sha-xxxxxxx` | El commit exacto de este repositorio. |

## Requisitos y rendimiento

- Docker o Podman en un PC x86-64. No hace falta GPU.
- Disco: 325 MB de imagen y 1,7 GB de modelos.
- Memoria: con `SA3_LOW_MEMORY=1` el pico medido fue de 1,3 GB. Sin esa variable el proceso necesitó más de 1,4 GB y no cupo en una máquina de 2 GB.

Tiempos medidos en una máquina virtual con 2 CPU virtuales (Intel Xeon a 2,6 GHz), con `--threads 2` y `SA3_LOW_MEMORY=1`:

| Audio pedido | Tiempo |
|---|---|
| 30 s | 15 a 19 s |
| 60 s | 22 s |
| 120 s | 37 s |

## Problemas frecuentes

| Síntoma | Solución |
|---|---|
| El contenedor termina con código 137 o `Killed` | Falta memoria. Añade `-e SA3_LOW_MEMORY=1` o cierra otros programas. |
| `EOFError: EOF when reading a line` | Falta `--dit`, `--decoder` o `--prompt`. |
| `PermissionError` al escribir el WAV | La carpeta montada en `/salida` no es de tu usuario. Créala tú antes y usa `--user "$(id -u):$(id -g)"`. |
| `PermissionError` en `/data` | El volumen se usó antes con otro usuario. Bórralo con `docker volume rm sa3-modelos` y vuelve a ejecutar. |
| La descarga de modelos falla o va muy lenta | Crea un token gratuito de solo lectura en Hugging Face y pásalo con `-e HF_TOKEN=hf_...`. |

## Desarrollo y publicación automática

El flujo [`.github/workflows/docker-publish.yml`](https://github.com/rdsslab/stable-audio-3-cpu/blob/main/.github/workflows/docker-publish.yml) construye la imagen, la prueba y la publica en Docker Hub:

| Evento | Resultado |
|---|---|
| Cambio en `main` | Publica `latest` y `sha-xxxxxxx`, y copia este README a Docker Hub. |
| Etiqueta `vX.Y.Z` | Publica además `X.Y.Z` y `X.Y`. |
| Pull request | Construye y prueba. No publica. |
| Ejecución manual | Igual que un cambio en la rama elegida. Con la casilla `e2e` genera antes audio real y lo deja como artefacto. |

Necesita, en *Settings > Secrets and variables > Actions* del repositorio de GitHub, la variable `DOCKERHUB_USERNAME` y el secreto `DOCKERHUB_TOKEN`: un token de acceso de Docker Hub con permiso *Read, Write, Delete*.

Probar en local antes de subir cambios:

```bash
docker build -t sa3:test .
bash tests/smoke.sh sa3:test   # rápido, sin modelos
bash tests/e2e.sh sa3:test     # genera audio real; descarga 1,2 GB la primera vez
```

Publicar una versión:

```bash
git tag v1.0.0 && git push origin v1.0.0
```

### Mantenimiento

- **Código oficial.** La imagen usa un commit fijo del repositorio de Stability AI: `SA3_REF` en el `Dockerfile`. Para actualizarlo, cambia ese valor, construye y pasa las dos pruebas.
- **Dependencias de Python.** `constraints.txt` fija las versiones exactas para que todas las reconstrucciones sean iguales. Para renovarlas, deja el archivo sin líneas de paquetes, construye, ejecuta `docker run --rm --entrypoint pip sa3:test freeze > constraints.txt`, vuelve a construir y pasa las pruebas.
- **`SA3_LOW_MEMORY`.** Depende de dos nombres internos del código oficial. Si una versión nueva los cambia, el programa lo dice con un error claro y hay que adaptar `app/entrypoint.py`.

## Licencias y avisos

- Este proyecto no está afiliado a Stability AI ni cuenta con su respaldo.
- Los archivos de este repositorio se publican bajo licencia MIT (ver `LICENSE`).
- La imagen incluye el código de `optimized/tflite` de Stable Audio 3, con licencia MIT de Stability AI. Su texto está en `/opt/sa3/LICENSE`.
- Los modelos no se redistribuyen: cada usuario los descarga de [`stabilityai/stable-audio-3-optimized`](https://huggingface.co/stabilityai/stable-audio-3-optimized). Su uso se rige por la [Stability AI Community License](https://stability.ai/license), gratuita también para uso comercial por debajo de 1 millón de dólares de ingresos anuales. El codificador de texto T5Gemma se rige además por los términos de uso de Gemma, de Google.
