#!/usr/bin/env bash
# Prueba real: genera audio con los modelos, primero por CLI y luego por API.
# La primera vez descarga 1,2 GB de modelos al volumen E2E_VOLUME.
#
#   tests/e2e.sh [IMAGEN]          (por defecto: sa3:test)
#
# Variables opcionales:
#   DOCKER, DOCKER_RUN_ARGS   igual que en smoke.sh
#   TEST_USER     UID:GID con el que se ejecuta (por defecto, el usuario actual)
#   E2E_OUT       carpeta donde quedan los WAV (por defecto ./e2e-out)
#   E2E_VOLUME    volumen para los modelos (por defecto sa3-e2e-modelos)
#   E2E_SECONDS   duración de cada clip en segundos (por defecto 10)
set -euo pipefail

IMAGEN="${1:-sa3:test}"
DOCKER="${DOCKER:-docker}"
TEST_USER="${TEST_USER:-$(id -u):$(id -g)}"
SALIDA="${E2E_OUT:-$PWD/e2e-out}"
VOLUMEN="${E2E_VOLUME:-sa3-e2e-modelos}"
SEGUNDOS="${E2E_SECONDS:-10}"
HILOS="$(nproc)"
PROMPT="TrackType: Music, VocalType: Instrumental, Genre: Funk, electric bass, drums, clean guitar, upbeat, 100 BPM"
read -r -a EXTRA <<< "${DOCKER_RUN_ARGS:-}"
CONTENEDOR=""
mkdir -p "$SALIDA"
MONTAJES=(--user "$TEST_USER" -v "$VOLUMEN:/data" -v "$SALIDA:/salida")

correr() { "$DOCKER" run --rm ${EXTRA[@]+"${EXTRA[@]}"} "$@"; }
paso() { printf '\n== %s\n' "$*"; }
limpiar() { [ -z "$CONTENEDOR" ] || "$DOCKER" rm -f "$CONTENEDOR" >/dev/null 2>&1 || true; }
trap limpiar EXIT

# comprobar ARCHIVO: formato, duración y que no sea silencio.
comprobar() {
  correr -v "$SALIDA:/salida:ro" --entrypoint python "$IMAGEN" -c '
import sys, wave
import numpy as np
with wave.open("/salida/" + sys.argv[1]) as wav:
    canales, frecuencia = wav.getnchannels(), wav.getframerate()
    muestras = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(np.int32)
segundos = len(muestras) / canales / frecuencia
pico = int(np.abs(muestras).max())
print(f"{sys.argv[1]}: {canales} canales, {frecuencia} Hz, {segundos:.1f} s, pico {pico}")
assert (canales, frecuencia) == (2, 44100), "formato inesperado"
assert abs(segundos - float(sys.argv[2])) < 0.5, "duración inesperada"
assert pico > 1000, "el audio está en silencio"
' "$1" "$SEGUNDOS"
}

paso "generación por CLI (${SEGUNDOS} s de audio, ${HILOS} hilos)"
correr "${MONTAJES[@]}" "$IMAGEN" --dit sm-music --decoder same-s --seconds "$SEGUNDOS" --seed 1 \
  --threads "$HILOS" --out e2e_cli.wav --prompt "$PROMPT"
comprobar e2e_cli.wav

paso "generación por API"
CONTENEDOR="$("$DOCKER" run -d ${EXTRA[@]+"${EXTRA[@]}"} "${MONTAJES[@]}" -e SA3_THREADS="$HILOS" "$IMAGEN" serve)"
listo=""
for _ in $(seq 1 30); do
  if "$DOCKER" exec "$CONTENEDOR" python -c "
import urllib.request as u
u.urlopen('http://127.0.0.1:8000/health', timeout=2)" 2>/dev/null; then
    listo=1
    break
  fi
  sleep 1
done
if [ -z "$listo" ]; then
  "$DOCKER" logs "$CONTENEDOR" || true
  echo "error: el servidor no respondió en 30 s" >&2
  exit 1
fi
if ! trabajo="$("$DOCKER" exec "$CONTENEDOR" python -c '
import json, sys, urllib.error, urllib.request as u
cuerpo = json.dumps({"prompt": sys.argv[1], "seconds": float(sys.argv[2]), "seed": 2}).encode()
peticion = u.Request("http://127.0.0.1:8000/v1/generate", data=cuerpo, headers={"Content-Type": "application/json"})
try:
    respuesta = u.urlopen(peticion, timeout=1790)
except urllib.error.HTTPError as err:
    sys.exit("error %d: %s" % (err.code, err.read().decode()))
audio = respuesta.read()
assert audio[:4] == b"RIFF", "la respuesta no es un WAV"
print(respuesta.headers["X-SA3-Job-Id"])
' "$PROMPT" "$SEGUNDOS")"; then
  "$DOCKER" logs "$CONTENEDOR" || true
  exit 1
fi
"$DOCKER" stop -t 20 "$CONTENEDOR" >/dev/null
comprobar "sa3-${trabajo}.wav"

printf '\nLa prueba real pasó. Audio en %s\n' "$SALIDA"
