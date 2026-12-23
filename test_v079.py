"""Pruebas de la 0.79: cambiar de PC con el ratón en el borde del conjunto de pantallas."""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import borde  # noqa: E402
import pcapc  # noqa: E402
import protocol  # noqa: E402

ROOT = Path(__file__).resolve().parent

# El dueño: secundaria de Windows a la izquierda, principal en el centro, Linux a la derecha.
WIN2 = {"x": -1920, "y": 0, "w": 1920, "h": 1080, "primary": False, "n": 2}
WIN1 = {"x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True, "n": 1}
LIN = {"x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True, "n": 1}
# Linux más alto, para probar la proporción.
LIN_ALTO = {"x": 0, "y": 0, "w": 1920, "h": 1440, "primary": True, "n": 1}


class Geometria(unittest.TestCase):
    def test_caja_del_conjunto_no_de_una_pantalla(self):
        c = borde.caja([WIN2, WIN1])
        self.assertEqual(c, {"x": -1920, "y": 0, "w": 3840, "h": 1080})

    def test_no_cambia_entre_pantallas_del_mismo_pc(self):
        c = borde.caja([WIN2, WIN1])
        # En la junta interior (x=0), no es el borde derecho ni el izquierdo del SET.
        self.assertFalse(borde.punto_en_borde(0, 500, c, "derecha"))
        self.assertFalse(borde.punto_en_borde(-1, 500, c, "izquierda"))
        self.assertFalse(borde.punto_en_borde(0, 500, c, "izquierda"))
        # El borde de cambio está a la derecha de la principal (x=1919).
        self.assertTrue(borde.punto_en_borde(1919, 500, c, "derecha"))
        # Y a la izquierda de la secundaria.
        self.assertTrue(borde.punto_en_borde(-1920, 500, c, "izquierda"))

    def test_esquinas_no_cuentan(self):
        c = borde.caja([WIN2, WIN1])
        self.assertFalse(borde.punto_en_borde(1919, 0, c, "derecha"))
        self.assertFalse(borde.punto_en_borde(1919, 1079, c, "derecha"))
        self.assertTrue(borde.punto_en_borde(1919, 20, c, "derecha"))

    def test_cruzar_proporcional(self):
        este = borde.caja([WIN2, WIN1])
        otro = borde.caja([LIN_ALTO])
        # Mitad de la altura de Windows (1080) → mitad de Linux (1440).
        r = borde.cruzar(este, otro, "derecha", 1919, 540)
        self.assertEqual(r["lado"], "izquierda")
        self.assertAlmostEqual(r["y"], 720, delta=2)  # 540/1079 × 1439 ≈ 719–720
        self.assertEqual(r["x"], borde.ENTRADA_DENTRO)  # más adentro que FRANJA, para no rebotar

    def test_ida_y_vuelta_alineada(self):
        este = borde.caja([WIN2, WIN1])
        otro = borde.caja([LIN])
        r = borde.cruzar(este, otro, "derecha", 1919, 200)
        v = borde.cruzar(otro, este, "izquierda", r["x"], r["y"])
        self.assertEqual(v["lado"], "derecha")
        self.assertAlmostEqual(v["y"], 200, delta=3)

    def test_colocar_linux_a_la_derecha(self):
        este = borde.caja([WIN2, WIN1])
        grupo = borde.colocar_grupo(este, [LIN], "derecha")
        self.assertEqual(grupo[0]["x"], 1920)  # pegado al borde derecho del set
        self.assertEqual(grupo[0]["y"], 0)
        s = borde.costura(este, "derecha")
        self.assertEqual((s["x1"], s["x2"]), (1920, 1920))

    def test_invertir(self):
        self.assertEqual(borde.invertir("derecha"), "izquierda")
        with self.assertRaises(ValueError):
            borde.lado_ok("en medio")


class EmpujeHisteresis(unittest.TestCase):
    def test_no_cambia_al_pasar_de_refilon(self):
        e = borde.Empuje(espera=0.28, empujes=4)
        self.assertFalse(e.tocar(True, 1.00, "derecha", movio=True))
        self.assertFalse(e.tocar(True, 1.10, "derecha", movio=True))
        self.assertFalse(e.tocar(False, 1.12, "derecha", movio=True))  # se salió
        self.assertFalse(e.tocar(True, 1.13, "derecha", movio=True))

    def test_cambia_tras_un_momento_y_empujones(self):
        e = borde.Empuje(espera=0.28, empujes=4)
        t = 1.0
        self.assertFalse(e.tocar(True, t, "derecha", movio=True))
        for i in range(4):
            t += 0.08
            ok = e.tocar(True, t, "derecha", movio=True)
        self.assertTrue(ok)

    def test_mantenerlo_mas_tiempo_sin_mover_tambien(self):
        e = borde.Empuje(espera=0.28, empujes=4)
        self.assertFalse(e.tocar(True, 1.0, "derecha", movio=False))
        self.assertFalse(e.tocar(True, 1.2, "derecha", movio=False))
        self.assertTrue(e.tocar(True, 1.0 + 0.28 * 2.5, "derecha", movio=False))

    def test_al_entrar_no_rebota(self):
        c = borde.caja([LIN])
        h = borde.Histeresis(margen=40)
        self.assertFalse(h.listo(2, 500, c, "izquierda"))  # acaba de aparecer en el borde
        self.assertFalse(h.listo(20, 500, c, "izquierda"))
        self.assertTrue(h.listo(50, 500, c, "izquierda"))  # ya entró
        self.assertTrue(h.listo(2, 500, c, "izquierda"))   # ahora sí puede volver


class Mapa(unittest.TestCase):
    def test_limpia_basura(self):
        m = borde.limpiar_mapa({"pcs": {"ab": {"lado": "derecha", "pantallas": [LIN], "secreto": 1},
                                        "malo": {"lado": "alante"}, "": {"lado": "izquierda"}}})
        self.assertEqual(list(m["pcs"]), ["ab"])
        self.assertEqual(m["pcs"]["ab"]["lado"], "derecha")
        self.assertNotIn("secreto", m["pcs"]["ab"])

    def test_ver_marca_la_costura_solo_en_el_borde_compartido(self):
        class Aj:
            borde = True
            mapa = {"pcs": {"linux": {"lado": "derecha", "pantallas": [LIN]}}}
            tecla = "Ctrl+Alt+L"

            def nombre_propio(self):
                return "Windows"

        v = borde.ver(Aj(), pcs=[{"id": "linux", "nombre": "Linux", "host": "10.0.0.2"}],
                      pantallas=[WIN2, WIN1], nombre_este="Windows")
        self.assertTrue(v["puede"])
        self.assertEqual(v["costuras"][0]["lado"], "derecha")
        self.assertEqual(v["costuras"][0]["x1"], 1920)
        self.assertEqual(v["pcs"][0]["pantallas"][0]["x"], 1920)
        self.assertIn("borde naranja", v["aviso"])

    def test_apagado_hasta_colocar_y_no_pierde_el_esquema(self):
        tmp = Path(tempfile.mkdtemp())
        aj = pcapc.Ajustes()
        aj.archivo = lambda: tmp / "ajustes.json"  # type: ignore[method-assign]
        aj.cargar()
        self.assertFalse(aj.set_borde(True))  # aún no hay nadie colocado
        aj.colocar("linux", "derecha")
        self.assertIn("linux", aj.mapa["pcs"])
        self.assertTrue(aj.set_borde(True))
        aj.set_borde(False)
        self.assertFalse(aj.borde)
        data = json.loads((tmp / "ajustes.json").read_text(encoding="utf-8"))
        self.assertEqual(data["otro_pc_mapa"]["pcs"]["linux"]["lado"], "derecha")
        self.assertFalse(data["otro_pc_borde"])

    def test_el_otro_pc_recibe_el_lado_invertido(self):
        class Aj:
            mapa = {"pcs": {}}

            def set_mapa(self, m):
                self.mapa = m

        aj = Aj()
        borde.aplicar_suyo(aj, "win", {"lado": "derecha", "pantallas": [WIN2, WIN1]})
        self.assertEqual(aj.mapa["pcs"]["win"]["lado"], "izquierda")
        self.assertEqual(len(aj.mapa["pcs"]["win"]["pantallas"]), 2)
        # Si ya estaba colocado, no le cambia el lado (manda el dueño de este PC).
        aj.mapa["pcs"]["win"]["lado"] = "arriba"
        borde.aplicar_suyo(aj, "win", {"lado": "derecha", "pantallas": [WIN1]})
        self.assertEqual(aj.mapa["pcs"]["win"]["lado"], "arriba")
        self.assertEqual(aj.mapa["pcs"]["win"]["pantallas"], borde.limpiar_pantallas([WIN1]))


class Protocolo(unittest.TestCase):
    def test_entrar_y_en_borde_id_y_vuelta(self):
        t = pcapc.codificar(1, [(pcapc.ENTRAR, 0, 500)])
        n, ev = pcapc.decodificar(t)
        self.assertEqual((n, ev), (1, [(pcapc.ENTRAR, 0, 500)]))
        t = pcapc.codificar(2, [(pcapc.EN_BORDE, 1, 200)])
        self.assertEqual(pcapc.decodificar(t)[1], [(pcapc.EN_BORDE, 1, 200)])
        with self.assertRaises(protocol.ProtocolError):
            pcapc.decodificar(pcapc.codificar(3, [(pcapc.ENTRAR, 9, 0)]))

    def test_version_del_canal(self):
        self.assertEqual(pcapc.KVM_VERSION, 5)  # 0.111: texto del móvil
        self.assertGreater(pcapc.ENTRAR, pcapc.PIDE_TODO)

    def test_receptor_coloca_y_no_rebota_al_entrar(self):
        class Iny:
            lento = False
            def __init__(self):
                self.pos = (100, 100)
            def mover(self, dx, dy):
                self.pos = (self.pos[0] + dx, self.pos[1] + dy)
            def ir_a(self, x, y):
                self.pos = (x, y)
                return True
            def tecla(self, *a): pass
            def boton(self, *a): pass
            def rueda(self, *a): pass

        iny = Iny()
        rec = pcapc.Receptor(iny, suavizar=False)
        rec.caja_local = borde.caja([LIN])
        with mock.patch.object(borde, "leer_cursor", lambda: iny.pos):
            rec.tratar(pcapc.codificar(1, [(pcapc.ENTRAR, 0, 500)]))  # entra por la izquierda
        self.assertEqual(rec.vuelta, "izquierda")
        self.assertEqual(iny.pos[0], borde.ENTRADA_DENTRO)
        rec._fin = True
        # Justo al entrar, un tick no avisa (histeresis).
        with mock.patch.object(borde, "leer_cursor", lambda: iny.pos):
            rec._tick_borde()
        self.assertEqual(rec._avisos_borde_ya(), [])


class Interfaz(unittest.TestCase):
    def test_panel_tiene_el_esquema_y_la_opcion(self):
        html = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
        self.assertIn("id=\"pc-borde\"", html)
        self.assertIn("id=\"pc-mapa-svg\"", html)
        self.assertIn("aquí cambia", html)
        self.assertIn("Cambiar de PC con el ratón en el borde", html)
        self.assertIn("pcCall(\"borde\"", html)
        self.assertIn("pcCall(\"mapa\"", html)
        src = (ROOT / "lazo.py").read_text(encoding="utf-8")
        self.assertIn('step == "borde"', src)
        self.assertIn('step == "mapa"', src)

    def test_tecla_rapida_sigue_en_el_codigo(self):
        src = (ROOT / "pcapc.py").read_text(encoding="utf-8")
        self.assertIn("Ctrl+Alt+L", src)
        self.assertIn("def alternar", src)
        self.assertIn("traer=True", src)

    def test_version(self):
        import lazo

        self.assertEqual(lazo.VERSION, "0.111")
        self.assertIn("0.111", (ROOT / "static" / "index.html").read_text(encoding="utf-8"))
        self.assertIn("Novedad 0.79", (ROOT / "README.md").read_text(encoding="utf-8"))


class Wlr(unittest.TestCase):
    def test_parse_wlr_randr(self):
        texto = """HDMI-A-1 \"Foo\"\n  Make: Foo\n  current 1920x1080 px, position 0,0\n  Transform: normal\nDP-1 \"Bar\"\n  current 1920x1080 px, position -1920,0\n  Enabled: yes\n"""
        rows = borde.parse_wlr_randr(texto)
        self.assertEqual(len(rows), 2)
        self.assertEqual(sorted(rows, key=lambda r: r["x"])[0]["x"], -1920)


if __name__ == "__main__":
    unittest.main()
