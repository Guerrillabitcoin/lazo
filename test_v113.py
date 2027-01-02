"""Pruebas de la 0.113: los archivos de la caja «Archivos» se comparten solos entre tus PCs.

    python3 test_v113.py

El dueño (23 dic): «lo que no funciona es lo de los ficheros… enviarlos», con una captura del Panel del
Linux: «No llego al otro PC (192.168.1.139:8787)». El Linux tenía apuntado el Windows en una dirección
antigua y LaZoo solo probaba ese camino, aunque el Windows visitaba al Linux cada 5 s y podía
recogerlo. Y: «debe ser una nube compartida con los 3 dispositivos compartiendo».
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import control  # noqa: E402
import entrepcs  # noqa: E402
import lazo  # noqa: E402
import pcapc  # noqa: E402
import puente  # noqa: E402
import sincro  # noqa: E402
import test_v110  # noqa: E402
from test_v076 import _esperar, _req  # noqa: E402
from test_v110 import _subir  # noqa: E402

MESA = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")


class Base(unittest.TestCase):
    """Un PC de mentira: una mesa con archivos, una carpeta de recibidos y otros PCs en la lista."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        self.rec = self.d / "recibidos"
        self.rec.mkdir()
        self.up = puente.Uploads(lambda: self.rec)
        self.pedidos = []
        self.contesta = lambda cab, datos: (200, {"ya": True}, b"")
        self.e = entrepcs.EntrePCs(uploads=lambda: self.up, carpeta=lambda: self.d,
                                   pedir_fn=lambda fila, kd, cab, datos=b"", timeout=30: self._pedir(cab, datos))
        self.mesa = {}  # id → (nombre, datos, at)
        self.pcs = [{"id": "p" * 32, "host": "192.168.1.139", "puerto": 8787, "nombre": "Sobremesa", "clave": "pc:aaaa"}]
        self.aprobados = []
        self.e.aprobados = lambda: list(self.aprobados)
        falsos = mock.Mock(listar=lambda: list(self.pcs), buscar=lambda pid: next((p for p in self.pcs if p["id"] == pid), None),
                           clave=lambda pid: b"k" * 32)
        for objeto, nombre, valor in (
                (pcapc, "PCS", falsos), (control, "received_dir", lambda: self.rec),
                (control, "list_files", lambda: {"files": [{"id": i, "name": n, "size": len(d), "at": at} for i, (n, d, at) in self.mesa.items()]}),
                (control, "file_path", self._ruta), (control, "read_file", lambda i: (self.mesa[i][0], self.mesa[i][1])),
                (sincro, "ENTRANTES", {}), (sincro, "VERSIONES", {})):
            p = mock.patch.object(objeto, nombre, valor)
            p.start()
            self.addCleanup(p.stop)
        antes = (pcapc.AJUSTES.archivos, pcapc.AJUSTES.compartir_archivos)
        self.addCleanup(lambda: (setattr(pcapc.AJUSTES, "archivos", antes[0]), setattr(pcapc.AJUSTES, "compartir_archivos", antes[1])))
        pcapc.AJUSTES.archivos = pcapc.AJUSTES.compartir_archivos = True

    def _ruta(self, i):
        if i not in self.mesa:
            raise control.ControlError("ese archivo ya no está")
        n, d, at = self.mesa[i]
        return {"id": i, "name": n, "size": len(d), "at": at}, self.d / i

    def _pedir(self, cab, datos):
        self.pedidos.append(cab.get("que"))
        r = self.contesta(cab, datos)
        if isinstance(r, Exception):
            raise r
        return r

    def pon(self, ident, nombre, datos=b"hola"):
        self.mesa[ident] = (nombre, datos, 1000 + len(self.mesa))

    def tambien_nos_visita(self, hace=1.0):
        self.aprobados.append({"id": "v" * 32, "es_pc": True, "state": "aprobado", "label": "PC · Sobremesa", "clave": "pc:aaaa"})
        sincro.ENTRANTES["v" * 32] = {"visto": time.time() - hace, "pc_id": "aaaa"}


