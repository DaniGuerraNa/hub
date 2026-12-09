"""Reuniones para Claude (decisión 494 del hub, C-0546).

Lo que se protege: que lo compartido lo elija sólo la persona, con su clic, y
sólo de la lista cerrada (el audio nunca); que Claude vea sólo lo compartido
y siempre a través del hub, que es quien lo comprueba; que su pedido sea uno a
la vez y espere a que ella decida, sin pasar del tope; y que el teléfono no
tenga estas herramientas.
"""

from __future__ import annotations

import asyncio
import json
import time

import pytest

from puente_kvm import compartir, mcp_servidor, mediciones, movil, pedidos, reunion

from .ayuda import PERSONA, mcp_contra, puente_simulado
from .conftest import puerto_libre
from .hub_falso import HubFalso, en_marcha

#: Lo que pone el navegador en un GET de la propia página.
PAGINA = {"Sec-Fetch-Site": "same-origin"}
ID = "20261208-153000-kvm"


@pytest.fixture
def con_hub(monkeypatch):
    """El puente simulado y, en su puerto de verdad, un hub de mentira con tres reuniones."""
    puerto = puerto_libre()
    monkeypatch.setattr(movil, "PUERTO_HUB", puerto)
    with puente_simulado(lineas=20) as (c, _):
        hub = HubFalso(reunion.raiz())
        hub.grabar(ID, "Revisión del cierre", lineas=[
            (65, "Ana", "Empezamos por la conciliación."), (90, "Luis", "Tarda once minutos."),
            (400, "Ana", "Lo vemos el jueves.")], fotos=[65, 90, 410],
            resumen={"titulo": "Revisión del cierre", "puntos": ["Tarda once minutos"]})
        hub.grabar("20261207-100000-kvm", None, duracion_s=1500, lineas=[(5, "Eva", "Hola.")])
        hub.grabar("20261206-091500-kvm", "Planificación", estado="procesando")
        with en_marcha(hub, puerto):
            yield c, hub


def _compartir(c, id_, partes, cabeceras=PERSONA):
    return c.post(f"/api/reuniones/{id_}/compartir", json={"partes": partes}, headers=cabeceras)


def _archivo(id_=ID):
    return reunion.raiz() / id_ / compartir.ARCHIVO


# ── compartir: sólo la persona, y sólo de la lista cerrada ──────────────────
def test_compartir_escribe_solo_las_partes_de_la_lista_y_nunca_el_audio(con_hub):
    c, _ = con_hub
    r = _compartir(c, ID, ["fotos", "audio", "transcripcion", "reunion.wav", 3, "fotos"])
    assert r.status_code == 200, r.text
    assert r.json() == {"id": ID, "partes": ["transcripcion", "fotos"]}
    datos = json.loads(_archivo().read_text())
    assert datos["partes"] == ["transcripcion", "fotos"] and abs(datos["cuando"] - time.time()) < 5
    assert not _archivo().with_suffix(".tmp").exists()  # se escribió entero y se renombró
    # La bitácora dice qué reunión y qué partes; nada de lo que se dijo en ella.
    apunte = c.get("/api/bitacora").json()[-1]
    assert apunte["quien"] == "persona" and ID in apunte["detalle"] and "transcripcion, fotos" in apunte["detalle"]
    assert "conciliación" not in json.dumps(c.get("/api/bitacora").json(), ensure_ascii=False)


def test_compartir_con_una_lista_vacia_borra_el_archivo_y_sin_nada_valido_tambien(con_hub):
    c, _ = con_hub
    _compartir(c, ID, ["resumen"])
    assert _archivo().exists()
    assert _compartir(c, ID, []).json()["partes"] == [] and not _archivo().exists()
    _compartir(c, ID, ["resumen"])
    assert _compartir(c, ID, ["audio"]).json()["partes"] == [] and not _archivo().exists()
    assert _compartir(c, ID, []).status_code == 200  # quitar lo que no estaba no falla
    assert "deja de compartir" in c.get("/api/bitacora").json()[-1]["detalle"]


@pytest.mark.parametrize("id_", ["20261208-153000", "20261208-153000-kvm.", "x-kvm", "20261208-153000-KVM",
                                 "..", "20261209-000000-kvm"])
