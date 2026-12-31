"""Con más de un Windows: desde cuál se graba, cuál abre las pantallas y cuál
graba solo al entrar en una llamada (C-0215 fase 2, decisión 548)."""
from __future__ import annotations

import base64
import os
import threading
import time

import pytest
from fastapi.testclient import TestClient

from hub import agente_windows, api, db, reuniones, web
from hub.secretario import disparadores, memoria, piezas
from hub.secretario.acciones import pc

INVENTARIO = {"agente": "0.6.0", "equipo": "X", "monitores": [{"n": 1, "ancho": 1920, "alto": 1080}],
              "microfonos": [{"n": 4, "nombre": "Micrófono"}],
              "apps": [{"nombre": "ms-teams.exe", "pid": 7, "activa": True}]}
CALLADO = {**INVENTARIO, "apps": [{"nombre": "ms-teams.exe", "pid": 7, "activa": False}]}
JPG = b"\xff\xd8 una foto"


@pytest.fixture(autouse=True)
def hub(tmp_path, monkeypatch):
    monkeypatch.setenv("REUNIONES_RAIZ", str(tmp_path / "grabaciones"))

    def conexion():
        c = db.conectar(tmp_path / "hub.db")
        db.inicializar(c)
        return c
    monkeypatch.setattr(web, "conexion", conexion)
    reuniones.conectar_agente()
    reuniones.latido({**CALLADO, "equipo": "PC"})


@pytest.fixture
def laptop():
    id_ = agente_windows.alta("Laptop")["id"]
    reuniones.latido(CALLADO, id_)
    return id_


@pytest.fixture
def con(tmp_path, monkeypatch):
    c = memoria.conectar(tmp_path / "memoria.db")
    monkeypatch.setattr(disparadores.avisos, "intentar", lambda con, texto, *a, **k: avisos.append(texto) or "x")
    avisos = c_avisos = []
    monkeypatch.setattr(disparadores, "leer", lambda: [
        {"nombre": "llamadas", "cuando": {"estado": "en_reunion"}, "haz": "grabar_reunion"}])
    piezas.poner_nivel("grabar_reunion", "auto")
    monkeypatch.setattr(pc, "ESPERA_S", 3)
    yield type("Con", (), {"db": c, "avisos": c_avisos})
    c.close()


def _hacer(**datos):
    return TestClient(web.app).post("/reuniones/accion", data=datos, follow_redirects=False)


def _pagina() -> str:
    return " ".join(TestClient(web.app).get("/reuniones").text.split())


# ── desde cuál se graba ──

def test_se_elige_el_windows_y_se_queda_elegido(laptop):
    assert api.reuniones()["de"] == reuniones.ESTE
    assert "Grabar desde" in _pagina()
    _hacer(que="elegir", agente=laptop)
    assert api.reuniones()["de"] == laptop and f'name="agente" value="{laptop}"' in _pagina()
    _hacer(que="elegir", agente="")
    assert api.reuniones()["de"] == reuniones.ESTE


def test_con_un_solo_windows_no_se_pregunta():
    assert "Grabar desde" not in _pagina()


def test_el_elegido_apagado_se_dice_y_se_puede_cambiar(laptop, monkeypatch):
    _hacer(que="elegir", agente=laptop)
    f = reuniones._casa(laptop) / "latido.json"
    reuniones.escribir(f, {**reuniones.leer(f), "t": time.time() - 300})
    html = _pagina()
    assert "Laptop desconectado" in html and "Grabar desde" in html


def test_quitarlo_lo_quita_de_todo_lo_elegido(laptop):
    _hacer(que="elegir", agente=laptop)
    _hacer(que="abrir-en", agente=laptop)
    _hacer(que="sola", agente=laptop, si="1")
    reuniones.quitar_agente(laptop)
    assert api.reuniones()["de"] == reuniones.quien_abre() == reuniones.ESTE and not reuniones.graba_sola(laptop)


