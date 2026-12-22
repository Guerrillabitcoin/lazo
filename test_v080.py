"""Pruebas de la 0.80: pausar YouTube y la música al recibir una llamada."""

from __future__ import annotations

import ast
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())
os.environ["LAZO_SIN_LLAMADA"] = "1"

import llamada  # noqa: E402
import lazo  # noqa: E402
import pcapc  # noqa: E402

ROOT = Path(__file__).resolve().parent


class Reloj:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def avanza(self, s: float) -> None:
        self.t += s


def silencio(reloj=None, sesiones=None, sonda=None):
    s = llamada.Silencio()
    s.disabled = False
    s._loaded = True
    s._on = True
    pausadas = []
    reanudadas = []
    s._pausar = lambda item: pausadas.append(dict(item)) or True
    s._reanudar = lambda item: reanudadas.append(dict(item)) or True
    s._sesiones = (lambda: list(sesiones)) if sesiones is not None else (lambda: [])
    if sonda is not None:
        s._sonda = sonda
    else:
        s._sonda = lambda: {"ventanas": [], "captura": [], "reproduccion": []}
    if reloj is not None:
        s._ahora = reloj
    return s, pausadas, reanudadas


class Deteccion(unittest.TestCase):
    def test_modo_android_llamada(self):
        self.assertFalse(llamada.es_modo_llamada(0))  # NORMAL
        self.assertTrue(llamada.es_modo_llamada(1))   # RINGTONE
        self.assertTrue(llamada.es_modo_llamada(2))   # IN_CALL
        self.assertTrue(llamada.es_modo_llamada(3))   # IN_COMMUNICATION
        self.assertFalse(llamada.es_modo_llamada(99))

    def test_recado_de_voz_no_es_llamada(self):
        self.assertTrue(llamada.es_nota_de_voz(0, 1))   # NORMAL + MIC
        self.assertTrue(llamada.es_nota_de_voz(0, 6))   # NORMAL + VOICE_RECOGNITION
        self.assertFalse(llamada.es_nota_de_voz(3, 7))  # IN_COMMUNICATION + VOICE_COMMUNICATION
        self.assertFalse(llamada.es_nota_de_voz(2, 1))  # en llamada de verdad

    def test_titulo_de_llamada_no_de_chat(self):
        self.assertTrue(llamada.es_llamada_ventana("Telegram", "Llamada entrante"))
        self.assertTrue(llamada.es_llamada_ventana("WhatsApp", "Incoming call"))
        self.assertTrue(llamada.es_llamada_ventana("telegram", "Videollamada"))
        self.assertTrue(llamada.es_llamada_ventana("chrome", "Llamada de voz — WhatsApp"))
        self.assertTrue(llamada.es_llamada_ventana("chrome", "Meet – Equipo"))
        self.assertFalse(llamada.es_llamada_ventana("Telegram", "Ana"))
        self.assertFalse(llamada.es_llamada_ventana("WhatsApp", "WhatsApp"))
        self.assertFalse(llamada.es_llamada_ventana("chrome", "WhatsApp"))
        self.assertFalse(llamada.es_llamada_ventana("firefox", "YouTube"))

    def test_audio_a_dos_bandas_nativo_no_navegador(self):
        self.assertTrue(llamada.hay_llamada_audio(["telegram"], ["telegram", "chrome"]))
        self.assertTrue(llamada.hay_llamada_audio(["WhatsApp"], ["WhatsApp"]))
        # Recado de voz: solo captura.
        self.assertFalse(llamada.hay_llamada_audio(["WhatsApp"], ["chrome"]))
        # WhatsApp Web / Meet en el navegador: no basta el micrófono.
        self.assertFalse(llamada.hay_llamada_audio(["chrome"], ["chrome"]))
        self.assertFalse(llamada.hay_llamada_audio(["firefox"], ["firefox"]))
        # PipeWire / Pulse con media.role=phone.
        self.assertTrue(llamada.hay_llamada_audio([], [], roles=["phone"]))
        self.assertFalse(llamada.hay_llamada_audio([], [], roles=["music"]))

    def test_youtube_sesion(self):
        self.assertTrue(llamada.es_youtube_sesion("chrome", "Canción - YouTube"))
        self.assertFalse(llamada.es_youtube_sesion("chrome", "Canción - YouTube Music"))
        self.assertFalse(llamada.es_youtube_sesion("spotify", "Canción"))


