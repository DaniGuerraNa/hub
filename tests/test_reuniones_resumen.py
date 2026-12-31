"""Quién hace el resumen y qué sale de la máquina (C-0215 fase 4, decisión 550)."""
from __future__ import annotations

import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from hub import api, db, procesos, recordar, reuniones, reuniones_proceso as rp, web
from hub.secretario import herramientas, memoria
from hub.secretario.fuentes.hub import FuenteHub

ID = "20261230-101500"


@pytest.fixture(autouse=True)
def hub(tmp_path, monkeypatch):
    monkeypatch.setenv("REUNIONES_RAIZ", str(tmp_path / "grabaciones"))
    monkeypatch.setattr(rp, "OLLAMA", "http://127.0.0.1:9")
    monkeypatch.setenv("REUNIONES_PROYECTO", str(tmp_path / "componente"))
    (tmp_path / "componente/src/reuniones").mkdir(parents=True)
    (tmp_path / "componente/src/reuniones/resumir.py").write_text("os.environ.get('REUNIONES_RESUMEN')")
    recordar._por_tiempo.pop("reuniones_proceso.ollama", None)

    def conexion():
        c = db.conectar(tmp_path / "hub.db")
        db.inicializar(c)
        return c
    monkeypatch.setattr(web, "conexion", conexion)
    d = reuniones.raiz() / ID
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"id": ID, "inicio": 1000, "fin": 4600}))
    (d / "transcripcion.json").write_text(json.dumps([{"ini": 0, "fin": 1, "quien": "Yo", "texto": "lo del presupuesto"}]))
    (d / "procesado.json").write_text(json.dumps({"estado": "hecho", "etapas": {}, "resumido": {"con": "local", "modelo": "qwen:8b"}}))
    return d


