"""Qué acepta ahora mismo una ventana de tmux (C-0639, decisión 551).

El cuadro de texto de /trabajo lo pregunta antes de mandar nada. Se prueba con
programas de verdad en un tmux propio y no con dobles: la señal que parecía
buena —el pegado con marcas— salía igual con todos, y eso no lo dice un doble.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

import arnes_tmux
from hub import api, asistente, entrega, procesos, tmux, tui, web

con_tmux = pytest.mark.skipif(not shutil.which("tmux"), reason="hace falta tmux")

# Capturados de Claude Code 2.1.354 el 30-dic, a 40 y a 44 columnas.
PREGUNTA_A_40 = """\
❯ Pregúntame qué prefiero
────────────────────────────────────────
 ☐ Bebida

¿Té o café?

❯ 1. Té
     Té
  2. Café
     Café
  3. Type something.
────────────────────────────────────────
  4. Chat about this

Enter to select · ↑/↓ to navigate · Esc
to cancel
"""
PREGUNTA_A_44 = PREGUNTA_A_40.replace("· Esc\nto cancel", "· Esc to\ncancel").replace("─" * 40, "─" * 44)
REBOBINAR = """\
 Rewind

 Restore the code and/or conversation
 to the point before…

 ❯ (current)

 Enter to continue · Esc to exit
