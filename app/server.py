#!/usr/bin/env python3
"""API HTTP de stable-audio-3-cpu. Solo usa la biblioteca estándar de Python.

Los trabajos se ejecutan de uno en uno. Cada uno lanza el CLI oficial como
subproceso, así la memoria de los modelos se libera al terminar.
Referencia de la API: docs/API.md
"""
from __future__ import annotations

import argparse
import collections
import hmac
import json
import os
import random
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

MODELS = {"sm-music": 120, "sm-sfx": 120, "medium": 380}  # modelo -> segundos máximos
DECODERS = ("same-s", "same-l")
FIELDS = ("prompt", "model", "decoder", "seconds", "steps", "seed", "cfg", "negative_prompt", "threads")
MAX_BODY = 64 * 1024
MAX_PROMPT = 2000
MAX_SEED = 2**31 - 1
ENTRYPOINT = str(Path(__file__).resolve().with_name("entrypoint.py"))


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, **extra):
        super().__init__(message)
        self.status, self.code, self.message, self.extra = status, code, message, extra


class Settings:
    """Configuración de la API, leída de variables de entorno."""

    def __init__(self, env=None):
        env = os.environ if env is None else env
        self.host = env.get("SA3_HOST", "0.0.0.0")
        self.port = int(env.get("SA3_PORT", "8000"))
        self.output_dir = Path(env.get("SA3_OUTPUT_DIR", "/salida"))
        self.token = env.get("SA3_API_TOKEN", "")
        self.max_queue = int(env.get("SA3_MAX_QUEUE", "8"))
        self.job_timeout = int(env.get("SA3_JOB_TIMEOUT", "1800"))
        self.keep_jobs = int(env.get("SA3_KEEP_JOBS", "200"))
        self.threads = int(env["SA3_THREADS"]) if env.get("SA3_THREADS") else None
        # SA3_CLI solo se usa en las pruebas, para sustituir el generador real.
        self.cli = shlex.split(env.get("SA3_CLI", "")) or [sys.executable, ENTRYPOINT]
        self.version = env.get("SA3_IMAGE_VERSION", "dev")
        self.sa3_ref = env.get("SA3_REF", "")
        self.quiet = False


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def bad(message: str) -> ApiError:
    return ApiError(400, "invalid_request", message)


def number(data: dict, key: str, default, low, high, integer: bool = False):
    value = data.get(key)
    if value is None:
        return default
    kind = int if integer else (int, float)
    if isinstance(value, bool) or not isinstance(value, kind) or not low <= value <= high:
        raise bad(f"'{key}' debe ser un {'entero' if integer else 'número'} entre {low} y {high}")
    return value


def text(data: dict, key: str, required: bool = False):
    value = data.get(key)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_PROMPT or "\x00" in value:
        raise bad(f"'{key}' debe ser un texto de 1 a {MAX_PROMPT} caracteres")
    return value.strip()


def choice(data: dict, key: str, options, default: str) -> str:
    value = data.get(key)
    if value is None:
        return default
    if not isinstance(value, str) or value not in options:
        raise bad(f"'{key}' debe ser uno de: {', '.join(options)}")
    return value


def validate(data, settings: Settings) -> dict:
    """Comprueba el cuerpo de una petición y devuelve los parámetros completos."""
    if not isinstance(data, dict):
        raise bad("el cuerpo debe ser un objeto JSON")
    unknown = sorted(set(data) - set(FIELDS))
    if unknown:
        raise bad(f"campos desconocidos: {', '.join(unknown)}. Admitidos: {', '.join(FIELDS)}")
    model = choice(data, "model", MODELS, "sm-music")
    return {
        "prompt": text(data, "prompt", required=True),
        "model": model,
        "decoder": choice(data, "decoder", DECODERS, "same-s"),
        "seconds": number(data, "seconds", 30, 1, MODELS[model]),
        "steps": number(data, "steps", 8, 1, 100, integer=True),
        "seed": number(data, "seed", random.randint(0, MAX_SEED), 0, MAX_SEED, integer=True),
        "cfg": number(data, "cfg", 1.0, 0, 20),
        "negative_prompt": text(data, "negative_prompt"),
        "threads": number(data, "threads", settings.threads, 1, 256, integer=True),
    }


