"""Los avisos al teléfono que salen del Puente KVM (C-0512, decisión 471).

Lo que se protege: que sólo salgan si la persona los encendió en /puente y
con la herramienta encendida; que al teléfono llegue «Algo nuevo en Teams»
y, como mucho, de quién —nunca lo que dice el aviso—; que lo seguido salga
junto; que «No puedo ver tu Mac» salga una vez por corte; y que del puente
sólo pase lo de sus listas cerradas.
"""

from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from hub import opcionales, puente, web
from hub.secretario import disparadores, memoria

from test_puente import puente_falso  # noqa: F401 — el puente falso por HTTP
from test_secretario_push import _descifrar, aparato, servicio_push  # noqa: F401 — el doble de Web Push

MX = ZoneInfo("America/Mexico_City")
LUNES = datetime(2026, 11, 30, 10, 0, tzinfo=MX)
ORIGEN = {"origin": "http://127.0.0.1:8787"}


@pytest.fixture
def con():
    c = memoria.conectar()
    yield c
    c.close()


@pytest.fixture
def encendido():
    opcionales.poner("puente-kvm", True)


class Puente:
    """Lo que contestaría `puente.novedades`, y lo que se le preguntó."""

    def __init__(self):
        self.arranque, self.lista, self.vista, self.vista_desde, self.vivo, self.activa = 100.0, [], "ok", 0.0, True, True
        self.preguntas: list[int] = []
        self.agenda = None

    def nueva(self, zona="franja", quien=None):
        n = len(self.lista) + 1
        self.lista.append({"n": n, "t": 0.0, "zona": zona, **({"quien": quien} if quien else {})})

    def __call__(self, desde: int):
        self.preguntas.append(desde)
        if not self.vivo:
            return {"vivo": False, "motivo": "no hay nada escuchando en su puerto"}
        return {"vivo": True, "activa": self.activa, "vista": self.vista, "vista_desde": self.vista_desde,
                "arranque": self.arranque, "ultima": len(self.lista),
                "novedades": [x for x in self.lista if x["n"] > desde], "agenda": self.agenda}


def _mandados(servicio, nav) -> list[dict]:
    navegador, auth = nav
    return [_descifrar(e["cuerpo"], navegador, auth)["notification"] for e in servicio["envios"]]


def test_sin_encenderlo_en_el_puente_no_se_le_pregunta_nada(con, encendido):
    falso = Puente()
    assert disparadores.por_puente(con, ahora=1000.0, local=LUNES, preguntar=falso) == 0
    assert falso.preguntas == []


def test_con_la_herramienta_apagada_tampoco(con):
    disparadores.poner_de_puente("teams", True)
    falso = Puente()
    assert disparadores.por_puente(con, ahora=1000.0, local=LUNES, preguntar=falso) == 0
    assert falso.preguntas == []


def test_algo_nuevo_en_teams_llega_por_web_push_sin_lo_que_dice(con, encendido, aparato, servicio_push):
    disparadores.poner_de_puente("teams", True, pausa=5)
    falso = Puente()
    falso.nueva()
    # La primera vez, lo que ya había no es nuevo para nadie.
    assert disparadores.por_puente(con, ahora=1000.0, local=LUNES, preguntar=falso) == 0
    falso.nueva("insignia")
    assert disparadores.por_puente(con, ahora=1030.0, local=LUNES, preguntar=falso) == 1
    aviso = _mandados(servicio_push, aparato)[-1]
    assert aviso["title"] == "Teams" and aviso["body"] == "Algo nuevo en Teams."
    assert aviso["navigate"].endswith("/puente")
    assert falso.preguntas[-1] == 1, "sólo se pide lo de después de la última vista"


