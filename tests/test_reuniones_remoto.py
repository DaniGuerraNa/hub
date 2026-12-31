"""El agente de Reuniones en otra máquina (C-0215, decisión 545).

La primera mitad está escrita al revés, como `test_acceso.py`: lo que importa
de una llave que entra desde fuera es todo lo que NO abre."""
from __future__ import annotations

import json
import re

import pytest
import yaml
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from hub import acceso, agente_windows, db, reuniones, web

FUERA = "servidor.tail1a2b3c.ts.net"
INVENTARIO = {"agente": "0.5.0", "equipo": "LAPTOP", "monitores": [{"n": 1, "ancho": 1920, "alto": 1080}],
              "microfonos": [{"n": 4, "nombre": "Micrófono"}],
              "apps": [{"nombre": "ms-teams.exe", "pid": 77, "activa": True}]}
ID = "20261230-101500"


@pytest.fixture(autouse=True)
def hub(tmp_path, monkeypatch):
    acceso.archivo().parent.mkdir(parents=True, exist_ok=True)
    acceso.archivo().write_text(yaml.safe_dump({"hosts": [FUERA]}))
    monkeypatch.setenv("REUNIONES_RAIZ", str(tmp_path / "grabaciones"))

    def conexion():
        c = db.conectar(tmp_path / "hub.db")
        db.inicializar(c)
        return c
    monkeypatch.setattr(web, "conexion", conexion)
    lanzados = []
    monkeypatch.setattr(reuniones, "lanzar_procesado", lanzados.append)
    return lanzados


@pytest.fixture
def laptop():
    return agente_windows.alta("Laptop")


@pytest.fixture
def fuera(laptop):
    """El agente de la laptop, entrando por el nombre de la red privada."""
    return TestClient(web.app, base_url=f"https://{FUERA}", headers={reuniones.CABECERA: laptop["llave"]},
                      raise_server_exceptions=False)


# ── lo que no abre ──

def _todas_las_rutas():
    from fastapi.routing import APIRoute

    def rutas(router, prefijo=""):
        for r in router.routes:
            if isinstance(r, APIRoute):
                for m in r.methods:
                    yield m, prefijo + r.path
            elif hasattr(r, "routes"):
                yield from rutas(r, prefijo + getattr(r, "path", ""))
    valores = {"n": "1", "id_": ID, "segundo": "1"}
    for metodo, ruta in rutas(web.app):
        yield metodo, re.sub(r"\{(\w+)(?::\w+)?\}", lambda m: valores.get(m[1], "x"), ruta)


SUYAS = {"/api/reuniones/latido", "/api/reuniones/miniatura/1", f"/api/reuniones/subida/{ID}/plan",
         f"/api/reuniones/subida/{ID}/parte", f"/api/reuniones/subida/{ID}/cerrar"}


def test_la_llave_de_un_agente_no_abre_ninguna_otra_ruta_del_hub(fuera):
    rutas = sorted(set(_todas_las_rutas()))
    assert len(rutas) > 200, "sin las rutas delante, esto pasaría sin mirar"
    abiertas = []
    for metodo, ruta in rutas:
        if ruta.startswith(web.SIN_PUERTA) and metodo in web.SOLO_MIRAN or (metodo == "POST" and ruta in SUYAS):
            continue
        r = fuera.request(metodo, ruta, follow_redirects=False)
        if r.status_code != 403:
            abiertas.append((metodo, ruta, r.status_code))
    assert not abiertas


@pytest.mark.parametrize("metodo, ruta", [
    ("GET", "/api/reuniones/latido"), ("PUT", "/api/reuniones/latido"), ("POST", "/api/reuniones/latido/"),
    ("POST", "/api/reuniones/latido/../../../trabajo"), ("POST", "/api/reuniones/latido%3F/x"),
    ("POST", "/api/reuniones/latido%0A"), ("POST", "/api/reuniones/miniatura/0"), ("POST", "/api/reuniones/miniatura/12"),
    ("POST", "/api/reuniones/miniatura/%D9%A1"), ("GET", "/api/reuniones/puente"),
    ("GET", f"/api/reuniones/puente/{ID}-kvm"), ("POST", "/api/reuniones/puente"),
    ("POST", f"/api/reuniones/subida/{ID}-kvm/plan"), ("POST", f"/api/reuniones/subida/{ID}/borrar"),
    ("POST", "/api/reuniones/subida/..%2F..%2Fetc/plan"), ("POST", f"/api/reuniones/subida/{ID}%2F../plan"),
    ("POST", "/api/reuniones/"), ("POST", "//api/reuniones/latido"), ("POST", "/API/reuniones/latido")])
def test_ni_una_ruta_que_se_parezca_a_las_suyas(fuera, metodo, ruta):
    assert fuera.request(metodo, ruta).status_code == 403


def test_la_llave_de_un_agente_no_abre_la_terminal_ni_con_la_terminal_remota_encendida(fuera, laptop):
    # El `Host`, a mano: el cliente de pruebas no lo saca de `base_url` en un WebSocket.
    cabeceras = {"host": FUERA, "origin": f"https://{FUERA}", reuniones.CABECERA: laptop["llave"]}
    acceso.abrir_terminal_remota(True)
    try:
        with pytest.raises(WebSocketDisconnect):
            with fuera.websocket_connect("/ws/terminal/no vale este nombre", headers=cabeceras):
                pass
        # Y no porque la ruta no exista: con un aparato dado de alta, abre.
        fuera.cookies.set(acceso.COOKIE, acceso.canjear(acceso.alta_pendiente("Móvil")))
        with fuera.websocket_connect("/ws/terminal/no vale este nombre", headers=cabeceras) as ws:
            assert b"[hub]" in ws.receive_bytes()
    finally:
        acceso.abrir_terminal_remota(False)