def test_compartir_rechaza_un_id_malo_o_una_reunion_que_no_existe(con_hub, id_):
    c, _ = con_hub
    r = _compartir(c, id_, ["resumen"])
    assert r.status_code == 404, r.text
    assert not list(reunion.raiz().rglob(compartir.ARCHIVO))


def test_compartir_rechaza_unas_partes_que_no_son_una_lista(con_hub):
    c, _ = con_hub
    assert c.post(f"/api/reuniones/{ID}/compartir", json={"partes": "resumen"}, headers=PERSONA).status_code == 400
    assert not _archivo().exists()


@pytest.mark.parametrize("cabeceras", [{}, {"Origin": "http://otra.web"}, PAGINA])
def test_compartir_exige_el_origin_de_la_persona(con_hub, cabeceras):
    # Sin Origin es Claude (su MCP) o una orden suelta: no se comparte a sí mismo.
    c, _ = con_hub
    assert _compartir(c, ID, ["transcripcion"], cabeceras).status_code == 403
    assert not _archivo().exists()


# ── lo que ve cada uno ──────────────────────────────────────────────────────
def test_el_panel_ve_todas_y_claude_solo_las_compartidas(con_hub):
    c, hub = con_hub
    _compartir(c, ID, ["resumen"])
    todas = c.get("/api/reuniones", headers=PAGINA)
    assert todas.status_code == 200, todas.text
    assert [r["id"] for r in todas.json()["reuniones"]] == [ID, "20261207-100000-kvm", "20261206-091500-kvm"]
    assert todas.json()["reuniones"][0]["partes"] == ["resumen"]
    assert todas.json()["reuniones"][1] == {"id": "20261207-100000-kvm", "titulo": None,
                                            "fecha": "2026-12-07T10:00:00", "duracion_s": 1500,
                                            "estado": "hecho", "partes": []}
    suyas = c.get("/api/claude/reuniones").json()["reuniones"]
    assert suyas == [{"id": ID, "titulo": "Revisión del cierre", "fecha": "2026-12-08T15:30:00", "duracion_s": 3600,
                      "estado": "hecho", "partes": ["resumen"]}]
    # La lista entera es de la página: sin lo que pone el navegador, no se da.
    assert c.get("/api/reuniones").status_code == 403
    assert c.get("/api/reuniones", headers={**PAGINA, "Origin": "http://otra.web"}).status_code == 403
    # Al hub sólo le llegan sus rutas de reuniones, sin Origin.
    assert hub.peticiones and all(p["origin"] is None and p["ruta"].startswith("/api/reuniones/puente")
                                  for p in hub.peticiones)


def test_lo_de_claude_no_lo_puede_pedir_una_pagina_ni_con_un_img(con_hub):
    """Un `<img src>` de cualquier web no lleva `Origin` pero sí `Sec-Fetch-Site`."""
    c, _ = con_hub
    _compartir(c, ID, ["transcripcion", "resumen", "fotos"])
    for url in ("/api/claude/reuniones", f"/api/claude/reuniones/{ID}", f"/api/claude/reuniones/{ID}/foto/65.jpg"):
        for sitio in ("cross-site", "same-origin", "none"):
            assert c.get(url, headers={"Sec-Fetch-Site": sitio}).status_code == 403, (url, sitio)
    assert c.get("/api/claude/reuniones").status_code == 200


def test_la_lista_para_claude_filtra_lo_que_no_tiene_partes_validas():
    lista = [{"id": ID, "titulo": "a", "partes": ["audio"]},
             {"id": "../x", "titulo": "b", "partes": ["resumen"]},
             {"id": "20261207-100000-kvm", "titulo": "c", "partes": ["fotos", "audio", "resumen"], "extra": "fuera"},
             "no es una reunión"]
    assert compartir.compartidas(lista) == [{"id": "20261207-100000-kvm", "titulo": "c", "fecha": None,
                                             "duracion_s": None, "estado": None, "partes": ["resumen", "fotos"]}]
    assert compartir.compartidas(None) == []


