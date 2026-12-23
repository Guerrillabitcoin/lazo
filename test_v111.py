"""Pruebas de la 0.111: con el ratón del móvil también se cambia de PC por el borde.

    python3 test_v111.py

Antes el móvil llevaba el puntero al borde, LaZoo cambiaba de PC y el móvil seguía moviendo el de
siempre. Ahora, mientras este PC controla a otro, lo que manda el móvil va al otro por el canal /kvm.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import borde
import control
import lazo
import pcapc
import protocol
import test_v070
from test_v070 import esperar

ROOT = Path(__file__).resolve().parent
UNA = [{"x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True}]


class Apunta:
    def __init__(self, v5=True):
        self.estado, self._sesion, self.v5, self.hechos = "controlando", object(), v5, []

    def mover(self, dx, dy):
        self.hechos.append(("mover", dx, dy))

    def boton(self, b, abajo):
        self.hechos.append(("boton", b, abajo))

    def rueda(self, eje, delta):
        self.hechos.append(("rueda", eje, delta))

    def tecla(self, vk, scan, ext, abajo):
        self.hechos.append(("tecla", vk, scan, ext, abajo))

    def texto(self, t):
        self.hechos.append(("texto", t))
        return self.v5


class Desvio(unittest.TestCase):
    def poner(self, ctl):
        antes = control._desvio
        self.addCleanup(control.set_desvio, antes)
        control.set_desvio(pcapc.DesvioMovil(lambda: ctl))
        local = mock.patch.multiple(control, _dispatch_move=mock.DEFAULT, _input=mock.DEFAULT, _mark_injected=mock.DEFAULT)
        self.local = local.start()
        self.addCleanup(local.stop)

    def test_controlando_todo_va_al_otro_pc(self):
        ctl = Apunta()
        self.poner(ctl)
        control.move_mouse(30, -5)
        control.mouse_click("left", 2)
        control.mouse_down("right")
        control.mouse_up("right")
        control.scroll_mouse(200)
        control.press_key("Enter")
        control.press_key("ArrowLeft")
        control.press_key("ñ")
        control.type_text("hola ñ €")
        self.assertEqual(ctl.hechos, [
            ("mover", 30, -5), ("boton", 1, True), ("boton", 1, False), ("boton", 1, True), ("boton", 1, False),
            ("boton", 2, True), ("boton", 2, False), ("rueda", 0, -240),
            ("tecla", 0x0D, 0x1C, False, True), ("tecla", 0x0D, 0x1C, False, False),
            ("tecla", 0x25, 0x4B, True, True), ("tecla", 0x25, 0x4B, True, False),
            ("texto", "ñ"), ("texto", "hola ñ €")])
        self.local["_dispatch_move"].assert_not_called()
        self.local["_input"].assert_not_called()

    def test_libre_todo_sigue_aqui(self):
        ctl = Apunta()
        ctl.estado = "libre"
        self.poner(ctl)
        with mock.patch.object(control.CONTINUO, "on", False), mock.patch.object(control.SMOOTHER, "on", False):
            control.move_mouse(7, 3)
        self.local["_dispatch_move"].assert_called_once_with(7, 3)
        self.assertEqual(ctl.hechos, [])

    def test_las_mismas_teclas_que_aqui(self):
        src = (ROOT / "control.py").read_text(encoding="utf-8")
        tabla = src[src.index("def _special"):src.index("return table.get(name)")]
        import re
        self.assertEqual(set(re.findall(r'"([^"]+)": Key\.', tabla)), set(pcapc.DesvioMovil.TECLAS))

    def test_otro_pc_antiguo_lo_dice(self):
        self.poner(Apunta(v5=False))
        with self.assertRaises(control.ControlError) as c:
            control.type_text("hola")
        self.assertIn("0.111", str(c.exception))
        with self.assertRaises(control.ControlError):
            control.mouse_click("lateral")

    def test_lo_que_llega_del_otro_pc_se_escribe_aqui(self):
        self.poner(Apunta())  # este PC controla a un tercero: lo recibido no rebota hacia él
        teclado = mock.Mock()
        self.local["_input"].return_value = (mock.Mock(), teclado)
        control.type_text("x", desviar=False)
        teclado.type.assert_called_once_with("x")


class Trama(unittest.TestCase):
    def test_texto_ida_y_vuelta(self):
        n, evs = pcapc.decodificar(pcapc.codificar_texto(7, "añ€😀"))
        self.assertEqual((n, evs), (7, [(pcapc.TEXTO, "añ€😀")]))

    def test_texto_malo(self):
        for malo in (b"T1\x01\x00\x00\x00", b"T1\x01\x00\x00\x00\xff\xfe", b"T1\x01\x00\x00\x00" + b"a" * (pcapc.MAX_TEXTO + 1)):
            with self.assertRaises(protocol.ProtocolError):
                pcapc.decodificar(malo)

    def test_cada_texto_en_su_trama_y_en_orden(self):
        a, b = (pcapc.BOTON, 1, 1), (pcapc.BOTON, 1, 0)
        t = (pcapc.TEXTO, "hola")
        self.assertEqual(pcapc.tandas([a, t, b, a, t]), [[a], [t], [b, a], [t]])
        self.assertEqual(pcapc.tandas([]), [[]])
        self.assertEqual(pcapc.tandas([a] * 200), pcapc.trocear([a] * 200))

    def test_el_receptor_escribe_en_orden_con_las_teclas(self):
        falso, hechos = test_v070.Falso(), []
        falso._n = lambda *x: hechos.append(x)
        r = pcapc.Receptor(falso, escribir=lambda t: hechos.append(("texto", t)))
        r.tratar(pcapc.codificar_texto(1, "hola"))
        r.tratar(pcapc.codificar(2, [(pcapc.TECLA, 0x0D, 0x1C, 2), (pcapc.TECLA, 0x0D, 0x1C, 0)]))
        self.assertEqual(hechos, [("texto", "hola"), ("tecla", 0x0D, 0x1C, False, True), ("tecla", 0x0D, 0x1C, False, False)])
        pcapc.Receptor(test_v070.Falso()).tratar(pcapc.codificar_texto(1, "sin teclado: no pasa nada"))


class PuntaAPunta(unittest.TestCase):
    """Un LaZoo de verdad recibe (servidor /kvm) y un Control manda lo que «toca» el móvil."""

    setUp = test_v070.ConServidor.setUp
    emparejar = test_v070.ConServidor.emparejar

    def tearDown(self):
        control.set_desvio(self._desvio)
        pcapc.escribir_local = self._escribir
        test_v070.ConServidor.tearDown(self)

    def test_el_movil_maneja_el_otro_pc(self):
        self._desvio, self._escribir = control._desvio, pcapc.escribir_local
        escrito = []
        pcapc.escribir_local = lambda t: self.falso._n("texto", t)
        ctl = pcapc.Control(self.pcs, fabrica=test_v070.CapturaFalsa)
        ctl.porta_leer = lambda: ""
        ctl.apuntar = lambda t: None
        who, _ = self.emparejar()
        control.set_desvio(pcapc.DesvioMovil(lambda: ctl))
        with mock.patch.object(control, "_dispatch_move") as aqui:
            ctl.iniciar(who)
            self.assertTrue(ctl.v5)
            control.move_mouse(40, 10)
            self.assertTrue(esperar(lambda: any(h[0] == "mover" for h in self.falso.ver())))
            control.mouse_click("left")
            control.type_text("hola ñ")
            control.press_key("Enter")
            self.assertTrue(esperar(lambda: ("tecla", 0x0D, 0x1C, False, False) in self.falso.ver()), self.falso.ver())
            aqui.assert_not_called()
            ctl.parar("fin")
            with mock.patch.object(control.CONTINUO, "on", False), mock.patch.object(control.SMOOTHER, "on", False), \
                    mock.patch.object(control, "_mark_injected"):
                control.move_mouse(3, 3)  # de vuelta: el móvil mueve este PC otra vez
            aqui.assert_called_once_with(3, 3)
        hechos = [h for h in self.falso.ver() if h[0] != "mover"]
        self.assertEqual(sum(h[1] for h in self.falso.ver() if h[0] == "mover"), 40)
        i = hechos.index(("texto", "hola ñ"))
        self.assertEqual(hechos[:i], [("boton", 1, True), ("boton", 1, False)])
        self.assertEqual(hechos[i + 1:i + 3], [("tecla", 0x0D, 0x1C, False, True), ("tecla", 0x0D, 0x1C, False, False)])


class Borde(unittest.TestCase):
    def test_empujar_con_el_movil_cuenta(self):
        control.empujon_movil()
        t, pedidos, pos = [0.0], [], [(900, 500)]
        ctl = SimpleNamespace(estado="libre", captura=None, pcs=SimpleNamespace(listar=lambda: [{"id": "w"}]),
                              pedir_borde=lambda *a: pedidos.append(a))
        v = borde.Vigilante(control=ctl, reloj=lambda: t[0], leer=lambda: pos[0], pantallas=lambda: UNA)

        def ratos(n, empuja=0):
            for _ in range(n):
                t[0] += 0.05
                control._empuje[0] += empuja
                v._tick()
        with mock.patch.multiple(pcapc.AJUSTES, borde=True, mapa={"pcs": {"w": {"lado": "derecha", "pantallas": UNA}}}):
            ratos(2)
            pos[0] = (1919, 500)
            ratos(8, empuja=9)   # el puntero ya no avanza, pero el móvil sigue empujando
            self.assertEqual(len(pedidos), 1, "0,35 s empujando con el móvil bastan")
        self.assertEqual(control.empujon_movil(), (0, 0))


class VersionDelOtro(unittest.TestCase):
    def test_cada_pc_dice_su_version(self):
        import sincro
        self.assertEqual(sincro.yo()["lazoo"], pcapc.VERSION)
        sincro._apuntar_version("a", {"yo": {"lazoo": "0.113"}})
        sincro._apuntar_version("b", {"yo": {"pc_id": "x"}})          # un 0.110 o anterior no lo dice
        sincro._apuntar_version("c", {"yo": {"lazoo": "<b>9</b>"}})   # nada raro llega al Panel
        self.assertEqual([sincro.VERSIONES[k] for k in "abc"], ["0.113", "", ""])
        self.assertIn('id="pc-viejos"', (ROOT / "static" / "mesa.html").read_text(encoding="utf-8"))


class Entrega(unittest.TestCase):
    def test_el_servidor_pone_el_desvio(self):
        self.assertIn("control.set_desvio(pcapc.DesvioMovil())", (ROOT / "lazo.py").read_text(encoding="utf-8"))
        self.assertEqual(pcapc.KVM_VERSION, 5)

    def test_version(self):
        self.assertEqual((lazo.VERSION, pcapc.VERSION, (ROOT / "VERSION.txt").read_text().strip()), ("0.113",) * 3)
        self.assertIn("Novedad 0.111", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertIn("- 0.111 (rama `claude/movil-cambia-pc`", (ROOT / "AGENTS.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