@pytest.fixture
def ollama(monkeypatch):
    modelos = [{"name": "qwen:8b"}, {"name": "gpt-oss:120b-cloud"}, {"name": "x", "remote_host": "https://ollama.com"}]

    class Falso(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            b = json.dumps({"models": modelos}).encode()
            self.send_response(200)
            self.send_header("content-length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
    s = ThreadingHTTPServer(("127.0.0.1", 0), Falso)
    monkeypatch.setattr(rp, "OLLAMA", f"http://127.0.0.1:{s.server_port}")
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield modelos
    s.shutdown()
    s.server_close()


@pytest.fixture
def ordenes(monkeypatch):
    out = []
    monkeypatch.setattr(procesos, "desasir", lambda orden, env, **_: out.append(env) or subprocess.Popen(["true"]))
    return out


def _guardar(**datos):
    return TestClient(web.app).post("/reuniones/accion", data={"que": "proceso", "cuando": "ya", **datos}, follow_redirects=False)


def _pagina(ruta="/reuniones"):
    return " ".join(TestClient(web.app).get(ruta).text.split())


def test_de_fabrica_resume_claude_y_guardar_sin_tocar_no_cambia_nada(ordenes):
    assert rp.resumen() == "anthropic" and rp.lee_el_secretario()
    _guardar(resumen="anthropic", secretario="1")
    reuniones.lanzar_procesado(ID)
    assert not {"REUNIONES_RESUMEN", "REUNIONES_OLLAMA_MODELO"} & set(ordenes[0]) and rp.entorno() == {}
    assert "Sale el texto de la transcripción, a Anthropic" in _pagina()


def test_sin_resumen_le_llega_al_que_procesa_y_la_pantalla_deja_de_decir_claude(ordenes):
    _guardar(resumen="no", secretario="1")
    reuniones.lanzar_procesado(ID)
    assert ordenes[0]["REUNIONES_RESUMEN"] == "no"
    assert "Es lo que elegiste" in _pagina(f"/reuniones/{ID}") and "Resumir con Claude" not in _pagina(f"/reuniones/{ID}")
    assert api.reuniones()["proceso"]["resumen"] == "no"


def test_el_local_pide_un_modelo_que_corra_aqui_y_los_de_la_nube_de_ollama_no_se_ofrecen(ollama, ordenes):
    assert rp.modelos_ollama() == ["qwen:8b"]
    for malo in ("", "gpt-oss:120b-cloud", "x"):
        _guardar(resumen="local", ollama=malo)
        assert rp.resumen() == "anthropic"
    _guardar(resumen="local", ollama="qwen:8b", secretario="1")
    reuniones.lanzar_procesado(ID)
    assert (ordenes[0]["REUNIONES_RESUMEN"], ordenes[0]["REUNIONES_OLLAMA_MODELO"]) == ("local", "qwen:8b")


def test_con_ollama_cerrado_no_se_puede_elegir_pero_lo_elegido_no_se_pierde(ollama, monkeypatch):
    _guardar(resumen="local", ollama="qwen:8b", secretario="1")
    monkeypatch.setattr(rp, "OLLAMA", "http://127.0.0.1:9")
    recordar._por_tiempo.pop("reuniones_proceso.ollama", None)
    assert "Ollama no contesta" in _pagina() and "qwen:8b (ahora no está)" in _pagina()
    _guardar(resumen="local", ollama="qwen:8b", secretario="1", whisper="small")
    assert rp.resumen() == "local" and rp.whisper() == "small", "cambiar otra cosa no obliga a abrirlo"
    _guardar(resumen="anthropic", secretario="1")
    assert "No+se+hizo" in _guardar(resumen="local", ollama="qwen:8b").headers["location"].replace("%20", "+")


def test_volver_a_claude_no_deja_rastro_del_local(ollama):
    _guardar(resumen="local", ollama="qwen:8b", secretario="1")
    _guardar(resumen="anthropic", ollama="qwen:8b", secretario="1")
    assert rp.entorno() == {} and reuniones.ajuste("ollama") is None


def test_una_hecha_en_local_lo_dice_en_su_pagina(hub):
    (hub / "resumen.json").write_text(json.dumps({"titulo": "T", "resumen": "R"}))
    assert "Lo hizo qwen:8b, en la máquina del hub" in _pagina(f"/reuniones/{ID}")


@pytest.mark.parametrize("como", ["no", "local"])
def test_con_un_componente_anterior_no_se_deja_elegir(ollama, tmp_path, como):
    """No miraría lo elegido y mandaría la transcripción a Claude igual."""
    (tmp_path / "componente/src/reuniones/resumir.py").write_text("def con_claude(): ...")
    r = _guardar(resumen=como, ollama="qwen:8b", secretario="1")
    assert "No+se+hizo" in r.headers["location"].replace("%20", "+") and rp.resumen() == "anthropic"


# ── el secretario ──

def _lee(tmp_path):
    eventos, cursor = FuenteHub().leer("", {})
    con = memoria.conectar(tmp_path / "memoria.db")
    try:
        return eventos, cursor, herramientas._reunion(con, {"id": ID})
    finally:
        con.close()


def test_el_secretario_lee_solo_las_que_tienen_resumen_y_la_pantalla_dice_que_sale(hub, tmp_path):
    (hub / "procesado.json").write_text(json.dumps({"estado": "hecho", "etapas": {}, "resumido": {"con": "claude"}}))
    eventos, _, _ = _lee(tmp_path)
    assert eventos == [], "sin resumen no la lee por su cuenta"
    (hub / "resumen.json").write_text(json.dumps({"titulo": "T", "resumen": "R"}))
    eventos, _, suelta = _lee(tmp_path)
    assert "lo del presupuesto" in eventos[0].texto and suelta["transcripcion"]
    assert "lo que lee sale a Anthropic" in _pagina() and "no las lee aunque esto esté marcado" in _pagina()


def test_apagado_no_la_lee_ni_por_su_cuenta_ni_pidiendola_y_al_volver_la_lee(hub, tmp_path):
    (hub / "resumen.json").write_text(json.dumps({"titulo": "T", "resumen": "R"}))
    (hub / "procesado.json").write_text(json.dumps({"estado": "hecho", "etapas": {}}))      # de antes de apuntarlo
    _guardar(resumen="anthropic")
    eventos, cursor, suelta = _lee(tmp_path)
    assert eventos == [] and "error" in suelta and "transcripcion" not in suelta
    _guardar(resumen="anthropic", secretario="1")
    assert len(FuenteHub().leer(cursor, {})[0]) == 1


def test_en_la_pantalla_sale_marcado_lo_que_hay(ollama):
    marcado = 'name="resumen" value="{}" checked'
    assert marcado.format("anthropic") in _pagina() and "resume Claude" in _pagina()
    _guardar(resumen="local", ollama="qwen:8b", secretario="1")
    assert marcado.format("local") in _pagina() and marcado.format("anthropic") not in _pagina()


# ── lo que se quedó aquí no sale después (revisión del 30-dic) ──

def _procesada(hub, resumen=True, **procesado):
    if resumen:
        (hub / "resumen.json").write_text(json.dumps({"titulo": "T", "resumen": "R"}))
    (hub / "procesado.json").write_text(json.dumps({"estado": "hecho", "etapas": {}, **procesado}))


RESERVADAS = [{"resumido": {"con": "local", "modelo": "qwen:8b"}}, {"resumido": {"con": "nadie"}},
              {"resumido": {"con": "claude"}, "reservada": True}]


@pytest.mark.parametrize("como", RESERVADAS)
def test_una_reservada_no_la_lee_aunque_la_casilla_se_vuelva_a_marcar(hub, tmp_path, como):
    _procesada(hub, **como)
    _guardar(resumen="anthropic")
    _guardar(resumen="anthropic", secretario="1")
    eventos, _, suelta = _lee(tmp_path)
    assert eventos == [] and "permitirlo" in suelta["error"] and "transcripcion" not in suelta


def test_con_el_permiso_de_esa_reunion_si_y_quitarlo_vale(hub, tmp_path):
    _procesada(hub, **RESERVADAS[0])
    html = _pagina(f"/reuniones/{ID}")
    assert "Dejar que la lea" in html and "sale a Anthropic" in html
    casa = TestClient(web.app)
    casa.post("/reuniones/accion", data={"que": "secretario", "id": ID, "si": "1"})
    eventos, _, suelta = _lee(tmp_path)
    assert len(eventos) == 1 and suelta["transcripcion"] and "Quitar el permiso" in _pagina(f"/reuniones/{ID}")
    casa.post("/reuniones/accion", data={"que": "secretario", "id": ID})
    assert _lee(tmp_path)[0] == [] and "error" in _lee(tmp_path)[2]


def test_el_permiso_es_de_una_que_exista(hub):
    casa = TestClient(web.app)
    for malo in ("../../etc", "20200101-000000", ""):
        casa.post("/reuniones/accion", data={"que": "secretario", "id": malo, "si": "1"})
    assert reuniones.ajuste("secretario_si") is None


def test_rehacer_el_resumen_de_una_reservada_no_se_da_por_pedido_y_dice_a_donde_va(hub, ordenes, monkeypatch):
    """Se resumió aquí y ahora resume Claude: ni la casilla de los nombres viene
    marcada ni separar las voces la manda."""
    _procesada(hub, **RESERVADAS[0])
    (hub / "transcripcion.json").write_text(json.dumps([{"ini": 0, "fin": 1, "quien": "Persona 1", "texto": "a"}]))
    html = _pagina(f"/reuniones/{ID}")
    assert 'name="resumen" value="1" checked' not in html and "con Claude: su texto sale a Anthropic" in html
    lineas = []
    monkeypatch.setattr(procesos, "desasir", lambda orden, env, **_: lineas.append(orden) or subprocess.Popen(["true"]))
    r = TestClient(web.app).post("/reuniones/accion", data={"que": "voces", "id": ID}, follow_redirects=False)
    assert "--resumen" not in lineas[0] and "rehaciendo" not in r.headers["location"]


# ── la casilla ──

def test_al_dejar_a_claude_la_casilla_se_quita_sola_y_se_dice(ollama):
    r = _guardar(resumen="local", ollama="qwen:8b", secretario="1")
    assert not rp.lee_el_secretario() and "casilla" in r.headers["location"]
    _guardar(resumen="local", ollama="qwen:8b", secretario="1")
    assert rp.lee_el_secretario(), "la volvió a marcar a propósito"
    _guardar(resumen="no", secretario="1")
    assert rp.lee_el_secretario(), "de local a nadie no se está dejando a Claude"


def test_al_volver_a_claude_no_se_marca_sola():
    _guardar(resumen="no", secretario="1")
    _guardar(resumen="anthropic")
    assert not rp.lee_el_secretario()


def test_quien_sigue_con_claude_no_nota_nada():
    r = _guardar(resumen="anthropic", secretario="1", whisper="small")
    assert rp.lee_el_secretario() and "casilla" not in r.headers["location"]


def test_al_marcarla_otra_vez_se_dice_que_leera_las_de_mientras(hub, tmp_path):
    _procesada(hub, resumido={"con": "claude"})
    _guardar(resumen="anthropic")
    assert _lee(tmp_path)[0] == []
    r = _guardar(resumen="anthropic", secretario="1")
    assert "mientras" in r.headers["location"] and len(_lee(tmp_path)[0]) == 1


# ── ante la duda, no sale ──

@pytest.mark.parametrize("roto", ['{"resumen": "loc', "[]", "\x00"])
def test_unos_ajustes_que_no_se_leen_no_son_volver_a_claude(hub, tmp_path, ordenes, roto):
    _procesada(hub, resumido={"con": "claude"})
    reuniones._ajustes().parent.mkdir(parents=True, exist_ok=True)
    reuniones._ajustes().write_text(roto)
    assert rp.resumen() != "anthropic" and not rp.lee_el_secretario()
    eventos, _, suelta = _lee(tmp_path)
    assert eventos == [] and "error" in suelta
    r = TestClient(web.app).post("/reuniones/accion", data={"que": "procesar", "id": ID}, follow_redirects=False)
    assert ordenes == [] and "No+se+hizo" in r.headers["location"].replace("%20", "+")
    html = _pagina()
    assert "no se puede leer" in html and 'name="resumen" value="no" checked' in html


def test_con_los_ajustes_rotos_sólo_se_sale_eligiendo_otra_vez_y_lo_roto_se_guarda(hub):
    reuniones._ajustes().parent.mkdir(parents=True, exist_ok=True)
    reuniones._ajustes().write_text("{roto")
    with pytest.raises(ValueError):
        reuniones.elegir("graba", "")
    assert reuniones._ajustes().read_text() == "{roto", "otro guardado no borra lo elegido sin decirlo"
    _guardar(resumen="anthropic", secretario="1")
    assert rp.resumen() == "anthropic" and "no se puede leer" not in _pagina()
    assert reuniones._ajustes().with_name("ajustes-roto.json").read_text() == "{roto"


@pytest.mark.parametrize("ajustes", [{"resumen": "ninguno"}, {"resumen": 3}, {"secretario_lee": "no"}])
def test_un_valor_que_no_se_conoce_no_es_claude_ni_un_si(ajustes):
    reuniones.ajustar(**ajustes)
    assert (rp.resumen() if "resumen" in ajustes else "no") == "no"
    assert "secretario_lee" not in ajustes or not rp.lee_el_secretario()


def test_un_componente_que_retrocede_despues_de_elegir_no_se_lanza_y_la_cola_espera(hub, tmp_path, ordenes):
    _guardar(resumen="no")
    guion = tmp_path / "componente/src/reuniones/resumir.py"
    bueno = guion.read_text()
    guion.write_text("def con_claude(): ...")
    reuniones.lanzar_compresion([ID])
    assert len(ordenes) == 1, "comprimir no resume nada"
    (hub / "procesado.json").unlink()
    with pytest.raises(ValueError, match="anterior"):
        reuniones.lanzar_procesado(ID)
    reuniones.latido({"agente": "0.6.0", "terminada": ID})
    assert len(ordenes) == 1 and "seguiría usando Claude" in _pagina() and "seguiría usando Claude" in _pagina(f"/reuniones/{ID}")
    guion.write_text(bueno)
    assert reuniones.procesar_pendientes() == ID and len(ordenes) == 2


def test_o_se_guarda_todo_o_nada(ollama):
    """Con Ollama caído decía «No se hizo» con el horario y Whisper ya cambiados."""
    antes = reuniones.leer(reuniones._ajustes())
    for malo in ({"resumen": "local", "ollama": "no-esta"}, {"resumen": "x"}, {"desde": "25:00"}, {"whisper": "otro"}):
        datos = {"whisper": "small", "cuando": "franja", "desde": "22:00", "hasta": "07:00", "resumen": "no", **malo}
        r = TestClient(web.app).post("/reuniones/accion", data={"que": "proceso", **datos}, follow_redirects=False)
        assert "No+se+hizo" in r.headers["location"].replace("%20", "+")
        assert reuniones.leer(reuniones._ajustes()) == antes, malo