def test_leer_reunion_con_el_hub_simulado_devuelve_la_forma_del_contrato(con_hub, monkeypatch):
    c, hub = con_hub
    mcp_contra(c, monkeypatch)
    hub.tope = 60  # páginas cortas, para ver el paso a la siguiente
    leer = lambda **kw: asyncio.run(mcp_servidor.leer_reunion(**kw))  # noqa: E731

    sin_nada = leer()
    assert sin_nada["reuniones"] == [] and "pedir_reunion" in sin_nada["siguiente"]
    with pytest.raises(mcp_servidor.ErrorPuente, match="no está compartida"):
        leer(id=ID)

    _compartir(c, ID, ["transcripcion", "resumen"])
    r = leer(id=ID)
    assert r["resumen"] == {"titulo": "Revisión del cierre", "puntos": ["Tarda once minutos"]}
    assert r["texto"] == "[00:01:05] Ana: Empezamos por la conciliación."
    assert r["partes"] == ["transcripcion", "resumen"] and "fotos" not in r
    assert "leer_reunion('20261208-153000-kvm', desde=90)" in r["siguiente"]
    r2 = leer(id=ID, desde=90)
    assert "resumen" not in r2 and r2["texto"] == "[00:01:30] Luis: Tarda once minutos."
    ultima = leer(id=ID, desde=400)
    assert ultima["texto"] == "[00:06:40] Ana: Lo vemos el jueves." and "última página" in ultima["siguiente"]
    # Sin las fotos compartidas, el hub no da ninguna.
    with pytest.raises(mcp_servidor.ErrorPuente, match="no está compartida"):
        leer(id=ID, foto=65)

    _compartir(c, ID, ["transcripcion", "fotos"])
    r = leer(id=ID)
    assert "resumen" not in r and r["fotos"] == [65] and "(foto)" in r["texto"]
    texto, img = leer(id=ID, foto=65)
    assert "00:01:05" in texto and isinstance(img, mcp_servidor.Image)
    from PIL import Image as PIL
    import io
    assert PIL.open(io.BytesIO(img.data)).width == 1600
    with pytest.raises(mcp_servidor.ErrorPuente, match="No hay foto"):
        leer(id=ID, foto=66)
    # Lo que se apuntó dice qué reunión y qué segundo, nunca lo dicho en ella.
    bitacora = json.dumps(c.get("/api/bitacora").json(), ensure_ascii=False)
    assert f"Claude lee la reunión {ID}" in bitacora and "conciliación" not in bitacora and "jueves" not in bitacora


def test_una_reunion_sin_procesar_da_el_aviso_y_ningun_texto(con_hub, monkeypatch):
    c, _ = con_hub
    mcp_contra(c, monkeypatch)
    _compartir(c, "20261206-091500-kvm", ["transcripcion", "resumen"])
    r = asyncio.run(mcp_servidor.leer_reunion(id="20261206-091500-kvm"))
    assert "procesa sola" in r["aviso"] and "texto" not in r and "resumen" not in r


def test_un_id_malo_no_llega_al_hub(con_hub, monkeypatch):
    c, hub = con_hub
    mcp_contra(c, monkeypatch)
    for malo in ("../acceso", "20261208-153000-kvm/../../x", "20261208-153000"):
        with pytest.raises(mcp_servidor.ErrorPuente, match="no es el de una reunión"):
            asyncio.run(mcp_servidor.leer_reunion(id=malo))
    assert c.get("/api/claude/reuniones/20261208-153000").status_code == 404
    assert not hub.peticiones


def test_sin_hub_el_panel_y_claude_reciben_un_mensaje_claro(monkeypatch):
    monkeypatch.setattr(movil, "PUERTO_HUB", puerto_libre())  # nadie escucha ahí
    with puente_simulado(lineas=20) as (c, _):
        r = c.get("/api/reuniones", headers=PAGINA)
        assert r.status_code == 503 and "El hub no contesta" in r.json()["detail"]
        mcp_contra(c, monkeypatch)
        with pytest.raises(mcp_servidor.ErrorPuente, match="El hub no contesta"):
            asyncio.run(mcp_servidor.leer_reunion())


def test_con_el_hub_sin_la_puerta_el_mensaje_dice_que_mire_el_hub(monkeypatch):
    # Un hub que no tiene la ruta (o con el Puente KVM apagado) no es un error en blanco.
    from fastapi import FastAPI

    puerto = puerto_libre()
    monkeypatch.setattr(movil, "PUERTO_HUB", puerto)

    class SinPuerta(HubFalso):
        def app(self):
            return FastAPI()

    with puente_simulado(lineas=20) as (c, _), en_marcha(SinPuerta(reunion.raiz()), puerto):
        r = c.get("/api/reuniones", headers=PAGINA)
        assert r.status_code == 503 and "Puente KVM y Reuniones" in r.json()["detail"]


