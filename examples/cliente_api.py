#!/usr/bin/env python3
"""Cliente de ejemplo de la API: encola un trabajo, espera y descarga el WAV.

Solo usa la biblioteca estándar de Python 3.

    python3 examples/cliente_api.py --prompt "Genre: Lo-Fi Hip Hop, mellow piano, 85 BPM" \
        --seconds 60 --out pista.wav
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request


def pedir(url, token, cuerpo=None):
    cabeceras = {"Content-Type": "application/json"}
    if token:
        cabeceras["Authorization"] = f"Bearer {token}"
    datos = None if cuerpo is None else json.dumps(cuerpo).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=datos, headers=cabeceras), timeout=60) as r:
            return r.read()
    except urllib.error.HTTPError as err:
        sys.exit(f"error {err.code}: {err.read().decode()}")
    except urllib.error.URLError as err:
        sys.exit(f"error: no se pudo conectar con {url}: {err.reason}")


def main():
    ap = argparse.ArgumentParser(description="Genera audio con la API de stable-audio-3-cpu")
    ap.add_argument("--url", default="http://127.0.0.1:8000", help="dirección de la API")
    ap.add_argument("--token", default="", help="valor de SA3_API_TOKEN, si el servidor lo usa")
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--model", default="sm-music", choices=["sm-music", "sm-sfx", "medium"])
    ap.add_argument("--out", default="pista.wav", help="archivo donde guardar el WAV")
    args = ap.parse_args()

    cuerpo = {"prompt": args.prompt, "seconds": args.seconds, "model": args.model}
    if args.seed is not None:
        cuerpo["seed"] = args.seed
    trabajo = json.loads(pedir(f"{args.url}/v1/jobs", args.token, cuerpo))
    print(f"trabajo {trabajo['id']} en cola (semilla {trabajo['params']['seed']})")

    while trabajo["status"] in ("queued", "running"):
        time.sleep(2)
        trabajo = json.loads(pedir(f"{args.url}/v1/jobs/{trabajo['id']}", args.token))
    if trabajo["status"] != "done":
        sys.exit(f"el trabajo falló: {json.dumps(trabajo['error'], ensure_ascii=False, indent=2)}")

    audio = pedir(args.url + trabajo["audio_url"], args.token)
    with open(args.out, "wb") as archivo:
        archivo.write(audio)
    print(f"{args.out}: {len(audio) / 1e6:.1f} MB en {trabajo['elapsed_seconds']} s")


if __name__ == "__main__":
    main()