class PausaYVuelta(unittest.TestCase):
    def test_solo_pausa_lo_que_sonaba(self):
        filas = [
            {"app": "chrome", "title": "Vídeo - YouTube", "status": "Paused"},
            {"app": "spotify", "title": "Tema", "status": "Playing"},
            {"app": "telegram", "title": "", "status": "Playing"},  # no tocar la llamada
        ]
        snap = llamada.snapshot_y_pausar(filas, pausar=lambda item: True)
        self.assertEqual(len(snap), 1)
        self.assertEqual(snap[0]["app"], "spotify")
        self.assertFalse(snap[0]["youtube"])

    def test_aviso_del_movil_pausa_y_al_colgar_reanuda(self):
        filas = [
            {"app": "chrome", "title": "Vídeo - YouTube", "status": "Playing"},
            {"app": "spotify", "title": "Tema", "status": "Playing"},
        ]
        s, pausadas, reanudadas = silencio(sesiones=filas)
        s.aviso_movil("abcd", True)
        self.assertTrue(s.status()["activo"])
        self.assertEqual({p["title"] for p in pausadas}, {"Vídeo - YouTube", "Tema"})
        self.assertTrue(any(p["youtube"] for p in pausadas))
        s.aviso_movil("abcd", False)
        self.assertFalse(s.status()["activo"])
        self.assertEqual({p["title"] for p in reanudadas}, {"Vídeo - YouTube", "Tema"})

    def test_si_ya_estaba_en_pausa_se_queda_asi(self):
        filas = [
            {"app": "chrome", "title": "Vídeo - YouTube", "status": "Paused"},
            {"app": "spotify", "title": "Tema", "status": "Paused"},
        ]
        s, pausadas, reanudadas = silencio(sesiones=filas)
        s.aviso_movil("abcd", True)
        self.assertEqual(pausadas, [])
        s.aviso_movil("abcd", False)
        self.assertEqual(reanudadas, [])

    def test_varias_llamadas_un_solo_recorte(self):
        filas = [{"app": "spotify", "title": "Tema", "status": "Playing"}]
        s, pausadas, reanudadas = silencio(sesiones=filas)
        s.aviso_movil("uno", True)
        s.aviso_movil("dos", True)
        self.assertEqual(len(pausadas), 1)
        s.aviso_movil("uno", False)
        self.assertTrue(s.status()["activo"])
        self.assertEqual(reanudadas, [])
        s.aviso_movil("dos", False)
        self.assertFalse(s.status()["activo"])
        self.assertEqual(len(reanudadas), 1)

    def test_si_el_movil_se_desconecta_no_se_queda_en_silencio(self):
        filas = [{"app": "spotify", "title": "Tema", "status": "Playing"}]
        s, pausadas, reanudadas = silencio(sesiones=filas)
        s.aviso_movil("abcd", True)
        self.assertTrue(s.status()["activo"])
        s.aviso_desconexion("abcd")
        self.assertFalse(s.status()["activo"])
        self.assertEqual(len(reanudadas), 1)

    def test_aviso_del_movil_caduca(self):
        filas = [{"app": "spotify", "title": "Tema", "status": "Playing"}]
        reloj = Reloj()
        s, pausadas, reanudadas = silencio(reloj, filas)
        s.aviso_movil("abcd", True)
        self.assertTrue(s.status()["activo"])
        reloj.avanza(llamada.PHONE_TTL + 0.5)
        s.tick()
        self.assertFalse(s.status()["activo"])
        self.assertEqual(len(reanudadas), 1)

    def test_si_el_pc_sigue_en_llamada_no_se_suelta_al_desconectar_el_movil(self):
        filas = [{"app": "spotify", "title": "Tema", "status": "Playing"}]
        reloj = Reloj()

        def sonda():
            return {"ventanas": [{"app": "Telegram", "titulo": "Llamada entrante"}],
                    "captura": ["telegram"], "reproduccion": ["telegram"]}

        s, pausadas, reanudadas = silencio(reloj, filas, sonda)
        s.aviso_movil("abcd", True)
        reloj.avanza(0.7)
        s.tick()  # la señal del PC ya es estable
        s.aviso_desconexion("abcd")
        self.assertTrue(s.status()["activo"])
        self.assertEqual(reanudadas, [])

    def test_casilla_apagada_restaura(self):
        filas = [{"app": "spotify", "title": "Tema", "status": "Playing"}]
        s, pausadas, reanudadas = silencio(sesiones=filas)
        s.aviso_movil("abcd", True)
        self.assertTrue(s.status()["activo"])
        s.set_on(False)
        self.assertFalse(s.status()["on"])
        self.assertFalse(s.status()["activo"])
        self.assertEqual(len(reanudadas), 1)

    def test_por_defecto_encendida(self):
        from unittest import mock
        with mock.patch("llamada._ajustes", return_value={}):
            s = llamada.Silencio()
            s._loaded = False
            self.assertTrue(s.status()["on"])