@pytest.mark.parametrize("que", ["elegir", "abrir-en", "sola"])
def test_no_se_elige_uno_que_no_esta_dado_de_alta(laptop, que):
    assert "No+se+hizo" in _hacer(que=que, agente="0" * 12, si="1").headers["location"].replace("%20", "+")
    assert api.reuniones()["de"] == reuniones.quien_abre() == reuniones.ESTE


def test_pedirlo_en_el_chat_graba_en_el_elegido(laptop, con):
    _hacer(que="elegir", agente=laptop)
    with _graba(laptop):
        assert "Laptop" in pc.GrabarReunion().ejecutar(con.db, {})
    assert reuniones.en_curso() == laptop


# ── cuál abre pantallas ──

def test_las_pantallas_se_abren_en_el_que_se_elija(laptop):
    _hacer(que="abrir-en", agente=laptop)
    pid = reuniones.pedir_abrir("/trabajo")
    assert reuniones.latido(CALLADO)["abrir"] == []
    assert reuniones.latido(CALLADO, laptop)["abrir"] == [{"id": pid, "ruta": "/trabajo", "tipo": "hub"}]
    assert not reuniones.abierta(pid)
    reuniones.latido({**CALLADO, "abiertas": [pid]}, laptop)
    assert reuniones.abierta(pid)


def test_a_otro_windows_no_se_le_manda_un_archivo_de_esta_pc(laptop):
    _hacer(que="abrir-en", agente=laptop)
    with pytest.raises(ValueError, match="Laptop"):
        reuniones.pedir_abrir("C:\\Users\\x\\a.pdf", "archivo")
    assert reuniones.pedir_abrir("https://example.org/", "web")


def test_uno_que_no_es_el_elegido_no_puede_decir_que_la_abrio(laptop):
    pid = reuniones.pedir_abrir("/trabajo")
    reuniones.latido({**CALLADO, "abiertas": [pid, {"x": 1}, "x" * 10_000]}, laptop)
    assert not reuniones.abierta(pid)


def test_el_relevo_del_orquestador_va_al_elegido_aunque_este_equipo_este_apagado(laptop, monkeypatch):
    from hub import orquestador
    dicho = []
    monkeypatch.setattr(orquestador, "anotar", lambda *a: dicho.append(a[-1]))
    f = reuniones.carpeta() / "latido.json"
    reuniones.escribir(f, {**reuniones.leer(f), "t": 1})
    orquestador._relevo_en_la_pc("t1")
    _hacer(que="abrir-en", agente=laptop)
    orquestador._relevo_en_la_pc("t1")
    assert "no está conectado" in dicho[0] and "pedido al agente" in dicho[1]
    assert len(reuniones.latido(CALLADO, laptop)["abrir"]) == 1


# ── grabar sola en otro Windows ──

class _graba:
    """La laptop de verdad: late, y hace lo que le digan."""

    def __init__(self, id_, foto=JPG, inventario=INVENTARIO):
        self.id, self.foto, self.inventario, self.fin = id_, foto, inventario, threading.Event()

    def __enter__(self):
        def correr():
            foto = None
            while not self.fin.wait(0.05):
                o = reuniones.orden(self.id)
                r = reuniones.latido({**self.inventario, "grabando": {"id": o["id"]} if o.get("grabar") else None,
                                      **({"foto": foto} if foto else {})}, self.id)
                foto = {"id": o.get("id"), "jpg": base64.b64encode(self.foto).decode()} if r.get("foto") and self.foto else None
        reuniones.latido(self.inventario, self.id)
        self.hilo = threading.Thread(target=correr)
        self.hilo.start()
        return self

    def __exit__(self, *_):
        self.fin.set()
        self.hilo.join()


def _entra(con):
    return [disparadores.por_estado(con.db) for _ in range(disparadores.VUELTAS_PARA_ENTRAR)][-1]


def test_apagado_de_fabrica_una_llamada_en_otro_windows_no_graba_nada(laptop, con):
    reuniones.latido(INVENTARIO, laptop)
    assert not reuniones.graba_sola(laptop) and _entra(con) == 0 and reuniones.en_curso() is None


