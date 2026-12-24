"""Pruebas de la 0.95: AT-SPI en el hilo de GLib y envíos a SponsorBlock confirmados."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import avisar  # noqa: E402
import lazo  # noqa: E402
import linux_yt  # noqa: E402
import pcapc  # noqa: E402
import reportar  # noqa: E402

ROOT = Path(__file__).resolve().parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
MESA = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")
BANDEJA = (ROOT / "bandeja_linux.py").read_text(encoding="utf-8")
LINUX_YT = (ROOT / "linux_yt.py").read_text(encoding="utf-8")

VIDEO = "abcdefghijk"
UUID = "aa" * 32


class Reloj:
    def __init__(self) -> None:
        self.t = 3000.0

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


class VersionYPanel(unittest.TestCase):
    def test_version_apk_y_novedad(self):
        self.assertEqual(lazo.VERSION, "0.114")
        self.assertEqual(pcapc.VERSION, "0.114")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.114")
        self.assertEqual(reportar.AGENTE, "LaZoo/0.114")
        self.assertEqual(avisar.AGENTE, "LaZoo/0.114")
        self.assertTrue(README.startswith("# LaZoo 0.114"))
        self.assertIn("Novedad 0.95", README)
        self.assertIn("Novedad 0.94", README)
        self.assertIn('const PAGE_VERSION = "0.114"', JS)
        self.assertIn('<p class="ver">0.114', MESA)
        self.assertIn("<title>LaZoo 0.114</title>", HTML)
        mani = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', mani)
        self.assertIn('android:versionCode="67"', mani)

    def test_panel_envia_video_y_estados(self):
        # 0.98: se refresca y se manda body.video = vid (el de ahora), no sb.st.video a ciegas.
        self.assertIn("body.video = vid", MESA)
        self.assertIn("body.duracion = st.duracion", MESA)
        self.assertIn("sin_confirmar", MESA)
        self.assertIn("Enviado sin confirmar", (ROOT / "reportar.py").read_text(encoding="utf-8"))
        self.assertIn("sin_confirmar", JS)
        self.assertIn("sin_confirmar", CSS)
        self.assertIn("Comprobar", MESA)
        for blob, nombre in ((HTML, "html"), (MESA, "mesa"), (JS, "js"), (CSS, "css"), (README, "readme")):
            self.assertNotIn("user_id", blob, nombre)
            self.assertNotIn("userID", blob, nombre)


class AtspiHilo(unittest.TestCase):
    def setUp(self):
        linux_yt.quitar_glib()
        # Reinicia el dedicado entre pruebas.
        with linux_yt._DEDICADO_LOCK:
            if linux_yt._DEDICADO_Q is not None:
                try:
                    linux_yt._DEDICADO_Q.put(None)
                except Exception:
                    pass
            linux_yt._DEDICADO_Q = None
            linux_yt._DEDICADO_T = None

    def tearDown(self):
        linux_yt.quitar_glib()

    def test_api_y_bandeja_registran_glib(self):
        self.assertIn("def registrar_glib", LINUX_YT)
        self.assertIn("def correr_atspi", LINUX_YT)
        self.assertIn("lazo-atspi", LINUX_YT)
        self.assertIn("linux_yt.registrar_glib(self.GLib)", BANDEJA)
        self.assertIn("linux_yt.quitar_glib()", BANDEJA)
        # Antes de start_server.
        self.assertLess(BANDEJA.index("registrar_glib"), BANDEJA.index("start_server()"))

    def test_correr_con_dispatcher_glib(self):
        hechos = []

        class GLib:
            @staticmethod
            def idle_add(fn):
                hechos.append(threading.get_ident())
                return fn()

        linux_yt.registrar_glib(GLib)
        self.assertTrue(linux_yt.hay_dispatcher_glib())
        out = linux_yt.correr_atspi(lambda: ("ok", threading.get_ident()))
        self.assertEqual(out[0], "ok")
        self.assertTrue(hechos)

    def test_correr_sin_dispatcher_usa_dedicado(self):
        self.assertFalse(linux_yt.hay_dispatcher_glib())
        hilo_llamada = threading.get_ident()
        out = linux_yt.correr_atspi(lambda: threading.get_ident())
        self.assertIsInstance(out, int)
        self.assertNotEqual(out, hilo_llamada)

    def test_linux_probe_con_y_sin_dispatcher(self):
        import test_v067

        p = test_v067.pagina()
        t = test_v067.T(p.raiz)
        l = linux_yt.Linux(arbol=t, sesiones=lambda: [], saltar=lambda *a: True,
                           espera=lambda _s: None)

        # Sin dispatcher GLib: hilo dedicado.
        linux_yt.quitar_glib()
        row = l.find_row()
        self.assertIsNotNone(row)
        self.assertEqual(row["id"], "atspi")
        self.assertIn("YouTube", row["title"])
        r = l.sigues("")
        self.assertTrue(r["ok"])
        self.assertTrue(r["pulsado"])
        self.assertTrue(r["verificado"])
        self.assertEqual(p.si.pulsado, 1)

        # Con dispatcher GLib (idle_add síncrono): mismos diccionarios.
        p2 = test_v067.pagina()
        t2 = test_v067.T(p2.raiz)
        l2 = linux_yt.Linux(arbol=t2, sesiones=lambda: [], saltar=lambda *a: True,
                            espera=lambda _s: None)

        class GLib:
            @staticmethod
            def idle_add(fn):
                return fn()

        linux_yt.registrar_glib(GLib)
        self.assertTrue(linux_yt.hay_dispatcher_glib())
        row2 = l2.find_row()
        self.assertIsNotNone(row2)
        self.assertIn("YouTube", row2["title"])
        r2 = l2.sigues("")
        self.assertTrue(r2["pulsado"])
        self.assertTrue(r2["verificado"])
        an = l2.anuncios("")
        self.assertTrue(an["ok"])
        self.assertTrue(an["pulsado"])
        url_res = l2.orden(json.dumps({"c": "url"}))
        self.assertTrue(url_res.get("ok", True))
        self.assertIn("youtube.com/watch", url_res.get("url") or "")
        linux_yt.quitar_glib()


class EnvioConfirmado(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.ruta = self.dir / "reportes.json"

    def test_enviar_con_uuid_aceptado(self):
        r, posts, gets = motor(ruta=self.ruta)
        st = r.enviar({"inicio": 10, "fin": 25, "categoria": "sponsor", "confirmar": True})
        self.assertTrue(st["enviado"])
        self.assertEqual(st["aviso"], reportar.AVISO_ENVIADO)
        self.assertEqual(st["historial"][0]["estado"], "enviado")
        self.assertEqual(st["historial"][0]["uuid"], UUID)
        self.assertEqual(len(gets), 0)
        self.assertEqual(len(posts), 1)
        uid = reportar._leer(self.ruta)["user_id"]
        self.assertNotIn(uid, json.dumps(st, ensure_ascii=False))

    def test_enviar_sin_uuid_confirma_por_base(self):
        def get_fn(url, query):
            self.assertTrue(url.endswith("/api/skipSegments"))
            return [{"segment": [10.0, 25.0], "category": "sponsor", "UUID": "bb" * 32}]

        r, posts, gets = motor(ruta=self.ruta, post_res={}, get_fn=get_fn)
        st = r.enviar({"inicio": 10, "fin": 25, "categoria": "sponsor", "confirmar": True})
        self.assertTrue(st["enviado"])
        self.assertEqual(st["historial"][0]["estado"], "enviado")
        self.assertEqual(st["historial"][0]["uuid"], "bb" * 32)
        self.assertEqual(st["aviso"], reportar.AVISO_ENVIADO)
        self.assertEqual(len(posts), 1)
        self.assertGreaterEqual(len(gets), 1)

    def test_enviar_sin_uuid_queda_sin_confirmar(self):
        r, posts, gets = motor(ruta=self.ruta, post_res={})
        st = r.enviar({"inicio": 40, "fin": 55, "categoria": "intro", "confirmar": True})
        self.assertTrue(st["enviado"])
        fila = st["historial"][0]
        self.assertEqual(fila["estado"], "sin_confirmar")
        self.assertEqual(fila["estado_texto"], "Enviado sin confirmar")
        self.assertNotIn("uuid", fila)
        self.assertIn("no confirmó", st["aviso"])
        self.assertEqual(len(posts), 1)
        self.assertGreaterEqual(len(gets), 1)  # intentó contrastar
        guardado = reportar._leer(self.ruta)
        self.assertEqual(guardado["entradas"][0]["estado"], "sin_confirmar")
        uid = guardado["user_id"]
        self.assertNotIn(uid, json.dumps(st, ensure_ascii=False))

    def test_enviar_sin_video_falla(self):
        r, _, _ = motor(ruta=self.ruta, foto={"video": "", "titulo": "", "pos": None, "duracion": 0})
        with self.assertRaises(ValueError) as ctx:
            r.enviar({"inicio": 1, "fin": 5, "categoria": "sponsor", "confirmar": True})
        self.assertIn("YouTube", str(ctx.exception))

    def test_comprobar_sigue_y_privacidad(self):
        r, _, _ = motor(ruta=self.ruta)
        st = r.enviar({"inicio": 10, "fin": 25, "categoria": "sponsor", "confirmar": True})

        def get_fn(url, query):
            return [{"UUID": UUID, "startTime": 10, "endTime": 25, "category": "sponsor"}]

        r.get = get_fn
        out = r.comprobar({"uuid": UUID, "video": VIDEO, "inicio": 10, "fin": 25})
        self.assertEqual(out["historial"][0]["estado"], "en_base")
        blob = json.dumps(out, ensure_ascii=False)
        self.assertNotIn("user_id", out)
        self.assertNotIn("userID", blob)
        self.assertNotIn(reportar._leer(self.ruta)["user_id"], blob)

    def test_uuid_de_respuesta(self):
        self.assertEqual(reportar.uuid_de_respuesta([{"UUID": "x" * 64}]), "x" * 64)
        self.assertEqual(reportar.uuid_de_respuesta({"UUID": "y" * 64}), "y" * 64)
        self.assertEqual(reportar.uuid_de_respuesta({}), "")
        self.assertEqual(reportar.uuid_de_respuesta({"ok": True}), "")
        self.assertEqual(reportar.uuid_de_respuesta(None), "")


if __name__ == "__main__":
    unittest.main()
