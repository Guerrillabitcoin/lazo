"""Pruebas de la 0.86: al entrar, el puntero no queda en la franja (no rebota el salto)."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import borde
import lazo
import pcapc

ROOT = Path(__file__).resolve().parent

WIN2 = {"x": -1920, "y": 0, "w": 1920, "h": 1080, "primary": False, "n": 2}
WIN1 = {"x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True, "n": 1}
LIN = {"x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True, "n": 1}


class EntradaSinRebote(unittest.TestCase):
    def test_el_punto_de_entrada_queda_fuera_de_la_franja(self):
        self.assertGreater(borde.ENTRADA_DENTRO, borde.FRANJA)
        lin = borde.caja([LIN])
        win = borde.caja([WIN2, WIN1])
        # Windows→Linux: aparece en el izquierdo de Linux, más adentro que 8 px.
        r = borde.cruzar(win, lin, "derecha", 1919, 540)
        self.assertEqual(r["lado"], "izquierda")
        self.assertEqual(r["x"], borde.ENTRADA_DENTRO)
        self.assertFalse(borde.punto_en_borde(r["x"], r["y"], lin, "izquierda"))
        # Linux→Windows: aparece en el derecho del conjunto de Windows, tampoco en la franja.
        v = borde.cruzar(lin, win, "izquierda", 0, 540)
        self.assertEqual(v["lado"], "derecha")
        self.assertFalse(borde.punto_en_borde(v["x"], v["y"], win, "derecha"))

    def test_083_con_dentro_2_habria_rebotado(self):
        lin = borde.caja([LIN])
        # Lo que hacía punto_de hasta 0.85: 2 px, dentro de FRANJA=8.
        x, y = borde.punto_de(lin, "izquierda", 540, dentro=2)
        self.assertTrue(borde.punto_en_borde(x, y, lin, "izquierda"))


class VigilanteSiTeControlan(unittest.TestCase):
    def test_no_pide_borde_mientras_te_controlan(self):
        pedidos = []
        v = borde.Vigilante(
            control=SimpleNamespace(estado="libre", pedir_borde=lambda *a: pedidos.append(a)),
            leer=lambda: (0, 540),  # exactamente en el borde izquierdo de Linux
            pantallas=lambda: [LIN],
            reloj=lambda: 10.0,
        )
        v._panta = [LIN]
        v._panta_at = 10.0
        mapa = {"pcs": {"win": {"lado": "izquierda", "pantallas": [WIN1]}}}
        rec = SimpleNamespace(actual={"who": "31a0"})
        with patch.object(pcapc.AJUSTES, "borde", True), patch.object(pcapc.AJUSTES, "mapa", mapa), \
                patch.object(pcapc, "RECEPCION", rec):
            self.assertFalse(v._tick())
            # Un rato en el borde, como el Empuje de 0,7 s: sigue sin pedir salto.
            v.reloj = lambda: 11.0
            self.assertFalse(v._tick())
        self.assertEqual(pedidos, [])

    def test_si_nadie_te_controla_sigue_detectando_el_borde(self):
        pedidos = []
        t0 = [1.0]
        v = borde.Vigilante(
            control=SimpleNamespace(estado="libre", pedir_borde=lambda *a: pedidos.append(a)),
            leer=lambda: (0, 540),
            pantallas=lambda: [LIN],
            reloj=lambda: t0[0],
        )
        v._panta = [LIN]
        v._panta_at = 1.0
        mapa = {"pcs": {"win": {"lado": "izquierda", "pantallas": [WIN1]}}}
        rec = SimpleNamespace(actual=None)
        with patch.object(pcapc.AJUSTES, "borde", True), patch.object(pcapc.AJUSTES, "mapa", mapa), \
                patch.object(pcapc, "RECEPCION", rec):
            self.assertTrue(v._tick())  # cerca del borde, y Empuje aún no dispara
            t0[0] = 1.8
            self.assertTrue(v._tick())  # 1,8 s − 1,0 s > 0,28×2,5: dispara
        self.assertEqual(len(pedidos), 1)
        self.assertEqual(pedidos[0][0], "win")
        self.assertEqual(pedidos[0][1], "izquierda")


class Version(unittest.TestCase):
    def test_version(self):
        self.assertEqual(lazo.VERSION, "0.110")
        self.assertEqual(pcapc.VERSION, "0.110")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.110")
        self.assertIn("Novedad 0.87", (ROOT / "README.md").read_text(encoding="utf-8"))
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        mesa = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
        self.assertIn("0.110", html)
        self.assertIn('const PAGE_VERSION = "0.110"', js)
        self.assertIn('<p class="ver">0.110', mesa)
        sh = (ROOT / "iniciar.sh").read_text(encoding="utf-8")
        self.assertNotIn("python3.12", sh)
        man = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', man)
        self.assertIn('android:versionCode="67"', man)


if __name__ == "__main__":
    unittest.main()
