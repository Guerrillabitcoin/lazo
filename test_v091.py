"""Pruebas de la 0.91: aviso diferido a SponsorBlock tras un salto real."""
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
import patrocinios as P  # noqa: E402
import reportar  # noqa: E402

ROOT = Path(__file__).resolve().parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
MESA = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")

UUID = "b" * 64
UUID2 = "c" * 64


def caja():
    td = tempfile.TemporaryDirectory()
    base = Path(td.name)
    envios: list[str] = []
    ahora = {"t": 1_000.0}
    a = avisar.Avisos(
        ajustes=base / "ajustes.json",
        cola=base / "avisos-salto.json",
        clock=lambda: ahora["t"],
        azar=lambda lo, hi: lo,
        post=lambda u: envios.append(u),
    )
    return td, a, envios, ahora


class ColaDiferida(unittest.TestCase):
    def setUp(self):
        self.td, self.a, self.envios, self.ahora = caja()

    def tearDown(self):
        self.td.cleanup()

    def test_apagada_de_serie_no_encola_ni_envia(self):
        self.assertFalse(self.a.encendido())
        self.assertEqual(self.a.status(), {"avisar": False})
        self.assertFalse(self.a.apuntar(UUID))
        self.assertFalse((Path(self.td.name) / "avisos-salto.json").exists())
        self.ahora["t"] += avisar.MAX_ESPERA + 10
        self.assertEqual(self.a.enviar_pendientes(), 0)
        self.assertEqual(self.envios, [])

    def test_encendida_encola_tras_salto_y_no_envia_antes_de_plazo(self):
        self.a.set_on(True)
        self.assertTrue(self.a.apuntar(UUID))
        cola = json.loads((Path(self.td.name) / "avisos-salto.json").read_text(encoding="utf-8"))
        self.assertEqual(len(cola["items"]), 1)
        self.assertEqual(cola["items"][0]["u"], UUID)
        self.assertEqual(cola["enviar_a"], 1_000.0 + avisar.MIN_ESPERA)
        self.assertEqual(self.a.enviar_pendientes(), 0)
        self.assertEqual(self.envios, [])
        self.ahora["t"] += avisar.MIN_ESPERA - 1
        self.assertEqual(self.a.enviar_pendientes(), 0)
        self.assertEqual(self.envios, [])
        self.ahora["t"] += 2
        self.assertEqual(self.a.enviar_pendientes(), 1)
        self.assertEqual(self.envios, [UUID])
        self.assertFalse((Path(self.td.name) / "avisos-salto.json").exists())

    def test_no_repite_el_mismo_tramo_y_no_encola_vacio(self):
        self.a.set_on(True)
        self.assertTrue(self.a.apuntar(UUID))
        self.assertFalse(self.a.apuntar(UUID))
        self.assertFalse(self.a.apuntar(""))
        self.assertFalse(self.a.apuntar("???"))
        cola = json.loads((Path(self.td.name) / "avisos-salto.json").read_text(encoding="utf-8"))
        self.assertEqual([it["u"] for it in cola["items"]], [UUID])
        self.assertTrue(self.a.apuntar(UUID2))
        cola = json.loads((Path(self.td.name) / "avisos-salto.json").read_text(encoding="utf-8"))
        self.assertEqual([it["u"] for it in cola["items"]], [UUID, UUID2])

    def test_al_apagar_no_manda_la_cola(self):
        self.a.set_on(True)
        self.assertTrue(self.a.apuntar(UUID))
        self.a.set_on(False)
        self.assertFalse((Path(self.td.name) / "avisos-salto.json").exists())
        self.ahora["t"] += avisar.MAX_ESPERA + 10
        self.assertEqual(self.a.enviar_pendientes(), 0)
        self.assertEqual(self.envios, [])
        self.a.set_on(True)
        self.assertEqual(self.a.enviar_pendientes(), 0)
        self.assertEqual(self.envios, [])

    def test_el_envio_solo_lleva_el_uuid(self):
        self.a.set_on(True)
        self.a.apuntar(UUID)
        self.ahora["t"] += avisar.MIN_ESPERA + 1
        vistas = []
        self.a.post = vistas.append
        self.assertEqual(self.a.enviar_pendientes(), 1)
        self.assertEqual(vistas, [UUID])

    def test_urlopen_solo_manda_uuid_y_el_agente(self):
        self.a.set_on(True)
        self.a.post = None
        self.a.apuntar(UUID)
        self.ahora["t"] += avisar.MIN_ESPERA + 1
        vistos = []

        class Res:
            status = 200
            def read(self, _n):
                return b""
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        def urlopen(req, timeout=8):
            vistos.append(req)
            return Res()

        with mock.patch("urllib.request.urlopen", urlopen):
            self.assertEqual(self.a.enviar_pendientes(), 1)
        self.assertEqual(len(vistos), 1)
        req = vistos[0]
        url = req.full_url
        self.assertTrue(url.startswith(avisar.API + "?"))
        q = url.split("?", 1)[1]
        self.assertEqual(q, "UUID=" + UUID)
        self.assertNotIn("userID", q)
        self.assertNotIn("user_id", q)
        self.assertNotIn("videoID", q)
        self.assertNotIn("video=", q.lower())
        self.assertNotIn("publicUserID", q)
        ua = req.get_header("User-agent") or req.headers.get("User-Agent")
        self.assertEqual(ua, "LaZoo/0.111")

    def test_status_no_devuelve_uuids(self):
        self.a.set_on(True)
        self.a.apuntar(UUID)
        st = self.a.status()
        blob = json.dumps(st)
        self.assertEqual(st, {"avisar": True})
        self.assertNotIn(UUID, blob)
        self.assertNotIn("items", st)


