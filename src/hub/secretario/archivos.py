"""Los archivos de sus proyectos y de su PC, en sólo lectura (decisiones 336 y 506).

El secretario sabía de sus mensajes y reuniones pero no de su trabajo: le
dictaban una ruta del workspace y contestaba que no podía leer archivos. Aquí
puede **listar, buscar y leer** en sus **lugares**, cada uno una raíz con nombre:

- los proyectos registrados en el hub (`projects.yml`, su `asiento`), por su id;
- los lugares de la PC (506): los de serie del perfil de Windows —documentos,
  descargas, escritorio, imagenes y onedrive, donde Windows dice que están,
  también si OneDrive los redirigió— y los que el dueño añada en
  `secretario.yml → pc: lugares:` (o quite con `pc: nunca:`).

Y en ningún otro sitio:

- La ruta se resuelve y tiene que quedar dentro de su lugar: ni `..` ni un
  enlace simbólico (ni una unión de Windows) sacan de ahí.
- Un proyecto `never` no se lee nunca, ni por su nombre ni dentro de un lugar
  de la PC (regla dura 7). Hasta la 506 esto no se comprobaba.
- Nunca abre lo que suele ser una llave (`.env`, `.pem`, `id_rsa`…, regla dura
  5), ni `HUB_HOME`, y en los lugares de la PC tampoco `NUNCA_PC` (AppData, la
  papelera, el sistema, las carpetas de configuración, el almacén personal de
  OneDrive…). 🔴 Es una red, no una garantía (decisión 203): un nombre que no
  casa con ningún patrón puede guardar una llave igual. Lo que lee pasa por
  `memoria.ocultar_secretos` antes de llegar al modelo.
- No escribe nada: el hub apunta y el proyecto decide (regla 16, decisión 69).

Lo leído va al modelo con la suscripción del dueño, como el resto de lo suyo
(decisión 302): es él quien lo pide, en su conversación.
"""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import subprocess
import time
import unicodedata
import zipfile
import zlib
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree
from xml.parsers import expat

# La lista de llaves es una sola, la de `hub.llaves` (C-0526): la usa también el gestor.
from ..llaves import CARPETAS_LLAVE, LLAVES, es_llave  # noqa: F401
from . import memoria

#: Carpetas que no se recorren al buscar o al pedir lo reciente: pesan y no son suyas.
SALTAR = {".git", "node_modules", ".venv", "venv", "__pycache__", ".next", "dist", "build", ".gradle",
          ".idea", "Pods", ".terraform", "target", ".cache", "vendor"}
MAX_LEER = 60_000
MAX_ARCHIVO = 5_000_000
#: Un pdf o un office pesa más que su texto: hasta aquí se convierte.
MAX_DOCUMENTO = 20_000_000
#: Lo que se descomprime de un office, entre todas sus partes: una bomba zip se corta aquí.
MAX_DESCOMPRIMIDO = 50_000_000
TOPE_BUSCAR_S = 25
#: En la PC no hay índice (506): recorrer OneDrive entero sobre /mnt/c tarda
#: más de un minuto (medido el 11-dic), así que se corta y se dice.
TOPE_BUSCAR_PC_S = 10
#: Cuántos pdf/office se convierten para buscar dentro, los más recientes primero.
CONVERTIR_AL_BUSCAR = 15

#: Carpetas que en un lugar de la PC no se abren ni se recorren, estén donde estén.
NUNCA_PC = frozenset({
    "appdata", "$recycle.bin", "system volume information", "recovery",
    ".git", ".claude", ".config", ".kube", ".docker", ".azure", ".ssh", ".gnupg", ".aws",
    "almacén personal", "almacen personal", "personal vault",
}) | frozenset(CARPETAS_LLAVE)
#: Archivos del perfil de Windows que no son de él: su registro.
NUNCA_PC_ARCHIVOS = ("ntuser.dat*", "ntuser.ini", "usrclass.dat*")
#: Lo del sistema, justo debajo de la letra de una unidad (`C:\\Windows`…).
NUNCA_EN_UNIDAD = ("windows", "program files*", "programdata", "$recycle.bin", "system volume information")

#: Los lugares de serie, por el nombre de su carpeta conocida en el registro
#: de Windows (`User Shell Folders`) y, si no se puede preguntar, por los
#: nombres que suele tener en inglés y en español.
_CONOCIDAS = {
    "documentos": ("Personal", ("Documents", "Documentos")),
    "descargas": ("{374DE290-123F-4565-9164-39C4925E467B}", ("Downloads", "Descargas")),
    "escritorio": ("Desktop", ("Desktop", "Escritorio")),
    "imagenes": ("My Pictures", ("Pictures", "Imágenes", "Imagenes")),
}

TEXTO = {".md", ".txt", ".yaml", ".yml", ".json", ".js", ".ts", ".tsx", ".jsx", ".py", ".java", ".kt", ".swift",
         ".sql", ".sh", ".xml", ".csv", ".html", ".css", ".go", ".rb", ".php", ".cs", ".gradle", ".properties",
         ".toml", ".ini", ".cfg", ".tf", ".dart", ".vue", ".log", ""}
#: En la PC se mira dentro sólo de lo que es un documento: el código de un
#: repo suelto en Descargas se busca como proyecto, y cada archivo que se
#: abre sobre /mnt/c cuesta.
TEXTO_PC = {".txt", ".md", ".csv", ".html", ".htm", ".rtf"}
OFFICE = {".docx", ".docm", ".xlsx", ".xlsm", ".pptx", ".pptm"}
DOCUMENTOS = OFFICE | {".pdf"}


class FueraDeAlcance(ValueError):
    """La ruta no está en uno de sus lugares, es de un proyecto `never` o es una llave."""


# --- De dónde lee ------------------------------------------------------------

def _clave(ruta: Path | str) -> str:
    """La ruta como se compara: en un disco de Windows, sin mayúsculas."""
    s = str(ruta).rstrip("/") or "/"
    return s.lower() if s.startswith("/mnt/") else s


def _dentro(hijo: Path | str, padre: Path | str) -> bool:
    h, p = _clave(hijo), _clave(padre)
    return h == p or h.startswith(p.rstrip("/") + "/")


def _a_wsl(ruta: str) -> Path | None:
    """`C:\\Users\\x\\OneDrive\\Imágenes` → su carpeta vista desde WSL.

    Lo que imprime `reg.exe` va en la página de códigos de la consola, que
    cambia de una máquina a otra: una letra con tilde puede llegar mal. Cada
    tramo que no existe tal cual se busca en su carpeta sin mayúsculas y con
    las letras no ASCII como comodín. None si no se encuentra."""
    m = re.match(r"^([a-zA-Z]):\\?(.*)$", (ruta or "").strip())
    if not m:
        return None
    return _seguir(Path("/mnt", m.group(1).lower()), [t for t in m.group(2).split("\\") if t])


