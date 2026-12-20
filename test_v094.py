"""Pruebas de la 0.94: verificar que LaZoo envió un reporte y comprobarlo en la base."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import avisar  # noqa: E402
import lazo  # noqa: E402
import pcapc  # noqa: E402
import reportar  # noqa: E402

ROOT = Path(__file__).resolve().parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
MESA = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")

VIDEO = "abcdefghijk"
UUID = "aa" * 32


class Reloj:
    def __init__(self) -> None:
        self.t = 2000.0

    def __call__(self) -> float:
        return self.t

    def avanza(self, s: float) -> None:
        self.t += s


def motor(posts=None, gets=None, post_res=None, get_fn=None, ruta=None, reloj=None, foto=None):
    posts = posts if posts is not None else []
    gets = gets if gets is not None else []
    foto = foto if foto is not None else {
        "video": VIDEO, "titulo": "Vídeo de prueba", "pos": 12.0, "duracion": 300.0,
    }

    def _post(url, payload, query):
        posts.append({"url": url, "payload": payload, "query": query})
        if post_res is not None:
            return post_res
        return [{"UUID": UUID}]

    def _get(url, query):
        gets.append({"url": url, "query": query})
        if get_fn is not None:
            return get_fn(url, query)
        return {}

    r = reportar.Reportes(
        file=ruta,
        fetch=lambda _vid: [],
        post=_post,
        get=_get,
        foto=lambda: dict(foto),
        clock=(reloj or Reloj()),
    )
    return r, posts, gets


def uid_de(ruta: Path) -> str:
    return reportar._leer(ruta)["user_id"]


class VersionYPrivacidad(unittest.TestCase):
    def test_version_apk_y_novedad(self):
        self.assertEqual(lazo.VERSION, "0.104")
        self.assertEqual(pcapc.VERSION, "0.104")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.104")
        self.assertEqual(reportar.AGENTE, "LaZoo/0.104")
        self.assertEqual(avisar.AGENTE, "LaZoo/0.104")
        self.assertTrue(README.startswith("# LaZoo 0.104"))
        self.assertIn("Novedad 0.94", README)
        self.assertIn("Novedad 0.93", README)
        self.assertIn('const PAGE_VERSION = "0.104"', JS)
        self.assertIn('<p class="ver">0.104', MESA)
        self.assertIn("<title>LaZoo 0.104</title>", HTML)
        mani = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', mani)
        self.assertIn('android:versionCode="67"', mani)

    def test_interfaz_estado_y_boton_sin_id_privado(self):
        for blob, nombre in ((HTML, "html"), (MESA, "mesa"), (JS, "js"), (CSS, "css"), (README, "readme")):
            self.assertNotIn("user_id", blob, nombre)
            self.assertNotIn("userID", blob, nombre)
        self.assertIn("Comprobar", MESA)
        self.assertIn("Comprobar", JS)
        self.assertIn("cuerpoComprobar", MESA)
        self.assertIn("cuerpoComprobar", JS)
        self.assertIn("comprobarTrasEnvio", MESA)
        self.assertIn("comprobarTrasEnvio", JS)
        self.assertIn('accion: "comprobar"', MESA)
        self.assertIn('accion: "comprobar"', JS)
        self.assertIn("estado_texto", MESA)
        self.assertIn("estado_texto", JS)
        self.assertIn("Enviado", MESA)
        self.assertIn("LaZoo lo envió y SponsorBlock lo aceptó.", MESA)
        self.assertIn("LaZoo lo envió y SponsorBlock lo aceptó.", JS)
        self.assertIn("url_sb", MESA)
        self.assertIn("url_sb", JS)
        self.assertIn("https://sb.ltn.fi/video/", (ROOT / "reportar.py").read_text(encoding="utf-8"))
        self.assertIn("Ver en SB Browser", MESA)
        self.assertIn("Ver en SB Browser", JS)
        # Solo se comprueba al pulsar o justo tras un envío con UUID, no al arrancar todos.
        self.assertIn("if (!fila || !fila.uuid) return", MESA)
        self.assertIn("if (!fila || !fila.uuid) return", JS)
        self.assertNotIn('accion: "comprobar"', JS.split("function cargar(")[1].split("function accion(")[0])
        py = (ROOT / "reportar.py").read_text(encoding="utf-8")
        self.assertIn("API_INFO_TRAMO", py)
        self.assertIn("/api/segmentInfo", py)
        self.assertIn("MARGEN_COMPROBAR = 0.5", py)


class EnvioYComprobacion(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.ruta = self.dir / "reportes.json"

    def test_enviar_con_uuid_queda_enviado_y_sin_userid(self):
        r, posts, gets = motor(ruta=self.ruta)
        st = r.enviar({"inicio": 10, "fin": 25, "categoria": "sponsor", "confirmar": True})
        self.assertTrue(st["enviado"])
        self.assertEqual(st["aviso"], "Enviado a SponsorBlock. Gracias.")
        self.assertEqual(len(posts), 1)
        self.assertEqual(len(gets), 0)  # no comprueba solo al enviar
        fila = st["historial"][0]
        self.assertEqual(fila["uuid"], UUID)
        self.assertEqual(fila["estado"], "enviado")
        self.assertEqual(fila["estado_texto"], "Enviado")
        self.assertNotIn("comprobado_t", fila)
        self.assertEqual(fila["video"], VIDEO)
        self.assertEqual(fila["inicio"], 10.0)
        self.assertEqual(fila["fin"], 25.0)
        self.assertEqual(fila["url_sb"], "https://sb.ltn.fi/video/" + VIDEO)
        uid = uid_de(self.ruta)
        self.assertEqual(posts[0]["payload"]["userID"], uid)
        blob = json.dumps(st, ensure_ascii=False)
        self.assertNotIn(uid, blob)
        self.assertNotIn("user_id", st)
        self.assertNotIn("userID", st)
        guardado = reportar._leer(self.ruta)
        self.assertEqual(guardado["entradas"][0]["estado"], "enviado")
        self.assertEqual(guardado["user_id"], uid)

    def test_enviar_sin_uuid_sigue_siendo_enviado(self):
        # 0.95: sin UUID ni tramo en la base → «Enviado sin confirmar», no «Enviado».
        r, posts, _ = motor(ruta=self.ruta, post_res={})
        st = r.enviar({"inicio": 40, "fin": 55, "categoria": "intro", "confirmar": True})
        self.assertTrue(st["enviado"])
        fila = st["historial"][0]
        self.assertNotIn("uuid", fila)
        self.assertEqual(fila["estado"], "sin_confirmar")
        self.assertEqual(fila["estado_texto"], "Enviado sin confirmar")
        self.assertEqual(len(posts), 1)
        uid = uid_de(self.ruta)
        self.assertNotIn(uid, json.dumps(st, ensure_ascii=False))

    def test_comprobar_con_uuid_encontrado(self):
        reloj = Reloj()
        r, _posts, gets = motor(ruta=self.ruta, reloj=reloj)
        st = r.enviar({"inicio": 10, "fin": 25, "categoria": "sponsor", "confirmar": True})
        reloj.avanza(5)

        def get_fn(url, query):
            self.assertIn("segmentInfo", url)
            self.assertEqual(query, {"UUID": UUID})
            return [{"UUID": UUID, "videoID": VIDEO, "startTime": 10.0, "endTime": 25.0, "category": "sponsor"}]

        r.get = get_fn
        out = r.comprobar({"uuid": UUID, "t": st["historial"][0]["t"], "video": VIDEO})
        self.assertEqual(out["historial"][0]["estado"], "en_base")
        self.assertEqual(out["historial"][0]["estado_texto"], "En la base")
        self.assertEqual(out["historial"][0]["comprobado_t"], 2005.0)
        self.assertEqual(out["comprobado"]["estado"], "en_base")
        self.assertIn("aparece en la base", out["aviso"])
        guardado = reportar._leer(self.ruta)
        self.assertEqual(guardado["entradas"][0]["estado"], "en_base")
        self.assertEqual(guardado["entradas"][0]["comprobado_t"], 2005.0)
        self.assertNotIn("userID", json.dumps(out))
        self.assertNotIn(uid_de(self.ruta), json.dumps(out, ensure_ascii=False))
        # La petición no lleva el identificador privado.
        self.assertEqual(len(gets), 0)  # usamos r.get reasignado; comprobamos query arriba

    def test_comprobar_con_uuid_aun_no_aparece(self):
        r, _, _ = motor(ruta=self.ruta)
        r.enviar({"inicio": 10, "fin": 25, "categoria": "sponsor", "confirmar": True})

        def get_fn(url, query):
            self.assertIn("segmentInfo", url)
            return {}

        r.get = get_fn
        out = r.comprobar({"uuid": UUID, "video": VIDEO, "inicio": 10, "fin": 25, "categoria": "sponsor"})
        self.assertEqual(out["historial"][0]["estado"], "aun_no")
        self.assertEqual(out["historial"][0]["estado_texto"], "Aún no aparece")
        self.assertIn("Aún no aparece", out["aviso"])
        self.assertEqual(reportar._leer(self.ruta)["entradas"][0]["estado"], "aun_no")

    def test_comprobar_sin_uuid_por_rango(self):
        r, _, gets = motor(ruta=self.ruta, post_res={"ok": True})
        st = r.enviar({"inicio": 80, "fin": 95.2, "categoria": "selfpromo", "confirmar": True})
        self.assertNotIn("uuid", st["historial"][0])

        def get_fn(url, query):
            self.assertTrue(url.endswith("/api/skipSegments"))
            self.assertEqual(query["videoID"], VIDEO)
            self.assertIn("selfpromo", query["categories"])
            self.assertNotIn("userID", query)
            return [{
                "segment": [80.2, 95.0],
                "category": "selfpromo",
                "UUID": "bb" * 32,
                "actionType": "skip",
            }]

        r.get = get_fn
        out = r.comprobar({
            "t": st["historial"][0]["t"], "video": VIDEO,
            "inicio": 80, "fin": 95.2, "categoria": "selfpromo",
        })
        self.assertEqual(out["historial"][0]["estado"], "en_base")
        self.assertEqual(out["historial"][0]["uuid"], "bb" * 32)
        self.assertNotIn("userID", json.dumps(out))

    def test_comprobar_sin_uuid_no_encontrado(self):
        r, _, _ = motor(ruta=self.ruta, post_res={})
        r.enviar({"inicio": 80, "fin": 95, "categoria": "selfpromo", "confirmar": True})

        def get_fn(url, query):
            return [{"segment": [10.0, 20.0], "category": "sponsor", "UUID": "zz"}]

        r.get = get_fn
        out = r.comprobar({"video": VIDEO, "inicio": 80, "fin": 95, "categoria": "selfpromo"})
        self.assertEqual(out["historial"][0]["estado"], "aun_no")
        self.assertNotIn("uuid", out["historial"][0])

    def test_comprobar_error_de_red(self):
        r, _, _ = motor(ruta=self.ruta)
        r.enviar({"inicio": 10, "fin": 25, "categoria": "sponsor", "confirmar": True})

        def get_fn(url, query):
            raise ValueError("Sin red para hablar con SponsorBlock")

        r.get = get_fn
        out = r.comprobar({"uuid": UUID, "video": VIDEO, "inicio": 10, "fin": 25})
        self.assertEqual(out["historial"][0]["estado"], "error")
        self.assertEqual(out["historial"][0]["estado_texto"], "No se pudo comprobar")
        self.assertIn("No se pudo comprobar", out["aviso"])
        self.assertEqual(reportar._leer(self.ruta)["entradas"][0]["estado"], "error")

    def test_hacer_comprobar_y_status_publico(self):
        r, _, _ = motor(ruta=self.ruta)
        with mock.patch.object(reportar, "REPORTES", r):
            env = reportar.hacer({"accion": "enviar", "inicio": 10, "fin": 25,
                                  "categoria": "sponsor", "confirmar": True})
            self.assertTrue(env["enviado"])

            def get_fn(url, query):
                return [{"UUID": UUID, "startTime": 10, "endTime": 25, "category": "sponsor"}]

            r.get = get_fn
            out = reportar.hacer({"accion": "comprobar", "uuid": UUID, "video": VIDEO})
        self.assertEqual(out["historial"][0]["estado_texto"], "En la base")
        blob = json.dumps(out, ensure_ascii=False)
        self.assertNotIn("user_id", out)
        self.assertNotIn("userID", blob)
        self.assertNotIn(uid_de(self.ruta), blob)

    def test_casar_margen_y_entrada_antigua_sin_estado(self):
        self.assertIsNotNone(reportar.casar_tramo(
            [{"segment": [10.4, 24.6], "category": "sponsor", "UUID": "x"}],
            10.0, 25.0, "sponsor",
        ))
        self.assertIsNone(reportar.casar_tramo(
            [{"segment": [10.0, 25.0], "category": "intro", "UUID": "x"}],
            10.0, 25.0, "sponsor",
        ))
        self.assertIsNone(reportar.casar_tramo(
            [{"segment": [12.0, 25.0], "category": "sponsor", "UUID": "x"}],
            10.0, 25.0, "sponsor",
        ))
        data = {
            "user_id": reportar.nuevo_user_id(),
            "n": 1,
            "segundos": 15,
            "entradas": [{"t": 1, "video": VIDEO, "titulo": "x", "categoria": "sponsor",
                          "inicio": 10, "fin": 25, "seg": 15, "uuid": ""}],
        }
        fila = reportar.entrada_publica(data["entradas"][0])
        self.assertEqual(fila["estado"], "enviado")
        self.assertEqual(fila["estado_texto"], "Enviado")
        self.assertNotIn("user_id", fila)
        self.assertNotIn("userID", fila)


if __name__ == "__main__":
    unittest.main()
