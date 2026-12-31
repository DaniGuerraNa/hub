"""Cuánto va de la semana de Claude y hasta dónde le deja el dueño (C-0607, 533)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import pytest

from hub import ajustes_claude, config, equipos, reparto, semana

A, B = (f"{x * 8}-0000-4000-8000-{x * 12}" for x in "ab")
FIN = int(time.time()) + 200_000


@pytest.fixture
def cl(con, tmp_path, monkeypatch):
    """Una carpeta de Claude Code y otra del hub, y el hook corrido de verdad."""
    monkeypatch.setattr(config, "HUB_HOME", tmp_path / "hub")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    (tmp_path / "claude").mkdir()

    class Cl:
        def va(self, usado, fin=FIN, late=True, de=None):
            (tmp_path / "claude" / "ultimo-uso.json").write_text(json.dumps({**({"session_id": de} if de else {}), "rate_limits": {"seven_day": {"used_percentage": usado, "resets_at": fin}}}))
            if late:
                semana.publicar(con)

        def limite(self, ambito, blando, duro):
            semana.poner(con, ambito, blando, duro)
            semana.publicar(con)

        def dice(self, evento="UserPromptSubmit", yo=A, entorno=None, **mas):
            r = subprocess.run([sys.executable, "-I", "-S", str(ajustes_claude.SEMANA), str(semana.archivo().parent)], capture_output=True, text=True, timeout=10, check=True,
                               input=json.dumps({"hook_event_name": evento, "session_id": yo, "cwd": "/", **mas}), env={"CLAUDE_CONFIG_DIR": str(tmp_path / "claude"), **(entorno or {})})
            assert not r.stderr
            return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if r.stdout else ""
    return Cl()


def test_vale_la_mayor_de_la_semana_aunque_una_sesion_parada_escriba_la_suya(con, cl):
    for usado in (49, 58, 37):
        cl.va(usado)
    assert semana.uso() == (58, FIN)
    cl.va(3, FIN + 604_800)
    assert semana.uso() == (3, FIN + 604_800), "empezó otra: la de antes ya no cuenta"
    cl.va(58)
    assert semana.uso()[0] == 3, "y una que sigue en la vieja no la devuelve"


def test_sin_dato_o_de_una_semana_acabada_no_hay_cifra(con, cl):
    assert semana.uso() is None and cl.dice() == ""
    cl.va(90, time.time() - 5)
    assert semana.uso() is None and cl.dice() == ""
    assert "sin cifra" in semana.decir(con, A)


def test_al_empezar_sabe_lo_que_le_queda_y_luego_solo_lo_que_cambia(con, cl):
    cl.limite(semana.TODO, 60, 80)
    cl.va(41)
    dicho = cl.dice("SessionStart")
    assert "41 % gastado" in dicho and "19 puntos hasta el blando y 39 puntos hasta el duro" in dicho and "-m hub.semana" in dicho
    assert cl.dice() == "" == cl.dice("PostToolBatch")
    cl.va(42)
    assert cl.dice("PostToolBatch") == "", "un punto más no interrumpe un trabajo a medias"
    assert cl.dice() == "Semana de Claude: 42 % (blando 60 %, duro 80 %)." and cl.dice() == ""


def test_una_que_ya_estaba_abierta_se_entera_en_su_proximo_mensaje(con, cl):
    cl.va(41)
    dicho = cl.dice()
    assert "no hay límite puesto" in dicho and "te dijo ya un límite en este chat" in dicho and cl.dice() == ""
    cl.va(50)
    assert cl.dice() == "", "sin límite, no se le cuenta cada punto"


def test_avisa_cinco_antes_al_llegar_y_al_pasarse_cada_cosa_una_vez(con, cl):
    cl.limite(semana.TODO, 60, 80)
    cl.va(41)
    cl.dice("SessionStart")
    for va, dice in ((55, "faltan 5 puntos para tu límite blando"), (60, "Llegaste a tu límite blando"), (75, "faltan 5 puntos para tu límite duro"),
                     (80, "Llegaste a tu límite duro"), (81, "Ya pasaste tu límite duro")):
        cl.va(va)
        assert dice in cl.dice("PostToolBatch") and cl.dice("PostToolBatch") == ""


def test_una_cifra_vieja_no_repite_el_aviso_ni_la_baja(con, cl):
    cl.limite(semana.TODO, 60, 80)
    cl.va(59)
    cl.dice("SessionStart")
    cl.va(60, late=False)
    assert "Llegaste a tu límite blando" in cl.dice()
    cl.va(37, late=False)
    assert cl.dice() == ""
    cl.va(60, late=False)
    assert cl.dice() == ""


def test_puesto_sin_cifra_tambien_caduca(con, cl, monkeypatch):
    cl.limite(f"s:{A}", 50, 55)
    assert semana.limites(con)["chat"]
    ya = time.time()
    monkeypatch.setattr(semana.time, "time", lambda: ya + 8 * 86400)
    assert semana.limites(con)["chat"] == {}


def test_con_blando_y_duro_a_cinco_se_dice_solo_lo_mas_grave(con, cl):
    cl.limite(semana.TODO, 60, 65)
    cl.va(60)
    dicho = cl.dice()
    assert "Ya pasaste el blando (60 %) y te faltan 5 puntos para tu límite duro" in dicho and "Baja el ritmo" not in dicho


def test_manda_lo_ultimo_que_dijo_el_dueno(con, cl):
    cl.va(41)
    cl.limite(semana.TODO, 60, 80)
    cl.limite(f"s:{A}", 50, 55)
    assert "blando 50 %, duro 55 %" in cl.dice() and "blando 60 %, duro 80 %" in cl.dice(yo=B)
    d = reparto.organigrama(con)
    d["sesiones"][A] = {"equipo": None, "blando": 70, "duro": None}
    reparto.guardar(con, d)
    semana.publicar(con)
    assert cl.dice() == "Tus límites de la semana cambiaron: blando 70 %, duro 80 %. Va 41 %."
    cl.limite(f"s:{A}", None, 45)
    assert "blando 45 %, duro 45 %" in cl.dice(), "el blando no puede quedar por encima"


def test_guardar_otra_cosa_en_equipos_no_borra_lo_que_dijo_en_el_chat(con, cl):
    cl.limite(f"s:{A}", 50, 55)
    d = reparto.organigrama(con)
    d["sesiones"][A] = {"equipo": None, "apodo": "La de pagos", "blando": None, "duro": None}
    reparto.guardar(con, d)
    assert semana.limites(con)["chat"] == {A: [50, 55]} and equipos.estructura(con)["sesiones"][A]["apodo"] == "La de pagos"


def test_el_del_chat_se_va_con_la_semana_y_el_general_se_queda(con, cl, monkeypatch):
    cl.va(41)
    cl.limite(semana.TODO, 60, 80)
    cl.limite(f"s:{A}", 50, 55)
    monkeypatch.setattr(semana.time, "time", lambda: FIN + 10)
    assert semana.limites(con) == {"general": [60, 80], "chat": {}, "equipos": {}}


def test_ni_un_subagente_ni_lo_que_lanza_el_hub_ni_un_claude_p(con, cl, tmp_path):
    cl.va(41)
    assert cl.dice(agent_id="x") == "" == cl.dice(cwd=str(tmp_path / "hub" / "orquestador")) == cl.dice(entorno={"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"})
    assert "41 %" in cl.dice(entorno={"CLAUDE_CODE_ENTRYPOINT": "cli"})


@pytest.mark.parametrize(("blando", "duro"), [(80, 60), (4, None), (None, 101), (True, None), ("60", None)])
def test_un_limite_que_no_vale_no_se_guarda(con, blando, duro):
    with pytest.raises(semana.NoVale):
        semana.poner(con, semana.TODO, blando, duro)
    assert semana.limites(con)["general"] == [None, None]


def test_la_sesion_apunta_lo_que_le_dijeron_y_solo_para_ella(con, cl, monkeypatch, capsys):
    monkeypatch.setattr(semana.db, "conectar", lambda: _SinCerrar(con))
    cl.va(41)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", A)
    assert semana.main(["poner", "--blando", "50", "--duro", "55"]) == 0
    sale = capsys.readouterr().out
    assert "41 %" in sale and "Límite blando: 50 % (dicho en tu chat): te quedan 9 puntos." in sale
    assert semana.limites(con)["chat"] == {A: [50, 55]}
    assert semana.main(["quitar"]) == 0 and semana.limites(con)["chat"] == {}
    assert semana.main(["poner"]) == 1
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    assert semana.main(["poner", "--duro", "55"]) == 1 and semana.main([]) == 0


class _SinCerrar:
    def __init__(self, con):
        self._con = con

    def __getattr__(self, n):
        return getattr(self._con, n)

    def close(self):
        pass


def test_tras_clear_la_nueva_hereda_nombre_y_limites_sin_coordinacion(con, cl, monkeypatch):
    """El hook de Coordinación puede estar apagado; el de la semana lo apunta igual."""
    from hub import equipos, mensajeria, recursos
    nueva = "d" * 8 + A[8:]
    arranque = open(f"/proc/{os.getpid()}/stat", "rb").read().rsplit(b")", 1)[1].split()[19].decode()
    con.execute("INSERT INTO equipo_sesion (sesion, apodo, proceso) VALUES (?, 'Lab', ?)", (A, f"{os.getpid()}:{arranque}"))
    monkeypatch.setattr(recursos, "sesiones", lambda: {})
    cl.va(50)
    cl.dice("SessionStart", yo=nueva, source="startup", entorno={"CLAUDE_PID": str(os.getpid())})
    mensajeria.publicar(con)
    assert equipos.apodos(con) == {A: "Lab"}
    cl.dice("SessionStart", yo=nueva, source="clear", entorno={"CLAUDE_PID": str(os.getpid())})
    mensajeria.publicar(con)
    assert equipos.apodos(con) == {nueva: "Lab"}


def test_se_pone_y_se_quita_sin_tocar_las_otras_piezas(cl, tmp_path):
    ajustes = tmp_path / "claude" / "settings.json"
    ajustes.write_text(json.dumps({"model": "opus"}))
    ajustes_claude.poner("equipos")
    ajustes_claude.poner("semana")
    ajustes_claude.poner("semana")
    e = ajustes_claude.estado()
    assert e["semana"] and e["equipos"] == "observa" and set(json.loads(ajustes.read_text())["hooks"]) == {"SessionStart", "UserPromptSubmit", "PostToolBatch", "PreToolUse"}
    assert ajustes_claude.quitar("semana") and not ajustes_claude.estado()["semana"] and ajustes_claude.estado()["equipos"] == "observa"
    ajustes_claude.quitar()
    assert json.loads(ajustes.read_text()) == {"model": "opus"}


def test_la_web_pone_el_general_y_solo_enciende_desde_la_pc(con, cl, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from hub import db, web

    monkeypatch.setattr(web, "conexion", lambda: db.conectar(tmp_path / "hub.db"))
    c = TestClient(web.app)
    assert c.post("/api/semana", json={"blando": 60, "duro": 65}).json()["ok"] and semana.limites(con)["general"] == [60, 65]
    assert not c.post("/api/semana", json={"blando": 90, "duro": 65}).json()["ok"]
    assert not c.post("/api/semana", json={"parar": True}).json()["ok"], "sin cifra no se sabe cuándo"
    assert not c.post("/api/semana", json={}).json()["ok"] and semana.limites(con)["general"] == [60, 65]
    monkeypatch.setattr(web, "_desde_casa", lambda r: False)
    assert "sólo se enciende desde la PC" in c.post("/api/semana", json={"avisa": True}).json()["error"]
    monkeypatch.setattr(web, "_desde_casa", lambda r: True)
    assert c.post("/api/semana", json={"avisa": True}).json()["ok"] and ajustes_claude.estado()["semana"]
    monkeypatch.setattr(web, "_desde_casa", lambda r: False)
    assert c.post("/api/semana", json={"avisa": False}).json()["ok"] and not ajustes_claude.estado()["semana"]


def test_con_el_limite_en_100_nadie_frena_en_el_95(con, cl):
    cl.limite(semana.TODO, 100, 100)
    cl.va(89)
    cl.dice("SessionStart")
    cl.va(90)
    dicho = cl.dice("PostToolBatch")
    assert "no frenes antes" in dicho and "Termina lo que tienes" not in dicho
    for va in (95, 97, 99):
        cl.va(va)
        assert "frenes" not in cl.dice("PostToolBatch") and "faltan" not in cl.dice()
    cl.va(100)
    assert "Llegaste a tu límite duro (100 %)" in cl.dice()


def test_un_reinicio_gratis_se_nota_aunque_la_fecha_no_cambie(con, cl):
    cl.limite(semana.TODO, 100, 100)
    for quien in (A, B):
        cl.va(98, de=quien)
    assert "98 %" in cl.dice()
    cl.va(1, de=A)
    assert semana.uso() == (1, FIN)
    assert "Semana de Claude: 1 % gastado" in cl.dice(), "y la sesión se entera"
    cl.va(98, de=B)
    assert semana.uso() == (1, FIN), "la parada repite la suya, de antes"
    cl.va(99, de="c" * 36)
    assert semana.uso() == (1, FIN) and cl.dice() == "", "tampoco una que no se había visto"
    cl.va(4, de=B)
    assert semana.uso() == (4, FIN)
    cl.va(3, de=A)
    assert semana.uso() == (4, FIN), "y vuelve a valer la mayor"


def test_dos_sesiones_con_cifras_distintas_no_son_un_reinicio(con, cl):
    cl.va(93, de=A)
    cl.va(12, de=B)
    cl.va(12, de=B)
    cl.va(94, de=A)
    cl.va(12, de=B)
    assert semana.uso() == (94, FIN)


def test_al_reiniciarse_la_semana_se_paran_todas_y_no_se_les_ofrece_el_margen_nuevo(con, cl, monkeypatch):
    cl.limite(semana.TODO, 85, 90)
    cl.va(11, fin=time.time() + 3)
    cl.dice("SessionStart")
    semana.parar(con, True)
    semana.publicar(con)
    dicho = cl.dice("PostToolBatch")
    assert "quiere que pares cuando se reinicie la semana" in dicho and cl.dice("PostToolBatch") == "", "se sabe antes, y una vez"
    assert semana.limites(con)["general"] == [85, 90] and "quiere que pares" in semana.decir(con, A)
    time.sleep(3.1)
    dicho = cl.dice("PostToolBatch")
    assert "Detén a tus subagentes" in dicho and "no sigas" in dicho, "por la hora, aunque nadie haya visto la cifra nueva"
    cl.va(1, fin=FIN)
    assert cl.dice() == "", "parada, no se le dice que tiene la semana entera"
    assert "ya pasó" in cl.dice(yo=B), "una que se entera después también"
    ya = time.time()
    monkeypatch.setattr(semana.time, "time", lambda: ya + semana.PARAR_S + 5)
    assert semana.se_paran(con) is None, "al día siguiente ya no estorba"
    monkeypatch.undo()


def test_quitar_el_paro_se_dice_y_sin_cifra_no_se_puede_pedir(con, cl):
    with pytest.raises(semana.NoVale):
        semana.parar(con, True)
    cl.va(11)
    cl.dice("SessionStart")
    semana.parar(con, True)
    semana.publicar(con)
    cl.dice()
    semana.parar(con, False)
    semana.publicar(con)
    assert "ya no pide que pares" in cl.dice() and cl.dice() == ""