def _seguir(actual: Path, tramos: list[str]) -> Path | None:
    for tramo in tramos:
        candidato = actual / tramo
        if not candidato.exists():
            patron = re.compile("".join(re.escape(c) if c.isascii() and c != "?" else "." for c in tramo),
                                re.IGNORECASE)
            try:
                hallado = next((h for h in os.scandir(actual) if patron.fullmatch(h.name)), None)
            except OSError:
                return None
            if hallado is None:
                return None
            candidato = actual / hallado.name
        actual = candidato
    return actual


def _por_nombre(perfil: Path | None, onedrive: Path | None) -> dict[str, Path]:
    out = {}
    for lugar, (_, nombres) in _CONOCIDAS.items():
        for base in (onedrive, perfil):
            hallado = next((base / n for n in nombres if base and (base / n).is_dir()), None)
            if hallado:
                out[lugar] = hallado
                break
    return out


def _windows_en(cmd: str, *args: str) -> str:
    r = subprocess.run([cmd, *args], capture_output=True, timeout=10, cwd="/mnt/c")
    # La consola de Windows escribe en su página OEM; la 850 da bien lo
    # habitual y `_a_wsl` arregla lo que no.
    return r.stdout.decode("cp850", errors="replace")


def _preguntar_a_windows() -> dict[str, Path]:
    """El perfil, OneDrive y dónde dice el registro que están sus carpetas.

    Dos llamadas de ~45 ms (medido el 11-dic) que se recuerdan una hora: las
    carpetas no cambian de sitio a diario."""
    sistema = Path("/mnt/c/Windows/System32")
    if not (sistema / "cmd.exe").is_file():
        return {}
    perfil = onedrive = None
    try:
        lineas = [x.strip() for x in _windows_en(str(sistema / "cmd.exe"), "/d", "/c",
                                                 "echo %USERPROFILE%& echo %OneDrive%").splitlines()]
        perfil_w = lineas[0] if lineas and not lineas[0].startswith("%") else ""
        onedrive_w = lineas[1] if len(lineas) > 1 and not lineas[1].startswith("%") else ""
        perfil, onedrive = _a_wsl(perfil_w), _a_wsl(onedrive_w)
    except (OSError, subprocess.SubprocessError, IndexError) as exc:
        print(f"[secretario] no pude preguntar a Windows por el perfil ({exc}); miro /mnt/c/Users", flush=True)
        perfil_w = onedrive_w = ""
    if perfil is None:
        usuarios = [u for u in Path("/mnt/c/Users").glob("*") if (u / "NTUSER.DAT").exists()] \
            if Path("/mnt/c/Users").is_dir() else []
        perfil = usuarios[0] if len(usuarios) == 1 else None
        if perfil and onedrive is None and (perfil / "OneDrive").is_dir():
            onedrive = perfil / "OneDrive"
    out = _por_nombre(perfil, onedrive)
    try:
        registro = _windows_en(str(sistema / "reg.exe"), "query",
                               r"HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders")
        valores = {}
        for linea in registro.splitlines():
            m = re.match(r"^\s+(\S.*?)\s+REG_(?:EXPAND_)?SZ\s+(.*)$", linea)
            if m:
                valores[m.group(1)] = m.group(2).strip()
        for lugar, (valor, _) in _CONOCIDAS.items():
            w = valores.get(valor)
            if not w:
                continue
            w = re.sub("%USERPROFILE%", lambda _: perfil_w, w, flags=re.IGNORECASE)
            w = re.sub("%OneDrive%", lambda _: onedrive_w, w, flags=re.IGNORECASE)
            ruta = _a_wsl(w) if "%" not in w else None
            if ruta and ruta.is_dir():
                out[lugar] = ruta
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"[secretario] no pude leer dónde están sus carpetas en el registro ({exc}); "
              "uso los nombres de siempre", flush=True)
    if onedrive and onedrive.is_dir():
        out["onedrive"] = onedrive
    return out


_WINDOWS: tuple[float, dict[str, Path]] | None = None


def _de_windows() -> dict[str, Path]:
    """Los lugares de serie que existen. `HUB_PERFIL_WINDOWS` da el perfil a
    mano (para los tests y para una máquina rara): entonces no se pregunta a
    Windows y se buscan las carpetas por su nombre; vacío, no hay ninguno."""
    global _WINDOWS
    propio = os.environ.get("HUB_PERFIL_WINDOWS")
    if propio is not None:
        if not propio:
            return {}
        perfil = Path(propio)
        onedrive = perfil / "OneDrive" if (perfil / "OneDrive").is_dir() else None
        out = _por_nombre(perfil, onedrive)
        if onedrive:
            out["onedrive"] = onedrive
        return out
    if _WINDOWS is None or time.monotonic() - _WINDOWS[0] > (3600 if _WINDOWS[1] else 300):
        _WINDOWS = (time.monotonic(), _preguntar_a_windows())
    return dict(_WINDOWS[1])


def _ajustes_pc() -> dict:
    from . import piezas
    pc = piezas.ajustes().get("pc")
    return pc if isinstance(pc, dict) else {}


def _ruta_suya(valor) -> Path | None:
    """Una ruta que él escribió en `secretario.yml`, de Linux o de Windows."""
    s = str(valor or "").strip().strip('"')
    if not s:
        return None
    return _a_wsl(s) if re.match(r"^[a-zA-Z]:\\", s) else Path(s).expanduser()


def lugares_pc() -> dict[str, Path]:
    """Los lugares de la PC: los de serie, más los suyos, menos los que quitó."""
    pc = _ajustes_pc()
    quitados = {str(x).strip().lower() for x in (pc.get("nunca") or []) if isinstance(x, str)}
    out = {k: v for k, v in _de_windows().items() if k not in quitados}
    suyos = pc.get("lugares") or {}
    if isinstance(suyos, dict):
        for nombre, valor in suyos.items():
            nombre = str(nombre).strip().lower()
            ruta = _ruta_suya(valor)
            if re.fullmatch(r"[a-z0-9][a-z0-9_-]*", nombre) and nombre not in quitados and ruta and ruta.is_dir():
                out[nombre] = ruta
    return out


def _proyectos() -> list:
    from .. import registry
    return registry.cargar()


def _never() -> dict[str, list[str]]:
    """Las rutas de cada proyecto `never`, por su id."""
    return {p.id: p.todas_las_rutas() for p in _proyectos() if p.guardrail == "never"}