def test_sin_alta_y_sin_llave_o_con_una_inventada_todo_sigue_en_403_y_no_se_apunta_nada(laptop):
    for cabeceras in ({}, {reuniones.CABECERA: "inventada"}, {reuniones.CABECERA: ""}):
        c = TestClient(web.app, base_url=f"https://{FUERA}", headers=cabeceras)
        for ruta in (*SUYAS, "/reuniones/accion"):
            assert c.post(ruta, json=INVENTARIO).status_code == 403
        assert c.get("/reuniones").status_code == 403
    assert reuniones.rechazo_reciente() is None, "desde fuera nadie escribe en el hub sin llave"


def test_la_llave_del_agente_de_este_equipo_no_vale_desde_fuera():
    llave = reuniones.conectar_agente()["llave"]
    c = TestClient(web.app, base_url=f"https://{FUERA}", headers={reuniones.CABECERA: llave})
    assert c.post("/api/reuniones/latido", json=INVENTARIO).status_code == 403


def test_la_llave_no_cambia_ni_el_nombre_ni_el_origen_que_se_admiten(fuera, laptop):
    assert fuera.post("/api/reuniones/latido", json=INVENTARIO, headers={"origin": "https://otra.example"}).status_code == 403
    otro = TestClient(web.app, base_url="https://otro.example", headers={reuniones.CABECERA: laptop["llave"]})
    assert otro.post("/api/reuniones/latido", json=INVENTARIO).status_code == 400


def test_quitarlo_corta_en_la_peticion_siguiente(fuera, laptop):
    assert fuera.post("/api/reuniones/latido", json=INVENTARIO).status_code == 200
    TestClient(web.app).post("/reuniones/agente/quitar", data={"id": laptop["id"]})
    assert fuera.post("/api/reuniones/latido", json=INVENTARIO).status_code == 403
    assert not (reuniones.carpeta() / "agentes" / laptop["id"]).exists()


def test_lo_que_pesa_de_mas_se_rechaza_sin_leerlo(fuera):
    leido = []

    def goteo():
        for _ in range(200):
            leido.append(1)
            yield b"x" * 64 * 1024
    for ruta, tope in (("latido", web.TOPE_LATIDO), ("miniatura/1", reuniones.TOPE_MINIATURA)):
        r = fuera.post(f"/api/reuniones/{ruta}", content=b"", headers={"content-length": str(tope + 1)})
        assert r.status_code == 413
        assert fuera.post(f"/api/reuniones/{ruta}", content=goteo()).status_code == 413


# ── cada agente, lo suyo ──

def test_el_latido_de_otra_maquina_no_toca_el_de_este_equipo(fuera, laptop):
    reuniones.latido({**INVENTARIO, "equipo": "PC", "agente": "0.4.0"})
    r = fuera.post("/api/reuniones/latido", json=INVENTARIO).json()
    assert r["orden"] == {"grabar": False}
    assert reuniones.agente()["equipo"] == "PC" and reuniones.agente(laptop["id"])["equipo"] == "LAPTOP"


def test_la_orden_de_este_equipo_no_le_llega_a_otra_maquina(fuera):
    reuniones.latido(INVENTARIO)
    reuniones.grabar("1", "ms-teams.exe", "")
    assert fuera.post("/api/reuniones/latido", json=INVENTARIO).json()["orden"] == {"grabar": False}
    assert reuniones.latido(INVENTARIO)["orden"]["grabar"] is True


def test_a_otra_maquina_no_se_le_dice_que_se_abre_en_la_pc(fuera):
    pid = reuniones.pedir_abrir("https://ejemplo.com/privado", "web")
    assert fuera.post("/api/reuniones/latido", json={**INVENTARIO, "abiertas": [pid]}).json()["abrir"] == []
    assert not reuniones.abierta(pid)
    assert [p["id"] for p in reuniones.latido(INVENTARIO)["abrir"]] == [pid]


def test_otra_maquina_no_manda_procesar_nada_diciendo_que_termino(fuera, hub):
    for id_ in (ID, f"{ID}-kvm"):
        fuera.post("/api/reuniones/latido", json={**INVENTARIO, "terminada": id_})
    assert hub == []


def test_ni_el_de_este_equipo_puede_cerrar_una_del_puente(hub):
    reuniones.latido({**INVENTARIO, "terminada": f"{ID}-kvm"})
    assert hub == []


@pytest.mark.parametrize("raro", [
    {"monitores": "x"}, {"monitores": [1, {"n": {"a": 1}, "ancho": -5}]}, {"apps": [{"nombre": ["<b>"], "pid": "x"}]},
    {"grabando": {"segundos": "mucho", "errores": {"a": 1}, "monitor": None}}, {"grabando": 7}, {"agente": {"x": 1}},
    {"microfonos": [{"n": 1e300, "nombre": None}]}, []])
def test_un_latido_sin_pies_ni_cabeza_no_tumba_la_pantalla(fuera, raro):
    assert fuera.post("/api/reuniones/latido", json={**INVENTARIO, **raro} if raro else raro).status_code == 200
    assert TestClient(web.app).get("/reuniones").status_code == 200


#: Un carácter suelto (medio emoji): Windows lo admite en un nombre, JSON lo
#: transporta y no se puede escribir ni enseñar. Y un JSON con mil corchetes.
SUELTO, HONDO = '"\\ud83d"', "[" * 100_000 + "]" * 100_000


@pytest.mark.parametrize("de_casa", [True, False])
@pytest.mark.parametrize("cuerpo", [
    f'{{"agente": "0.5.0", "equipo": {SUELTO}}}', f'{{"agente": "0.5.0", "apps": [{{"nombre": {SUELTO}, "pid": 1}}]}}',
    f'{{"agente": "0.5.0", "microfonos": [{{"n": 1, "nombre": {SUELTO}}}], "monitores": [{{"n": 1}}]}}',
    f'{{"agente": "0.5.0", "grabando": {{"id": {SUELTO}, "errores": [{SUELTO}]}}, "subida": {{"error": {SUELTO}}}}}',
    f'{{"agente": {HONDO}}}', HONDO, f'{{"terminada": {SUELTO}, "abiertas": [{SUELTO}]}}'],
    ids=["equipo", "app", "micro", "grabando", "hondo", "todo-hondo", "terminada"])
