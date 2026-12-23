"""LaZoo 0.110: pasar archivos entre tus PCs emparejados, desde la caja «Archivos» del Panel.

Quién habla con quién (igual que sincro.py)
    Solo PCs emparejados con «Controlar otro PC». Todo va por `POST /api/pc/archivo`, firmado
    (X-Lazo-*) y sellado (LZ2) con la clave de ese dispositivo, solo por la red local.

    - Si ESTE PC tiene la clave del otro (lo añadió él): se lo manda directamente, a trozos.
    - Si no (solo el otro añadió a este): el archivo espera aquí y el otro lo recoge solo en su
      siguiente sincronización (cada 5 s), con la misma ruta.

El que recibe lo guarda en su carpeta de recibidos con `puente.Uploads`: a trozos en disco, con
el tope por archivo y el margen de disco del puente, nombre saneado y SHA-256 comprobado al
final. Un envío cortado se retoma donde iba. Nada se abre ni se ejecuta. Se puede apagar con
«Recibir archivos de mis otros PC». Nada sale a internet.

Mensaje (antes de sellar): 4 bytes con el largo de la cabecera, la cabecera en JSON y, detrás,
los bytes del trozo si los hay. La respuesta tiene la misma forma.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import struct
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

import puente

RUTA = "/api/pc/archivo"
MAX_CUERPO = puente.CHUNK + 16384  # un trozo sellado y su cabecera
MAX_ENVIOS = 30                    # los que recuerda el Panel
MAX_RECIBIDOS = 200
ARCHIVO_RECIBIDOS = "recibidos-de-pc.json"
ANTIGUO = "El otro PC tiene un LaZoo anterior a la 0.110: actualízalo para pasarle archivos."


class ErrorArchivo(Exception):
    """Error con mensaje en español; `code` es el HTTP con el que se contesta al otro PC."""

    def __init__(self, texto: str, code: int = 400) -> None:
        super().__init__(texto)
        self.code = code


def empaquetar(cab: dict, datos: bytes = b"") -> bytes:
    j = json.dumps(cab, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return struct.pack(">I", len(j)) + j + datos


def desempaquetar(crudo: bytes) -> tuple[dict, bytes]:
    if len(crudo) < 4:
        raise ValueError("mensaje corto")
    n = struct.unpack(">I", crudo[:4])[0]
    if n > 8192 or len(crudo) < 4 + n:
        raise ValueError("cabecera rara")
    cab = json.loads(crudo[4:4 + n].decode("utf-8"))
    if not isinstance(cab, dict):
        raise ValueError("cabecera rara")
    return cab, crudo[4 + n:]


def pedir(fila: dict, kd: bytes, cab: dict, datos: bytes = b"", timeout: float = 30.0) -> tuple[int, dict, bytes]:
    """Una petición a otro PC. Devuelve (código, cabecera, bytes)."""
    import pcapc

    code, crudo = pcapc.peticion_bytes(fila, RUTA, empaquetar(cab, datos), kd, timeout=timeout, max_resp=MAX_CUERPO)
    try:
        return code, *desempaquetar(crudo)
    except (ValueError, UnicodeError):
        try:  # un error en claro (401/403/404) o un LaZoo anterior
            j = json.loads(crudo.decode("utf-8") or "{}")
        except (ValueError, UnicodeError):
            j = {}
        return code, j if isinstance(j, dict) else {}, b""


class Fuente:
    """Un archivo de la caja «Archivos» de este PC, leído a trozos."""

    def __init__(self, file_id: str) -> None:
        import control

        fila, ruta = control.file_path(file_id)
        self.nombre, self.size = str(fila["name"]), int(fila["size"])
        self._ruta: Path | None = ruta if fila.get("raw") else None
        # Los pequeños están cifrados en disco (hasta 80 MB): se abren una vez en memoria.
        self._datos = None if self._ruta else control.read_file(file_id)[1]
        self.total = max(1, (self.size + puente.CHUNK - 1) // puente.CHUNK)
        self.huella = f"{file_id}:{self.size}:{int(fila.get('at') or 0)}"
        self._sha = ""

    def trozo(self, i: int) -> bytes:
        if not 0 <= i < self.total:
            raise ErrorArchivo("Trozo fuera de rango")
        if self._ruta is not None:
            return puente.read_chunk(self._ruta, i)
        return self._datos[i * puente.CHUNK:(i + 1) * puente.CHUNK]

    def sha256(self) -> str:
        if not self._sha:
            self._sha = puente.file_sha256(self._ruta) if self._ruta is not None else hashlib.sha256(self._datos).hexdigest()
        return self._sha


class EntrePCs:
    def __init__(self, uploads: Callable[[], Any] | None = None, carpeta: Callable[[], Path] | None = None,
                 pedir_fn: Callable[..., tuple[int, dict, bytes]] = pedir) -> None:
        self._uploads = uploads   # lazo.py pone los suyos (también cuando corre como programa principal)
        self.aprobados: Callable[[], list[dict]] = lambda: []
        self._carpeta = carpeta
        self.pedir = pedir_fn
        self.lock = threading.RLock()
        self.envios: list[dict] = []          # lo que este PC manda (lo pinta el Panel)
        self._fuentes: dict[str, Fuente] = {}  # envío → archivo abierto
        self._mios: dict[str, set[str]] = {}   # PC que manda → subidas que empezó aquí
        self._recogiendo: set[str] = set()
        self._recibidos: dict[str, str] | None = None

    # --- piezas de fuera -----------------------------------------------------------------
    def uploads(self) -> Any:
        if self._uploads is None:
            raise ErrorArchivo("LaZoo aún está arrancando", 503)
        return self._uploads()

    def _archivo_recibidos(self) -> Path:
        if self._carpeta is not None:
            return Path(self._carpeta()) / ARCHIVO_RECIBIDOS
        import recordar

        return recordar.data_dir() / ARCHIVO_RECIBIDOS

    @staticmethod
    def _recibe() -> bool:
        import pcapc

        return bool(getattr(pcapc.AJUSTES, "archivos", True))

    # --- a quién se puede mandar ------------------------------------------------------------
    def destinos(self) -> list[dict]:
        """Tus otros PCs: «directo» si este PC tiene su clave; «recoge» si solo él nos añadió."""
        import pcapc

        import sincro

        def version(ident: str) -> str | None:
            """La versión de LaZoo del otro PC: None = aún no ha sincronizado; "" = anterior a la 0.111."""
            return sincro.VERSIONES.get(ident)

        out, vistos = [], set()
        for pc in pcapc.PCS.listar():
            out.append({"id": "d:" + pc["id"], "nombre": pc.get("nombre") or pc["host"], "modo": "directo", "version": version(pc["id"])})
            vistos.add(pc.get("clave") or "")
        try:
            filas = self.aprobados()
        except Exception:  # noqa: BLE001
            filas = []
        for d in filas:
            if d.get("es_pc") and d.get("state") == "aprobado" and not d.get("duplicado") and (d.get("clave") or "?") not in vistos:
                out.append({"id": "r:" + d["id"], "nombre": d.get("apodo") or str(d.get("label") or d["id"][:4]).removeprefix("PC · "), "modo": "recoge",
                            "version": version(d["id"])})
        return out

    # --- mandar -----------------------------------------------------------------------------
    def enviar(self, file_id: str, destino: str, hilo: bool = True) -> dict:
        dest = next((d for d in self.destinos() if d["id"] == destino), None)
        if dest is None:
            raise ErrorArchivo("Ese PC ya no está en la lista")
        try:
            fuente = Fuente(str(file_id))
        except Exception as exc:  # noqa: BLE001 (ControlError: ya no está)
            raise ErrorArchivo(str(exc) or "ese archivo ya no está") from exc
        with self.lock:
            for e in self.envios:
                if e["archivo"] == file_id and e["a"] == destino and e["estado"] in ("enviando", "esperando"):
                    return dict(e)
            envio = {"id": secrets.token_hex(8), "archivo": str(file_id), "nombre": fuente.nombre, "size": fuente.size,
                     "a": destino, "a_nombre": dest["nombre"], "modo": dest["modo"], "hecho": 0, "total": fuente.total,
                     "estado": "enviando" if dest["modo"] == "directo" else "esperando", "mensaje": "", "at": int(time.time())}
            self.envios.insert(0, envio)
            self._fuentes[envio["id"]] = fuente
            for viejo in self.envios[MAX_ENVIOS:]:
                self._fuentes.pop(viejo["id"], None)
            del self.envios[MAX_ENVIOS:]
        if dest["modo"] == "directo":
            if hilo:
                threading.Thread(target=self._empujar, args=(envio,), name="lazo-archivo-pc", daemon=True).start()
            else:
                self._empujar(envio)
        return dict(envio)

    def _fin(self, envio: dict, estado: str, mensaje: str = "") -> None:
        with self.lock:
            envio["estado"], envio["mensaje"] = estado, mensaje
            if estado != "esperando":
                self._fuentes.pop(envio["id"], None)

    def _empujar(self, envio: dict) -> None:
        import pcapc

        try:
            fuente = self._fuentes[envio["id"]]
            pid = envio["a"][2:]
            fila = pcapc.PCS.buscar(pid)
            if fila is None or fila["id"] != pid:
                raise ErrorArchivo("Ese PC ya no está en la lista")
            kd = pcapc.PCS.clave(pid)
            code, r, _ = self.pedir(fila, kd, {"que": "empieza", "nombre": fuente.nombre, "size": fuente.size, "huella": fuente.huella})
            if code == 404:
                raise ErrorArchivo(ANTIGUO)
            if code != 200:
                raise ErrorArchivo(pcapc.mensaje_error(code, r))
            if r.get("ya"):
                return self._fin(envio, "hecho", "Ya lo tenía")
            sube, tiene = str(r.get("id", "")), set(r.get("tiene") or [])
            for i in range(fuente.total):
                if envio["estado"] != "enviando":
                    return
                if i not in tiene:
                    code, r, _ = self.pedir(fila, kd, {"que": "trozo", "id": sube, "i": i}, fuente.trozo(i))
                    if code != 200:
                        raise ErrorArchivo(pcapc.mensaje_error(code, r))
                envio["hecho"] = i + 1
            code, r, _ = self.pedir(fila, kd, {"que": "fin", "id": sube, "sha256": fuente.sha256()}, timeout=120)
            if code != 200:
                raise ErrorArchivo(pcapc.mensaje_error(code, r))
            self._fin(envio, "hecho", f"Guardado allí como «{r.get('nombre') or fuente.nombre}»")
        except (ErrorArchivo, pcapc.ErrorPC) as exc:
            self._fin(envio, "error", str(exc))
        except Exception as exc:  # noqa: BLE001 (disco, red…: nunca tumba LaZoo)
            self._fin(envio, "error", f"No se pudo enviar ({exc.__class__.__name__})")

    def quitar(self, envio_id: str) -> dict:
        """Cancela un envío en marcha o lo quita de la lista."""
        with self.lock:
            for e in list(self.envios):
                if e["id"] == envio_id:
                    if e["estado"] in ("enviando", "esperando"):
                        e["estado"] = "cancelado"
                    self.envios.remove(e)
                    self._fuentes.pop(e["id"], None)
        return {"ok": True}

    # --- lo que pide el otro PC (lazo.py: ya firmado, aprobado y de un PC) -----------------
    def atender(self, who: str, nombre_pc: str, cab: dict, datos: bytes) -> tuple[dict, bytes]:
        que = cab.get("que")
        if que in ("dame", "recogido"):
            return self._servir(who, que, cab)
        if que not in ("empieza", "trozo", "fin"):
            raise ErrorArchivo("petición rara")
        if not self._recibe():
            raise ErrorArchivo("Ese PC tiene apagado «Recibir archivos de mis otros PC».", 403)
        up = self.uploads()
        try:
            if que == "empieza":
                r = up.start(str(cab.get("nombre", "")), cab.get("size"), str(cab.get("huella", ""))[:200], "pc:" + who)
                if r.get("skip"):
                    self._apuntar(str(r["name"]), nombre_pc)
                    return {"ya": True}, b""
                with self.lock:
                    self._mios.setdefault(who, set()).add(r["id"])
                return {"id": r["id"], "tiene": r["have"], "total": r["total"]}, b""
            sube = str(cab.get("id", ""))
            with self.lock:
                if sube not in self._mios.get(who, ()):
                    raise ErrorArchivo("Ese envío ya no está: vuelve a enviarlo", 404)
            if que == "trozo":
                try:
                    i = int(cab.get("i"))
                except (TypeError, ValueError):
                    raise ErrorArchivo("Trozo fuera de rango") from None
                return up.write(sube, i, datos), b""
            r = up.finish(sube, str(cab.get("sha256", "")))
            with self.lock:
                self._mios.get(who, set()).discard(sube)
            self._apuntar(str(r["name"]), nombre_pc)
            try:
                print(f"  [archivos] «{r['name']}» ({puente.human(int(r['size']))}) recibido de «{nombre_pc}».", flush=True)
            except Exception:  # noqa: BLE001
                pass
            return {"nombre": r["name"], "size": r["size"]}, b""
        except puente.BridgeError as exc:
            raise ErrorArchivo(str(exc)) from exc

    def _servir(self, who: str, que: str, cab: dict) -> tuple[dict, bytes]:
        with self.lock:
            envio = next((e for e in self.envios if e["id"] == cab.get("id") and e["a"] == "r:" + who), None)
            fuente = self._fuentes.get(envio["id"]) if envio else None
        if envio is None or fuente is None or envio["estado"] not in ("esperando", "enviando"):
            raise ErrorArchivo("Ese archivo ya no está esperando", 404)
        if que == "recogido":
            ok = cab.get("ok") is True
            self._fin(envio, "hecho" if ok else "error", "Recogido" if ok else str(cab.get("mensaje") or "El otro PC no pudo guardarlo")[:200])
            return {"ok": True}, b""
        try:
            i = int(cab.get("i"))
        except (TypeError, ValueError):
            raise ErrorArchivo("Trozo fuera de rango") from None
        datos = fuente.trozo(i)
        with self.lock:
            envio["estado"], envio["hecho"] = "enviando", max(envio["hecho"], i + 1)
        cabecera = {"i": i}
        if i == fuente.total - 1:
            cabecera["sha256"] = fuente.sha256()
        return cabecera, datos

    def pendientes_para(self, who: str) -> list[dict]:
        """Lo que espera a que ese PC lo recoja (va en la respuesta de la sincronización)."""
        with self.lock:
            return [{"id": e["id"], "nombre": e["nombre"], "size": e["size"], "total": e["total"]}
                    for e in self.envios if e["a"] == "r:" + who and e["estado"] == "esperando"][:10]

    # --- recoger lo que el otro PC nos tiene preparado (desde sincro.py) -------------------
    def recoger(self, fila: dict, kd: bytes, lista: Any, nombre_pc: str = "", hilo: bool = True) -> int:
        if not isinstance(lista, list) or not self._recibe():
            return 0
        nuevos = []
        with self.lock:
            for a in lista[:10]:
                ident = str(a.get("id", "")) if isinstance(a, dict) else ""
                if ident and ident not in self._recogiendo:
                    self._recogiendo.add(ident)
                    nuevos.append(a)
        if not nuevos:
            return 0

        def correr() -> None:
            for a in nuevos:
                try:
                    self._recoger_uno(fila, kd, a, nombre_pc or str(fila.get("nombre") or fila.get("host") or "otro PC"))
                finally:
                    with self.lock:
                        self._recogiendo.discard(str(a.get("id", "")))

        if hilo:
            threading.Thread(target=correr, name="lazo-archivo-pc", daemon=True).start()
        else:
            correr()
        return len(nuevos)

    def _recoger_uno(self, fila: dict, kd: bytes, a: dict, nombre_pc: str) -> None:
        ident = str(a.get("id", ""))
        up = self.uploads()
        try:
            r = up.start(str(a.get("nombre", "")), a.get("size"), "recoge:" + ident, "pc:" + str(fila["id"]))
            if r.get("skip"):
                self._apuntar(str(r["name"]), nombre_pc)
                self.pedir(fila, kd, {"que": "recogido", "id": ident, "ok": True})
                return
            sha = ""
            for i in range(int(r["total"])):
                code, cab, datos = self.pedir(fila, kd, {"que": "dame", "id": ident, "i": i})
                if code != 200:
                    return  # ya no espera (cancelado) o se cortó: la próxima sincronización lo retoma
                sha = str(cab.get("sha256") or sha)
                if i not in r["have"]:
                    up.write(r["id"], i, datos)
            hecho = up.finish(r["id"], sha)
            self._apuntar(str(hecho["name"]), nombre_pc)
            self.pedir(fila, kd, {"que": "recogido", "id": ident, "ok": True})
            try:
                print(f"  [archivos] «{hecho['name']}» recogido de «{nombre_pc}».", flush=True)
            except Exception:  # noqa: BLE001
                pass
        except puente.BridgeError as exc:  # no cabe, pasa del tope, llegó dañado…: que lo sepa el que manda
            try:
                self.pedir(fila, kd, {"que": "recogido", "id": ident, "ok": False, "mensaje": str(exc)})
            except Exception:  # noqa: BLE001
                pass
        except Exception:  # noqa: BLE001 (red: se reintenta solo)
            pass

    # --- de quién vino cada archivo recibido (solo para la etiqueta del Panel) -----------
    def recibidos(self) -> dict[str, str]:
        with self.lock:
            if self._recibidos is None:
                try:
                    data = json.loads(self._archivo_recibidos().read_text(encoding="utf-8"))
                    self._recibidos = {str(k): str(v)[:40] for k, v in data.items()} if isinstance(data, dict) else {}
                except (OSError, ValueError):
                    self._recibidos = {}
            return dict(self._recibidos)

    def _apuntar(self, nombre: str, de: str) -> None:
        if "unittest" in sys.modules and self._carpeta is None:
            return
        with self.lock:
            actual = self.recibidos()
            actual.pop(nombre, None)
            actual[nombre] = str(de)[:40]
            for viejo in list(actual)[:-MAX_RECIBIDOS]:
                del actual[viejo]
            self._recibidos = actual
            try:
                f = self._archivo_recibidos()
                f.parent.mkdir(parents=True, exist_ok=True)
                tmp = f.with_name(f.name + ".tmp")
                tmp.write_text(json.dumps(actual, ensure_ascii=False), encoding="utf-8")
                tmp.replace(f)
            except OSError:
                pass

    # --- Panel ------------------------------------------------------------------------------
    def ver(self) -> dict:
        with self.lock:
            envios = [dict(e) for e in self.envios]
        return {"destinos": self.destinos(), "envios": envios, "recibidos": self.recibidos(), "recibir": self._recibe()}


ENTRE = EntrePCs()