def _vetadas() -> list[Path]:
    """Lo que no se lee aunque quede dentro de un lugar, además de los
    proyectos `never` (`_never`): `HUB_HOME` y lo que él puso como ruta en
    `pc: nunca:`."""
    from .. import config
    out = [Path(config.HUB_HOME).expanduser()]
    for x in _ajustes_pc().get("nunca") or []:
        if isinstance(x, str) and ("/" in x or "\\" in x):
            ruta = _ruta_suya(x)
            if ruta:
                out.append(ruta)
    resueltas = []
    for r in out:
        try:
            resueltas.append(r.resolve())
        except OSError:
            resueltas.append(r)
    return resueltas


def _legibles() -> list:
    """Los proyectos que se pueden leer: con carpeta, no `never` y fuera de
    lo vetado. Uno cuya carpeta vive en `HUB_HOME` (el de los encargos, por
    ejemplo) no se ofrece: la 506 deja fuera `HUB_HOME` entero, y ofrecerlo
    para decir luego «no se abre» confunde al modelo."""
    vetadas = _vetadas()
    return [p for p in _proyectos() if p.asiento and p.guardrail != "never" and Path(p.asiento).is_dir()
            and not any(_dentro(Path(p.asiento).expanduser(), v) for v in vetadas)]


def lugares() -> dict[str, Path]:
    """Dónde puede leer: cada proyecto registrado (menos los `never`) por su
    id, y los lugares de la PC por su nombre. Un proyecto con el mismo nombre
    que un lugar de la PC gana: lo registró él."""
    out = {p.id: Path(p.asiento) for p in _legibles()}
    for nombre, ruta in lugares_pc().items():
        out.setdefault(nombre, ruta)
    return out


def proyectos() -> dict:
    """Los proyectos registrados y los lugares de la PC, para el modelo."""
    proy = [{"id": p.id, "nombre": p.nombre, "dominio": p.dominio, "ruta": p.asiento, "nota": (p.nota or "")[:300]}
            for p in _legibles()]
    ids = {p["id"] for p in proy}
    pc = [{"lugar": k, "ruta": str(v)} for k, v in sorted(lugares_pc().items()) if k not in ids]
    return {"proyectos": proy, "lugares_pc": pc}


# --- Qué no se abre ----------------------------------------------------------

def _vetado_en_pc(partes: tuple[str, ...]) -> str | None:
    """Por qué un camino de la PC no se abre, o None."""
    bajas = [p.lower() for p in partes]
    if len(bajas) > 3 and bajas[1] == "mnt" and any(fnmatch.fnmatch(bajas[3], v) for v in NUNCA_EN_UNIDAD):
        return "es una carpeta del sistema"
    for p in bajas:
        if p in NUNCA_PC:
            return f"«{p}» no se abre: guarda llaves, configuración o cosas del sistema"
    if bajas and any(fnmatch.fnmatch(bajas[-1], v) for v in NUNCA_PC_ARCHIVOS):
        return "es el registro de Windows"
    return None


class _Confin:
    """Lo que vale para un lugar: su raíz, si es de la PC y lo vetado."""

    def __init__(self, nombre: str, raiz: Path, es_pc: bool, vetadas: list[Path], never: dict[str, list[str]]):
        self.nombre, self.raiz, self.es_pc, self.vetadas, self.never = nombre, raiz, es_pc, vetadas, never
        # Al recorrer basta con cortar al llegar a una raíz vetada: se entra
        # desde un sitio que `por_que_no` ya dio por bueno.
        self.claves_never = {_clave(r): pid for pid, rs in never.items() for r in rs}
        self._claves = {_clave(v) for v in vetadas} | set(self.claves_never)

    def por_que_no(self, ruta: Path, relativas: tuple[str, ...]) -> str | None:
        """Por qué no se abre `ruta` (ya resuelta), o None."""
        for pid, rutas in self.never.items():
            if any(_dentro(ruta, r) for r in rutas):
                return f"eso es del proyecto «{pid}», que tiene guardrail never: no se lee (regla 7)"
        if any(_dentro(ruta, v) for v in self.vetadas):
            return "esa carpeta no se abre (la del hub o una que él vetó)"
        if any(p.lower() in CARPETAS_LLAVE for p in relativas):
            return "esa carpeta guarda llaves: no se abre"
        if self.es_pc:
            motivo = _vetado_en_pc(ruta.parts)
            if motivo:
                return motivo
        return None

    def salta_carpeta(self, ruta: str, nombre: str) -> bool:
        n = nombre.lower()
        if nombre in SALTAR or nombre.startswith(".git") or n in CARPETAS_LLAVE:
            return True
        if self.es_pc and n in NUNCA_PC:
            return True
        return _clave(ruta) in self._claves

    def salta_archivo(self, nombre: str) -> bool:
        return es_llave(nombre) or (self.es_pc and any(fnmatch.fnmatch(nombre.lower(), v)
                                                         for v in NUNCA_PC_ARCHIVOS))


#: Un nombre corto de Windows (8.3): `TRABAJ~1` abre `trabajo-cliente` desde
#: /mnt/c y `resolve()` no lo alarga, así que ninguna comparación por nombre
#: lo reconoce (lo vio la revisión de la 506). No se acepta ninguno, tampoco
#: fuera de /mnt (un enlace puede llevar ahí): quien lo dicta tiene el nombre
#: entero.
_CORTO = re.compile(r"~\d")


def _de_windows_a_linux(ruta: str) -> str:
    m = re.match(r"^([a-zA-Z]):[\\/](.*)$", ruta)
    return f"/mnt/{m.group(1).lower()}/" + m.group(2).replace("\\", "/") if m else ruta


def _lugar_de(ruta: str, ls: dict[str, Path]) -> str | None:
    """El lugar más concreto que contiene una ruta absoluta."""
    try:
        destino = Path(ruta).resolve()
    except OSError:
        return None
    dentro = [(len(str(r)), k) for k, r in ls.items() if _dentro(destino, r.resolve())]
    return max(dentro)[1] if dentro else None


def resolver(lugar: str, ruta: str = "") -> tuple[Path, Path]:
    """(raíz, ruta) dentro del lugar. Acepta la ruta relativa o la absoluta
    que él dicte, en Linux o con letra de Windows; con una absoluta, el lugar
    puede ir vacío y se busca el que la contiene."""
    return _resolver(lugar, ruta)[1:]


