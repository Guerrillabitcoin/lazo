"""Pruebas de la 0.110: pasar archivos entre PCs emparejados desde la caja «Archivos».

    python3 test_v110.py

Dos LaZoo de verdad (dos procesos, cada uno en su copia y con su carpeta): A añade a B con su PIN.
A → B va directo (A tiene la clave de B). B → A espera en B y A lo recoge al sincronizar.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import entrepcs  # noqa: E402
import lazo  # noqa: E402
import pcapc  # noqa: E402
import protocol  # noqa: E402
import puente  # noqa: E402
from test_v076 import _esperar, _libre, _req  # noqa: E402

MESA = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")


def _subir(port, nombre, datos):
    r = urllib.request.Request(f"http://127.0.0.1:{port}/api/files", data=datos, method="POST",
                               headers={"X-Lazo-Local": "1", "Content-Type": "application/octet-stream", "X-Filename": nombre})
    with urllib.request.urlopen(r, timeout=30) as res:
        return json.loads(res.read())["file"]["id"]


class Mensaje(unittest.TestCase):
    def test_ida_y_vuelta(self):
        cab, datos = entrepcs.desempaquetar(entrepcs.empaquetar({"que": "trozo", "i": 3, "n": "añó"}, b"\x00\xff" * 9))
        self.assertEqual((cab, datos), ({"que": "trozo", "i": 3, "n": "añó"}, b"\x00\xff" * 9))

    def test_basura(self):
        for malo in (b"", b"\x00\x00", b"\x00\x00\xff\xff{}", b"\x00\x00\x00\x02[]", b"\x00\x00\x00\x05{}"):
            with self.assertRaises((ValueError, UnicodeError)):
                entrepcs.desempaquetar(malo)

    def test_cabe_un_trozo(self):
        self.assertGreater(entrepcs.MAX_CUERPO, puente.CHUNK + protocol.MIN_SEALED + 4096)


class Receptor(unittest.TestCase):
    """El lado que recibe, sin red."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.up = puente.Uploads(lambda: Path(self.d) / "recibidos")
        self.e = entrepcs.EntrePCs(uploads=lambda: self.up, carpeta=lambda: Path(self.d))
        self._antes = pcapc.AJUSTES.archivos
        self.addCleanup(setattr, pcapc.AJUSTES, "archivos", self._antes)
        pcapc.AJUSTES.archivos = True

    def manda(self, who, nombre, datos):
        r, _ = self.e.atender(who, "Torre", {"que": "empieza", "nombre": nombre, "size": len(datos), "huella": "h"}, b"")
        self.e.atender(who, "Torre", {"que": "trozo", "id": r["id"], "i": 0}, datos)
        return self.e.atender(who, "Torre", {"que": "fin", "id": r["id"], "sha256": hashlib.sha256(datos).hexdigest()}, b"")[0]

    def test_llega_y_se_apunta_de_quien(self):
        r = self.manda("aa11", "informe.pdf", b"hola" * 100)
        self.assertEqual((Path(self.d) / "recibidos" / "informe.pdf").read_bytes(), b"hola" * 100)
        self.assertEqual(r["nombre"], "informe.pdf")
        self.assertEqual(self.e.recibidos(), {"informe.pdf": "Torre"})
        otra = entrepcs.EntrePCs(uploads=lambda: self.up, carpeta=lambda: Path(self.d))
        self.assertEqual(otra.recibidos(), {"informe.pdf": "Torre"}, "se recuerda tras reiniciar")

    def test_el_nombre_no_sale_de_la_carpeta(self):
        for malo in ("../../fuera.txt", "C:\\Windows\\x.dll", "/etc/passwd", "..", "CON"):
            r = self.manda("aa11", malo, b"x")
            ruta = (Path(self.d) / "recibidos" / r["nombre"]).resolve()
            self.assertEqual(ruta.parent, (Path(self.d) / "recibidos").resolve(), malo)
        self.assertFalse((Path(self.d) / "fuera.txt").exists())

    def test_apagado_no_recibe(self):
        pcapc.AJUSTES.archivos = False
        with self.assertRaises(entrepcs.ErrorArchivo) as c:
            self.e.atender("aa11", "Torre", {"que": "empieza", "nombre": "a", "size": 1}, b"")
        self.assertEqual(c.exception.code, 403)

    def test_pasa_del_tope(self):
        with self.assertRaises(entrepcs.ErrorArchivo) as c:
            self.e.atender("aa11", "Torre", {"que": "empieza", "nombre": "a", "size": puente.MAX_FILE + 1}, b"")
        self.assertIn("límite", str(c.exception))

    def test_un_pc_no_escribe_en_el_envio_de_otro(self):
        r, _ = self.e.atender("aa11", "Torre", {"que": "empieza", "nombre": "a.bin", "size": 3, "huella": "h"}, b"")
        with self.assertRaises(entrepcs.ErrorArchivo):
            self.e.atender("bb22", "Otro", {"que": "trozo", "id": r["id"], "i": 0}, b"mal")
        with self.assertRaises(entrepcs.ErrorArchivo):
            self.e.atender("bb22", "Otro", {"que": "fin", "id": r["id"], "sha256": ""}, b"")

    def test_danado_no_se_queda(self):
        r, _ = self.e.atender("aa11", "Torre", {"que": "empieza", "nombre": "a.bin", "size": 3, "huella": "h"}, b"")
        self.e.atender("aa11", "Torre", {"que": "trozo", "id": r["id"], "i": 0}, b"abc")
        with self.assertRaises(entrepcs.ErrorArchivo) as c:
            self.e.atender("aa11", "Torre", {"que": "fin", "id": r["id"], "sha256": "0" * 64}, b"")
        self.assertIn("dañado", str(c.exception))
        self.assertFalse((Path(self.d) / "recibidos" / "a.bin").exists())

    def test_solo_recoge_lo_suyo(self):
        with self.assertRaises(entrepcs.ErrorArchivo) as c:
            self.e.atender("aa11", "Torre", {"que": "dame", "id": "no-existe", "i": 0}, b"")
        self.assertEqual(c.exception.code, 404)
        self.assertEqual(self.e.pendientes_para("aa11"), [])