def test_lo_que_llega_en_la_pausa_sale_junto_al_acabarla(con, encendido, aparato, servicio_push):
    disparadores.poner_de_puente("teams", True, pausa=5)
    falso = Puente()
    disparadores.por_puente(con, ahora=1000.0, local=LUNES, preguntar=falso)
    falso.nueva()
    assert disparadores.por_puente(con, ahora=1030.0, local=LUNES, preguntar=falso) == 1
    falso.nueva(quien="Ana Pérez")
    falso.nueva(quien="Luis Gómez")
    assert disparadores.por_puente(con, ahora=1060.0, local=LUNES, preguntar=falso) == 0, "en la pausa"
    assert disparadores.por_puente(con, ahora=1090.0, local=LUNES, preguntar=falso) == 0
    assert disparadores.por_puente(con, ahora=1030.0 + 5 * 60, local=LUNES, preguntar=falso) == 1
    assert _mandados(servicio_push, aparato)[-1]["body"] == "Algo nuevo en Teams de Ana Pérez, Luis Gómez."
    assert disparadores.por_puente(con, ahora=2000.0, local=LUNES, preguntar=falso) == 0, "y no se repite"


def test_si_el_puente_se_reinicia_lo_suyo_de_ahora_es_nuevo(con, encendido, aparato, servicio_push):
    disparadores.poner_de_puente("teams", True, pausa=1)
    falso = Puente()
    for _ in range(3):
        falso.nueva()
    disparadores.por_puente(con, ahora=1000.0, local=LUNES, preguntar=falso)
    falso.arranque, falso.lista = 200.0, []
    falso.nueva()
    assert disparadores.por_puente(con, ahora=1100.0, local=LUNES, preguntar=falso) == 1
    assert falso.preguntas[-2:] == [3, 0], "con otro arranque, se vuelve a pedir desde el principio"


def test_no_puedo_ver_tu_mac_sale_una_vez_por_corte_y_solo_si_dura(con, encendido, aparato, servicio_push):
    disparadores.poner_de_puente("sin_ver", True, minutos=10)
    falso = Puente()
    falso.vista, falso.vista_desde = "reposo", 1000.0
    assert disparadores.por_puente(con, ahora=1000.0 + 9 * 60, local=LUNES, preguntar=falso) == 0
    assert disparadores.por_puente(con, ahora=1000.0 + 10 * 60, local=LUNES, preguntar=falso) == 1
    assert _mandados(servicio_push, aparato)[-1] == {
        "title": "Puente KVM", "body": "No puedo ver tu Mac: el Mac está en reposo.",
        "navigate": "https://hub.ejemplo.ts.net/puente"}
    assert disparadores.por_puente(con, ahora=1000.0 + 30 * 60, local=LUNES, preguntar=falso) == 0, "una vez"
    # Vuelve a verse y se corta otra vez: es otro corte.
    falso.vista = "ok"
    disparadores.por_puente(con, ahora=4000.0, local=LUNES, preguntar=falso)
    falso.vivo = False
    assert disparadores.por_puente(con, ahora=4100.0, local=LUNES, preguntar=falso) == 0
    assert disparadores.por_puente(con, ahora=4100.0 + 10 * 60, local=LUNES, preguntar=falso) == 1
    assert "no contesta" in _mandados(servicio_push, aparato)[-1]["body"]


def test_no_puedo_ver_tu_mac_calla_fuera_de_sus_horas(con, encendido, aparato, servicio_push):
    disparadores.poner_de_puente("sin_ver", True, minutos=10, horas="08:00-19:00")
    falso = Puente()
    falso.vista, falso.vista_desde = "sin_imagen", 0.0
    noche = datetime(2026, 11, 30, 23, 0, tzinfo=MX)
    domingo = datetime(2026, 11, 29, 10, 0, tzinfo=MX)
    assert disparadores.por_puente(con, ahora=5000.0, local=noche, preguntar=falso) == 0
    assert disparadores.por_puente(con, ahora=5000.0, local=domingo, preguntar=falso) == 0
    assert disparadores.por_puente(con, ahora=5000.0, local=LUNES, preguntar=falso) == 1


