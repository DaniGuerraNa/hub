"""Reuniones: el hub da la orden de grabar y enseña lo procesado.

Cinco piezas, cada una donde puede hacer su trabajo:

- **El agente de Windows** (`~/projects/reuniones/agente`) graba: es el único
  que ve el escritorio y el audio de las aplicaciones. No escucha en ningún
  puerto: llama aquí cada segundo (`/api/reuniones/latido`) contando qué ve
  (monitores, micros, apps con audio) y recibe la orden vigente.
- **El hub** guarda esa orden y lo último que contó el agente, en archivos de
  su carpeta de datos —nada de esto está en `projects.yml` ni hace falta
  reconstruirlo (regla dura 1: no va a la base)—.
- **El procesado** (`reuniones procesar`, en WSL) transcribe en la GPU y
  resume. El hub lo lanza cuando el agente dice que terminó una grabación.
- **El Puente KVM** graba una reunión del Mac por el JetKVM, con su botón y en
  su carpeta (`<id>-kvm`, decisión 443). El hub no le pregunta (438): el ciclo
  lento del muestreo mira esa carpeta y lanza el procesado de lo terminado
  (`procesar_pendientes`). Su Claude no abre esa carpeta: le pide al hub
  lo que la persona le compartió de una reunión en el panel del puente
  (`compartida`, decisión 494), y el hub se lo da en texto (`api.reunion_del_puente`).

- **Un agente en otro Windows** (decisión 545), con el hub en otra máquina de la
  misma persona: su alta y su llave son de `agente_windows`, sube lo grabado por
  `reuniones_subida` y aquí tiene su latido y su orden aparte (`_casa`). Lo del
  agente de este equipo sigue donde siempre: sin decir cuál, es él.

🔴 Lo grabado es contenido laboral y de terceros. Nada de aquí sale de las
máquinas de quien graba salvo el texto de la transcripción, que va a Claude para el resumen,
y lo que la persona le compartió al Claude del puente (494). El audio, nunca.
"""
from __future__ import annotations

import base64
import contextlib
import fcntl
import hashlib
import hmac
import itertools
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

from . import agente_windows, config

# `AAAAMMDD-HHMMSS`, y `-kvm` detrás si la grabó el Puente KVM (decisión 443):
# el sufijo evita choques con el agente de Windows en el mismo segundo y dice
# en qué carpeta vive (`carpeta_de`). Va detrás para no cambiar el orden por fecha.
ID = re.compile(r"^\d{8}-\d{6}(?:-kvm)?$")
SUFIJO_PUENTE = "-kvm"
VIVO_S = 6


def carpeta() -> Path:
    d = config.HUB_HOME / "reuniones"
    d.mkdir(parents=True, exist_ok=True)
    return d


#: El agente que vive en el mismo Windows que el hub (decisión 280). Los de
#: otras máquinas llevan el id de su alta (`agente_windows`, 545).
ESTE = "este-equipo"


def _casa(de: str = ESTE) -> Path:
    """Donde se guarda lo de cada agente: su latido, su orden, sus miniaturas.
    Lo de este equipo, donde siempre, para que ni él ni quien lo lee noten que
    hay otros."""
    if de == ESTE:
        return carpeta()
    if not agente_windows.ID.fullmatch(de or ""):
        raise ValueError("ese Windows no existe")
    return carpeta() / "agentes" / de


