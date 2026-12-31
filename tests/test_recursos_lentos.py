"""Lo encendido que cuesta preguntar: tareas programadas y Windows (C-0604)."""

import json
import subprocess

import pytest

from hub import diagnostico, recursos_lentos, servicios
from hub.reloj import ahora

SECRETO = "sk-no-debe-salir"


@pytest.mark.parametrize("orden", [
    "python3 -m modulo {}", "cd /x && uv run python -m a.b {} >> /x/l 2>&1", "sudo -n /usr/local/bin/respaldo {}",
    "sudo -E foo {}", "sudo -u ana -- foo {}", "ionice -c3 rclone {}", "nice -n10 foo {}", "nice -19 foo {}",
    "bash -x /x/guion {}", "npx -y paquete {}", "env -i foo {}", "setsid -f foo {}", "uv run --quiet foo {}",
    "php -q /x/artisan {}", "node --no-warnings /x/app {}", "python3 -m mod https://api/x/{}", "perl -ne {}", "bash -xc {}",
    "ionice -c 3 {}", "nice -n 10 foo {}", "timeout 5 foo {}", "foo {}", "foo && bar --x {} | tee {}"])
@pytest.mark.parametrize("llave", [SECRETO, "HUNTER2", "123abc"])
def test_lo_que_va_detras_del_programa_no_sale_nunca(orden, llave):
    """Los casos del revisor: tras una opción sin valor se saltaba el programa
    y se tomaba lo siguiente, que puede ser una llave."""
    assert llave not in recursos_lentos.programa_de(orden.replace("{}", llave))


@pytest.mark.parametrize(("orden", "sale"), [
    ("/usr/bin/python3 /home/x/respaldo.py --llave " + SECRETO, "respaldo.py"),
    (f"TOKEN={SECRETO} /opt/rclone sync /a /b >> /tmp/x.log 2>&1", "rclone"),
    ("cd /home/x/repo && .venv/bin/python -u scripts/recolector.py", "recolector.py"),
    ("flock -n /tmp/a.lock timeout 30m bash /x/corre.sh", "corre.sh"),
    ("bash -lc 'cd /x && ./guion.sh uno'", "guion.sh"),
    ("[ -e /x/pausa ] || /x/avisa.sh", "avisa.sh"),
    (f"curl -H 'Authorization: {SECRETO}' https://x.example/{SECRETO}", "curl"),
    (f"echo {SECRETO} | /x/manda.sh", "echo"),
    (f"python3 -c 'print(\"{SECRETO}\")'", ""),
    (f"'{SECRETO} con espacios'", ""),
    (f"node -e {SECRETO}", ""), (f"sudo -u {SECRETO} rclone sync", ""), (f"uv run --project /x/{SECRETO} tarea.py", ""),
    ("bash 'sin cerrar", ""), ("", ""),
])
def test_de_una_orden_sale_su_programa_y_nunca_lo_demas(orden, sale):
    assert recursos_lentos.programa_de(orden) == sale


@pytest.mark.parametrize(("campos", "sale"), [
    ("*/15 * * * *", "cada 15 min"), ("7 * * * *", "cada hora"), ("* * * * *", "cada minuto"),
    ("30 22 * * 1-5", "a las 22:30, de lunes a viernes"), ("5 0,6,12 * * *", "a las 0:05, 6:05, 12:05"),
    ("0 */6 * * *", "cada 6 h"), ("0 9 * * 0", "a las 9:00, los domingos"), ("0 9 * * 7", "a las 9:00, los domingos"),
    ("@reboot", "al encender"), ("0 9 1 * *", "0 9 1 * *"), ("*/5 9-17 * * *", "*/5 9-17 * * *"), ("*/45 * * * *", "*/45 * * * *"),
    ("*/90 * * * *", "*/90 * * * *"), ("0 */5 * * *", "0 */5 * * *"), ("*/0 * * * *", "*/0 * * * *"), ("0 9 * * 1,3", "0 9 * * 1,3"),
])
def test_la_hora_de_cron_se_dice_en_claro_y_si_no_se_sabe_tal_cual(campos, sale):
    assert recursos_lentos.cuando_cron(campos.split()) == sale