class DosPCs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.procs, cls.dirs, cls.rec = [], [], {}
        cls.a = cls._lanza("123456")
        cls.b = cls._lanza("654321")
        _req(cls.a, "POST", "/api/pcapc/nombre", {"nombre": "Sobremesa"})
        _req(cls.b, "POST", "/api/pcapc/nombre", {"nombre": "Portátil"})
        _req(cls.b, "POST", "/api/pcapc/permitir", {"on": True})
        code, r = _req(cls.a, "POST", "/api/pcapc/anadir", {"destino": f"127.0.0.1:{cls.b}", "pin": "654321"})
        assert code == 200, r
        assert _esperar(lambda: _req(cls.a, "GET", "/api/pcapc")[1]["pcs"]), "no se emparejaron"
        assert _esperar(lambda: _req(cls.b, "GET", "/api/archivos-pc")[1]["destinos"]), "B no ve a A"
        if os.environ.get("LAZO_PRUEBA_A_MANO", "1") == "1" and cls.__module__ == __name__:
            for port in (cls.a, cls.b):  # 0.113: aquí se prueba el envío a mano; lo automático, en test_v113
                _req(port, "POST", "/api/archivos-pc", {"compartir": False})

    @classmethod
    def _lanza(cls, pin):
        d = tempfile.mkdtemp()
        codigo = Path(d) / "lazoo"
        codigo.mkdir()
        for f in ROOT.glob("*.py"):
            if not f.name.startswith("test_"):
                shutil.copy(f, codigo / f.name)
        for f in ("VERSION.txt", "medios.ps1", "llamada.ps1", "permitir.ps1"):
            if (ROOT / f).exists():
                shutil.copy(ROOT / f, codigo / f)
        shutil.copytree(ROOT / "static", codigo / "static")
        port = _libre()
        cls.rec[port] = codigo / "Fotos"
        env = dict(os.environ, LAZO_DATOS=str(Path(d) / "datos"), LAZO_AUTOAPPROVE="1", HOME=d)
        for k in ("DISPLAY", "WAYLAND_DISPLAY"):
            env.pop(k, None)
        p = subprocess.Popen([sys.executable, "lazo.py", "--host", "127.0.0.1", "--port", str(port), "--pin", pin, "--no-browser",
                              "--sin-portapapeles", "--sin-vigilante", "--sin-anuncios", "--sin-despierto"],
                             cwd=codigo, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.procs.append(p)
        cls.dirs.append(d)
        assert _esperar(lambda: _req(port, "GET", "/api/pcapc")[0] == 200, 40), "LaZoo no arrancó"
        return port

    @classmethod
    def tearDownClass(cls):
        for p in cls.procs:
            p.terminate()
        for p in cls.procs:
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
        for d in cls.dirs:
            shutil.rmtree(d, ignore_errors=True)

    def destino(self, port):
        return _req(port, "GET", "/api/archivos-pc")[1]["destinos"][0]

    def envio(self, port, ident):
        return next(e for e in _req(port, "GET", "/api/archivos-pc")[1]["envios"] if e["id"] == ident)

    def pasar(self, de, a, nombre, datos, modo):
        fid = _subir(de, nombre, datos)
        d = self.destino(de)
        self.assertEqual(d["modo"], modo)
        code, r = _req(de, "POST", "/api/archivos-pc", {"enviar": fid, "a": d["id"]})
        self.assertEqual(code, 200, r)
        ident = r["envios"][0]["id"]
        self.assertTrue(_esperar(lambda: self.envio(de, ident)["estado"] in ("hecho", "error"), 60), self.envio(de, ident))
        e = self.envio(de, ident)
        self.assertEqual(e["estado"], "hecho", e)
        self.assertEqual((self.rec[a] / nombre).read_bytes(), datos)
        return e

    def test_1_directo_pequeno_y_grande(self):
        self.assertTrue(_esperar(lambda: self.destino(self.a)["nombre"] == "Portátil"), self.destino(self.a))
        self.pasar(self.a, self.b, "nota ñ.txt", b"hola desde A\n" * 50, "directo")
        grande = os.urandom(puente.CHUNK * 2 + 12345)  # tres trozos, va a disco sin cifrar en la caja
        self.pasar(self.a, self.b, "LaZoo-0.110-linux.tar.gz", grande, "directo")
        rec = _req(self.b, "GET", "/api/archivos-pc")[1]["recibidos"]
        self.assertEqual(rec.get("LaZoo-0.110-linux.tar.gz"), "Sobremesa")
        fotos = [p["name"] for p in _req(self.b, "GET", "/api/photos")[1]["photos"]]
        self.assertIn("LaZoo-0.110-linux.tar.gz", fotos, "sale en la lista de recibidos del otro Panel")

    def test_2_el_que_no_tiene_la_clave_lo_deja_y_el_otro_lo_recoge(self):
        self.assertTrue(_esperar(lambda: self.destino(self.b)["nombre"] == "Sobremesa"), self.destino(self.b))
        datos = os.urandom(puente.CHUNK + 777)
        self.pasar(self.b, self.a, "de-vuelta.bin", datos, "recoge")
        self.assertEqual(_req(self.a, "GET", "/api/archivos-pc")[1]["recibidos"].get("de-vuelta.bin"), "Portátil")

    def test_3_repetido_no_duplica(self):
        e = self.pasar(self.a, self.b, "nota ñ.txt", b"hola desde A\n" * 50, "directo")
        self.assertIn("Ya lo tenía", e["mensaje"])
        self.assertFalse((self.rec[self.b] / "nota ñ (2).txt").exists())

    def test_4_apagado_alli_lo_dice(self):
        _req(self.b, "POST", "/api/archivos-pc", {"recibir": False})
        try:
            fid = _subir(self.a, "no-entra.txt", b"x" * 10)
            r = _req(self.a, "POST", "/api/archivos-pc", {"enviar": fid, "a": self.destino(self.a)["id"]})[1]
            ident = r["envios"][0]["id"]
            self.assertTrue(_esperar(lambda: self.envio(self.a, ident)["estado"] == "error", 20))
            self.assertIn("Recibir archivos", self.envio(self.a, ident)["mensaje"])
            self.assertFalse((self.rec[self.b] / "no-entra.txt").exists())
        finally:
            _req(self.b, "POST", "/api/archivos-pc", {"recibir": True})

    def test_5_sin_firma_no_entra(self):
        for cuerpo, cabeceras in ((b"{}", {"X-Lazo-Local": "1"}), (entrepcs.empaquetar({"que": "empieza", "nombre": "x", "size": 1}), {})):
            req = urllib.request.Request(f"http://127.0.0.1:{self.b}{entrepcs.RUTA}", data=cuerpo, method="POST", headers=cabeceras)
            with self.assertRaises(urllib.error.HTTPError) as caja:
                urllib.request.urlopen(req, timeout=5)
            self.assertEqual(caja.exception.code, 401)

    def test_6_el_panel_es_solo_de_este_pc(self):
        self.assertEqual(lazo.Handler._local_only.__name__, "_local_only")
        src = (ROOT / "lazo.py").read_text(encoding="utf-8")
        self.assertIn('self._local_only(_archivos_pc)', src)
        self.assertIn('self._local_only(lambda _body: entrepcs.ENTRE.ver())', src)


class Antiguo(unittest.TestCase):
    def test_un_lazoo_anterior_lo_dice_claro(self):
        e = entrepcs.EntrePCs(pedir_fn=lambda *a, **k: (404, {}, b""))
        envio = {"id": "x", "a": "d:pc1", "estado": "enviando", "hecho": 0, "mensaje": ""}
        e._fuentes["x"] = type("F", (), {"nombre": "a", "size": 1, "huella": "h", "total": 1})()
        antes = pcapc.PCS
        pcapc.PCS = type("P", (), {"buscar": staticmethod(lambda p: {"id": "pc1"}), "clave": staticmethod(lambda p: b"k" * 32)})()
        try:
            e._empujar(envio)
        finally:
            pcapc.PCS = antes
        self.assertEqual((envio["estado"], envio["mensaje"]), ("error", entrepcs.ANTIGUO))


class Entrega(unittest.TestCase):
    def test_panel(self):
        for trozo in ('id="recibir-pc"', '"Enviar a " + d.nombre', "/api/archivos-pc", "los ven el móvil y tus otros PC"):
            self.assertIn(trozo, MESA)

    def test_nada_nuevo_a_internet(self):
        src = (ROOT / "entrepcs.py").read_text(encoding="utf-8")
        self.assertNotIn("http://", src)
        self.assertNotIn("https://", src)
        self.assertIn("ip_de_lan", (ROOT / "pcapc.py").read_text(encoding="utf-8").split("def peticion_bytes")[1].split("def peticion(")[0])

    def test_version(self):
        self.assertEqual((lazo.VERSION, pcapc.VERSION, (ROOT / "VERSION.txt").read_text().strip()), ("0.114",) * 3)
        self.assertIn("Novedad 0.110", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertIn("- 0.110 (rama `claude/archivos-entre-pcs`", (ROOT / "AGENTS.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