def command(settings: Settings, params: dict, out: Path) -> list[str]:
    """Línea de órdenes del CLI oficial para un trabajo."""
    argv = [
        *settings.cli,
        "--dit", params["model"],
        "--decoder", params["decoder"],
        "--seconds", str(params["seconds"]),
        "--steps", str(params["steps"]),
        "--seed", str(params["seed"]),
        "--cfg", str(params["cfg"]),
        "--out", str(out),
        # Con "=" el texto nunca se interpreta como otra opción, aunque empiece por "-".
        f"--prompt={params['prompt']}",
    ]
    if params["negative_prompt"]:
        argv.append(f"--negative-prompt={params['negative_prompt']}")
    if params["threads"]:
        argv += ["--threads", str(params["threads"])]
    return argv


class JobManager:
    """Cola de trabajos con un único hilo que los ejecuta en orden de llegada."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.jobs: collections.OrderedDict[str, dict] = collections.OrderedDict()
        self.pending: collections.deque[dict] = collections.deque()
        self.lock = threading.Condition()
        self.running: dict | None = None
        self.process: subprocess.Popen | None = None
        self.stopping = False
        threading.Thread(target=self._loop, name="sa3-trabajos", daemon=True).start()

    def submit(self, params: dict) -> dict:
        job_id = time.strftime("%Y%m%d-%H%M%S", time.gmtime()) + "-" + secrets.token_hex(3)
        job = {
            "id": job_id,
            "status": "queued",
            "created_at": now(),
            "started_at": None,
            "finished_at": None,
            "elapsed_seconds": None,
            "params": params,
            "file": f"sa3-{job_id}.wav",
            "error": None,
            "_done": threading.Event(),
        }
        with self.lock:
            if len(self.pending) >= self.settings.max_queue:
                raise ApiError(429, "queue_full", "la cola está llena; inténtalo más tarde")
            self.jobs[job_id] = job
            self.pending.append(job)
            self.lock.notify()
        return job

    def get(self, job_id: str) -> dict:
        with self.lock:
            job = self.jobs.get(job_id)
        if job is None:
            raise ApiError(404, "not_found", f"no existe el trabajo {job_id}")
        return job

    def view(self, job: dict) -> dict:
        with self.lock:
            public = {k: v for k, v in job.items() if not k.startswith("_")}
        public["audio_url"] = f"/v1/jobs/{job['id']}/audio" if public["status"] == "done" else None
        return public

    def list(self) -> list[dict]:
        with self.lock:
            jobs = list(self.jobs.values())
        return [self.view(job) for job in reversed(jobs)]

    def stats(self) -> dict:
        with self.lock:
            return {"running": self.running is not None, "queued": len(self.pending)}

    def stop(self) -> None:
        with self.lock:
            self.stopping = True
            process = self.process
            self.lock.notify_all()
        if process and process.poll() is None:
            process.terminate()

    def _loop(self) -> None:
        while True:
            with self.lock:
                while not self.pending and not self.stopping:
                    self.lock.wait()
                if self.stopping:
                    return
                job = self.pending.popleft()
                job["status"], job["started_at"] = "running", now()
                self.running = job
            started = time.monotonic()
            try:
                error = self._run(job)
            except Exception as exc:  # un fallo inesperado no debe parar la cola
                error = {"code": "generation_failed", "message": f"error interno: {exc!r}", "log_tail": []}
            with self.lock:
                job["status"] = "error" if error else "done"
                job["error"] = error
                job["finished_at"] = now()
                job["elapsed_seconds"] = round(time.monotonic() - started, 1)
                self.running = self.process = None
                finished = [k for k, v in self.jobs.items() if v["status"] in ("done", "error")]
                for key in finished[: max(0, len(self.jobs) - self.settings.keep_jobs)]:
                    del self.jobs[key]
            job["_done"].set()

    def _run(self, job: dict) -> dict | None:
        """Ejecuta un trabajo. Devuelve None si fue bien o un diccionario con el error."""
        out = self.settings.output_dir / job["file"]
        tail: collections.deque[str] = collections.deque(maxlen=30)
        process = subprocess.Popen(
            command(self.settings, job["params"], out),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        )
        with self.lock:
            self.process = process

        def pump() -> None:
            for line in process.stdout:
                if line.strip():
                    tail.append(line.rstrip())
                if not self.settings.quiet:
                    sys.stdout.write(line)

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        try:
            code = process.wait(timeout=self.settings.job_timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            code = None
        reader.join(timeout=5)
        process.stdout.close()

        if code == 0 and out.is_file() and out.stat().st_size > 44:
            return None
        if code is None:
            error = ("timeout", f"el trabajo superó el límite de {self.settings.job_timeout} s")
        elif code == -signal.SIGKILL:
            error = ("out_of_memory", "el sistema mató al generador, casi siempre por falta de memoria; "
                                      "arranca el contenedor con SA3_LOW_MEMORY=1 o libera memoria")
        elif code == 0:
            error = ("generation_failed", "el generador terminó sin escribir el archivo de audio")
        else:
            error = ("generation_failed", f"el generador terminó con el código {code}")
        return {"code": error[0], "message": error[1], "log_tail": list(tail)}


def index(settings: Settings) -> dict:
    return {
        "name": "stable-audio-3-cpu",
        "version": settings.version,
        "sa3_ref": settings.sa3_ref,
        "auth_required": bool(settings.token),
        "endpoints": {
            "GET /health": "estado del servicio; no pide token",
            "POST /v1/generate": "genera y devuelve el WAV en la misma respuesta",
            "POST /v1/jobs": "encola un trabajo y responde al instante",
            "GET /v1/jobs": "lista los trabajos, del más reciente al más antiguo",
            "GET /v1/jobs/{id}": "estado de un trabajo",
            "GET /v1/jobs/{id}/audio": "descarga el WAV de un trabajo terminado",
        },
        "parameters": {
            "prompt": {"type": "string", "required": True, "max_length": MAX_PROMPT},
            "model": {"type": "string", "default": "sm-music", "max_seconds": MODELS},
            "decoder": {"type": "string", "default": "same-s", "options": list(DECODERS)},
            "seconds": {"type": "number", "default": 30, "min": 1},
            "steps": {"type": "integer", "default": 8, "min": 1, "max": 100},
            "seed": {"type": "integer", "default": "aleatoria", "min": 0, "max": MAX_SEED},
            "cfg": {"type": "number", "default": 1.0, "min": 0, "max": 20},
            "negative_prompt": {"type": "string", "default": None, "max_length": MAX_PROMPT},
            "threads": {"type": "integer", "default": settings.threads, "min": 1, "max": 256},
        },
    }


class Handler(BaseHTTPRequestHandler):
    def version_string(self):
        return "stable-audio-3-cpu"

    def log_message(self, format, *args):
        if not self.server.settings.quiet:
            super().log_message(format, *args)

    def _handle(self) -> None:
        try:
            self._route(self.command)
        except ApiError as err:
            self._send_error(err)
        except (BrokenPipeError, ConnectionResetError):
            pass  # el cliente cerró la conexión; el trabajo sigue y el archivo queda guardado
        except Exception as exc:
            self.log_error("error interno: %r", exc)
            self._send_error(ApiError(500, "internal_error", "error interno del servidor"))

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _handle

    def _route(self, method: str) -> None:
        path = urlsplit(self.path).path.rstrip("/") or "/"
        manager, settings = self.server.manager, self.server.settings
        if path == "/health":
            self._allow(method, "GET")
            return self._send_json(200, {"status": "ok", "version": settings.version, **manager.stats()})
        self._authorize()
        if path == "/":
            self._allow(method, "GET")
            return self._send_json(200, index(settings))
        if path == "/v1/jobs":
            self._allow(method, "GET", "POST")
            if method == "GET":
                return self._send_json(200, {"jobs": manager.list()})
            job = manager.submit(validate(self._read_json(), settings))
            return self._send_json(202, manager.view(job), {"Location": f"/v1/jobs/{job['id']}"})
        if path == "/v1/generate":
            self._allow(method, "POST")
            job = manager.submit(validate(self._read_json(), settings))
            job["_done"].wait()
            return self._send_audio(job, failure_status=500)
        match = re.fullmatch(r"/v1/jobs/([^/]+)(/audio)?", path)
        if match:
            self._allow(method, "GET")
            job = manager.get(match.group(1))
            if match.group(2):
                return self._send_audio(job, failure_status=409)
            return self._send_json(200, manager.view(job))
        raise ApiError(404, "not_found", f"ruta desconocida: {path}")

    def _allow(self, method: str, *allowed: str) -> None:
        if method not in allowed:
            names = ", ".join(allowed)
            raise ApiError(405, "method_not_allowed", f"esta ruta solo admite {names}", allow=names)

    def _authorize(self) -> None:
        token = self.server.settings.token
        given = self.headers.get("Authorization", "")
        if token and not hmac.compare_digest(given.encode(), f"Bearer {token}".encode()):
            raise ApiError(401, "unauthorized", "falta la cabecera 'Authorization: Bearer <token>' o el token no es válido")

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise ApiError(411, "length_required", "falta la cabecera Content-Length") from None
        if not 0 <= length <= MAX_BODY:
            raise ApiError(413, "too_large", f"el cuerpo no puede pasar de {MAX_BODY} bytes")
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except ValueError:
            raise ApiError(400, "invalid_json", "el cuerpo no es JSON válido") from None

    def _send_json(self, status: int, payload: dict, headers: dict | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, err: ApiError) -> None:
        extra = dict(err.extra)
        headers = {}
        if err.status == 401:
            headers["WWW-Authenticate"] = "Bearer"
        if err.status == 405:
            headers["Allow"] = extra.pop("allow")
        if err.status == 429:
            headers["Retry-After"] = "30"
        try:
            self._send_json(err.status, {"error": {"code": err.code, "message": err.message, **extra}}, headers)
        except OSError:
            pass

    def _send_audio(self, job: dict, failure_status: int) -> None:
        public = self.server.manager.view(job)
        if public["status"] in ("queued", "running"):
            raise ApiError(409, "not_ready", f"el trabajo está en estado '{public['status']}'", job_id=job["id"])
        if public["status"] == "error":
            error = public["error"]
            status = 504 if error["code"] == "timeout" and failure_status == 500 else failure_status
            raise ApiError(status, error["code"], error["message"], job_id=job["id"], log_tail=error["log_tail"])
        try:
            audio = open(self.server.settings.output_dir / job["file"], "rb")
        except OSError:
            raise ApiError(404, "file_missing", "el archivo ya no está en la carpeta de salida", job_id=job["id"]) from None
        with audio:
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(os.fstat(audio.fileno()).st_size))
            self.send_header("Content-Disposition", f'attachment; filename="{job["file"]}"')
            self.send_header("X-SA3-Job-Id", job["id"])
            self.send_header("X-SA3-Seed", str(job["params"]["seed"]))
            self.end_headers()
            shutil.copyfileobj(audio, self.wfile)


def create_server(settings: Settings) -> ThreadingHTTPServer:
    settings.output_dir.mkdir(parents=True, exist_ok=True)
    probe = settings.output_dir / f".sa3-{os.getpid()}.tmp"
    probe.write_bytes(b"")  # falla ya si la carpeta de salida no se puede escribir
    probe.unlink()
    httpd = ThreadingHTTPServer((settings.host, settings.port), Handler)
    httpd.settings = settings
    httpd.manager = JobManager(settings)
    return httpd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="serve", description="API HTTP de stable-audio-3-cpu")
    parser.add_argument("--host", help="dirección de escucha (por defecto SA3_HOST o 0.0.0.0)")
    parser.add_argument("--port", type=int, help="puerto (por defecto SA3_PORT u 8000)")
    args = parser.parse_args(argv)
    settings = Settings()
    settings.host = args.host or settings.host
    settings.port = args.port or settings.port
    try:
        httpd = create_server(settings)
    except OSError as exc:
        print(f"error: no se pudo arrancar la API: {exc}", file=sys.stderr)
        print(f"Comprueba que {settings.output_dir} se puede escribir y que el puerto {settings.port} está libre.",
              file=sys.stderr)
        return 1

    def stop(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    print(f"API de stable-audio-3-cpu {settings.version} en http://{settings.host}:{settings.port} "
          f"(salida: {settings.output_dir}; token: {'sí' if settings.token else 'no'})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("Parando la API.", flush=True)
    finally:
        httpd.manager.stop()
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
