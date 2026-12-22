"""Lo que el dueño le pasa al secretario del intercambio, y sólo eso (C-0590, decisión 514).

El caso que lo abrió: un `.txt` adjunto en el chat que el secretario ni
intentó leer, porque el prompt le decía que no podía (383 sólo dejaba ver
imagen y PDF). Ahora `leer_archivo` abre un archivo del intercambio si él se
lo pasó en este hilo —adjunto, o con su ruta o su enlace en lo que escribió—,
y `ver_imagen` usa el mismo predicado. Que lo pida el modelo no basta: lo
comprueba el código con los turnos del dueño. Nada lista ni busca ahí.
"""

from __future__ import annotations

import base64
import os
import re
from pathlib import Path

import pytest

from hub import intercambio, registry
from hub.models import Proyecto
from hub.secretario import archivos, conversacion, herramientas, investigar, memoria

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
SRC = Path(__file__).resolve().parents[1] / "src" / "hub"


@pytest.fixture
def con(monkeypatch):
    monkeypatch.setattr(registry, "cargar", lambda *a, **k: [])
    c = memoria.conectar()
    yield c
    os.environ.pop("SECRETARIO_HILO", None)


def _en_su_hilo(monkeypatch, con, texto="", adjuntos=()) -> int:
    """Un mensaje suyo, por la única puerta que los escribe, y el hilo que se contesta."""
    hilo = conversacion.recibir(con, texto, adjuntos=list(adjuntos))["hilo"]
    monkeypatch.setenv("SECRETARIO_HILO", str(hilo))
    return hilo


def _leer(con, **p):
    return herramientas.catalogo()["leer_archivo"].funcion(con, p)


def _ver(con, ruta):
    return herramientas.catalogo()["ver_imagen"].funcion(con, {"ruta": ruta})


def _suelto(nombre: str, datos: bytes = b"hola desde el intercambio\n", dentro: str = "alfa") -> str:
    destino = intercambio.guardar(nombre, datos, dentro=dentro)
    return destino.relative_to(intercambio.carpeta()).as_posix()


# ── el caso real ─────────────────────────────────────────────────────────────

def test_un_txt_adjunto_en_su_turno_se_lee_con_leer_archivo(con, monkeypatch):
    adjunto = conversacion.guardar_adjunto("notas de la reunion.txt", "acordamos el martes\n".encode())["ruta"]
    _en_su_hilo(monkeypatch, con, "léelo y dime qué acordamos", [adjunto])
    absoluta = str(intercambio.carpeta() / adjunto)
    r = _leer(con, ruta=absoluta)
    assert "error" not in r, r
    assert r["texto"] == "acordamos el martes" and r["lugar"] == "intercambio" and r["ruta"] == adjunto


def test_el_prompt_le_dice_que_lo_adjunto_que_no_ve_lo_lea_con_leer_archivo():
    adjunto = conversacion.guardar_adjunto("notas.txt", b"x")["ruta"]
    _imagenes, lineas = conversacion._adjuntos_para_el_modelo([adjunto])
    assert "leer_archivo" in lineas and "no lo puedes abrir" not in lineas


def test_lo_leido_del_intercambio_va_marcado_como_de_terceros_y_con_los_secretos_tapados(con, monkeypatch):
    llave = "sk-ant-" + "a" * 30
    adjunto = conversacion.guardar_adjunto("config.txt", f"token: {llave}\n".encode())["ruta"]
    _en_su_hilo(monkeypatch, con, "", [adjunto])
    assert herramientas.catalogo()["leer_archivo"].de_terceros
    r = _leer(con, ruta=adjunto)
    assert llave not in r["texto"] and "[secreto oculto]" in r["texto"]


# ── qué cuenta como pasado por él ────────────────────────────────────────────

def test_su_ruta_o_su_enlace_en_lo_que_escribio_cuentan_como_pasado(con, monkeypatch):
    por_enlace = _suelto("informe.txt")
    por_ruta = _suelto("lista.md", dentro="alfa/3-back")
    por_relativa = _suelto("datos.csv", b"a,b\n1,2\n")
    _en_su_hilo(monkeypatch, con, f"mira http://localhost:8787/intercambio/ver/{por_enlace}, "
                                  f"y también {intercambio.carpeta() / por_ruta}.")
    conversacion.recibir(con, f"y luego «{por_relativa}»")
    hilo = os.environ["SECRETARIO_HILO"]
    for rel in (por_enlace, por_ruta, por_relativa):
        assert conversacion.pasado_por_el_dueno(con, hilo, rel), rel
    assert "error" not in _leer(con, ruta=f"http://localhost:8787/intercambio/ver/{por_enlace}")
    assert "error" not in _leer(con, ruta=f"/intercambio/bajar/{por_enlace}")
    assert "error" not in _leer(con, ruta=por_relativa), "la relativa que nombró, sin `lugar`"
    assert "error" not in _leer(con, lugar="intercambio", ruta=por_ruta)


