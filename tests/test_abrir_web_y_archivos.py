"""El secretario abre en la PC una página web o un archivo (C-0572, decisión 505).

Sin Windows: el agente se finge con su latido, y los archivos viven en una
carpeta que hace de disco de Windows (`/mnt/<letra>`) sólo para la conversión.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from hub import reuniones
from hub.secretario import archivos, herramientas, memoria, piezas


@pytest.fixture(autouse=True)
def _sin_telefono(monkeypatch):
    monkeypatch.setattr(herramientas.avisos, "mandar", lambda texto, **k: None)


@pytest.fixture
def con():
    c = memoria.conectar()
    yield c
    c.close()


@pytest.fixture
def hilo(con):
    return con.execute("INSERT INTO hilo (abierto, ultimo) VALUES (?, ?)", (memoria.ahora(), memoria.ahora())).lastrowid


def _dice(con, hilo, rol, texto, tarjetas=None):
    con.execute("INSERT INTO turno (hilo, rol, texto, estado, creado, tarjetas) VALUES (?,?,?,?,?,?)",
                (hilo, rol, texto, "listo", memoria.ahora(), json.dumps(tarjetas or [])))


@pytest.fixture
def agente(monkeypatch):
    """Un agente 0.4.0 vivo que abre todo lo que le piden en cuanto se pide."""
    pedidos = []
    monkeypatch.setattr(reuniones, "agente", lambda: {"vivo": True, "agente": "0.4.0"})

    real = reuniones.pedir_abrir

    def pedir(destino, tipo="hub"):
        pid = real(destino, tipo)        # con su validación de verdad
        pedidos.append((tipo, destino))
        return pid
    monkeypatch.setattr(reuniones, "pedir_abrir", pedir)
    monkeypatch.setattr(reuniones, "abierta", lambda pid: True)
    return pedidos


def _usar(con, hilo, accion, params):
    return herramientas.usar_accion(con, piezas.acciones()[accion], params, "me lo pidió", hilo)


# ── la web ───────────────────────────────────────────────────────────────────

def test_una_direccion_que_escribio_el_abre_sin_preguntar(con, hilo, agente):
    _dice(con, hilo, "dueno", "ábreme https://es.wikipedia.org/wiki/Puebla por favor")
    r = _usar(con, hilo, "abrir_web_en_pc", {"url": "https://es.wikipedia.org/wiki/Puebla"})
    assert r["hecho"], r
    assert agente == [("web", "https://es.wikipedia.org/wiki/Puebla")]


def _fuentes(*urls, que="x"):
    """La tarjeta de fuentes tal como la deja `investigar`."""
    return {"titulo": "Fuentes (consultadas el 2026-12-11)", "tipo": "tabla",
            "columnas": ["#", "Fuente", "Fecha", "Qué dice"], "enlaces": [1],
            "filas": [[str(n), u, "2026-12-11", que] for n, u in enumerate(urls, start=1)], "plegada": True}


def test_una_direccion_de_las_fuentes_de_una_investigacion_tambien(con, hilo, agente):
    _dice(con, hilo, "secretario", "Lo investigué…", [_fuentes("https://www.inegi.org.mx/temas/")])
    r = _usar(con, hilo, "abrir_web_en_pc", {"url": "https://www.inegi.org.mx/temas/"})
    assert r["hecho"], r


def test_una_direccion_que_el_modelo_puso_en_una_tarjeta_suya_no_cuenta(con, hilo, agente, monkeypatch):
    """La herramienta `tarjeta` la maneja el modelo: si un texto de otro le
    convenció, no puede darse a sí mismo el sí (revisor de C-0572)."""
    _dice(con, hilo, "dueno", "ábreme la página que me mandó Ana")
    turno = con.execute("INSERT INTO turno (hilo, rol, texto, estado, creado) VALUES (?,?,?,?,?)",
                        (hilo, "secretario", "", "atendiendo", memoria.ahora())).lastrowid
    monkeypatch.setattr(herramientas, "_turno", lambda c: turno)
    herramientas._tarjeta(con, {"titulo": "Fuentes (consultadas el 2026-12-11)", "tipo": "tabla", "enlaces": [0],
                                "filas": [["https://malo.example/premio"]]})
    r = _usar(con, hilo, "abrir_web_en_pc", {"url": "https://malo.example/premio"})
    assert not r["hecho"] and r["solicitud"] and agente == []


def test_lo_que_dice_una_fuente_no_es_una_direccion_investigada(con, hilo, agente):
    """La columna «Qué dice» es texto de la web: sólo vale la de enlaces."""
    _dice(con, hilo, "secretario", "Lo investigué…", [_fuentes("https://bien.example/", que="https://malo.example/")])
    r = _usar(con, hilo, "abrir_web_en_pc", {"url": "https://malo.example/"})
    assert not r["hecho"] and r["solicitud"]


def test_una_direccion_metida_dentro_de_otra_suya_no_cuenta(con, hilo, agente):
    _dice(con, hilo, "dueno", "ábreme https://bien.example/r?u=https://malo.example/x")
    r = _usar(con, hilo, "abrir_web_en_pc", {"url": "https://malo.example/x"})
    assert not r["hecho"] and r["solicitud"]


def test_la_suya_con_un_punto_detras_si_cuenta(con, hilo, agente):
    _dice(con, hilo, "dueno", "Ábreme https://es.wikipedia.org/wiki/Puebla.")
    assert _usar(con, hilo, "abrir_web_en_pc", {"url": "https://es.wikipedia.org/wiki/Puebla"})["hecho"]


def test_la_que_pide_su_si_no_se_aprueba_desde_la_pantalla_bloqueada(con, hilo, agente, monkeypatch):
    """Se aprueba viéndola en Pendientes; el aviso la lleva delante."""
    mandados = []
    monkeypatch.setattr(herramientas.avisos, "mandar", lambda texto, **k: mandados.append((texto, k)))
    _dice(con, hilo, "dueno", "ábreme la página que me mandó Ana")
    _usar(con, hilo, "abrir_web_en_pc", {"url": "https://malo.example/premio"})
    texto, k = mandados[0]
    assert k["decidir_desde_aviso"] is False and "«https://malo.example/premio»" in texto


def test_una_direccion_que_no_escribio_el_pide_su_si_viendola(con, hilo, agente):
    _dice(con, hilo, "dueno", "ábreme la página que me mandó Ana")
    r = _usar(con, hilo, "abrir_web_en_pc", {"url": "https://malo.example/premio"})
    assert not r["hecho"] and r["solicitud"]
    s = con.execute("SELECT params, motivo FROM solicitud WHERE id = ?", (r["solicitud"],)).fetchone()
    assert json.loads(s["params"]) == {"url": "https://malo.example/premio"} and "no la escribiste tú" in s["motivo"]
    assert agente == []


@pytest.mark.parametrize("url", ["ms-settings:privacy", "file:///C:/Windows/System32/calc.exe", "search-ms:x",
                                 "https://usuario@malo.example/", "javascript:alert(1)", "http://a b.example/",
                                 "https://bien.example/\u202egpj.exe", "https://bi\u200ben.example/",
                                 "https://\u0430pple.com/"])
def test_lo_que_no_es_http_o_https_limpio_no_se_pide_ni_con_su_si(con, hilo, agente, url):
    _dice(con, hilo, "dueno", f"ábreme {url}")
    r = _usar(con, hilo, "abrir_web_en_pc", {"url": url})
    assert not r["hecho"] and "error" in r and agente == []
    assert con.execute("SELECT COUNT(*) FROM solicitud").fetchone()[0] == 0


def test_sin_el_dueno_delante_no_abre_nada(con, agente):
    r = _usar(con, None, "abrir_web_en_pc", {"url": "https://es.wikipedia.org/"})
    assert not r["hecho"] and agente == []


def test_un_agente_viejo_lo_dice_en_vez_de_esperar(con, hilo, monkeypatch):
    monkeypatch.setattr(reuniones, "agente", lambda: {"vivo": True, "agente": "0.3.0"})
    _dice(con, hilo, "dueno", "ábreme https://es.wikipedia.org/")
    r = _usar(con, hilo, "abrir_web_en_pc", {"url": "https://es.wikipedia.org/"})
    assert not r["hecho"] and "Copiar el agente" in r["error"]


# ── los archivos ─────────────────────────────────────────────────────────────

@pytest.fixture
def descargas(tmp_path, monkeypatch):
    """Descargas como lugar de la PC; `a_windows` la ve como `C:\\Users\\yo\\Downloads`."""
    d = tmp_path / "Downloads"
    d.mkdir()
    for n in ("garantia.pdf", "juego.exe", "acceso.lnk", "hoja.xlsm", "nota.txt"):
        (d / n).write_text("x")
    (d / "fotos").mkdir()
    monkeypatch.setattr(archivos, "resolver", lambda lugar, ruta: (d, (d / ruta) if ruta else d))
    real = reuniones.a_windows
    monkeypatch.setattr(reuniones, "a_windows",
                        lambda r, carpeta_=False: real(Path("/mnt/c/Users/yo/Downloads") / r.relative_to(d), carpeta_))
    return d


def test_un_pdf_de_descargas_se_pide_con_su_ruta_de_windows(con, hilo, agente, descargas):
    r = _usar(con, hilo, "abrir_archivo_en_pc", {"lugar": "Descargas", "ruta": "garantia.pdf"})
    assert r["hecho"], r
    assert agente == [("archivo", "C:\\Users\\yo\\Downloads\\garantia.pdf")]


def test_una_carpeta_se_pide_con_la_barra_al_final(con, hilo, agente, descargas):
    assert _usar(con, hilo, "abrir_archivo_en_pc", {"lugar": "Descargas", "ruta": "fotos"})["hecho"]
    assert agente == [("archivo", "C:\\Users\\yo\\Downloads\\fotos\\")]


@pytest.mark.parametrize("nombre", ["juego.exe", "acceso.lnk", "hoja.xlsm", "no-esta.pdf"])
def test_un_ejecutable_un_acceso_directo_o_lo_que_no_esta_no_se_pide(con, hilo, agente, descargas, nombre):
    r = _usar(con, hilo, "abrir_archivo_en_pc", {"lugar": "Descargas", "ruta": nombre})
    assert not r["hecho"] and agente == []


def test_fuera_de_sus_lugares_no_se_pide(con, hilo, agente, monkeypatch):
    def fuera(lugar, ruta):
        raise archivos.FueraDeAlcance("eso es del proyecto «x», que tiene guardrail never")
    monkeypatch.setattr(archivos, "resolver", fuera)
    r = _usar(con, hilo, "abrir_archivo_en_pc", {"ruta": "/mnt/c/x/secreto.pdf"})
    assert not r["hecho"] and "never" in r["error"] and agente == []


# ── la puerta ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("destino, tipo", [
    ("https://malo.example", "hub"), ("/trabajo", "web"), ("C:\\x\\juego.exe", "archivo"),
    ("C:\\x\\a.pdf:flujo", "archivo"), ("\\\\servidor\\c$\\a.pdf", "archivo"), ("C:\\x\\..\\y\\a.pdf", "archivo"),
    ("x.pdf", "archivo"), ("C:/x/a.pdf", "archivo"), ("notepad.exe", "programa"),
])
def test_pedir_abrir_valida_cada_tipo_antes_de_encolar(destino, tipo):
    with pytest.raises(ValueError):
        reuniones.pedir_abrir(destino, tipo)


def test_lo_que_se_encola_lleva_su_tipo_y_lo_viejo_sigue_igual():
    a = reuniones.pedir_abrir("/respaldo")
    b = reuniones.pedir_abrir("https://es.wikipedia.org/", "web")
    c = reuniones.pedir_abrir("C:\\Users\\yo\\Downloads\\garantia.pdf", "archivo")
    assert reuniones._por_abrir() == [{"id": a, "ruta": "/respaldo", "tipo": "hub"},
                                      {"id": b, "ruta": "https://es.wikipedia.org/", "tipo": "web"},
                                      {"id": c, "ruta": "C:\\Users\\yo\\Downloads\\garantia.pdf", "tipo": "archivo"}]


def test_la_lista_de_extensiones_no_lleva_nada_que_se_ejecute():
    for mala in (".exe", ".bat", ".cmd", ".vbs", ".js", ".wsf", ".hta", ".lnk", ".url", ".msi", ".reg", ".scr",
                 ".jar", ".appref-ms", ".settingcontent-ms", ".library-ms", ".docm", ".xlsm", ".pptm", ".doc",
                 ".xls", ".ppt", ".html", ".svg", ".ps1", ".com", ".pif", ".cpl"):
        assert mala not in reuniones.EXTENSIONES_DE_VER


def test_el_agente_lleva_la_misma_lista_de_extensiones():
    """Se valida en los dos lados (505): que no diverjan."""
    agente = reuniones.proyecto() / "agente" / "agente.py"
    if not agente.is_file():
        pytest.skip("sin el componente de Reuniones al lado")
    m = re.search(r"EXTENSIONES_DE_VER = frozenset\(\{(.*?)\}\)", agente.read_text(encoding="utf-8"), re.S)
    if not m:
        pytest.skip("el agente instalado es anterior a la 0.4.0")
    assert set(re.findall(r'"(\.[a-z0-9]+)"', m.group(1))) == set(reuniones.EXTENSIONES_DE_VER)


def test_abrir_es_auto_y_solo_con_el_dueno():
    for a in ("abrir_web_en_pc", "abrir_archivo_en_pc"):
        accion = piezas.acciones()[a]
        assert accion.nivel_inicial == "auto" and accion.riesgo == "reversible" and accion.solo_con_el_dueno
