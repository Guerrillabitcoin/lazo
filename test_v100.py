"""Pruebas de la 0.101: el menu del icono de Linux no se libera al reconstruir (SIGSEGV g_list_last)."""
from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace

import bandeja
import bandeja_linux
import lazo
import pcapc

ROOT = Path(__file__).resolve().parent


class RetenerMenu(unittest.TestCase):
    def test_retiene_y_recorta(self):
        t = bandeja_linux.LinuxTray.__new__(bandeja_linux.LinuxTray)
        t._menus_vivos = []
        for i in range(bandeja_linux.MENUS_VIVOS + 3):
            t._retener_menu(f"m{i}")
        self.assertEqual(len(t._menus_vivos), bandeja_linux.MENUS_VIVOS)
        self.assertEqual(t._menus_vivos[0], "m3")
        self.assertEqual(t._menus_vivos[-1], f"m{bandeja_linux.MENUS_VIVOS + 2}")
        t._retener_menu(None)
        self.assertEqual(len(t._menus_vivos), bandeja_linux.MENUS_VIVOS)

    def test_aplicar_menu_gtk_retiene_el_anterior(self):
        puestos = []

        class Ind:
            def set_menu(self, menu):
                puestos.append(menu)

        t = bandeja_linux.LinuxTray.__new__(bandeja_linux.LinuxTray)
        t.indicator = Ind()
        t.ind_nombre = "AyatanaAppIndicator3"
        t._gio = None
        t.menu = "viejo"
        t._menus_vivos = []
        t._build = lambda items: f"nuevo:{len(items)}"
        t._caer_a_indicador_gtk3 = lambda: False
        t._aplicar_menu([("item", "open", "Panel")])
        self.assertEqual(t.menu, "nuevo:1")
        self.assertEqual(puestos, ["nuevo:1"])
        self.assertIn("viejo", t._menus_vivos)

    def test_poner_menu_gio_retiene_menu_y_acciones(self):
        class Ind:
            def __init__(self):
                self.menu = None
                self.acciones = None

            def set_menu(self, menu):
                self.menu = menu

            def set_actions(self, grupo):
                self.acciones = grupo

        t = bandeja_linux.LinuxTray.__new__(bandeja_linux.LinuxTray)
        t.indicator = Ind()
        t.ind_nombre = "AyatanaAppIndicatorGlib"
        t._gio = object()
        t.menu = "gio-viejo"
        t._acciones = "acc-viejas"
        t._menus_vivos = []
        modelo, grupo = object(), object()
        t._build_gio = lambda items: (modelo, grupo)
        t._poner_menu_gio([("item", "open", "Panel")])
        self.assertIs(t.menu, modelo)
        self.assertIs(t._acciones, grupo)
        self.assertIn("gio-viejo", t._menus_vivos)
        self.assertIn("acc-viejas", t._menus_vivos)


class PedirRefresco(unittest.TestCase):
    def test_command_no_refresca_en_activate_sino_en_idle(self):
        idle = []
        t = bandeja_linux.LinuxTray.__new__(bandeja_linux.LinuxTray)
        t._refresco_pendiente = False
        t.GLib = SimpleNamespace(idle_add=lambda fn: idle.append(fn) or False)
        t.run_command = lambda ident: f"did-{ident}"
        llamadas = []
        t.refresh = lambda force=False: llamadas.append(force)

        out = t.command(bandeja.ID_OPEN)
        self.assertEqual(out, f"did-{bandeja.ID_OPEN}")
        self.assertEqual(llamadas, [])
        self.assertTrue(t._refresco_pendiente)
        self.assertEqual(len(idle), 1)
        idle[0]()
        self.assertEqual(llamadas, [True])
        self.assertFalse(t._refresco_pendiente)

    def test_pedir_refresco_no_apila(self):
        idle = []
        t = bandeja_linux.LinuxTray.__new__(bandeja_linux.LinuxTray)
        t._refresco_pendiente = False
        t.GLib = SimpleNamespace(idle_add=lambda fn: idle.append(fn) or False)
        t.refresh = lambda force=False: None
        t._pedir_refresco()
        t._pedir_refresco()
        self.assertEqual(len(idle), 1)


class CodigoFuente(unittest.TestCase):
    def test_no_refresca_en_caliente_dentro_de_command(self):
        src = (ROOT / "bandeja_linux.py").read_text(encoding="utf-8")
        bloque = src.split("def command(self, ident: int)")[1].split("def _pedir_refresco")[0]
        self.assertNotIn("refresh(force=True)", bloque)
        self.assertIn("_pedir_refresco()", bloque)
        self.assertIn("MENUS_VIVOS", src)
        self.assertIn("_retener_menu", src)
        self.assertIn("_popup_status", src)


class Version(unittest.TestCase):
    def test_version_apk_y_novedad(self):
        self.assertEqual(lazo.VERSION, "0.114")
        self.assertEqual(pcapc.VERSION, "0.114")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.114")
        README = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertTrue(README.startswith("# LaZoo 0.114"))
        self.assertIn("Novedad 0.101", README)
        self.assertIn("g_list_last", README)
        JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        MESA = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
        HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('const PAGE_VERSION = "0.114"', JS)
        self.assertIn('<p class="ver">0.114', MESA)
        self.assertIn("<title>LaZoo 0.114</title>", HTML)
        man = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', man)
        self.assertIn('android:versionCode="67"', man)


if __name__ == "__main__":
    unittest.main()