def test_encender_y_apagar_desde_la_pantalla_no_toca_los_demas_disparadores(encendido):
    (memoria.carpeta(crear=True) / "disparadores.yml").write_text(
        "- nombre: resumen\n  cuando: {horario: \"08:00\"}\n  pide: Dime qué tengo hoy.\n", encoding="utf-8")
    c = TestClient(web.app)
    r = c.post("/puente/avisos", data={"clase": "teams", "encendido": "si", "pausa": "7"}, headers=ORIGEN,
               follow_redirects=False)
    assert r.status_code == 303 and "fugaz=1" in r.headers["location"]
    # «archivo» viene encendido de fábrica (543).
    assert disparadores.de_puente() == {"teams": {"pausa": 7}, "archivo": {}}
    pagina = c.get("/puente").text
    assert "Algo nuevo en Teams: encendido" in pagina and "No puedo ver tu Mac: apagado" in pagina
    c.post("/puente/avisos", data={"clase": "teams", "encendido": "no"}, headers=ORIGEN)
    assert disparadores.de_puente() == {"archivo": {}}
    assert [d["nombre"] for d in disparadores.leer()] == ["resumen"]
    # Un aviso que no es de la lista no se guarda.
    r = c.post("/puente/avisos", data={"clase": "otra", "encendido": "si"}, headers=ORIGEN, follow_redirects=False)
    assert "No%20se%20guard" in r.headers["location"]
    assert c.post("/puente/avisos", data={"clase": "teams", "encendido": "si"},
                  headers={"origin": "https://otra.web"}).status_code == 403


def test_un_disparador_del_puente_no_salta_con_cada_mensaje_que_llega(con):
    """Tampoco el de antes de cada evento, que saltaba así."""
    disparadores.poner_de_puente("teams", True)
    assert not disparadores._casa_evento({"puente": "teams"}, {"fuente": "x", "autor": "Ana", "texto": "hola"})
    assert not disparadores._casa_evento({"antes_de_evento": 15}, {"fuente": "x", "autor": "Ana", "texto": "hola"})


def test_de_las_novedades_del_puente_solo_pasa_lo_de_sus_listas(puente_falso):
    puente_falso({"activa": True, "vista": "reposo", "vista_desde": 12.5, "arranque": 3.0, "ultima": 2,
                  "zonas": {"insignia": True}, "texto": "SECRETO",
                  "novedades": [{"n": 1, "t": 1.0, "zona": "franja", "quien": "Ana\nPérez", "texto": "SECRETO"},
                                {"n": 2, "t": 2.0, "zona": "otra"}, {"zona": "insignia"}]})
    r = puente.novedades(0)
    assert "SECRETO" not in json.dumps(r)
    assert r == {"vivo": True, "activa": True, "vista": "reposo", "vista_desde": 12.5, "arranque": 3.0,
                 "ultima": 2, "novedades": [{"n": 1, "t": 1.0, "zona": "franja", "quien": "Ana Pérez"}],
                 "agenda": None}


def test_un_puente_caido_no_da_novedades_y_no_lanza():
    assert puente.novedades(0)["vivo"] is False


# ── Antes de cada reunión de Teams (decisión 473) ───────────────────────────

def test_antes_de_cada_reunion_leida_avisa_una_vez_con_su_titulo(con, encendido, aparato, servicio_push):
    disparadores.poner_de_puente("reuniones", True, antes=10)
    falso = Puente()
    falso.agenda = {"fecha": "2026-11-30", "eventos": [
        {"titulo": "Daily del equipo", "inicio": "10:05", "fin": "10:20"},
        {"titulo": "Revisión", "inicio": "16:00", "fin": None}]}
    assert disparadores.por_puente(con, ahora=1000.0, local=LUNES, preguntar=falso) == 1
    aviso = _mandados(servicio_push, aparato)[-1]
    assert aviso["title"] == "En 5 min: reunión de Teams" and aviso["body"] == "Daily del equipo a las 10:05."
    # Una vez por reunión, aunque se siga preguntando.
    assert disparadores.por_puente(con, ahora=1030.0, local=LUNES.replace(minute=1), preguntar=falso) == 0
    # Con el puente caído, la agenda que ya llegó sigue avisando.
    falso.vivo = False
    tarde = LUNES.replace(hour=15, minute=52)
    assert disparadores.por_puente(con, ahora=2000.0, local=tarde, preguntar=falso) == 1
    assert _mandados(servicio_push, aparato)[-1]["body"] == "Revisión a las 16:00."


