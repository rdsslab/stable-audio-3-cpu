# Ejemplos de uso

Los ejemplos usan esta función para no repetir las opciones de Docker. Pégala en la terminal o añádela a `~/.bashrc`:

```bash
sa3() { docker run --rm --user "$(id -u):$(id -g)" -v sa3-modelos:/data -v "$PWD":/salida edwinspire/stable-audio-3-cpu "$@"; }
```

Los archivos aparecen en la carpeta desde la que ejecutas cada orden. Con Podman o con Docker sin root, quita `--user "$(id -u):$(id -g)"`.

## Música de fondo para vídeos

Tres puntos de partida. En las pruebas, el tempo medido coincidió con el pedido (85, 110 y 95,5 BPM).

**Lo-fi relajado, 30 s**

```bash
sa3 --dit sm-music --decoder same-s --seconds 30 --seed 7 --out lofi.wav \
  --prompt "TrackType: Music, VocalType: Instrumental, Genre: Lo-Fi Hip Hop, mellow electric piano chords, warm bass, laid-back boom bap drums, vinyl crackle, relaxed and positive, 85 BPM"
```

**Animada para un tutorial, 60 s**

```bash
sa3 --dit sm-music --decoder same-s --seconds 60 --seed 21 --out animada.wav \
  --prompt "TrackType: Music, VocalType: Instrumental, Genre: Electronic, Genre: Pop, upbeat and optimistic background music for a technology tutorial video, plucky synths, clean electric guitar, punchy drums, bright and motivating, 110 BPM"
```

**Tranquila para una voz en off, 120 s**

```bash
sa3 --dit sm-music --decoder same-s --seconds 120 --seed 3 --out tranquila.wav \
  --prompt "TrackType: Music, VocalType: Instrumental, Genre: Chillout, Genre: Electronic, calm and inspiring background music for a documentary voice-over, soft piano melody, warm synth pads, gentle electronic percussion, steady groove, 95 BPM"
```

## Varias versiones del mismo prompt

Cada semilla da una pista distinta. Genera unas cuantas y quédate con la mejor:

```bash
PROMPT="TrackType: Music, VocalType: Instrumental, Genre: Lo-Fi Hip Hop, mellow electric piano, warm bass, laid-back drums, relaxed and positive, 85 BPM"
for semilla in 1 2 3 4; do
  sa3 --dit sm-music --decoder same-s --seconds 30 --seed "$semilla" --out "version_$semilla.wav" --prompt "$PROMPT"
done
```

Con la misma semilla y las mismas opciones, la misma máquina produce un archivo idéntico. En otro procesador el resultado puede cambiar.

## Efectos de sonido

Usa el modelo `sm-sfx`, la etiqueta `TrackType: SFX` y pocos segundos. La primera vez descarga ese modelo (0,5 GB).

```bash
sa3 --dit sm-sfx --decoder same-s --seconds 5 --out lluvia.wav \
  --prompt "TrackType: SFX, heavy rain on a window, distant thunder"
```

## Seguir el prompt más de cerca y evitar sonidos

`--cfg` mayor que 1 acerca el resultado al prompt, y entonces `--negative-prompt` indica lo que no quieres. Tarda más, porque cada paso se calcula dos veces.

```bash
sa3 --dit sm-music --decoder same-s --seconds 30 --cfg 3 --negative-prompt "drums, percussion" --out ambiente.wav \
  --prompt "TrackType: Music, VocalType: Instrumental, Genre: Ambient, soft pads, gentle piano, calm, 95 BPM"
```

## Partir de un audio que ya tienes

El archivo de entrada debe ser un WAV y estar en la carpeta actual, que dentro del contenedor es `/salida`.

**Variar una pista.** `--init-noise-level` va de 0,4 (se parece mucho a la original) a 0,8 (cambia bastante). Con 1 se ignora la original.

```bash
sa3 --dit sm-music --decoder same-s --seconds 30 --out variante.wav \
  --init-audio /salida/lofi.wav --init-noise-level 0.6 \
  --prompt "TrackType: Music, VocalType: Instrumental, Genre: Jazz, upright bass, brushed drums, piano, 100 BPM"
```

**Rehacer solo un tramo.** `--inpaint-range "5,12"` vuelve a generar del segundo 5 al 12. El resto se mantiene, pero no queda idéntico al original: en una prueba, la diferencia fue de un 12 % del nivel de la señal fuera del tramo y de más del 100 % dentro.

```bash
sa3 --dit sm-music --decoder same-s --seconds 30 --out arreglada.wav \
  --init-audio /salida/lofi.wav --inpaint-range "5,12" \
  --prompt "TrackType: Music, VocalType: Instrumental, Genre: Lo-Fi Hip Hop, mellow electric piano, warm bass, laid-back drums, 85 BPM"
```

En los dos casos, pon en `--seconds` la duración de la pista original: si pides menos se recorta y si pides más se rellena con silencio. La primera vez se descarga un modelo adicional de 66 MB.

## MP3 y mezcla con el vídeo, sin instalar ffmpeg

La imagen [`mwader/static-ffmpeg`](https://hub.docker.com/r/mwader/static-ffmpeg) trae ffmpeg y se usa igual, sin instalar nada:

```bash
ff() { docker run --rm --user "$(id -u):$(id -g)" -v "$PWD":/w -w /w mwader/static-ffmpeg:9.1-1 "$@"; }
```

**Convertir a MP3**

```bash
ff -i lofi.wav -c:a libmp3lame -b:a 192k lofi.mp3
```

**Poner la música de fondo a un vídeo con voz.** La música se repite hasta el final del vídeo y queda al 15 % de volumen. El vídeo no se recodifica.

```bash
ff -i video.mp4 -stream_loop -1 -i lofi.wav \
  -filter_complex "[0:a]aformat=channel_layouts=stereo[voz];[1:a]volume=0.15[mus];[voz][mus]amix=inputs=2:duration=first:normalize=0[a]" \
  -map 0:v -map "[a]" -c:v copy -c:a aac -b:a 192k video_con_musica.mp4
```

**Poner la música a un vídeo sin sonido**

```bash
ff -i video_mudo.mp4 -stream_loop -1 -i lofi.wav \
  -map 0:v -map 1:a -c:v copy -c:a aac -b:a 192k -shortest video_con_musica.mp4
```

`-stream_loop -1` repite la pista, así que sirve para vídeos de más de 120 s.

## Por la API

Arranca el servidor una vez y pide pistas desde cualquier programa. La referencia completa está en [API.md](https://github.com/rdsslab/stable-audio-3-cpu/blob/main/docs/API.md).

```bash
docker run -d --name sa3-api --user "$(id -u):$(id -g)" \
  -p 127.0.0.1:8000:8000 -v sa3-modelos:/data -v "$PWD":/salida \
  edwinspire/stable-audio-3-cpu serve
```

```bash
curl -sS -f -o pista.wav -X POST http://127.0.0.1:8000/v1/generate \
  -H 'Content-Type: application/json' \
  -d '{"prompt": "TrackType: Music, VocalType: Instrumental, Genre: Lo-Fi Hip Hop, mellow electric piano, warm bass, 85 BPM", "seconds": 60, "seed": 7}'
```

Con Docker Compose, desde una copia de este repositorio:

```bash
mkdir -p salida
docker compose up -d
```

## Borrar todo

```bash
docker rm -f sa3-api                              # servidor de la API, si lo arrancaste
docker rmi edwinspire/stable-audio-3-cpu  # imagen
docker volume rm sa3-modelos                      # modelos descargados
docker rmi mwader/static-ffmpeg:9.1-1             # ffmpeg, si lo usaste
```