def _resolver(lugar: str, ruta: str = "") -> tuple[_Confin, Path, Path]:
    lugar = (lugar or "").strip()
    ruta = _de_windows_a_linux((ruta or "").strip().strip('"'))
    never = _never()
    if lugar in never:
        raise FueraDeAlcance(f"«{lugar}» tiene guardrail never: no se lee (regla 7)")
    ls, pc = lugares(), lugares_pc()
    if not lugar and ruta.startswith("/"):
        lugar = _lugar_de(ruta, ls) or ""
        if not lugar:
            raise FueraDeAlcance(f"{ruta} no está en ninguno de sus lugares; los que hay: {', '.join(sorted(ls))}")
    if lugar not in ls:
        raise FueraDeAlcance(f"no hay un lugar «{lugar}»; los que hay: {', '.join(sorted(ls))}")
    raiz = ls[lugar].resolve()
    confin = _Confin(lugar, raiz, lugar in pc and ls[lugar] == pc[lugar], _vetadas(), never)
    destino = (Path(ruta) if ruta.startswith("/") else raiz / ruta).resolve()
    # En un disco de Windows (/mnt/c…) «Proyectos» y «proyectos» son la
    # misma carpeta: se compara sin mayúsculas y se rehace desde la raíz.
    if not _dentro(destino, raiz):
        raise FueraDeAlcance(f"{ruta} está fuera de {lugar}")
    relativas = destino.parts[len(raiz.parts):]
    destino = raiz.joinpath(*relativas)
    if any(_CORTO.search(t) for t in destino.parts):
        raise FueraDeAlcance(f"{ruta} lleva un nombre corto de Windows (con «~»): dímelo con su nombre entero")
    motivo = confin.por_que_no(destino, relativas)
    if motivo:
        raise FueraDeAlcance(motivo)
    if destino.is_file() and confin.salta_archivo(destino.name):
        raise FueraDeAlcance(f"{destino.name} parece una llave: no se abre")
    return confin, raiz, destino


# --- Listar y recorrer -------------------------------------------------------

def _en_la_nube(st: os.stat_result, ruta: str) -> bool:
    """Un archivo de OneDrive que sólo está en la nube: tamaño sin bloques en
    el disco. Leerlo lo baja; al buscar no se abre (medido el 11-dic: los
    «sólo en línea» dan 0 bloques, los locales no)."""
    return ruta.startswith("/mnt/") and st.st_size > 0 and getattr(st, "st_blocks", 1) == 0


def _info(p: Path, raiz: Path, lugar: str | None = None) -> dict:
    rel = str(p.relative_to(raiz)) or "."
    base = {"lugar": lugar, "ruta": rel} if lugar else {"ruta": rel}
    try:
        st = p.stat()
    except OSError:
        return base | {"tipo": "?"}
    out = base | {"tipo": "carpeta" if p.is_dir() else "archivo",
                  "bytes": st.st_size if p.is_file() else None,
                  "modificado": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="minutes")}
    if p.is_file() and _en_la_nube(st, str(p)):
        out["en_la_nube"] = True
    return out


def _no_se_lee(nombre: str, pid: str) -> str:
    return f"{nombre} (proyecto «{pid}», guardrail never: no se lee)"


