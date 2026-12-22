"""El vocabulario del dictado: qué palabras dicta el dueño, contadas sin guardar lo que dijo (C-0594, decisión 518).

Whisper falla sobre todo en nombres propios y términos técnicos, y cuáles son
los suyos sólo se ve en lo que dicta. Aquí se cuentan, y lo que se repite se le
propone junto al micrófono: un término que enseñarle al dictado, o una
corrección («Cloude» → «Claude»). **Nada entra en el glosario sin su
«Aceptar»**, no se avisa a nadie y no hay cifras fuera del menú (regla 3).

- **Contar** (`apuntar`): lo llama `transcribir.dictado` al acabar bien, con el
  texto ya corregido: lo que los pares arreglan no hace falta proponerlo, y lo
  que queda es justo lo que falta por arreglar.
- **Proponer** (`candidatos`): lo que sale en tres dictados distintos, con el
  término conocido al que suena, si lo hay.
- **Decidir** (`decidir`): sólo desde su menú. Aceptar escribe una línea en
  `voz/glosario.txt` por `transcribir.anadir_al_glosario`.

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

La puerta del juez que falta (entrega 4 de C-0594): lo único que podrá salir de
la máquina es lo que devuelve `candidatos`, y decidirá por `decidir` con su
`quien`. Antes hay que resolver que ahí también salen nombres de personas.

    uv run python -m hub.vocabulario candidatos
    uv run python -m hub.vocabulario decisiones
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
"""

DECISIONES = ("aceptada", "descartada")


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


def decidir(palabra: str, propuesta: str, que: str, quien: str = "dueno") -> list[str]:
    """Acepta o descarta UNA de `candidatos`, tal como se enseñaba, y lo apunta.

    Aceptar la escribe en el glosario; devuelve los términos que por eso dejan
    de caber en lo que se le da a Whisper. De lo descartado no queda la palabra,
    sólo su huella. `ValueError` si ya no estaba por revisar, si la base está
    ocupada o si no se pudo escribir el glosario: entonces no cambió nada."""
    from . import reloj, transcribir

    if que not in DECISIONES:
        raise ValueError(f"no sé qué es «{que}»: {' o '.join(DECISIONES)}")
    aceptada = que == "aceptada"
    fuera: list[str] = []
    try:
        with _abrir(ESPERA_DECIDIR_S) as con:
            # EXCLUSIVE y no IMMEDIATE: con éste, alguien que esté leyendo haría
            # fallar el COMMIT, ya escrito el glosario. Así se sabe antes.
            con.execute("BEGIN EXCLUSIVE")
            if not any((c["palabra"], c["propuesta"]) == (palabra, propuesta) for c in _por_revisar(con)):
                raise ValueError("esa palabra ya no está por revisar")
            con.execute("INSERT INTO vocabulario_decision (cuando, huella, palabra, propuesta, que, quien)"
                        " VALUES (?, ?, ?, ?, ?, ?)",
                        (reloj.ahora(), _huella(_clave(), palabra), palabra if aceptada else "",
                         propuesta if aceptada else "", que, quien))
            con.execute("DELETE FROM palabra WHERE palabra = ?", (palabra,))
            if aceptada:   # lo último: si falla, cerrar la conexión deshace lo de arriba
                fuera = transcribir.anadir_al_glosario(f"{palabra} → {propuesta}" if propuesta else f"+ {palabra}")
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


def decisiones(n: int = 200) -> list[dict]:
    """El registro de lo decidido, lo último primero. Lo descartado, sin la palabra."""
    return _leer(lambda con: [dict(f) for f in con.execute(
        "SELECT cuando, palabra, propuesta, que, quien FROM vocabulario_decision ORDER BY id DESC LIMIT ?", (n,))])


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m hub.vocabulario", description=__doc__.split("\n\n")[0])
    ap.add_argument("orden", choices=("candidatos", "decisiones"))
    if ap.parse_args(argv).orden == "candidatos":
        for c in candidatos():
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