class Camino(Base):
    def test_un_destino_por_pc_con_sus_dos_caminos(self):
        self.tambien_nos_visita()
        self.aprobados.append({"id": "o" * 32, "es_pc": True, "state": "aprobado", "label": "PC · Portátil", "clave": "pc:bbbb"})
        d = self.e.destinos()
        self.assertEqual([(x["id"], x["directo"], x["recoge"], x["modo"]) for x in d],
                         [("d:" + "p" * 32, "p" * 32, "v" * 32, "directo"), ("r:" + "o" * 32, "", "o" * 32, "recoge")])

    def test_si_nos_visita_ahora_lo_recoge_el(self):
        self.tambien_nos_visita(hace=2)
        self.pon("aaaa0001", "foto.png")
        e = self.e.enviar("aaaa0001", "d:" + "p" * 32, hilo=False)
        self.assertEqual((e["estado"], e["a"], e["modo"]), ("esperando", "r:" + "v" * 32, "recoge"))
        self.assertEqual(self.pedidos, [], "no se intenta la dirección guardada")
        self.assertEqual([x["nombre"] for x in self.e.pendientes_para("v" * 32)], ["foto.png"])

    def test_sin_visita_reciente_se_empuja(self):
        self.tambien_nos_visita(hace=entrepcs.RECIENTE + 5)
        self.pon("aaaa0001", "foto.png")
        e = self.e.enviar("aaaa0001", "d:" + "p" * 32, hilo=False)
        self.assertEqual(self.pedidos, ["empieza"])
        self.assertEqual(self.e.ver()["envios"][0]["estado"], "hecho", e)

    def test_el_caso_del_dueno_direccion_vieja_y_el_otro_lo_recoge(self):
        self.tambien_nos_visita(hace=entrepcs.RECIENTE + 5)  # hace rato que no viene: se prueba directo
        self.contesta = lambda cab, datos: pcapc.ErrorPC("No llego al otro PC (192.168.1.139:8787): ¿está encendido y con LaZoo abierto?")
        self.pon("aaaa0001", "Trezor-Suite.AppImage")
        self.e.enviar("aaaa0001", "d:" + "p" * 32, hilo=False)
        e = self.e.ver()["envios"][0]
        self.assertEqual((e["estado"], e["a"]), ("esperando", "r:" + "v" * 32), e)
        self.assertIn("192.168.1.139", e["mensaje"])
        self.assertIn("espera a que lo recoja", e["mensaje"])
        cab, datos = self.e.atender("v" * 32, "Sobremesa", {"que": "dame", "id": e["id"], "i": 0}, b"")
        self.assertEqual(datos, b"hola")
        self.e.atender("v" * 32, "Sobremesa", {"que": "recogido", "id": e["id"], "ok": True}, b"")
        self.assertEqual(self.e.ver()["envios"][0]["estado"], "hecho")

    def test_ya_no_nos_acepta_tambien_espera(self):
        self.tambien_nos_visita(hace=entrepcs.RECIENTE + 5)
        self.contesta = lambda cab, datos: (401, {"error": "expulsado", "kicked": True}, b"")
        self.pon("aaaa0001", "a.txt")
        self.e.enviar("aaaa0001", "d:" + "p" * 32, hilo=False)
        e = self.e.ver()["envios"][0]
        self.assertEqual(e["estado"], "esperando")
        self.assertIn("ya no acepta a este PC", e["mensaje"])

    def test_sin_otro_camino_el_error_se_dice(self):
        self.contesta = lambda cab, datos: pcapc.ErrorPC("No llego al otro PC (192.168.1.139:8787)")
        self.pon("aaaa0001", "a.txt")
        self.e.enviar("aaaa0001", "d:" + "p" * 32, hilo=False)
        e = self.e.ver()["envios"][0]
        self.assertEqual(e["estado"], "error")
        self.assertIn("No llego al otro PC", e["mensaje"])

    def test_lo_que_se_corto_a_medias_se_vuelve_a_ofrecer(self):
        self.tambien_nos_visita()
        self.pon("aaaa0001", "grande.bin", b"x" * 10)
        e = self.e.enviar("aaaa0001", "d:" + "p" * 32, hilo=False)
        self.e.atender("v" * 32, "Sobremesa", {"que": "dame", "id": e["id"], "i": 0}, b"")
        self.assertEqual(self.e.ver()["envios"][0]["estado"], "enviando")
        self.assertEqual(len(self.e.pendientes_para("v" * 32)), 1, "antes se quedaba «enviando» para siempre")


