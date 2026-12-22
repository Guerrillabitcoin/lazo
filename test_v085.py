"""Pruebas de la 0.85: icono GTK3, avisos de salto apagados y menos consulta X lejos del borde."""
from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import builtins

import bandeja
import bandeja_linux
import borde
import lazo
import pcapc

ROOT = Path(__file__).resolve().parent


class IndicadorOrden(unittest.TestCase):
    def test_prueba_gtk3_antes_que_glib(self):
        src = (ROOT / "bandeja_linux.py").read_text(encoding="utf-8")
        a = src.find('("AyatanaAppIndicator3", "0.1")')
        b = src.find('("AyatanaAppIndicatorGlib", "2.0")')
        self.assertGreater(a, 0)
        self.assertGreater(b, a)

    def test_elige_gtk3_si_esta(self):
        class Gi:
            def __init__(self):
                self.pedidos = []

            def require_version(self, nombre, ver):
                self.pedidos.append((nombre, ver))
                if nombre != "AyatanaAppIndicator3":
                    raise ValueError("no")

        gi = Gi()
        real = builtins.__import__

        def fake_import(name, *a, **k):
            if name.startswith("gi.repository."):
                return object()
            return real(name, *a, **k)

        with patch("builtins.__import__", fake_import):
            nombre, mod = bandeja_linux._cargar_indicador(gi)
        self.assertEqual(gi.pedidos[0], ("AyatanaAppIndicator3", "0.1"))
        self.assertEqual(nombre, "AyatanaAppIndicator3")
        self.assertIsNotNone(mod)


class MenuGlibOficial(unittest.TestCase):
    def test_prefijo_indicator_y_set_actions(self):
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
        t.menu = None
        modelo, grupo = object(), object()
        t._build_gio = lambda items: (modelo, grupo)
        t._poner_menu_gio([("item", "open", "Panel")])
        self.assertIs(t.indicator.menu, modelo)
        self.assertIs(t.indicator.acciones, grupo)
        src = (ROOT / "bandeja_linux.py").read_text(encoding="utf-8")
        self.assertIn('return "indicator." + n', src)
        self.assertIn("set_actions", src)
        self.assertIn("def _engancha_menu_inicial", src)


class AvisosDeSalto(unittest.TestCase):
    def test_apagados_de_serie(self):
        self.assertFalse(bandeja.debe_notificar_pcapc("controlando", False))
        self.assertFalse(bandeja.debe_notificar_pcapc("libre", False))
        self.assertFalse(bandeja.debe_notificar_pcapc("recibiendo", False))
        self.assertFalse(bandeja.debe_notificar_pcapc("fin", False))
        self.assertTrue(bandeja.debe_notificar_pcapc("error", False))
        self.assertTrue(bandeja.debe_notificar_pcapc("controlando", True))
        self.assertFalse(pcapc.Ajustes().avisos_salto)

    def test_linux_no_avisa_el_salto(self):
        vistos = []
        t = bandeja_linux.LinuxTray.__new__(bandeja_linux.LinuxTray)
        t.lazo = SimpleNamespace(pcapc=SimpleNamespace(AJUSTES=SimpleNamespace(avisos_salto=False)))
        t.balloon = lambda title, text: vistos.append((title, text))
        t.refresh = lambda force=False: None
        t.GLib = SimpleNamespace(idle_add=lambda fn: fn())
        t._on_pcapc("recibiendo", "«Win» está usando el ratón y el teclado de este PC.")
        t._on_pcapc("controlando", "Controlando «Win» (entraste por el borde).")
        self.assertEqual(vistos, [])
        t._on_pcapc("error", "No pude conectar con ese PC.")
        self.assertEqual(vistos[-1][1], "No pude conectar con ese PC.")

    def test_menu_y_panel_tienen_el_interruptor(self):
        items = bandeja_linux.menu_items([], False, False, [], {"estado": "libre", "id": ""}, False, "Ctrl+Alt+L", False)
        planos = []
        def walk(filas):
            for it in filas:
                if it[0] == "sub":
                    walk(it[2])
                else:
                    planos.append(it)
        walk(items)
        self.assertTrue(any(it[0] == "check" and it[1] == bandeja.ID_PC_AVISOS and it[3] is False for it in planos))
        mesa = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
        self.assertIn('id="pc-avisos"', mesa)
        self.assertIn('pcCall("avisos"', mesa)
        self.assertIn("Avisar al cambiar de PC", mesa)


class FluidezBorde(unittest.TestCase):
    def test_cerca_del_contorno(self):
        c = {"x": 0, "y": 0, "w": 1920, "h": 1080}
        self.assertTrue(borde.cerca_del_contorno(5, 500, c))
        self.assertTrue(borde.cerca_del_contorno(1910, 500, c))
        self.assertFalse(borde.cerca_del_contorno(960, 540, c))
        self.assertFalse(borde.cerca_del_contorno(960, 540, c, margen=64))
        self.assertTrue(borde.cerca_del_contorno(50, 540, c, margen=64))

    def test_vigilante_duerme_mas_lejos_del_borde(self):
        self.assertGreater(borde.TICK_LEJOS, borde.TICK_CERCA)
        self.assertGreaterEqual(borde.TICK_LEJOS, 0.1)
        dormidos = []
        v = borde.Vigilante(
            control=SimpleNamespace(estado="libre", pedir_borde=lambda *a: None),
            leer=lambda: (960, 540),
            pantallas=lambda: [{"x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True}],
            dormir=lambda s: dormidos.append(s) or v.parar(),
        )
        # borde apagado: no hace falta consultar a 60 Hz
        with patch.object(pcapc.AJUSTES, "borde", False), patch.object(pcapc.AJUSTES, "mapa", {"pcs": {}}):
            v._viva = True
            v._bucle()
        self.assertEqual(dormidos, [borde.TICK_LEJOS])


class Version(unittest.TestCase):
    def test_version(self):
        self.assertEqual(lazo.VERSION, "0.109")
        self.assertEqual(pcapc.VERSION, "0.109")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.109")
        self.assertIn("Novedad 0.85", (ROOT / "README.md").read_text(encoding="utf-8"))
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        mesa = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
        self.assertIn("0.109", html)
        self.assertIn('const PAGE_VERSION = "0.109"', js)
        self.assertIn('<p class="ver">0.109', mesa)
        sh = (ROOT / "iniciar.sh").read_text(encoding="utf-8")
        self.assertNotIn("python3.12", sh)
        self.assertIn("python3 -m venv --system-site-packages", sh)
        man = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', man)
        self.assertIn('android:versionCode="67"', man)


if __name__ == "__main__":
    unittest.main()