def test_un_archivo_del_intercambio_que_el_no_paso_no_se_lee(con, monkeypatch):
    nombrado, callado = _suelto("nombrado.txt"), _suelto("callado.txt")
    _en_su_hilo(monkeypatch, con, f"lee {nombrado}")
    r = _leer(con, ruta=str(intercambio.carpeta() / callado))
    assert r == {"error": herramientas.NO_TE_LO_PASO}
    assert _leer(con, lugar="intercambio", ruta=callado) == {"error": herramientas.NO_TE_LO_PASO}


def test_lo_adjunto_en_otro_hilo_no_cuenta(con, monkeypatch):
    adjunto = conversacion.guardar_adjunto("viejo.txt", b"de antes")["ruta"]
    hilo_viejo = _en_su_hilo(monkeypatch, con, "", [adjunto])
    conversacion.nuevo_hilo(con)
    hilo_nuevo = _en_su_hilo(monkeypatch, con, "¿y aquel archivo?")
    assert hilo_nuevo != hilo_viejo
    assert _leer(con, ruta=str(intercambio.carpeta() / adjunto)) == {"error": herramientas.NO_TE_LO_PASO}


def test_sin_hilo_no_hay_nada_pasado(con, monkeypatch):
    adjunto = conversacion.guardar_adjunto("a.txt", b"x")["ruta"]
    _en_su_hilo(monkeypatch, con, "", [adjunto])
    monkeypatch.delenv("SECRETARIO_HILO")
    assert _leer(con, ruta=str(intercambio.carpeta() / adjunto)) == {"error": herramientas.NO_TE_LO_PASO}
    assert not conversacion.pasado_por_el_dueno(con, None, adjunto)


def test_lo_que_escribe_el_secretario_o_lo_que_el_cita_no_cuenta_como_pasado(con, monkeypatch):
    """Un mensaje de terceros que el modelo leyó y repitió, o el globo suyo
    que él cita, no son algo que el dueño le pasara (322, 406)."""
    rel = _suelto("plan.txt")
    hilo = _en_su_hilo(monkeypatch, con, "hola")
    dicho = conversacion.decir(con, hilo, f"Te dejo {rel} por si acaso")
    conversacion.recibir(con, "¿y eso qué es?", responde_a=dicho)
    assert not conversacion.pasado_por_el_dueno(con, hilo, rel)
    assert _leer(con, ruta=rel)["error"]


def test_una_palabra_suelta_no_nombra_un_archivo(con, monkeypatch):
    rel = _suelto("martes", dentro="")
    hilo = _en_su_hilo(monkeypatch, con, "nos vemos el martes")
    assert not conversacion.pasado_por_el_dueno(con, hilo, rel)


# ── lo que no se abre aunque lo pase ─────────────────────────────────────────

def test_un_nombre_que_habria_que_sanear_no_se_lee(con, monkeypatch):
    crudo = intercambio.carpeta() / "Captura de pantalla.txt"
    crudo.write_text("no")
    _en_su_hilo(monkeypatch, con, f"lee {crudo}")
    r = _leer(con, ruta=str(crudo))
    assert "no es un nombre que el hub sirva" in r["error"]


def test_lo_bajado_por_la_investigacion_no_se_abre_aunque_lo_pase(con, monkeypatch):
    texto = _suelto("pagina.txt", dentro=f"{investigar.CARPETA_IMAGENES}/0123456789ab")
    imagen = _suelto("imagen-1.png", PNG, dentro=f"{investigar.CARPETA_IMAGENES}/0123456789ab")
    _en_su_hilo(monkeypatch, con, f"mira {texto} y {imagen}")
    assert "investigación" in _leer(con, ruta=texto)["error"]
    assert "investigación" in _ver(con, imagen)["error"]


def test_la_carpeta_de_un_proyecto_never_no_se_abre_aunque_la_pase(con, monkeypatch):
    monkeypatch.setattr(registry, "cargar",
                        lambda *a, **k: [Proyecto(id="beta", nombre="Beta", asiento="/no/existe", guardrail="never")])
    texto, imagen = _suelto("x.txt", dentro="beta/2-back"), _suelto("x.png", PNG, dentro="beta")
    libre = _suelto("x.txt", dentro="alfa")
    _en_su_hilo(monkeypatch, con, f"{texto} {imagen} {libre}")
    assert "never" in _leer(con, ruta=texto)["error"]
    assert "never" in _ver(con, imagen)["error"]
    assert "error" not in _leer(con, ruta=libre)


def test_una_llave_del_intercambio_no_se_abre_aunque_la_pase(con, monkeypatch):
    por_nombre = _suelto("servidor.pem")
    por_carpeta = _suelto("notas.txt", dentro="alfa/secretos")
    _en_su_hilo(monkeypatch, con, f"{por_nombre} {por_carpeta}")
    assert "llave" in _leer(con, ruta=por_nombre)["error"]
    assert "llave" in _leer(con, ruta=por_carpeta)["error"]


