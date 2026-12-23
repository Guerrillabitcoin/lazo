"""Pruebas de la 0.109: de Linux (Wayland) a otro PC por el borde, imágenes copiadas en Linux,
arranque con la sesión en Linux y SponsorBlock que no se apaga para siempre.

    python3 test_v109.py

El recorrido completo (GNOME de verdad sin pantalla, ratón simulado e imagen de ida y vuelta) se
hizo aparte: aquí va lo que se puede comprobar en cualquier equipo.
"""
from __future__ import annotations

import os
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import arranque_linux as arr
import bandeja
import bandeja_linux
import borde
import borde_wayland as bw
import control
import lazo
import linux_kvm as lk
import mando
import pcapc
import sigues

ROOT = Path(__file__).resolve().parent
UNA = [{"x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True}]


class Franjas(unittest.TestCase):
    def test_solo_en_el_borde_exterior(self):
        dos = [{"x": 0, "y": 0, "w": 1920, "h": 1080}, {"x": 1920, "y": 200, "w": 1280, "h": 720}]
        self.assertEqual(bw.rectangulos(dos, ["derecha"]), [("derecha", 3198, 200, 2, 720)])
        self.assertEqual(bw.rectangulos(dos, ["izquierda"]), [("izquierda", 0, 12, 2, 1056)])
        self.assertEqual(bw.rectangulos(dos, []), [])
        self.assertEqual(bw.rectangulos([], ["derecha"]), [])

    def test_cada_franja_cuenta_como_borde(self):
        c = borde.caja(UNA)
        for lado, x, y, w, h in bw.rectangulos(UNA, borde.LADOS):
            for px, py in ((x, y), (x + w - 1, y + h - 1)):
                self.assertTrue(borde.punto_en_borde(px, py, c, lado), (lado, px, py))

    def test_lo_que_se_sabe_del_puntero(self):
        f = bw.Franjas(pantallas=lambda: UNA)
        self.assertIsNone(f.leer(), "sin franjas no se sabe nada: ni se inventa")
        f._caja, f._puestas = borde.caja(UNA), 1
        self.assertFalse(borde.cerca_del_contorno(*f.leer(), f._caja))
        f._evento(bw._ENTRA, 0, 500)
        self.assertFalse(f.en_franja(), "una entrada sin movimiento puede ser falsa (posición vieja de X)")
        f._evento(bw._MUEVE, 0, 500)
        self.assertEqual(f.leer(), (0, 500))
        f._evento(bw._SALE, 0, 500)
        self.assertFalse(f.en_franja())

    def test_en_wayland_no_se_pregunta_a_xwayland(self):
        with mock.patch.object(borde, "_wayland", lambda: True), mock.patch.object(borde.sys, "platform", "linux"), \
                mock.patch.object(borde, "_linux_cursor", side_effect=AssertionError("posición vieja")), \
                mock.patch.object(borde, "_linux_ir_a", side_effect=AssertionError("no mueve nada")), \
                mock.patch.object(borde, "_ydotool_ir_a", lambda x, y: False), \
                mock.patch.object(lk.ABSOLUTO, "ir", lambda x, y, c: False):
            self.assertIsNone(borde.leer_cursor())
            self.assertFalse(borde.poner_cursor(5, 5), "si no se puede colocar, no se dice que sí")


class Vigila(unittest.TestCase):
    def setUp(self):
        self.t = 0.0
        self.pos = (900, 500)
        self.pedidos = []
        self.ctl = SimpleNamespace(estado="libre", captura=None, pcs=SimpleNamespace(listar=lambda: [{"id": "w"}]),
                                   pedir_borde=lambda *a: self.pedidos.append(a))
        self.v = borde.Vigilante(control=self.ctl, reloj=lambda: self.t, leer=lambda: self.pos, pantallas=lambda: UNA)
        p = mock.patch.multiple(pcapc.AJUSTES, borde=True, mapa={"pcs": {"w": {"lado": "izquierda", "pantallas": UNA}}})
        p.start()
        self.addCleanup(p.stop)

    def ratos(self, n, pos=None):
        if pos:
            self.pos = pos
        for _ in range(n):
            self.t += 0.05
            self.v._tick()

    def test_salta_y_no_rebota_si_el_puntero_sigue_en_el_borde(self):
        self.ratos(2)
        self.ratos(20, (0, 500))
        self.assertEqual(len(self.pedidos), 1)
        self.ctl.estado = "controlando"
        self.ratos(5)
        self.ctl.estado = "libre"  # Ctrl+Alt+L: de vuelta, con el puntero donde se quedó
        self.ratos(40)
        self.assertEqual(len(self.pedidos), 1, "hay que alejarse antes de volver a saltar")
        self.ratos(2, (900, 500))
        self.ratos(20, (0, 500))
        self.assertEqual(len(self.pedidos), 2)

    def test_empujar_cuenta_aunque_el_puntero_no_avance(self):
        self.ctl.captura = SimpleNamespace(empujon=lambda: (-7, 0))
        self.ratos(2)
        self.ratos(8, (0, 500))
        self.assertEqual(len(self.pedidos), 1, "0,35 s empujando bastan")

    def test_empujar_hacia_dentro_no_cuenta(self):
        self.ctl.captura = SimpleNamespace(empujon=lambda: (7, 0))
        self.ratos(2)
        self.ratos(8, (0, 500))
        self.assertEqual(self.pedidos, [])

    def test_el_traductor_apunta_el_empujon(self):
        t = lk.Traductor()
        for _ in range(3):
            t.evento(None, lk.EV_REL, lk.REL_X, -5)
            t.evento(None, lk.EV_SYN, lk.SYN_REPORT, 0)
        self.assertEqual(t.empujon(), (-15, 0))
        self.assertEqual(t.empujon(), (0, 0))


class Colocar(unittest.TestCase):
    def poner(self):
        self.escrito, self.ioctls = [], []
        return lk.PunteroAbsoluto(ioctl=lambda fd, r, a=0: self.ioctls.append(r), abrir=lambda *a: 9,
                                  escribir=lambda fd, d: self.escrito.append(d), dormir=lambda s: None)

    def test_reparte_en_todas_las_pantallas(self):
        p = self.poner()
        self.assertTrue(p.ir(0, 1079, {"x": 0, "y": 0, "w": 1920, "h": 1080}))
        self.assertIn(lk.UI_ABS_SETUP, self.ioctls)
        ev = [lk.EVENTO.unpack_from(self.escrito[-1], i * lk.EVENTO.size)[2:] for i in range(3)]
        x, y = ev[0][2], ev[1][2]
        self.assertEqual((ev[0][:2], ev[1][:2], ev[2][0]), ((lk.EV_ABS, 0), (lk.EV_ABS, 1), lk.EV_SYN))
        self.assertEqual((int(x / 65536 * 1920), int(y / 65536 * 1080)), (0, 1079))
        self.assertNotEqual(self.escrito[0], self.escrito[1], "el núcleo se calla las coordenadas repetidas")

    def test_sin_permiso_dice_que_no(self):
        def no(*_a):
            raise PermissionError
        self.assertFalse(lk.PunteroAbsoluto(ioctl=lambda *a: 0, abrir=no).ir(5, 5, {"x": 0, "y": 0, "w": 10, "h": 10}))

    def test_tamano_de_uinput_abs_setup(self):
        self.assertEqual(struct.calcsize("<H2x6i"), 28)
        self.assertEqual(lk.UI_ABS_SETUP, 0x401C5504)


class ImagenCopiadaEnLinux(unittest.TestCase):
    def leer(self, tipos, codigo=0):
        pedidos = []

        def run(cmd, timeout=4):
            pedidos.append(cmd)
            if "--list-types" in cmd:
                return SimpleNamespace(returncode=codigo, stdout="\n".join(tipos) + "\n")
            return SimpleNamespace(returncode=0, stdout="hola" if "--type" in cmd else "\ufffdPNG\r\n")
        with mock.patch.object(control, "SYSTEM", "Linux"), mock.patch.object(control, "_run", run), \
                mock.patch.object(control, "_which", lambda n: n == "wl-paste"), \
                mock.patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-0"}):
            return control._read_clipboard_text(), pedidos

    def test_una_imagen_no_es_texto(self):
        self.assertEqual(self.leer(["image/png"])[0], "")
        self.assertEqual(self.leer(["text/html", "image/png"])[0], "", "«Copiar imagen» de un navegador")

    def test_el_texto_sigue_igual(self):
        texto, pedidos = self.leer(["text/html", "text/plain", "text/plain;charset=utf-8"])
        self.assertEqual(texto, "hola")
        self.assertEqual(pedidos[-1], ["wl-paste", "-n", "--type", "text/plain;charset=utf-8"])


class Arranque(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        p = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": d.name, "XDG_CACHE_HOME": d.name})
        p.start()
        self.addCleanup(p.stop)
        self.archivo = bandeja_linux.autostart_file()

    def correr(self, codigos, **kw):
        env = {"DISPLAY": ":0", "XDG_CACHE_HOME": str(self.dir)}
        cola = list(codigos)
        r = arr.main([], env=env, abrir=lambda c, e: cola.pop(0), abierto=kw.pop("abierto", lambda p: False),
                     dormir=lambda s: None, **kw)
        return r, cola, arr.ruta_log(env).read_text(encoding="utf-8")

    def test_si_se_cae_vuelve_a_abrirse(self):
        r, cola, log = self.correr([-11, 1, 0])
        self.assertEqual((r, cola), (0, []))
        self.assertIn("se cayó (señal 11)", log)

    def test_si_lo_cierras_tu_no_vuelve(self):
        self.assertEqual(self.correr([0, 0])[1], [0])

    def test_no_insiste_para_siempre(self):
        r, cola, log = self.correr([2] * 9)
        self.assertEqual((r, len(cola)), (1, 9 - arr.INTENTOS))
        self.assertIn("Demasiados intentos", log)

    def test_no_abre_dos(self):
        self.assertEqual(self.correr([0], abierto=lambda p: True)[1], [0])

    def test_espera_al_escritorio(self):
        env, vueltas = {}, []

        def systemd():
            vueltas.append(1)
            return {"WAYLAND_DISPLAY": "wayland-0"} if len(vueltas) == 3 else {}
        self.assertTrue(arr.esperar_escritorio(env, systemd=systemd, dormir=lambda s: None))
        self.assertEqual(env["WAYLAND_DISPLAY"], "wayland-0")
        t = iter(range(1000))
        self.assertFalse(arr.esperar_escritorio({}, tope=5, systemd=dict, reloj=lambda: next(t), dormir=lambda s: None))

    def test_el_registro_no_guarda_el_pin(self):
        # 0.112: la salida de LaZoo ya se guarda (hace falta para saber qué pasó), pero sin el PIN:
        # arranque_linux pone LAZO_SIN_PIN y lazo.start() no lo escribe (test_v112.Registro).
        codigo = Path(arr.__file__).read_text(encoding="utf-8")
        self.assertIn('env["LAZO_SIN_PIN"] = "1"', codigo)
        self.assertNotIn("PAIRING", codigo)

    def test_marcado_solo_si_va_a_arrancar(self):
        bandeja_linux.set_autostart(True)
        self.assertTrue(bandeja_linux.autostart_enabled())
        t = self.archivo.read_text(encoding="utf-8")
        self.assertIn("arranque_linux.py", t)
        self.archivo.write_text(t.replace("enabled=true", "enabled=false"), encoding="utf-8")
        self.assertFalse(bandeja_linux.autostart_enabled(), "apagado desde el escritorio")
        self.assertFalse(bandeja_linux.reparar_autostart(), "y no se enciende solo")
        bandeja_linux.set_autostart(True)
        self.assertTrue(bandeja_linux.autostart_enabled())

    def test_al_cambiar_de_carpeta_arranca_la_nueva(self):
        bandeja_linux.set_autostart(True)
        bueno = self.archivo.read_text(encoding="utf-8")
        self.archivo.write_text(bueno.replace(str(ROOT), "/home/u/LaZoo-0.99-linux"), encoding="utf-8")
        self.assertTrue(bandeja_linux.reparar_autostart())
        self.assertEqual(self.archivo.read_text(encoding="utf-8"), bueno)
        bandeja_linux.set_autostart(False)
        self.assertFalse(bandeja_linux.reparar_autostart())
        self.assertFalse(self.archivo.exists())

    def test_carpetas_con_espacios(self):
        self.assertEqual(bandeja_linux._comillas("/a/LaZoo 1"), '"/a/LaZoo 1"')
        self.assertEqual(bandeja_linux._comillas("/a/50% $x"), '"/a/50%% \\\\$x"')
        self.assertEqual(bandeja_linux._comillas("/a/b.py"), "/a/b.py")

    def test_en_windows_tambien_arranca_el_nuevo(self):
        puesto = []
        self.assertTrue(bandeja.reparar_autorun(lambda: '"C:\\viejo\\LaZoo.exe"', puesto.append))
        self.assertEqual(puesto, [True])
        self.assertFalse(bandeja.reparar_autorun(lambda: None, puesto.append), "sin marcar, no se marca")
        self.assertFalse(bandeja.reparar_autorun(bandeja.autorun_command, puesto.append))


class SponsorBlockVuelve(unittest.TestCase):
    def test_un_fallo_no_lo_apaga_para_siempre(self):
        for obj in (sigues.Sigues(), mando.Mando()):
            descansar = getattr(obj, "_descansar", None) or (lambda o=obj: sigues.Sigues._descansar(o))
            descansar()
            obj.descanso.cancel()
            self.assertTrue(obj.disabled)
            self.assertEqual(obj.descanso.interval, 30)
            obj._despertar_de_fallo()
            self.assertFalse(obj.disabled)
            descansar()
            obj.descanso.cancel()
            self.assertEqual(obj.descanso.interval, 60)


class Panel(unittest.TestCase):
    def test_avisa_si_falta_el_permiso(self):
        with mock.patch.object(borde, "_wayland", lambda: True):
            self.assertIn("falta un permiso", borde.aviso_wayland(True, lambda: (False, "pulsa «Arreglar»")))
            bien = SimpleNamespace(error="")
            self.assertEqual(borde.aviso_wayland(True, lambda: (True, ""), bien), "")
            self.assertIn("tecla rápida", borde.aviso_wayland(True, lambda: (True, ""), SimpleNamespace(error="OSError: x")))
            self.assertEqual(borde.aviso_wayland(False, lambda: (False, "x")), "")

    def test_version(self):
        self.assertEqual((lazo.VERSION, pcapc.VERSION, (ROOT / "VERSION.txt").read_text().strip()), ("0.112",) * 3)
        self.assertIn("Novedad 0.109", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertIn("- 0.109 (rama `claude/linux-windows-borde`", (ROOT / "AGENTS.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
