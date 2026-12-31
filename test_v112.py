"""Pruebas de la 0.112: el PC controlado contesta aunque uno de sus pasos tarde.

    python3 test_v112.py

El dueño (23 dic): tras reiniciar el Linux, con LaZoo arrancado con la sesión, Windows decía «El otro
PC no responde: has vuelto a este PC», ni por el borde ni con Ctrl+Alt+L. Quien lee la conexión
también aplicaba lo que llegaba: preguntar por las pantallas, colocar el puntero o poner el
portapapeles (en Linux, programas externos que pueden tardar segundos) dejaba los latidos sin
contestar y el otro PC se iba a los 3 s. Aquí un LaZoo de verdad recibe por /kvm con esos pasos lentos.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import arranque_linux
import borde
import lazo
import pcapc
import test_v070
from test_v070 import CapturaFalsa, esperar

ROOT = Path(__file__).resolve().parent
UNA = [{"x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True}]


class SinEsperas(unittest.TestCase):
    emparejar = test_v070.ConServidor.emparejar
    control = test_v070.ConServidor.control
    tearDown = test_v070.ConServidor.tearDown

    def setUp(self):
        test_v070.ConServidor.setUp(self)
        antes = (pcapc.RECEPCION.porta_poner, pcapc.RECEPCION.porta_leer, pcapc.AJUSTES.portapapeles, pcapc.ATASCO,
                 pcapc.APUNTAR, pcapc.PACIENCIA)
        self.addCleanup(lambda: self._volver(antes))
        self.apuntado = []
        pcapc.APUNTAR = self.apuntado.append
        pcapc.SIN_RESPUESTA = 1.0  # el emisor se va al segundo sin respuesta (de serie, 3 s)

    @staticmethod
    def _volver(antes):
        (pcapc.RECEPCION.porta_poner, pcapc.RECEPCION.porta_leer, pcapc.AJUSTES.portapapeles, pcapc.ATASCO, pcapc.APUNTAR,
         pcapc.PACIENCIA) = antes

    def test_pantallas_lentas_no_echan_al_otro_pc(self):
        def lentas(*_a, **_k):
            time.sleep(2.5)
            return [dict(UNA[0])]

        with mock.patch.object(borde, "pantallas_de_este", side_effect=lentas):
            _who, ctl, avisos = self.control()
            ctl.boton(1, True)
            ctl.tecla(0x41, 0x1E, False, True)
            time.sleep(2.0)
            self.assertEqual(ctl.estado, "controlando", "antes: «no responde» al segundo")
            self.assertEqual(self.falso.ver(), [], "y lo que llegó espera a que haya pantallas")
            self.assertTrue(esperar(lambda: len(self.falso.ver()) == 2, 3))
        self.assertEqual(self.falso.ver(), [("boton", 1, True), ("tecla", 0x41, 0x1E, False, True)], "en orden")
        self.assertNotIn("error", avisos)
        self.assertTrue(any("mirar las pantallas" in t for t in self.apuntado), self.apuntado)
        ctl.parar("fin")

    def test_portapapeles_lento_no_echa_al_otro_pc(self):
        puesto = []

        def lento(texto):
            time.sleep(2.5)
            puesto.append(texto)

        pcapc.RECEPCION.porta_poner, pcapc.AJUSTES.portapapeles = lento, True
        who, _ = self.emparejar()
        ctl = pcapc.Control(self.pcs, fabrica=CapturaFalsa)
        ctl.porta_leer = lambda: "copiado en el otro PC"
        ctl.porta_poner = lambda _t: None
        ctl.iniciar(who)
        ctl.boton(1, True)
        time.sleep(2.0)
        self.assertEqual(ctl.estado, "controlando")
        self.assertTrue(esperar(lambda: puesto == ["copiado en el otro PC"], 3))
        self.assertTrue(esperar(lambda: ("boton", 1, True) in self.falso.ver(), 3), "lo de detrás se aplica después")
        self.assertTrue(any("poner el portapapeles" in t for t in self.apuntado), self.apuntado)
        pcapc.RECEPCION.porta_leer = lambda: ""
        ctl.parar("fin")

    def test_atascado_del_todo_el_otro_pc_vuelve(self):
        pcapc.ATASCO, pcapc.PACIENCIA = 0.6, 0.05
        suelta = __import__("threading").Event()
        self.addCleanup(suelta.set)
        self.falso.boton = lambda *_a: suelta.wait(20)
        _who, ctl, avisos = self.control()
        textos = []
        ctl.escuchas.append(lambda _ev, txt: textos.append(txt))
        ctl.boton(1, True)
        libre = esperar(lambda: ctl.estado == "libre", 6)
        suelta.set()
        self.assertTrue(libre, "si este PC no puede aplicar nada, el otro no se queda colgado")
        self.assertTrue(any("no responde" in t for t in textos), textos)

    def test_si_el_inyector_falla_se_corta_y_se_dice(self):
        def roto(*_a):
            raise RuntimeError("sin dispositivo")

        self.falso.tecla = roto
        _who, ctl, _ = self.control()
        ctl.tecla(0x41, 0x1E, False, True)
        self.assertTrue(esperar(lambda: ctl.estado == "libre", 4))
        self.assertTrue(esperar(lambda: any("fallo al aplicar" in linea for linea in lazo.CONN_LOG), 3), list(lazo.CONN_LOG)[-3:])

    def test_normal_todo_igual_que_antes(self):
        _who, ctl, _ = self.control()
        for _ in range(20):
            ctl.mover(2, 1)
        ctl.rueda(0, 120)
        self.assertTrue(esperar(lambda: ("rueda", 0, 120) in self.falso.ver()))
        self.assertEqual(sum(h[1] for h in self.falso.ver() if h[0] == "mover"), 40)
        time.sleep(1.5)  # más que SIN_RESPUESTA: los latidos van y vuelven
        self.assertEqual(ctl.estado, "controlando")
        self.assertEqual(self.apuntado, [], "nada lento, nada apuntado")
        ctl.parar("fin")


class Receptor(unittest.TestCase):
    def test_tratar_sigue_contestando_los_latidos(self):
        r = pcapc.Receptor(test_v070.Falso())
        self.assertEqual(r.tratar(pcapc.codificar(1, [(pcapc.LATIDO_EV, 7)])), [(pcapc.RESPUESTA, 7)])
        self.assertEqual(r.hacer([(pcapc.LATIDO_EV, 8)], latidos=False), [])


class Pantallas(unittest.TestCase):
    def test_en_linux_se_recuerdan(self):
        veces = []

        def ahora():
            veces.append(1)
            return [dict(UNA[0])]

        borde._pant[:] = [None, 0.0]
        self.addCleanup(lambda: borde._pant.__setitem__(slice(None), [None, 0.0]))
        sin_unittest = {k: v for k, v in sys.modules.items() if k != "unittest"}
        with mock.patch.object(borde, "_pantallas_ahora", side_effect=ahora), mock.patch.object(sys, "platform", "linux"), \
                mock.patch.dict(sys.modules, sin_unittest, clear=True):
            a = borde.pantallas_de_este()
            a[0]["w"] = 1  # lo que se devuelve es una copia
            self.assertEqual(borde.pantallas_de_este(), UNA)
            self.assertEqual(len(veces), 1, "la segunda vez no se pregunta")
            borde.pantallas_de_este(fresco=True)
            self.assertEqual(len(veces), 2)
            borde._pant[1] -= borde.PANTALLAS_VALEN + 1
            borde.pantallas_de_este()
            self.assertEqual(len(veces), 3, "pasado el plazo, se vuelve a preguntar")

    def test_en_las_pruebas_no(self):
        with mock.patch.object(borde, "_pantallas_ahora", side_effect=[[dict(UNA[0])], []]):
            self.assertEqual(borde.pantallas_de_este(), UNA)
            self.assertEqual(borde.pantallas_de_este(), [])


class Registro(unittest.TestCase):
    def test_la_salida_se_guarda_sin_el_pin(self):
        tmp = Path(tempfile.mkdtemp())
        env = {"HOME": str(tmp), "XDG_CACHE_HOME": str(tmp / "cache"), "DISPLAY": ":9", "PATH": os.environ.get("PATH", "")}
        guion = "import os, sys; print('  [conexión] ab12 controla este PC'); print('PIN fuera:', os.environ.get('LAZO_SIN_PIN')); sys.exit(0)"
        with mock.patch.object(arranque_linux, "orden", lambda puerto=0: [sys.executable, "-c", guion]):
            self.assertEqual(arranque_linux.main([], env=env, abierto=lambda _p: False), 0)
        texto = arranque_linux.ruta_log(env).read_text(encoding="utf-8")
        self.assertIn("[conexión] ab12 controla este PC", texto)
        self.assertIn("PIN fuera: 1", texto)

    def test_el_pin_no_sale_si_va_a_un_registro(self):
        src = (ROOT / "lazo.py").read_text(encoding="utf-8")
        trozo = src[src.index('print(f"  LaZoo {VERSION}")'):src.index('print("  En este PC abre')]
        self.assertIn('os.environ.get("LAZO_SIN_PIN") == "1"', trozo)
        self.assertEqual(trozo.count("PAIRING.pin"), 1)
        self.assertLess(trozo.index("LAZO_SIN_PIN"), trozo.index("PAIRING.pin"))


class Version(unittest.TestCase):
    def test_version_y_notas(self):
        self.assertGreaterEqual(tuple(int(x) for x in (ROOT / "VERSION.txt").read_text().strip().split(".")), (0, 112))
        self.assertIn("Novedad 0.112", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertIn("0.112 (rama `claude/recibir-sin-esperas`", (ROOT / "AGENTS.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
