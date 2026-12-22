"""El vocabulario del dictado: qué palabras dicta el dueño, contadas sin guardar lo que dijo (C-0594, decisión 518).

Whisper falla sobre todo en nombres propios y términos técnicos, y cuáles son
los suyos sólo se ve en lo que dicta. Aquí se cuentan, y lo que se repite se le
propone junto al micrófono: un término que enseñarle al dictado, o una
corrección («Cloude» → «Claude»). **Nada entra en el glosario sin su
«Aceptar»**, salvo que encienda al juez (abajo); no se avisa a nadie y no hay
cifras fuera del menú (regla 3).

- **Contar** (`apuntar`): lo llama `transcribir.dictado` al acabar bien, con el
  texto ya corregido: lo que los pares arreglan no hace falta proponerlo, y lo
  que queda es justo lo que falta por arreglar.
- **Proponer** (`candidatos`): lo que sale en tres dictados distintos, con el
  término conocido al que suena, si lo hay.
- **Decidir** (`decidir`): desde su menú, o el juez. Aceptar escribe una línea en
  `voz/glosario.txt` por `transcribir.anadir_al_glosario`.
- **Aprender de lo escrito** (`aprender_de_conversaciones`): la primera cuenta no
  empieza de cero, sale de sus mensajes en las conversaciones de Claude Code.
- **El juez** (decisión 520, apagado de fábrica): un modelo pequeño de la nube revisa
  la lista y decide (`secretario.juez_vocabulario`). Recibe sólo lo que devuelve
  `para_el_juez`, y lo que hizo se deshace con un botón (`deshacer`).

🔴 **Lo dictado no se guarda**, ni la frase, ni el orden, ni la hora. Y una
palabra **no se escribe legible hasta que sale en tres dictados distintos**: antes
sólo hay su HMAC-SHA256, con una clave propia al azar (`vocabulario.clave`), y
cuántas veces. Al tercero, la palabra está en el texto que se acaba de contar, y
ahí se escribe. Así una llave dicha una vez no queda legible, tenga la forma que
tenga; `palabras` descarta además lo que se le parece. Lo que esto no cubre: quien
tenga la base Y la clave puede probar palabras cortas, y un secreto que se repita
en tres dictados y no parezca una llave.

🔴 **Es dato que no se rehace** (regla dura 1): `HUB_HOME/voz/vocabulario.db` y
`vocabulario.clave` (600). La copia diaria no los lleva. Perder la clave sólo
reinicia los recuentos y vuelve a proponer lo descartado; perder la base, además,
el registro. Lo aceptado vive en el glosario.

    uv run python -m hub.vocabulario candidatos
    uv run python -m hub.vocabulario para-el-juez      # lo único que saldría de la máquina
    uv run python -m hub.vocabulario decisiones
    uv run python -m hub.vocabulario aprender
    uv run python -m hub.vocabulario dictados
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import os
import re
import sqlite3
import sys
import time
import unicodedata
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

#: Lo mínimo para escribir una palabra legible y proponerla: una casualidad no se repite en tres
#: dictados distintos, y una llave dicha en voz alta, tampoco.
MIN_DICTADOS = 3
#: Lo que no llegó a repetirse se borra a los tantos días de la última vez.
OLVIDO_DIAS = 90
#: Lo que se espera a la base si está ocupada: el dictado manda sobre la cuenta.
#: Decidir es un botón que él acaba de pulsar, y puede esperar más.
ESPERA_S = 0.2
ESPERA_DECIDIR_S = 3.0

ESQUEMA = """
-- Las tres son fuente: no se rehacen y la copia diaria no las lleva. Sin rowid y
-- con el día en vez de la hora, para que no se sepa qué palabras llegaron juntas
-- ni en qué orden.
-- Lo que aún no salió en tres dictados: su huella con clave, nunca la palabra.
CREATE TABLE IF NOT EXISTS recuento (
    huella   TEXT PRIMARY KEY,
    veces    INTEGER NOT NULL,
    dictados INTEGER NOT NULL,
    primera  TEXT NOT NULL,
    ultima   TEXT NOT NULL
) WITHOUT ROWID;
-- Lo que ya se repitió y espera a que el dueño lo mire.
CREATE TABLE IF NOT EXISTS palabra (
    palabra  TEXT PRIMARY KEY,
    veces    INTEGER NOT NULL,
    dictados INTEGER NOT NULL,
    primera  TEXT NOT NULL,
    ultima   TEXT NOT NULL
) WITHOUT ROWID;
-- Qué se decidió, y quién. De lo descartado sólo queda la huella: `palabra` y
-- `propuesta`, vacías. Lo decidido no se vuelve a contar.
CREATE TABLE IF NOT EXISTS vocabulario_decision (
    id        INTEGER PRIMARY KEY,
    cuando    TEXT NOT NULL,
    huella    TEXT NOT NULL UNIQUE,
    palabra   TEXT NOT NULL,
    propuesta TEXT NOT NULL,
    que       TEXT NOT NULL,
    quien     TEXT NOT NULL
);
-- Lo que el juez miró y dejó para el dueño: no se le vuelve a mandar. Se borra al decidirla.
CREATE TABLE IF NOT EXISTS vocabulario_juzgada (
    palabra TEXT PRIMARY KEY
) WITHOUT ROWID;
-- `juez` («si» si lo encendió), `intentado` y `juzgado` (el día en que se le preguntó
-- y el día en que contestó) y `aprendido` (el día en que se contó lo escrito). Perderlo apaga al juez, como viene.
CREATE TABLE IF NOT EXISTS vocabulario_ajuste (
    clave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
) WITHOUT ROWID;
"""

DECISIONES = ("aceptada", "descartada")
JUEZ = "juez"
#: Cuántas cosas suyas puede haber a la vez en el glosario antes de que deje de añadir
#: términos: la lista de Whisper va llena, y cada uno deja fuera nombres de proyectos.
#: Las correcciones no son suyas: se las deja al dueño (`secretario.juez_vocabulario`).
TERMINOS_DEL_JUEZ = 5
#: Cada cuánto se le pregunta, y cuántas nuevas adelantan la vez.
JUZGAR_CADA_DIAS = 7
JUZGAR_CON = 20
#: Lo más que se le manda de una vez.
AL_JUEZ = 80
#: Hasta cuándo se mira hacia atrás en lo escrito.
APRENDER_DIAS = 60


def ruta() -> Path:
    from . import config

    return config.HUB_HOME / "voz" / "vocabulario.db"


def _hoy() -> str:
    return time.strftime("%Y-%m-%d")


def _clave() -> bytes:
    """La clave de las huellas, 32 bytes al azar que se crean la primera vez."""
    r = ruta().with_suffix(".clave")
    with contextlib.suppress(FileNotFoundError):
        if len(clave := r.read_bytes()) == 32:
            if r.stat().st_mode & 0o077:
                r.chmod(0o600)
            return clave
        r.unlink()   # a medias o tocada: es como haberla perdido
    # Entera o nada, y sin pisar la que cree a la vez otro proceso.
    tmp = r.with_name(f".{r.name}.{os.getpid()}.{time.time_ns()}")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(os.urandom(32))
    try:
        with contextlib.suppress(FileExistsError):
            os.link(tmp, r)
    finally:
        os.unlink(tmp)
    return r.read_bytes()


def _huella(clave: bytes, palabra: str) -> str:
    return hmac.new(clave, palabra.encode(), hashlib.sha256).hexdigest()


@contextlib.contextmanager
def _abrir(espera: float):
    """La base para escribir, en 600 desde el primer byte y también si ya
    existía de otra forma. Sin transacción: la abre quien la usa."""
    r = ruta()
    r.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(r, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        os.fchmod(fd, 0o600)
    finally:
        os.close(fd)
    con = sqlite3.connect(r, timeout=espera, isolation_level=None)
    try:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA secure_delete=ON")   # lo borrado no se queda en las páginas libres
        con.executescript(ESQUEMA)
        yield con
    finally:
        con.close()


def _leer(leer) -> list:
    """`leer(con)` sobre la base en sólo lectura; sin base, nada, y no la crea."""
    r = ruta()
    if not r.is_file():
        return []
    con = sqlite3.connect(f"{r.as_uri()}?mode=ro", uri=True, timeout=2)
    try:
        con.row_factory = sqlite3.Row
        return leer(con)
    except sqlite3.DatabaseError as exc:
        if "no such table" in str(exc):
            return []   # de una versión anterior: la tabla nace al escribir
        print(f"[voz] no se pudo leer {r.name}: {exc}", file=sys.stderr, flush=True)
        return []
    finally:
        con.close()


# ───────────────────────────── qué se cuenta ─────────────────────────────

#: Lo que anuncia un secreto dicho en prosa, que no tiene forma de llave: de ese
#: dictado no se cuenta nada, ni lo de antes ni lo de después. Caza también el
#: «[secreto oculto]» que deja `ocultar_secretos`. «secretario» no.
_ANUNCIA = re.compile(
    r"(?i)\b(?:contra\s?señ\w*|contrasen\w*|(?:la|mi|tu|su) contra|passw\w*|pass\s?phrase|frase semilla|seed phrase|"
    r"c[oó]digos? de (?:acceso|verificaci[oó]n|seguridad|recuperaci[oó]n|confirmaci[oó]n)|claves?|llaves?|secretos?|"
    r"tokens?|bearer|pin|nip|usuarios?|credencial\w*|api key)\b")

#: Un correo, una dirección o una ruta que Whisper separó con espacios, o que se
#: dictó con palabras («arroba», «punto»): se junta para descartarla entera.
_JUNTA = re.compile(r"(?i)\s*(?:[@/\\_]|:\s*/|"
                    r"\b(?:arroba|punto|gui[oó]n(?: bajo| medio)?|diagonal|barra|slash)\b)\s*")
_JUNTA_PUNTO = re.compile(r"(?i)\s+\.\s*(?=\w)|(?<=\bwww)[.\s]+")

#: Una llave se dicta a trozos («KWZX RTPL QMNB»): tantos seguidos, de este largo o
#: menos y sin una palabra corriente en medio, no son vocabulario.
RACHA = 3
LARGO_DE_TROZO = 6

_BORDES = "¿?¡!\"«»“”'‘’()[].,;:…*—–"
_VOCALES = "aeiouáéíóúü"

#: Lo que delata que no es español corriente: k y w, y grupos o finales que el
#: español no tiene. Sin lista de frecuencias, que sería una dependencia más.
_EXTRANA = re.compile(r"(?i)[kw]|(?<!de)sh|th|ph|ck|ou|oo[^pr]|ee[kpt]|bb|dd|ff|gg|mm|pp|ss|tt|zz|[bcfghmpqtv]$|"
                      # Dos consonantes al acabar, o al empezar si no son «bl», «tr», «ch»…
                      rf"[^{_VOCALES}y\W]{{2}}$|^(?![bcfgp][lr]|[dt]r|ch|ll|ps)[^{_VOCALES}y\W]{{2}}")
_SIN_VOCAL = re.compile(rf"(?i)^[^{_VOCALES}y]+$")
_MULETILLAS = {"ah", "eh", "oh", "uh", "uf", "mm", "hmm", "ok", "okay", "kilo", "kilos", "club"}


def _parece_llave(p: str) -> bool:
    """Letras al azar: muy larga, sin vocales, o con mayúsculas salteadas.

    Para lo que sólo lleva letras; con una cifra o un signo dentro ya no llega
    aquí. La entropía sola no separa «JavaScript» de diez letras al azar."""
    minusculas = p.lower()
    saltos = sum(a.islower() and b.isupper() for a, b in zip(p, p[1:]))
    vocales = sum(c in _VOCALES for c in minusculas)
    distintas = len(set(minusculas)) / len(p)   # la entropía de una palabra corta: casi no repite letra
    return (len(p) > 25 or saltos > 2
            or (p.isupper() and len(p) > 6)
            or re.search(rf"[^{_VOCALES}y]{{5,}}", minusculas) is not None
            or (len(p) >= 8 and vocales / len(p) < 0.2)
            or (len(p) >= 12 and (distintas > 0.8 or saltos > 1 or vocales / len(p) < 0.25
                                  or sum(c in "jkqvwxyz" for c in minusculas) > 3
                                  or re.search(rf"[^{_VOCALES}]{{4,}}", minusculas) is not None)))


def _corriente(p: str, empieza: bool) -> bool:
    """Si parece español de todos los días. `empieza`: es la primera de su frase."""
    if len(p) == 1:
        return p.lower() in "aeouy"
    if p.lower() in _MULETILLAS:
        return True
    return (p.isalpha() and not any(c.isupper() for c in p[1:]) and not _EXTRANA.search(p)
            and not _SIN_VOCAL.match(p) and (empieza or not p[0].isupper()))


def palabras(texto: str) -> Counter:
    """Las palabras que no son español corriente, y cuántas veces. Pura.

    Se cuenta lo que va en mayúscula a mitad de frase, las siglas y lo que no
    tiene forma de palabra española. 🔴 Aquí está el filtro de lo que no se
    cuenta ni como huella: el dictado entero, si anuncia un secreto; todo trozo
    con algo que no sea una letra (URL, rutas, correos, números, llaves), entero
    y no por partes; las letras al azar, y las rachas de trozos cortos."""
    from . import transcribir
    from .secretario import memoria

    cuenta: Counter = Counter()
    limpio = memoria.ocultar_secretos(texto)
    if _ANUNCIA.search(limpio):
        return cuenta
    limpio = _JUNTA_PUNTO.sub(".", _JUNTA.sub("@", limpio))
    racha: list[str | None] = []   # None, un trozo que no se contaría pero alarga la racha

    def cerrar() -> None:
        if len(racha) < RACHA:
            cuenta.update(p for p in racha if p)
        racha.clear()

    for trozo in re.finditer(r"\S+", limpio):
        p = trozo.group().strip(_BORDES)
        if not p:
            continue
        if _corriente(p, transcribir.empieza_frase(limpio, trozo.start())):
            cerrar()
            continue
        if p[:-1].isupper() and len(p) > 2 and p.endswith("s"):
            p = p[:-1]   # «PVCs»: el plural va con sus siglas, como en los pares
        vale = p if p.isalpha() and len(p) > 1 and not _parece_llave(p) else None
        if len(p) > LARGO_DE_TROZO:
            cerrar()
            cuenta.update([vale] if vale else [])
        else:
            racha.append(vale)
    cerrar()
    return cuenta


def apuntar(texto: str) -> int:
    """Suma las palabras de UN dictado. Devuelve cuántas distintas contó.

    La que llega a su tercer dictado pasa de huella a legible; lo ya decidido no
    se cuenta. Lanza si no puede: quien dicta lo atrapa y lo dice (`transcribir`)."""
    contadas = palabras(texto)
    if not contadas:
        return 0
    hoy = _hoy()
    with _abrir(ESPERA_S) as con:
        clave = _clave()
        con.execute("BEGIN IMMEDIATE")
        for p, n in contadas.items():
            h = _huella(clave, p)
            if con.execute("SELECT 1 FROM vocabulario_decision WHERE huella = ?", (h,)).fetchone():
                continue
            if con.execute("UPDATE palabra SET veces = veces + ?, dictados = dictados + 1, ultima = ?"
                           " WHERE palabra = ?", (n, hoy, p)).rowcount:
                continue
            antes = con.execute("SELECT veces, dictados, primera FROM recuento WHERE huella = ?", (h,)).fetchone()
            if antes and antes["dictados"] + 1 >= MIN_DICTADOS:
                con.execute("DELETE FROM recuento WHERE huella = ?", (h,))
                con.execute("INSERT INTO palabra (palabra, veces, dictados, primera, ultima) VALUES (?, ?, ?, ?, ?)",
                            (p, antes["veces"] + n, antes["dictados"] + 1, antes["primera"], hoy))
            else:
                con.execute("INSERT INTO recuento (huella, veces, dictados, primera, ultima) VALUES (?, ?, 1, ?, ?)"
                            " ON CONFLICT(huella) DO UPDATE SET veces = veces + excluded.veces,"
                            " dictados = dictados + 1, ultima = excluded.ultima", (h, n, hoy, hoy))
        con.execute("DELETE FROM recuento WHERE ultima < ?",
                    ((date.fromisoformat(hoy) - timedelta(days=OLVIDO_DIAS)).isoformat(),))
        con.execute("COMMIT")   # si algo falla antes, cerrar la conexión lo deshace
    return len(contadas)


# ───────────────────────────── a qué suena ─────────────────────────────

_SONIDOS = [(re.compile(a), b) for a, b in (
    (r"ph", "f"), (r"sh", "x"), (r"ch", "x"), (r"ck", "k"), (r"qu(?=[ei])", "k"), (r"gu(?=[ei])", "g"),
    (r"g(?=[eiy])", "j"), (r"c(?=[eiy])", "s"), (r"[cq]", "k"), (r"z", "s"), (r"v", "b"), (r"w", "u"),
    (r"h", ""), (r"ll", "y"), (r"y(?![aeiou])", "i"), (r"(.)\1+", r"\1"))]


def _suena(p: str) -> str:
    """Cómo suena en español, a grandes rasgos: «Quiro» y «Kiro» dan lo mismo."""
    t = "".join(c for c in unicodedata.normalize("NFD", p.lower()) if not unicodedata.combining(c))
    for patron, por in _SONIDOS:
        t = patron.sub(por, t)
    return t


def _distancia(a: str, b: str) -> int:
    previa = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        fila = [i]
        for j, y in enumerate(b, 1):
            fila.append(min(previa[j] + 1, fila[-1] + 1, previa[j - 1] + (x != y)))
        previa = fila
    return previa[-1]


def _parecido(oida: str, conocida: str) -> float | None:
    """Cuánto se aleja `oida` de `conocida` (0, suenan igual), o None si no se
    confunden. Dos siglas, sólo si cambia una letra: «MSP» y «MCP» sí, «URL» y
    «WSL» no. Una es la otra con «s» o «es»: es su plural, no un error."""
    a, b = oida.lower(), conocida.lower()
    if a == b or a in (f"{b}s", f"{b}es") or b in (f"{a}s", f"{a}es"):
        return None
    if oida.isupper():
        iguales = sum(x == y for x, y in zip(oida, conocida))
        return 1 / len(oida) if (conocida.isupper() and len(oida) == len(conocida) >= 3
                                 and iguales == len(oida) - 1) else None
    a, b = _suena(oida), _suena(conocida)
    if min(len(a), len(b)) < 4:
        return None
    d = _distancia(a, b)
    lejos = d / max(len(a), len(b))
    if lejos > (0.25 if conocida.isupper() else 1 / 3) or (d > 1 and a[0] != b[0]):
        return None
    return lejos


# ───────────────────────────── proponer y decidir ─────────────────────────────


def candidatos() -> list[dict]:
    """Lo que está por revisar, lo más dictado primero: `{palabra, propuesta,
    veces, dictados}`. Con `propuesta`, una corrección; vacía, un término nuevo.

    No sale lo que ya se decidió, lo que ya está en el glosario o es un
    proyecto, ni lo que ya corrige un par."""
    return _leer(_por_revisar)


def _por_revisar(con: sqlite3.Connection) -> list[dict]:
    from . import transcribir

    filas = con.execute("SELECT palabra, veces, dictados FROM palabra ORDER BY dictados DESC, veces DESC, palabra"
                        ).fetchall()
    if not filas:
        return []
    g = transcribir.glosario()
    conocidas = list(dict.fromkeys(p for t in [*g["terminos_lista"], *g["fuera"]] for p in re.findall(r"\w+", t)))
    sabidas = {f(p.lower()) for p in conocidas for f in (str, lambda x: f"{x}s", lambda x: f"{x}es")}
    corregidas = {p.mal for p in g["pares"]}
    salida: list[dict] = []
    for f in filas:
        p = f["palabra"]
        if p.lower() in sabidas or p in corregidas:
            continue
        # Contra lo conocido y, si no, contra otra por revisar que se dicta mucho
        # más: entre dos que se confunden, gana la que más se repite.
        mas_dictadas = [c["palabra"] for c in salida if not c["propuesta"] and c["veces"] >= 3 * f["veces"]]
        propuesta = ""
        for grupo in (conocidas, mas_dictadas):
            cerca = [(lejos, c) for c in grupo if (lejos := _parecido(p, c)) is not None]
            if cerca:
                propuesta = min(cerca, key=lambda x: x[0])[1]
                break
        salida.append({"palabra": p, "propuesta": propuesta, "veces": f["veces"], "dictados": f["dictados"]})
    return salida


def decidir(palabra: str, propuesta: str, que: str, quien: str = "dueno", como_termino: bool = False) -> list[str]:
    """Acepta o descarta UNA de `candidatos`, tal como se enseñaba, y lo apunta.

    Aceptar la escribe en el glosario; devuelve los términos que por eso dejan
    de caber en lo que se le da a Whisper. De lo que descarta el dueño no queda la
    palabra, sólo su huella; de lo que descarta el juez sí, para poder deshacerlo.
    `como_termino`: no era un error de oído sino una palabra suya («WSL», que suena a
    «WAL»), y se añade tal cual en vez de corregirla. Nunca si suena a algo que ya
    hubo que corregir: enseñarle «cloud» a Whisper estropea «Claude». `ValueError` si ya no estaba por revisar, si la base está
    ocupada o si no se pudo escribir el glosario: entonces no cambió nada."""
    from . import reloj, transcribir

    if que not in DECISIONES:
        raise ValueError(f"no sé qué es «{que}»: {' o '.join(DECISIONES)}")
    aceptada = que == "aceptada"
    legible = aceptada or quien == JUEZ
    fuera: list[str] = []
    try:
        with _abrir(ESPERA_DECIDIR_S) as con:
            # EXCLUSIVE y no IMMEDIATE: con éste, alguien que esté leyendo haría
            # fallar el COMMIT, ya escrito el glosario. Así se sabe antes.
            con.execute("BEGIN EXCLUSIVE")
            if not any((c["palabra"], c["propuesta"]) == (palabra, propuesta) for c in _por_revisar(con)):
                raise ValueError("esa palabra ya no está por revisar")
            if como_termino:
                if propuesta in {p.bien for p in transcribir.glosario()["pares"]}:
                    raise ValueError(f"«{palabra}» se confunde con «{propuesta}»: no se le enseña al dictado")
                propuesta = ""
            con.execute("INSERT INTO vocabulario_decision (cuando, huella, palabra, propuesta, que, quien)"
                        " VALUES (?, ?, ?, ?, ?, ?)",
                        (reloj.ahora(), _huella(_clave(), palabra), palabra if legible else "",
                         propuesta if legible else "", que, quien))
            con.execute("DELETE FROM palabra WHERE palabra = ?", (palabra,))
            con.execute("DELETE FROM vocabulario_juzgada WHERE palabra = ?", (palabra,))
            if aceptada:   # lo último: si falla, cerrar la conexión deshace lo de arriba
                fuera = transcribir.anadir_al_glosario(_linea(palabra, propuesta))
            try:
                con.execute("COMMIT")
            except sqlite3.Error as exc:
                if not aceptada:
                    raise
                # La línea ya está en el glosario, y por eso no se vuelve a proponer:
                # decir que no se guardó sería mentira. Sólo falta en el registro.
                print(f"[voz] aceptada, pero sin apuntar en {ruta().name}: {exc}", file=sys.stderr, flush=True)
    except sqlite3.OperationalError as exc:
        if "locked" in str(exc) or "busy" in str(exc):
            raise ValueError("la base del vocabulario está ocupada: inténtalo otra vez") from exc
        raise
    return fuera


def _linea(palabra: str, propuesta: str) -> str:
    return f"{palabra} → {propuesta}" if propuesta else f"+ {palabra}"


def decisiones(n: int = 200) -> list[dict]:
    """El registro de lo decidido, lo último primero. Lo que descartó el dueño, sin la palabra."""
    return _leer(lambda con: [dict(f) for f in con.execute(
        "SELECT id, cuando, palabra, propuesta, que, quien FROM vocabulario_decision ORDER BY id DESC LIMIT ?", (n,))])


# ───────────────────────────── aprender de lo escrito ─────────────────────────────

#: Un pegado (código, un registro, una tabla) no es algo que dijera, y llenaría la
#: cuenta de nombres de variables.
_PEGADO = re.compile(r"[{}`|$=<>\\]|https?:|(?<!\w)[~.]?/\w|\w\(\)|\w_\w")
#: Lo que escribió otra persona y el hub pegó con su marco (`entrega.marcar`).
_DE_OTRO = re.compile(r"^(?:Respuestas? de «|\[)")
_ADJUNTO = re.compile(r"\[[^\]]*#\d+[^\]]*\]")


def _es_prosa(texto: str) -> bool:
    return (6 <= len(texto.split()) and len(texto) <= 2500 and texto.count("\n") <= 6
            and not _PEGADO.search(texto) and not _DE_OTRO.match(texto))


def _solo_inicial(p: str) -> bool:
    return len(p) > 1 and p[0].isupper() and p[1:].islower()


def _contar_escrito(textos) -> dict[str, tuple[int, int]]:
    """`{palabra: (mensajes, veces)}` de unos mensajes, cada palabra de una sola forma. Pura.

    A mano se escribe «aws» y «AWS»: gana la que lleva más mayúsculas de las que se
    repiten. 🔴 Salvo que salga alguna vez con sólo la inicial: puede ser un nombre
    de persona, y así es como no sale de la máquina (`puede_salir`)."""
    from . import transcribir

    pares = transcribir.glosario()["pares"]
    mensajes: Counter = Counter()
    veces: Counter = Counter()
    formas: dict[str, Counter] = {}
    corrientes: Counter = Counter()
    for texto in textos:
        texto = _ADJUNTO.sub(" ", texto)
        if not _es_prosa(texto):
            continue
        texto = transcribir.aplicar_pares(texto, pares)[0]
        corrientes.update({p for p in re.findall(r"[^\W\d_]+", texto) if p.islower()})
        contadas = palabras(texto)
        for p, n in contadas.items():
            veces[p.lower()] += n
            formas.setdefault(p.lower(), Counter())[p] += 1
        mensajes.update({p.lower() for p in contadas})
    salida = {}
    for baja, cuantos in mensajes.items():
        f = formas[baja]
        iniciales = sum(n for p, n in f.items() if _solo_inicial(p))
        if corrientes[baja] and iniciales == sum(f.values()):
            continue   # «Ya», «Esto»: español corriente con una mayúscula de más
        siglas = f[baja.upper()] >= MIN_DICTADOS and len(baja) <= 5   # «QA», aunque una vez pusiera «Qa»
        if iniciales and not siglas:
            forma = baja.capitalize()
        else:
            repetidas = [p for p, n in f.items() if n >= 2] or list(f)
            forma = baja.upper() if siglas else max(repetidas, key=lambda p: (sum(c.isupper() for c in p), f[p]))
        salida[forma] = (cuantos, veces[baja])
    return salida


def aprender_de_conversaciones(dias: int = APRENDER_DIAS) -> dict:
    """Cuenta lo que el dueño escribió en sus conversaciones de Claude Code, como si
    lo hubiera dictado: `{mensajes, nuevas}`. Todo en esta máquina.

    Sólo se guarda lo que sale en `MIN_DICTADOS` mensajes distintos; del resto, ni la
    huella. Repetirlo no suma dos veces: lo que ya está o ya se decidió no se toca."""
    from . import transcripts

    n = 0

    def textos():
        nonlocal n
        for t in transcripts.escrito_a_mano(time.time() - dias * 86400):
            n += 1
            yield t

    contadas = {p: c for p, c in _contar_escrito(textos()).items() if c[0] >= MIN_DICTADOS}
    hoy, nuevas = _hoy(), 0
    with _abrir(ESPERA_DECIDIR_S) as con:
        clave = _clave()
        con.execute("BEGIN IMMEDIATE")
        for p, (mensajes, veces) in contadas.items():
            h = _huella(clave, p)
            if con.execute("SELECT 1 FROM vocabulario_decision WHERE huella = ?", (h,)).fetchone():
                continue
            nuevas += con.execute("INSERT OR IGNORE INTO palabra (palabra, veces, dictados, primera, ultima)"
                                  " VALUES (?, ?, ?, ?, ?)", (p, veces, mensajes, hoy, hoy)).rowcount
            con.execute("DELETE FROM recuento WHERE huella = ?", (h,))
        _poner(con, "aprendido", hoy)
        con.execute("COMMIT")
    return {"mensajes": n, "nuevas": nuevas}


# ───────────────────────────── el juez ─────────────────────────────


def _poner(con: sqlite3.Connection, clave: str, valor: str) -> None:
    con.execute("INSERT INTO vocabulario_ajuste (clave, valor) VALUES (?, ?)"
                " ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor", (clave, valor))


def ajustes() -> dict[str, str]:
    """`juez`, `juzgado` y `aprendido`, los que haya."""
    return {f["clave"]: f["valor"] for f in _leer(
        lambda con: con.execute("SELECT clave, valor FROM vocabulario_ajuste").fetchall())}


def encender_juez(si: bool) -> None:
    """Que el juez revise la lista, o que deje de hacerlo. Lo que ya decidió se queda."""
    with _abrir(ESPERA_DECIDIR_S) as con:
        _poner(con, "juez", "si" if si else "no")


def _de_proyectos() -> frozenset[str]:
    """Las palabras de los nombres e ids de TODOS los proyectos, también los que ya no
    están activos: un nombre de cliente no sale (regla 22). Lanza si no se puede leer."""
    from . import nombres_persona, registry

    return frozenset(nombres_persona.llana(p) for x in registry.cargar(estricto=True) for t in (x.id, x.nombre)
                     for p in re.findall(r"[^\W\d_]+", t or ""))


def puede_salir(palabra: str, propuesta: str, reservadas: frozenset[str]) -> bool:
    """Si esa fila puede ir a un modelo de la nube. `reservadas`, en minúscula y sin
    tildes: las personas que el hub conoce y los nombres de los proyectos. Pura.

    🔴 Una palabra con sólo la inicial en mayúscula no sale nunca: así escribe
    Whisper el nombre de una persona, y no hay forma de saber si «Aurora» es
    alguien o una base de datos. Salen las siglas, lo que lleva mayúsculas dentro y
    lo que va en minúscula, salvo que sea el nombre de alguien (`nombres_persona`) o de
    un proyecto. El término al que suena cumple lo mismo o es de la lista genérica: si
    no, la fila entera se queda, porque «zorwex» ya dice «zorvex»."""
    from . import nombres_persona, transcribir

    def libre(p: str) -> bool:
        # «DaniG»: también cada trozo de una palabra con mayúsculas dentro.
        trozos = {nombres_persona.llana(x) for x in (p, *re.findall(r"[^\W\d_][a-záéíóúüñ]+", p))}
        return (p.isalpha() and not _solo_inicial(p) and not _parece_llave(p)
                and not trozos & (reservadas | nombres_persona.COMUNES))

    genericos = {p.casefold() for t in transcribir.GLOSARIO_BASE for p in t.split()}
    return libre(palabra) and (not propuesta or propuesta.casefold() in genericos or libre(propuesta))


def para_el_juez() -> list[dict]:
    """Lo único que puede salir de la máquina: `{palabra, propuesta, veces, dictados}`
    de lo que está por revisar, no ha visto ya el juez y `puede_salir`. Lanza si
    no se puede saber a quién conoce el hub o qué proyectos hay: entonces no se manda
    nada."""
    from . import nombres_persona

    vistas = {f["palabra"] for f in _leer(
        lambda con: con.execute("SELECT palabra FROM vocabulario_juzgada").fetchall())}
    quedan = [c for c in candidatos() if c["palabra"] not in vistas]
    if not quedan:
        return []
    reservadas = nombres_persona.conocidas() | _de_proyectos()
    return [c for c in quedan if puede_salir(c["palabra"], c["propuesta"], reservadas)][:AL_JUEZ]


def toca_juzgar() -> list[dict]:
    """La lista para el juez si está encendido y le toca, o nada. Barato si no."""
    a = ajustes()
    if a.get("juez") != "si" or a.get("intentado") == _hoy():
        return []
    dias = (date.fromisoformat(_hoy()) - date.fromisoformat(a["juzgado"])).days if a.get("juzgado") else None
    if dias is not None and dias < 1:
        return []
    lista = para_el_juez()
    return lista if dias is None or dias >= JUZGAR_CADA_DIAS or len(lista) >= JUZGAR_CON else []


def huecos_del_juez() -> int:
    """Cuántos términos más puede añadir."""
    return max(0, TERMINOS_DEL_JUEZ - sum(d["que"] == "aceptada" for d in del_juez()))


def intento_de_juicio() -> None:
    """Hoy ya se le preguntó, conteste o no. Se apunta ANTES de llamar: si después algo
    falla, no se repite una llamada que cuesta en cada vuelta del servicio."""
    with _abrir(ESPERA_DECIDIR_S) as con:
        _poner(con, "intentado", _hoy())


def juzgado(dejadas: list[str]) -> None:
    """El juez ya miró hoy, y ésas las deja para el dueño."""
    with _abrir(ESPERA_DECIDIR_S) as con:
        con.execute("BEGIN IMMEDIATE")
        _poner(con, "juzgado", _hoy())
        con.executemany("INSERT OR IGNORE INTO vocabulario_juzgada (palabra)"
                        " SELECT palabra FROM palabra WHERE palabra = ?", [(p,) for p in dejadas])
        con.execute("COMMIT")


def del_juez() -> list[dict]:
    """Lo que decidió el juez y el dueño no ha cambiado, lo último primero."""
    return _leer(lambda con: [dict(f) for f in con.execute(
        "SELECT id, cuando, palabra, propuesta, que, quien FROM vocabulario_decision WHERE quien = ?"
        " ORDER BY id DESC", (JUEZ,))])


def deshacer(id_: int) -> dict:
    """Deshace lo que decidió el juez en esa fila, y devuelve cómo estaba.

    Lo que añadió se quita del glosario y queda descartado por el dueño. Lo que
    descartó vuelve a la lista, para que decida él: añadirlo sin más escribiría la
    corrección a la que sonaba, que quizá es justo lo que estaba mal. `ValueError`
    si no es suya o si el glosario no se deja escribir."""
    from . import reloj, transcribir

    with _abrir(ESPERA_DECIDIR_S) as con:
        con.execute("BEGIN EXCLUSIVE")
        f = con.execute("SELECT id, palabra, propuesta, que FROM vocabulario_decision WHERE id = ? AND quien = ?",
                        (id_, JUEZ)).fetchone()
        if f is None:
            raise ValueError("eso ya no está por deshacer")
        d = dict(f)
        if d["que"] == "aceptada":
            con.execute("UPDATE vocabulario_decision SET cuando = ?, que = 'descartada', quien = 'dueno',"
                        " palabra = '', propuesta = '' WHERE id = ?", (reloj.ahora(), id_))
            # Lo último, como en `decidir`: si falla, cerrar la conexión deshace lo de arriba.
            transcribir.quitar_del_glosario(_linea(d["palabra"], d["propuesta"]))
        else:
            con.execute("DELETE FROM vocabulario_decision WHERE id = ?", (id_,))
            # Sus cuentas se fueron al descartarla: vuelve con lo mínimo para salir.
            con.execute("INSERT OR IGNORE INTO palabra (palabra, veces, dictados, primera, ultima)"
                        " VALUES (?, ?, ?, ?, ?)", (d["palabra"], MIN_DICTADOS, MIN_DICTADOS, _hoy(), _hoy()))
            con.execute("INSERT OR IGNORE INTO vocabulario_juzgada (palabra) VALUES (?)", (d["palabra"],))
        con.execute("COMMIT")
    return d


# ───────────────────────────── el registro de dictados ─────────────────────────────
#
# Qué se dictó y cuándo, para revisarlo después (decisión 521). Va aparte de los
# recuentos: aquí hay hora y ninguna palabra; allí, palabras y ninguna hora.

#: Aparte de `ESQUEMA`: la crea el primer dictado que se registra.
ESQUEMA_DICTADOS = """
-- Fuente: no se rehace y la copia diaria no la lleva. Una fila por dictado que salió
-- bien. Nunca el texto ni una palabra suelta: sólo cuántas y cuántas corrigió un par
-- (NULL, en inglés no se corrige). `s_audio` y `modelo`, NULL si no se saben.
CREATE TABLE IF NOT EXISTS dictado (
    id       INTEGER PRIMARY KEY,
    cuando   TEXT NOT NULL,
    origen   TEXT NOT NULL,
    s_audio  REAL,
    palabras INTEGER NOT NULL,
    pares    INTEGER,
    modelo   TEXT
);
"""


def registrar_dictado(*, origen: str | None, palabras: int, s_audio: float | None = None,
                      pares: int | None = None, modelo: str | None = None) -> None:
    """Apunta UN dictado. 🔴 No recibe el texto, para que no pueda guardarlo.

    Lanza si no puede: quien dicta lo atrapa y lo dice (`transcribir`)."""
    from . import reloj, transcribir

    with _abrir(ESPERA_S) as con:
        con.executescript(ESQUEMA_DICTADOS)
        con.execute("INSERT INTO dictado (cuando, origen, s_audio, palabras, pares, modelo) VALUES (?, ?, ?, ?, ?, ?)",
                    (reloj.ahora(), transcribir.origen_valido(origen), s_audio, palabras, pares, modelo))


def dictados(n: int = 200) -> list[dict]:
    """Los `n` últimos dictados, el último primero. Sin tabla aún, ninguno."""
    def leer(con: sqlite3.Connection) -> list[dict]:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'dictado'").fetchone():
            return []
        return [dict(f) for f in con.execute(
            "SELECT cuando, origen, s_audio, palabras, pares, modelo FROM dictado ORDER BY id DESC LIMIT ?", (n,))]

    return _leer(leer)


def _ensenar_dictados() -> int:
    from . import reloj

    filas = dictados(-1)   # todos: SQLite no limita con un negativo
    if not filas:
        print("Todavía no hay ningún dictado registrado.")
    for d in filas:
        partes = [reloj.cuando(d["cuando"])["local"], d["origen"], f"{d['palabras']} palabras"]
        if d["s_audio"] is not None:
            partes.append(f"{d['s_audio']:.1f} s")
        if d["pares"]:
            partes.append(f"{d['pares']} corregidas")
        if d["modelo"]:
            partes.append(d["modelo"])
        print(" · ".join(partes))
    return 0


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m hub.vocabulario", description=__doc__.split("\n\n")[0])
    ap.add_argument("orden", choices=("candidatos", "para-el-juez", "decisiones", "aprender", "dictados"))
    orden = ap.parse_args(argv).orden
    if orden == "dictados":
        return _ensenar_dictados()
    if orden == "aprender":
        r = aprender_de_conversaciones()
        print(f"{r['mensajes']} mensajes tuyos leídos; {r['nuevas']} palabras nuevas por revisar")
    elif orden != "decisiones":
        for c in candidatos() if orden == "candidatos" else para_el_juez():
            print(f"{c['palabra']}{' → ' + c['propuesta'] if c['propuesta'] else ''}  "
                  f"({c['veces']} veces en {c['dictados']} dictados)")
    else:
        for d in decisiones():
            print(f"{d['cuando']}  {d['que']} por {d['quien']}"
                  + (f": {d['palabra']}" if d["palabra"] else " (no se guarda cuál)")
                  + (f" → {d['propuesta']}" if d["propuesta"] else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
