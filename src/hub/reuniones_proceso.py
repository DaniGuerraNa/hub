"""Cómo se procesa lo grabado: con qué Whisper, a qué hora (C-0215 fase 3,
decisión 549) y quién hace el resumen (fase 4, 550).

Lo que la persona elige en Reuniones, y nada elegido de fábrica: sin tocar
nada, `entorno()` va vacío y el componente hace lo de siempre. Se guarda en
`reuniones/ajustes.json` con lo demás que se elige en esa pantalla.

Los tiempos que se enseñan salen de reuniones procesadas aquí, con su modelo.
Donde no hay ninguna se da una cifra publicada, dicha como de otra máquina, o
se dice que no se sabe (regla dura 13).
"""

from __future__ import annotations

import json
import os
import re
import statistics
import urllib.request
from pathlib import Path

from . import maquina, recordar, reuniones
from .secretario.tiempo import ahora_local

#: `pesa`: bytes de `model.bin` en Hugging Face, que es lo que se descarga la
#: primera vez. `publicado`: minutos por hora de reunión y en qué, de la tabla
#: del README de faster-whisper (v1.1.0, 13 min de audio): 1m03s con large-v2
#: en una RTX 3070 Ti, 1m42s con small int8 en un i7-12700K. Son por pista, y
#: aquí hay dos (la reunión y el micro): de ahí el doble de tope.
MODELOS = {
    "large-v3": {"nombre": "Large v3", "nota": "el que menos se equivoca", "pesa": 3_087_284_237, "carpeta": "Systran",
                 "publicado": {"gpu": (5, 10, "una RTX 3070 Ti, con large-v2, que es del mismo tamaño")}},
    "large-v3-turbo": {"nombre": "Large v3 turbo", "nota": "casi como Large, y la mitad de grande",
                       "pesa": 1_617_884_929, "carpeta": "mobiuslabsgmbh"},
    "medium": {"nombre": "Medium", "nota": "intermedio", "pesa": 1_527_906_378, "carpeta": "Systran"},
    "small": {"nombre": "Small", "nota": "el más ligero; falla más en nombres y términos técnicos",
              "pesa": 483_546_902, "carpeta": "Systran",
              "publicado": {"cpu": (8, 16, "un Intel i7-12700K")}},
}

DE_FABRICA = "large-v3"

#: Large ocupa 4,5 GB en la GPU (misma tabla): por debajo de esto no cabe con
#: el escritorio encima.
GPU_PARA_LARGE_MB = 6000
GPU_PARA_TURBO_MB = 3000

#: Las cortas no sirven para medir: cargar el modelo pesa más que transcribir.
MINIMO_PARA_MEDIR_S = 300


# ── con qué Whisper ──

def whisper() -> str:
    """El que se usará en la siguiente. Lo elegido manda; sin elegir, lo que
    diga el servicio y, si no, el de fábrica del componente."""
    return reuniones.ajuste("whisper") or os.environ.get("REUNIONES_WHISPER") or DE_FABRICA