def test_un_latido_con_medio_caracter_o_mil_corchetes_no_da_un_500_ni_tumba_la_pantalla(fuera, de_casa, cuerpo):
    c, cabeceras = fuera, {}
    if de_casa:
        c, cabeceras = TestClient(web.app, raise_server_exceptions=False), {reuniones.CABECERA: reuniones.conectar_agente()["llave"]}
    assert c.post("/api/reuniones/latido", content=cuerpo, headers=cabeceras).status_code in (200, 400)
    assert TestClient(web.app).get("/reuniones").status_code == 200


def test_las_miniaturas_de_cada_uno_van_aparte(fuera, laptop):
    assert fuera.post("/api/reuniones/miniatura/1", content=b"\xff\xd8 laptop").status_code == 200
    casa = TestClient(web.app)
    assert casa.get("/reuniones/miniatura/1").status_code == 404
    assert casa.get(f"/reuniones/miniatura/1?agente={laptop['id']}").content == b"\xff\xd8 laptop"
    assert casa.get("/reuniones/miniatura/1?agente=../..").status_code == 404


# ── subir lo grabado ──

import hashlib  # noqa: E402

from hub import reuniones_subida as subida  # noqa: E402

META = {"id": ID, "inicio": 1000.0, "fin": 1060.0, "titulo": "Semanal", "proceso": {"nombre": "ms-teams.exe"}}


def _archivos(**mas) -> dict[str, bytes]:
    return {"meta.json": json.dumps(META).encode(), "reunion.wav": b"RIFF" + b"\x01" * 5000,
            "fotos/000003.jpg": b"\xff\xd8 foto", **mas}