def listar(lugar: str, ruta: str = "", n: int = 200) -> dict:
    confin, raiz, d = _resolver(lugar, ruta)
    if not d.is_dir():
        raise FueraDeAlcance(f"{ruta} no es una carpeta")
    hijos = sorted(d.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    # Un proyecto `never` no se enseña como una carpeta más, pero se dice que
    # está: si no, el modelo concluye «no existe» y lo busca por otro lado.
    vetados = [_no_se_lee(h.name, confin.claves_never[_clave(h)])
               for h in hijos if h.is_dir() and _clave(h) in confin.claves_never]
    hijos = [h for h in hijos
             if not (h.is_dir() and confin.salta_carpeta(str(h), h.name)) and not (h.is_file() and confin.salta_archivo(h.name))]
    out = {"lugar": confin.nombre, "carpeta": str(d.relative_to(raiz)) or ".", "total": len(hijos),
           "entradas": [_info(h, raiz) for h in hijos[:n]]}
    if vetados:
        out["no_se_leen"] = vetados
    return out


class _Recorrido:
    """Un recorrido a lo ancho con tope de tiempo: lo de arriba sale antes,
    que es donde suele estar un documento. Un repo de git o un proyecto
    registrado dentro de un lugar de la PC se deja para el final: su código
    no es un documento, y se busca como proyecto."""

    def __init__(self, confin: _Confin, hasta: float | None, profundidad: int, carpetas: bool = False,
                 diferir: set[str] = frozenset()):
        self.confin, self.hasta, self.profundidad, self.carpetas = confin, hasta, profundidad, carpetas
        self.diferir = diferir
        self.cortado = False
        #: Las carpetas de proyectos `never` que se encontró y no abrió.
        self.never_vistos: list[tuple[str, str]] = []

    def __call__(self, d: Path):
        cola, despues = deque([(str(d), 0)]), []
        while cola or despues:
            if not cola:
                cola.extend(despues)
                despues = []
            ruta, prof = cola.popleft()
            if self.hasta and time.monotonic() > self.hasta:
                self.cortado = True
                return
            try:
                hijos = list(os.scandir(ruta))
            except OSError:
                continue
            es_repo = self.confin.es_pc and any(h.name == ".git" for h in hijos)
            for h in hijos:
                try:
                    if h.is_dir(follow_symlinks=False):
                        pid = self.confin.claves_never.get(_clave(h.path))
                        if pid:
                            self.never_vistos.append((h.name, pid))
                        if self.confin.salta_carpeta(h.path, h.name):
                            continue
                        if self.carpetas:
                            yield h
                        if prof < self.profundidad:
                            aplazar = es_repo or _clave(h.path) in self.diferir
                            (despues if aplazar else cola).append((h.path, prof + 1))
                    elif h.is_file(follow_symlinks=False) and not self.confin.salta_archivo(h.name):
                        yield h
                except OSError:
                    continue


def _objetivos(lugar: str | None, ruta: str) -> list[tuple[_Confin, Path, Path]]:
    """Dónde recorrer: un lugar (o una carpeta suya) o, sin lugar, todos los
    de la PC, sin repetir uno que esté dentro de otro (con OneDrive, el
    escritorio y los documentos suelen estar dentro)."""
    if lugar or (ruta or "").strip().startswith("/") or re.match(r"^[a-zA-Z]:", (ruta or "").strip()):
        return [_resolver(lugar or "", ruta)]
    pc = {k: v.resolve() for k, v in lugares_pc().items()}
    out = []
    for k, r in sorted(pc.items(), key=lambda kv: len(str(kv[1]))):
        if any(_dentro(r, o[1]) for o in out):
            continue
        try:
            out.append(_resolver(k, ""))
        except FueraDeAlcance:
            # Uno de serie dentro de algo vetado (un `never`, su `pc: nunca:`):
            # se salta ése, no la búsqueda entera.
            continue
    if not out:
        raise FueraDeAlcance("no tiene lugares de la PC: dile qué proyecto, o que añada uno en secretario.yml → pc")
    # El que contiene a otros (OneDrive) va el último: es el más grande, y
    # el tiempo se reparte (`_repartir`), así que los pequeños acaban enteros.
    return sorted(out, key=lambda o: sum(_dentro(r, o[1]) for r in pc.values()))


def _repartir(hasta: float, quedan: int) -> float:
    """Hasta cuándo recorre éste: lo que queda, a partes iguales entre los
    que faltan. Lo que uno pequeño no gasta lo heredan los siguientes."""
    ahora = time.monotonic()
    return ahora + max(0.0, hasta - ahora) / max(1, quedan)


def _diferir_proyectos() -> set[str]:
    return {_clave(Path(r)) for p in _proyectos() for r in p.todas_las_rutas()}


def recientes(lugar: str | None, ruta: str = "", n: int = 30, profundidad: int = 5) -> dict:
    """Lo último que tocó: los archivos modificados más recientemente."""
    vistos, cortado = [], False
    objetivos = _objetivos(lugar, ruta)
    fin = time.monotonic() + (TOPE_BUSCAR_PC_S if any(o[0].es_pc for o in objetivos) else TOPE_BUSCAR_S)
    for i, (confin, raiz, d) in enumerate(objetivos):
        recorrer = _Recorrido(confin, _repartir(fin, len(objetivos) - i), profundidad,
                              diferir=_diferir_proyectos() if confin.es_pc else set())
        for h in recorrer(d):
            try:
                vistos.append((h.stat().st_mtime, Path(h.path), raiz, confin.nombre))
            except OSError:
                continue
            if len(vistos) > 50_000:
                break
        cortado = cortado or recorrer.cortado
    vistos.sort(key=lambda x: x[0], reverse=True)
    out = {"lugar": lugar or "(la PC)", "carpeta": ruta or ".",
           "archivos": [_info(p, raiz, nombre) for _, p, raiz, nombre in vistos[:n]]}
    if cortado:
        out["cortado"] = "no dio tiempo a mirarlo todo: acota con `lugar` o `ruta`"
    return out


# --- Leer --------------------------------------------------------------------

def _sin_dtd(xml: bytes) -> bytes:
    """Un office no necesita DTD: uno que la trae se rechaza entero, y con él
    las entidades (la de mil millones de risas y las externas). Lo dice expat
    al leerlo, no una búsqueda en los bytes: en UTF-16 `<!DOCTYPE` no se ve."""
    def con_dtd(*_):
        raise FueraDeAlcance("ese documento trae una DTD: no se abre")
    lector = expat.ParserCreate()
    lector.StartDoctypeDeclHandler = con_dtd
    lector.EntityDeclHandler = con_dtd
    try:
        lector.Parse(xml, True)
    except expat.ExpatError as exc:
        raise FueraDeAlcance(f"no se entiende el documento por dentro: {exc}") from exc
    return xml


class _Zip:
    """Las partes de un office, con tope a lo descomprimido entre todas: el
    tamaño que declara la cabecera puede mentir, así que se cuenta leyendo."""

    def __init__(self, f: Path):
        try:
            self.z = zipfile.ZipFile(f)
        except zipfile.BadZipFile as exc:
            raise FueraDeAlcance(f"{f.name} no es un documento de Office válido") from exc
        self.quedan = MAX_DESCOMPRIMIDO

    def nombres(self) -> list[str]:
        return self.z.namelist()

    def xml(self, nombre: str):
        try:
            with self.z.open(nombre) as parte:
                datos = parte.read(self.quedan + 1)
        except KeyError:
            return None
        except (RuntimeError, NotImplementedError, zipfile.BadZipFile, zlib.error, EOFError) as exc:
            # Cifrado (RuntimeError), comprimido de una forma rara o roto.
            raise FueraDeAlcance(f"no se puede abrir por dentro ({exc})") from exc
        self.quedan -= len(datos)
        if self.quedan < 0:
            raise FueraDeAlcance("ese documento descomprimido pesa demasiado: no se abre")
        try:
            return ElementTree.fromstring(_sin_dtd(datos))
        except ElementTree.ParseError as exc:
            raise FueraDeAlcance(f"no se entiende {nombre}: {exc}") from exc


def _local(etiqueta: str) -> str:
    return etiqueta.rsplit("}", 1)[-1]


def _parrafos(raiz, parrafo: str, texto: str) -> list[str]:
    out = []
    for p in raiz.iter():
        if _local(p.tag) != parrafo:
            continue
        trozos = []
        for x in p.iter():
            nombre = _local(x.tag)
            if nombre == texto and x.text:
                trozos.append(x.text)
            elif nombre == "tab":
                trozos.append("\t")
            elif nombre in ("br", "cr"):
                trozos.append("\n")
        linea = "".join(trozos).rstrip()
        if linea:
            out.append(linea)
    return out


def _numero(nombre: str) -> int:
    m = re.search(r"(\d+)\.xml$", nombre)
    return int(m.group(1)) if m else 0


def _docx(z: _Zip, max_chars: int) -> str:
    out = []
    partes = ["word/document.xml"] + sorted(n for n in z.nombres() if re.match(r"word/(footnotes|endnotes)\.xml$", n))
    for nombre in partes:
        raiz = z.xml(nombre)
        if raiz is not None:
            out += _parrafos(raiz, "p", "t")
        if sum(map(len, out)) > max_chars:
            break
    return "\n".join(out)


def _pptx(z: _Zip, max_chars: int) -> str:
    out = []
    for nombre in sorted((n for n in z.nombres() if re.match(r"ppt/slides/slide\d+\.xml$", n)), key=_numero):
        raiz = z.xml(nombre)
        if raiz is None:
            continue
        out.append(f"## Diapositiva {_numero(nombre)}")
        out += _parrafos(raiz, "p", "t")
        if sum(map(len, out)) > max_chars:
            break
    return "\n".join(out)


def _xlsx(z: _Zip, max_chars: int) -> str:
    comunes = []
    raiz = z.xml("xl/sharedStrings.xml")
    if raiz is not None:
        for si in raiz:
            comunes.append("".join(x.text or "" for x in si.iter() if _local(x.tag) == "t"))
    hojas = []
    libro, enlaces = z.xml("xl/workbook.xml"), z.xml("xl/_rels/workbook.xml.rels")
    destinos = {}
    if enlaces is not None:
        for r in enlaces:
            destino = (r.get("Target") or "").lstrip("/")
            destinos[r.get("Id")] = destino if destino.startswith("xl/") else "xl/" + destino
    if libro is not None:
        for h in libro.iter():
            if _local(h.tag) == "sheet":
                rid = next((v for k, v in h.attrib.items() if _local(k) == "id"), None)
                if rid in destinos:
                    hojas.append((h.get("name") or "", destinos[rid]))
    if not hojas:
        hojas = [(f"Hoja {_numero(n)}", n) for n in sorted(
            (n for n in z.nombres() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)), key=_numero)]
    out, total = [], 0
    for nombre, parte in hojas:
        raiz = z.xml(parte)
        if raiz is None:
            continue
        out.append(f"## Hoja: {nombre}")
        for fila in raiz.iter():
            if _local(fila.tag) != "row":
                continue
            celdas = []
            for c in fila:
                if _local(c.tag) != "c":
                    continue
                tipo = c.get("t")
                valor = next((x.text for x in c if _local(x.tag) == "v"), None)
                if tipo == "s" and valor is not None and valor.isdigit() and int(valor) < len(comunes):
                    valor = comunes[int(valor)]
                elif tipo == "inlineStr":
                    valor = "".join(x.text or "" for x in c.iter() if _local(x.tag) == "t")
                celdas.append(valor or "")
            linea = "\t".join(celdas).rstrip()
            if linea:
                out.append(linea)
                total += len(linea)
            if total > max_chars:
                return "\n".join(out)
    return "\n".join(out)


