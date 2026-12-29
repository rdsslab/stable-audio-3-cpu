#!/usr/bin/env python3
"""Punto de entrada de la imagen stable-audio-3-cpu.

Reparte entre la ayuda, la API HTTP y el CLI oficial de Stable Audio 3, al que
le pasa los argumentos sin tocarlos.
"""
from __future__ import annotations

import importlib
import os
import runpy
import sys
from importlib import metadata

SA3_DIR = os.environ.get("SA3_DIR", "/opt/sa3")
CLI = os.path.join(SA3_DIR, "scripts", "sa3_tflite.py")

AYUDA = """\
stable-audio-3-cpu: Stable Audio 3 en CPU, por línea de órdenes o por API HTTP.

Uso (después del nombre de la imagen):
  --dit sm-music --decoder same-s --seconds 60 --out pista.wav --prompt "..."
                 genera audio con el CLI oficial; los argumentos se pasan tal cual
  --help         todas las opciones del CLI oficial
  serve          arranca la API HTTP en el puerto 8000
  version        muestra las versiones y comprueba las dependencias

Carpetas:
  /data    modelos y cachés (monta un volumen: -v sa3-modelos:/data)
  /salida  archivos WAV generados (monta una carpeta: -v "$PWD":/salida)

Variables de entorno:
  SA3_LOW_MEMORY=1   el codificador de texto gasta menos memoria (puede ir más lento)
  HF_TOKEN           token de Hugging Face, opcional, para descargas con más límite
  SA3_API_TOKEN, SA3_THREADS, SA3_PORT, ...   opciones de la API (ver docs/API.md)
"""


def activo(valor: str) -> bool:
    return valor.strip().lower() in ("1", "true", "yes", "on", "si", "sí")


def version() -> int:
    print(f"stable-audio-3-cpu {os.environ.get('SA3_IMAGE_VERSION', 'dev')}")
    print(f"stable-audio-3 {os.environ.get('SA3_REF', 'desconocido')}")
    print(f"python {sys.version.split()[0]}")
    paquetes = (
        ("ai-edge-litert", "ai_edge_litert.interpreter"),
        ("numpy", "numpy"),
        ("sentencepiece", "sentencepiece"),
        ("soundfile", "soundfile"),
        ("huggingface_hub", "huggingface_hub"),
    )
    for paquete, modulo in paquetes:
        importlib.import_module(modulo)  # falla aquí si la dependencia está rota
        print(f"{paquete} {metadata.version(paquete)}")
    return 0


def poca_memoria() -> None:
    """Hace que el codificador de texto (T5Gemma) se cargue sin el delegado XNNPACK.

    En las pruebas, con XNNPACK esa etapa pasó de 1,4 GB de memoria y no cupo en
    una máquina de 2 GB; sin él sí cabe, y puede ir más lenta. El resto de los
    modelos se carga igual que siempre.
    """
    sys.path[:0] = [SA3_DIR, os.path.dirname(CLI)]
    try:
        from ai_edge_litert import interpreter as litert
        from models.defs import tflite_pipeline as pipeline

        original = pipeline.T5GemmaTFLite.__init__
        normal = pipeline._interp
        sin_delegados = litert.OpResolverType.BUILTIN_WITHOUT_DEFAULT_DELEGATES
    except (ImportError, AttributeError) as exc:
        sys.exit(f"error: SA3_LOW_MEMORY no funciona con esta versión del código oficial ({exc})")

    def interprete(path, threads=8):
        it = litert.Interpreter(
            model_path=str(path),
            num_threads=threads,
            experimental_op_resolver_type=sin_delegados,
        )
        it.allocate_tensors()
        return it

    def init(self, *args, **kwargs):
        pipeline._interp = interprete
        try:
            original(self, *args, **kwargs)
        finally:
            pipeline._interp = normal

    pipeline.T5GemmaTFLite.__init__ = init


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("ayuda", "help"):
        print(AYUDA, end="")
        return 0
    if argv[0] == "version":
        return version()
    if argv[0] == "serve":
        import server

        return server.main(argv[1:])
    if activo(os.environ.get("SA3_LOW_MEMORY", "")):
        poca_memoria()
        sys.argv = [CLI, *argv]
        runpy.run_path(CLI, run_name="__main__")
        return 0
    os.execv(sys.executable, [sys.executable, CLI, *argv])
    return 0  # no se alcanza: execv sustituye el proceso


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
