"""Archivar un proyecto es un botón del dueño que sólo cambia su `status` (C-0567, decisión 501).

`projects.yml` se edita a mano (decisión 7): el botón no puede volcarlo entero
ni tocar más que la línea de `status:`. Y archivar sólo esconde: el guardrail,
las rutas y el confín siguen valiendo, y los slots no se tocan (regla dura 3).
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from fastapi.testclient import TestClient

from hub import agentes, api, config, db, orquestador, registry, slots, web

REGISTRO = """\
# Mi registro: los comentarios son míos y se quedan.
proyectos:
  - id: uno   # el primero
    nombre: "Uno: con dos puntos"
    status: 'activo'  # se archiva a veces
    raro_que_nadie_conoce: {a: 1, b: [x, y]}
  # comentario entre bloques
  - nombre: Dos
    id: dos
    guardrail: never
    nota: >
      una nota en
      varias líneas
  - {id: tres, nombre: Tres}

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


def test_archivar_cambia_solo_el_valor_de_status_y_conserva_el_resto_byte_a_byte(registro):
    registry.poner_estado("uno", "archivado", registro)

    nuevo = registro.read_text(encoding="utf-8")
    assert _lineas_distintas(REGISTRO, nuevo) == [
        ("    status: 'activo'  # se archiva a veces\n",
         "    status: archivado  # se archiva a veces\n"),
    ]
    assert next(p for p in registry.cargar(registro) if p.id == "uno").status == "archivado"


def test_una_entrada_sin_status_recibe_la_linea_con_la_sangria_de_id(registro):
    registry.poner_estado("dos", "archivado", registro)

    nuevo = registro.read_text(encoding="utf-8").splitlines(keepends=True)
    viejo = REGISTRO.splitlines(keepends=True)
    i = viejo.index("    id: dos\n")
    # La línea nueva va justo debajo del id, con su sangría; lo demás, igual.
    assert nuevo[i + 1] == "    status: archivado\n"
    assert nuevo[: i + 1] + nuevo[i + 2:] == viejo
    dos = next(p for p in registry.cargar(registro) if p.id == "dos")
    assert (dos.status, dos.guardrail) == ("archivado", "never")


def test_la_sangria_es_la_del_id_aunque_el_archivo_use_otra(tmp_path):
    ruta = tmp_path / "projects.yml"
    ruta.write_text("proyectos:\n-   id: ancho\n    nombre: Ancho\n", encoding="utf-8")

    registry.poner_estado("ancho", "archivado", ruta)

    assert ruta.read_text(encoding="utf-8") == (
        "proyectos:\n-   id: ancho\n    status: archivado\n    nombre: Ancho\n")


def test_desarchivar_lo_deja_activo(registro):
    registry.poner_estado("uno", "archivado", registro)
    registry.poner_estado("uno", "activo", registro)

    assert next(p for p in registry.cargar(registro) if p.id == "uno").status == "activo"
    assert "    status: activo  # se archiva a veces\n" in registro.read_text(encoding="utf-8")


def test_el_mismo_estado_no_reescribe_el_archivo(registro):
    antes = registro.stat()
    registry.poner_estado("uno", "activo", registro)
    # «dos» no tiene status: ya es activo, no se le añade la línea.
    registry.poner_estado("dos", "activo", registro)

    assert registro.read_text(encoding="utf-8") == REGISTRO
    assert registro.stat().st_ino == antes.st_ino


def test_una_entrada_escrita_en_una_linea_no_se_toca(registro):
    with pytest.raises(registry.YamlInvalido, match="una sola línea"):
        registry.poner_estado("tres", "archivado", registro)
    assert registro.read_text(encoding="utf-8") == REGISTRO


@pytest.mark.parametrize("roto", [
    "proyectos:\n  - id: uno\n    nombre: [sin cerrar\n",
    # Una clave dos veces: el lector estricto no lo da por bueno.
    "proyectos:\n  - id: uno\n    status: activo\n    status: pausado\n",
])
def test_un_registro_ilegible_no_se_pisa(tmp_path, roto):
    ruta = tmp_path / "projects.yml"
    ruta.write_text(roto, encoding="utf-8")

    with pytest.raises(registry.YamlInvalido):
        registry.poner_estado("uno", "archivado", ruta)
    assert ruta.read_text(encoding="utf-8") == roto


def test_un_status_que_no_esta_en_su_linea_no_se_reescribe(tmp_path):
    """Un alias apunta al valor de otro proyecto: cortar por sus marcas
    cambiaría ese otro. Ni el que lleva el ancla ni el que la usa se tocan."""
    texto = ("proyectos:\n  - id: a\n    status: &e activo\n"
             "  - id: b\n    status: *e\n")
    ruta = tmp_path / "projects.yml"
    ruta.write_text(texto, encoding="utf-8")

    for pid in ("a", "b"):
        with pytest.raises(registry.YamlInvalido):
            registry.poner_estado(pid, "archivado", ruta)
    assert ruta.read_text(encoding="utf-8") == texto


def test_un_proyecto_que_no_existe_se_dice(registro):
    with pytest.raises(registry.YamlInvalido, match="ningún proyecto «cuatro»"):
        registry.poner_estado("cuatro", "archivado", registro)
    assert registro.read_text(encoding="utf-8") == REGISTRO