class SaltoReal(unittest.TestCase):
    def setUp(self):
        self.td, self.a, self.envios, self.ahora = caja()
        self.patch = mock.patch.object(avisar, "AVISOS", self.a)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.td.cleanup()

    def _patro(self):
        return P.Patrocinios(
            find=lambda: None,
            probe=lambda _line: {},
            file=Path(self.td.name) / "ajustes-patro.json",
            fetch=lambda _vid: [],
            keys=lambda *_a: False,
        )

    def test_hecho_encola_si_esta_encendida_y_no_si_esta_apagada(self):
        p = self._patro()
        vid = "abcdefghijk"
        p.v = {"vid": vid, "hechos": set(), "cats": {}, "tramo": {}}
        p.cache[vid] = (9_999_999.0, [{"inicio": 10.0, "uuid": UUID, "entero": False}], "ok")
        p._hecho(P.clave(10.0), 12.0, "windows")
        self.assertFalse((Path(self.td.name) / "avisos-salto.json").exists())
        self.a.set_on(True)
        p._hecho(P.clave(10.0), 12.0, "windows")
        cola = json.loads((Path(self.td.name) / "avisos-salto.json").read_text(encoding="utf-8"))
        self.assertEqual([it["u"] for it in cola["items"]], [UUID])
        p._hecho(P.clave(10.0), 12.0, "windows")
        cola = json.loads((Path(self.td.name) / "avisos-salto.json").read_text(encoding="utf-8"))
        self.assertEqual(len(cola["items"]), 1)

    def test_pedir_tramos_no_encola(self):
        self.a.set_on(True)
        p = self._patro()
        p.fetch = lambda _vid: [{"inicio": 10.0, "fin": 20.0, "uuid": UUID, "categoria": "sponsor", "entero": False}]
        p._tramos("abcdefghijk", now=1.0)
        self.assertFalse((Path(self.td.name) / "avisos-salto.json").exists())
        self.assertEqual(self.envios, [])


class PanelYPrivacidad(unittest.TestCase):
    def test_interruptor_en_la_pastilla(self):
        pastilla = MESA[MESA.index('id="sb-pastilla"'):MESA.index('id="sb-ficha"')]
        self.assertIn('id="sb-avisar"', pastilla)
        self.assertIn("Avisar a SponsorBlock cuando se salte un tramo", MESA)
        self.assertIn("Se envía horas después, solo el identificador del corte", MESA)
        self.assertIn("se puede saber el vídeo", MESA)
        self.assertIn("se ve tu IP", MESA)
        self.assertIn('devCall("/api/avisar"', MESA)
        self.assertIn("avisar_salto", MESA)
        self.assertIn("import avisar", (ROOT / "lazo.py").read_text(encoding="utf-8"))
        self.assertIn("/api/avisar", (ROOT / "lazo.py").read_text(encoding="utf-8"))
        # El móvil no tiene este interruptor.
        self.assertNotIn("sb-avisar", HTML + JS)
        self.assertNotIn("yt-sb-avisar", HTML + JS + CSS)

    def test_version_apk_y_privacidad(self):
        self.assertEqual(lazo.VERSION, "0.111")
        self.assertEqual(pcapc.VERSION, "0.111")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.111")
        self.assertEqual(reportar.AGENTE, "LaZoo/0.111")
        self.assertEqual(avisar.AGENTE, "LaZoo/0.111")
        self.assertIn("Novedad 0.91", README)
        self.assertTrue(README.startswith("# LaZoo 0.111"))
        self.assertIn('const PAGE_VERSION = "0.111"', JS)
        self.assertIn('<p class="ver">0.111', MESA)
        mani = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', mani)
        self.assertIn('android:versionCode="67"', mani)
        for blob in (HTML, MESA, JS, CSS, README):
            self.assertNotIn("user_id", blob)
            self.assertNotIn("userID", blob)
        # La cola no vive en reportes.json.
        self.assertIn("avisos-salto.json", (ROOT / "avisar.py").read_text(encoding="utf-8"))
        self.assertNotIn("reportes.json", (ROOT / "avisar.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
