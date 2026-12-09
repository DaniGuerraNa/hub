"""Lo que el Claude del Puente KVM lee de una reunión (C-0546, decisión 494).

La persona elige en el panel del puente qué reunión `-kvm` le comparte a su
Claude y qué partes (transcripción, resumen, fotos); el puente lo deja en
`compartida.json` y el hub es quien lo comprueba y sirve, en texto y por
páginas, sólo a otro programa de esta máquina. Aquí: la carpeta armada con
el contrato de `reuniones/carpeta.py`, la página para un modelo (que también
usa el secretario) y la puerta `GET /api/reuniones/puente…`."""
from __future__ import annotations

import json

import pytest
import yaml
from fastapi.testclient import TestClient

from hub import acceso, api, db, opcionales, reuniones, web
from hub.secretario import herramientas

KVM = "20261120-093000-kvm"
WINDOWS = "20261120-090000"


@pytest.fixture
def carpetas(tmp_path, monkeypatch):
    agente = tmp_path / "grabaciones"
    agente.mkdir()
    monkeypatch.setenv("REUNIONES_RAIZ", str(agente))
    monkeypatch.setenv("PUENTE_HOME", str(tmp_path / "puente"))
    puente = tmp_path / "puente" / "reuniones"
    puente.mkdir(parents=True)
    opcionales.poner("puente-kvm", True)
    return agente, puente


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    def conexion():
        c = db.conectar(tmp_path / "hub.db")
        db.inicializar(c)
        return c
    monkeypatch.setattr(web, "conexion", conexion)
    return TestClient(web.app)


TRANSCRIPCION = [
    {"ini": 65.2, "fin": 70.0, "texto": "Empezamos con el despliegue.", "quien": "Persona 1"},
    {"ini": 90.0, "fin": 95.0, "texto": "Yo reviso la base de datos.", "quien": "Persona 2"},
    {"ini": 120.5, "fin": 125.0, "texto": "Queda para el jueves.", "quien": "Persona 3"},
]
RESUMEN = {"titulo": "Revisión del despliegue", "resumen": "Se repasó el despliegue.",
           "tareas": [{"quien": "Bruno", "que": "revisar la base"}]}


def _reunion(raiz, id_=KVM, *, fin=600, transcripcion=TRANSCRIPCION, resumen=RESUMEN,
             procesado="hecho", fotos=(65, 90), partes=None):
    """Una carpeta como la deja el puente y la completa `reuniones procesar`."""
    d = raiz / id_
    (d / "fotos").mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"id": id_, "inicio": 1000, **({"fin": 1000 + fin} if fin else {}),
                                             "origen": "jetkvm", "proceso": {"nombre": "Mac (JetKVM)"}}))
    (d / "reunion.wav").write_bytes(b"\0" * 64)
    for s in fotos:
        (d / "fotos" / f"{s:06d}.jpg").write_bytes(b"\xff\xd8\xff" + bytes([s % 256]))
    if transcripcion is not None:
        (d / "transcripcion.json").write_text(json.dumps(transcripcion))
        (d / "nombres.json").write_text(json.dumps({"Persona 1": "Ana", "Persona 2": "Bruno"}))
    if resumen is not None:
        (d / "resumen.json").write_text(json.dumps(resumen))
    if procesado:
        (d / "procesado.json").write_text(json.dumps({"estado": procesado, "etapas": {}}))
    if partes is not None:
        _compartir(d, partes)
    return d


def _compartir(d, partes):
    (d / "compartida.json").write_text(json.dumps({"partes": list(partes), "cuando": 1765200000}))


# ── qué está compartido ──


def test_compartida_solo_lee_partes_de_la_lista_cerrada_y_nunca_el_audio(carpetas):
    _, puente = carpetas
    _reunion(puente, partes=["resumen", "audio", "video", 3, "fotos"])
    assert reuniones.compartida(KVM) == frozenset({"resumen", "fotos"})


@pytest.mark.parametrize("contenido", ["{roto", "[]", '{"partes": "resumen"}', '{"otra": 1}', ""])
def test_un_compartida_json_roto_o_raro_no_comparte_nada(carpetas, contenido):
    _, puente = carpetas
    d = _reunion(puente)
    (d / "compartida.json").write_text(contenido)
    assert reuniones.compartida(KVM) == frozenset()


def test_sin_archivo_una_de_windows_o_con_la_herramienta_apagada_no_hay_nada_compartido(carpetas):
    agente, puente = carpetas
    _reunion(puente)
    assert reuniones.compartida(KVM) == frozenset()
    _compartir(_reunion(agente, WINDOWS), ["resumen"])
    assert reuniones.compartida(WINDOWS) == frozenset()
    _compartir(puente / KVM, ["resumen"])
    assert reuniones.compartida(KVM) == {"resumen"}
    opcionales.poner("puente-kvm", False)
    assert reuniones.compartida(KVM) == frozenset()