def _pdf(f: Path, segundos: float = 60) -> str:
    from .. import maquina
    pdftotext = maquina.encontrar("pdftotext")
    if not pdftotext:
        raise FueraDeAlcance("para leer un PDF hace falta pdftotext (el paquete poppler-utils), y no está en esta máquina")
    try:
        r = subprocess.run([pdftotext, "-enc", "UTF-8", "-q", str(f), "-"], capture_output=True,
                           timeout=max(1.0, segundos))
    except subprocess.TimeoutExpired as exc:
        raise FueraDeAlcance(f"{f.name}: convertir el PDF pasó de {round(segundos)} s") from exc
    if r.returncode != 0:
        raise FueraDeAlcance(f"{f.name}: pdftotext no pudo con él (¿protegido?)")
    texto = r.stdout.decode("utf-8", errors="replace")
    if not texto.strip():
        raise FueraDeAlcance(f"{f.name} no trae texto: será un escaneo (una imagen); mira con ver_imagen")
    return texto


def texto_de(f: Path, max_chars: int = MAX_LEER, segundos: float = 60) -> str:
    """El texto de un archivo: tal cual si es texto; docx, xlsx y pptx con lo
    que trae Python (sin dependencias nuevas), y pdf con `pdftotext` si está.
    Sin tapar secretos: eso lo hace quien se lo da al modelo."""
    ext = f.suffix.lower()
    tope = MAX_DOCUMENTO if ext in DOCUMENTOS else MAX_ARCHIVO
    peso = f.stat().st_size
    if peso > tope:
        raise FueraDeAlcance(f"{f.name} pesa {peso // 1_000_000} MB: demasiado para leerlo entero")
    if ext == ".pdf":
        return _pdf(f, segundos)
    if ext in OFFICE:
        z = _Zip(f)
        try:
            return {"d": _docx, "x": _xlsx, "p": _pptx}[ext[1]](z, max_chars)
        finally:
            z.z.close()
    crudo = f.read_bytes()
    if b"\x00" in crudo[:8000]:
        raise FueraDeAlcance(f"{f.name} es binario")
    return crudo.decode("utf-8", errors="replace")


#: Lo más que pesa una foto que se trae para enseñarla (decisión 504): la de
#: un teléfono de hoy ronda los 3-8 MB, y `/intercambio/ver` la sirve entera.
TOPE_IMAGEN = 15_000_000
#: Dónde queda la copia, dentro del intercambio: bajo lo del secretario, por
#: día, de paso (caduca a los diez días, decisión 288).
MOSTRADAS = "mostradas"


def traer_imagen(lugar: str, ruta: str) -> str:
    """Copia una imagen de uno de sus lugares al intercambio, de paso, para
    enseñarla en el chat (decisión 504). Devuelve su ruta relativa al
    intercambio, la que lleva la tarjeta `imagenes`.

    El mismo confín que `leer` (`_resolver`: su lugar, nunca un proyecto
    `never`, ni `NUNCA_PC`, ni una llave), y además: sólo raster de verdad,
    mirado por sus primeros bytes (`intercambio.raster`; un SVG con nombre
    `.png` no pasa), y hasta `TOPE_IMAGEN`. La web no sirve nada de un
    proyecto (489): enseña esta copia, que caduca. Lanza `FueraDeAlcance`."""
    from .. import intercambio
    from .conversacion import CARPETA_ADJUNTOS
    from .tiempo import a_local
    _confin, _raiz, f = _resolver(lugar, ruta)
    if not f.is_file():
        raise FueraDeAlcance(f"{ruta} no es un archivo")
    peso = f.stat().st_size
    if peso > TOPE_IMAGEN:
        raise FueraDeAlcance(f"{f.name} pesa {peso / 1e6:.1f} MB: enseño hasta {TOPE_IMAGEN // 1_000_000} MB")
    with f.open("rb") as h:
        datos = h.read(TOPE_IMAGEN + 1)
    if len(datos) > TOPE_IMAGEN:
        # Creció entre el stat y la lectura: lo que manda es lo leído.
        raise FueraDeAlcance(f"{f.name} pesa más de {TOPE_IMAGEN // 1_000_000} MB")
    ext = intercambio.raster(datos)
    if ext is None:
        raise FueraDeAlcance(f"{f.name} no es una imagen que se pueda enseñar (png, jpg, gif o webp, mirado por "
                             "dentro, no por su nombre)")
    tronco = Path(intercambio.nombre_seguro(f.name)).stem or "imagen"
    dia = a_local(memoria.ahora(), "%Y%m%d")
    destino = intercambio.guardar(tronco + ext, datos, dentro=f"{CARPETA_ADJUNTOS}/{MOSTRADAS}/{dia}", de_paso=True)
    return destino.relative_to(intercambio.carpeta()).as_posix()


def leer(lugar: str, ruta: str, desde: int = 1, max_chars: int = MAX_LEER) -> dict:
    confin, raiz, f = _resolver(lugar, ruta)
    if not f.is_file():
        raise FueraDeAlcance(f"{ruta} no es un archivo")
    return _leido(f, confin.nombre, str(f.relative_to(raiz)), desde, max_chars)


