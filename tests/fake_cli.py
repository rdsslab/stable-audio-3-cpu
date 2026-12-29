#!/usr/bin/env python3
"""Generador de mentira para las pruebas: escribe un WAV corto sin usar modelos.

Acepta las mismas opciones que la API le pasa al CLI oficial. Palabras clave
en el prompt: FALLA (termina con código 3), LENTO (tarda 1,5 s) y
MATAR (muere con SIGKILL, como cuando falta memoria).
"""
import argparse
import json
import os
import signal
import sys
import time
import wave

parser = argparse.ArgumentParser(allow_abbrev=False)
for flag in ("--dit", "--decoder", "--prompt", "--negative-prompt", "--out"):
    parser.add_argument(flag)
for flag in ("--seconds", "--cfg"):
    parser.add_argument(flag, type=float)
for flag in ("--steps", "--seed", "--threads"):
    parser.add_argument(flag, type=int)
args = parser.parse_args()

print(f"generador de prueba: semilla {args.seed}", flush=True)
if "FALLA" in args.prompt:
    print("fallo provocado", flush=True)
    sys.exit(3)
if "MATAR" in args.prompt:
    os.kill(os.getpid(), signal.SIGKILL)
if "LENTO" in args.prompt:
    time.sleep(1.5)

with wave.open(args.out, "wb") as wav:
    wav.setnchannels(2)
    wav.setsampwidth(2)
    wav.setframerate(44100)
    wav.writeframes(b"\x00\x01\x00\x01" * 4410)  # 0,1 s
with open(args.out + ".json", "w", encoding="utf-8") as registro:
    json.dump(vars(args), registro)