class Solos(Base):
    def test_lo_que_entra_se_manda_solo_y_una_vez(self):
        self.pon("aaaa0001", "a.txt")
        self.pon("aaaa0002", "b.txt")
        self.assertEqual(self.e.repartir(directo="p" * 32, hilo=False), 2)
        self.assertEqual([x["estado"] for x in self.e.ver()["envios"]], ["hecho", "hecho"])
        self.assertEqual(self.e.repartir(directo="p" * 32, hilo=False), 0, "lo que ya tiene no se le manda otra vez")
        otra = entrepcs.EntrePCs(uploads=lambda: self.up, carpeta=lambda: self.d)  # LaZoo se cierra y se abre
        otra.aprobados = lambda: []
        self.assertEqual(otra.repartir(directo="p" * 32, hilo=False), 0, "y se acuerda al reiniciar")
        self.pon("aaaa0003", "c.txt")
        self.assertEqual(self.e.repartir(directo="p" * 32, hilo=False), 1)

    def test_como_mucho_dos_a_la_vez_con_cada_pc(self):
        self.tambien_nos_visita()
        for n in range(5):
            self.pon(f"aaaa000{n}", f"{n}.txt")
        self.assertEqual(self.e.repartir(recoge="v" * 32), entrepcs.MAX_AUTO)
        self.assertEqual(len(self.e.pendientes_para("v" * 32)), entrepcs.MAX_AUTO)
        self.assertEqual(self.e.repartir(recoge="v" * 32), 0, "hasta que se lleve esos, no hay más")

    def test_apagado_no_manda_nada_solo(self):
        pcapc.AJUSTES.compartir_archivos = False
        self.pon("aaaa0001", "a.txt")
        self.assertEqual(self.e.repartir(directo="p" * 32, hilo=False), 0)
        self.assertEqual(self.e.ver()["reparto"], {})
        self.assertFalse(self.e.ver()["compartir"])

    def test_lo_del_movil_tambien_y_solo_lo_del_movil(self):
        (self.rec / "foto del móvil.jpg").write_bytes(b"jpg")
        (self.rec / "cosa mía que ya estaba.pdf").write_bytes(b"pdf")
        (self.rec / "de otro pc.bin").write_bytes(b"bin")
        self.e._apuntar("de otro pc.bin", "Portátil")
        self.e.nuevo_del_movil("foto del móvil.jpg")
        self.e.nuevo_del_movil("de otro pc.bin")  # aunque se apuntara: lo que vino de un PC no se reenvía
        self.e.nuevo_del_movil("carpeta/dentro.jpg")
        self.assertEqual([f["ref"] for f in self.e.locales()], ["m:foto del móvil.jpg"])
        self.assertEqual(self.e.repartir(directo="p" * 32, hilo=False), 1)
        self.assertEqual(self.e.ver()["envios"][0]["nombre"], "foto del móvil.jpg")

    def test_un_fallo_no_se_repite_cada_cinco_segundos(self):
        self.contesta = lambda cab, datos: (403, {"error": "Ese PC tiene apagado «Recibir archivos de mis otros PC»."}, b"")
        self.pon("aaaa0001", "a.txt")
        self.assertEqual(self.e.repartir(directo="p" * 32, hilo=False), 1)
        self.assertEqual(self.e.ver()["envios"][0]["estado"], "error")
        self.assertEqual(self.e.repartir(directo="p" * 32, hilo=False), 0)
        self.e.envios[0]["at"] -= entrepcs.REINTENTO + 1
        self.assertEqual(self.e.repartir(directo="p" * 32, hilo=False), 1)
        self.assertEqual(len(self.e.ver()["envios"]), 1, "el intento nuevo sustituye al viejo")

    def test_cancelado_no_vuelve(self):
        self.tambien_nos_visita()
        self.pon("aaaa0001", "a.txt")
        self.e.repartir(recoge="v" * 32)
        self.e.quitar(self.e.ver()["envios"][0]["id"])
        self.assertEqual(self.e.repartir(recoge="v" * 32), 0)

    def test_el_panel_sabe_como_va_cada_uno(self):
        self.pon("aaaa0001", "a.txt")
        self.pon("aaaa0002", "b.txt")
        self.assertEqual([x["estado"] for x in self.e.ver()["reparto"]["aaaa0001"]], ["pendiente"])
        self.e.enviar("aaaa0001", "d:" + "p" * 32, hilo=False)
        v = self.e.ver()
        self.assertEqual(v["reparto"]["aaaa0001"][0]["estado"], "hecho")
        self.assertEqual(v["reparto"]["aaaa0002"][0]["estado"], "pendiente")
        self.assertTrue(v["compartir"])

    def test_los_pequenos_no_se_abren_hasta_mandarlos(self):
        self.tambien_nos_visita()
        self.pon("aaaa0001", "a.txt")
        leidos = []
        with mock.patch.object(control, "read_file", side_effect=lambda i: (leidos.append(i), ("a.txt", b"hola"))[1]):
            self.e.repartir(recoge="v" * 32)
            self.assertEqual(leidos, [], "esperando no ocupa memoria")
            e = self.e.ver()["envios"][0]
            self.e.atender("v" * 32, "Sobremesa", {"que": "dame", "id": e["id"], "i": 0}, b"")
            self.assertEqual(leidos, ["aaaa0001"])


