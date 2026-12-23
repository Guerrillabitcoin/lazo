"""Pruebas de la 0.88: usuario público de SponsorBlock (nombre y ficha)."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import lazo  # noqa: E402
import pcapc  # noqa: E402
import reportar  # noqa: E402

ROOT = Path(__file__).resolve().parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
MESA = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")


def _huella(uid: str, veces: int = 5000) -> str:
    h = uid
    for _ in range(veces):
        h = hashlib.sha256(h.encode("utf-8")).hexdigest()
    return h


def motor(ruta, posts=None, gets=None, n=0):
    posts = posts if posts is not None else []
    gets = gets if gets is not None else []

    def _post(url, payload, query):
        posts.append({"url": url, "payload": payload, "query": query})
        return {"ok": True}

    def _get(url, query):
        gets.append({"url": url, "query": query})
        return {}

    r = reportar.Reportes(
        file=ruta,
        fetch=lambda _vid: [],
        post=_post,
        get=_get,
        foto=lambda: {"video": "abcdefghijk", "titulo": "Vídeo", "pos": 12.0, "duracion": 300.0},
        atras_fn=lambda s: {"ok": True, "pos": 7.0, "via": "smtc"},
    )
    if n:
        data = {"user_id": reportar.nuevo_user_id(), "n": n, "segundos": n * 30.0, "entradas": []}
        reportar._escribir(data, ruta)
    return r, posts, gets


def secreto(ruta: Path) -> str:
    return reportar._leer(ruta)["user_id"]


def blob_de(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


class HuellaYUrl(unittest.TestCase):
    def test_huella_es_sha256_5000_veces(self):
        uid = "a" * 36
        h = reportar.huella_publica(uid)
        self.assertEqual(h, _huella(uid, 5000))
        self.assertEqual(len(h), 64)
        self.assertRegex(h, r"^[0-9a-f]{64}$")
        self.assertNotEqual(h, uid)
        self.assertNotEqual(h, hashlib.sha256(uid.encode()).hexdigest())
        self.assertEqual(reportar.huella_publica(uid), reportar.huella_publica(uid))
        self.assertNotEqual(reportar.huella_publica(uid), reportar.huella_publica("b" * 36))

    def test_url_de_ficha_y_de_nombre(self):
        h = "ab" * 32
        u = reportar.url_ficha(h)
        self.assertEqual(u["url"], "https://sb.ltn.fi/userid/" + h + "/")
        self.assertEqual(u["url_nombre"], "")
        self.assertEqual(u["nombre"], "")
        con = reportar.url_ficha(h, "wokcto")
        self.assertEqual(con["nombre"], "wokcto")
        self.assertEqual(con["url_nombre"], "https://sb.ltn.fi/username/wokcto/")
        self.assertTrue(con["url"].startswith("https://sb.ltn.fi/userid/"))
        # Un nombre que es la propia huella no cuenta (así responde a veces la API).
        self.assertEqual(reportar.nombre_publico(h, h), "")
        self.assertEqual(reportar.url_ficha(h, h)["nombre"], "")
        self.assertEqual(reportar.url_ficha(h, h)["url_nombre"], "")


class Nombre(unittest.TestCase):
    def test_validar_nombre(self):
        self.assertEqual(reportar.validar_nombre("  wokcto  "), "wokcto")
        with self.assertRaises(ValueError):
            reportar.validar_nombre("x")
        with self.assertRaises(ValueError):
            reportar.validar_nombre("a" * 40)
        with self.assertRaises(ValueError):
            reportar.validar_nombre("http://ejemplo.test")


class FichaYPrivacidad(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.ruta = Path(self.td.name) / "reportes.json"

    def tearDown(self):
        self.td.cleanup()

    def test_status_crea_el_id_y_no_lo_filtra(self):
        r, _, _ = motor(self.ruta)
        self.assertFalse(self.ruta.is_file())
        st = r.status()
        self.assertTrue(self.ruta.is_file())
        uid = secreto(self.ruta)
        self.assertGreaterEqual(len(uid), 32)
        blob = blob_de(st) + blob_de(r.resumen())
        self.assertNotIn(uid, blob)
        self.assertNotIn("user_id", st)
        self.assertNotIn("userID", blob)
        self.assertNotIn("user_id", blob)
        self.assertEqual(st["huella"], reportar.huella_publica(uid))
        self.assertEqual(st["url"], "https://sb.ltn.fi/userid/" + st["huella"] + "/")
        self.assertTrue(st["aviso_ficha"])
        self.assertIn("al menos un tramo", st["aviso_ficha"])
        self.assertEqual(st["nombre"], "")

    def test_aviso_desaparece_si_ya_reporto(self):
        r, _, _ = motor(self.ruta, n=1)
        st = r.status()
        self.assertEqual(st["aviso_ficha"], "")
        self.assertEqual(st["n"], 1)
        self.assertNotIn(secreto(self.ruta), blob_de(st))

    def test_ficha_no_toma_la_huella_como_nombre_ni_filtra_el_id(self):
        r, posts, gets = motor(self.ruta)
        r.status()
        uid = secreto(self.ruta)
        h = reportar.huella_publica(uid)

        def _get(url, query):
            gets.append({"url": url, "query": query})
            if "userInfo" in url:
                self.assertEqual(query.get("publicUserID"), h)
                self.assertNotIn("userID", query or {})
                self.assertNotIn(uid, str(query))
                return {
                    "userID": h,
                    "userName": h,
                    "segmentCount": 2,
                    "minutesSaved": 3.5,
                    "viewCount": 9,
                }
            self.assertEqual(query.get("userID"), uid)
            if "getUsername" in url:
                return {"userName": h}
            return {}

        r.get = _get
        st = r.ficha()
        blob = blob_de(st)
        self.assertNotIn(uid, blob)
        self.assertNotIn("user_id", st)
        self.assertNotIn("userID", blob)
        self.assertEqual(st["nombre"], "")
        self.assertEqual(st["huella"], h)
        self.assertEqual(st["tramos"], 2)
        self.assertEqual(st["vistas"], 9)
        self.assertIn("ahorrado_texto", st)
        self.assertTrue(gets)

    def test_guardar_nombre_habla_con_la_api_y_no_devuelve_el_id(self):
        r, posts, gets = motor(self.ruta)
        r.status()
        uid = secreto(self.ruta)
        with mock.patch.object(reportar, "REPORTES", r):
            st = reportar.hacer({"accion": "nombre", "nombre": "wokcto"})
        self.assertTrue(posts)
        self.assertIn("/api/setUsername", posts[-1]["url"])
        self.assertEqual(posts[-1]["query"]["userID"], uid)
        self.assertEqual(posts[-1]["query"]["username"], "wokcto")
        self.assertIsNone(posts[-1]["payload"])
        self.assertEqual(st["nombre"], "wokcto")
        self.assertEqual(st["url_nombre"], "https://sb.ltn.fi/username/wokcto/")
        self.assertIn("Nombre guardado", st["aviso"])
        blob = blob_de(st)
        self.assertNotIn(uid, blob)
        self.assertNotIn("user_id", st)
        self.assertNotIn("userID", blob)
        self.assertEqual(reportar._leer(self.ruta)["nombre"], "wokcto")

    def test_agente_sigue_la_version(self):
        self.assertEqual(reportar.AGENTE, "LaZoo/0.112")
        self.assertNotIn("AUTO", reportar.AGENTE)
        r, posts, _ = motor(self.ruta)
        r.enviar({"inicio": 10, "fin": 40, "categoria": "sponsor", "confirmar": True})
        self.assertEqual(posts[0]["payload"]["userAgent"], "LaZoo/0.112")


class Interfaz(unittest.TestCase):
    def test_version_y_apk_igual(self):
        self.assertEqual(lazo.VERSION, "0.112")
        self.assertEqual(pcapc.VERSION, "0.112")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.112")
        self.assertIn("Novedad 0.88", README)
        self.assertTrue(README.startswith("# LaZoo 0.112"))
        self.assertIn("0.112", HTML)
        self.assertIn('const PAGE_VERSION = "0.112"', JS)
        self.assertIn('<p class="ver">0.112', MESA)
        mani = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', mani)
        self.assertIn('android:versionCode="67"', mani)

    def test_panel_y_movil_tienen_nombre_y_ver_usuario(self):
        self.assertIn("Ver mi usuario", MESA)
        self.assertIn("Ver mi usuario", HTML)
        self.assertIn("Guardar nombre", MESA)
        self.assertIn("Guardar nombre", HTML)
        self.assertIn('id="sb-ficha"', MESA)
        self.assertIn('id="sb-nombre"', MESA)
        self.assertIn('id="sb-ver"', MESA)
        self.assertIn('id="yt-sb-ficha"', HTML)
        self.assertIn('id="yt-sb-nombre"', HTML)
        self.assertIn('id="yt-sb-ver"', HTML)
        self.assertIn("Para que tu ficha salga en la web, reporta al menos un tramo.", MESA)
        self.assertIn("Para que tu ficha salga en la web, reporta al menos un tramo.", HTML)
        self.assertIn("La web puede tardar un rato en enterarse.", MESA)
        self.assertIn('accion: "nombre"', MESA)
        self.assertIn('accion: "nombre"', JS)
        self.assertIn('accion: "ficha"', MESA)
        self.assertIn('accion: "ficha"', JS)
        self.assertIn("Tu usuario en SponsorBlock", HTML)

    def test_privado_no_sale_en_la_interfaz(self):
        for blob in (HTML, MESA, JS, CSS, README):
            self.assertNotIn("user_id", blob)
            self.assertNotIn("userID", blob)

    def test_api_en_el_servidor(self):
        src = (ROOT / "lazo.py").read_text(encoding="utf-8")
        self.assertIn('path == "/api/reportar"', src)
        self.assertIn("reportar.hacer", src)
        py = (ROOT / "reportar.py").read_text(encoding="utf-8")
        self.assertIn("API_SET_NOMBRE", py)
        self.assertIn("API_GET_NOMBRE", py)
        self.assertIn("HASH_VECES = 5000", py)


if __name__ == "__main__":
    unittest.main()
