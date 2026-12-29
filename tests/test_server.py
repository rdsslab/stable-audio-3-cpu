"""Pruebas de la API HTTP con un generador de mentira (no descarga ni usa modelos).

    python -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

AQUI = Path(__file__).resolve().parent
for carpeta in (AQUI.parent / "app", Path("/opt/app")):
    if (carpeta / "server.py").is_file():
        sys.path.insert(0, str(carpeta))
        break
import server  # noqa: E402


class Base(unittest.TestCase):
    OPCIONES = {}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        entorno = {
            "SA3_HOST": "127.0.0.1",
            "SA3_PORT": "0",
            "SA3_OUTPUT_DIR": self.tmp.name,
            "SA3_CLI": f"{sys.executable} {AQUI / 'fake_cli.py'}",
            **self.OPCIONES,
        }
        ajustes = server.Settings(entorno)
        ajustes.quiet = True
        self.httpd = server.create_server(ajustes)
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.addCleanup(self.httpd.manager.stop)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def pedir(self, metodo, ruta, cuerpo=None, cabeceras=None, crudo=None):
        """Devuelve (estado, cabeceras, cuerpo); el cuerpo ya viene como dict si es JSON."""
        datos = crudo if crudo is not None else (None if cuerpo is None else json.dumps(cuerpo).encode())
        peticion = urllib.request.Request(self.url + ruta, data=datos, method=metodo, headers=cabeceras or {})
        try:
            respuesta = urllib.request.urlopen(peticion, timeout=30)
        except urllib.error.HTTPError as err:
            respuesta = err
        with respuesta:
            contenido = respuesta.read()
            if respuesta.headers.get("Content-Type", "").startswith("application/json"):
                contenido = json.loads(contenido)
            return respuesta.status, respuesta.headers, contenido

    def esperar(self, trabajo):
        for _ in range(200):
            estado, _, datos = self.pedir("GET", f"/v1/jobs/{trabajo}")
            self.assertEqual(estado, 200)
            if datos["status"] in ("done", "error"):
                return datos
            time.sleep(0.05)
        self.fail("el trabajo no terminó")


class Api(Base):
    def test_health_e_indice(self):
        estado, _, datos = self.pedir("GET", "/health")
        self.assertEqual((estado, datos["status"], datos["running"], datos["queued"]), (200, "ok", False, 0))
        estado, _, datos = self.pedir("GET", "/")
        self.assertEqual(estado, 200)
        self.assertIn("POST /v1/generate", datos["endpoints"])
        self.assertFalse(datos["auth_required"])

    def test_generar_devuelve_wav(self):
        estado, cabeceras, audio = self.pedir("POST", "/v1/generate", {"prompt": "piano", "seed": 7, "seconds": 20})
        self.assertEqual(estado, 200)
        self.assertEqual(cabeceras["Content-Type"], "audio/wav")
        self.assertEqual(cabeceras["X-SA3-Seed"], "7")
        self.assertEqual(audio[:4], b"RIFF")
        guardado = Path(self.tmp.name) / f"sa3-{cabeceras['X-SA3-Job-Id']}.wav"
        self.assertEqual(guardado.read_bytes(), audio)

    def test_trabajo_asincrono(self):
        estado, cabeceras, trabajo = self.pedir("POST", "/v1/jobs", {"prompt": "LENTO ambient"})
        self.assertEqual(estado, 202)
        self.assertIn(trabajo["status"], ("queued", "running"))
        self.assertEqual(cabeceras["Location"], f"/v1/jobs/{trabajo['id']}")
        self.assertIsNone(trabajo["audio_url"])
        estado, _, datos = self.pedir("GET", f"/v1/jobs/{trabajo['id']}/audio")
        self.assertEqual((estado, datos["error"]["code"]), (409, "not_ready"))
        final = self.esperar(trabajo["id"])
        self.assertEqual(final["status"], "done")
        self.assertGreaterEqual(final["elapsed_seconds"], 1.5)
        estado, _, audio = self.pedir("GET", final["audio_url"])
        self.assertEqual((estado, audio[:4]), (200, b"RIFF"))
        estado, _, lista = self.pedir("GET", "/v1/jobs")
        self.assertEqual([t["id"] for t in lista["jobs"]], [trabajo["id"]])

    def test_valores_por_defecto_y_argumentos(self):
        _, _, trabajo = self.pedir("POST", "/v1/jobs", {"prompt": "  --out /etc/passwd  "})
        final = self.esperar(trabajo["id"])
        self.assertEqual(final["status"], "done")
        p = final["params"]
        self.assertEqual((p["model"], p["decoder"], p["seconds"], p["steps"], p["cfg"]), ("sm-music", "same-s", 30, 8, 1.0))
        self.assertTrue(0 <= p["seed"] <= server.MAX_SEED)
        usados = json.loads((Path(self.tmp.name) / (final["file"] + ".json")).read_text())
        self.assertEqual(usados["prompt"], "--out /etc/passwd")
        self.assertEqual(usados["out"], str(Path(self.tmp.name) / final["file"]))
        self.assertEqual((usados["dit"], usados["seed"], usados["threads"]), ("sm-music", p["seed"], None))

    def test_todos_los_parametros(self):
        cuerpo = {"prompt": "lluvia", "model": "sm-sfx", "decoder": "same-l", "seconds": 12.5, "steps": 4,
                  "seed": 99, "cfg": 3, "negative_prompt": "-voces", "threads": 2}
        _, _, trabajo = self.pedir("POST", "/v1/jobs", cuerpo)
        final = self.esperar(trabajo["id"])
        usados = json.loads((Path(self.tmp.name) / (final["file"] + ".json")).read_text())
        esperado = {"dit": "sm-sfx", "decoder": "same-l", "seconds": 12.5, "steps": 4, "seed": 99, "cfg": 3.0,
                    "negative_prompt": "-voces", "threads": 2, "prompt": "lluvia"}
        self.assertEqual({k: usados[k] for k in esperado}, esperado)

    def test_peticiones_no_validas(self):
        casos = [
            {},
            [],
            {"prompt": ""},
            {"prompt": 5},
            {"prompt": "x" * 2001},
            {"prompt": "a\u0000b"},
            {"prompt": "ok", "segundos": 10},
            {"prompt": "ok", "model": "grande"},
            {"prompt": "ok", "decoder": "otro"},
            {"prompt": "ok", "seconds": 0},
            {"prompt": "ok", "seconds": 121},
            {"prompt": "ok", "seconds": "30"},
            {"prompt": "ok", "seconds": True},
            {"prompt": "ok", "steps": 2.5},
            {"prompt": "ok", "seed": -1},
            {"prompt": "ok", "cfg": 21},
            {"prompt": "ok", "negative_prompt": 3},
            {"prompt": "ok", "threads": 0},
        ]
        for cuerpo in casos:
            with self.subTest(cuerpo=cuerpo):
                estado, _, datos = self.pedir("POST", "/v1/jobs", cuerpo)
                self.assertEqual((estado, datos["error"]["code"]), (400, "invalid_request"))
        estado, _, datos = self.pedir("POST", "/v1/jobs", {"prompt": "ok", "model": "medium", "seconds": 121})
        self.assertEqual(estado, 202)
        estado, _, datos = self.pedir("POST", "/v1/generate", crudo=b"{mal")
        self.assertEqual((estado, datos["error"]["code"]), (400, "invalid_json"))
        estado, _, datos = self.pedir("POST", "/v1/jobs", crudo=b" " * (server.MAX_BODY + 1))
        self.assertEqual((estado, datos["error"]["code"]), (413, "too_large"))

    def test_rutas_y_metodos(self):
        self.assertEqual(self.pedir("GET", "/nada")[0], 404)
        self.assertEqual(self.pedir("GET", "/v1/jobs/20260101-000000-abcdef")[0], 404)
        self.assertEqual(self.pedir("GET", "/v1/jobs/..%2F..%2Fetc%2Fpasswd/audio")[0], 404)
        estado, cabeceras, datos = self.pedir("GET", "/v1/generate")
        self.assertEqual((estado, cabeceras["Allow"], datos["error"]["code"]), (405, "POST", "method_not_allowed"))
        self.assertEqual(self.pedir("POST", "/health", {})[0], 405)
        for metodo in ("PUT", "PATCH", "DELETE"):
            with self.subTest(metodo=metodo):
                estado, cabeceras, datos = self.pedir(metodo, "/v1/jobs", {"prompt": "x"})
                self.assertEqual((estado, cabeceras["Allow"], datos["error"]["code"]),
                                 (405, "GET, POST", "method_not_allowed"))
        self.assertEqual(self.pedir("GET", "/v1/jobs")[2], {"jobs": []})

    def test_fallo_del_generador(self):
        estado, _, datos = self.pedir("POST", "/v1/generate", {"prompt": "FALLA"})
        self.assertEqual((estado, datos["error"]["code"]), (500, "generation_failed"))
        self.assertIn("fallo provocado", datos["error"]["log_tail"])
        trabajo = datos["error"]["job_id"]
        final = self.esperar(trabajo)
        self.assertEqual((final["status"], final["audio_url"]), ("error", None))
        estado, _, datos = self.pedir("GET", f"/v1/jobs/{trabajo}/audio")
        self.assertEqual((estado, datos["error"]["code"]), (409, "generation_failed"))
        # La cola sigue funcionando después de un fallo.
        self.assertEqual(self.pedir("POST", "/v1/generate", {"prompt": "sigue"})[0], 200)

    def test_generador_matado(self):
        estado, _, datos = self.pedir("POST", "/v1/generate", {"prompt": "MATAR"})
        self.assertEqual((estado, datos["error"]["code"]), (500, "out_of_memory"))
        self.assertIn("SA3_LOW_MEMORY", datos["error"]["message"])

    def test_archivo_borrado(self):
        _, cabeceras, _ = self.pedir("POST", "/v1/generate", {"prompt": "uno"})
        trabajo = cabeceras["X-SA3-Job-Id"]
        os.remove(Path(self.tmp.name) / f"sa3-{trabajo}.wav")
        estado, _, datos = self.pedir("GET", f"/v1/jobs/{trabajo}/audio")
        self.assertEqual((estado, datos["error"]["code"]), (404, "file_missing"))


class ColaLlena(Base):
    OPCIONES = {"SA3_MAX_QUEUE": "1"}

    def test_cola_llena(self):
        estados = [self.pedir("POST", "/v1/jobs", {"prompt": "LENTO"}) for _ in range(4)]
        codigos = [e[0] for e in estados]
        self.assertEqual(codigos[0], 202)
        self.assertIn(429, codigos)
        rechazo = estados[codigos.index(429)]
        self.assertEqual((rechazo[1]["Retry-After"], rechazo[2]["error"]["code"]), ("30", "queue_full"))
        self.assertTrue(self.pedir("GET", "/health")[2]["running"])


class ConToken(Base):
    OPCIONES = {"SA3_API_TOKEN": "secreto", "SA3_THREADS": "3"}

    def test_token(self):
        self.assertEqual(self.pedir("GET", "/health")[0], 200)
        estado, cabeceras, datos = self.pedir("GET", "/v1/jobs")
        self.assertEqual((estado, cabeceras["WWW-Authenticate"], datos["error"]["code"]), (401, "Bearer", "unauthorized"))
        self.assertEqual(self.pedir("POST", "/v1/jobs", {"prompt": "x"}, {"Authorization": "Bearer otro"})[0], 401)
        ok = {"Authorization": "Bearer secreto"}
        estado, _, datos = self.pedir("GET", "/", cabeceras=ok)
        self.assertEqual((estado, datos["auth_required"]), (200, True))
        estado, _, trabajo = self.pedir("POST", "/v1/jobs", {"prompt": "x"}, ok)
        self.assertEqual((estado, trabajo["params"]["threads"]), (202, 3))


class TiempoLimite(Base):
    OPCIONES = {"SA3_JOB_TIMEOUT": "1"}

    def test_tiempo_limite(self):
        estado, _, datos = self.pedir("POST", "/v1/generate", {"prompt": "LENTO"})
        self.assertEqual((estado, datos["error"]["code"]), (504, "timeout"))


if __name__ == "__main__":
    unittest.main()