CRON = f"""# un comentario
MAILTO=x@y.example
CLAVE = {SECRETO}
*/5 * * * * /x/uno.sh {SECRETO}
@daily /x/dos.sh
esto no es nada
"""
WIN = {"puertos": [{"p": 25565, "n": "java"}, {"p": 445, "n": "System"}, {"p": 8787, "n": "wslrelay"}, {"p": 25565, "n": "java"}],
       "tareas": [{"n": "Mía", "e": "Ready", "u": "yo", "x": "wsl.exe", "p": "2026-12-23T11:00:00+00:00", "d": ["Logon", "Logon", "Daily"]},
                  {"n": "Updater", "e": "Ready", "u": "yo", "x": "Update.exe", "p": None, "d": ["Time"]},
                  {"n": "DelSistema", "e": "Disabled", "u": "SYSTEM", "x": "cmd.exe", "p": None, "d": None}]}


@pytest.fixture
def maquina(monkeypatch):
    m = {"crontab": CRON, "systemctl": json.dumps([{"unit": "copia.timer", "activates": "copia.service", "next": 1797999601783779},
                                                   {"unit": "quieta.timer", "activates": "quieta.service", "next": None}]), "windows": WIN}

    def _run(orden, **_):
        if m[orden[0]] is None:
            raise subprocess.TimeoutExpired(orden, 1)
        if isinstance(m[orden[0]], tuple):
            return subprocess.CompletedProcess(orden, 1, "", m[orden[0]][0])
        return subprocess.CompletedProcess(orden, 0, m[orden[0]], "")

    def _windows():
        if isinstance(m["windows"], Exception):
            raise m["windows"]
        return m["windows"]
    monkeypatch.setattr(recursos_lentos.subprocess, "run", _run)
    monkeypatch.setattr(diagnostico, "encendido", _windows)
    return m


def test_se_guarda_lo_programado_en_los_tres_sitios_sin_la_orden(con, maquina):
    assert recursos_lentos.escanear(con) == 7
    tareas = {t["nombre"]: t for t in recursos_lentos.tareas(con)}
    assert set(tareas) == {"uno.sh", "dos.sh", "copia", "quieta", "Mía", "Updater", "DelSistema"}
    assert tareas["Mía"]["cuando"] == "al iniciar sesión, cada día" and tareas["Mía"]["proxima"].startswith("2026-12-23T11")
    assert [n for n, t in tareas.items() if not t["propia"]] == ["DelSistema", "Updater"]
    assert [n for n, t in tareas.items() if not t["activa"]] == ["quieta", "DelSistema"]
    assert tareas["copia"]["proxima"] == "2026-12-23T04:20:01+00:00"
    assert SECRETO not in "\n".join(con.iterdump())


def test_de_windows_salen_sus_puertos_sin_los_que_solo_reenvia(con, maquina):
    assert recursos_lentos.windows(con) is None
    recursos_lentos.escanear(con)
    w = recursos_lentos.windows(con)
    assert w["puertos"] == {25565: "java", 445: "System"} and w["programas"] == [{"nombre": "java", "puertos": [25565]}]


@pytest.mark.parametrize(("linea", "sale"), [
    (r'"D:\hub-widget\.venv\Scripts\pythonw.exe" D:\hub-widget\widget.py', ("widget.py", "hub-widget")),
    (r'"C:\Program Files\nodejs\node.exe" "C:\Mis cosas\lector uno\anfitrion.js" --clave SECRETO', ("anfitrion.js", "lector uno")),
    ("node.exe --api-key SECRETO dist/index.js", ("index.js", "")),
    ("node.exe --clave=SECRETO/x.js", None),
    ("node.exe SECRETO/a/index.js", ("index.js", "")),
    ('python.exe -c "abrir SECRETO tarea.py"', None),
    ("python.exe -m http.server", None), ("", None)])
def test_de_la_linea_de_un_guion_de_windows_solo_sale_su_archivo(monkeypatch, linea, sale):
    """En una línea de órdenes se escriben llaves (regla dura 5)."""
    linea = linea.replace("SECRETO", SECRETO)
    monkeypatch.setattr(diagnostico, "_powershell", lambda *a: ({"puertos": {"p": 1, "n": "x"}, "tareas": [], "guiones": linea}, []))
    d = diagnostico.encendido()
    assert d["guiones"] == ([{"g": sale[0], "c": sale[1]}] if sale else []) and SECRETO not in json.dumps(d)


