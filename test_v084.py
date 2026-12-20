"""Pruebas de la 0.84: el indicador Glib 2.0 pide un Gio.Menu, no un Gtk.Menu."""
from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace

import bandeja_linux
import lazo
import pcapc

ROOT = Path(__file__).resolve().parent


class GtkMenu:
    """Sustituto de gi.overrides.Gtk.Menu."""


class GioMenu:
    """Sustituto de Gio.Menu."""


class IndicadorGlib:
    """Como AyatanaAppIndicatorGlib 2.0: set_menu espera Gio.Menu, no hay set_menu_model."""

    def __init__(self) -> None:
        self.menu = None
        self.grupo = None
        self.prefijo = None

    def set_menu(self, menu):
        if isinstance(menu, GtkMenu):
            raise TypeError("argument menu: Expected Gio.Menu, but got gi.overrides.Gtk.Menu")
        self.menu = menu

    def insert_action_group(self, prefijo, grupo):
        self.prefijo, self.grupo = prefijo, grupo


class IndicadorGtk3:
    def __init__(self) -> None:
        self.menu = None

    def set_menu(self, menu):
        self.menu = menu


class TipoDeMenu(unittest.TestCase):
    def test_glib_pide_gio_aunque_no_tenga_set_menu_model(self):
        ind = IndicadorGlib()
        self.assertFalse(hasattr(ind, "set_menu_model"))
        self.assertEqual(bandeja_linux.elegir_tipo_menu("AyatanaAppIndicatorGlib", ind), "gio")

    def test_ayatana_gtk3_pide_gtk(self):
        self.assertEqual(
            bandeja_linux.elegir_tipo_menu("AyatanaAppIndicator3", IndicadorGtk3()), "gtk")
        self.assertEqual(bandeja_linux.elegir_tipo_menu("AppIndicator3", IndicadorGtk3()), "gtk")

    def test_set_menu_model_tambien_es_gio(self):
        ind = SimpleNamespace(set_menu_model=lambda m: None)
        self.assertEqual(bandeja_linux.elegir_tipo_menu("AppIndicator3", ind), "gio")


class MenuGlib(unittest.TestCase):
    def _bandeja(self, indicator, nombre="AyatanaAppIndicatorGlib", gio=object()):
        t = bandeja_linux.LinuxTray.__new__(bandeja_linux.LinuxTray)
        t.indicator = indicator
        t.ind_nombre = nombre
        t._gio = gio
        t.menu = None
        t._acciones = None
        return t

    def test_083_habria_pasado_gtk_menu_y_fallaria(self):
        # La condición de la 0.83: sin set_menu_model se llamaba set_menu(Gtk.Menu).
        ind = IndicadorGlib()
        self.assertFalse(hasattr(ind, "set_menu_model"))
        with self.assertRaises(TypeError) as ctx:
            ind.set_menu(GtkMenu())
        self.assertIn("Expected Gio.Menu", str(ctx.exception))
        self.assertIn("Gtk.Menu", str(ctx.exception))

    def test_glib_recibe_gio_menu(self):
        ind = IndicadorGlib()
        t = self._bandeja(ind)
        modelo, grupo = GioMenu(), object()
        t._build_gio = lambda items: (modelo, grupo)
        t._aplicar_menu([("item", "open", "Panel")])
        self.assertIs(ind.menu, modelo)
        self.assertIs(t.menu, modelo)
        self.assertEqual(ind.prefijo, "indicator")
        self.assertIs(ind.grupo, grupo)

    def test_gtk3_sigue_recibiendo_gtk_menu(self):
        ind = IndicadorGtk3()
        t = self._bandeja(ind, "AyatanaAppIndicator3", gio=None)
        gtk = GtkMenu()
        t._build = lambda items: gtk
        t._aplicar_menu([("item", "open", "Panel")])
        self.assertIs(ind.menu, gtk)

    def test_cae_a_gtk3_si_el_menu_gio_falla(self):
        glib = IndicadorGlib()
        gtk3 = IndicadorGtk3()
        t = self._bandeja(glib)
        gtk = GtkMenu()
        t._build_gio = lambda items: (_ for _ in ()).throw(
            TypeError("argument menu: Expected Gio.Menu, but got gi.overrides.Gtk.Menu"))
        t._build = lambda items: gtk

        def caer():
            t.ind_nombre = "AyatanaAppIndicator3"
            t.indicator = gtk3
            t._gio = None
            return True

        t._caer_a_indicador_gtk3 = caer
        t._aplicar_menu([("item", "open", "Panel"), ("check", "auto", "Iniciar con el sistema", False)])
        self.assertIs(t.indicator, gtk3)
        self.assertIs(gtk3.menu, gtk)
        self.assertEqual(t.ind_nombre, "AyatanaAppIndicator3")


class EntradasDelMenuGio(unittest.TestCase):
    def test_mismas_entradas_que_el_menu_gtk(self):
        # _build_gio debe recorrer sep, gray, sub, check e item, como _build.
        src = (ROOT / "bandeja_linux.py").read_text(encoding="utf-8")
        for trozo in (
            'it[0] == "sep"',
            'it[0] == "gray"',
            'it[0] == "sub"',
            'it[0] == "check"',
            "seccion.append(it[2], add_action(it[1]",
            'return "indicator." + n',
            "Gio.Menu()",
            "Gio.SimpleActionGroup()",
        ):
            self.assertIn(trozo, src)
        self.assertIn("def _poner_menu_gio(", src)
        self.assertIn("def _caer_a_indicador_gtk3(", src)
        self.assertIn("def elegir_tipo_menu(", src)
        # No se exige set_menu_model para usar Gio.
        self.assertNotIn(
            "self._gio is not None and hasattr(self.indicator, \"set_menu_model\")",
            src,
        )


class Version(unittest.TestCase):
    def test_version(self):
        self.assertEqual(lazo.VERSION, "0.105")
        self.assertEqual(pcapc.VERSION, "0.105")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.105")
        self.assertIn("Novedad 0.84", (ROOT / "README.md").read_text(encoding="utf-8"))
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        mesa = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
        self.assertIn("0.105", html)
        self.assertIn('const PAGE_VERSION = "0.105"', js)
        self.assertIn('<p class="ver">0.105', mesa)
        self.assertIn("AyatanaAppIndicatorGlib", (ROOT / "bandeja_linux.py").read_text(encoding="utf-8"))
        # No se pide Python 3.12: Ubuntu 26.04 trae 3.14.
        sh = (ROOT / "iniciar.sh").read_text(encoding="utf-8")
        self.assertNotIn("python3.12", sh)
        self.assertIn("python3 -m venv --system-site-packages", sh)


if __name__ == "__main__":
    unittest.main()