def test_un_disparador_no_graba_en_el_elegido_si_no_se_encendio_ahi(laptop, con, monkeypatch):
    """Elegirlo para el botón no es dejar que empiece solo, tampoco a una hora."""
    _hacer(que="elegir", agente=laptop)
    reuniones.latido(INVENTARIO, laptop)
    reuniones.latido(INVENTARIO)
    monkeypatch.setattr(pc, "ESPERA_S", 0)
    disparadores._hacer(con.db, {"nombre": "a las diez", "haz": "grabar_reunion"}, {})
    assert reuniones.en_curso() == reuniones.ESTE


def test_encendido_empieza_alli_y_para_cuando_la_reunion_deja_de_verse(laptop, con, monkeypatch):
    _hacer(que="sola", agente=laptop, si="1")
    miradas = []
    monkeypatch.setattr(disparadores, "_python_ocr", lambda: "python")
    monkeypatch.setattr(disparadores, "_leer_pantalla", lambda python, foto: miradas.append(foto.read_bytes()) or False)
    with _graba(laptop) as agente:
        assert _entra(con) == 1 and reuniones.en_curso() == laptop
        assert "Laptop" in con.avisos[0]
        agente.inventario = CALLADO
        time.sleep(0.2)
        for t in (1000, 1030, 1060):
            disparadores.parar_si_acabo(con.db, ahora=t)
    assert miradas == [JPG, JPG], "la mira con su última captura, pedida en el momento"
    assert reuniones.en_curso() is None and memoria.leer(con.db, "grabacion_auto") is None
    assert not list((reuniones._casa(laptop)).glob("ultima-foto*")), "no se queda guardada"


def test_sin_poder_ver_la_pantalla_no_se_para(laptop, con, monkeypatch):
    _hacer(que="sola", agente=laptop, si="1")
    monkeypatch.setattr(disparadores, "_python_ocr", lambda: "python")
    monkeypatch.setattr(reuniones, "ESPERA_FOTO_S", 0.3)
    with _graba(laptop, foto=None) as agente:
        _entra(con)
        agente.inventario = CALLADO
        time.sleep(0.2)
        for t in (1000, 1030, 1060, 1090):
            disparadores.parar_si_acabo(con.db, ahora=t)
    assert reuniones.en_curso() == laptop


def test_si_suenan_los_dos_graba_este_equipo(laptop, con, monkeypatch):
    _hacer(que="sola", agente=laptop, si="1")
    reuniones.latido(INVENTARIO)
    reuniones.latido(INVENTARIO, laptop)
    monkeypatch.setattr(pc, "ESPERA_S", 0)
    _entra(con)
    assert reuniones.en_curso() == reuniones.ESTE


def test_a_uno_que_no_sabe_mandar_su_pantalla_no_se_le_enciende(laptop):
    """Empezaría y no habría forma de saber cuándo parar."""
    reuniones.latido({**CALLADO, "agente": "0.5.0"}, laptop)
    with pytest.raises(ValueError, match="0.6.0"):
        reuniones.poner_sola(laptop, True)


def test_la_foto_solo_se_guarda_si_se_pidio_y_es_de_lo_que_graba(laptop):
    reuniones.grabar("1", "ms-teams.exe", "", de=laptop)
    id_ = reuniones.orden(laptop)["id"]
    buena = {"id": id_, "jpg": base64.b64encode(JPG).decode()}
    casa = reuniones._casa(laptop)
    reuniones.latido({**CALLADO, "foto": buena}, laptop)
    assert not (casa / "ultima-foto.jpg").exists(), "sin pedirla"
    for mala in ({**buena, "id": "20200101-000000"}, {**buena, "jpg": "no es base64"}, {**buena, "jpg": 3}, "x", [],
                 {**buena, "jpg": base64.b64encode(b"MZ ejecutable").decode()}):
        (casa / "pedir-foto").touch()
        assert reuniones.latido(CALLADO, laptop)["foto"] is True
        assert reuniones.latido({**CALLADO, "foto": mala}, laptop)["foto"] is False
        assert not (casa / "ultima-foto.jpg").exists()
    (casa / "pedir-foto").touch()
    reuniones.latido(CALLADO, laptop)
    reuniones.latido({**CALLADO, "foto": buena}, laptop)
    assert (casa / "ultima-foto.jpg").read_bytes() == JPG