@contextlib.contextmanager
def _solo_uno(nombre: str, espera: bool = True):
    """Un proceso cada vez: a grabar y a procesar llaman la web, el secretario
    y el muestreo. Sin `espera`, da False si ya hay otro."""
    with open(carpeta() / nombre, "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | (0 if espera else fcntl.LOCK_NB))
        except BlockingIOError:
            yield False
            return
        yield True


def proyecto() -> Path:
    from . import componentes
    return componentes.carpeta("reuniones")


# ───────────────────────────── dónde está el agente ─────────────────────────────
#
# El agente guarda las grabaciones junto a su carpeta (`<base>\\agente` →
# `<base>\\grabaciones`), así que basta un dato: dónde lo pusiste en Windows.
# Lo da la persona en la pantalla y se guarda en la carpeta de datos del hub.
# Sin él, `D:\\reuniones`, que es donde vivía antes de poder elegirse: así una
# instalación de entonces sigue funcionando sin tocar nada.

POR_OMISION_WINDOWS = r"D:\reuniones\agente"
SUGERIDA_WINDOWS = r"C:\reuniones\agente"
# Sin `/`: Windows la acepta como separador, y `C:\\a/..\\b` colaría un `..`
# que el troceo por `\\` no vería.
_WINDOWS = re.compile(r"^([A-Za-z]):\\([^:*?\"<>|\r\n/]*)$")


def _ajustes() -> Path:
    return carpeta() / "ajustes.json"


def ajuste(clave: str):
    """Lo que eligió la persona en la pantalla, o None: lo de fábrica (o que
    no se puede leer: `ajustes_rotos`)."""
    todo = leer(_ajustes())
    return todo.get(clave) if isinstance(todo, dict) else None


def ajustes_rotos() -> bool:
    """Si hay algo elegido y no se sabe qué. No es lo mismo que no haber
    elegido: ahí pudo decirse que nada saliera a Claude (550)."""
    return _ajustes().exists() and not isinstance(leer(_ajustes()), dict)


def ajustar(de_cero: bool = False, **cambios) -> None:
    """Guarda lo elegido; None quita esa clave y vuelve a lo de fábrica. Sobre
    unos ajustes que no se leen sólo escribe con `de_cero`, y aparta lo roto."""
    with _solo_uno("ajustes.lock"):
        if ajustes_rotos():
            if not de_cero:
                raise ValueError("lo elegido en Reuniones no se puede leer: guarda antes «Cómo se procesan»")
            _ajustes().replace(_ajustes().with_name("ajustes-roto.json"))
        todo = {**(leer(_ajustes()) or {}), **cambios}
        escribir(_ajustes(), {k: v for k, v in todo.items() if v is not None})


def carpeta_windows() -> str | None:
    """La carpeta del agente que dio la persona, tal como la escribió."""
    return ajuste("agente_windows")


def a_wsl(ruta: str) -> Path:
    """`C:\\reuniones\\agente` → `/mnt/c/reuniones/agente`.

    🔴 Llega de un formulario y acaba siendo donde el hub escribe, así que se
    valida entera: una unidad y una ruta absoluta, sin `..` ni caracteres que
    Windows no admite."""
    m = _WINDOWS.match((ruta or "").strip())
    if not m:
        raise ValueError("escribe una ruta de Windows completa, como C:\\reuniones\\agente")
    partes = [p for p in m.group(2).split("\\") if p]
    if not partes or any(p in (".", "..") for p in partes):
        raise ValueError("la ruta no puede ser la raíz de la unidad ni llevar «..»")
    return Path("/mnt", m.group(1).lower(), *partes)


def guardar_carpeta_windows(ruta: str) -> Path:
    destino = a_wsl(ruta)
    ajustar(agente_windows=ruta.strip().rstrip("\\"))
    return destino


def carpeta_agente() -> Path:
    """Donde está el agente de Windows, visto desde WSL."""
    if os.environ.get("REUNIONES_AGENTE"):
        return Path(os.environ["REUNIONES_AGENTE"])
    if os.environ.get("REUNIONES_RAIZ"):
        return Path(os.environ["REUNIONES_RAIZ"]).parent / "agente"
    return a_wsl(carpeta_windows() or POR_OMISION_WINDOWS)


def raiz() -> Path:
    """Donde están las grabaciones: junto al agente, salvo que se diga otra cosa."""
    return Path(os.environ.get("REUNIONES_RAIZ") or carpeta_agente().parent / "grabaciones")


def raiz_subidas() -> Path:
    """Donde quedan las que mandan los agentes de otras máquinas (545). Con
    `REUNIONES_RAIZ`, ahí, con las demás. Sin ella, en los datos del hub y no
    junto al agente de este equipo: en un servidor no hay tal agente, y donde
    lo hay, su carpeta está en un disco de Windows que puede no estar montado."""
    return Path(os.environ.get("REUNIONES_RAIZ") or carpeta() / "grabaciones")


def raiz_puente() -> Path:
    """Donde deja el Puente KVM las reuniones del Mac (decisión 443). No se
    crea: la carpeta es del puente y el hub sólo la lee.

    Misma convención que `puente.puerto()`: la variable del puente si está,
    y si no, su sitio de siempre. Sin importar `hub.puente`, que fuera de
    `api.py` nadie lo hace (`tests/test_puertas.py`): esto no le pregunta
    nada al puente, mira una carpeta."""
    return Path(os.environ.get("PUENTE_HOME") or Path.home() / ".local/share/puente-kvm") / "reuniones"


def raices() -> list[Path]:
    """Las carpetas donde hay reuniones: la del agente siempre; la de lo que
    llega de otras máquinas, si ha llegado algo; la del puente, sólo con la herramienta encendida y si existe. Apagada, sus reuniones no
    asoman en ningún sitio (438)."""
    from . import opcionales
    out = [raiz()]
    if raiz_subidas() != out[0] and raiz_subidas().is_dir():
        out.append(raiz_subidas())
    if opcionales.encendida("puente-kvm") and raiz_puente().is_dir():
        out.append(raiz_puente())
    return out


def copiar_agente() -> dict:
    """Deja el agente en la carpeta que dio la persona, listo para `instalar.cmd`.

    Lo pide ella con un botón y escribe sólo ahí, en la carpeta que eligió para
    él. `iniciar.cmd` sale con el puerto de ESTE hub: el de la copia dice 8787,
    y un hub en otro puerto no recibiría ningún latido."""
    contenido = agente_windows.archivos(proyecto() / "agente", f"http://127.0.0.1:{config.WEB_PORT}")
    destino = carpeta_agente()
    if not destino.parent.parent.is_dir():
        raise ValueError(f"no se ve {destino.parent.parent} desde aquí: ¿es una unidad de Windows montada en WSL?")
    destino.mkdir(parents=True, exist_ok=True)
    for nombre, datos in contenido.items():
        (destino / nombre).write_bytes(datos)
    return {"carpeta": str(destino), "windows": carpeta_windows() or POR_OMISION_WINDOWS,
            "archivos": list(contenido)}


# ── el agente de otro Windows (decisión 545) ──────────────────────────────────

#: Desde aquí el agente sabe subir lo que graba. Uno anterior, en otra máquina,
#: grabaría y la reunión no llegaría nunca.
AGENTE_SUBE = (0, 5, 0)


def bajar_agente(url_hub: str, nombre: str = "", id_: str = "") -> dict:
    """El `.zip` del agente para otro Windows, con la dirección del hub y su
    llave: uno nuevo (`nombre`) o, para actualizarlo, uno que ya está (`id_`).
    Lo que puede fallar se mira antes de dar de alta a nadie."""
    origen = proyecto() / "agente"
    agente_windows.archivos(origen, url_hub)
    hay = _version_en(origen / "agente.py")
    if (_tupla(hay) or ()) < AGENTE_SUBE:
        raise ValueError(f"el agente que trae este hub ({hay or 'sin versión'}) no sabe subir lo que graba")
    quien = agente_windows.renovar(id_) if id_ else agente_windows.alta(nombre)
    return {"id": quien["id"], "nombre": quien["nombre"], "version": hay,
            "archivo": agente_windows.carpeta_de(quien["nombre"]) + ".zip",
            "zip": agente_windows.paquete(quien["nombre"], quien["llave"], url_hub, origen)}


# ── con varios Windows, cuál hace qué (decisión 548) ──────────────────────────
# Tres elecciones, y ninguna hecha de fábrica: desde cuál se graba, cuál abre
# las pantallas y cuáles graban solos. El de este equipo ya lo hacía todo y
# sigue igual mientras no se toque nada.

#: Desde aquí el agente manda la pantalla que graba cuando se le pide. Sin
#: ella, una grabación que empezó sola en otra máquina no sabría cuándo parar.
AGENTE_FOTO = (0, 6, 0)


def _existe(de: str) -> bool:
    return de == ESTE or any(a["id"] == de for a in agente_windows.lista())


def nombre_de(de: str) -> str:
    return next((a["nombre"] for a in agente_windows.lista() if a["id"] == de), "")


def elegido(que: str) -> str | None:
    """El agente elegido para `graba` o `abre`, o None si no se eligió."""
    de = ajuste(que)
    return de if isinstance(de, str) and _existe(de) else None


def elegir(que: str, de: str) -> None:
    """`de` vacío: que se decida como siempre."""
    if que not in ("graba", "abre") or (de and not _existe(de)):
        raise ValueError("ese Windows no existe")
    ajustar(**{que: de or None})


def donde_grabar() -> str:
    """Desde qué Windows se graba si no se dice otro: el elegido y, sin elegir,
    el de este equipo mientras llame; si no, de los que llaman, el que está en
    una llamada. Si no llama ninguno, el último que lo hizo."""
    from .secretario import disparadores
    if (de := elegido("graba")):
        return de
    otros = [(a["id"], agente(a["id"])) for a in agente_windows.lista()]
    if not otros or agente()["vivo"]:
        return ESTE
    if (vivos := [(i, l) for i, l in otros if l["vivo"]]):
        return next((i for i, l in vivos if disparadores.apps_sonando(l)), vivos[0][0])
    todos = [(ESTE, agente()), *otros] if hay_llave() else otros
    return min(todos, key=lambda x: x[1]["hace"] if x[1]["hace"] is not None else float("inf"))[0]


def graba_sola(de: str) -> bool:
    """Si la persona encendió que este otro Windows empiece a grabar al entrar
    en una llamada, y su agente sigue sabiendo mandar lo que hace falta."""
    solas = ajuste("solas")
    return (de != ESTE and isinstance(solas, list) and de in solas and _existe(de)
            and (_tupla(agente(de).get("agente")) or ()) >= AGENTE_FOTO)


def poner_sola(de: str, si: bool) -> None:
    if de == ESTE or not _existe(de):
        raise ValueError("ese Windows no existe")
    if si and (_tupla(agente(de).get("agente")) or ()) < AGENTE_FOTO:
        raise ValueError("el agente de ese Windows es anterior a la 0.6.0: empezaría, pero no sabría cuándo parar. "
                         "Descárgalo otra vez e instálalo")
    solas = [x for x in ajuste("solas") or [] if x != de]
    ajustar(solas=[*solas, de] if si else solas or None)


def quien_abre() -> str:
    return elegido("abre") or ESTE


def agente_que_abre() -> dict:
    """El latido del agente que abre las pantallas: el que hay que mirar antes
    de `pedir_abrir`."""
    de = quien_abre()
    return agente() if de == ESTE else agente(de)


def _hay_disco_de_windows() -> bool:
    return any(p.is_dir() for p in Path("/mnt").glob("[a-z]"))


def _hay_windows_aqui() -> bool:
    return bool(os.environ.get("REUNIONES_AGENTE") or carpeta_windows() or carpeta_agente().is_dir()
                or _hay_disco_de_windows())


def en_otra_maquina() -> bool:
    """Si el Windows de las llamadas no es el de este hub: aquí no se ve ninguno,
    o el agente de este equipo nunca se conectó y ya se dio de alta otro. Una
    llave sola no basta: en un servidor se pudo generar buscando cómo hacerlo."""
    if not _hay_windows_aqui():
        return True
    if hay_llave() and agente()["hace"] is not None:
        return False
    return bool(agente_windows.lista())


def preparacion() -> dict:
    """Los pasos para tener Reuniones funcionando, de WSL a Windows."""
    from . import componentes
    destino = carpeta_agente()
    fuera = en_otra_maquina()
    if fuera:
        otros = agente_windows.lista()
        de_windows = [
            componentes.paso("bajar", "El agente para tu Windows", bool(otros),
                             "Ponle un nombre y descárgalo: lleva la dirección de este hub y su llave."),
            componentes.paso("instalado", "El agente está instalado en ese Windows",
                             any(agente(a["id"])["hace"] is not None for a in otros),
                             "En unos segundos, esta pantalla lo ve llamar."),
        ]
    else:
        # Que haya llamado ALGUNA vez, no que esté vivo ahora: con Windows apagado
        # el agente no late, y eso no es que falte instalarlo. Lo dice su tarjeta.
        # Un agente que llama con una llave que no vale también está instalado: lo
        # que le falta es la llave, y eso es otro paso.
        llamo = agente()["hace"] is not None or rechazo_reciente() is not None
        de_windows = [
            componentes.paso("carpeta", "Dónde va el agente en Windows",
                             bool(carpeta_windows()) or destino.is_dir(),
                             "Una carpeta de Windows para el agente; las grabaciones irán a la de al lado."),
            componentes.paso("agente", "El agente está en esa carpeta", (destino / "agente.py").exists(),
                             "«Copiar el agente» lo deja ahí, con el puerto de este hub."),
            componentes.paso("instalado", "El agente está instalado en Windows", llamo,
                             "Doble clic en instalar.cmd dentro de esa carpeta. Necesita uv para Windows."),
            componentes.paso("llave", "Tiene su llave", hay_llave(), "«Generar la llave», aquí abajo."),
        ]
    pasos = componentes.pasos_reuniones_wsl() + de_windows
    return {"pasos": pasos, "listo": componentes.listo(pasos), "en_otra_maquina": fuera,
            # Quien puso antes el portátil también puede querer el de aquí.
            "tambien_aqui": fuera and _hay_windows_aqui(),
            "windows": carpeta_windows() or (POR_OMISION_WINDOWS if destino.is_dir() else SUGERIDA_WINDOWS),
            "carpeta": str(destino)}


# ───────────────────────────── la llave ─────────────────────────────
#
# 🔴 Sólo el agente habla por `/api/reuniones/*`, y lo demuestra con una llave
# (decisión 280). La puerta de dispositivos decide por el `Host`, y un aparato
# de la red privada que forje `Host: localhost` la pasa: con estos endpoints
# podría ordenar procesar (lo que manda la transcripción a Claude) o colar
# miniaturas. La llave se exige venga de donde venga, también desde casa.
#
# Aquí se guarda el HASH, nunca la llave —igual que los testigos de `acceso`—:
# quien lea la carpeta de datos del hub no puede hacerse pasar por el agente, y
# la base no la ve (regla dura 5). La llave en claro vive sólo junto al agente.

CABECERA = "X-Reuniones-Token"


def _hash_llave() -> Path:
    return carpeta() / "agente.llave.sha256"


def hay_llave() -> bool:
    return _hash_llave().is_file()


def llave_valida(valor: str | None) -> bool:
    if not valor:
        return False
    try:
        guardado = _hash_llave().read_text(encoding="utf-8").strip()
    except OSError:
        return False
    return hmac.compare_digest(hashlib.sha256(valor.strip().encode()).hexdigest(), guardado)


def quien_llama(valor: str | None) -> str | None:
    """De qué agente es esta llave: `ESTE`, el id de uno de otra máquina, o None."""
    if llave_valida(valor):
        return ESTE
    otro = agente_windows.reconocer(valor)
    return otro["id"] if otro else None


def quitar_agente(id_: str) -> bool:
    """Su llave deja de valer ya, y se olvida lo que contó y su orden: si estaba
    grabando, no puede dejar ocupada la única grabación. Las reuniones que ya
    llegaron se quedan."""
    import shutil
    quitado = agente_windows.revocar(id_)
    if quitado:
        from . import reuniones_subida
        if not ajustes_rotos():
            ajustar(solas=[x for x in ajuste("solas") or [] if x != id_] or None,
                    **{k: None for k in ("graba", "abre") if ajuste(k) == id_})
        shutil.rmtree(_casa(id_), ignore_errors=True)
        reuniones_subida.olvidar(id_)
    return quitado


def otros_agentes() -> list[dict]:
    """Los de otras máquinas, para la pantalla: quién es, si llama, con qué
    versión y cómo lleva lo que tiene que subir."""
    out = []
    for a in agente_windows.lista():
        l, o = agente(a["id"]), orden(a["id"])
        out.append({**a, "a_medias": not l["vivo"] and bool(
                        o.get("grabar") or (o.get("relevada") and (l.get("t") or 0) < o["hasta"])),
                    "con_orden": bool(o.get("grabar")), "sola": graba_sola(a["id"]), "vivo": l["vivo"], "hace": l["hace"], "equipo": l.get("equipo") or "",
                    "subida": l.get("subida") or {}, "version": version_agente(l, a["id"])})
    return out


def encargadas(de: str) -> list[str]:
    """Los ids de las grabaciones que el hub le pidió a un agente de otra
    máquina: los únicos que puede subir."""
    ids = leer(_casa(de) / "encargadas.json")
    return ids if isinstance(ids, list) else []


def _encargar(id_: str, de: str) -> None:
    _casa(de).mkdir(parents=True, exist_ok=True)
    escribir(_casa(de) / "encargadas.json", [*encargadas(de), id_][-500:])


def llave_rechazada() -> None:
    """El agente llamó con una llave que no vale: la pantalla lo cuenta en vez
    de decir sólo «desconectado», que manda a buscar el fallo en otro sitio."""
    escribir(carpeta() / "rechazo.json", {"t": time.time()})


def rechazo_reciente() -> float | None:
    r = leer(carpeta() / "rechazo.json") or {}
    hace = time.time() - float(r.get("t") or 0)
    return round(hace) if r and hace < 60 else None


def conectar_agente() -> dict:
    """Saca una llave nueva —la anterior deja de valer— y la deja donde la lee
    el agente, si su carpeta se ve desde aquí.

    Escribir en la carpeta del agente es una excepción a «el hub no escribe en
    proyectos ajenos», acotada a un archivo (`token`) de una instalación, no de
    un repo, y es lo que permite configurarlo desde la pantalla sin copiar nada
    a mano (decisión 280). Si la carpeta no está, la llave se enseña una vez y
    se copia a mano: no se guarda en claro en ningún sitio del hub."""
    llave = secrets.token_urlsafe(32)
    destino = carpeta_agente()
    escrito = None
    if destino.is_dir():
        f = destino / "token"
        f.write_text(llave + "\n", encoding="utf-8")
        try:
            f.chmod(0o600)
        except OSError:
            pass                                    # en /mnt/d los permisos son de Windows
        escrito = str(f)
    h = _hash_llave()
    tmp = h.with_suffix(".tmp")
    tmp.write_text(hashlib.sha256(llave.encode()).hexdigest() + "\n", encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(h)
    (carpeta() / "rechazo.json").unlink(missing_ok=True)
    return {"llave": llave, "escrita_en": escrito, "carpeta": str(destino)}


_MEDIO_CARACTER = re.compile(r"\\u[dD][89a-fA-F]")


def entender(crudo: str | bytes):
    """Un JSON que escribió un programa de Windows, o `ValueError`.

    Dos rarezas que `json` deja pasar y luego revientan donde no toca: medio
    carácter (`"\\ud83d"`: Windows lo admite en un nombre de archivo o de
    aparato), que se lee y ya no se puede guardar ni enseñar, y sale como «?»;
    y miles de corchetes, que agotan la recursión en vez de ser un error suyo."""
    try:
        texto = crudo.decode("utf-8") if isinstance(crudo, bytes) else crudo
        datos = json.loads(texto)
        if _MEDIO_CARACTER.search(texto):
            datos = json.loads(json.dumps(datos, ensure_ascii=False).encode("utf-8", "replace"))
        return datos
    except RecursionError:
        raise ValueError("demasiado anidado") from None


def leer(ruta: Path):
    try:
        return entender(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def escribir(ruta: Path, datos) -> None:
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    tmp.replace(ruta)


# ───────────────────────────── el agente ─────────────────────────────


def orden(de: str = ESTE) -> dict:
    """La orden de ese agente. Cada uno la suya: con una sola, dos Windows
    recibían la misma y grababan los dos (545)."""
    return leer(_casa(de) / "orden.json") or {"grabar": False}


def _numero(v, tope: float = 1e12):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= tope else 0


def _de_fuera(datos: dict) -> dict:
    """Lo que cuenta un agente de otra máquina, con la forma que espera la
    pantalla y nada más: su llave demuestra quién es, no que diga cosas con
    sentido, y un tipo raro tumbaría `/reuniones` entera."""
    def texto(v, tope=120):
        return str(v)[:tope] if isinstance(v, (str, int, float)) else ""

    def cosas(clave, hacer):
        v = datos.get(clave)
        return [hacer(x) for x in v[:40] if isinstance(x, dict)] if isinstance(v, list) else None
    g = datos.get("grabando")
    return {
        "agente": texto(datos.get("agente"), 32), "equipo": texto(datos.get("equipo")),
        "monitores": cosas("monitores", lambda m: {k: int(_numero(m.get(k), 100_000)) for k in ("n", "ancho", "alto")}),
        "microfonos": cosas("microfonos", lambda m: {"n": int(_numero(m.get("n"), 100_000)),
                                                     "nombre": texto(m.get("nombre"))}),
        "apps": cosas("apps", lambda a: {"nombre": texto(a.get("nombre")), "pid": int(_numero(a.get("pid"))),
                                         "activa": bool(a.get("activa"))}),
        "grabando": {"id": texto(g.get("id"), 20), "segundos": int(_numero(g.get("segundos"))),
                     "fotos": int(_numero(g.get("fotos"))), "monitor": int(_numero(g.get("monitor"), 100)),
                     "monitor_origen": texto(g.get("monitor_origen"), 20),
                     "errores": [texto(e, 300) for e in g["errores"][:3]] if isinstance(g.get("errores"), list) else []}
        if isinstance(g, dict) else None,
        "subida": _subida(datos.get("subida")),
    }


def _subida(s) -> dict | None:
    """Cómo lleva las subidas un agente de otra máquina, dicho por él."""
    if not isinstance(s, dict):
        return None
    texto = lambda k, tope: str(s[k])[:tope] if isinstance(s.get(k), str) else ""  # noqa: E731
    return {"id": texto("id", 20), "error": texto("error", 300), "carpeta": texto("carpeta", 300),
            **{k: int(_numero(s.get(k))) for k in ("hechos", "total", "pendientes", "rechazadas", "guardadas",
                                                   "ocupa")}}


def latido(datos: dict, de: str = ESTE) -> dict:
    """Lo que manda un agente cada segundo. Devuelve su orden vigente.

    Cuando el de este equipo avisa de que terminó una grabación, se lanza su
    procesado: es el único momento en que se sabe que los archivos están
    cerrados. Al de otra máquina se le hace caso en menos cosas: sus archivos
    aún no están aquí, y sólo se le dice qué abrir si es el elegido (548)."""
    propio = de == ESTE
    _casa(de).mkdir(parents=True, exist_ok=True)
    if propio and datos.get("terminada"):
        terminada(str(datos["terminada"]))
    if propio:
        _mirar_la_cola()
    if datos.get("abiertas"):
        _confirmar_abiertas(datos["abiertas"], de)
    if not propio:
        _barrer_foto(de)
        if datos.get("foto"):
            _guardar_foto(datos["foto"], de)
    datos = datos if propio else _de_fuera(datos)
    datos = {k: datos.get(k) for k in ("agente", "equipo", "grabando", "monitores", "microfonos", "apps",
                                      *(() if propio else ("subida",)))}
    previo = leer(_casa(de) / "latido.json") or {}
    for k in ("monitores", "microfonos", "apps"):       # el inventario no llega en cada latido
        if datos.get(k) is None:
            datos[k] = previo.get(k)
    datos["t"] = time.time()
    escribir(_casa(de) / "latido.json", datos)
    g = datos.get("grabando") if isinstance(datos.get("grabando"), dict) else {}
    if g.get("monitor_origen") == "ventana" and isinstance(g.get("monitor"), int):
        _recordar_monitor(g["monitor"], de)
    r = {"orden": orden(de), "miniaturas": _consumir("pedir-miniaturas", de), "abrir": _por_abrir(de)}
    # `subir` lo dice el hub y no lo decide el agente: el mismo programa, contra
    # un hub que lee su carpeta o uno de antes, se queda la grabación en local.
    return r if propio else {**r, "subir": True, "foto": _toca_foto(de)}


# ── la pantalla que graba otro Windows (decisión 548) ─────────────────────────
# La parada sola lee la última captura para saber si la reunión sigue ahí. Las
# de otra máquina no llegan hasta el final, así que se le pide ésa, y sólo
# cuando se va a mirar.

ESPERA_FOTO_S = 8
#: Más que lo que puede tardar el OCR en leerla (120 s).
FOTO_CADUCA_S = 180
TOPE_FOTO = 700_000


def pedir_foto(de: str) -> Path | None:
    """Lo último que está capturando ese agente, o None si no llega a tiempo.
    Quien la pide la borra al acabar: es una captura de una reunión."""
    foto, pedida = _casa(de) / "ultima-foto.jpg", _casa(de) / "pedir-foto"
    foto.unlink(missing_ok=True)
    try:
        pedida.touch()
    except OSError:                        # lo quitaron mientras tanto
        return None
    fin = time.monotonic() + ESPERA_FOTO_S
    while time.monotonic() < fin:
        if foto.exists():
            return foto
        time.sleep(0.2)
    for f in (pedida, _casa(de) / "foto-pedida"):    # la que llegue tarde no se guarda
        f.unlink(missing_ok=True)
    return None


def _barrer_foto(de: str) -> None:
    """La que nadie borró: quien la leía murió a medias, o llegó cuando ya no
    se esperaba. No es de aquí y no tiene por qué quedarse."""
    for nombre in ("ultima-foto.jpg", "ultima-foto.tmp"):
        f = _casa(de) / nombre
        with contextlib.suppress(OSError):
            if time.time() - f.stat().st_mtime > FOTO_CADUCA_S:
                f.unlink()


def _toca_foto(de: str) -> bool:
    if not _consumir("pedir-foto", de):
        return False
    (_casa(de) / "foto-pedida").touch()
    return True


def _guardar_foto(foto, de: str) -> None:
    """Sólo la que se pidió, de lo que ese agente está grabando, y si es una."""
    if not _consumir("foto-pedida", de) or not isinstance(foto, dict) or foto.get("id") != orden(de).get("id"):
        return
    try:
        jpg = base64.b64decode(foto.get("jpg") or "", validate=True)
    except (TypeError, ValueError):
        return
    if jpg.startswith(b"\xff\xd8") and len(jpg) <= TOPE_FOTO:
        tmp = _casa(de) / "ultima-foto.tmp"
        tmp.write_bytes(jpg)
        tmp.replace(tmp.with_suffix(".jpg"))


# ── abrir una pantalla del hub en la PC (decisión 313) ────────────────────────
# El agente ya llama cada segundo y vive en la sesión de Windows: él la abre en
# su navegador. (La 313 decía que WSL no podía lanzar programas de Windows; el
# 7-nov se midió que sí, y leer la PC va directo, decisión 386; lo que cambia
# algo en ella sigue por aquí.) Sólo
# rutas del propio hub —«/trabajo?slot=3»—, nunca una URL de fuera: el agente
# las pega a SU dirección del hub, así que aunque alguien escribiera aquí, no
# podría mandarlo a otra web.
RUTA_DEL_HUB = re.compile(r"^/(?!/)[\w\-./?=&%#:+~@!,;]*$")


# Desde la 0.4.0 del agente (decisión 505, enmienda la 313) abre además una
# página http(s) y un archivo o carpeta de los lugares de la PC (C-0573).
# 🔴 Se valida aquí y otra vez en el agente: `os.startfile` sobre un archivo
# es EJECUTARLO, así que sólo extensiones de ver. La misma lista que
# `EXTENSIONES_DE_VER` del agente (lo compara un test). Fuera: ejecutables,
# guiones, accesos directos, instaladores, Office con macros y el viejo (que
# también las lleva), HTML y todo lo que no esté.
TIPOS_ABRIR = ("hub", "web", "archivo")
EXTENSIONES_DE_VER = frozenset({
    ".pdf", ".txt", ".md", ".csv", ".log",
    ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".heic",
    ".mp3", ".wav", ".m4a", ".ogg", ".flac",
    ".mp4", ".mkv", ".mov", ".avi", ".webm",
})
#: La versión del agente que sabe abrir web y archivos: a una anterior el
#: pedido le llega y lo rechaza sin decir por qué.
AGENTE_ABRE_MAS = (0, 4, 0)


def abre_mas(latido: dict | None = None) -> bool:
    corre = _tupla((latido if latido is not None else agente()).get("agente") or "")
    return corre is not None and corre >= AGENTE_ABRE_MAS


def url_valida(url: str) -> bool:
    """Sólo `http`/`https` con su sitio, sin `usuario@`, espacios, `\\` ni
    caracteres de control. Lo demás (`ms-settings:`, `file:`, `search-ms:`…)
    lo abriría Windows con el programa que tenga asociado."""
    from urllib.parse import urlsplit
    import unicodedata
    # Ni espacios, ni de control, ni invisibles (U+202E, de ancho cero): la
    # dirección que se aprueba tiene que decir lo que parece.
    if not url or len(url) > 2000 or any(unicodedata.category(c)[0] in "CZ" for c in url):
        return False
    try:
        u = urlsplit(url)
    except ValueError:
        return False
    # El sitio, en ASCII (un nombre internacional, en punycode): uno con
    # letras de otro alfabeto puede imitar a otro.
    return (u.scheme in ("http", "https") and bool(u.hostname) and u.netloc.isascii() and "@" not in u.netloc
            and "\\" not in url)


_RUTA_WINDOWS = re.compile(r"[A-Za-z]:\\[^:/\x00-\x1f]*")


def archivo_valido(ruta: str) -> bool:
    """Una ruta absoluta de un disco de Windows, sin flujos ni `..`, que acaba
    en `\\` (una carpeta) o en una extensión de ver."""
    if not ruta or len(ruta) > 1000 or not _RUTA_WINDOWS.fullmatch(ruta) or "\\..\\" in ruta + "\\":
        return False
    if ruta.endswith("\\"):
        return True
    nombre = ruta.rsplit("\\", 1)[-1]
    return "." in nombre and "." + nombre.rsplit(".", 1)[-1].lower() in EXTENSIONES_DE_VER


def a_windows(ruta: Path, carpeta_: bool = False) -> str:
    """`/mnt/c/Users/x` → `C:\\Users\\x` (con `\\` al final si es carpeta).
    `ValueError` si no está en un disco de Windows."""
    m = re.fullmatch(r"/mnt/([a-zA-Z])(/.*)?", str(ruta).rstrip("/"))
    if not m:
        raise ValueError("eso no está en un disco de Windows: el agente sólo abre lo de la PC")
    w = f"{m.group(1).upper()}:" + (m.group(2) or "").replace("/", "\\")
    w = w if len(w) > 2 else w + "\\"
    return w.rstrip("\\") + "\\" if carpeta_ else w


def pedir_abrir(destino: str, tipo: str = "hub") -> str:
    """Encola algo para que el agente lo abra en la PC. Devuelve su id.
    `tipo`: «hub» (una pantalla del hub, la de siempre), «web» (una página
    http o https) o «archivo» (una ruta de Windows, de `a_windows`).

    Lo abre el Windows elegido (`quien_abre`). Un archivo, sólo el de este
    equipo: la ruta es de su disco, y en otro sería otra cosa o nada."""
    de = quien_abre()
    if tipo == "archivo" and de != ESTE:
        raise ValueError(f"las pantallas se abren en «{nombre_de(de)}», y ese archivo está en este equipo")
    if tipo not in TIPOS_ABRIR:
        raise ValueError(f"no sé abrir «{tipo}»: sólo {', '.join(TIPOS_ABRIR)}")
    if tipo == "hub" and (not RUTA_DEL_HUB.match(destino or "") or "\\" in destino):
        raise ValueError(f"sólo se abren pantallas del hub («/trabajo», «/reuniones/…»), no «{destino}»")
    if tipo == "web" and not url_valida(destino):
        raise ValueError("sólo se abren páginas http o https, sin usuario ni espacios")
    if tipo == "archivo" and not archivo_valido(destino):
        raise ValueError("sólo se abren carpetas y archivos de ver (pdf, texto, Office sin macros, imágenes, "
                         "audio, vídeo) de un disco de la PC")
    import uuid
    pedidos = leer(_casa(de) / "abrir.json") or []
    pid = uuid.uuid4().hex[:12]
    pedidos.append({"id": pid, "ruta": destino, "tipo": tipo, "t": time.time()})
    _casa(de).mkdir(parents=True, exist_ok=True)
    escribir(_casa(de) / "abrir.json", pedidos[-10:])
    return pid


def _por_abrir(de: str = ESTE) -> list[dict]:
    """Lo pendiente, una vez: lo que lleva más de un minuto ya no es lo que se pidió."""
    f = _casa(de) / "abrir.json"
    pedidos = leer(f) or []
    if not pedidos:
        return []
    f.unlink(missing_ok=True)
    return [{"id": p["id"], "ruta": p["ruta"], "tipo": p.get("tipo") or "hub"} for p in pedidos
            if time.time() - p.get("t", 0) < 60]


def _confirmar_abiertas(ids, de: str = ESTE) -> None:
    hechas = leer(_casa(de) / "abiertas.json") or []
    nuevas = [i for i in ids if isinstance(i, str) and re.fullmatch(r"[0-9a-f]{12}", i)] if isinstance(ids, list) else []
    escribir(_casa(de) / "abiertas.json", [*hechas, *nuevas][-50:])


def abierta(pid: str) -> bool:
    return pid in (leer(_casa(quien_abre()) / "abiertas.json") or [])


def terminada(id_: str) -> None:
    """El agente de este equipo cerró una grabación: se pone en la cola y, si no
    hay otra procesándose, sale ya."""
    # Una `-kvm` la cierra el puente, nunca un agente de Windows.
    if ID.match(id_ or "") and not id_.endswith(SUFIJO_PUENTE) and not _lanzada_ya_terminada(id_):
        (_esperan(crear=True) / id_).touch()
        procesar_pendientes()


def _lanzada_ya_terminada(id_: str) -> bool:
    """Si su procesado se lanzó con la grabación ya cerrada: es el mismo aviso
    otra vez, de un agente al que no le llegó la respuesta del primero."""
    h = leer(_lanzados() / f"{id_}-procesar.json")
    try:
        fin = (leer(carpeta_de(id_) / "meta.json") or {}).get("fin")
    except ValueError:
        return False
    return bool(h and fin) and h.get("desde", 0) >= fin - 5


def _esperan(crear: bool = False) -> Path:
    """Las de este equipo que esperan turno: un archivo vacío con su id. Aquí y
    no en su carpeta, que es del proyecto reuniones (regla 16)."""
    d = carpeta() / "esperan"
    if crear:
        d.mkdir(exist_ok=True)
    return d


#: Cada cuánto mira el latido si la que espera ya puede salir. El muestreo
#: también lo hace, pero cada diez minutos.
MIRAR_COLA_S = 15
_mirada = 0.0


def _mirar_la_cola() -> None:
    """En otro hilo: puede leer el disco de Windows, y el latido es cada segundo."""
    global _mirada
    d = _esperan()
    if time.monotonic() - _mirada < MIRAR_COLA_S or not d.is_dir() or not any(d.iterdir()):
        return
    _mirada = time.monotonic()
    threading.Thread(target=procesar_pendientes, daemon=True).start()


def _consumir(nombre: str, de: str = ESTE) -> bool:
    f = _casa(de) / nombre
    if f.exists():
        f.unlink(missing_ok=True)
        return True
    return False


def agente(de: str = ESTE) -> dict:
    """Lo último que contó un agente. Sin decir cuál, el de este equipo: es el
    que abre cosas en la PC y el que miran los disparadores (545)."""
    l = leer(_casa(de) / "latido.json") or {}
    l["vivo"] = bool(l.get("t")) and time.time() - l["t"] < VIVO_S
    l["hace"] = int(time.time() - l["t"]) if l.get("t") else None
    return l


# ── si el agente de Windows está al día (C-0379) ──────────────────────────────
# Tras actualizar el hub no había forma de saber si tocaba «Copiar el agente».
# Hay tres versiones: la que dice el agente en cada latido (la que CORRE), la
# que trae el componente y la que quedó copiada en su carpeta de Windows. Se
# leen del texto de `agente.py`, sin importarlo: es código de Windows.
_VERSION = re.compile(r"""^VERSION\s*=\s*["']([^"'\n]{1,32})["']""", re.M)


def _version_en(archivo: Path) -> str | None:
    try:
        m = _VERSION.search(archivo.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None
    return m.group(1) if m else None


def _tupla(version: str | None) -> tuple[int, ...] | None:
    try:
        return tuple(int(p) for p in str(version).split("."))
    except ValueError:
        return None


def version_agente(latido: dict | None = None, de: str = ESTE) -> dict:
    """`estado`: «al-dia», «vieja» (hay una más nueva sin copiar), «copiada»
    (copiada, pero el que llama sigue con la de antes) o None.

    🔴 None cuando no se puede comparar (regla dura 13): un agente que no dice
    su versión, un componente que no se encuentra o un agente MÁS nuevo que el
    del hub —quien desarrolla el agente—, al que «Copiar» bajaría de versión.

    De uno de otra máquina no se ve su carpeta: nunca «copiada»."""
    corre = (latido if latido is not None else agente(de)).get("agente") or None
    hay = _version_en(proyecto() / "agente" / "agente.py")
    copiada = _version_en(carpeta_agente() / "agente.py") if de == ESTE else None
    a, b = _tupla(corre), _tupla(hay)
    estado = None
    if a is not None and b is not None:
        if a == b:
            estado = "al-dia"
        elif a < b:
            estado = "copiada" if _tupla(copiada) == b else "vieja"
    return {"estado": estado, "corre": corre, "hay": hay, "copiada": copiada}


# Desde la 0.3.0 el agente graba el monitor donde está la ventana de la app
# (C-0456). La pantalla sólo lo ofrece y sólo lo afirma si el agente que corre
# lo sabe hacer: a uno anterior se le manda la orden y la ignora (regla dura 13).
AGENTE_SIGUE_VENTANA = (0, 3, 0)


def sigue_ventana(latido: dict | None = None) -> bool:
    corre = _tupla((latido if latido is not None else agente()).get("agente") or "")
    return corre is not None and corre >= AGENTE_SIGUE_VENTANA


def _recordar_monitor(n: int, de: str = ESTE) -> None:
    """Dónde vio el agente la ventana de la llamada por última vez."""
    f = _casa(de) / "monitor-visto.json"
    if (leer(f) or {}).get("monitor") != n:
        escribir(f, {"monitor": n, "t": time.time()})


def _reserva(monitores: set[str], de: str = ESTE) -> str:
    """El monitor que se graba si el agente no encuentra la ventana: donde la
    vio la última vez; si no, el de la orden anterior; si no, el 1.

    Lo decide `grabar` y no quien llama (C-0456): copiar la orden anterior en
    cada sitio es lo que dejó semanas grabando una pantalla sin la reunión."""
    for n in ((leer(_casa(de) / "monitor-visto.json") or {}).get("monitor"), orden(de).get("monitor")):
        if n is not None and str(n) in monitores:
            return str(n)
    return min(monitores, key=lambda x: int(x) if x.isdigit() else 99)


def pedir_miniaturas(de: str = ESTE) -> None:
    if not _casa(de).is_dir():
        raise ValueError("ese Windows no existe")
    (_casa(de) / "pedir-miniaturas").touch()


#: Lo que puede pesar una miniatura: 480×270 en JPEG son unas decenas de KB.
TOPE_MINIATURA = 1_000_000


def guardar_miniatura(n: int, cuerpo: bytes, de: str = ESTE) -> None:
    if not 1 <= n <= 9 or len(cuerpo) > TOPE_MINIATURA or not cuerpo.startswith(b"\xff\xd8"):
        raise ValueError("miniatura no válida")
    d = _casa(de) / "miniaturas"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{n}.jpg").write_bytes(cuerpo)


def miniatura(n: int, de: str = ESTE) -> Path | None:
    p = _casa(de) / "miniaturas" / f"{n}.jpg"
    return p if 1 <= n <= 9 and p.exists() else None


class YaSeGraba(ValueError):
    """Hay otra grabación en marcha, y en qué agente (`de`)."""

    def __init__(self, de: str):
        nombre = nombre_de(de)
        super().__init__("ya se está grabando" + (f" en «{nombre}»" if nombre else ""))
        self.de = de


#: Cuánto lleva callado un agente de otra máquina para darlo por ido. Llama cada
#: segundo, pero una respuesta que se pierde ya le cuesta diez: con menos, un
#: hipo del wifi le quitaría una reunión que sigue grabando.
ABANDONO_S = 20


def abandonada(de: str) -> bool:
    """Si el agente de otra máquina que grababa ha dejado de llamar: se apagó, o
    se quedó sin red. El de este equipo nunca: su orden espera a que vuelva y
    siga en otra toma (C-0583), y la pantalla ofrece pararla."""
    if de == ESTE:
        return False
    hace = agente(de)["hace"]
    return hace is None or hace >= ABANDONO_S


def _con_orden() -> list[str]:
    return [de for de in (ESTE, *(a["id"] for a in agente_windows.lista())) if orden(de).get("grabar")]


def en_curso() -> str | None:
    """Qué agente está grabando, o None. Uno como mucho, sea cual sea la
    máquina: una grabación a la vez (545). Uno que dejó de llamar cuenta sólo
    si no hay otro: así se le puede parar, y no tapa al que sí graba."""
    con_orden = _con_orden()
    return next((de for de in con_orden if not abandonada(de)), con_orden[0] if con_orden else None)


def grabar(monitor: str, app: str, micro: str, titulo: str = "", seguir_app: bool = False,
           de: str = ESTE) -> dict:
    """La orden de grabar, validada contra lo que ese agente dijo que ve: el
    formulario sólo puede elegir entre eso.

    Con `seguir_app` el agente graba el monitor donde esté la ventana de la
    app (C-0456); `monitor` puede ir vacío y entonces se pone la reserva, que
    es lo que graba si no la encuentra.

    `de` es el agente al que va dirigida. Sin decirlo, el de este equipo: ni el
    secretario ni un disparador graban en otra máquina, porque la parada sola
    mira las fotos y ésas no llegan hasta el final (545)."""
    a = agente(de)
    if not a["vivo"]:
        raise ValueError("el agente de Windows no está conectado")
    if de != ESTE and (_tupla(a.get("agente")) or ()) < AGENTE_SUBE:
        raise ValueError("el agente de ese Windows es anterior a la 0.5.0 y no sabe subir lo que graba: actualízalo")
    mons = {str(m["n"]) for m in a.get("monitores") or []}
    apps = {x["nombre"]: x for x in a.get("apps") or []}
    mics = {str(m["n"]) for m in a.get("microfonos") or []}
    with _solo_uno("grabar.lock"):
        otros = _con_orden()
        if (vivo := next((x for x in otros if not abandonada(x)), None)):
            raise YaSeGraba(vivo)
        if seguir_app and not app:
            raise ValueError("para grabar donde esté la ventana, elige la aplicación de la llamada")
        if seguir_app and monitor not in mons and mons:
            monitor = _reserva(mons, de)
        if monitor not in mons:
            raise ValueError("elige un monitor")
        if app and app not in apps:
            raise ValueError("esa aplicación ya no tiene audio abierto; refresca la lista")
        if micro and micro not in mics:
            raise ValueError("ese micrófono no existe")
        o = {"grabar": True, "id": time.strftime("%Y%m%d-%H%M%S"), "monitor": int(monitor),
             "app": app or None, "pid": apps[app]["pid"] if app else None, "micro": micro or None,
             "titulo": titulo.strip()[:120], "seguir_app": bool(seguir_app), "desde": time.time()}
        # El que dejó de llamar pierde su orden, y antes de dar la nueva: al
        # volver se le dice que pare, y lo que grabó lo sube igual, que sigue
        # entre sus encargadas. Nunca dos órdenes vivas.
        for x in otros:
            escribir(_casa(x) / "orden.json", {**orden(x), "grabar": False, "hasta": time.time(), "relevada": True})
        if de != ESTE:
            _encargar(o["id"], de)
        escribir(_casa(de) / "orden.json", o)
    return o


def parar() -> dict:
    """Para la que esté en marcha, en la máquina que sea."""
    with _solo_uno("grabar.lock"):
        de = en_curso()
        if not de:
            raise ValueError("no se estaba grabando")
        o = {**orden(de), "grabar": False, "hasta": time.time()}
        escribir(_casa(de) / "orden.json", o)
    return o


# ───────────────────────────── lo grabado ─────────────────────────────


def _lanzar(*args: str, raiz: Path, ids: tuple[str, ...] = (), estado: str | None = None) -> None:
    """Una orden de `reuniones`, en segundo plano y con su salida al log.

    `raiz` es la carpeta de las reuniones de esa orden (`REUNIONES_RAIZ`): la
    del agente o la del puente, según el id (decisión 443). Obligatoria, para
    que nadie lance una del puente contra la carpeta del agente.

    Fuera del cgroup de quien lo lanza (decisión 344) —`hub-web`, o
    `hub-snapshotter` las del puente—: al reiniciar la web, el resumen de una
    reunión murió a medias (C-0148). Y se apunta qué se lanzó y su huella,
    para que un «procesando» cuyo proceso ya no existe no se quede así para
    siempre (`_cortado`). El pid es el de `uv`, no el de Python: mueren juntos.
    `estado` es el archivo de estado que escribe la orden: `voces` y `nombres`
    pasan por `procesar` y escriben su «procesando» (revisor de C-0148).
    """
    from . import procesos, reuniones_proceso, tmux
    if args[0] != "comprimir" and (motivo := reuniones_proceso.impedimento()):
        raise ValueError(motivo)
    with open(carpeta() / "procesado.log", "a") as log:
        proceso = procesos.desasir(["uv", "run", "--quiet", "--project", str(proyecto()), "reuniones", *args],
                                   cwd=proyecto(), salida=log,
                                   env={**os.environ, "PATH": tmux.path_de_usuario(), "REUNIONES_RAIZ": str(raiz),
                                        **reuniones_proceso.entorno()})
    huella = procesos.huella(proceso.pid)
    if huella:
        for id_ in ids:
            escribir(_lanzados(crear=True) / f"{id_}-{estado or args[0]}.json", {**huella, "desde": time.time()})


# Lo lanzado por el hub, en su carpeta y no en la de la grabación: ésa la
# escribe el proyecto reuniones, y el hub no escribe en lo de otro (regla 16).
def _lanzados(crear: bool = False) -> Path:
    d = carpeta() / "lanzados"
    if crear:
        d.mkdir(exist_ok=True)
    return d


# Cuánto puede tardar `uv run` en arrancar y que `reuniones procesar` escriba
# su «procesando». Un inicio más tardío que esto no es de este lanzamiento:
# lo empezó otro (a mano, en una terminal) y no se da por cortado.
_ARRANQUE_S = 300


def _cortado(id_: str, orden: str, desde: float | None, tope: float | None = _ARRANQUE_S) -> bool:
    """Si lo que el hub lanzó para esta reunión ya no corre.

    Sin registro no se sabe —lo lanzó otro— y se deja como esté. `desde` es
    cuándo empezó lo que dice estar en marcha: el registro tiene que ser de
    ese mismo arranque, y no puede ser anterior a él. `tope=None` quita el
    límite por arriba: una compresión de varias marca cada reunión al llegar
    a ella, quizá mucho después de lanzarse.
    """
    from . import procesos
    h = _registro(id_, orden, desde, tope)
    return h is not None and not procesos.vivo(h)


def _registro(id_: str, orden: str, desde: float | None, tope: float | None = _ARRANQUE_S) -> dict | None:
    """Lo que el hub apuntó al lanzar ESE arranque, o None si no fue él."""
    h = leer(_lanzados() / f"{id_}-{orden}.json")
    if not h or desde is None:
        return None
    inicio = h.get("desde", 0)
    return None if desde < inicio - 5 or (tope is not None and desde > inicio + tope) else h


#: Lo que no deja comprimir: el proyecto reuniones lee «procesando» en ambos.
SIN_TERMINAR = ("procesando", "se cortó")


def _puede_tardar(meta: dict) -> float:
    """Lo que puede llevar procesar una reunión, en segundos, muy por lo alto:
    una hora y diez veces lo que dura. Son dos pistas, Whisper `large-v3` por
    CPU va a veces más despacio que el audio, y después se separan las voces.
    Sirve para no esperar para siempre, nunca para matar nada."""
    try:
        dura = float(meta["fin"]) - float(meta["inicio"])
    except (KeyError, TypeError, ValueError):
        dura = 3600.0
    return 3600 + 10 * max(0.0, dura)


def _procesos_de(id_: str, p: dict) -> list[dict]:
    """Las huellas de lo que la está procesando: la que apunta el propio
    procesado (`proceso`) y la de quien lo lanzó, si fue el hub."""
    propia = p.get("proceso")
    return [h for h in (propia if isinstance(propia, dict) else None,
                        _registro(id_, "procesar", p.get("inicio"))) if h]


def _estado_procesado(d: Path, p: dict) -> str | None:
    """Lo que dice `procesado.json`, salvo un «procesando» que ya no lo es: su
    proceso murió o, sin saber cuál era (lo lanzó a mano un componente de
    antes), lleva sin dar señales más de lo que puede tardar."""
    from . import procesos
    if p.get("estado") != "procesando":
        return p.get("estado")
    if (suyos := _procesos_de(d.name, p)):
        # El primero manda: el pid del hub es el de `uv`, que sólo lo envuelve.
        return "procesando" if procesos.vivo(suyos[0]) else "se cortó"
    try:
        senal = (d / "procesado.json").stat().st_mtime
    except OSError:
        return "procesando"
    return "se cortó" if time.time() - senal > _puede_tardar(leer(d / "meta.json") or {}) else "procesando"


def _tarda(d: Path, p: dict) -> bool:
    """Sigue en marcha y lleva más de lo que puede tardar: seguramente colgada.
    No se mata, que no hay forma segura de saberlo: deja pasar a las demás y se
    dice en la pantalla, con un botón (`detener_procesado`)."""
    inicio = p.get("inicio")
    return (isinstance(inicio, (int, float)) and _estado_procesado(d, p) == "procesando"
            and time.time() - inicio > _puede_tardar(leer(d / "meta.json") or {}))


def detener_procesado(id_: str) -> bool:
    """El botón de una que se quedó colgada: pide que termine lo que la está
    procesando, y nada más. Queda «se cortó», con su «Reintentar»."""
    from . import procesos
    p = leer(carpeta_de(id_) / "procesado.json") or {}
    vivos = [h for h in _procesos_de(id_, p) if procesos.vivo(h)] if p.get("estado") == "procesando" else []
    if not vivos:
        raise ValueError("ya no se está procesando, o no se sabe con qué proceso")
    return procesos.terminar(vivos)


def procesando() -> list[str]:
    """Las reuniones que se están procesando ahora: las que tienen un modelo
    de Whisper cargado en la GPU (C-0312). El banco de dictado no mide con
    otro a la vez, ni `procesar_pendientes` lanza otra. Un «procesando» cuyo
    proceso ya murió no cuenta («se cortó»); uno que lanzó otro a mano sí,
    porque de ése no se sabe. De todas las carpetas: la GPU es una."""
    return [d.name for d in sorted(_todas(), key=lambda x: x.name)
            if _estado_procesado(d, leer(d / "procesado.json") or {}) == "procesando"]


def _en_su_raiz(r: Path) -> list[Path]:
    """Las carpetas de reunión de una raíz. Cada id vive donde dice su sufijo
    (`carpeta_de`): una `-kvm` en la del agente, o al revés, no se enseña,
    porque luego no se podría abrir."""
    if not r.is_dir():
        return []
    del_puente = r == raiz_puente()
    return [x for x in r.iterdir() if ID.match(x.name) and x.name.endswith(SUFIJO_PUENTE) == del_puente]


def _todas() -> list[Path]:
    return [d for r in raices() for d in _en_su_raiz(r)]


def _procesar_en_marcha() -> bool:
    """Un `procesar` (o `voces`, `nombres`, que pasan por él) que el hub lanzó
    y sigue vivo, aunque aún no haya escrito su «procesando»: `uv run` tarda
    en arrancar, y en ese hueco `procesando()` no lo ve."""
    from . import procesos
    for f in _lanzados().glob("*-procesar.json"):
        h = leer(f)
        if procesos.vivo(h):
            try:
                meta = leer(carpeta_de(f.name.removesuffix("-procesar.json")) / "meta.json") or {}
            except ValueError:
                meta = {}
            if time.time() - h.get("desde", 0) <= _puede_tardar(meta):
                return True
    return False


def _hay_otra() -> bool:
    """Si hay que esperar turno. Una colgada no cuenta: ver `_tarda`."""
    if _procesar_en_marcha():           # barato: está en los datos del hub
        return True
    return any(p.get("estado") == "procesando" and _estado_procesado(d, p) == "procesando" and not _tarda(d, p)
               for d in _todas() for p in [leer(d / "procesado.json") or {}])


def _se_procesan_solas() -> list[Path]:
    """Las carpetas cuyas reuniones lanza `procesar_pendientes`. La de lo subido,
    sólo si alguna vez hubo un agente en otra máquina: con `REUNIONES_RAIZ` es
    también la del agente de este equipo, y mirarla entera cuesta."""
    r = [raiz_puente()] if raiz_puente() in raices() else []
    return r + ([raiz_subidas()] if (carpeta() / "agentes").is_dir() else [])


def procesar_pendientes() -> str | None:
    """Lanza el procesado de UNA reunión terminada que espera turno, y devuelve
    su id; si no, None. Primero las de este equipo (`_esperan`), que es quien
    acaba de colgar y va a mirar el resumen; después, de la más antigua a la
    más nueva, las del Puente KVM (443) y las que subió otra máquina (545).

    La llaman el ciclo lento del muestreo —el hub no le pregunta al puente
    (438), mira su carpeta—, `reuniones_subida.cerrar` y el latido del agente
    de este equipo (`terminada`, `_mirar_la_cola`), para no esperar. `fin` en `meta.json` es lo último que se escribe; sin él, se
    está grabando y no se toca. Una por vuelta y nunca con otro procesado en
    marcha: Whisper en la GPU, de uno en uno. Lo lanzado una vez no se relanza
    solo (su `lanzados/<id>-procesar.json`): si falló, lo dice su página y se
    reintenta con el botón.

    Barato a propósito (regla dura 14): listar una carpeta local y leer
    `meta.json`; lo de las demás reuniones, que está en el disco de Windows,
    sólo se mira si hay candidata.

    Con un horario puesto (549), fuera de él no sale ninguna."""
    from . import reuniones_proceso
    for a in agente_windows.lista():         # el que se apagó no late, y lo suyo se barre igual
        _barrer_foto(a["id"])
    # Con un impedimento esperan aquí, sin perderse, hasta que se arregle (550).
    if not reuniones_proceso.toca_ahora() or reuniones_proceso.impedimento():
        return None
    with _solo_uno("procesar.lock", espera=False) as mio:
        if not mio:
            return None
        de_aqui = sorted(f.name for f in _esperan().glob("*") if ID.match(f.name))
        # Generador: lo de las demás no se mira si sale una de este equipo.
        demas = (d.name for d in sorted((d for r in _se_procesan_solas() for d in _en_su_raiz(r)), key=lambda x: x.name)
                 if d.name not in de_aqui and _espera_procesado(d))
        for id_ in itertools.chain(de_aqui, demas):
            if _hay_otra():
                return None
            try:
                lanzar_procesado(id_)
            except ValueError as e:
                (_esperan() / id_).unlink(missing_ok=True)
                if id_ not in de_aqui:
                    raise
                # Su carpeta no se ve desde aquí: queda el botón «Procesar», y no atasca a las demás.
                with open(carpeta() / "procesado.log", "a") as log:
                    log.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {id_}: no se lanza su procesado: {e}\n")
                continue
            # Después de lanzarla, no antes: con el disco lleno salía de la cola sin procesarse.
            (_esperan() / id_).unlink(missing_ok=True)
            return id_
    return None


def _en_cola(d: Path) -> bool:
    """Si va a salir sola en cuanto le toque."""
    return (_esperan() / d.name).exists() or _espera_procesado(d)


def _espera_procesado(d: Path) -> bool:
    """Una del puente o de otra máquina, terminada y que nadie ha procesado ni
    lanzado: la que `procesar_pendientes` lanzará sola en una de sus vueltas."""
    return ((d.name.endswith(SUFIJO_PUENTE) or (d / "recibida.json").exists())
            and not (d / "procesado.json").exists()
            and not (_lanzados() / f"{d.name}-procesar.json").exists()
            and bool((leer(d / "meta.json") or {}).get("fin")))


def _comprimiendo(d: Path) -> bool:
    marca = d / "comprimiendo"
    if not marca.exists():
        return False
    try:
        desde = marca.stat().st_mtime
    except OSError:
        return False
    return not _cortado(d.name, "comprimir", desde, tope=None)


def _libre(id_: str) -> Path:
    """La carpeta de la reunión, si no tiene un procesado a medias."""
    d = carpeta_de(id_)
    estado = _estado_procesado(d, leer(d / "procesado.json") or {})
    if estado == "procesando":
        raise ValueError("se está procesando: espera a que termine")
    if estado == "se cortó":
        raise ValueError("el procesado se cortó a medias: reinténtalo primero")
    return d


def lanzar_procesado(id_: str) -> None:
    """Ya, haya o no otra en marcha: es el botón «Procesar», y lo que usa la
    cola cuando le toca. Deja de esperar turno."""
    d = carpeta_de(id_)
    _lanzar("procesar", id_, raiz=d.parent, ids=(id_,))
    (_esperan() / id_).unlink(missing_ok=True)


def lanzar_voces(id_: str) -> bool:
    """Separar las voces de una ya procesada, y rehacer su resumen con ellas.
    Devuelve si lo rehace: una que no salió de aquí no se manda a Claude por
    separar sus voces (550)."""
    from . import reuniones_proceso
    d = _libre(id_)
    resumen = (reuniones_proceso.resumen() != "no"
               and not reuniones_proceso.saldria_ahora(leer(d / "procesado.json") or {}))
    _lanzar("voces", id_, *(["--resumen"] if resumen else []), raiz=d.parent, ids=(id_,), estado="procesar")
    return resumen


# Lo que se acepta como nombre: corto y de una línea. Va como argumento a un
# proceso (lista, sin shell) y acaba en un .md que lee Claude.
_NOMBRE = re.compile(r"^[\w .'’-]{0,60}$")


def lanzar_nombres(id_: str, nombres: dict[str, str], resumen: bool) -> None:
    """Pone nombre a las voces. Lo guarda `reuniones nombres`, que es quien
    conoce su carpeta: el hub no escribe en lo de otro proyecto."""
    d = _libre(id_)
    pares = []
    for clave, valor in nombres.items():
        valor = " ".join(str(valor).split())
        if not re.match(r"^Persona \d{1,3}$", clave) or not _NOMBRE.match(valor):
            raise ValueError(f"nombre no válido para {clave}: usa letras, espacios o guiones")
        pares.append(f"{clave}={valor}")
    _lanzar("nombres", id_, *pares, *(["--resumen"] if resumen else []), raiz=d.parent, ids=(id_,),
            estado="procesar")


#: Lo que ocupa cada subcarpeta de una reunión terminada (`fotos/`), con la
#: fecha de la carpeta cuando se midió: `{ruta: (st_mtime_ns, bytes)}`.
_SUBCARPETAS: dict[str, tuple[int, int]] = {}


def _tamano(d: Path, terminada: bool = False) -> int:
    """Lo que ocupa la carpeta de una reunión, en bytes (C-0276).

    `/reuniones` tardaba 6,6–7,9 s y casi todo era esto: `rglob` + `is_file` +
    `stat` por archivo sobre el disco de Windows (9p), 6,8 s para 19
    grabaciones y ~1 000 archivos, en cada carga y cada 5 s mientras se graba.
    `os.scandir` no pide dos veces cada archivo (0,94 s medido sobre lo mismo).

    Y las fotos de una reunión terminada no cambian —el agente deja de
    escribirlas al parar—: su subcarpeta se recuerda por su fecha, que cambia
    si se añade o se quita una. Lo de arriba (el audio, que se comprime, y los
    `.json` del procesado) se mide siempre. Mientras se graba, todo entero.
    """
    return _sumar(str(d), recordar=terminada)


def _sumar(ruta: str, recordar: bool = False) -> int:
    total = 0
    try:
        with os.scandir(ruta) as it:
            entradas = list(it)
    except OSError:
        return 0
    for e in entradas:
        # Un archivo que desaparece entre listar y medir (se está comprimiendo)
        # no puede tumbar la pantalla: lo que ya no está no ocupa.
        try:
            if e.is_dir(follow_symlinks=False):
                total += _subcarpeta(e) if recordar else _sumar(e.path)
            elif e.is_file():
                total += e.stat().st_size
        except OSError:
            continue
    return total


def _subcarpeta(e: os.DirEntry) -> int:
    fecha = e.stat(follow_symlinks=False).st_mtime_ns
    visto = _SUBCARPETAS.get(e.path)
    if visto and visto[0] == fecha:
        return visto[1]
    total = _sumar(e.path)
    _SUBCARPETAS[e.path] = (fecha, total)
    return total


def _comprimida(d: Path, meta: dict | None = None) -> bool:
    """Si no queda ningún WAV. Las tomas de más (`reunion-2.wav`: el agente se
    reinició mientras grababa, C-0583) las dice `meta.json`: listar la carpeta
    para averiguarlo costaría un viaje más al disco de Windows por reunión."""
    tomas = (meta or {}).get("tomas")
    n = len(tomas) if isinstance(tomas, list) else 1
    return not any((d / f"{p}{sufijo}.wav").exists() for p in ("reunion", "micro")
                   for sufijo in ("", *(f"-{i}" for i in range(2, min(n, 99) + 1))))


def lanzar_compresion(ids: list[str]) -> None:
    """Comprimir el audio (WAV → Opus) es borrar el original: sólo cuando el
    dueño lo pide, nunca solo. Lo hace `reuniones comprimir`, que comprueba la
    duración antes de borrar nada."""
    carpetas = {}
    for i in ids:
        try:
            carpetas[i] = carpeta_de(i)
        except ValueError:
            continue
    # Una cortada tampoco: su procesado.json sigue diciendo «procesando», y
    # `reuniones comprimir` se negaría. Primero se reintenta.
    if any(_estado_procesado(d, leer(d / "procesado.json") or {}) in SIN_TERMINAR for d in carpetas.values()):
        raise ValueError("se está procesando: comprime cuando termine")
    if any((_esperan() / i).exists() for i in carpetas):
        raise ValueError("espera turno para procesarse: comprime cuando termine")
    if not carpetas:
        raise ValueError("nada que comprimir")
    # Una orden por carpeta: `reuniones comprimir` las busca en su
    # `REUNIONES_RAIZ`, y las del puente viven en otra (decisión 443).
    por_raiz: dict[Path, list[str]] = {}
    for i, d in carpetas.items():
        por_raiz.setdefault(d.parent, []).append(i)
    for r, grupo in por_raiz.items():
        _lanzar("comprimir", *grupo, raiz=r, ids=tuple(grupo))


def sin_comprimir() -> list[str]:
    """Las terminadas que aún tienen WAV y no se están comprimiendo."""
    return [x["id"] for x in lista(500) if x["terminada"] and not x["comprimida"] and not x["comprimiendo"]
            and x["estado"] not in SIN_TERMINAR and not (_esperan() / x["id"]).exists()]


def carpeta_de(id_: str) -> Path:
    """La carpeta de una reunión: la única forma de ir de un id a sus archivos.

    El id dice de quién es (decisión 443): `-kvm`, del Puente KVM, y sólo con
    la herramienta encendida —apagada, sus reuniones no existen para el hub
    (438)—; el resto, del agente de Windows, y si no está ahí, de los de otras
    máquinas (545). También es la puerta de lo que
    el Claude del puente lee de una reunión (`compartida`, 494)."""
    if not ID.match(id_ or ""):
        raise ValueError("reunión no válida")
    if id_.endswith(SUFIJO_PUENTE):
        from . import opcionales
        if not opcionales.encendida("puente-kvm"):
            raise ValueError("esa reunión no existe")
        d = raiz_puente() / id_
    else:
        d = raiz() / id_
        if not d.is_dir():
            d = raiz_subidas() / id_
    if not d.is_dir():
        raise ValueError("esa reunión no existe")
    return d


def lista(n: int = 50, raiz: Path | None = None) -> list[dict]:
    """Las de todas las carpetas juntas, de la más nueva a la más vieja: el id
    empieza por la fecha, y el sufijo del puente va detrás.

    Con `raiz`, sólo las de esa carpeta, y sólo si es una de `raices()`: la
    del puente con la herramienta apagada no da nada (438). Así el puente
    recibe sus últimas `n` aunque las del agente de Windows sean más nuevas
    (494)."""
    from . import reuniones_proceso
    if raiz is None:
        carpetas = _todas()
    else:
        carpetas = _en_su_raiz(raiz) if raiz in raices() else []
    out = []
    for d in sorted(carpetas, key=lambda x: x.name, reverse=True)[:n]:
        meta = leer(d / "meta.json") or {}
        p = leer(d / "procesado.json") or {}
        res = leer(d / "resumen.json") or {}
        dur = int(meta["fin"] - meta["inicio"]) if meta.get("fin") is not None and meta.get("inicio") is not None else None
        out.append({"id": d.name, "titulo": res.get("titulo") or meta.get("titulo") or "",
                    "app": (meta.get("proceso") or {}).get("nombre"), "duracion": dur,
                    "estado": _estado(d, meta, p), "tarda": _tarda(d, p),
                    "en_cola": not p and _en_cola(d),
                    # Con qué se transcribió y si salió: ya está leído (549, 550).
                    "whisper": p.get("whisper"), "reservada": reuniones_proceso.reservada(p),
                    "tareas": len(res.get("tareas") or []), "terminada": bool(meta.get("fin")),
                    "tamano": _tamano(d, terminada=bool(meta.get("fin"))), "comprimida": _comprimida(d, meta),
                    "comprimiendo": _comprimiendo(d),
                    "error_compresion": (leer(d / "comprimido.json") or {}).get("error")})
    return out


def _estado(d: Path, meta: dict, p: dict) -> str:
    """El de la lista y el de la página: lo que diga el procesado, y sin él,
    grabando (sin `fin`) o sin procesar."""
    return _estado_procesado(d, p) or ("grabando" if not meta.get("fin") else "sin procesar")


def detalle(id_: str) -> dict:
    from . import reuniones_proceso
    d = carpeta_de(id_)
    crudo = leer(d / "procesado.json") or {}
    procesado = {**crudo, "estado": _estado_procesado(d, crudo)} if crudo else {}
    meta = leer(d / "meta.json") or {}
    return {"id": id_, "carpeta": str(d), "guia_voces": f"{proyecto()}/README.md",
            "meta": meta, "procesado": procesado, "estado": _estado(d, meta, crudo), "tarda": _tarda(d, crudo),
            "se_procesa_sola": _en_cola(d), "espera_turno": _en_cola(d) and _hay_otra(),
            "espera_hora": reuniones_proceso.espera_hora() if _en_cola(d) else None, "recibida": leer(d / "recibida.json"),
            "tamano": _tamano(d, terminada=bool(meta.get("fin"))), "comprimida": _comprimida(d, meta),
            "comprimiendo": _comprimiendo(d),
            "compresion": leer(d / "comprimido.json"),
            "resumen": leer(d / "resumen.json"), "transcripcion": leer(d / "transcripcion.json") or [],
            "nombres": leer(d / "nombres.json") or {},
            "fotos": sorted(int(f.stem) for f in (d / "fotos").glob("*.jpg") if f.stem.isdigit())
            if (d / "fotos").is_dir() else []}


#: Lo que la persona puede darle al Claude del puente de una reunión suya
#: (decisión 494). Lista cerrada: el audio no está, y nunca se lee aunque
#: alguien lo escriba en `compartida.json`.
PARTES = ("transcripcion", "resumen", "fotos")


def compartida(id_: str) -> frozenset[str]:
    """Qué partes de una reunión del puente compartió la persona con su Claude.

    🔴 `compartida.json` lo escribe sólo el puente, desde su panel y con su
    clic (`POST /api/reuniones/{id}/compartir`, que exige `Origin`); el hub
    nunca lo escribe, y es el único que lo lee para decidir (494). Por eso,
    ante la duda, nada: roto, ausente, de una reunión que no es `-kvm` o con
    la herramienta apagada, vacío; y de lo que diga, sólo lo de `PARTES`."""
    if not (id_ or "").endswith(SUFIJO_PUENTE):
        return frozenset()
    try:
        datos = leer(carpeta_de(id_) / "compartida.json")
    except ValueError:
        return frozenset()
    partes = datos.get("partes") if isinstance(datos, dict) else None
    if not isinstance(partes, list):
        return frozenset()
    return frozenset(p for p in partes if isinstance(p, str) and p in PARTES)


def foto(id_: str, segundo: int) -> Path:
    p = carpeta_de(id_) / "fotos" / f"{int(segundo):06d}.jpg"
    if not p.is_file():
        raise ValueError("esa foto no existe")
    return p