# ── el pedido de Claude ─────────────────────────────────────────────────────
def test_el_pedido_es_uno_a_la_vez_y_uno_nuevo_sustituye_al_anterior():
    p = compartir.Pedidos()
    primero = p.abrir("  para ver\nla explicación  ")
    assert primero.motivo == "para ver la explicación" and p.abierto()["id"] == primero.id
    segundo = p.abrir("x" * 1000)
    assert len(segundo.motivo) == compartir.MOTIVO_MAX
    assert primero.estado == "sustituido" and p.de(primero.id)["estado"] == "sustituido"
    assert p.abierto()["id"] == segundo.id
    with pytest.raises(compartir.NoExiste):
        p.cerrar(primero.id, "guardado")
    with pytest.raises(ValueError):
        p.abrir("   ")
    with pytest.raises(ValueError):
        p.cerrar(segundo.id, "aprobado")


def test_el_pedido_se_guarda_o_se_descarta_y_solo_lo_cierra_la_persona(con_hub):
    c, _ = con_hub
    pedido = c.post("/api/reuniones/pedido", json={"motivo": "<b>para</b> el documento"}).json()
    assert c.get("/api/estado").json()["reuniones_pedido"]["motivo"] == "<b>para</b> el documento"
    assert "reuniones_pedido" not in mcp_servidor.para_claude(c.get("/api/estado").json())
    cerrar = f"/api/reuniones/pedido/{pedido['id']}/cerrar"
    assert c.post(cerrar, json={"como": "guardado"}).status_code == 403  # Claude no se lo cierra solo
    assert c.post(cerrar, json={"como": "guardado"}, headers=PERSONA).json()["estado"] == "guardado"
    assert c.get("/api/estado").json()["reuniones_pedido"] is None
    assert c.post(cerrar, json={"como": "descartado"}, headers=PERSONA).status_code == 409
    otro = c.post("/api/reuniones/pedido", json={"motivo": "otra vez"}).json()
    r = c.post(f"/api/reuniones/pedido/{otro['id']}/cerrar", json={"como": "descartado"}, headers=PERSONA)
    assert r.json()["estado"] == "descartado"
    assert c.post("/api/reuniones/pedido", json={"motivo": ""}).status_code == 400
    # Pedir no toca el control del Mac.
    assert c.get("/api/estado").json()["control"]["modo"] != "claude"


def test_pedir_reunion_espera_a_que_ella_guarde_y_devuelve_solo_lo_compartido(con_hub, monkeypatch):
    c, _ = con_hub
    mcp_contra(c, monkeypatch)
    llamar = mcp_servidor._llamar
    vista = []

    async def con_la_persona(metodo, ruta, cuerpo=None, timeout=60):
        # Cuando Claude mira si ya eligió, ella ya marcó una reunión y guardó.
        if ruta.startswith("/api/reuniones/pedido/") and not vista:
            vista.append(ruta)
            pid = ruta.rsplit("/", 1)[1]
            assert c.get("/api/estado").json()["reuniones_pedido"]["id"] == pid
            _compartir(c, ID, ["transcripcion", "resumen"])
            assert c.post(f"/api/reuniones/pedido/{pid}/cerrar", json={"como": "guardado"},
                          headers=PERSONA).status_code == 200
        return await llamar(metodo, ruta, cuerpo, timeout)

    monkeypatch.setattr(mcp_servidor, "_llamar", con_la_persona)
    r = asyncio.run(mcp_servidor.pedir_reunion("para ver la explicación del cierre"))
    assert r["estado"] == "guardado"
    assert r["compartidas"] == [{"id": ID, "titulo": "Revisión del cierre", "fecha": "2026-12-08T15:30:00",
                                 "duracion_s": 3600, "estado": "hecho", "partes": ["transcripcion", "resumen"]}]
    assert "leer_reunion" in r["siguiente"]
    assert "conciliación" not in json.dumps(r, ensure_ascii=False)  # qué y qué partes, nunca el contenido