# ── la reunión en texto para un modelo ──


def test_las_lineas_llevan_la_hora_y_los_nombres_puestos_y_las_fotos_intercaladas(carpetas):
    _, puente = carpetas
    _reunion(puente)
    t = api.reunion_texto(KVM)
    assert t["lineas"] == ["[00:01:05] (foto)", "[00:01:05] Ana: Empezamos con el despliegue.",
                           "[00:01:30] (foto)", "[00:01:30] Bruno: Yo reviso la base de datos.",
                           "[00:02:00] Persona 3: Queda para el jueves."]
    assert t["fotos"] == [65, 90] and t["siguiente"] is None and t["total_s"] == 600
    assert t["titulo"] == "Revisión del despliegue" and t["resumen"] == RESUMEN and t["estado"] == "hecho"


def _larga(n=400):
    return [{"ini": i * 3 + 0.5, "fin": i * 3 + 2, "texto": f"frase número {i} " + "palabra " * 12,
             "quien": "Persona 1"} for i in range(n)]


def test_las_paginas_caben_en_el_tope_no_parten_una_linea_y_siguiente_no_repite_ni_salta(carpetas):
    _, puente = carpetas
    _reunion(puente, transcripcion=_larga(), fotos=range(0, 1200, 37))
    entera = api.reunion_texto(KVM, tope=10**9)["lineas"]
    assert entera, "sin líneas esto no prueba nada"
    leidas, desde, paginas = [], 0, 0
    while desde is not None:
        p = api.reunion_texto(KVM, desde, tope=2_000)
        assert sum(len(x) + 1 for x in p["lineas"]) <= 2_000
        assert all(x in entera for x in p["lineas"]), "ninguna línea partida"
        assert ("resumen" in p) == (desde == 0), "el resumen, sólo en la primera"
        leidas += p["lineas"]
        desde, paginas = p["siguiente"], paginas + 1
    assert leidas == entera and paginas > 5


def test_lo_de_un_mismo_segundo_no_se_parte_entre_dos_paginas(carpetas):
    _, puente = carpetas
    mismo = [{"ini": 10.1 + i / 100, "fin": 11, "texto": "x" * 40, "quien": "Persona 1"} for i in range(3)]
    _reunion(puente, transcripcion=[{"ini": 5, "fin": 6, "texto": "hola", "quien": "Persona 2"}, *mismo],
             fotos=())
    p = api.reunion_texto(KVM, tope=80)
    assert p["lineas"] == ["[00:00:05] Bruno: hola"] and p["siguiente"] == 10
    p = api.reunion_texto(KVM, 10, tope=80)
    assert len(p["lineas"]) == 3 and p["siguiente"] is None, "si no cabe, va entero: la página avanza"


@pytest.mark.parametrize("procesado,fin,estado", [("procesando", 600, "procesando"), (None, 600, "sin-procesar"),
                                                  (None, None, "grabando")])
def test_sin_terminar_de_procesar_no_hay_texto_a_medias_y_el_aviso_dice_por_que(carpetas, procesado, fin, estado):
    _, puente = carpetas
    _reunion(puente, procesado=procesado, fin=fin)
    t = api.reunion_texto(KVM)
    assert t["estado"] == estado and t["lineas"] == [] and "resumen" not in t
    assert "en unos minutos" in t["aviso"]


def test_con_fallo_y_sin_resumen_da_las_lineas_y_avisa_de_que_falta_el_resumen(carpetas):
    _, puente = carpetas
    _reunion(puente, procesado="fallo", resumen=None)
    t = api.reunion_texto(KVM)
    assert t["estado"] == "fallo" and len(t["lineas"]) == 5 and "resumen" not in t
    assert "falta el resumen" in t["aviso"] and t["titulo"] is None


def test_el_secretario_lee_la_primera_pagina_sin_fotos_y_sabe_que_hay_mas(carpetas, monkeypatch):
    _, puente = carpetas
    _reunion(puente, transcripcion=_larga(3000), fotos=(65,))
    d = herramientas._reunion(None, {"id": KVM})
    assert d["resumen"] == RESUMEN and d["transcripcion"][0].startswith("[00:00:00] Ana: frase número 0")
    assert not any("(foto)" in x for x in d["transcripcion"])
    assert "desde" in d["sigue"]
    siguiente = int(d["sigue"].split("desde ")[1].split()[0])
    d2 = herramientas._reunion(None, {"id": KVM, "desde": siguiente})
    assert d2["resumen"] is None and d2["transcripcion"][0] not in d["transcripcion"]
    assert len(herramientas.acotar(d)) <= herramientas.TOPE_SALIDA


# ── la puerta: GET /api/reuniones/puente… ──


