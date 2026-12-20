"""Pruebas de la 0.101: el salto por el borde ignora ids viejos del mapa."""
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

LIN = {"x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True, "n": 1}
REAL = "31a04a6802d9b6a62aedf5a0a6345f8b"
VIEJO1 = "2545248b8f4960c2d4809b718d2eba13"
VIEJO2 = "73157409088170cf627f73218106235f"


class PodarMapa(unittest.TestCase):
    def test_quita_ids_que_no_estan_en_otros_pcs(self):
        mapa = {"pcs": {
            VIEJO1: {"lado": "derecha", "pantallas": [LIN]},
            VIEJO2: {"lado": "derecha", "pantallas": [LIN]},
            REAL: {"lado": "derecha", "pantallas": [LIN]},
        }}
        out = borde.podar_mapa(mapa, {REAL})
        self.assertEqual(list(out["pcs"]), [REAL])
        self.assertEqual(out["pcs"][REAL]["lado"], "derecha")

    def test_ver_ya_ocultaba_viejos_pero_el_mapa_los_guardaba(self):
        """El Panel solo pintaba el PC real; el vigilante leía el mapa crudo."""
        aj = SimpleNamespace(borde=True, mapa={"pcs": {
            VIEJO1: {"lado": "derecha", "pantallas": [LIN]},
            REAL: {"lado": "derecha", "pantallas": [LIN]},
        }}, tecla="Ctrl+Alt+L", nombre_propio=lambda: "Windows")
        pcs = [{"id": REAL, "nombre": "linux-SVE1513", "host": "192.168.1.144"}]
        v = borde.ver(aj, pcs=pcs, pantallas=[LIN], nombre_este="Windows")
        self.assertEqual([p["id"] for p in v["pcs"]], [REAL])
        self.assertIn(VIEJO1, aj.mapa["pcs"])  # aún en el mapa crudo


class VigilanteIgnoraViejos(unittest.TestCase):
    def test_con_mapa_como_el_del_dueno_elige_el_pc_real(self):
        """Repro del PC Windows del dueño: 3 ids a la derecha, solo 1 en otros-pcs."""
        pedidos = []

        class Ctl:
            estado = "libre"
            pcs = SimpleNamespace(listar=lambda: [{"id": REAL, "nombre": "linux-SVE1513"}])

            def pedir_borde(self, pid, lado, x, y):
                pedidos.append((pid, lado, x, y))

        mapa = {"pcs": {
            VIEJO1: {"lado": "derecha", "pantallas": [LIN]},
            VIEJO2: {"lado": "derecha", "pantallas": [LIN]},
            REAL: {"lado": "derecha", "pantallas": [LIN]},
        }}
        emp = borde.Empuje(espera=0.0, empujes=1)
        # Ya «caliente»: el siguiente toque en el borde dispara.
        emp._desde = 1.0
        emp._n = 10
        emp._lado = "derecha"
        vig = borde.Vigilante(
            control=Ctl(),
            reloj=lambda: 2.0,
            leer=lambda: (1919, 540),  # borde derecho del set 1920x1080
            pantallas=lambda: [LIN],
            dormir=lambda _s: None,
        )
        vig.empuje = emp
        vig._pos = (1910, 540)
        with patch.object(pcapc, "AJUSTES", SimpleNamespace(borde=True, mapa=mapa)), \
             patch.object(pcapc, "RECEPCION", SimpleNamespace(actual=None)), \
             patch.object(pcapc, "CONTROL", Ctl()), \
             patch.object(pcapc, "PCS", SimpleNamespace(listar=lambda: [{"id": REAL}])):
            vig._tick()
        self.assertEqual(pedidos, [(REAL, "derecha", 1919, 540)])

    def test_solo_ids_viejos_no_pide_borde(self):
        pedidos = []

        class Ctl:
            estado = "libre"
            pcs = SimpleNamespace(listar=lambda: [{"id": REAL}])

            def pedir_borde(self, pid, lado, x, y):
                pedidos.append(pid)

        mapa = {"pcs": {VIEJO1: {"lado": "derecha", "pantallas": [LIN]}}}
        emp = borde.Empuje(espera=0.0, empujes=1)
        emp._desde = 1.0
        emp._n = 10
        emp._lado = "derecha"
        vig = borde.Vigilante(
            control=Ctl(), reloj=lambda: 2.0, leer=lambda: (1919, 540),
            pantallas=lambda: [LIN], dormir=lambda _s: None,
        )
        vig.empuje = emp
        vig._pos = (1910, 540)
        with patch.object(pcapc, "AJUSTES", SimpleNamespace(borde=True, mapa=mapa)), \
             patch.object(pcapc, "RECEPCION", SimpleNamespace(actual=None)):
            vig._tick()
        self.assertEqual(pedidos, [])


class AplicarSuyoNoEnsucia(unittest.TestCase):
    def test_no_alta_si_el_id_no_esta_en_otros_pcs(self):
        guardados = []

        class Aj:
            mapa = {"pcs": {}}

            def set_mapa(self, m):
                self.mapa = m
                guardados.append(m)

        with patch.object(pcapc, "PCS", SimpleNamespace(listar=lambda: [{"id": REAL}])):
            borde.aplicar_suyo(Aj(), VIEJO1, {"lado": "derecha", "pantallas": [LIN]})
        self.assertEqual(guardados, [])

    def test_sigue_actualizando_pantallas_si_ya_estaba_colocado(self):
        class Aj:
            def __init__(self):
                self.mapa = {"pcs": {REAL: {"lado": "izquierda", "pantallas": [LIN]}}}

            def set_mapa(self, m):
                self.mapa = m

        aj = Aj()
        nueva = {"x": 0, "y": 0, "w": 1366, "h": 768, "primary": True, "n": 1}
        with patch.object(pcapc, "PCS", SimpleNamespace(listar=lambda: [{"id": REAL}])):
            borde.aplicar_suyo(aj, REAL, {"pantallas": [nueva]})
        self.assertEqual(aj.mapa["pcs"][REAL]["pantallas"][0]["w"], 1366)


class Version(unittest.TestCase):
    def test_version(self):
        self.assertEqual(lazo.VERSION, "0.104")
        self.assertEqual(pcapc.VERSION, "0.104")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.104")
        self.assertIn("0.104", (ROOT / "static" / "index.html").read_text(encoding="utf-8"))
        self.assertIn("0.104", (ROOT / "static" / "app.js").read_text(encoding="utf-8"))
        self.assertIn("0.104", (ROOT / "static" / "mesa.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