def _manifiesto(archivos: dict[str, bytes]) -> dict:
    return {"archivos": [{"ruta": r, "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()}
                         for r, b in archivos.items()]}


@pytest.fixture
def subir(fuera, laptop):
    """Pide lo que sea de la subida de `ID`, ya encargada a la laptop."""
    reuniones._encargar(ID, laptop["id"])

    def pedir(que, id_=ID, json_=None, **k):
        return fuera.post(f"/api/reuniones/subida/{id_}/{que}", json=json_, **k)
    return pedir


def _mandar(subir, archivos, trozo=2000):
    r = subir("plan", json_=_manifiesto(archivos))
    assert r.status_code == 200, r.text
    for f in r.json()["faltan"]:
        b, desde = archivos[f["ruta"]], f["desde"]
        while desde < len(b):
            r = subir("parte", params={"ruta": f["ruta"], "desde": desde}, content=b[desde:desde + trozo])
            assert r.status_code == 200, r.text
            desde = r.json()["hasta"]


def test_una_grabacion_subida_por_partes_aparece_entera_solo_al_cerrar(subir, tmp_path):
    archivos = _archivos(**{"micro.wav": b"", "reunion-2.wav": b"RIFF otra toma"})
    _mandar(subir, archivos)
    assert reuniones.lista() == [], "hasta comprobarla no existe para el hub"
    with pytest.raises(ValueError):
        reuniones.carpeta_de(ID)
    assert subir("cerrar").json() == {"ok": True}
    d = tmp_path / "grabaciones" / ID
    assert reuniones.carpeta_de(ID) == d
    assert {str(p.relative_to(d)): p.read_bytes() for p in d.rglob("*") if p.is_file() and p.name != "recibida.json"} == archivos
    assert reuniones.lista()[0]["titulo"] == "Semanal" and reuniones.lista()[0]["duracion"] == 60
    assert TestClient(web.app).get(f"/reuniones/{ID}").status_code == 200


def test_tras_un_corte_sigue_por_el_byte_en_que_se_quedo(subir, monkeypatch):
    archivos = _archivos()
    subir("plan", json_=_manifiesto(archivos))
    subir("parte", params={"ruta": "reunion.wav", "desde": 0}, content=archivos["reunion.wav"][:3000])
    subida._PLANES.clear()       # el hub también se reinició
    faltan = {f["ruta"]: f["desde"] for f in subir("plan", json_=_manifiesto(archivos)).json()["faltan"]}
    assert faltan == {"meta.json": 0, "reunion.wav": 3000, "fotos/000003.jpg": 0}
    _mandar(subir, archivos)
    assert subir("cerrar").json() == {"ok": True}


def test_una_parte_repetida_o_salteada_no_se_escribe_y_dice_por_donde_va(subir):
    archivos = _archivos()
    subir("plan", json_=_manifiesto(archivos))
    p = {"ruta": "reunion.wav", "desde": 0}
    assert subir("parte", params=p, content=b"x" * 100).json() == {"hasta": 100}
    for desde in (0, 50, 200):
        r = subir("parte", params={**p, "desde": desde}, content=b"x" * 100)
        assert r.status_code == 409 and r.json()["hasta"] == 100


def test_lo_que_llega_distinto_no_se_da_por_bueno_y_se_vuelve_a_pedir_solo_eso(subir):
    archivos = _archivos()
    malos = {**archivos, "reunion.wav": b"RIFF" + b"\x02" * 5000}
    subir("plan", json_=_manifiesto(archivos))
    for ruta, b in malos.items():
        subir("parte", params={"ruta": ruta, "desde": 0}, content=b)
    r = subir("cerrar")
    assert r.status_code == 409 and r.json()["mal"] == ["reunion.wav"] and reuniones.lista() == []
    assert subir("plan", json_=_manifiesto(archivos)).json()["faltan"] == [{"ruta": "reunion.wav", "desde": 0}]
    _mandar(subir, archivos)
    assert subir("cerrar").json() == {"ok": True}


def test_cerrar_a_medias_no_deja_media_reunion(subir):
    archivos = _archivos()
    subir("plan", json_=_manifiesto(archivos))
    subir("parte", params={"ruta": "meta.json", "desde": 0}, content=archivos["meta.json"])
    r = subir("cerrar")
    assert r.status_code == 409 and "reunion.wav" in r.json()["faltan"] and reuniones.lista() == []


def test_si_la_respuesta_de_cerrar_se_pierde_repetirlo_dice_que_ya_esta(subir):
    _mandar(subir, _archivos())
    subir("cerrar")
    assert subir("cerrar").json() == {"ok": True}
    assert subir("plan", json_=_manifiesto(_archivos())).json() == {"hecha": True}
    assert subir("parte", params={"ruta": "meta.json", "desde": 0}, content=b"x").status_code == 409


@pytest.mark.parametrize("ruta", [
    "../x", "fotos/../../x.jpg", "/etc/passwd", "reunion.wav/../x", "token", "procesado.json", "compartida.json",
    "recibida.json", "reunion.opus", "reunion-1.wav", "reunion-100.wav", "fotos/1.jpg", "fotos/٠٠٠٠٠١.jpg",
    "meta.json\n", "fotos\\000001.jpg", "META.JSON", "", None, 7])
def test_solo_entran_los_archivos_de_una_grabacion(subir, tmp_path, ruta):
    m = _manifiesto(_archivos())
    m["archivos"].append({"ruta": ruta, "bytes": 1, "sha256": "0" * 64})
    assert subir("plan", json_=m).status_code == 422
    subir("plan", json_=_manifiesto(_archivos()))
    assert subir("parte", params={"ruta": str(ruta), "desde": 0}, content=b"x").status_code == 422
    assert [p for p in tmp_path.rglob("*") if p.name in ("x", "x.jpg", "passwd")] == []


@pytest.mark.parametrize("plan", [None, [], {}, {"archivos": []}, {"archivos": "x"}, {"archivos": [1]},
                                  {"archivos": [{"ruta": "meta.json", "bytes": 1}]},
                                  {"archivos": [{"ruta": "meta.json", "bytes": -1, "sha256": "0" * 64}]},
                                  {"archivos": [{"ruta": "meta.json", "bytes": True, "sha256": "0" * 64}]},
                                  {"archivos": [{"ruta": "reunion.wav", "bytes": 1, "sha256": "0" * 64}]},
                                  {"archivos": [{"ruta": "meta.json", "bytes": 1, "sha256": "0" * 64}] * 2}])
def test_un_plan_que_no_se_entiende_se_rechaza(subir, plan):
    assert subir("plan", json_=plan).status_code == 422


def test_los_topes_se_miran_en_el_plan_antes_de_que_llegue_nada(subir, monkeypatch):
    def con(**pesos):
        m = _manifiesto(_archivos())
        m["archivos"] = [{**a, "bytes": pesos.get(a["ruta"].split(".")[0], a["bytes"])} for a in m["archivos"]]
        m["archivos"].append({"ruta": "micro.wav", "bytes": pesos.get("micro", 1), "sha256": "0" * 64})
        return subir("plan", json_=m)
    assert con(reunion=subida.TOPE_ARCHIVO + 1).status_code == 413
    assert con(meta=2 * subida.MB).status_code == 413
    monkeypatch.setattr(subida.shutil, "disk_usage", lambda _: type("D", (), {"free": 100 * subida.GB}))
    assert con(reunion=subida.TOPE_ARCHIVO).status_code == 200
    monkeypatch.setattr(subida, "TOPE_REUNION", 6 * subida.GB)
    assert con(reunion=subida.TOPE_ARCHIVO, micro=3 * subida.GB).status_code == 413


def test_si_no_cabe_dejando_el_margen_se_dice_y_no_es_para_siempre(subir, monkeypatch):
    monkeypatch.setattr(subida.shutil, "disk_usage", lambda _: type("D", (), {"free": subida.MARGEN + 100}))
    r = subir("plan", json_=_manifiesto(_archivos()))
    assert r.status_code == 507 and "no cabe" in r.json()["error"] and "definitivo" not in r.json()


def test_una_parte_o_un_plan_enormes_se_rechazan_sin_leerlos(subir):
    for que, tope in (("parte", subida.PARTE), ("plan", subida.TOPE_PLAN), ("cerrar", 1024)):
        assert subir(que, headers={"content-length": str(tope + 1)}, content=b"").status_code == 413


def test_solo_se_sube_lo_que_el_hub_encargo_a_ese_windows(subir, laptop):
    pc = agente_windows.alta("PC")
    otro = TestClient(web.app, base_url=f"https://{FUERA}", headers={reuniones.CABECERA: pc["llave"]})
    m = _manifiesto(_archivos())
    assert otro.post(f"/api/reuniones/subida/{ID}/plan", json=m).status_code == 404
    assert subir("plan", id_="20261230-999999", json_=m).status_code == 404
    local = TestClient(web.app, headers={reuniones.CABECERA: reuniones.conectar_agente()["llave"]})
    assert local.post(f"/api/reuniones/subida/{ID}/plan", json=m).status_code == 403
    assert local.post(f"/api/reuniones/subida/{ID}-kvm/plan", json=m).status_code == 403


def test_una_reunion_que_ya_estaba_no_se_pisa(subir, tmp_path):
    d = tmp_path / "grabaciones" / ID
    d.mkdir(parents=True)
    (d / "meta.json").write_text("la de antes")
    r = subir("plan", json_=_manifiesto(_archivos()))
    assert r.status_code == 409 and r.json()["definitivo"] is True
    assert (d / "meta.json").read_text() == "la de antes"


@pytest.mark.parametrize("cuando", ["plan", "cerrar"])
def test_un_enlace_que_no_lleva_a_ningun_sitio_tambien_ocupa_ese_nombre(subir, tmp_path, cuando):
    enlace = tmp_path / "grabaciones" / ID
    enlace.parent.mkdir(parents=True)
    if cuando == "cerrar":
        _mandar(subir, _archivos())
    enlace.symlink_to(tmp_path / "no-existe")
    r = subir("plan", json_=_manifiesto(_archivos())) if cuando == "plan" else subir("cerrar")
    assert r.status_code == 409 and r.json()["definitivo"] is True
    assert enlace.is_symlink() and not (tmp_path / "no-existe").exists()


def test_se_da_por_recibida_cuando_ya_esta_en_el_disco_y_no_solo_en_memoria(subir, monkeypatch, tmp_path):
    """El agente la marca «subida» con esta respuesta: tras un apagón justo
    después, el hub no puede haberse quedado con archivos vacíos."""
    pasos, fsync, rename = [], subida.os.fsync, subida.os.rename

    def ruta(fd):
        return str(subida.os.readlink(f"/proc/self/fd/{fd}")).removeprefix(str(tmp_path / "grabaciones") + "/")
    monkeypatch.setattr(subida.os, "fsync", lambda fd: (pasos.append(ruta(fd)), fsync(fd)))
    monkeypatch.setattr(subida.os, "rename", lambda a, b: (pasos.append("rename"), rename(a, b)))
    _mandar(subir, _archivos())
    assert subir("cerrar").status_code == 200
    antes = {p.rsplit(f"{ID}", 1)[-1].lstrip("/") for p in pasos[:pasos.index("rename")]}
    assert {"meta.json", "reunion.wav", "fotos/000003.jpg", "recibida.json", "fotos", ""} <= antes
    assert pasos[-1] == str(tmp_path / "grabaciones"), "y el nombre nuevo, después"


@pytest.mark.parametrize("cambio", [{"id": "20200101-000000"}, {"fin": None}, {"fin": "ayer"}, {"inicio": float("inf")},
                                    {"proceso": "x"}, {"titulo": 3}, {"tomas": [{"n": "a"}]}, {"cambios_monitor": 5}])
def test_un_meta_que_tumbaria_la_lista_no_entra(subir, cambio):
    archivos = _archivos(**{"meta.json": json.dumps({**META, **cambio}).encode()})
    _mandar(subir, archivos)
    assert subir("cerrar").status_code == 422 and reuniones.lista() == []


@pytest.mark.parametrize("cambio", ['"titulo": %s', '"proceso": {"nombre": %s}', '"errores": [%s]'])
def test_un_meta_con_medio_caracter_se_admite_limpio_y_no_tumba_la_lista(subir, tmp_path, cambio):
    """La reunión es buena: el nombre raro lo puso Windows, no quien graba."""
    meta = json.dumps({"id": ID, "inicio": 1.0, "fin": 61.0})[:-1] + ", " + cambio % SUELTO + "}"
    archivos = _archivos(**{"meta.json": meta.encode()})
    _mandar(subir, archivos)
    assert subir("cerrar").status_code == 200
    for ruta in ("/reuniones", f"/reuniones/{ID}"):
        assert TestClient(web.app).get(ruta).status_code == 200
    # Quien procesa lo lee del disco y lo escribe en la transcripción.
    json.dumps(json.loads((tmp_path / "grabaciones" / ID / "meta.json").read_text()), ensure_ascii=False).encode()


def test_una_reunion_con_medio_caracter_que_ya_estaba_tampoco_tumba_la_lista(tmp_path):
    d = tmp_path / "grabaciones" / ID
    d.mkdir(parents=True)
    (d / "meta.json").write_text(f'{{"id": "{ID}", "inicio": 1, "fin": 61, "titulo": {SUELTO}}}')
    (d / "resumen.json").write_text(f'{{"titulo": {SUELTO}, "resumen": "bien 😀 \\ud83d\\ude00"}}')
    html = TestClient(web.app).get(f"/reuniones/{ID}").text
    assert "bien 😀 😀" in html and TestClient(web.app).get("/reuniones").status_code == 200


def test_mil_corchetes_en_el_plan_o_en_el_meta_se_rechazan(subir):
    assert subir("plan", content=HONDO.encode()).status_code in (400, 422)
    hondo = _archivos(**{"meta.json": json.dumps({"id": ID, "inicio": 1.0, "fin": 61.0})[:-1].encode()
                         + b', "x": ' + HONDO.encode() + b"}"})
    _mandar(subir, hondo)
    assert subir("cerrar").status_code == 422
    assert TestClient(web.app).get("/reuniones").status_code == 200


def test_cada_agente_tiene_como_mucho_una_subida_a_medias_y_quitarlo_la_borra(subir, laptop, tmp_path):
    otra = "20261230-120000"
    reuniones._encargar(otra, laptop["id"])
    subir("plan", json_=_manifiesto(_archivos()))
    subir("plan", id_=otra, json_=_manifiesto(_archivos()))
    base = tmp_path / "grabaciones" / ".subiendo" / laptop["id"]
    assert sorted(p.name for p in base.iterdir()) == [otra, f"{otra}.json"]
    reuniones.quitar_agente(laptop["id"])
    assert not base.exists()


def test_sin_carpeta_elegida_lo_subido_va_a_los_datos_del_hub_y_lo_local_sigue_en_su_sitio(
        subir, laptop, tmp_path, monkeypatch):
    monkeypatch.delenv("REUNIONES_RAIZ")
    monkeypatch.setenv("REUNIONES_AGENTE", str(tmp_path / "windows" / "agente"))
    local = tmp_path / "windows" / "grabaciones" / "20261229-090000"
    local.mkdir(parents=True)
    (local / "meta.json").write_text(json.dumps({"id": local.name, "inicio": 1, "fin": 2}))
    assert reuniones.raices() == [local.parent]
    _mandar(subir, _archivos())
    subir("cerrar")
    assert reuniones.carpeta_de(ID) == reuniones.carpeta() / "grabaciones" / ID
    assert reuniones.carpeta_de(local.name) == local
    assert [x["id"] for x in reuniones.lista()] == [ID, local.name]
    assert [p.name for p in local.parent.iterdir()] == [local.name], "en la carpeta de este equipo no se escribe"


# ── una orden, un agente ──

def _late(fuera, **mas):
    return fuera.post("/api/reuniones/latido", json={**INVENTARIO, **mas}).json()


def test_la_orden_va_solo_al_windows_elegido_y_se_graba_en_uno_a_la_vez(fuera, laptop):
    from urllib.parse import unquote
    pc = agente_windows.alta("PC")
    otro = TestClient(web.app, base_url=f"https://{FUERA}", headers={reuniones.CABECERA: pc["llave"]})
    reuniones.latido(INVENTARIO)
    _late(fuera), _late(otro)
    casa = TestClient(web.app)
    casa.post("/reuniones/accion", data={"que": "grabar", "agente": laptop["id"], "monitor": "1", "titulo": "Una"})
    assert reuniones.en_curso() == laptop["id"]
    assert _late(fuera)["orden"]["titulo"] == "Una"
    assert _late(otro)["orden"] == {"grabar": False} and reuniones.latido(INVENTARIO)["orden"] == {"grabar": False}
    for quien in (pc["id"], reuniones.ESTE):
        r = casa.post("/reuniones/accion", data={"que": "grabar", "agente": quien, "monitor": "1"}, follow_redirects=False)
        assert "ya se está grabando" in unquote(r.headers["location"])
    casa.post("/reuniones/accion", data={"que": "parar"})
    assert _late(fuera)["orden"]["grabar"] is False and reuniones.en_curso() is None
    assert reuniones.encargadas(laptop["id"]) == [_late(fuera)["orden"]["id"]]


def test_quitar_el_windows_que_graba_deja_libre_la_grabacion(fuera, laptop):
    _late(fuera)
    reuniones.grabar("1", "", "", de=laptop["id"])
    reuniones.quitar_agente(laptop["id"])
    reuniones.latido(INVENTARIO)
    assert reuniones.grabar("1", "", "")["grabar"] is True


@pytest.mark.parametrize("quien", ["../..", "000000000000", "x", "este-equipo/../x"])
def test_no_se_ordena_grabar_a_un_windows_que_no_existe(quien):
    with pytest.raises(ValueError):
        reuniones.grabar("1", "", "", de=quien)
    with pytest.raises(ValueError):
        reuniones.pedir_miniaturas(quien)


def test_a_un_agente_que_no_sabe_subir_no_se_le_manda_grabar(fuera, laptop):
    _late(fuera, agente="0.4.0")
    with pytest.raises(ValueError, match="actualízalo"):
        reuniones.grabar("1", "", "", de=laptop["id"])


def test_una_llamada_en_otra_maquina_ni_dispara_la_grabacion_ni_cuenta_como_en_reunion(fuera, tmp_path, monkeypatch):
    """Mientras la persona no lo encienda para ese Windows (548). Pedirlo en el
    chat es otra cosa: ahí graba en el que llama, como el botón."""
    from hub.secretario import disparadores, memoria, piezas
    _late(fuera)
    assert not disparadores.en_reunion() and not disparadores.en_llamada()
    con = memoria.conectar(tmp_path / "memoria.db")
    monkeypatch.setattr(disparadores, "leer", lambda: [{"nombre": "x", "cuando": {"estado": "en_reunion"},
                                                        "haz": "grabar_reunion"}])
    monkeypatch.setattr(disparadores, "_hacer", lambda *a: pytest.fail("no tenía que disparar"))
    assert [disparadores.por_estado(con) for _ in range(5)] == [0] * 5
    assert reuniones.en_curso() is None
    from hub.secretario.acciones import pc
    monkeypatch.setattr(pc, "ESPERA_S", 0)
    with pytest.raises(RuntimeError, match="no confirmó"):
        piezas.acciones()["grabar_reunion"].ejecutar(con, {})
    assert reuniones.en_curso() not in (None, reuniones.ESTE)
    con.close()


def test_los_ajustes_de_la_ultima_grabacion_no_se_copian_de_una_maquina_a_otra(fuera, laptop):
    reuniones.latido(INVENTARIO)
    reuniones.grabar("1", "ms-teams.exe", "4", "la mía")
    reuniones.parar()
    _late(fuera)
    reuniones.grabar("1", "", "", "la de la laptop", de=laptop["id"])
    reuniones.parar()
    assert reuniones.orden()["titulo"] == "la mía" and reuniones.orden()["micro"] == "4"


# ── procesar, de una en una ──

def _recibida(tmp_path, id_):
    d = tmp_path / "grabaciones" / id_
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({**META, "id": id_}))
    (d / "recibida.json").write_text('{"agente": "x", "nombre": "Laptop"}')
    return d


