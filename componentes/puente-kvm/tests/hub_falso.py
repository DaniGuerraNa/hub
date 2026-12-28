"""Un hub de mentira con la puerta de reuniones del contrato de C-0546 (decisión 494 del hub).

Contesta lo que contestaría el hub, con la forma exacta del contrato:
`GET /api/reuniones/puente`, `/api/reuniones/puente/{id}?desde=N` y
`/api/reuniones/puente/{id}/foto/{segundo}`. Lo compartido lo lee, como el de
verdad, del `compartida.json` que escribe el puente en la carpeta de la
reunión: así las pruebas cruzan la frontera real entre los dos. Rechaza una
petición con `Origin` (403) y apunta cada una, para comprobar qué le llegó.

Y con su puerta de los aparatos (decisiones 163 y 472): `GET /api/acceso/aparato`
dice si el nombre es de fuera, qué aparato es y si la terminal remota está abierta.

También se arranca solo, para mirar el panel en un navegador:

    uv run python -m tests.hub_falso --puerto 8899 --raiz <PUENTE_HOME>/reuniones
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import threading
import time
from pathlib import Path

from fastapi import Request, UploadFile

PARTES = ("transcripcion", "resumen", "fotos")
ID = re.compile(r"\d{8}-\d{6}-kvm")
TOPE = 30_000


def reloj(s: int) -> str:
    return f"[{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}]"


class HubFalso:
    def __init__(self, raiz: Path, tope: int = TOPE):
        self.raiz = Path(raiz)
        self.tope = tope
        self.reuniones: dict[str, dict] = {}
        self.peticiones: list[dict] = []
        # La puerta de los aparatos: se cambian a mitad de una prueba.
        self.nombres = {"maquina.ejemplo.ts.net"}
        self.aparatos: dict[str, dict] = {}  # por testigo
        self.terminal = False
        # La de los archivos (543 y 544): por carpeta, nombre → bytes.
        self.archivos: dict[str, dict[str, bytes]] = {"de-claude": {}, "para-claude": {}}
        self.archivos_de_antes = False  # como la 0.30.0: sólo la 543
        self.enviado = 0  # de lo que se baja: cuánto ha salido ya
        self.caido = False  # contesta mal a todo, como un hub que se está actualizando

    def grabar(self, id_: str, titulo: str | None = "Revisión del cierre", estado: str = "hecho",
               duracion_s: int = 3600, lineas=(), fotos=(), resumen: dict | None = None) -> str:
        """Una reunión en la carpeta del puente y lo que el hub sabría de ella."""
        d = self.raiz / id_
        (d / "fotos").mkdir(parents=True, exist_ok=True)
        inicio = time.mktime(time.strptime(id_[:15], "%Y%m%d-%H%M%S"))
        meta = {"id": id_, "inicio": inicio, "origen": "jetkvm"}
        if estado != "grabando":
            meta["fin"] = inicio + duracion_s
        (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        (d / "reunion.wav").write_bytes(b"RIFF")  # nunca sale: el audio no está en el contrato
        for s in fotos:
            from PIL import Image

            Image.new("RGB", (2400, 1350), (40, 90, 140)).save(d / "fotos" / f"{s:06d}.jpg", "JPEG")
        self.reuniones[id_] = {"titulo": titulo, "estado": estado, "duracion_s": duracion_s,
                               "lineas": list(lineas), "fotos": sorted(fotos), "resumen": resumen}
        return id_

    def compartida(self, id_: str) -> frozenset[str]:
        try:
            datos = json.loads((self.raiz / id_ / "compartida.json").read_text(encoding="utf-8"))
            return frozenset(p for p in datos["partes"] if p in PARTES)
        except (OSError, ValueError, KeyError, TypeError):
            return frozenset()

    def _partes(self, id_: str) -> list[str]:
        c = self.compartida(id_)
        return [p for p in PARTES if p in c]

    def app(self):
        from fastapi import FastAPI
        from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse

        app = FastAPI()

        @app.middleware("http")
        async def solo_esta_maquina(req: Request, siguiente):
            self.peticiones.append({"ruta": req.url.path, "query": str(req.url.query),
                                    "origin": req.headers.get("origin")})
            if req.headers.get("origin"):
                return JSONResponse({"error": "sólo desde esta máquina"}, status_code=403)
            if self.caido:
                return JSONResponse({"error": "arrancando"}, status_code=502)
            return await siguiente(req)

        @app.get("/api/acceso/aparato")
        async def aparato(req: Request):
            host = (req.headers.get("x-hub-host") or "").rsplit(":", 1)[0]
            quien = self.aparatos.get(req.headers.get("x-hub-dispositivo")) if host in self.nombres else None
            # `terminal`, sólo con el aparato reconocido (contrato de C-0601).
            return {"host": host in self.nombres, "aparato": quien} | ({"terminal": self.terminal} if quien else {})

        def existe(id_: str) -> bool:
            return bool(ID.fullmatch(id_)) and id_ in self.reuniones and (self.raiz / id_).is_dir()

        def de_carpeta(cual: str) -> list[dict]:
            return [{"nombre": n, "bytes": len(d), "cuando": "2026-12-27T10:00:00+00:00"}
                    for n, d in self.archivos[cual].items()]

        def por_trozos(datos: bytes):
            async def trozos():
                for i in range(0, len(datos), 65536):
                    yield datos[i:i + 65536]
                    self.enviado += len(datos[i:i + 65536])
            return StreamingResponse(trozos(), headers={"Content-Length": str(len(datos))})

        @app.get("/api/intercambio/puente")
        async def archivos():
            return {"archivos": de_carpeta("para-claude")} | (
                {} if self.archivos_de_antes else {"de_claude": de_carpeta("de-claude")})

        if not self.archivos_de_antes:
            @app.get("/api/intercambio/puente/{cual}/{nombre}")
            async def bajar(cual: str, nombre: str):
                if nombre not in self.archivos.get(cual, {}):
                    return JSONResponse({"error": "no hay ningún archivo con ese nombre"}, status_code=404)
                datos = self.archivos[cual][nombre]
                if len(datos) > 1_000_000:
                    return por_trozos(datos)
                ruta = self.raiz.parent / "intercambio" / cual / nombre  # como el hub: con `Range`
                ruta.parent.mkdir(parents=True, exist_ok=True)
                if not ruta.is_file() or ruta.read_bytes() != datos:  # su huella es de cuándo se escribió
                    ruta.write_bytes(datos)
                return FileResponse(ruta, media_type="application/octet-stream")

            @app.post("/api/intercambio/puente/para-claude")
            async def subir(archivo: UploadFile):
                datos = await archivo.read()
                if not datos:
                    return JSONResponse({"error": "el archivo está vacío"}, status_code=400)
                nombre = re.sub(r"[^A-Za-z0-9._-]+", "-", archivo.filename)
                self.archivos["para-claude"][nombre] = datos
                return {"nombre": nombre, "bytes": len(datos)}

        @app.get("/api/intercambio/puente/{nombre}")
        async def bajar_de_antes(nombre: str):
            if nombre not in self.archivos["para-claude"]:
                return JSONResponse({"error": "no hay ningún archivo con ese nombre para Claude"}, status_code=404)
            return Response(self.archivos["para-claude"][nombre])

        @app.get("/api/reuniones/puente")
        async def lista():
            salida = []
            for id_ in sorted(self.reuniones, reverse=True)[:50]:
                r = self.reuniones[id_]
                fecha = time.strftime("%Y-%m-%dT%H:%M:%S", time.strptime(id_[:15], "%Y%m%d-%H%M%S"))
                salida.append({"id": id_, "titulo": r["titulo"], "fecha": fecha, "duracion_s": r["duracion_s"],
                               "estado": r["estado"], "partes": self._partes(id_)})
            return {"reuniones": salida}

        @app.get("/api/reuniones/puente/{id_}")
        async def una(id_: str, desde: int = 0):
            if not existe(id_):
                return JSONResponse({"error": "no existe"}, status_code=404)
            partes = self._partes(id_)
            if not partes:
                return JSONResponse({"error": "no compartida"}, status_code=403)
            r = self.reuniones[id_]
            salida = {"id": id_, "titulo": r["titulo"], "estado": r["estado"], "partes": partes,
                      "total_s": r["duracion_s"]}
            if r["estado"] in ("grabando", "sin-procesar", "procesando"):
                salida["aviso"] = f"La reunión está {r['estado']}: se procesa sola en unos minutos."
                salida["siguiente"] = None
                return salida
            if "resumen" in partes and desde == 0 and r["resumen"] is not None:
                salida["resumen"] = r["resumen"]
            eventos = []
            if "transcripcion" in partes:
                eventos += [(s, f"{reloj(s)} {quien}: {texto}") for s, quien, texto in r["lineas"] if s >= desde]
            if "fotos" in partes and "transcripcion" in partes:
                eventos += [(s, f"{reloj(s)} (foto)") for s in r["fotos"] if s >= desde]
            eventos.sort(key=lambda e: e[0])
            pagina, largo, siguiente = [], 0, None
            for s, linea in eventos:
                # Se corta entre segundos distintos: la página siguiente empieza en `s`.
                if pagina and largo + len(linea) + 1 > self.tope and s > pagina[-1][0]:
                    siguiente = s
                    break
                pagina.append((s, linea))
                largo += len(linea) + 1
            if "transcripcion" in partes:
                salida["lineas"] = [l for _, l in pagina]
            if "fotos" in partes:
                hasta = siguiente if siguiente is not None else float("inf")
                salida["fotos"] = [s for s in r["fotos"] if desde <= s < hasta]
            salida["siguiente"] = siguiente
            return salida

        @app.get("/api/reuniones/puente/{id_}/foto/{segundo}")
        async def foto(id_: str, segundo: int):
            if not existe(id_):
                return JSONResponse({"error": "no existe"}, status_code=404)
            if "fotos" not in self.compartida(id_):
                return JSONResponse({"error": "no compartida"}, status_code=403)
            ruta = self.raiz / id_ / "fotos" / f"{segundo:06d}.jpg"
            if not ruta.is_file():
                return JSONResponse({"error": "no existe"}, status_code=404)
            from PIL import Image

            img = Image.open(ruta)
            if img.width > 1600:
                img = img.resize((1600, round(img.height * 1600 / img.width)))
            buf = io.BytesIO()
            img.convert("RGB").save(buf, "JPEG")
            return Response(buf.getvalue(), media_type="image/jpeg")

        return app


@contextlib.contextmanager
def en_marcha(hub: HubFalso, puerto: int):
    """El hub de mentira servido de verdad en 127.0.0.1:`puerto`."""
    import httpx
    import uvicorn

    servidor = uvicorn.Server(uvicorn.Config(hub.app(), host="127.0.0.1", port=puerto, log_level="error"))
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    for _ in range(100):
        with contextlib.suppress(httpx.HTTPError):
            httpx.get(f"http://127.0.0.1:{puerto}/api/reuniones/puente", timeout=1)
            break
        time.sleep(0.05)
    hub.peticiones.clear()  # la de comprobar que arrancó no cuenta
    try:
        yield hub
    finally:
        servidor.should_exit = True
        hilo.join(5)


def ejemplo(hub: HubFalso) -> None:
    """Unas reuniones para mirar el panel: una lista y compartida, una sin título,
    una procesando y una que se está grabando."""
    hub.grabar("20261208-153000-kvm", "Revisión del cierre de mes", lineas=[
        (65, "Ana", "Empezamos por la conciliación de movimientos."),
        (90, "Luis", "El procedimiento tarda once minutos en producción.")],
        fotos=[65, 90], resumen={"titulo": "Revisión del cierre de mes", "puntos": ["La conciliación tarda."]})
    hub.grabar("20261207-100000-kvm", None, duracion_s=1500)
    hub.grabar("20261206-091500-kvm", "Planificación del trimestre con el equipo de datos", estado="procesando",
               duracion_s=5400)
    hub.grabar("20261208-170000-kvm", "Seguimiento semanal", estado="grabando", duracion_s=600)
    (hub.raiz / "20261208-153000-kvm" / "compartida.json").write_text(
        json.dumps({"partes": ["transcripcion", "resumen"], "cuando": int(time.time())}), encoding="utf-8")


if __name__ == "__main__":
    import argparse

    import uvicorn

    a = argparse.ArgumentParser()
    a.add_argument("--puerto", type=int, required=True)
    a.add_argument("--raiz", required=True)
    args = a.parse_args()
    h = HubFalso(Path(args.raiz))
    ejemplo(h)
    uvicorn.run(h.app(), host="127.0.0.1", port=args.puerto, log_level="warning")
