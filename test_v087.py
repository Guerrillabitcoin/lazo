"""Pruebas de la 0.87: el salto por el borde no se cierra al entrar (EN_BORDE prematuro)."""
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


class EntradaConfirmada(unittest.TestCase):
    def test_entrada_rebosa_un_dock_tipico(self):
        self.assertGreaterEqual(borde.ENTRADA_DENTRO, 48)
        self.assertGreater(borde.ENTRADA_DENTRO, borde.FRANJA)
        self.assertGreaterEqual(borde.TOPE_DENTRO, borde.ENTRADA_DENTRO)
        lin = borde.caja([LIN])
        x, y = borde.punto_de(lin, "izquierda", 540)
        self.assertGreaterEqual(x, 48)
        self.assertFalse(borde.punto_en_borde(x, y, lin, "izquierda"))

    def test_si_el_puntero_se_queda_en_la_franja_se_mete_mas(self):
        lin = borde.caja([LIN])
        pedidos = []
        lecturas = [(0, 540), (0, 540)]  # el warp «no llega»: sigue en x=0

        def colocar(x, y):
            pedidos.append((x, y))
            return True

        def leer():
            return lecturas.pop(0) if lecturas else (pedidos[-1] if pedidos else (0, 540))

        # Tras los reintentos, el último pedido debe ser el tope (más adentro).
        lecturas_final = {"n": 0}

        def leer2():
            lecturas_final["n"] += 1
            if lecturas_final["n"] < 3:
                return (0, 540)
            return pedidos[-1] if pedidos else (0, 540)

        pos = borde.confirmar_entrada(borde.ENTRADA_DENTRO, 540, lin, "izquierda",
                                      colocar=colocar, leer=leer2)
        self.assertTrue(pedidos)
        self.assertEqual(pedidos[-1][0], borde.TOPE_DENTRO)
        self.assertEqual(pos[0], borde.TOPE_DENTRO)
        self.assertFalse(borde.punto_en_borde(pos[0], pos[1], lin, "izquierda"))

    def test_una_lectura_vieja_en_medio_no_dispara_la_vuelta(self):
        """El síntoma de t183u/t184u: QueryPointer veía antes el centro, la histéresis
        se armaba y, al leer luego el borde, se mandaba EN_BORDE (Windows cierra)."""
        class Iny:
            def __init__(self):
                self.pos = (900, 540)

            def ir_a(self, x, y):
                self.pos = (x, y)
                return True

            def mover(self, dx, dy):
                self.pos = (self.pos[0] + dx, self.pos[1] + dy)

            def tecla(self, *a):
                pass

            def boton(self, *a):
                pass

            def rueda(self, *a):
                pass

        iny = Iny()
        rec = pcapc.Receptor(iny, suavizar=False)
        rec.caja_local = borde.caja([LIN])
        lecturas = [(900, 540)]  # una lectura vieja, luego ya la real

        def leer():
            if lecturas:
                return lecturas.pop(0)
            return iny.pos

        with patch.object(borde, "leer_cursor", leer), patch.object(borde, "poner_cursor", iny.ir_a):
            rec.tratar(pcapc.codificar(1, [(pcapc.ENTRAR, 0, 540)]))
        self.assertEqual(rec.vuelta, "izquierda")
        self.assertGreater(iny.pos[0], borde.FRANJA)
        rec._fin = True
        # Aunque la histéresis pueda estar lista (entrada más adentro que MARGEN),
        # un tick en la posición real no está en la franja: no hay EN_BORDE.
        with patch.object(borde, "leer_cursor", lambda: iny.pos):
            rec._tick_borde()
        self.assertEqual(rec._avisos_borde_ya(), [])

    def test_si_el_dock_deja_el_puntero_en_x0_tampoco_avisa_vuelta(self):
        class Iny:
            def __init__(self):
                self.pos = (0, 540)

            def ir_a(self, x, y):
                self.pos = (0, y)  # el dock o el gestor no deja salir de x=0
                return True

            def mover(self, *a):
                pass

            def tecla(self, *a):
                pass

            def boton(self, *a):
                pass

            def rueda(self, *a):
                pass

        iny = Iny()
        rec = pcapc.Receptor(iny, suavizar=False)
        rec.caja_local = borde.caja([LIN])
        with patch.object(borde, "leer_cursor", lambda: iny.pos), patch.object(borde, "poner_cursor", iny.ir_a):
            rec.tratar(pcapc.codificar(1, [(pcapc.ENTRAR, 0, 540)]))
        self.assertEqual(rec.vuelta, "izquierda")
        self.assertFalse(rec.histeresis.dentro)
        rec._fin = True
        t0 = [1.0]

        def reloj():
            return t0[0]

        rec.empuje_vuelta.tocar  # noqa: B018 (existe)
        with patch.object(borde, "leer_cursor", lambda: iny.pos), patch("pcapc.time.monotonic", reloj):
            rec._tick_borde()
            t0[0] = 2.0  # más de 0,7 s en el borde
            rec._tick_borde()
        self.assertEqual(rec._avisos_borde_ya(), [])


class IniciarSiTeControlan(unittest.TestCase):
    def test_iniciar_no_abre_sesion_si_te_controlan(self):
        ctl = pcapc.Control(pcs=SimpleNamespace(buscar=lambda _pid: {"id": "win", "host": "1.2.3.4", "puerto": 8787, "nombre": "W"},
                                                clave=lambda _pid: b"\x00" * 32,
                                                set_ultimo=lambda _pid: None),
                            fabrica=lambda _c: None,
                            conectar_fn=lambda *a, **k: (_ for _ in ()).throw(AssertionError("no debía conectar")))
        rec = SimpleNamespace(actual={"who": "31a0"})
        ctl.puede_mandar = lambda: (True, "")
        with patch.object(pcapc, "RECEPCION", rec):
            ver = ctl.iniciar("win", entrada=("derecha", 1919, 540))
        self.assertEqual(ver["estado"], "libre")


class Version(unittest.TestCase):
    def test_version(self):
        self.assertEqual(lazo.VERSION, "0.101")
        self.assertEqual(pcapc.VERSION, "0.101")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.101")
        self.assertIn("Novedad 0.87", (ROOT / "README.md").read_text(encoding="utf-8"))
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        mesa = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
        self.assertIn("0.101", html)
        self.assertIn('const PAGE_VERSION = "0.101"', js)
        self.assertIn('<p class="ver">0.101', mesa)
        sh = (ROOT / "iniciar.sh").read_text(encoding="utf-8")
        self.assertNotIn("python3.12", sh)
        man = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', man)
        self.assertIn('android:versionCode="67"', man)
        src = (ROOT / "lazo.py").read_text(encoding="utf-8")
        self.assertIn("LaZoo {VERSION}", src)


if __name__ == "__main__":
    unittest.main()