def test_lo_que_se_abre_con_la_sesion_y_los_guiones_sin_puerto_tambien_salen(con, maquina):
    maquina["windows"] = {**WIN, "inicio": [{"n": "Widget", "x": "pythonw.exe"}, {"n": "agente", "x": "agente.vbs"}, {"n": "Tailscale", "x": "tailscale-ipn.exe"}],
                          "guiones": [{"g": "widget.py", "c": "hub-widget"}, {"g": "widget.py", "c": "hub-widget"}, {"g": "agente.py", "c": ""}]}
    recursos_lentos.escanear(con)
    solas = {t["nombre"]: t["propia"] for t in recursos_lentos.tareas(con) if t["cuando"] == "al iniciar sesión"}
    assert solas == {"Widget": True, "agente": True, "Tailscale": False}
    w = recursos_lentos.windows(con)
    assert w["programas"] == [{"nombre": "agente.py", "puertos": []}, {"nombre": "java", "puertos": [25565]}, {"nombre": "widget.py (hub-widget)", "puertos": []}]
    assert w["puertos"] == {25565: "java", 445: "System"}, "el 0 no es un puerto"


def test_si_un_sitio_no_contesta_se_queda_lo_suyo_y_lo_demas_se_apunta(con, maquina):
    recursos_lentos.escanear(con)
    maquina.update(crontab=None, systemctl="", windows=diagnostico.NoContesto("no"))
    with pytest.raises(diagnostico.NoContesto):
        recursos_lentos.escanear(con)
    assert len(recursos_lentos.tareas(con)) == 7 and recursos_lentos.windows(con)
    # Falló, y no es que no haya: sólo «no crontab for» dice que no hay.
    maquina.update(crontab=("Permission denied",), systemctl=("Failed to connect to bus",), windows={**WIN, "tareas": None})
    recursos_lentos.escanear(con)
    assert len(recursos_lentos.tareas(con)) == 7
    maquina.update(crontab=("no crontab for x",), windows=diagnostico.NoContesto("no"))
    with pytest.raises(diagnostico.NoContesto):
        recursos_lentos.escanear(con)
    assert {t["origen"] for t in recursos_lentos.tareas(con)} == {"systemd", "windows"}


def test_sin_windows_debajo_no_hay_nada_suyo_ni_es_un_fallo(con, maquina):
    maquina["windows"] = diagnostico.SinWindows("no")
    assert recursos_lentos.escanear(con) == 4 and recursos_lentos.windows(con) is None


@pytest.mark.parametrize("dice", [({}, ["PowerShell no terminó"]), ({"puertos": [], "tareas": []}, [])])
def test_un_windows_sin_puertos_es_que_no_contesto(monkeypatch, dice):
    monkeypatch.setattr(diagnostico, "_powershell", lambda *a: dice)
    with pytest.raises(diagnostico.NoContesto):
        diagnostico.encendido()


@pytest.mark.parametrize(("tareas", "sale"), [(None, None), ([], []), ({"n": "x"}, [{"n": "x"}])])
def test_uno_solo_no_llega_como_lista_y_no_contestar_no_es_no_tener(monkeypatch, tareas, sale):
    monkeypatch.setattr(diagnostico, "_powershell", lambda *a: ({"puertos": {"p": 1, "n": "x"}, "tareas": tareas}, []))
    assert diagnostico.encendido() == {"puertos": [{"p": 1, "n": "x"}], "tareas": sale, "inicio": [], "guiones": []}


@pytest.mark.parametrize(("nucleo", "sale"), [("6.18-microsoft-standard-WSL2", diagnostico.NoContesto), ("6.8-generic", diagnostico.SinWindows)])
def test_en_wsl_no_poder_lanzar_windows_no_es_no_tenerlo(monkeypatch, nucleo, sale):
    def _no(*a):
        raise diagnostico.SinWindows("interoperabilidad apagada")
    monkeypatch.setattr(diagnostico, "_powershell", _no)
    monkeypatch.setattr(diagnostico.os, "uname", lambda: type("U", (), {"release": nucleo})())
    with pytest.raises(sale):
        diagnostico.encendido()


def test_con_docker_apagado_lo_de_hace_un_rato_no_sigue_encendido(con):
    for nombre, cuando in (("ahora", ahora()), ("antes", "2026-11-01T10:00:00+00:00")):
        con.execute("INSERT INTO servicio (contenedor, estado, puertos, medido_en) VALUES (?, 'running', '', ?)", (nombre, cuando))
    assert [c["contenedor"] for c in servicios.encendidos(con)] == ["ahora"]


def test_los_puertos_de_un_contenedor_son_los_que_ocupa_aqui():
    f = servicios.puertos_publicados
    assert f("0.0.0.0:5433->5432/tcp, [::]:5433->5432/tcp, 9000/tcp") == [5433]
    assert f("127.0.0.1:8000-8002->8000-8002/tcp") == [8000, 8001, 8002] and f("") == []