def test_un_estado_que_no_existe_no_se_escribe(registro):
    with pytest.raises(registry.YamlInvalido):
        registry.poner_estado("uno", "borrado", registro)  # type: ignore[arg-type]
    assert registro.read_text(encoding="utf-8") == REGISTRO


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
def demo(con, tmp_path):
    asiento = tmp_path / "demo"
    asiento.mkdir()
    registry.añadir_proyecto({"id": "demo", "nombre": "Demo", "asiento": str(asiento),
                              "guardrail": "ask"})
    registry.sincronizar(con, registry.cargar())
    slot = slots.crear(con, "demo", "Formulario", ruta=str(asiento))
    return {"asiento": asiento, "slot": slot}


def _destino(r) -> tuple[str, str]:
    assert r.status_code == 303, (r.status_code, r.text[:300])
    partes = urlsplit(r.headers["location"])
    return partes.path, unquote(parse_qs(partes.query).get("aviso", [""])[0])


def test_el_boton_archiva_reindexa_y_deja_los_slots_como_estaban(cliente, con, demo):
    r = cliente.post("/proyecto/demo/estado", data={"accion": "archivar"}, follow_redirects=False)

    camino, aviso = _destino(r)
    assert camino == "/proyecto/demo" and "Archivado" in aviso
    assert api.obtener_proyecto(con, "demo")["status"] == "archivado"
    assert "demo" not in {p["id"] for p in api.listar_proyectos(con)}
    assert [p["id"] for p in api.listar_proyectos(con, solo_archivados=True)] == ["demo"]
    assert [s["status"] for s in api.slots_de(con, "demo", True)] == ["activo"]

    r = cliente.post("/proyecto/demo/estado", data={"accion": "desarchivar"}, follow_redirects=False)
    assert "Desarchivado" in _destino(r)[1]
    assert api.obtener_proyecto(con, "demo")["status"] == "activo"


def test_una_accion_desconocida_no_cambia_nada(cliente, con, demo):
    antes = config.projects_yml().read_text(encoding="utf-8")
    r = cliente.post("/proyecto/demo/estado", data={"accion": "borrar"}, follow_redirects=False)

    assert "no se ha cambiado nada" in _destino(r)[1]
    assert config.projects_yml().read_text(encoding="utf-8") == antes


def test_una_web_ajena_no_puede_archivar(cliente, con, demo):
    antes = config.projects_yml().read_text(encoding="utf-8")
    r = cliente.post("/proyecto/demo/estado", data={"accion": "archivar"},
                     headers={"Origin": "https://sitio-malicioso.example"},
                     follow_redirects=False)

    assert r.status_code == 403
    assert config.projects_yml().read_text(encoding="utf-8") == antes


def test_la_pantalla_avisa_de_lo_abierto_antes_de_archivar(cliente, demo):
    html = cliente.get("/proyecto/demo").text

    assert 'action="/proyecto/demo/estado"' in html
    assert "Tiene 1 slot activo y 0 ventanas abiertas; se quedan como están." in html


def test_el_panorama_cuenta_los_archivados_y_lleva_a_cada_uno(cliente, con, demo):
    assert "Archivados (" not in cliente.get("/").text

    registry.poner_estado("demo", "archivado")
    registry.sincronizar(con, registry.cargar())
    html = cliente.get("/").text

    assert "Archivados (1)" in html
    assert 'href="/proyecto/demo"' in html
    # Su pantalla sigue abriéndose: es desde donde se desarchiva.
    assert 'value="desarchivar"' in cliente.get("/proyecto/demo").text


def test_un_never_archivado_sigue_siendo_never(con, tmp_path):
    """Las cerraduras leen la tabla con los archivados dentro (regla dura 7)."""
    asiento = tmp_path / "vetado"
    asiento.mkdir()
    registry.añadir_proyecto({"id": "vetado", "nombre": "Vetado", "asiento": str(asiento),
                              "guardrail": "never"})
    registry.poner_estado("vetado", "archivado")
    registry.sincronizar(con, registry.cargar())
    assert api.obtener_proyecto(con, "vetado")["status"] == "archivado"

    # El orquestador, aunque el dueño le hubiera concedido alcance.
    orquestador.fijar_nivel("vetado", orquestador.NIVELES[-1])
    assert orquestador.nivel_de(con, "vetado") == "nada"
    assert orquestador.guardrail_de(con, "vetado") == "never"
    # Lanzar un agente desde la UI.
    with pytest.raises(agentes.GuardrailBloqueado):
        agentes.lanzar(con, "vetado", "haz algo")
    # Su carpeta, por el confín (terminal en una carpeta, gestor de archivos).
    with pytest.raises(api.ProyectoNever):
        api.resolver_en_confin(con, str(asiento), respetar_never=True)


def test_solo_la_web_archiva():
    """Ni el secretario, ni el orquestador, ni el MCP: sólo el botón del dueño."""
    raiz = Path(registry.__file__).parent
    quienes = sorted(
        str(f.relative_to(raiz)) for f in raiz.rglob("*.py")
        if f.name != "registry.py"
        and re.search(r"\bponer_estado\b", f.read_text(encoding="utf-8"))
    )
    assert quienes == ["web.py"]


def test_con_todos_archivados_el_panorama_no_dice_que_falte_indexar(cliente, con, demo):
    registry.poner_estado("demo", "archivado")
    registry.sincronizar(con, registry.cargar())
    html = cliente.get("/").text

    assert "Todos tus proyectos están archivados" in html
    assert "todavía no se han indexado" not in html
    assert "Archivados (1)" in html
