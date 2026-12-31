"""Sin resumen, o hecho en esta máquina con Ollama (C-0215 fase 4, decisión 550
del hub). El Ollama de aquí es de mentira: escucha, apunta y contesta."""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from reuniones import procesar, resumir

BUENO = {"titulo": "T", "resumen": "R", "decisiones": ["d"], "tareas": [{"quien": "Yo", "que": "x", "cuando": ""}],
         "para_mi": [], "preguntas_abiertas": [], "momentos": []}


class Falso(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _dar(self, codigo, r):
        b = json.dumps(r).encode()
        self.send_response(codigo)
        self.send_header("content-length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self._dar(200, {"models": self.server.modelos})

    def do_POST(self):
        p = json.loads(self.rfile.read(int(self.headers["content-length"])))
        self.server.pedidos.append(p)
        self._dar(*self.server.contesta(p))


@pytest.fixture
def ollama(monkeypatch):
    s = ThreadingHTTPServer(("127.0.0.1", 0), Falso)
    s.pedidos, s.modelos = [], [{"name": "qwen:8b"}]
    s.contesta = lambda p: (200, {"message": {"content": json.dumps(BUENO)}, "done_reason": "stop"})
    monkeypatch.setattr(resumir, "OLLAMA", f"http://127.0.0.1:{s.server_port}")
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


@pytest.fixture
def local(monkeypatch):
    monkeypatch.setenv("REUNIONES_RESUMEN", "local")
    monkeypatch.setenv("REUNIONES_OLLAMA_MODELO", "qwen:8b")
    monkeypatch.setattr(resumir, "con_claude", lambda *a: pytest.fail("la transcripción iba a salir a Claude"))


@pytest.fixture
def reunion(tmp_path, monkeypatch):
    monkeypatch.setenv("REUNIONES_RAIZ", str(tmp_path))
    d = tmp_path / "20261230-101500"
    d.mkdir()
    (d / "transcripcion.json").write_text(json.dumps([{"ini": 0, "fin": 1, "texto": "hola", "quien": "Persona 1"}]))
    return d


def _estado(d):
    return json.loads((d / "procesado.json").read_text())


def test_sin_elegir_nada_lo_hace_claude_como_siempre(reunion, monkeypatch):
    monkeypatch.delenv("REUNIONES_RESUMEN", raising=False)
    monkeypatch.setattr(resumir, "con_claude", lambda md: {**BUENO, "titulo": "de Claude"})
    procesar.procesar(reunion)
    assert json.loads((reunion / "resumen.json").read_text())["titulo"] == "de Claude"
    assert _estado(reunion)["resumido"] == {"con": "claude"} and _estado(reunion)["etapas"]["resumir"] == "hecho"


def test_en_local_no_se_llama_a_claude_y_queda_dicho_con_que_se_hizo(reunion, ollama, local):
    procesar.procesar(reunion)
    assert json.loads((reunion / "resumen.json").read_text()) == BUENO
    assert _estado(reunion)["resumido"] == {"con": "local", "modelo": "qwen:8b"}
    p = ollama.pedidos[0]
    assert "hola" in p["messages"][1]["content"] and p["options"]["num_ctx"] == resumir.CONTEXTO and p["stream"] is False


@pytest.mark.parametrize("rompe", ["apagado", "sin-modelo", "nube", "otro", "500", "a-medias", "no-json"])
def test_si_el_local_falla_se_dice_y_nunca_va_a_claude(reunion, ollama, local, monkeypatch, rompe):
    if rompe == "apagado":
        monkeypatch.setattr(resumir, "OLLAMA", "http://127.0.0.1:9")
    elif rompe == "sin-modelo":
        ollama.modelos = []
    elif rompe == "nube":
        ollama.modelos = [{"name": "qwen:8b", "remote_host": "https://ollama.com"}]
    elif rompe == "otro":
        monkeypatch.setenv("REUNIONES_RESUMEN", "loca")
    else:
        ollama.contesta = lambda p: {"500": (500, {"error": "sin memoria"}), "no-json": (200, {"message": {"content": "claro:"}}),
                                     "a-medias": (200, {"message": {"content": "{"}, "done_reason": "length"})}[rompe]
    with pytest.raises(RuntimeError):
        procesar.procesar(reunion)
    assert _estado(reunion)["estado"] == "fallo" and _estado(reunion)["error"]
    assert not (reunion / "resumen.json").exists() and (reunion / "transcripcion.md").exists()
    if rompe in ("apagado", "sin-modelo", "nube", "otro"):
        assert not ollama.pedidos, "ni una palabra de la transcripción"


def test_no_pasa_por_el_proxy_del_sistema(reunion, ollama, local, monkeypatch):
    """Con `http_proxy` puesto, la transcripción saldría de la máquina hasta el proxy."""
    for k in ("http_proxy", "HTTP_PROXY", "all_proxy"):
        monkeypatch.setenv(k, "http://127.0.0.1:9")
    for k in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(k, raising=False)
    procesar.procesar(reunion)
    assert len(ollama.pedidos) == 1


def test_una_larga_va_por_partes_sin_perder_ni_una_linea(ollama, monkeypatch):
    monkeypatch.setattr(resumir, "TROZO", 200)
    texto = "".join(f"[00:{i:02d}:00] **Yo:** frase número {i}\n" for i in range(30)) + "x" * 450 + "\n"
    r = resumir.con_ollama(texto, "qwen:8b")
    partes = [p["messages"][1]["content"] for p in ollama.pedidos]
    assert "".join(partes[:-1]) == texto and max(map(len, partes)) <= 200
    assert r["titulo"] == "T" and len(r["decisiones"]) == len(partes) - 1


def test_lo_que_no_trae_la_forma_pedida_no_llega_a_la_pagina(ollama):
    ollama.contesta = lambda p: (200, {"message": {"content": json.dumps({"titulo": None, "tareas": "ninguna"})}})
    r = resumir.con_ollama("hola", "qwen:8b")
    assert r["titulo"] == "" and r["tareas"] == [] and r["momentos"] == []


def test_sin_resumen_se_transcribe_y_acaba_bien(reunion, monkeypatch):
    monkeypatch.setenv("REUNIONES_RESUMEN", "no")
    monkeypatch.setattr(resumir, "hacer", lambda *a: pytest.fail("no tocaba"))
    procesar.procesar(reunion)
    assert _estado(reunion)["estado"] == "hecho" and "no se hizo" in _estado(reunion)["etapas"]["resumir"]
    assert not (reunion / "resumen.json").exists()


def test_sin_resumen_poner_nombres_no_borra_el_que_ya_habia(reunion, monkeypatch):
    monkeypatch.setenv("REUNIONES_RESUMEN", "no")
    (reunion / "resumen.json").write_text(json.dumps(BUENO))
    monkeypatch.setattr(sys, "argv", ["reuniones", "nombres", reunion.name, "Persona 1=Ana", "--resumen"])
    procesar.main()
    assert (reunion / "resumen.json").exists() and "**Ana:**" in (reunion / "transcripcion.md").read_text()


# ── lo que se resumió aquí o no se resumió no acaba en Claude sin pedirlo ──

def _orden(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["reuniones", *args])
    procesar.main()


@pytest.mark.parametrize("orden", [["nombres", "Persona 1=Ana"], ["voces"]])
def test_sin_pedir_el_resumen_no_se_hace_aunque_no_haya(reunion, monkeypatch, orden):
    """Procesada sin resumen y vuelta después a Claude: poner un nombre con
    «Rehacer el resumen» quitado mandaba la reunión entera."""
    monkeypatch.setenv("REUNIONES_RESUMEN", "no")
    procesar.procesar(reunion, separar=False)
    monkeypatch.delenv("REUNIONES_RESUMEN")
    monkeypatch.setattr(resumir, "con_claude", lambda *a: pytest.fail("nadie pidió el resumen"))
    monkeypatch.setattr(procesar.voces, "separar", lambda c: json.loads((c / "transcripcion.json").read_text()))
    _orden(monkeypatch, orden[0], reunion.name, *orden[1:])
    assert _estado(reunion)["estado"] == "hecho" and not (reunion / "resumen.json").exists()


@pytest.mark.parametrize("como", ["no", "local"])
def test_queda_marcada_para_siempre_como_reservada_tambien_si_el_local_falla(reunion, monkeypatch, como):
    """El hub lo mira para que el secretario no la lea solo, ni siquiera
    cuando después se resume con Claude."""
    monkeypatch.setenv("REUNIONES_RESUMEN", como)
    monkeypatch.setattr(resumir, "OLLAMA", "http://127.0.0.1:9")
    if como == "local":
        with pytest.raises(RuntimeError):
            procesar.procesar(reunion)
    else:
        procesar.procesar(reunion)
    assert _estado(reunion)["reservada"] is True
    monkeypatch.delenv("REUNIONES_RESUMEN")
    monkeypatch.setattr(resumir, "con_claude", lambda md: BUENO)
    procesar.procesar(reunion)
    assert _estado(reunion)["resumido"] == {"con": "claude"} and _estado(reunion)["reservada"] is True


def test_con_claude_o_teniendo_ya_su_resumen_no_se_marca(reunion, monkeypatch):
    monkeypatch.delenv("REUNIONES_RESUMEN", raising=False)
    monkeypatch.setattr(resumir, "con_claude", lambda md: BUENO)
    procesar.procesar(reunion)
    monkeypatch.setenv("REUNIONES_RESUMEN", "no")
    _orden(monkeypatch, "nombres", reunion.name, "Persona 1=Ana", "--resumen")
    assert "reservada" not in _estado(reunion)


# ── que quepa ──

#: Lo peor que se midió con una transcripción de frases cortas y pantalla
#: cambiante: 17 126 tokens en 36 000 letras.
TOKENS_POR_LETRA = 17_126 / 36_000


def test_un_trozo_cabe_en_el_contexto_con_las_instrucciones_y_la_respuesta(ollama):
    """Lo que no cabe, el modelo no lo lee y nadie lo dice."""
    texto = "".join(f"[00:{i // 60 % 60:02d}:{i % 60:02d}] **Yo:** sí, vale\n" for i in range(3000))
    resumir.con_ollama(texto, "qwen:8b")
    for p in ollama.pedidos:
        entra = sum(len(m["content"]) for m in p["messages"]) * TOKENS_POR_LETRA
        assert entra * 1.1 + p["options"]["num_predict"] <= p["options"]["num_ctx"]


def test_las_marcas_de_captura_no_ocupan_sitio_en_el_modelo_local(ollama):
    resumir.con_ollama("[00:00:01] **Yo:** hola\n📷 [00:00:02] cambió la pantalla (000002.jpg)\n", "qwen:8b")
    assert "📷 [" not in ollama.pedidos[0]["messages"][1]["content"]


def test_una_larguisima_junta_los_resumenes_por_tandas_y_no_corta_ninguno(ollama, monkeypatch):
    monkeypatch.setattr(resumir, "TROZO", 200)
    largo = {**BUENO, "resumen": "r" * 80}
    ollama.contesta = lambda p: (200, {"message": {"content": json.dumps(
        largo if "tareas" in p["format"]["properties"] else {"titulo": "T", "resumen": "corto"})}})
    r = resumir.con_ollama("".join(f"[00:{i:02d}:00] **Yo:** frase {i}\n" for i in range(60)), "qwen:8b")
    de_juntar = "".join(p["messages"][1]["content"] for p in ollama.pedidos if "tareas" not in p["format"]["properties"])
    partes = [p for p in ollama.pedidos if "tareas" in p["format"]["properties"]]
    assert de_juntar.count("r" * 80) == len(partes) > 3 and r["resumen"] == "corto"


def test_antes_de_llamar_al_modelo_local_se_sueltan_whisper_y_el_de_las_voces(reunion, ollama, local, monkeypatch):
    monkeypatch.setattr(procesar.voces, "_TUBERIA", object())
    monkeypatch.setattr(procesar.transcribir, "_MODELO", object())
    vistos = []
    ollama.contesta = lambda p: vistos.append((procesar.voces._TUBERIA, procesar.transcribir._MODELO)) or (
        200, {"message": {"content": json.dumps(BUENO)}})
    procesar.procesar(reunion)
    assert vistos == [(None, None)]