def test_pedir_reunion_al_llegar_al_tope_dice_que_sigue_abierto(con_hub, monkeypatch):
    c, _ = con_hub
    mcp_contra(c, monkeypatch)
    monkeypatch.setattr(mcp_servidor, "ESPERA_MAX_S", 0.2)
    t0 = time.monotonic()
    r = asyncio.run(mcp_servidor.pedir_reunion("para el documento"))
    assert time.monotonic() - t0 < 5
    assert r["estado"] == "abierto" and r["siguiente"].startswith("Sigue abierto en la pantalla del puente")
    assert c.get("/api/estado").json()["reuniones_pedido"]["motivo"] == "para el documento"


def test_pedir_reunion_descartado_o_sustituido_lo_dice(con_hub, monkeypatch):
    c, _ = con_hub
    mcp_contra(c, monkeypatch)
    llamar = mcp_servidor._llamar
    que = {}

    async def con_la_persona(metodo, ruta, cuerpo=None, timeout=60):
        if ruta.startswith("/api/reuniones/pedido/") and que.get("hacer"):
            hacer, que["hacer"] = que["hacer"], None
            hacer(ruta.rsplit("/", 1)[1])
        return await llamar(metodo, ruta, cuerpo, timeout)

    monkeypatch.setattr(mcp_servidor, "_llamar", con_la_persona)
    que["hacer"] = lambda pid: c.post(f"/api/reuniones/pedido/{pid}/cerrar", json={"como": "descartado"},
                                      headers=PERSONA)
    r = asyncio.run(mcp_servidor.pedir_reunion("para el documento"))
    assert r["estado"] == "descartado" and "no insistas" in r["siguiente"]
    que["hacer"] = lambda pid: c.post("/api/reuniones/pedido", json={"motivo": "otro"})
    r = asyncio.run(mcp_servidor.pedir_reunion("para el documento"))
    assert r["estado"] == "sustituido"


# ── la espera común ─────────────────────────────────────────────────────────
def test_esperar_devuelve_lo_que_este_listo_y_none_en_el_tope_sin_pasar_de_la_espera_maxima(monkeypatch):
    vueltas = []

    async def a_la_segunda():
        vueltas.append(1)
        return "listo" if len(vueltas) == 2 else None

    assert asyncio.run(mcp_servidor._esperar(a_la_segunda)) == "listo" and len(vueltas) == 2

    async def nunca():
        return None

    monkeypatch.setattr(mcp_servidor, "ESPERA_MAX_S", 0.3)
    t0 = time.monotonic()
    assert asyncio.run(mcp_servidor._esperar(nunca, tope=3600)) is None  # el tope pedido no pasa de ESPERA_MAX_S
    assert time.monotonic() - t0 < 3
    t0 = time.monotonic()
    assert asyncio.run(mcp_servidor._esperar(nunca, tope=0)) is None and time.monotonic() - t0 < 0.5


# ── permisos ────────────────────────────────────────────────────────────────
def test_el_telefono_no_recibe_las_herramientas_de_reuniones():
    assert {"pedir_reunion", "leer_reunion"} <= mediciones.HERRAMIENTAS
    assert not {"pedir_reunion", "leer_reunion"} & set(pedidos.HERRAMIENTAS)
    o = pedidos.orden("mira Teams", "", "/x/ajustes.json", "s-1")
    permitidas = o[o.index("--allowedTools") + 1].split(",")
    negadas = o[o.index("--disallowedTools") + 1].split(",")
    for h in ("pedir_reunion", "leer_reunion"):
        assert f"mcp__puente-kvm__{h}" not in permitidas and f"mcp__puente-kvm__{h}" in negadas


def test_las_dos_herramientas_van_sin_preguntar_y_la_carpeta_sigue_negada():
    from puente_kvm import repertorio

    reglas = repertorio.reglas()
    for h in ("pedir_reunion", "leer_reunion"):
        assert f"mcp__puente-kvm__{h}" in reglas["allow"] and f"mcp__puente-kvm__{h}" not in reglas["ask"]
    assert "Read(~/.local/share/puente-kvm/reuniones/**)" in reglas["deny"]
    assert "Edit(~/.local/share/puente-kvm/reuniones/**)" in reglas["deny"]