def test_la_pantalla_dice_que_hace_falta_para_que_grabe_sola(laptop, monkeypatch):
    monkeypatch.setattr(disparadores, "leer", lambda: [])
    html = _pagina()
    assert "Grabar sola al entrar en una llamada" in html
    _hacer(que="sola", agente=laptop, si="1")
    assert "falta el disparador" in _pagina()


# ── la captura no se queda (revisión del 30-dic) ──

def _pide_y_recibe(laptop):
    foto = reuniones._casa(laptop) / "ultima-foto.jpg"
    foto.write_bytes(JPG)
    return foto


def test_la_captura_se_borra_aunque_mientras_se_lee_empiece_otra_grabacion(laptop, monkeypatch):
    reuniones.grabar("1", "ms-teams.exe", "", de=laptop)
    id_ = reuniones.orden(laptop)["id"]
    monkeypatch.setattr(disparadores, "_python_ocr", lambda: "python")
    monkeypatch.setattr(reuniones, "pedir_foto", _pide_y_recibe)

    def ocr(python, foto):
        o = reuniones.orden(laptop)
        reuniones.escribir(reuniones._casa(laptop) / "orden.json", {**o, "id": "20991231-235959"})
        return True
    monkeypatch.setattr(disparadores, "_leer_pantalla", ocr)
    assert disparadores.reunion_en_pantalla(id_) is True
    assert not (reuniones._casa(laptop) / "ultima-foto.jpg").exists()


@pytest.mark.parametrize("quien_barre", ["su latido", "el ciclo lento, con el portátil apagado"])
def test_una_captura_que_nadie_borro_se_barre_sola(laptop, quien_barre):
    """`hub-secretario` murió mientras la leía, o llegó cuando ya no se esperaba."""
    foto, tmp = _pide_y_recibe(laptop), reuniones._casa(laptop) / "ultima-foto.tmp"
    tmp.write_bytes(JPG)
    barrer = (lambda: reuniones.latido(CALLADO, laptop)) if quien_barre == "su latido" else reuniones.procesar_pendientes
    barrer()
    assert foto.exists(), "recién llegada: la está leyendo alguien"
    viejo = time.time() - reuniones.FOTO_CADUCA_S - 1
    for f in (foto, tmp):
        os.utime(f, (viejo, viejo))
    barrer()
    assert not foto.exists() and not tmp.exists()


# ── grabar a mano en otro no es un fallo ──

def test_grabar_a_mano_en_uno_que_graba_solo_no_deja_un_fallo_en_la_bitacora(laptop, con):
    _hacer(que="sola", agente=laptop, si="1")
    with _graba(laptop, inventario=CALLADO):
        reuniones.grabar("1", "", "", de=laptop)
        time.sleep(0.3)
        assert disparadores.en_reunion()
        _entra(con)
        assert reuniones.en_curso() == laptop
    assert con.db.execute("SELECT count(*) FROM bitacora WHERE ok = 0").fetchone()[0] == 0
    assert memoria.leer(con.db, "grabacion_auto") is None, "ésta la empezó la persona: no se para sola"


def test_una_llamada_aqui_mientras_se_graba_en_otro_tampoco(laptop, con):
    with _graba(laptop, inventario=CALLADO):
        reuniones.grabar("1", "", "", de=laptop)
        time.sleep(0.3)
        reuniones.latido(INVENTARIO)
        _entra(con)
    dicho = [r[0] for r in con.db.execute("SELECT resultado FROM bitacora WHERE accion = 'grabar_reunion'")]
    assert con.db.execute("SELECT count(*) FROM bitacora WHERE ok = 0").fetchone()[0] == 0
    assert dicho and "«Laptop»" in dicho[0], dicho
