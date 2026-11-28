"""«De ciertas personas»: quién escribe en un aviso de Teams, leído en el Mac sin tocarlo (C-0512 del hub, fase 3).

La vigilancia (`vigilancia.py`) ve que en la franja de avisos apareció algo;
esto lee el texto de ese recorte con un OCR local y **sólo contesta un nombre
de la lista que puso la persona** (Ajustes → «Avisos de Teams»), escrito
como ella lo escribió. Lo leído no se guarda ni sale de aquí: ni el texto del
mensaje ni un nombre que no esté en su lista. Al hub, como mucho, le llega
ese nombre (decisión 471 del hub).

El lector es opcional y pesado (RapidOCR con onnxruntime, ~470 MB): vive en
su propio entorno, `PUENTE_HOME/ocr/` (o `PUENTE_OCR_DIR`), se instala con
el botón de Ajustes, y corre aparte (`ocr_lector.py`) con la imagen por la
entrada estándar, nunca por disco. Sin él, la vigilancia sigue avisando
«algo nuevo» y no dice de quién.

Medido con el aviso del Mac simulado (también recomprimido en JPEG): lee el
nombre sin tildes y a veces sin espacios («LuisGomez»), en ~1,2 s. Por eso se
compara sin tildes ni espacios. No medido con un aviso real de Teams en un
Mac: el remitente se busca en la primera línea que no es «Microsoft Teams», y
en la segunda sólo al principio («Ana: …», el de un grupo), nunca en el
cuerpo del mensaje, donde un nombre puede salir sin ser quien escribe.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path

from . import config

LECTOR = Path(__file__).with_name("ocr_lector.py")
ESPERA_S = 30.0
PAQUETES = ("rapidocr_onnxruntime==1.4.4",)
#: Las líneas que son del propio aviso y no de quién escribe.
DE_LA_APP = {"microsoft teams", "teams", "ahora", "now", "chat"}


def carpeta() -> Path:
    return Path(os.environ.get("PUENTE_OCR_DIR") or (config.hogar() / "ocr"))


def python() -> Path | None:
    """El Python del entorno del lector, si está instalado."""
    a_mano = os.environ.get("PUENTE_OCR_PYTHON")
    if a_mano:
        return Path(a_mano) if Path(a_mano).exists() else None
    p = carpeta() / ".venv" / "bin" / "python"
    return p if p.exists() else None


def normalizar(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFKD", texto)
    sin_tildes = "".join(c for c in sin_tildes if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", sin_tildes.lower()).strip()


def _junto(texto: str) -> str:
    return normalizar(texto).replace(" ", "")


def quien_de(textos: list[str], personas: list[str]) -> str | None:
    """La persona de la lista que escribe, según las líneas leídas, o None.

    Se mira la primera línea que no es de la app (el remitente) entera, y la
    siguiente sólo si empieza por el nombre seguido de «:» (el de un grupo).
    Sin tildes y sin espacios, porque el OCR los pierde. Gana el nombre más
    largo: «Ana Pérez» antes que «Ana»."""
    lineas = [t for t in textos if normalizar(t) and normalizar(t) not in DE_LA_APP]
    if not lineas:
        return None
    candidatas = sorted((p for p in personas if _junto(p)), key=lambda p: -len(_junto(p)))
    primera = normalizar(lineas[0])
    primera_junta = primera.replace(" ", "")
    for p in candidatas:
        n = normalizar(p)
        if re.search(rf"(^| ){re.escape(n)}( |$)", primera) or primera_junta == _junto(p) \
                or primera_junta.startswith(_junto(p)) and len(_junto(p)) >= 6:
            return p
    if len(lineas) > 1 and ":" in lineas[1]:
        delante = _junto(lineas[1].split(":", 1)[0])
        for p in candidatas:
            if delante == _junto(p):
                return p
    return None


async def leer(img) -> list[str] | None:
    """Las líneas de texto del recorte, o None si no hay lector o falló. La
    imagen va por la entrada estándar: no toca el disco."""
    py = python()
    if py is None:
        return None
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG")
    try:
        proc = await asyncio.create_subprocess_exec(
            str(py), "-I", str(LECTOR), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL)
        try:
            salida, _ = await asyncio.wait_for(proc.communicate(buf.getvalue()), ESPERA_S)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return None
        if proc.returncode != 0:
            return None
        textos = json.loads(salida.decode() or "{}").get("textos")
        return [str(t) for t in textos] if isinstance(textos, list) else None
    except (OSError, ValueError):
        return None


def lector_de_personas(ajustes_de):
    """El `leer_quien` de la vigilancia: lee el recorte y contesta sólo un
    nombre de la lista que esté en los ajustes en ese momento."""

    async def leer_quien(img) -> str | None:
        personas = list((ajustes_de().get("vigilancia") or {}).get("personas") or [])
        if not personas:
            return None
        textos = await leer(img)
        return quien_de(textos, personas) if textos else None

    return leer_quien


# ── Instalarlo, con un botón (Ajustes) ──────────────────────────────────────

class Instalacion:
    """La instalación del lector, en un hilo: lo pide la persona con un botón."""

    def __init__(self):
        self.estado = "instalado" if python() else "no"
        self.error: str | None = None
        self.desde = 0.0
        self._hilo: threading.Thread | None = None

    def publico(self) -> dict:
        if self.estado != "instalando":
            self.estado = "instalado" if python() else ("error" if self.error else "no")
        return {"estado": self.estado, "error": self.error, "carpeta": str(carpeta())}

    def empezar(self) -> dict:
        if self.estado == "instalando":
            return self.publico()
        self.estado, self.error, self.desde = "instalando", None, time.time()
        self._hilo = threading.Thread(target=self._instalar, daemon=True, name="instalar-ocr")
        self._hilo.start()
        return self.publico()

    def _instalar(self):
        try:
            instalar()
            self.estado = "instalado"
        except Exception as e:  # noqa: BLE001 — se enseña en Ajustes
            self.estado, self.error = "error", str(e)[-400:]


def instalar() -> None:
    """Crea `carpeta()/.venv` con uv (o venv y pip) e instala el lector, y lo
    prueba cargando su modelo. Lanza con el motivo si algo falla."""
    destino = carpeta()
    destino.mkdir(parents=True, exist_ok=True)
    venv = destino / ".venv"
    uv = shutil.which("uv")
    plazo = 1800
    if uv:
        pasos = [[uv, "venv", "--python", sys.executable, str(venv)],
                 [uv, "pip", "install", "--python", str(venv / "bin" / "python"), *PAQUETES]]
    else:
        pasos = [[sys.executable, "-m", "venv", str(venv)],
                 [str(venv / "bin" / "python"), "-m", "pip", "install", *PAQUETES]]
    pasos.append([str(venv / "bin" / "python"), "-I", str(LECTOR), "--probar"])
    for orden in pasos:
        r = subprocess.run(orden, capture_output=True, text=True, timeout=plazo)
        if r.returncode != 0:
            raise RuntimeError(f"falló «{Path(orden[0]).name} {orden[1]}»: "
                               f"{(r.stderr or r.stdout).strip()[-300:]}")
