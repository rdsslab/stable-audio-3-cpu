#!/usr/bin/env bash
# Pruebas rápidas de la imagen. No descargan modelos y tardan menos de un minuto.
#
#   tests/smoke.sh [IMAGEN]        (por defecto: sa3:test)
#
# Variables opcionales:
#   DOCKER            programa a usar: docker (por defecto) o podman
#   DOCKER_RUN_ARGS   argumentos extra para cada "run", por ejemplo "--network host"
#   TEST_USER         UID:GID sin privilegios para la prueba de permisos (12345:12345)
set -euo pipefail

IMAGEN="${1:-sa3:test}"
DOCKER="${DOCKER:-docker}"
TEST_USER="${TEST_USER:-12345:12345}"
read -r -a EXTRA <<< "${DOCKER_RUN_ARGS:-}"
CONTENEDOR=""
cd "$(dirname "$0")/.."

correr() { "$DOCKER" run --rm ${EXTRA[@]+"${EXTRA[@]}"} "$@"; }
paso() { printf '\n== %s\n' "$*"; }
limpiar() { [ -z "$CONTENEDOR" ] || "$DOCKER" rm -f "$CONTENEDOR" >/dev/null 2>&1 || true; }
trap limpiar EXIT

paso "ayuda de la imagen (sin argumentos)"
salida="$(correr "$IMAGEN")"
grep -q "serve" <<< "$salida"

paso "ayuda del CLI oficial"
salida="$(correr "$IMAGEN" --help)"
grep -q -- "--prompt" <<< "$salida"

paso "versiones y dependencias"
correr "$IMAGEN" version

paso "usuario sin privilegios y sistema de archivos de solo lectura"
correr --read-only --tmpfs /tmp --user "$TEST_USER" "$IMAGEN" version >/dev/null
correr --read-only --tmpfs /tmp --user "$TEST_USER" "$IMAGEN" --help >/dev/null

paso "modo de poca memoria: los nombres internos que usa siguen existiendo"
correr -e SA3_LOW_MEMORY=1 "$IMAGEN" --help >/dev/null

paso "pruebas de la API dentro de la imagen"
correr -v "$PWD/tests:/tests:ro" --entrypoint python "$IMAGEN" -m unittest discover -s /tests

paso "servidor HTTP: arranque, /health, error 400 y parada"
CONTENEDOR="$("$DOCKER" run -d ${EXTRA[@]+"${EXTRA[@]}"} "$IMAGEN" serve)"
listo=""
for _ in $(seq 1 30); do
  if "$DOCKER" exec "$CONTENEDOR" python -c "
import urllib.request as u
print(u.urlopen('http://127.0.0.1:8000/health', timeout=2).read().decode().strip())" 2>/dev/null; then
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
"$DOCKER" exec "$CONTENEDOR" python -c "
import urllib.error, urllib.request as u
peticion = u.Request('http://127.0.0.1:8000/v1/jobs', data=b'{}', headers={'Content-Type': 'application/json'})
try:
    u.urlopen(peticion, timeout=5)
    raise SystemExit('error: se esperaba un 400')
except urllib.error.HTTPError as err:
    assert err.code == 400, err.code
print('petición no válida -> 400')"
inicio=$(date +%s)
"$DOCKER" stop -t 20 "$CONTENEDOR" >/dev/null
tardo=$(( $(date +%s) - inicio ))
echo "parada en ${tardo} s"
[ "$tardo" -lt 10 ] || { echo "error: el servidor tardó demasiado en parar" >&2; exit 1; }

printf '\nTodas las pruebas rápidas pasaron.\n'