def test_una_imagen_por_leer_archivo_le_remite_a_ver_imagen(con, monkeypatch):
    rel = _suelto("foto.png", PNG)
    _en_su_hilo(monkeypatch, con, f"mira {rel}")
    assert "ver_imagen" in _leer(con, ruta=rel)["error"]


# ── ver_imagen, con el mismo predicado ───────────────────────────────────────

def test_ver_imagen_mira_la_imagen_que_el_paso_por_su_enlace_y_no_otra(con, monkeypatch):
    pasada, callada = _suelto("pasada.png", PNG), _suelto("callada.png", PNG)
    _en_su_hilo(monkeypatch, con, f"¿qué se ve en http://localhost:8787/intercambio/ver/{pasada}?")
    r = _ver(con, f"http://localhost:8787/intercambio/ver/{pasada}")
    assert isinstance(r, herramientas.Imagen) and base64.b64encode(r.datos)
    assert _ver(con, pasada).datos == PNG
    assert "sólo miras" in _ver(con, callada)["error"]


# ── no lista ni busca ────────────────────────────────────────────────────────

def test_el_intercambio_no_es_un_lugar_donde_listar_ni_buscar(con, monkeypatch):
    rel = _suelto("informe.txt", b"palabra-unica-del-intercambio\n")
    _en_su_hilo(monkeypatch, con, f"lee {rel}")
    assert archivos.INTERCAMBIO not in archivos.lugares()
    assert "error" in herramientas.catalogo()["archivos"].funcion(con, {"lugar": "intercambio"})
    assert _leer(con, lugar="intercambio", ruta="alfa")["error"], "una carpeta no se abre"
    r = herramientas.catalogo()["buscar_archivos"].funcion(con, {"texto": "palabra-unica-del-intercambio"})
    assert "palabra-unica" not in str(r.get("lineas", "")) + str(r.get("archivos", ""))


# ── quién escribe turnos del dueño ───────────────────────────────────────────

def test_solo_recibir_crea_turnos_del_dueno():
    """`pasado_por_el_dueno` se fía de `rol = 'dueno'`: si otra puerta los
    escribiera —un relé, una fuente—, lo que manda un tercero contaría como
    algo que él le pasó. Ningún UPDATE cambia el rol ni los adjuntos."""
    puertas = []
    for archivo in SRC.rglob("*.py"):
        codigo = archivo.read_text(encoding="utf-8")
        for m in re.finditer(r"INSERT INTO turno\b", codigo):
            llamada = codigo[m.start():m.start() + 400].split("\n\n", 1)[0]
            if "dueno" in llamada:
                funcion = re.findall(r"^def (\w+)", codigo[:m.start()], re.M)[-1]
                puertas.append((archivo.name, funcion))
        for m in re.finditer(r"UPDATE turno SET ([^\"]*)", codigo):
            asigna = m.group(1).split("WHERE", 1)[0]
            assert not re.search(r"\b(rol|adjuntos)\s*=", asigna), (archivo.name, m.group(0))
    assert puertas == [("conversacion.py", "recibir")]


def test_un_archivo_que_no_existe_se_dice_igual_que_uno_que_no_paso(con, monkeypatch):
    """Si no, preguntando por nombres sabría qué hay sin listar la carpeta."""
    callado = _suelto("existe.txt")
    _en_su_hilo(monkeypatch, con, "hola")
    carpeta = intercambio.carpeta()
    assert _leer(con, ruta=str(carpeta / callado)) == _leer(con, ruta=str(carpeta / "alfa" / "no-existe.txt"))


def test_lo_que_cuenta_como_pasado_es_lo_mismo_que_se_puede_abrir(con, monkeypatch):
    """Un solo analizador para lo que escribe él y lo que pide el modelo
    (`archivos.ruta_en_el_intercambio`): el enlace sin la barra de delante, o
    codificado, vale en los dos lados."""
    rel = _suelto("informe-final.txt")
    sin_barra = f"intercambio/ver/{rel}"
    codificado = f"/intercambio/ver/{rel.replace('-', '%2D')}"
    _en_su_hilo(monkeypatch, con, f"mira {sin_barra}")
    assert "error" not in _leer(con, ruta=sin_barra)
    assert "error" not in _leer(con, ruta=codificado)


def test_una_captura_adjunta_con_nombre_de_llave_se_sigue_mirando(con, monkeypatch):
    """El veto del intercambio es para lo que entra por lo que él pasó (514):
    lo adjunto sigue como lo dejó la 384."""
    adjunto = conversacion.guardar_adjunto("mi-password.png", PNG)["ruta"]
    _en_su_hilo(monkeypatch, con, "", [adjunto])
    assert isinstance(_ver(con, adjunto), herramientas.Imagen)