def _leido(f: Path, lugar: str, ruta: str, desde: int, max_chars: int) -> dict:
    """Lo que devuelve `leer`, venga de un lugar o del intercambio: los mismos
    topes (`texto_de`) y los secretos tapados (`memoria.ocultar_secretos`)."""
    lineas = texto_de(f, max_chars + MAX_LEER).splitlines()
    desde = max(1, int(desde or 1))
    texto = "\n".join(lineas[desde - 1:])
    cortado = len(texto) > max_chars
    out = {"lugar": lugar, "ruta": ruta, "lineas": len(lineas), "desde": desde,
           "texto": memoria.ocultar_secretos(texto[:max_chars]),
           "cortado": f"sigue: pide desde la línea {desde + texto[:max_chars].count(chr(10)) + 1}" if cortado else ""}
    if f.suffix.lower() in DOCUMENTOS:
        out["convertido"] = f"texto sacado del {f.suffix.lower()[1:]}: sin formato ni imágenes"
    return out


# --- Lo que él le pasa del intercambio (decisión 514) ------------------------

#: Cómo se llama el intercambio cuando el modelo lo da como `lugar`. No es un
#: lugar de `lugares()`: no se lista ni se busca ahí, sólo se abre lo que él pasó.
INTERCAMBIO = "intercambio"
#: Los enlaces con que la web enseña o baja un archivo del intercambio,
#: enteros, sin el servidor o sin la barra de delante.
_ENLACE_INTERCAMBIO = re.compile(r"(?:^|/)intercambio/(?:ver|bajar)/(.+)$")


def ruta_en_el_intercambio(ruta: str) -> str | None:
    """Si `ruta` apunta al intercambio, cómo dársela a `intercambio.relativa`;
    si no, None. Es la única lectura de «esto es del intercambio»: la usan
    `del_intercambio` (lo que pide el modelo) y `conversacion._nombradas`
    (lo que escribió él), para que lo que cuenta como pasado sea lo mismo que
    se puede abrir.

    Vale la ruta absoluta que cae dentro (con letra de Windows o `~`), un
    enlace `/intercambio/ver/…` o `/intercambio/bajar/…` (con o sin el
    servidor, codificado o no) y `intercambio/<relativa>`."""
    from urllib.parse import unquote

    from .. import intercambio
    crudo = _de_windows_a_linux(unquote(str(ruta or "").strip().strip('"')).split("?", 1)[0].split("#", 1)[0])
    if crudo.startswith("~/"):
        crudo = str(Path(crudo).expanduser())
    if crudo.startswith("/"):
        raiz = intercambio.carpeta().resolve()
        try:
            real = Path(crudo).resolve()
        except OSError:
            return None
        if real == raiz or raiz in real.parents:
            return crudo
    m = _ENLACE_INTERCAMBIO.search(crudo)
    if m:
        return m.group(1)
    if crudo.startswith(INTERCAMBIO + "/"):
        return crudo[len(INTERCAMBIO) + 1:]
    return None


def del_intercambio(lugar: str, ruta: str) -> str | None:
    """Si `leer_archivo` apunta al intercambio, la ruta tal cual hay que
    dársela a `intercambio.relativa`; si no, None y sigue por `leer`.

    Apunta ahí una ruta absoluta que cae dentro (la que ve el modelo de lo
    adjunto), un enlace `/intercambio/ver/…` o `/intercambio/bajar/…` (el que
    copia él de la web), o `lugar` «intercambio» con la relativa, si no hay un
    lugar suyo con ese nombre."""
    suya = ruta_en_el_intercambio(ruta)
    if suya is not None:
        return suya
    if (lugar or "").strip().lower() == INTERCAMBIO and INTERCAMBIO not in lugares():
        return _de_windows_a_linux(str(ruta or "").strip().strip('"'))
    return None


def vetado_en_el_intercambio(relativa: str) -> str | None:
    """Por qué no se abre un archivo del intercambio aunque lo pasara él, o
    None. `relativa`, ya como la da `intercambio.relativa`. Lo usan
    `leer_del_intercambio` y `ver_imagen`."""
    from .. import intercambio
    from .investigar import CARPETA_IMAGENES
    tramos = relativa.split("/")
    if relativa.startswith(CARPETA_IMAGENES + "/"):
        return "eso lo bajó de la web la investigación: no se abre"
    if es_llave(tramos[-1]) or any(t.lower() in CARPETAS_LLAVE for t in tramos[:-1]):
        return f"{tramos[-1]} parece una llave: no se abre"
    never = {intercambio.nombre_seguro(pid) for pid in _never()}
    if len(tramos) > 1 and tramos[0] in never:
        return f"eso está en la carpeta del proyecto «{tramos[0]}», que tiene guardrail never: no se abre (regla 7)"
    return None


def leer_del_intercambio(ruta: str, desde: int = 1, max_chars: int = MAX_LEER) -> dict:
    """Un archivo del intercambio, con los topes de `texto_de` y lo mismo que
    devuelve `leer` (decisión 514).

    🔴 No mira si él se lo pasó: eso lo decide quien llama
    (`conversacion.pasado_por_el_dueno`), con lo que escribió él en su hilo.
    Aquí sólo lo que no se abre nunca, aunque lo haya pasado él:

    - lo que `intercambio.relativa` rechaza: fuera de la carpeta (también por
      un enlace), o un nombre que habría que sanear (llevaría a otro archivo);
    - lo que bajó de la web la investigación (504): lo escribió cualquiera;
    - lo que suele ser una llave, por nombre o por carpeta (regla dura 5);
    - la carpeta de un proyecto `never` (regla dura 7).

    Nada de esto lista ni busca en el intercambio: abre un archivo concreto."""
    from .. import ideas, intercambio
    try:
        relativa = intercambio.relativa(ruta)
    except ValueError as exc:
        raise FueraDeAlcance(str(exc)) from None
    motivo = vetado_en_el_intercambio(relativa)
    if motivo:
        raise FueraDeAlcance(motivo)
    f = intercambio.carpeta().resolve() / relativa
    if f.suffix.lower() in ideas.TIPOS_IMAGEN:
        raise FueraDeAlcance(f"{f.name} es una imagen: mírala con `ver_imagen`")
    return _leido(f, INTERCAMBIO, relativa, desde, max_chars)


# --- Buscar ------------------------------------------------------------------