def test_la_agenda_de_otro_dia_no_avisa(con, encendido, aparato, servicio_push):
    disparadores.poner_de_puente("reuniones", True, antes=10)
    falso = Puente()
    falso.agenda = {"fecha": "2026-11-29", "eventos": [{"titulo": "Daily", "inicio": "10:05", "fin": None}]}
    assert disparadores.por_puente(con, ahora=1000.0, local=LUNES, preguntar=falso) == 0


def test_de_la_agenda_del_puente_solo_pasa_titulo_inicio_y_fin(puente_falso):
    puente_falso({"activa": True, "arranque": 3.0, "ultima": 0, "novedades": [],
                  "agenda": {"fecha": "2026-11-30", "eventos": [
                      {"titulo": "Daily\ndel equipo", "inicio": "09:30", "fin": "09:45", "notas": "SECRETO"},
                      {"titulo": "Mala", "inicio": "9:30"}, {"titulo": "", "inicio": "10:00"},
                      {"titulo": "Sin fin", "inicio": "11:00", "fin": "luego"}]}})
    r = puente.novedades(0)
    assert "SECRETO" not in json.dumps(r)
    assert r["agenda"] == {"fecha": "2026-11-30", "eventos": [
        {"titulo": "Daily del equipo", "inicio": "09:30", "fin": "09:45"},
        {"titulo": "Sin fin", "inicio": "11:00", "fin": None}]}


def test_lo_que_lleva_nombres_o_titulos_del_trabajo_sale_solo_por_web_push(con, encendido, monkeypatch):
    """Telegram es el respaldo de la cadena, en claro y fuera de la máquina: un
    título de reunión o el nombre de un compañero no salen por ahí (revisor)."""
    from hub.secretario import avisos
    pedidos = []
    monkeypatch.setattr(avisos, "mandar", lambda texto, **kw: pedidos.append(kw.get("solo")) or "webpush")
    disparadores.poner_de_puente("reuniones", True, antes=10)
    disparadores.poner_de_puente("teams", True, pausa=1)
    falso = Puente()
    falso.agenda = {"fecha": "2026-11-30", "eventos": [{"titulo": "Daily", "inicio": "10:05", "fin": None}]}
    disparadores.por_puente(con, ahora=1000.0, local=LUNES, preguntar=falso)
    falso.nueva("franja", quien="Ana Pérez")
    disparadores.por_puente(con, ahora=2000.0, local=LUNES, preguntar=falso)
    falso.nueva("insignia")
    disparadores.por_puente(con, ahora=3000.0, local=LUNES, preguntar=falso)
    # Sin nombres, «Algo nuevo en Teams» sigue la cadena entera, como cualquier aviso.
    assert pedidos == [("webpush",), ("webpush",), None]


def test_un_canal_fuera_de_solo_no_se_usa(monkeypatch):
    from hub.secretario import avisos

    class Canal:
        def __init__(self, id_):
            self.id, self.nombre, self.mandados = id_, id_, []

        def disponible(self):
            return None

        def mandar(self, aviso):
            self.mandados.append(aviso)

    tg = Canal("telegram")
    monkeypatch.setattr(avisos, "cadena", lambda: [tg])
    with pytest.raises(avisos.SinCanal):
        avisos.mandar("hola", solo=("webpush",))
    assert tg.mandados == []