def test_lo_que_llega_se_procesa_solo_y_de_una_en_una(subir, hub, tmp_path):
    otra = _recibida(tmp_path, "20261229-080000")
    (otra / "procesado.json").write_text('{"estado": "procesando"}')
    _mandar(subir, _archivos())
    subir("cerrar")
    assert hub == [], "hay otra procesándose: espera su turno"
    assert reuniones.detalle(ID)["se_procesa_sola"] is True
    (otra / "procesado.json").write_text('{"estado": "hecho"}')
    assert reuniones.procesar_pendientes() == ID and hub == [ID]


def test_las_que_esperan_salen_de_la_mas_vieja_a_la_mas_nueva(hub, tmp_path):
    (reuniones.carpeta() / "agentes").mkdir()
    for id_ in ("20261229-090000", "20261229-080000"):
        _recibida(tmp_path, id_)
    d = _recibida(tmp_path, "20261228-080000")
    (d / "recibida.json").unlink()          # de este equipo: la lanza su latido o el botón
    assert reuniones.procesar_pendientes() == "20261229-080000"


def test_que_no_arranque_el_procesado_no_es_un_fallo_de_la_subida(subir, monkeypatch):
    def falla(_):
        raise OSError("uv no está")
    monkeypatch.setattr(reuniones, "lanzar_procesado", falla)
    _mandar(subir, _archivos())
    assert subir("cerrar").json() == {"ok": True}