def _plano(texto: str) -> str:
    """Sin mayúsculas ni tildes: «imagenes» encuentra «Imágenes»."""
    t = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def _buscar_rg(d: Path, raiz: Path, texto: str, lineas: list, n: int) -> bool:
    """Con ripgrep, si lo hay. False si no se pudo usar."""
    rg = shutil.which("rg")
    if not rg:
        return False
    excluir = [a for s in SALTAR | CARPETAS_LLAVE for a in ("-g", f"!{s}")] + [a for llave in LLAVES for a in ("-g", f"!{llave}")]
    try:
        r = subprocess.run([rg, "-i", "-n", "-F", "--max-count", "3", "--max-filesize", "1M", *excluir,
                            "--", texto, str(d)], capture_output=True, text=True, timeout=TOPE_BUSCAR_S)
        for linea_rg in r.stdout.splitlines()[: n * 3]:
            ruta_, _, resto = linea_rg.partition(":")
            num, _, linea = resto.partition(":")
            lineas.append({"ruta": str(Path(ruta_).relative_to(raiz)), "linea": int(num) if num.isdigit() else 0,
                           "texto": memoria.ocultar_secretos(linea.strip()[:300])})
    except subprocess.TimeoutExpired:
        lineas.append({"ruta": "", "linea": 0, "texto": f"(la búsqueda pasó de {TOPE_BUSCAR_S} s: acota la carpeta)"})
    return True


def _coincide_lineas(texto: str, t: str, ruta: str, lineas: list, lugar: str | None) -> None:
    halladas = 0
    for i, linea in enumerate(texto.splitlines(), 1):
        if t in _plano(linea):
            fila = {"ruta": ruta, "linea": i, "texto": memoria.ocultar_secretos(linea.strip()[:300])}
            lineas.append(({"lugar": lugar} if lugar else {}) | fila)
            halladas += 1
            if halladas >= 3:
                return


def buscar(lugar: str | None, texto: str, ruta: str = "", n: int = 40, extension: str = "") -> dict:
    """Archivos cuyo nombre o contenido tiene `texto` (sin mayúsculas ni
    tildes). Sin `lugar`, en todos los de la PC. En el nombre basta con que
    estén todas las palabras; en el contenido, la frase. `extension` acota
    («pdf», «.docx»)."""
    texto = (texto or "").strip()
    if not texto:
        raise FueraDeAlcance("dime qué buscar")
    ext = ("." + extension.strip().lower().lstrip(".")) if (extension or "").strip() else ""
    objetivos = _objetivos(lugar, ruta)
    varios = len(objetivos) > 1 or not lugar
    t, palabras = _plano(texto), _plano(texto).split()
    inicio = time.monotonic()
    tope = TOPE_BUSCAR_PC_S if any(o[0].es_pc for o in objetivos) else TOPE_BUSCAR_S
    nombres, lineas, textos, documentos, cortado, sin_abrir, no_se_leen = [], [], [], [], False, 0, []
    diferir = _diferir_proyectos()
    # En la PC, recorrer se queda con 6 de cada 10 segundos: si se los
    # comiera todos, lo que encontró no tendría tiempo de mirarse por dentro,
    # y buscar por contenido es la mitad de lo que se pide.
    fin_recorrido = inicio + tope * (0.6 if any(o[0].es_pc for o in objetivos) else 1.0)
    for i, (confin, raiz, d) in enumerate(objetivos):
        etiqueta = confin.nombre if varios else None
        recorrer = _Recorrido(confin, _repartir(fin_recorrido, len(objetivos) - i), 8, carpetas=True,
                              diferir=diferir if confin.es_pc else set())
        con_rg = not confin.es_pc and not ext and _buscar_rg_sirve(confin, d) and \
            _buscar_rg(d, raiz, texto, lineas, n)
        for h in recorrer(d):
            plano = _plano(h.name)
            sufijo = Path(h.name).suffix.lower()
            if all(p in plano for p in palabras) and (not ext or sufijo == ext) and len(nombres) < n:
                nombres.append(_info(Path(h.path), raiz, etiqueta))
            if con_rg or h.is_dir(follow_symlinks=False) or (ext and sufijo != ext):
                continue
            es_texto = sufijo in (TEXTO_PC if confin.es_pc else TEXTO)
            if not es_texto and sufijo not in DOCUMENTOS:
                continue
            try:
                st = h.stat()
            except OSError:
                continue
            if _en_la_nube(st, h.path):
                continue
            if es_texto and st.st_size <= 1_000_000:
                textos.append((st.st_mtime, Path(h.path), raiz, etiqueta))
            elif not es_texto and st.st_size <= MAX_DOCUMENTO:
                documentos.append((st.st_mtime, Path(h.path), raiz, etiqueta))
        cortado = cortado or recorrer.cortado
        no_se_leen += [_no_se_lee(nombre, pid) for nombre, pid in recorrer.never_vistos
                       if all(x in _plano(nombre) for x in palabras)]
    # Lo reciente primero: si no da tiempo a todo, que sea lo último que tocó.
    fin = inicio + tope
    for lista, convertir in ((textos, False), (documentos, True)):
        lista.sort(key=lambda x: x[0], reverse=True)
        for i, (_, p, raiz, etiqueta) in enumerate(lista):
            if len(lineas) >= n:
                break
            if time.monotonic() > fin:
                cortado = True
                break
            if convertir and i >= CONVERTIR_AL_BUSCAR:
                sin_abrir = len(lista) - i
                break
            try:
                contenido = texto_de(p, MAX_LEER * 4, segundos=fin - time.monotonic()) if convertir else \
                    p.read_text(encoding="utf-8", errors="ignore")
            except (OSError, FueraDeAlcance):
                continue
            _coincide_lineas(contenido, t, str(p.relative_to(raiz)), lineas, etiqueta)
    out = {"lugar": lugar or "(la PC: " + ", ".join(o[0].nombre for o in objetivos) + ")",
           "carpeta": ruta or ".", "por_nombre": nombres, "por_contenido": lineas[:n],
           "segundos": round(time.monotonic() - inicio, 1)}
    if cortado:
        out["cortado"] = ("no dio tiempo a mirarlo todo (no hay índice): lo de arriba y lo más reciente sí; "
                          "acota con `lugar`, `ruta` o `extension` para ir más hondo")
    if no_se_leen:
        out["no_se_leen"] = no_se_leen
    if sin_abrir:
        out["sin_abrir"] = (f"{sin_abrir} pdf/office más viejos no se miraron por dentro (sólo los "
                            f"{CONVERTIR_AL_BUSCAR} más recientes): ábrelos con `leer_archivo` si su nombre encaja")
    return out


def _buscar_rg_sirve(confin: _Confin, d: Path) -> bool:
    """ripgrep no sabe de proyectos `never` ni de lo vetado: sólo se usa si
    no hay nada de eso dentro de la carpeta."""
    return not any(_dentro(v, d) for v in confin.vetadas) and \
        not any(_dentro(r, d) for rs in confin.never.values() for r in rs)
