"""El juez del vocabulario del dictado y la primera cuenta (C-0594, entrega 4, decisión 520).

Lo que se vigila: que no salga de la máquina ni una frase ni el nombre de una
persona, que apagado no salga nada, que lo que conteste el modelo sólo valga para
lo que se le preguntó, y que lo que hizo se pueda deshacer. Los nombres son inventados.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from hub import config, db, nombres_persona, registry, transcribir, transcripts, vocabulario
from hub.secretario import juez_vocabulario, memoria, motor, servicio

NADIE = frozenset()


@pytest.fixture
def casa(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HUB_HOME", tmp_path / "h")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "h" / "hub.db", raising=False)
    monkeypatch.setattr(registry, "nombres_activos", lambda: ["Huerto urbano"])
    monkeypatch.setattr(nombres_persona, "conocidas", lambda: NADIE)
    monkeypatch.setattr(vocabulario, "_de_proyectos", lambda: NADIE)
    (tmp_path / "h" / "voz").mkdir(parents=True)
    return tmp_path / "h" / "voz"


def _dicta(texto: str, veces: int = 3) -> None:
    for _ in range(veces):
        vocabulario.apuntar(texto)


# ── lo que puede salir ───────────────────────────────────────────────────────

@pytest.mark.parametrize("palabra", ["WSL", "JetKVM", "endpoint", "nzxt", "SQS"])
def test_salen_las_siglas_y_los_terminos(palabra):
    assert vocabulario.puede_salir(palabra, "", NADIE)


@pytest.mark.parametrize("palabra", ["Rodrigo", "Aurora", "Prometheus", "Yazmina", "karla", "KARLA", "peña", "a1b2",
                                     "wilfrido", "jenny", "JennyG"])
def test_no_sale_nada_que_pueda_ser_el_nombre_de_alguien(palabra):
    """Con sólo la inicial en mayúscula, nunca: tampoco si resulta ser un producto."""
    assert not vocabulario.puede_salir(palabra, "", NADIE)


def test_no_sale_quien_el_hub_conoce_ni_un_proyecto_al_que_suene():
    assert vocabulario.puede_salir("wendoly", "", NADIE)
    assert not vocabulario.puede_salir("wendoly", "", frozenset({"wendoly"}))
    assert vocabulario.puede_salir("kloude", "Claude", NADIE)        # de la lista genérica
    assert not vocabulario.puede_salir("huerdo", "Huerto", NADIE)    # de un proyecto suyo
    proyectos = frozenset({"zorvex", "acmex"})
    for palabra, suena in (("zorwex", "zorvex"), ("ACMEZ", "ACMEX"), ("zorvex", ""), ("ACMEX", "")):
        assert not vocabulario.puede_salir(palabra, suena, proyectos)


def test_los_nombres_de_todos_los_proyectos_estan_reservados_tambien_los_parados(tmp_path, monkeypatch):
    yml = tmp_path / "projects.yml"
    yml.write_text("proyectos:\n  - {id: zorvex-front, nombre: Tienda Kaleo, asiento: /x, status: archivado}\n")
    monkeypatch.setenv("HUB_PROJECTS_YML", str(yml))
    assert {"zorvex", "front", "tienda", "kaleo"} <= vocabulario._de_proyectos()
    yml.write_text("projects: [")
    with pytest.raises(Exception):
        vocabulario._de_proyectos()


def test_las_personas_conocidas_salen_de_la_memoria_del_secretario_y_de_los_canales(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HUB_HOME", tmp_path / "h")
    con = memoria.conectar()
    con.execute("INSERT INTO persona (nombre, alias) VALUES ('Wendolyn Ózka', ?)", (json.dumps(["Wen"]),))
    con.close()
    otra = db.abrir()
    otra.execute("INSERT INTO canal_usuario (user_id, alias, nombre, visto_en) VALUES (1, 'Tacho', 'Eustaquio', '2026')"
                 if "visto_en" in {f[1] for f in otra.execute("PRAGMA table_info(canal_usuario)")}
                 else "INSERT INTO canal_usuario (user_id, alias, nombre) VALUES (1, 'Tacho', 'Eustaquio')")
    otra.commit()
    otra.close()
    monkeypatch.setattr(Path, "home", lambda: Path("/casa/zutano_"))
    assert {"zutano", "wendolyn", "ozka", "wen", "tacho", "eustaquio"} <= nombres_persona.conocidas()


def test_si_no_se_puede_saber_a_quien_conoce_el_hub_no_sale_nada(casa, monkeypatch):
    _dicta("Mira el WSL y el nzxt.")
    vocabulario.encender_juez(True)
    monkeypatch.setattr(nombres_persona, "conocidas", lambda: (_ for _ in ()).throw(sqlite3.OperationalError("rota")))
    with pytest.raises(sqlite3.OperationalError):
        vocabulario.toca_juzgar()


# ── el paso del servicio ─────────────────────────────────────────────────────

@pytest.fixture
def modelo(casa, monkeypatch):
    """El motor, que apunta lo que se le manda y contesta lo que diga el test."""
    llamadas: list[dict] = []
    contesta: dict = {"palabras": []}

    def llamar(prompt, **kw):
        llamadas.append({"prompt": prompt, **kw})
        if isinstance(contesta.get("falla"), Exception):
            raise contesta["falla"]
        return motor.Respuesta("", "", {"palabras": contesta["palabras"]}, 1.0, 0.0, kw["modelo"])
    monkeypatch.setattr(motor, "llamar", llamar)
    con = memoria.conectar()
    yield con, llamadas, contesta
    con.close()


def test_viene_apagado_y_apagado_no_llama(modelo):
    con, llamadas, _ = modelo
    _dicta("Mira el WSL.")
    assert juez_vocabulario.revisar(con) == 0 and not llamadas
    vocabulario.encender_juez(True)
    assert juez_vocabulario.revisar(con) == 1 and len(llamadas) == 1
    vocabulario.encender_juez(False)
    _dicta("Mira el nzxt.")
    assert juez_vocabulario.revisar(con) == 0 and len(llamadas) == 1


def test_lo_que_sale_son_palabras_sueltas_sin_la_frase_ni_nadie(modelo):
    con, llamadas, _ = modelo
    _dicta("Mañana le cuento a Rodrigo que el WSL no levanta en la oficina.")
    vocabulario.encender_juez(True)
    juez_vocabulario.revisar(con)
    (una,) = llamadas
    assert "WSL" in una["prompt"]
    for no in ("Rodrigo", "Mañana", "oficina", "levanta", "Huerto"):
        assert no not in una["prompt"] + una["sistema"]
    assert una["herramientas"] is False and una["persistir"] is False
    assert una["modelo"].startswith("claude-haiku")


def test_lo_que_contesta_solo_vale_para_lo_que_se_le_pregunto(modelo):
    con, _, contesta = modelo
    _dicta("Mira el nzxt, luego el MCB y también el tmuxe con el waf y Rodrigo.")
    contesta["palabras"] = [
        {"palabra": "nzxt", "que": "anadir"}, {"palabra": "nzxt", "que": "descartar"},   # repetida
        {"palabra": "MCB", "que": "corregir"}, {"palabra": "waf", "que": "descartar"},
        {"palabra": "Rodrigo", "que": "anadir"}, {"palabra": "inventada → otra", "que": "anadir"}, "basura"]
    vocabulario.encender_juez(True)
    juez_vocabulario.revisar(con)
    assert {(d["palabra"], d["propuesta"], d["que"]) for d in vocabulario.del_juez()} == {
        ("nzxt", "", "aceptada"), ("waf", "", "descartada")}
    glosario = transcribir.ruta_glosario().read_text()
    assert "+ nzxt" in glosario and "MCB" not in glosario   # una corrección, sólo la aplica él
    assert "Rodrigo" not in glosario and "inventada" not in glosario
    assert {"Rodrigo", "MCB"} <= {c["palabra"] for c in vocabulario.candidatos()}   # siguen ahí, para él


def test_una_base_de_antes_sin_sus_tablas_se_lee_como_apagado_y_sin_quejarse(casa, capsys):
    _dicta("Mira el nzxt.")
    with sqlite3.connect(vocabulario.ruta()) as con:
        con.execute("DROP TABLE vocabulario_ajuste")
    assert vocabulario.toca_juzgar() == [] and vocabulario.ajustes() == {}
    assert capsys.readouterr().err == ""


def test_no_le_ensena_al_dictado_lo_que_se_confunde_con_una_correccion(modelo):
    """Con Haiku de verdad salió una vez: enseñar «cloud» estropea «Claude»."""
    con, _, contesta = modelo
    _dicta("Sube eso al cloude y mira el WSL.")
    assert ("cloude", "Claude") in {(c["palabra"], c["propuesta"]) for c in vocabulario.candidatos()}
    contesta["palabras"] = [{"palabra": "cloude", "que": "anadir"}, {"palabra": "WSL", "que": "anadir"}]
    vocabulario.encender_juez(True)
    juez_vocabulario.revisar(con)
    assert [d["palabra"] for d in vocabulario.del_juez()] == ["WSL"]   # suena a «WAL», y aun así es suya


def test_no_pasa_de_su_tope_de_terminos(modelo, monkeypatch):
    con, _, contesta = modelo
    monkeypatch.setattr(vocabulario, "TERMINOS_DEL_JUEZ", 1)
    _dicta("Mira el nzxt y luego el waf.")
    contesta["palabras"] = [{"palabra": "nzxt", "que": "anadir"}, {"palabra": "waf", "que": "anadir"}]
    vocabulario.encender_juez(True)
    juez_vocabulario.revisar(con)
    assert [d["palabra"] for d in vocabulario.del_juez()] == ["nzxt"]
    assert [c["palabra"] for c in vocabulario.candidatos()] == ["waf"]


def test_lo_que_dejo_no_se_le_vuelve_a_mandar_y_pregunta_una_vez_por_semana(modelo, monkeypatch):
    con, llamadas, _ = modelo
    vocabulario.encender_juez(True)
    monkeypatch.setattr(vocabulario, "_hoy", lambda: "2026-12-01")
    _dicta("Mira el nzxt.")
    juez_vocabulario.revisar(con)
    _dicta("Mira el waf.")
    for dia, van in (("2026-12-01", 1), ("2026-12-07", 1), ("2026-12-08", 2), ("2026-12-20", 2)):
        monkeypatch.setattr(vocabulario, "_hoy", lambda d=dia: d)
        juez_vocabulario.revisar(con)
        assert len(llamadas) == van, dia
    assert "waf" in llamadas[1]["prompt"] and "nzxt" not in llamadas[1]["prompt"]


def test_con_muchas_nuevas_no_espera_a_la_semana(modelo, monkeypatch):
    con, llamadas, _ = modelo
    monkeypatch.setattr(vocabulario, "JUZGAR_CON", 2)
    vocabulario.encender_juez(True)
    monkeypatch.setattr(vocabulario, "_hoy", lambda: "2026-12-01")
    vocabulario.juzgado([])
    _dicta("Mira el nzxt y luego el waf.")
    assert juez_vocabulario.revisar(con) == 0         # hoy ya miró
    monkeypatch.setattr(vocabulario, "_hoy", lambda: "2026-12-02")
    assert juez_vocabulario.revisar(con) == 2 and len(llamadas) == 1


@pytest.mark.parametrize("como", ["motor", "sin permiso", "respuesta 7", "respuesta lista", "palabra lista", "juzgado"])
def test_falle_lo_que_falle_no_se_repite_la_llamada_en_cada_vuelta(modelo, monkeypatch, como):
    """Cada llamada cuesta, y el servicio da una vuelta cada 30 s."""
    con, llamadas, contesta = modelo
    _dicta("Mira el nzxt.")
    vocabulario.encender_juez(True)
    contesta["palabras"] = [{"palabra": "nzxt", "que": "anadir"}]
    if como == "motor":
        contesta["falla"] = motor.MotorCaido("no entendí nzxt")
    elif como == "sin permiso":
        monkeypatch.setattr(transcribir, "anadir_al_glosario", lambda l: (_ for _ in ()).throw(PermissionError("no")))
    elif como == "juzgado":
        monkeypatch.setattr(vocabulario, "juzgado", lambda d: (_ for _ in ()).throw(sqlite3.OperationalError("disk full")))
    else:
        contesta["palabras"] = {"respuesta 7": 7, "respuesta lista": ["nzxt"],
                                "palabra lista": [{"palabra": ["nzxt"], "que": "anadir"}]}[como]
    for _ in range(4):
        servicio._paso(con, "vocabulario", juez_vocabulario.revisar)
    assert len(llamadas) == 1 and llamadas[0]["tope_s"] <= 90
    # Sigue ahí, para él; salvo que llegara a añadirla y fallara al apuntar el día.
    assert [c["palabra"] for c in vocabulario.candidatos()] == ([] if como == "juzgado" else ["nzxt"])
    assert not [f for f in con.execute("SELECT resultado FROM bitacora") if "nzxt" in str(f[0])]


def test_sin_saber_a_quien_conoce_no_manda_nada_y_lo_dice_una_vez_al_dia(modelo, monkeypatch, capsys):
    con, llamadas, _ = modelo
    _dicta("Mira el nzxt.")
    vocabulario.encender_juez(True)
    monkeypatch.setattr(vocabulario, "_de_proyectos", lambda: (_ for _ in ()).throw(OSError("registro ilegible")))
    for _ in range(3):
        servicio._paso(con, "vocabulario", juez_vocabulario.revisar)
    salida = capsys.readouterr()
    assert not llamadas and (salida.out + salida.err).count("OSError: registro ilegible") == 1


def test_si_no_puede_apuntar_el_intento_no_llama(modelo, monkeypatch):
    con, llamadas, _ = modelo
    _dicta("Mira el nzxt.")
    vocabulario.encender_juez(True)
    monkeypatch.setattr(vocabulario, "_poner", lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("locked")))
    servicio._paso(con, "vocabulario", juez_vocabulario.revisar)
    assert not llamadas


def test_es_un_paso_mas_del_servicio():
    import inspect
    assert 'paso("vocabulario", juez_vocabulario.revisar)' in inspect.getsource(servicio.una_vuelta)


# ── deshacer ─────────────────────────────────────────────────────────────────

def test_deshacer_da_la_vuelta_a_lo_que_decidio_y_no_vuelve_a_proponerlo(modelo):
    con, _, contesta = modelo
    _dicta("Mira el nzxt y luego el waf.")
    contesta["palabras"] = [{"palabra": "nzxt", "que": "anadir"}, {"palabra": "waf", "que": "descartar"}]
    vocabulario.encender_juez(True)
    juez_vocabulario.revisar(con)
    ids = {d["palabra"]: d["id"] for d in vocabulario.del_juez()}
    vocabulario.deshacer(ids["nzxt"])
    assert not transcribir.ruta_glosario().exists()   # sólo quedaba la cabecera: sin archivo, la lista de base
    assert "Claude" in transcribir.glosario()["terminos_lista"]
    vocabulario.deshacer(ids["waf"])
    assert [c["palabra"] for c in vocabulario.candidatos()] == ["waf"]   # vuelve a la lista, y decide él
    assert vocabulario.para_el_juez() == [] and "waf" not in transcribir.glosario()["terminos_lista"]
    assert vocabulario.del_juez() == [] and {d["quien"] for d in vocabulario.decisiones()} == {"dueno"}
    assert "nzxt" not in {d["palabra"] for d in vocabulario.decisiones()}   # lo descartado por él, sólo su huella
    _dicta("Mira el nzxt.")
    assert [c["palabra"] for c in vocabulario.candidatos()] == ["waf"]
    with pytest.raises(ValueError):
        vocabulario.deshacer(ids["nzxt"])


@pytest.mark.parametrize("antes, despues", [
    ("Zeta → Ceta\n+ nzxt\n+ Cometa\n", "Zeta → Ceta\n+ Cometa\n"),
    ("# mis notas\n+ nzxt\n", "# mis notas\n"),
    ("+ nzxtar\n", "+ nzxtar\n"),
    ("+ nzxt\n", ""),                       # vacío a propósito: sin lista de base, y así sigue
    ("\ufeffZeta → Ceta\r\n+ nzxt\r\n", "\ufeffZeta → Ceta\r\n"),
])
def test_quitar_una_linea_deja_el_resto_como_estaba(casa, antes, despues):
    transcribir.ruta_glosario().write_bytes(antes.encode())
    transcribir.quitar_del_glosario("+ nzxt")
    assert transcribir.ruta_glosario().read_bytes().decode() == despues


def test_quitar_una_linea_respeta_un_enlace(casa, tmp_path):
    real = tmp_path / "mio.txt"
    real.write_text("+ Cometa\n+ nzxt\n")
    transcribir.ruta_glosario().symlink_to(real)
    transcribir.quitar_del_glosario("+ nzxt")
    assert transcribir.ruta_glosario().is_symlink() and real.read_text() == "+ Cometa\n"


# ── la primera cuenta, de lo escrito ─────────────────────────────────────────

def _sesion(carpeta: Path, nombre: str, *mensajes, **campos) -> None:
    d = carpeta / "-un-proyecto"
    d.mkdir(parents=True, exist_ok=True)
    with (d / f"{nombre}.jsonl").open("a", encoding="utf-8") as f:
        for m in mensajes:
            f.write(json.dumps({"type": "user", "origin": {"kind": "human"}, "message": {"content": m}, **campos}) + "\n")


@pytest.fixture
def escritos(casa, tmp_path, monkeypatch):
    raiz = tmp_path / "transcripts"
    raiz.mkdir()
    monkeypatch.setattr(transcripts, "raiz", lambda: raiz)
    return raiz


def test_la_primera_cuenta_sale_de_lo_que_escribio_y_no_suma_dos_veces(escritos):
    _sesion(escritos, "a", "revisa por qué el wsl no arranca hoy", "ahora el WSL va lento otra vez, míralo",
            "deja el WSL como estaba y avísame", "sólo una vez digo nzxt en este mensaje")
    _sesion(escritos, "b", "deja el WSL como estaba y avísame")   # la misma, en una sesión bifurcada
    r = vocabulario.aprender_de_conversaciones()
    assert r == {"mensajes": 4, "nuevas": 1}
    assert vocabulario.candidatos()[0] == {"palabra": "WSL", "propuesta": "WAL", "veces": 3, "dictados": 3}
    assert vocabulario.aprender_de_conversaciones()["nuevas"] == 0
    assert vocabulario.candidatos()[0]["dictados"] == 3 and vocabulario.ajustes()["aprendido"]
    assert b"nzxt" not in vocabulario.ruta().read_bytes()


def test_lo_que_no_escribio_el_o_es_un_pegado_no_cuenta(escritos):
    for i in range(3):
        _sesion(escritos, "a", f"mira {i}: const zzkey = getWsl(); y dime qué pasa aquí",
                f"/orden {i} que habla del nzxt y de otras cosas", f"Respuesta de «alguien» número {i}: el nzxt no va hoy")
        _sesion(escritos, "a", f"aviso {i} de una tarea: el nzxt ya terminó su trabajo", origin={"kind": "task-notification"})
        _sesion(escritos, "a", f"subagente {i}: mira el nzxt y cuéntame qué hay", isSidechain=True)
    assert vocabulario.aprender_de_conversaciones()["nuevas"] == 0


def test_un_nombre_escrito_de_las_dos_formas_se_queda_con_la_que_no_sale(escritos):
    _sesion(escritos, "a", "dile a yazminka que ya quedó lo de ayer", "le pregunté a Yazminka y no me contestó nada",
            "falta que yazminka revise el cambio de hoy")
    vocabulario.aprender_de_conversaciones()
    (c,) = vocabulario.candidatos()
    assert c["palabra"] == "Yazminka" and vocabulario.para_el_juez() == []


def test_lo_que_ya_decidio_no_vuelve_por_sus_conversaciones(escritos):
    _dicta("Mira el nzxt.")
    vocabulario.decidir("nzxt", "", "descartada")
    _sesion(escritos, "a", *(f"mensaje {i} donde hablo otra vez del nzxt" for i in range(4)))
    assert vocabulario.aprender_de_conversaciones()["nuevas"] == 0 and vocabulario.candidatos() == []


# ── la web ───────────────────────────────────────────────────────────────────

CASA = {"Origin": "http://127.0.0.1:8787"}


@pytest.fixture
def cliente(casa):
    from fastapi.testclient import TestClient

    from hub import web
    return TestClient(web.app, base_url="http://127.0.0.1:8787")


def test_el_menu_enciende_al_juez_ensena_lo_que_hizo_y_lo_deshace(cliente, casa):
    antes = cliente.get("/api/voz/vocabulario").json()
    assert antes["juez"] == {"encendido": False, "puede": False, "hizo": []} and antes["aprendido"] is False
    assert not (casa / "vocabulario.db").exists()   # mirar no la crea
    _dicta("Mira el nzxt.")
    r = cliente.post("/api/voz/vocabulario/juez", headers=CASA, data={"encendido": 1}).json()
    assert r["ok"] and r["juez"]["encendido"]
    vocabulario.decidir("nzxt", "", "aceptada", vocabulario.JUEZ)
    (hizo,) = cliente.get("/api/voz/vocabulario").json()["juez"]["hizo"]
    assert (hizo["palabra"], hizo["que"]) == ("nzxt", "aceptada")
    r = cliente.post("/api/voz/vocabulario/deshacer", headers=CASA, data={"id": hizo["id"]}).json()
    assert r["ok"] and r["dicho"] == "«nzxt» ya no está en el dictado." and r["juez"]["hizo"] == []
    r = cliente.post("/api/voz/vocabulario/deshacer", headers=CASA, data={"id": hizo["id"]}).json()
    assert not r["ok"] and "deshacer" in r["error"]


@pytest.mark.parametrize("ruta, datos", [("juez", {"encendido": 1}), ("deshacer", {"id": 1}), ("aprender", {})])
def test_otro_origen_no_enciende_ni_deshace_ni_cuenta(cliente, casa, ruta, datos):
    r = cliente.post(f"/api/voz/vocabulario/{ruta}", headers={"Origin": "https://malo.example"}, data=datos)
    assert r.status_code == 403 and not (casa / "vocabulario.db").exists()