def test_la_lista_trae_solo_las_del_puente_con_su_estado_y_lo_compartido(carpetas, cliente):
    agente, puente = carpetas
    _reunion(puente, partes=["fotos", "transcripcion"])
    _reunion(puente, "20261121-080000-kvm", procesado=None)
    _reunion(agente, "20261122-080000")  # más nueva, del agente de Windows
    r = cliente.get("/api/reuniones/puente")
    assert r.status_code == 200
    assert r.json() == {"reuniones": [
        {"id": "20261121-080000-kvm", "titulo": "Revisión del despliegue", "fecha": "2026-11-21T08:00:00",
         "duracion_s": 600, "estado": "sin-procesar", "partes": []},
        {"id": KVM, "titulo": "Revisión del despliegue", "fecha": "2026-11-20T09:30:00",
         "duracion_s": 600, "estado": "hecho", "partes": ["transcripcion", "fotos"]}]}


def test_la_lista_por_carpeta_no_pierde_las_del_puente_aunque_haya_muchas_de_windows(carpetas):
    agente, puente = carpetas
    _reunion(puente)
    for i in range(3):
        _reunion(agente, f"20261123-08000{i}")
    assert [x["id"] for x in reuniones.lista(2)] == ["20261123-080002", "20261123-080001"]
    assert [x["id"] for x in reuniones.lista(2, raiz=reuniones.raiz_puente())] == [KVM]


def test_todo_compartido_da_resumen_lineas_y_fotos(carpetas, cliente):
    _, puente = carpetas
    _reunion(puente, partes=["transcripcion", "resumen", "fotos"])
    d = cliente.get(f"/api/reuniones/puente/{KVM}").json()
    assert d["partes"] == ["transcripcion", "resumen", "fotos"] and d["resumen"] == RESUMEN
    assert "[00:01:05] Ana: Empezamos con el despliegue." in d["lineas"] and "[00:01:30] (foto)" in d["lineas"]
    assert d["fotos"] == [65, 90] and d["siguiente"] is None and d["total_s"] == 600
    assert "audio" not in json.dumps(d) and "wav" not in json.dumps(d)


def test_solo_el_resumen_no_trae_lineas_ni_fotos(carpetas, cliente):
    _, puente = carpetas
    _reunion(puente, partes=["resumen"])
    d = cliente.get(f"/api/reuniones/puente/{KVM}").json()
    assert d["resumen"] == RESUMEN and "lineas" not in d and "fotos" not in d
    assert "Empezamos" not in json.dumps(d)
    assert "resumen" not in cliente.get(f"/api/reuniones/puente/{KVM}?desde=60").json()


def test_solo_las_fotos_trae_sus_segundos_y_ni_texto_ni_resumen(carpetas, cliente):
    _, puente = carpetas
    _reunion(puente, partes=["fotos"])
    d = cliente.get(f"/api/reuniones/puente/{KVM}").json()
    assert d["fotos"] == [65, 90] and "lineas" not in d and "resumen" not in d
    assert "Empezamos" not in json.dumps(d) and "Ana" not in json.dumps(d)
    r = cliente.get(f"/api/reuniones/puente/{KVM}/foto/65")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert r.content == (puente / KVM / "fotos" / "000065.jpg").read_bytes()
    assert cliente.get(f"/api/reuniones/puente/{KVM}/foto/66").status_code == 404


def test_solo_la_transcripcion_no_lleva_fotos_intercaladas(carpetas, cliente):
    _, puente = carpetas
    _reunion(puente, partes=["transcripcion", "audio"])
    d = cliente.get(f"/api/reuniones/puente/{KVM}").json()
    assert d["partes"] == ["transcripcion"] and len(d["lineas"]) == 3
    assert "fotos" not in d and not any("(foto)" in x for x in d["lineas"]) and "resumen" not in d


def test_sin_compartir_o_con_solo_audio_o_roto_se_niega(carpetas, cliente):
    _, puente = carpetas
    d = _reunion(puente)
    assert cliente.get(f"/api/reuniones/puente/{KVM}").status_code == 403
    _compartir(d, ["audio"])
    r = cliente.get(f"/api/reuniones/puente/{KVM}")
    assert r.status_code == 403 and r.json() == {"error": "no compartida"}
    (d / "compartida.json").write_text("{roto")
    assert cliente.get(f"/api/reuniones/puente/{KVM}").status_code == 403


def test_una_foto_no_compartida_se_niega_aunque_exista(carpetas, cliente):
    _, puente = carpetas
    _reunion(puente, partes=["transcripcion", "resumen"])
    assert cliente.get(f"/api/reuniones/puente/{KVM}/foto/65").status_code == 403


