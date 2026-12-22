"""El guardrail de un proyecto se cambia con un botón en su pantalla (C-0588, decisión 515).

La regla dura 7 dice que `never` es nunca y que primero se cambia el
guardrail; hasta ahora eso sólo se podía hacer editando `projects.yml` a mano.
El botón edita sólo la línea `guardrail:`, y sólo si sigue siendo el nivel que
el dueño vio. Aflojar se hace desde la PC; apretar, desde donde sea; pasar a
`auto` pide dos confirmaciones. Y nada que actúe solo lo puede llamar.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from fastapi.testclient import TestClient

from arnes_js import ejecutar, script_de
from hub import api, db, orquestador, registry, web

REGISTRO = """\
# Mi registro: los comentarios son míos y se quedan.
proyectos:
  - id: uno   # el primero
    nombre: "Uno: con dos puntos"
    guardrail: 'never'  # hasta que lo diga yo
    status: activo
    raro_que_nadie_conoce: {a: 1, b: [x, y]}
  # comentario entre bloques
  - nombre: Dos
    id: dos
    nota: >
      una nota en
      varias líneas

conexiones:
  - alias: algo   # al final, intacta
"""


@pytest.fixture
def registro(tmp_path) -> Path:
    ruta = tmp_path / "projects.yml"
    ruta.write_text(REGISTRO, encoding="utf-8")
    return ruta


def _lineas_distintas(antes: str, despues: str) -> list[tuple[str, str]]:
    a, d = antes.splitlines(keepends=True), despues.splitlines(keepends=True)
    assert len(a) == len(d)
    return [(x, y) for x, y in zip(a, d) if x != y]


# ── La puerta: registry.poner_guardrail ──────────────────────────────────────


def test_cambia_solo_la_linea_guardrail_y_respeta_el_resto(registro):
    registry.poner_guardrail("uno", "ask", de="never", ruta=registro)

    assert _lineas_distintas(REGISTRO, registro.read_text(encoding="utf-8")) == [
        ("    guardrail: 'never'  # hasta que lo diga yo\n",
         "    guardrail: ask  # hasta que lo diga yo\n"),
    ]
    assert next(p for p in registry.cargar(registro) if p.id == "uno").guardrail == "ask"


def test_una_entrada_sin_guardrail_recibe_la_linea_bajo_el_id(registro):
    """Sin la línea rige `ask`: es el `de` que vio el dueño."""
    registry.poner_guardrail("dos", "never", de="ask", ruta=registro)

    nuevo = registro.read_text(encoding="utf-8").splitlines(keepends=True)
    viejo = REGISTRO.splitlines(keepends=True)
    i = viejo.index("    id: dos\n")
    assert nuevo[i + 1] == "    guardrail: never\n"
    assert nuevo[: i + 1] + nuevo[i + 2:] == viejo


def test_no_escribe_si_el_nivel_ya_no_es_el_que_vio_el_dueno(registro):
    """Lo vio en `ask` (otra pestaña, un índice atrasado) y el YAML dice `never`:
    su sí era a otra cosa."""
    with pytest.raises(registry.YamlInvalido, match="ya no es «ask» sino «never»"):
        registry.poner_guardrail("uno", "auto", de="ask", ruta=registro)
    assert registro.read_text(encoding="utf-8") == REGISTRO


def test_el_mismo_nivel_no_reescribe_el_archivo(registro):
    antes = registro.stat()
    registry.poner_guardrail("uno", "never", de="never", ruta=registro)

    assert registro.read_text(encoding="utf-8") == REGISTRO
    assert registro.stat().st_ino == antes.st_ino


def test_un_nivel_que_no_existe_no_se_escribe(registro):
    for nivel, de in (("siempre", "never"), ("ask", "quiza")):
        with pytest.raises(registry.YamlInvalido, match="no es un guardrail"):
            registry.poner_guardrail("uno", nivel, de=de, ruta=registro)  # type: ignore[arg-type]
    assert registro.read_text(encoding="utf-8") == REGISTRO


@pytest.mark.parametrize("roto", [
    "proyectos:\n  - id: uno\n    nombre: [sin cerrar\n",
    "proyectos:\n  - id: uno\n    guardrail: never\n    guardrail: auto\n",
])
def test_un_registro_ilegible_no_se_pisa(tmp_path, roto):
    ruta = tmp_path / "projects.yml"
    ruta.write_text(roto, encoding="utf-8")

    with pytest.raises(registry.YamlInvalido):
        registry.poner_guardrail("uno", "ask", de="never", ruta=ruta)
    assert ruta.read_text(encoding="utf-8") == roto


def test_un_guardrail_compartido_por_alias_no_se_reescribe(tmp_path):
    """Cortar por las marcas de un alias cambiaría el guardrail de OTRO proyecto."""
    texto = ("proyectos:\n  - id: a\n    guardrail: &g never\n"
             "  - id: b\n    guardrail: *g\n")
    ruta = tmp_path / "projects.yml"
    ruta.write_text(texto, encoding="utf-8")

    for pid in ("a", "b"):
        with pytest.raises(registry.YamlInvalido):
            registry.poner_guardrail(pid, "ask", de="never", ruta=ruta)
    assert ruta.read_text(encoding="utf-8") == texto


def test_poner_estado_sigue_igual_tras_extraer_poner_campo(registro):
    """Archivar (C-0567) pasa por la misma costura: una línea, y el guardrail intacto."""
    registry.poner_estado("uno", "archivado", registro)

    assert _lineas_distintas(REGISTRO, registro.read_text(encoding="utf-8")) == [
        ("    status: activo\n", "    status: archivado\n"),
    ]
    uno = next(p for p in registry.cargar(registro) if p.id == "uno")
    assert (uno.status, uno.guardrail) == ("archivado", "never")


def test_solo_la_web_llama_a_poner_guardrail():
    """Ni el secretario, ni el orquestador, ni el MCP (`api.py`), ni el asistente:
    algo que actúa solo no se afloja la cerradura a sí mismo."""
    raiz = Path(registry.__file__).parent
    quienes = sorted(
        str(f.relative_to(raiz)) for f in raiz.rglob("*.py")
        if f.name != "registry.py"
        and re.search(r"\bponer_guardrail\b", f.read_text(encoding="utf-8"))
    )
    assert quienes == ["web.py"]


# ── Por la web ────────────────────────────────────────────────────────────────


@pytest.fixture
def cliente():
    return TestClient(web.app)


@pytest.fixture
def con():
    c = db.abrir()
    yield c
    c.close()


@pytest.fixture
def vetado(con, tmp_path):
    asiento = tmp_path / "vetado"
    asiento.mkdir()
    registry.añadir_proyecto({"id": "vetado", "nombre": "Vetado", "asiento": str(asiento),
                              "guardrail": "never"})
    registry.sincronizar(con, registry.cargar())
    return asiento


def _destino(r) -> tuple[str, str]:
    assert r.status_code == 303, (r.status_code, r.text[:300])
    partes = urlsplit(r.headers["location"])
    return partes.path, unquote(parse_qs(partes.query).get("aviso", [""])[0])


def _yml() -> str:
    from hub import config
    return config.projects_yml().read_text(encoding="utf-8")


def test_tras_cambiarlo_el_orquestador_ve_el_nivel_nuevo(cliente, con, vetado):
    """El orquestador lee el índice, no el YAML: sin reindexar seguiría en `never`."""
    assert orquestador.guardrail_de(con, "vetado") == "never"

    r = cliente.post("/proyecto/vetado/guardrail", data={"nivel": "ask", "de": "never"},
                     follow_redirects=False)

    camino, aviso = _destino(r)
    assert camino == "/proyecto/vetado" and "de «Nunca» a «Te pregunta»" in aviso
    assert orquestador.guardrail_de(con, "vetado") == "ask"
    assert api.obtener_proyecto(con, "vetado")["guardrail"] == "ask"


def test_aflojar_desde_un_aparato_remoto_se_rechaza(cliente, con, vetado, monkeypatch):
    """El teléfono perdido (decisión 160): estar dado de alta no basta para aflojar."""
    monkeypatch.setattr(web, "_desde_casa", lambda request: False)
    antes = _yml()

    for nivel, de in (("ask", "never"), ("auto", "never")):
        r = cliente.post("/proyecto/vetado/guardrail",
                         data={"nivel": nivel, "de": de, "seguro": "auto"},
                         follow_redirects=False)
        assert "sólo se hace desde la PC del hub" in _destino(r)[1]
    assert _yml() == antes
    assert orquestador.guardrail_de(con, "vetado") == "never"


def test_apretar_desde_un_aparato_remoto_se_acepta(cliente, con, vetado, monkeypatch):
    registry.poner_guardrail("vetado", "auto", de="never")
    registry.sincronizar(con, registry.cargar())
    monkeypatch.setattr(web, "_desde_casa", lambda request: False)

    r = cliente.post("/proyecto/vetado/guardrail", data={"nivel": "ask", "de": "auto"},
                     follow_redirects=False)
    assert "de «Lo hace solo» a «Te pregunta»" in _destino(r)[1]
    r = cliente.post("/proyecto/vetado/guardrail", data={"nivel": "never", "de": "ask"},
                     follow_redirects=False)
    assert "de «Te pregunta» a «Nunca»" in _destino(r)[1]
    assert orquestador.guardrail_de(con, "vetado") == "never"


def test_pasar_a_auto_sin_la_segunda_confirmacion_no_cambia_nada(cliente, con, vetado):
    antes = _yml()
    r = cliente.post("/proyecto/vetado/guardrail", data={"nivel": "auto", "de": "never"},
                     follow_redirects=False)

    assert "pide las dos confirmaciones" in _destino(r)[1]
    assert _yml() == antes

    r = cliente.post("/proyecto/vetado/guardrail",
                     data={"nivel": "auto", "de": "never", "seguro": "auto"},
                     follow_redirects=False)
    assert "de «Nunca» a «Lo hace solo»" in _destino(r)[1]
    assert orquestador.guardrail_de(con, "vetado") == "auto"


def test_si_el_nivel_cambio_mientras_miraba_la_web_lo_dice_y_no_escribe(cliente, con, vetado):
    antes = _yml()
    r = cliente.post("/proyecto/vetado/guardrail", data={"nivel": "auto", "de": "ask",
                                                         "seguro": "auto"},
                     follow_redirects=False)

    assert "ya no es «ask» sino «never»" in _destino(r)[1]
    assert _yml() == antes


def test_un_nivel_desconocido_no_cambia_nada(cliente, con, vetado):
    antes = _yml()
    r = cliente.post("/proyecto/vetado/guardrail", data={"nivel": "todo", "de": "never"},
                     follow_redirects=False)

    assert "no se ha cambiado nada" in _destino(r)[1]
    assert _yml() == antes


def test_si_no_se_puede_reindexar_lo_dice_y_no_se_va_solo(cliente, con, vetado, monkeypatch):
    def falla(*_a, **_k):
        raise registry.YamlInvalido("índice bloqueado")
    monkeypatch.setattr(registry, "sincronizar", falla)

    r = cliente.post("/proyecto/vetado/guardrail", data={"nivel": "ask", "de": "never"},
                     follow_redirects=False)

    aviso = _destino(r)[1]
    assert "no se pudo reindexar" in aviso and "sigue viendo «Nunca»" in aviso
    assert "fugaz" not in r.headers["location"]


def test_una_web_ajena_no_puede_cambiarlo(cliente, con, vetado):
    antes = _yml()
    r = cliente.post("/proyecto/vetado/guardrail", data={"nivel": "ask", "de": "never"},
                     headers={"Origin": "https://sitio-malicioso.example"},
                     follow_redirects=False)

    assert r.status_code == 403
    assert _yml() == antes


def test_la_pantalla_ofrece_cada_nivel_y_auto_con_dos_preguntas(cliente, vetado):
    html = cliente.get("/proyecto/vetado").text

    assert 'action="/proyecto/vetado/guardrail"' in html
    assert 'name="de" value="never"' in html
    assert 'value="ask"' in html and 'value="auto"' in html
    assert "data-segunda=" in html


def test_desde_fuera_la_pantalla_solo_ofrece_apretar(cliente, con, vetado, monkeypatch):
    monkeypatch.setattr(web, "_desde_casa", lambda request: False)
    html = cliente.get("/proyecto/vetado").text
    assert 'name="nivel"' not in html
    assert "Aflojarlo sólo se puede desde la PC del hub." in html

    registry.poner_guardrail("vetado", "ask", de="never")
    registry.sincronizar(con, registry.cargar())
    html = cliente.get("/proyecto/vetado").text
    assert 'name="nivel" value="never"' in html
    assert 'value="auto"' not in html and "data-segunda=" not in html


# ── El JavaScript de las dos preguntas, ejecutado ─────────────────────────────

CONTEXTO = {
    "p": {"id": "demo", "nombre": "Demo", "dominio": "personal", "status": "activo",
          "guardrail": "never", "estado_ref": None, "rutas": [], "asiento": "/tmp/demo"},
    "slots": [], "paneles": [], "archivados": False, "desde_casa": True,
    "niveles_guardrail": ["never", "ask", "auto"],
    "estado": None,
    "capa": {"presente": False, "carpeta": None, "version": None, "tiene_project": False,
             "tiene_capabilities": False, "al_dia": False, "prompt_sembrar": "x"},
    "repos": [], "servicios": {"contenedores": [], "total": 0, "vivos": 0,
                               "sin_atribuir": [], "medido_en": None},
    "consumo": {"hay_datos": False},
    "titulo": "Demo", "seccion": "panorama",
}

# Un formulario como el del navegador: `requestSubmit` vuelve a disparar
# `submit` con el botón como `submitter` y anota lo que se habría mandado.
_AUTO = """
const respuestas = RESPUESTAS;
HubUI.confirmar = (o) => { registro.avisos.push(o.titulo); return Promise.resolve(respuestas.shift()); };
const seguro = { value: '' };
const boton = { value: 'auto', dataset: { primeraTitulo: 'Pasar a auto', primera: 'uno',
                                          segundaTitulo: 'Segunda confirmación', segunda: 'dos' } };