class LinuxPactl(unittest.TestCase):
    def test_role_phone(self):
        self.assertTrue(llamada.hay_llamada_audio([], [], roles=["phone"]))
        self.assertTrue(llamada.es_app_de_llamada("telegram-desktop"))


class SinFoco(unittest.TestCase):
    def test_llamada_no_roba_foco_ni_raton(self):
        src = (ROOT / "llamada.py").read_text(encoding="utf-8")
        for ban in ("_focus_for_keys", "SetForegroundWindow", "ShowWindow", "SetCursorPos",
                    "mouse_event", "mouse_move", "BringWindowToTop"):
            self.assertNotIn(ban, src, ban)
        self.assertNotIn("control.youtube", src)
        ps = (ROOT / "llamada.ps1").read_text(encoding="utf-8")
        for ban in ("SetForegroundWindow", "ShowWindow", "SendKeys", "SetCursorPos"):
            self.assertNotIn(ban, ps, ban)

    def test_mando_tiene_pausa_explicita(self):
        src = (ROOT / "mando.py").read_text(encoding="utf-8")
        self.assertIn('"pause"', src)
        self.assertIn('"play"', src)
        self.assertIn("$a -eq 'pause'", src)
        self.assertIn("TryPauseAsync", src)
        self.assertIn("TryPlayAsync", src)


class PanelYPermisos(unittest.TestCase):
    def test_casilla_en_el_panel(self):
        mesa = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
        self.assertIn('id="silencio-llamada"', mesa)
        self.assertIn("Pausar YouTube y la música al recibir una llamada", mesa)
        self.assertIn("/api/llamada", mesa)
        self.assertIn("/api/llamada", (ROOT / "lazo.py").read_text(encoding="utf-8"))

    def test_apk_app4_sin_permisos_de_mas(self):
        man = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', man)
        self.assertIn('android:versionCode="67"', man)
        self.assertEqual(63 + 4, 67)
        for ban in ("READ_PHONE_STATE", "READ_CALL_LOG", "READ_SMS", "RECEIVE_SMS",
                    "READ_CONTACTS", "PROCESS_OUTGOING_CALLS", "RECORD_AUDIO"):
            self.assertNotIn(ban, man, ban)
        java = (ROOT / "android" / "src" / "net" / "lazoo" / "app" / "CallWatch.java").read_text(encoding="utf-8")
        self.assertIn("MODE_IN_COMMUNICATION", java)
        self.assertIn("MODE_IN_CALL", java)
        self.assertIn("MODE_RINGTONE", java)
        self.assertIn("lazooLlamada", (ROOT / "android" / "src" / "net" / "lazoo" / "app" / "MainActivity.java").read_text(encoding="utf-8"))
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("window.lazooLlamada", js)
        self.assertIn('desde: "movil"', js)
        self.assertIn("typeof window.LaZooApp.vigilarLlamada", js)

    def test_llamada_solo_stdlib_y_modulos_propios(self):
        permitidos = set(sys.stdlib_module_names) | {
            "sigues", "medios", "mando", "sinventana", "recordar",
        }
        arbol = ast.parse((ROOT / "llamada.py").read_text(encoding="utf-8"))
        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.Import):
                mods = [a.name.split(".")[0] for a in nodo.names]
            elif isinstance(nodo, ast.ImportFrom) and nodo.module:
                mods = [nodo.module.split(".")[0]]
            else:
                continue
            for m in mods:
                self.assertIn(m, permitidos, m)

    def test_version(self):
        self.assertEqual(lazo.VERSION, "0.110")
        self.assertEqual(pcapc.VERSION, "0.110")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.110")
        self.assertIn("Novedad 0.80", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertIn("0.110", (ROOT / "static" / "index.html").read_text(encoding="utf-8"))
        self.assertIn('const PAGE_VERSION = "0.110"', (ROOT / "static" / "app.js").read_text(encoding="utf-8"))
        self.assertIn("llamada.ps1", (ROOT / "ci" / "construir.yml").read_text(encoding="utf-8"))
        self.assertIn("llamada.py", (ROOT / "ci" / "construir.yml").read_text(encoding="utf-8"))
        self.assertTrue((ROOT / "iniciar.bat").is_file())
        self.assertTrue((ROOT / "LaZoo.pyw").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