class Movil(Base):
    def test_el_movil_ve_y_baja_lo_que_llego_de_otro_pc(self):
        (self.rec / "LaZoo-linux.tar.gz").write_bytes(b"tar" * 10)
        self.e._apuntar("LaZoo-linux.tar.gz", "Sobremesa")
        self.e._apuntar("borrado.bin", "Sobremesa")
        filas = self.e.para_movil()
        self.assertEqual([(f["name"], f["size"], f["de"], f["raw"]) for f in filas], [("LaZoo-linux.tar.gz", 30, "Sobremesa", True)])
        self.assertRegex(filas[0]["id"], r"^[0-9a-f]{8}$")
        self.assertEqual(filas[0]["ruta"], str((self.rec / "LaZoo-linux.tar.gz").resolve()))

    def test_la_mesa_resuelve_esos_archivos(self):
        (self.rec / "de otro.bin").write_bytes(b"0123456789")
        self.e._apuntar("de otro.bin", "Sobremesa")
        mock.patch.stopall()  # la mesa de verdad, no la de mentira
        with mock.patch.object(control, "received_dir", lambda: self.rec), \
                mock.patch.object(control, "EXTRA_FILES", self.e.para_movil), \
                mock.patch.object(entrepcs, "ENTRE", self.e):
            ident = self.e.para_movil()[0]["id"]
            fila, ruta = control.file_path(ident)
            self.assertEqual((fila["name"], ruta), ("de otro.bin", (self.rec / "de otro.bin").resolve()))
            self.assertEqual(control.read_file(ident), ("de otro.bin", b"0123456789"))
            with self.assertRaises(control.ControlError) as c:
                control.delete_file(ident)
            self.assertIn("Panel del PC", str(c.exception))
            self.assertTrue((self.rec / "de otro.bin").exists())
            with self.assertRaises(control.ControlError):
                control.file_path("ffffffff")
            del_movil = [f["name"] for f in lazo._lista_archivos(True)["files"]]
            del_panel = [f["name"] for f in lazo._lista_archivos(False)["files"]]
            self.assertIn("de otro.bin", del_movil)
            self.assertNotIn("de otro.bin", del_panel, "el Panel ya lo enseña con los recibidos")
            self.assertNotIn("ruta", json.dumps(lazo._lista_archivos(True)), "la ruta del disco no sale del PC")