const form = {
  dataset: { guardrail: '' },
  querySelector: (s) => s === 'input[name="seguro"]' ? seguro : null,
  requestSubmit(b) { disparar(b); },
};
function disparar(b) {
  const e = { target: form, submitter: b, defaultPrevented: false,
              preventDefault() { this.defaultPrevented = true; } };
  DOC_OYENTES.submit.forEach((fn) => fn(e));
  registro.valores.push((e.defaultPrevented ? 'parado' : 'sale') + ':seguro=' + seguro.value);
}
disparar(boton);
"""


def _auto(tmp_path, respuestas: str) -> dict:
    return ejecutar(script_de("proyecto.html", CONTEXTO), tmp_path,
                    accion=_AUTO.replace("RESPUESTAS", respuestas))


def test_pasar_a_auto_pregunta_dos_veces_y_solo_entonces_sale_con_seguro(tmp_path):
    r = _auto(tmp_path, "[true, true]")

    assert r["errores"] == []
    assert r["avisos"] == ["Pasar a auto", "Segunda confirmación"]
    # El primero lo para la pregunta; el reenvío sale con `seguro=auto`, y
    # justo después se vacía.
    assert r["valores"] == ["parado:seguro=", "sale:seguro=auto"]


@pytest.mark.parametrize("respuestas", ["[false]", "[true, false]"])
def test_cancelar_cualquiera_de_las_dos_no_envia_nada(tmp_path, respuestas):
    r = _auto(tmp_path, respuestas)

    assert r["errores"] == []
    assert r["valores"] == ["parado:seguro="]


def test_la_pantalla_con_guardrail_pinta_sin_reventar_con_cada_nivel(tmp_path):
    for nivel in ("never", "ask", "auto"):
        contexto = {**CONTEXTO, "p": {**CONTEXTO["p"], "guardrail": nivel}}
        assert ejecutar(script_de("proyecto.html", contexto), tmp_path)["errores"] == []