# ── qué enseña la pantalla ──

def test_en_este_equipo_y_sin_otros_la_pantalla_sale_de_lo_de_siempre():
    from hub import api
    reuniones.latido({**INVENTARIO, "equipo": "PC"})
    r = api.reuniones()
    assert r["de"] == reuniones.ESTE and r["de_fuera"] is None and r["otros"] == [] and r["agente"]["equipo"] == "PC"


def test_la_pantalla_graba_en_el_que_llama_y_si_hay_varios_en_el_que_esta_en_una_llamada(fuera, laptop):
    from hub import api
    pc = agente_windows.alta("PC")
    otro = TestClient(web.app, base_url=f"https://{FUERA}", headers={reuniones.CABECERA: pc["llave"]})
    callado = [{**INVENTARIO["apps"][0], "activa": False}]
    _late(fuera, apps=callado), _late(otro)
    assert api.reuniones()["de_fuera"]["nombre"] == "PC"
    _late(fuera), _late(otro, apps=callado)
    assert api.reuniones()["de_fuera"]["nombre"] == "Laptop"
    reuniones.latido(INVENTARIO)
    assert api.reuniones()["de"] == reuniones.ESTE, "el de este equipo, si llama, va primero"


def test_a_uno_de_otra_maquina_con_version_vieja_se_le_ofrece_bajarlo(fuera, laptop, tmp_path, monkeypatch):
    from hub import api
    (tmp_path / "componente" / "agente").mkdir(parents=True)
    (tmp_path / "componente" / "agente" / "agente.py").write_text('VERSION = "0.6.0"\n')
    monkeypatch.setenv("REUNIONES_PROYECTO", str(tmp_path / "componente"))
    _late(fuera)
    v = api.reuniones()["otros"][0]["version"]
    assert (v["estado"], v["corre"], v["hay"], v["copiada"]) == ("vieja", "0.5.0", "0.6.0", None)