def descargado(nombre: str) -> bool:
    """Si está en la caché de Hugging Face, que es donde lo busca faster-whisper."""
    cache = os.environ.get("HF_HUB_CACHE") or os.path.join(
        os.environ.get("HF_HOME") or Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huggingface", "hub")
    try:
        return any((Path(cache) / f"models--{MODELOS[nombre]['carpeta']}--faster-whisper-{nombre}").glob("snapshots/*/model.bin"))
    except OSError:
        return False


def _gpu_mb() -> int:
    """Memoria de la GPU, o 0 sin GPU NVIDIA. No cambia: se pregunta una vez por hora."""
    return recordar.por_tiempo("reuniones_proceso.gpu", lambda: (maquina.gpu_memoria() or (0, 0))[1], 3600)


def _medidas(lista: list[dict]) -> list[dict]:
    """Lo que tardaron las últimas aquí: modelo, dónde corrió y minutos por
    hora de reunión. De la más nueva a la más vieja. De `reuniones.lista`, que
    ya las leyó: están en el disco de Windows y la pantalla se repinta sola."""
    out = []
    for x in lista:
        w, dura = x["whisper"], x["duracion"]
        try:
            if dura >= MINIMO_PARA_MEDIR_S and w["segundos"] > 0:
                out.append({"modelo": str(w["modelo"]), "en": str(w["en"]), "por_hora": w["segundos"] / dura * 60})
        except (KeyError, TypeError):
            continue       # sin medir, o de antes de que se apuntara con qué
    return out


def _tiempo(nombre: str, medidas: list[dict], en: str) -> dict | None:
    """Minutos por hora de reunión, y de dónde sale la cifra. None: no se sabe."""
    mias = [m["por_hora"] for m in medidas if m["modelo"] == nombre and m["en"] == en]
    if mias:
        return {"medido": True, "minutos": statistics.median(mias), "de": len(mias)}
    if (p := MODELOS[nombre].get("publicado", {}).get(en)):
        return {"medido": False, "desde": p[0], "hasta": p[1], "donde": p[2]}
    return None


def _recomendado(en: str) -> str:
    if en == "gpu" and _gpu_mb() >= GPU_PARA_LARGE_MB:
        return "large-v3"
    return "large-v3-turbo" if en == "gpu" and _gpu_mb() >= GPU_PARA_TURBO_MB else "small"


# ── a qué hora ──

_HORA = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def horario() -> dict | None:
    """`{"desde": "22:00", "hasta": "07:00"}`, o None: en cuanto terminan."""
    h = reuniones.ajuste("horario")
    return h if isinstance(h, dict) and all(_HORA.match(str(h.get(k))) for k in ("desde", "hasta")) else None


def toca_ahora() -> bool:
    """Si lo que espera puede empezar. Lo empezado no se para al acabar la franja."""
    if (h := horario()) is None:
        return True
    ahora = ahora_local().strftime("%H:%M")
    if h["desde"] < h["hasta"]:
        return h["desde"] <= ahora < h["hasta"]
    return ahora >= h["desde"] or ahora < h["hasta"]


# ── quién lo resume (decisión 550) ──

#: «anthropic» es Claude, dicho por a dónde va el texto. Al componente no se le pasa: es lo que hace solo.
RESUMENES = ("anthropic", "local", "no")

#: La misma que usa el componente, y fija: ofrecer otra dirección sería mandar
#: la transcripción fuera diciendo que es local.
OLLAMA = "http://127.0.0.1:11434"


def resumen() -> str:
    """Quién resume. Sin elegir, Claude; con algo elegido que no se entiende,
    nadie: volver a Claude en silencio sería mandar fuera lo que quizá se dijo
    que no saliera."""
    if reuniones.ajustes_rotos():
        return "no"
    r = reuniones.ajuste("resumen")
    return "anthropic" if r is None else r if r in RESUMENES else "no"


def modelos_ollama() -> list[str] | None:
    """Los que corren en esta máquina, o None si Ollama no contesta. Los de su
    nube no se ofrecen: se piden por la misma dirección, pero salen de aquí."""
    def mirar():
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(OLLAMA + "/api/tags", timeout=1) as r:
                modelos = json.loads(r.read(1_000_000)).get("models") or []
            return [str(m["name"]) for m in modelos
                    if not (m.get("remote_host") or m.get("remote_model") or str(m["name"]).endswith("cloud"))]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None
    return recordar.por_tiempo("reuniones_proceso.ollama", mirar, 20)


def _el_componente_hace_caso() -> bool:
    """Uno anterior no mira lo elegido y resumiría con Claude igual. Pasa si
    vive en otro clon (`REUNIONES_PROYECTO`) que no se actualizó con el hub."""
    try:
        return "REUNIONES_RESUMEN" in (reuniones.proyecto() / "src/reuniones/resumir.py").read_text(encoding="utf-8")
    except OSError:
        return False


_ANTERIOR = "el programa que procesa las reuniones es anterior y seguiría usando Claude: actualízalo primero"


def impedimento() -> str | None:
    """Por qué no se puede procesar ninguna ahora, o None. Se mira también al
    lanzar: el componente puede haber retrocedido después de elegir."""
    if reuniones.ajustes_rotos():
        return "lo que elegiste en Reuniones no se puede leer: ve a «Cómo se procesan» y guárdalo otra vez"
    return _ANTERIOR if resumen() != "anthropic" and not _el_componente_hace_caso() else None


def _validar_resumen(como: str, modelo: str) -> None:
    if como not in RESUMENES:
        raise ValueError("esa forma de resumir no existe")
    if como != "anthropic" and not _el_componente_hace_caso():
        raise ValueError(_ANTERIOR)
    if como == "local" and (como, modelo) != (resumen(), reuniones.ajuste("ollama")):
        hay = modelos_ollama()
        if hay is None:
            raise ValueError("Ollama no contesta en la máquina del hub: ábrelo y vuelve a guardar")
        if modelo not in hay:
            raise ValueError("elige qué modelo de Ollama hace el resumen")


# ── qué lee el secretario, que trabaja con Claude (550) ──

def lee_el_secretario() -> bool:
    """La casilla. De fábrica, sí."""
    return reuniones.ajuste("secretario_lee") in (None, True) and not reuniones.ajustes_rotos()


def reservada(procesado: dict) -> bool:
    """Una que se procesó para que no saliera de aquí. Lo es para siempre,
    aunque después la resuma Claude: lo apunta el componente (`reservada`)."""
    hecho = procesado.get("resumido")
    return bool(procesado.get("reservada")) or (isinstance(hecho, dict) and hecho.get("con") in ("local", "nadie"))


def permitida(id_: str) -> bool:
    """Si la persona dijo, de ésa, que el secretario la lea."""
    permisos = reuniones.ajuste("secretario_si")
    return isinstance(permisos, list) and id_ in permisos


def puede_leerla(id_: str, es_reservada: bool) -> bool:
    """La puerta del secretario a una reunión, la lea solo o porque se lo pidan."""
    return permitida(id_) or (lee_el_secretario() and not es_reservada)


def permitir(id_: str, si: bool) -> None:
    if not reuniones.carpeta_de(id_).is_dir():
        raise ValueError("esa reunión no existe")
    otras = [x for x in reuniones.ajuste("secretario_si") or [] if x != id_]
    reuniones.ajustar(secretario_si=[*otras, id_] if si else otras or None)


def saldria_ahora(procesado: dict) -> bool:
    """Si rehacer su resumen mandaría a Claude una que no había salido."""
    return reservada(procesado) and resumen() == "anthropic"


def guardar(whisper_: str = "", como: str = "", ollama: str = "", secretario: bool = False,
            desde: str = "", hasta: str = "") -> str:
    """Todo lo de «Cómo se procesan», o nada: se comprueba antes de escribir.
    Sin `whisper_` o sin `como`, eso se queda como esté. Devuelve qué decir."""
    if whisper_ and whisper_ not in MODELOS:
        raise ValueError("ese modelo no es de los que se ofrecen")
    if (desde or hasta) and (not (_HORA.match(desde) and _HORA.match(hasta)) or desde == hasta):
        raise ValueError("pon a qué hora empieza y a qué hora acaba")
    if not como and reuniones.ajustes_rotos():
        raise ValueError("elige también quién hace el resumen")
    cambios: dict = {"horario": {"desde": desde, "hasta": hasta} if desde else None}
    # El que ya estaba en uso sin elegirlo se queda sin elegir.
    if whisper_ and whisper_ != whisper():
        cambios["whisper"] = whisper_
    dicho = "Guardado: vale para las siguientes."
    if como:
        _validar_resumen(como, ollama)
        leia = lee_el_secretario()
        # Sólo en el paso: la casilla venía marcada y nadie la eligió. Quien
        # la marque después de esto lo hace a propósito, y se respeta.
        if resumen() == "anthropic" and como != "anthropic" and leia:
            secretario = False
            dicho += (" También quité la casilla del secretario, que trabaja con Claude: si quieres que siga leyendo las "
                      "que resumió Claude, márcala otra vez.")
        elif secretario and not leia:
            dicho += (" El secretario leerá también las que resumió Claude mientras estuvo quitada; las que se quedaron "
                      "aquí, no.")
        elif leia and not secretario:
            dicho += " El secretario ya no lee ninguna que no le permitas; lo que ya leyó se queda en su memoria."
        cambios |= {"resumen": None if como == "anthropic" else como, "ollama": ollama if como == "local" else None,
                    "secretario_lee": None if secretario else False}
    reuniones.ajustar(de_cero=True, **cambios)
    return dicho


def espera_hora() -> str | None:
    """A qué hora empezará lo que espera, o None si ya puede."""
    return None if toca_ahora() else horario()["desde"]


# ── lo que usan los demás ──

def entorno() -> dict[str, str]:
    """Lo elegido, para el proceso que transcribe. Vacío si no se eligió nada."""
    elegido, como = reuniones.ajuste("whisper"), resumen()
    return {**({"REUNIONES_WHISPER": elegido} if elegido in MODELOS else {}),
            **({"REUNIONES_RESUMEN": como} if como != "anthropic" else {}),
            **({"REUNIONES_OLLAMA_MODELO": str(reuniones.ajuste("ollama") or "")} if como == "local" else {})}


def para_la_pantalla(lista: list[dict]) -> dict:
    medidas = _medidas(lista)
    # Lo que se vio la última vez manda sobre lo que hay: una GPU cuyo CUDA no
    # arranca transcribe por CPU sin decirlo.
    en = medidas[0]["en"] if medidas else ("gpu" if _gpu_mb() else "cpu")
    actual, mejor = whisper(), _recomendado(en)
    return {
        "actual": actual, "en": en, "gpu_sin_usar": en == "cpu" and _gpu_mb() > 0,
        "nombre": MODELOS.get(actual, {}).get("nombre", actual),
        "modelos": [{"id": k, "nombre": m["nombre"], "nota": m["nota"], "pesa": m["pesa"], "recomendado": k == mejor,
                     "descargado": descargado(k), "tiempo": _tiempo(k, medidas, en)} for k, m in MODELOS.items()],
        "resumen": resumen(), "ollama": reuniones.ajuste("ollama"), "ollama_hay": modelos_ollama(),
        "lee_el_secretario": lee_el_secretario(), "impedimento": impedimento(), "rotos": reuniones.ajustes_rotos(),
        "horario": horario(), "espera_hora": espera_hora(),
    }