class DosPCs(unittest.TestCase):
    """Dos LaZoo de verdad. A añadió a B (A tiene la clave de B; B solo ve que A le visita)."""

    setUpClass = classmethod(lambda cls: test_v110.DosPCs.setUpClass.__func__(cls))
    tearDownClass = classmethod(lambda cls: test_v110.DosPCs.tearDownClass.__func__(cls))
    _lanza = classmethod(lambda cls, pin: test_v110.DosPCs._lanza.__func__(cls, pin))

    def llega(self, a, nombre, datos, tope=40):
        return _esperar(lambda: (self.rec[a] / nombre).is_file() and (self.rec[a] / nombre).read_bytes() == datos, tope)

    def test_1_de_a_a_b_solo(self):
        datos = os.urandom(puente.CHUNK + 4321)
        _subir(self.a, "instalador.tar.gz", datos)
        self.assertTrue(self.llega(self.b, "instalador.tar.gz", datos), _req(self.a, "GET", "/api/archivos-pc")[1])
        self.assertEqual(_req(self.b, "GET", "/api/archivos-pc")[1]["recibidos"].get("instalador.tar.gz"), "Sobremesa")
        time.sleep(7)  # una vuelta de sincronización más: no rebota
        self.assertFalse((self.rec[self.a] / "instalador.tar.gz").exists(), "lo que vino de A no vuelve a A")
        v = _req(self.a, "GET", "/api/archivos-pc")[1]
        self.assertTrue(all(x["estado"] == "hecho" for filas in v["reparto"].values() for x in filas), v["reparto"])

    def test_2_de_b_a_a_solo_aunque_b_no_tenga_la_clave(self):
        datos = b"nota del portatil\n" * 100
        _subir(self.b, "desde-b.txt", datos)
        self.assertTrue(self.llega(self.a, "desde-b.txt", datos), _req(self.b, "GET", "/api/archivos-pc")[1])

    def test_3_apagado_no_va_solo_y_el_boton_sigue(self):
        code, v = _req(self.a, "POST", "/api/archivos-pc", {"compartir": False})
        self.assertEqual((code, v["compartir"]), (200, False))
        try:
            fid = _subir(self.a, "a-mano.txt", b"solo si lo pido")
            time.sleep(8)
            self.assertFalse((self.rec[self.b] / "a-mano.txt").exists())
            d = _req(self.a, "GET", "/api/archivos-pc")[1]["destinos"][0]
            _req(self.a, "POST", "/api/archivos-pc", {"enviar": fid, "a": d["id"]})
            self.assertTrue(self.llega(self.b, "a-mano.txt", b"solo si lo pido"))
        finally:
            _req(self.a, "POST", "/api/archivos-pc", {"compartir": True})


    def test_4_el_caso_del_dueno_b_tiene_a_mal_apuntado_y_aun_asi_llega(self):
        # B también añadió a A (tiene su clave)… y luego A lo expulsó: el camino directo de B está muerto,
        # pero A sigue visitando a B. Antes B solo probaba el directo y decía «No llego al otro PC».
        _req(self.a, "POST", "/api/pcapc/permitir", {"on": True})
        code, r = _req(self.b, "POST", "/api/pcapc/anadir", {"destino": f"127.0.0.1:{self.a}", "pin": "123456"})
        self.assertEqual(code, 200, r)
        ver = lambda: _req(self.b, "GET", "/api/archivos-pc")[1]["destinos"]  # noqa: E731
        self.assertTrue(_esperar(lambda: len(ver()) == 1 and ver()[0]["directo"] and ver()[0]["recoge"], 40), ver())
        pcs = [d for d in _req(self.a, "GET", "/api/dispositivos")[1]["devices"] if d.get("es_pc")]
        self.assertEqual(len(pcs), 1, pcs)
        self.assertEqual(_req(self.a, "POST", "/api/dispositivos/expulsar", {"id": pcs[0]["id"]})[0], 200)
        datos = os.urandom(300_000)
        _subir(self.b, "Trezor-Suite.AppImage", datos)
        self.assertTrue(self.llega(self.a, "Trezor-Suite.AppImage", datos), _req(self.b, "GET", "/api/archivos-pc")[1]["envios"])
        e = _req(self.b, "GET", "/api/archivos-pc")[1]["envios"][0]
        self.assertEqual((e["estado"], e["modo"]), ("hecho", "recoge"), e)


class Entrega(unittest.TestCase):
    def test_panel(self):
        for trozo in ('id="compartir-pc"', "entre.reparto", '"m:" + row.item.name', "ya lo tiene", "pendiente (se manda solo"):
            self.assertIn(trozo, MESA)
        self.assertIn("anterior a la 0.111", MESA, "ese aviso habla de la 0.111, no de la versión de hoy")
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('de.textContent = "de " + item.de;', js, "en el móvil, lo que llegó de otro PC dice de cuál y no lleva «Quitar»")
        self.assertIn("except control.ControlError as exc:  # 0.113", (ROOT / "lazo.py").read_text(encoding="utf-8"))

    def test_nada_nuevo_a_internet_y_la_app_no_cambia(self):
        src = (ROOT / "entrepcs.py").read_text(encoding="utf-8")
        self.assertNotIn("http://", src.replace("http://127.0.0.1", ""))
        self.assertNotIn("https://", src)
        self.assertIn('versionCode="67"', (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8"))

    def test_version_y_notas(self):
        self.assertGreaterEqual(tuple(int(x) for x in (ROOT / "VERSION.txt").read_text().strip().split(".")), (0, 113))
        self.assertIn("Novedad 0.113", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertIn("- 0.113 (rama `claude/archivos-compartidos`", (ROOT / "AGENTS.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