def test_en_un_servidor_sin_windows_los_pasos_son_bajar_el_agente_e_instalarlo(fuera, monkeypatch):
    agente_windows.revocar(agente_windows.lista()[0]["id"])
    monkeypatch.delenv("REUNIONES_AGENTE")
    monkeypatch.setattr(reuniones, "_hay_disco_de_windows", lambda: False)
    p = reuniones.preparacion()
    assert p["en_otra_maquina"] and [x["id"] for x in p["pasos"]][-2:] == ["bajar", "instalado"]
    assert not p["tambien_aqui"]
    reuniones.conectar_agente()             # generada buscando cómo hacerlo: no cambia nada
    assert reuniones.preparacion()["en_otra_maquina"]
    monkeypatch.setattr(reuniones, "_hay_disco_de_windows", lambda: True)
    assert [x["id"] for x in reuniones.preparacion()["pasos"]][-4:] == ["carpeta", "agente", "instalado", "llave"]


def test_quien_puso_antes_el_portatil_puede_conectar_despues_el_agente_de_este_equipo(fuera):
    _late(fuera)
    html = _pantalla()
    assert "Grabar también en este equipo" in html and 'action="/reuniones/conectar"' in html
    reuniones.conectar_agente()
    reuniones.latido({**INVENTARIO, "equipo": "PC"})
    html = _pantalla()
    assert "Grabar también en este equipo" not in html and "agente conectado · PC" in html and "Laptop" in html


def test_si_ninguno_llama_se_ensena_el_ultimo_que_llamo(fuera, laptop, monkeypatch):
    from hub import api
    reuniones.conectar_agente()             # el de este equipo no ha llamado nunca
    _late(fuera)
    monkeypatch.setattr(reuniones, "VIVO_S", -1)
    assert api.reuniones()["de"] == laptop["id"]


def _pantalla(**k) -> str:
    return " ".join(TestClient(web.app).get("/reuniones").text.split())


def test_a_quien_graba_en_este_equipo_solo_le_sale_un_plegado_nuevo():
    reuniones.conectar_agente()
    reuniones.latido({**INVENTARIO, "equipo": "PC"})
    html = _pantalla()
    assert "agente conectado · PC" in html and 'name="agente"' not in html
    assert '<details class="tarjeta conexion" id="otros-windows" >' in html and "Grabar en otro Windows" in html
    assert "se transcribe aquí" in html


def test_la_pantalla_dice_desde_que_windows_se_graba_como_sube_y_cuanto_ocupa_alli(fuera, laptop, monkeypatch):
    monkeypatch.setattr(reuniones, "_hay_windows_aqui", lambda: False)    # un servidor
    _late(fuera, subida={"id": ID, "hechos": 30, "total": 200, "pendientes": 2, "guardadas": 3, "ocupa": 3 * 1024 ** 3,
                         "carpeta": r"C:\reuniones-laptop\grabaciones"})
    html = _pantalla()
    assert "agente conectado · Laptop" in html and f'name="agente" value="{laptop["id"]}"' in html
    assert "Subiendo una grabación: 15 % de 200 B" in html
    assert "su copia de 3 ya subidas (3,0 GB)" in html and r"C:\reuniones-laptop\grabaciones" in html
    assert "Generar la llave" not in html, "aquí no hay agente de este equipo que conectar"
    reuniones.grabar("1", "", "", "Semanal", de=laptop["id"])
    assert "Grabando en <strong>Laptop</strong> «Semanal»" in _pantalla()


def test_si_el_que_graba_deja_de_llamar_se_puede_parar_igual(fuera, laptop, monkeypatch):
    _late(fuera)
    reuniones.grabar("1", "", "", de=laptop["id"])
    monkeypatch.setattr(reuniones, "VIVO_S", -1)
    html = _pantalla()
    assert "Laptop desconectado" in html and 'value="parar"' in html