def test_procesando_no_trae_texto_y_con_fallo_trae_las_lineas_sin_resumen(carpetas, cliente):
    _, puente = carpetas
    d = _reunion(puente, procesado="procesando", partes=["transcripcion", "resumen"])
    r = cliente.get(f"/api/reuniones/puente/{KVM}").json()
    assert r["estado"] == "procesando" and "lineas" not in r and "resumen" not in r
    assert "se procesa sola" in r["aviso"] or "en unos minutos" in r["aviso"]
    (d / "procesado.json").write_text(json.dumps({"estado": "fallo", "error": "sin red"}))
    (d / "resumen.json").unlink()
    r = cliente.get(f"/api/reuniones/puente/{KVM}").json()
    assert r["estado"] == "fallo" and len(r["lineas"]) == 3 and "resumen" not in r
    assert "falta el resumen" in r["aviso"]


def test_un_id_de_windows_o_que_no_existe_da_404(carpetas, cliente):
    agente, _ = carpetas
    _compartir(_reunion(agente, WINDOWS), ["transcripcion"])
    for id_ in (WINDOWS, "20261120-093001-kvm", "..%2F..%2Fetc", "20261120-093000-kvmx"):
        assert cliente.get(f"/api/reuniones/puente/{id_}").status_code == 404, id_
    assert cliente.get(f"/api/reuniones/puente/{WINDOWS}/foto/65").status_code == 404


def test_con_la_herramienta_apagada_no_hay_reuniones_del_puente(carpetas, cliente):
    _, puente = carpetas
    _reunion(puente, partes=["transcripcion", "resumen", "fotos"])
    opcionales.poner("puente-kvm", False)
    assert cliente.get("/api/reuniones/puente").status_code == 404
    assert cliente.get(f"/api/reuniones/puente/{KVM}").status_code == 404
    assert cliente.get(f"/api/reuniones/puente/{KVM}/foto/65").status_code == 404


def test_con_origin_se_niega_aunque_venga_de_esta_maquina(carpetas, cliente):
    """Un navegador pone siempre `Origin` en un fetch entre orígenes: así una
    página abierta en casa no lee la reunión aunque llegue por loopback."""
    _, puente = carpetas
    _reunion(puente, partes=["transcripcion", "resumen", "fotos"])
    for url in ("/api/reuniones/puente", f"/api/reuniones/puente/{KVM}", f"/api/reuniones/puente/{KVM}/foto/65"):
        for origen in ("http://127.0.0.1:8787", "https://sitio.example"):
            assert cliente.get(url, headers={"Origin": origen}).status_code == 403, (url, origen)


def test_un_get_de_navegador_sin_origin_se_niega_por_sec_fetch_site(carpetas, cliente):
    """Un `<img src>` de cualquier web abierta en casa no lleva `Origin`, pero
    sí `Sec-Fetch-Site`: sin esto, esa página sabría si una foto existe."""
    _, puente = carpetas
    _reunion(puente, partes=["transcripcion", "resumen", "fotos"])
    for url in ("/api/reuniones/puente", f"/api/reuniones/puente/{KVM}", f"/api/reuniones/puente/{KVM}/foto/65"):
        for sitio in ("cross-site", "same-site", "same-origin", "none"):
            assert cliente.get(url, headers={"Sec-Fetch-Site": sitio}).status_code == 403, (url, sitio)
    assert cliente.get("/api/acceso/aparato", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_desde_fuera_de_esta_maquina_se_niega_aunque_el_aparato_este_dado_de_alta(carpetas):
    from test_acceso import FUERA, _dar_de_alta
    _, puente = carpetas
    _reunion(puente, partes=["transcripcion", "resumen", "fotos"])
    acceso.archivo().parent.mkdir(parents=True, exist_ok=True)
    acceso.archivo().write_text(yaml.safe_dump({"hosts": [FUERA]}), encoding="utf-8")
    fuera = TestClient(web.app, base_url=f"https://{FUERA}")
    sin_alta = TestClient(web.app, base_url=f"https://{FUERA}")
    fuera.cookies.set(acceso.COOKIE, _dar_de_alta(fuera, "Móvil de prueba"))
    otra_ip = TestClient(web.app, client=("192.168.1.20", 50000))
    for url in ("/api/reuniones/puente", f"/api/reuniones/puente/{KVM}", f"/api/reuniones/puente/{KVM}/foto/65"):
        for c in (fuera, sin_alta, otra_ip):
            r = c.get(url)
            assert r.status_code == 403 and "Empezamos" not in r.text, (url, c.base_url)


def test_la_puerta_de_esta_maquina_es_una_sola():
    """La de la 472 y la de la 494 son la misma función: si una se afloja, se
    ve en las dos."""
    import inspect
    for ruta in (web.api_acceso_aparato, web.api_reuniones_del_puente, web.api_reunion_del_puente,
                 web.api_foto_del_puente):
        assert "_solo_esta_maquina(request)" in inspect.getsource(ruta), ruta.__name__