"""
CUADRO = "● Hecho\n\n" + "─" * 40 + "\n❯ {}\n" + "─" * 40 + "\n  ? for shortcuts\n"


@pytest.fixture
def ventana(monkeypatch, request, tmp_path):
    """`ventana(orden)` corre la orden en una bash limpia y devuelve su índice."""
    zocalo = arnes_tmux.nombre("entrada")
    monkeypatch.setenv("HUB_TMUX_SOCKET", zocalo)
    monkeypatch.delenv("TMUX", raising=False)
    request.addfinalizer(lambda: arnes_tmux.apagar(zocalo))

    def orden(*args: str) -> str:
        return subprocess.run([*tmux.orden_base(), *args], capture_output=True, text=True,
                              check=True, timeout=10).stdout.strip()

    bash = "env PS1='$ ' bash --norc --noprofile"
    orden("new-session", "-d", "-s", "demo", "-x", "44", "-y", "30", "-c", str(tmp_path), bash)

    def abrir(escrito: str = "", programa: str = bash) -> int:
        indice = orden("new-window", "-d", "-P", "-F", "#{window_index}", "-t", "demo", "-c", str(tmp_path), programa)
        if escrito:
            hasta(lambda: "$" in orden("capture-pane", "-p", "-t", f"demo:{indice}"))
            orden("send-keys", "-t", f"demo:{indice}", "-l", escrito)
            orden("send-keys", "-t", f"demo:{indice}", "Enter")
        return int(indice)

    abrir.tmux = orden
    return abrir


def hasta(cumple, tope: float = 8.0):
    limite = time.monotonic() + tope
    while time.monotonic() < limite:
        if visto := cumple():
            return visto
        time.sleep(0.05)
    pytest.fail("no llegó a pasar")


def _agente_de_mentira(tmp_path, pantalla: str, nombre: str = "claude") -> str:
    """Un proceso que tmux ve con ese nombre, con su pantalla y en modo crudo, como el de verdad."""
    guion = tmp_path / f"pantalla-{abs(hash(pantalla))}.py"
    guion.write_text(f"import sys, time, tty\ntty.setraw(0)\n"
                     f"sys.stdout.write({pantalla!r}.replace('\\n', '\\r\\n')); sys.stdout.flush()\ntime.sleep(60)\n",
                     encoding="utf-8")
    return f"bash -c 'exec -a {nombre} python3 {guion}'"


# ── con programas de verdad ──────────────────────────────────────────────────

@con_tmux
@pytest.mark.parametrize("orden,conocido,clave,limite,completa", [
    ("", True, False, None, False),                                             # la shell en su prompt
    ("cat", True, False, 4095, False),
    ("read -s x", False, True, 4095, False),
    ("python3 -c 'import getpass; getpass.getpass()'", False, True, 4095, False),
    ("python3 -c 'import time, tty; tty.setraw(0); print(1); time.sleep(60)'", False, False, None, False),
    ("printf '\\033[?1049h'; python3 -c 'import time, tty; tty.setraw(0); time.sleep(60)'", False, False, None, True),
])
def test_dice_que_acepta_cada_programa(ventana, orden, conocido, clave, limite, completa):
    indice = ventana(orden)
    esperado = {"agente": None, "listo": False, "pregunta": False, "resumido": False, "historial": None,
                "conocido": conocido, "clave": clave, "renglon_max": limite, "pantalla_completa": completa}

    def visto():
        e = api.entrada_de_ventana("demo", indice)
        return e and {k: v for k, v in e.items() if k != "panel"} == esperado

    hasta(visto)


@con_tmux
@pytest.mark.skipif(not shutil.which("vim") and not shutil.which("less"), reason="hace falta vim o less")
def test_un_programa_a_pantalla_completa_se_nota(ventana, tmp_path):
    (tmp_path / "largo.txt").write_text("renglón\n" * 200, encoding="utf-8")
    for orden in [o for o in ("vim -u NONE largo.txt", "less largo.txt") if shutil.which(o.split()[0])]:
        indice = ventana(orden)
        hasta(lambda: api.entrada_de_ventana("demo", indice)["pantalla_completa"])


def _se_queda_en(ventana, orden: str, conocido: bool) -> None:
    """Cuando el programa ya lee tecla a tecla —no antes, mientras arranca—, qué se dice de él."""
    indice = ventana(orden)
    panel = ventana.tmux("display-message", "-p", "-t", f"demo:{indice}", "#{pane_id}")
    pid = int(ventana.tmux("display-message", "-p", "-t", panel, "#{pane_pid}"))
    if orden:
        # Ya no manda en el terminal la bash de la ventana, o es otra la que lee.
        hasta(lambda: procesos._stat(pid)[5] != str(pid))
    hasta(lambda: not tmux.modo_de_entrada(panel)["canonico"])
    e = api.entrada_de_ventana("demo", indice)
    assert (e["conocido"], e["pantalla_completa"], e["clave"]) == (conocido, False, False)


@con_tmux
@pytest.mark.parametrize("orden", ["", "bash --norc", "python3 -q", "node"])
def test_en_una_shell_o_un_interprete_lo_escrito_es_un_texto(ventana, orden):
    if orden and not shutil.which(orden.split()[0]):
        pytest.skip(f"no hay {orden}")
    _se_queda_en(ventana, orden, True)


@con_tmux
@pytest.mark.parametrize("orden", [
    "less -X largo.txt",
    # 🔴 Aquí tmux dice que corre la orden con la que nació la ventana: `seq` ya no está.
    "seq 500 | less -X",
    # Quien manda en el terminal parece una conexión, pero lee el paginador de al lado.
    "(exec -a ssh seq 100000) | less -X",
    "git log",
    "bash -c 'read -n1 x; sleep 60'",
    "bash guion.sh",
    "python3 teclas.py",
])
def test_en_lo_que_toma_cada_letra_como_una_orden_no(ventana, tmp_path, monkeypatch, orden):
    """Ni ocupan la pantalla entera ni leen de otra forma que una shell: por eso
    la lista es de lo que sí, y no de lo que no."""
    if not shutil.which("less") or not shutil.which("git"):
        pytest.skip("hacen falta less y git")
    (tmp_path / "largo.txt").write_text("renglón\n" * 200, encoding="utf-8")
    (tmp_path / "guion.sh").write_text("read -sn1 -p 'pulsa algo'; sleep 60\n", encoding="utf-8")
    (tmp_path / "teclas.py").write_text("import tty, time\ntty.setraw(0)\ntime.sleep(60)\n", encoding="utf-8")
    if orden == "git log":
        def git(*args):
            subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.com", *args], cwd=tmp_path,
                           check=True, capture_output=True, timeout=20)
        git("init", "-q")
        git("commit", "-q", "--allow-empty", "-m", "\n".join(["uno"] + ["renglón"] * 100))
        git("config", "core.pager", "less -X")
    _se_queda_en(ventana, orden, False)


@pytest.mark.parametrize("argv,solo,conocido", [
    (["-bash"], True, True),
    (["/usr/bin/zsh", "-l"], True, True),
    (["bash", "x.sh"], True, False),
    (["python3.12", "-i"], True, True),
    (["python3", "-m", "pdb", "x.py"], True, False),
    (["python3", "-cimport x"], True, False), (["python3", "-mpdb"], True, False), (["node", "--eval=x()"], True, False),
    (["python3", "-iq"], True, True),
    (["/v/bin/python", "/v/bin/ipython", "--no-banner"], True, True),
    (["node", "servidor.js"], True, False),
    (["psql", "-h", "x", "-U", "y"], True, True),
    (["psql", "-h", "x", "-U", "y"], False, False),        # con su paginador delante
    (["mysql"], True, True), (["mariadb"], True, True), (["sqlite3", "x.db"], True, True),
    (["ssh", "servidor"], False, True),                    # el hijo es su `ProxyCommand`
    (["sftp", "servidor"], True, True), (["mosh-client"], True, True),
    (["top"], True, False), (["fzf"], True, False), (["docker", "exec", "-it", "x", "bash"], True, False),
])
def test_la_lista_de_donde_se_manda_es_cerrada(monkeypatch, argv, solo, conocido):
    monkeypatch.setattr(procesos, "en_primer_plano", lambda pid: (argv, solo))
    assert tui.recibe_texto({"canonico": False, "eco": False, "pid": 1}) is conocido


def test_si_no_se_sabe_que_programa_es_no_se_manda(monkeypatch):
    monkeypatch.setattr(procesos, "en_primer_plano", lambda pid: None)
    for modo in ({"canonico": False, "eco": False, "pid": 1}, {"canonico": False, "eco": False, "pid": None},
                 {"canonico": False, "eco": True, "pid": 1}):
        assert tui.recibe_texto(modo) is False


# ── qué ventana enseña cada terminal ─────────────────────────────────────────

def _que_ensena(ws, pregunta: int) -> dict:
    ws.send_text(json.dumps({"accion": "panel", "pregunta": pregunta}))
    while True:
        m = ws.receive()
        if m.get("text"):
            return json.loads(m["text"])


@con_tmux
def test_cada_terminal_dice_que_panel_ensena_ella_y_nadie_mas(ventana):
    """🔴 Dos aparatos con la misma sesión ven cada uno su ventana. Tocar la barra
    de tmux cambia la de uno sin que su página se entere: sólo lo sabe el servidor."""
    uno, dos = ventana(), ventana()
    panel = {i: ventana.tmux("display-message", "-p", "-t", f"demo:{i}", "#{pane_id}") for i in (uno, dos)}
    http = TestClient(web.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
    with http.websocket_connect(f"/ws/terminal/demo?ventana={uno}") as a, \
            http.websocket_connect(f"/ws/terminal/demo?ventana={dos}") as b:
        assert _que_ensena(a, 7) == {"pregunta": 7, "panel": panel[uno]}
        assert _que_ensena(b, 8) == {"pregunta": 8, "panel": panel[dos]}
        espejos = ventana.tmux("list-sessions", "-F", "#{session_name} #{window_index}").splitlines()
        de_a = next(l.split()[0] for l in espejos if l.startswith("hub-") and l.endswith(f" {uno}"))
        ventana.tmux("select-window", "-t", f"{de_a}:{dos}")          # lo que hace la barra
        assert _que_ensena(a, 9)["panel"] == panel[dos]
        ventana.tmux("select-window", "-t", f"{de_a}:{uno}")
        assert _que_ensena(b, 10)["panel"] == panel[dos]
        # Lo que no se entiende no rompe la conexión ni se contesta.
        for raro in ('{"accion": "panel"}', '{"accion": "panel", "pregunta": "x"}', "[]"):
            a.send_text(raro)
        assert _que_ensena(a, 11) == {"pregunta": 11, "panel": panel[uno]}


def test_una_pregunta_de_panel_rota_no_corta_la_terminal():
    for n in ("1e999", '"x"', "null", "[]"):
        assert web._control_de_terminal(None, "hub-x", '{"accion": "panel", "pregunta": %s}' % n) is None


@con_tmux
def test_el_renglon_maximo_es_el_que_de_verdad_cabe(ventana, tmp_path):
    """4.095 bytes con su Enter llegan enteros; con uno más, se pierde el final sin decir nada."""
    for largo, llega in ((4095, 4095), (4200, 4095)):
        destino = tmp_path / f"r{largo}"
        indice = ventana(f"cat > {destino}")
        hasta(lambda: api.entrada_de_ventana("demo", indice)["renglon_max"] == 4095)
        texto = tmp_path / "texto"
        texto.write_text("a" * largo, encoding="utf-8")
        ventana.tmux("load-buffer", "-b", "largo", str(texto))
        ventana.tmux("paste-buffer", "-b", "largo", "-t", f"demo:{indice}")
        ventana.tmux("send-keys", "-t", f"demo:{indice}", "Enter")
        hasta(lambda: destino.stat().st_size > 1)
        assert len(destino.read_text().strip()) == llega


@con_tmux
def test_con_el_historial_de_tmux_abierto_dice_cuanto_se_ha_subido(ventana):
    indice = ventana("for i in $(seq 200); do echo $i; done")
    hasta(lambda: "200" in ventana.tmux("capture-pane", "-p", "-t", f"demo:{indice}"))
    assert api.entrada_de_ventana("demo", indice)["historial"] is None
    ventana.tmux("copy-mode", "-e", "-t", f"demo:{indice}")
    assert api.entrada_de_ventana("demo", indice)["historial"] == 0
    ventana.tmux("send-keys", "-X", "-N", "12", "-t", f"demo:{indice}", "scroll-up")
    assert api.entrada_de_ventana("demo", indice)["historial"] == 12


@con_tmux
@pytest.mark.parametrize("pantalla,listo,pregunta,resumido", [
    (CUADRO.format(""), True, False, False),
    (CUADRO.format("hola"), True, False, False),
    (CUADRO.format("[Pasted text #1 +7 lines]"), True, False, True),
    (PREGUNTA_A_44, False, True, False),
    ("arrancando…\n", False, False, False),
], ids=["vacío", "con texto", "resumido", "pregunta", "arrancando"])
def test_de_claude_dice_si_esta_listo_si_pregunta_y_si_resume_lo_pegado(
        ventana, tmp_path, pantalla, listo, pregunta, resumido):
    indice = ventana(programa=_agente_de_mentira(tmp_path, pantalla))
    hasta(lambda: pantalla.strip()[:6] in ventana.tmux("capture-pane", "-p", "-t", f"demo:{indice}"))
    e = api.entrada_de_ventana("demo", indice)
    assert (e["agente"], e["listo"], e["pregunta"], e["resumido"]) == ("claude", listo, pregunta, resumido)
    assert e["pantalla_completa"] is False


@con_tmux
def test_la_ruta_no_devuelve_ni_una_palabra_de_la_pantalla(ventana, tmp_path):
    """🔴 Contesta también a un aparato con la terminal remota cerrada: con texto
    dentro, sería la terminal por otra puerta."""
    indice = ventana(programa=_agente_de_mentira(tmp_path, CUADRO.format("contraseña-del-banco")))
    hasta(lambda: "contraseña-del-banco" in ventana.tmux("capture-pane", "-p", "-t", f"demo:{indice}"))
    r = TestClient(web.app).get(f"/api/sesion/demo/ventana/{indice}/entrada")
    e = r.json()
    assert e.pop("ok") is True
    assert set(e) == {"panel", "agente", "listo", "pregunta", "resumido", "conocido", "clave", "pantalla_completa",
                      "historial", "renglon_max"}
    assert tmux.PANEL_VALIDO.match(e.pop("panel")) and e.pop("agente") in {"claude", "codex", None}
    assert all(v is None or isinstance(v, (bool, int)) for v in e.values()), e
    assert "banco" not in json.dumps(r.json(), ensure_ascii=False)


@con_tmux
def test_lo_que_no_se_puede_mirar_se_dice_y_un_destino_raro_no_llega_a_tmux(ventana, monkeypatch):
    http = TestClient(web.app)
    assert http.get("/api/sesion/demo/ventana/99/entrada").json()["ok"] is False
    assert http.get("/api/sesion/no-existe/ventana/0/entrada").json()["ok"] is False
    monkeypatch.setattr(tmux, "_correr", lambda *a, **k: pytest.fail("llegó a tmux"))
    r = http.get("/api/sesion/demo;kill-server/ventana/0/entrada")
    assert r.status_code == 400 and r.json()["ok"] is False


def test_si_el_terminal_no_se_deja_leer_no_se_inventa_nada(monkeypatch):
    """Sin saberlo, «Enviar» no manda: `None` y no un «todo normal»."""
    for crudo in ("%1\t/dev/pts/no-existe\t0\t0\t\t12\n", "%2\t/dev/null\t0\t0\t\n", "%1\t\t0\t0\t\n", "\t\t\t\t\n"):
        monkeypatch.setattr(tmux, "_correr", lambda *a, _c=crudo, **k: _c)
        assert tmux.modo_de_entrada("%1") is None
    with pytest.raises(tmux.DestinoInvalido):
        tmux.modo_de_entrada("1; kill-server")


# ── los menús, a ancho de teléfono ───────────────────────────────────────────

@pytest.mark.parametrize("pantalla", [PREGUNTA_A_40, PREGUNTA_A_44, REBOBINAR], ids=["a 40", "a 44", "rebobinar"])
def test_un_menu_con_el_pie_partido_en_dos_sigue_siendo_un_menu(monkeypatch, pantalla):
    """🔴 Medido en el teléfono: el pie se parte y no se veía. El panel pasaba por
    listo, y lo que entrega el hub habría elegido la primera opción con su Enter."""
    assert asistente.menu_abierto(pantalla)
    monkeypatch.setattr(tmux, "capturar_panel", lambda *a, **k: pantalla)
    monkeypatch.setattr(tmux, "titulo_panel", lambda p: "✳ Algo")
    monkeypatch.setattr(tmux, "comando_de_panel", lambda p: "claude")
    assert not asistente.listo("%1")
    apto, motivo = entrega.panel_apto("%1")
    assert not apto and "esperando que contestes" in motivo


def test_el_cuadro_de_siempre_no_pasa_por_menu():
    assert not asistente.menu_abierto(CUADRO.format("hola"))


def test_un_pegado_resumido_se_reconoce_en_los_dos_agentes(monkeypatch):
    for agente, linea in ((tui.CLAUDE, "❯ [Pasted text #2]"), (tui.CODEX, "› [Pasted Content 1443 chars]")):
        for texto, espera in ((linea, True), (linea[:2] + "hola", False)):
            pantalla = "─" * 40 + f"\n{texto}\n" + "─" * 40
            monkeypatch.setattr(tmux, "capturar_panel", lambda *a, _p=pantalla, **k: _p)
            assert tui.pegado_resumido(agente, "%1") is espera