def test_lo_que_no_se_pudo_subir_se_dice(fuera):
    _late(fuera, subida={"id": ID, "error": "no cabe en el hub: quedan 2,0 GB <b>", "pendientes": 1})
    html = _pantalla()
    assert "No se pudo subir: no cabe en el hub: quedan 2,0 GB &lt;b&gt;. Lo sigue" in html


def test_la_pagina_de_una_que_llego_dice_de_donde(subir, hub, tmp_path):
    _mandar(subir, _archivos())
    subir("cerrar")
    assert "Llegó de «Laptop» y se procesa sola" in " ".join(TestClient(web.app).get(f"/reuniones/{ID}").text.split())


# ── si el Windows que graba deja de llamar (aviso del revisor) ──

def _callado(laptop, segundos: int):
    """Como si su último latido fuera de hace `segundos`."""
    f = reuniones._casa(laptop["id"]) / "latido.json"
    reuniones.escribir(f, {**reuniones.leer(f), "t": reuniones.time.time() - segundos})


@pytest.fixture
def graba_y_calla(fuera, laptop):
    """La laptop grababa y hace un minuto que no se sabe nada de ella; el
    agente de este equipo llama como siempre."""
    _late(fuera)
    o = reuniones.grabar("1", "ms-teams.exe", "", "En la laptop", de=laptop["id"])
    _callado(laptop, 60)
    reuniones.conectar_agente()
    reuniones.latido({**INVENTARIO, "equipo": "PC"})
    return o


def test_un_windows_que_se_apaga_grabando_no_deja_sin_grabacion_a_este_equipo(graba_y_calla, laptop):
    o = reuniones.grabar("1", "ms-teams.exe", "")
    assert reuniones.orden()["id"] == o["id"] and reuniones.en_curso() == reuniones.ESTE
    assert reuniones.orden(laptop["id"])["grabar"] is False, "nunca dos órdenes vivas"
    assert reuniones.parar()["id"] == o["id"]


def test_la_grabacion_automatica_tampoco_se_queda_sin_empezar(graba_y_calla, tmp_path, monkeypatch):
    from hub.secretario import disparadores, memoria, piezas
    from hub.secretario.acciones import pc
    piezas.poner_nivel("grabar_reunion", "auto")
    monkeypatch.setattr(pc, "ESPERA_S", 0)
    monkeypatch.setattr(disparadores, "leer", lambda: [
        {"nombre": "grabar", "cuando": {"estado": "en_reunion"}, "haz": "grabar_reunion"}])
    con = memoria.conectar(tmp_path / "memoria.db")
    for _ in range(disparadores.VUELTAS_PARA_ENTRAR):
        disparadores.por_estado(con, reunion=True)
    assert reuniones.orden()["grabar"] is True


def test_al_volver_se_le_dice_que_pare_y_lo_que_grabo_se_admite(graba_y_calla, fuera, laptop):
    local = reuniones.grabar("1", "ms-teams.exe", "")
    r = fuera.post("/api/reuniones/latido", json={**INVENTARIO, "grabando": {"id": graba_y_calla["id"], "segundos": 90}})
    assert r.json()["orden"]["grabar"] is False and r.json()["subir"] is True
    assert reuniones.orden()["id"] == local["id"] and reuniones.orden()["grabar"] is True
    assert graba_y_calla["id"] in reuniones.encargadas(laptop["id"]), "puede subirla"


def test_un_hipo_de_la_red_no_le_quita_la_grabacion(graba_y_calla, laptop):
    _callado(laptop, reuniones.VIVO_S + 2)
    with pytest.raises(reuniones.YaSeGraba, match="Laptop"):
        reuniones.grabar("1", "ms-teams.exe", "")
    assert reuniones.orden(laptop["id"])["grabar"] is True


def test_si_no_se_llega_a_grabar_tampoco_se_le_quita(graba_y_calla, laptop):
    with pytest.raises(ValueError, match="monitor"):
        reuniones.grabar("7", "ms-teams.exe", "")
    assert reuniones.orden(laptop["id"])["grabar"] is True


def test_la_automatica_espera_a_saber_si_el_otro_sigue_vivo(graba_y_calla, laptop, monkeypatch):
    """Sólo se dispara una vez, al entrar en la llamada: si el otro se apagó hace
    diez segundos, decir que no ya sería perder la reunión."""
    from hub.secretario.acciones import pc
    monkeypatch.setattr(pc, "ESPERA_S", 0)
    _callado(laptop, 10)
    monkeypatch.setattr(pc.time, "sleep", lambda s: _callado(laptop, 60))
    with pytest.raises(RuntimeError, match="no confirmó"):      # nadie graba de verdad aquí
        pc.GrabarReunion().ejecutar(None, {})
    assert reuniones.orden()["grabar"] is True


def test_pero_si_sigue_vivo_no_le_quita_la_suya_ni_se_queda_esperando(graba_y_calla, fuera, laptop, monkeypatch):
    from hub.secretario.acciones import pc
    vueltas = []
    monkeypatch.setattr(pc.time, "sleep", lambda s: vueltas.append(s) or _late(fuera))
    _late(fuera)
    r = pc.GrabarReunion().ejecutar(None, {})
    assert "«Laptop»" in r and "no empiezo otra" in r and not r.startswith("grabando")
    assert len(vueltas) <= 3 and reuniones.orden(laptop["id"])["grabar"] is True


def test_la_pantalla_deja_grabar_aqui_y_dice_que_paso_con_el_otro(graba_y_calla, fuera, monkeypatch):
    html = _pantalla()
    assert "agente conectado · PC" in html and 'value="grabar"' in html
    assert "Dejó de responder mientras grababa" in html and 'value="parar"' in html
    reuniones.grabar("1", "ms-teams.exe", "")
    html = _pantalla()
    assert "Grabando" in html and "Dejó de responder mientras grababa" in html
    _late(fuera)                            # volvió y se enteró: ya no hay nada que contar
    monkeypatch.setattr(reuniones, "VIVO_S", -1)
    assert "Dejó de responder" not in _pantalla()
