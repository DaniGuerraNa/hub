"""Vigilar Teams sin tocar el Mac (C-0512 del hub): qué cuenta como nuevo y qué no.

Con fotogramas del Mac simulado, que pinta el icono de Teams en el Dock con su
globo y el aviso de arriba a la derecha (`Simulador.poner_insignia`, `notificar`).
Y con ruido de compresión encima, porque el vídeo del JetKVM llega en H.264.
"""

from __future__ import annotations

import asyncio
import io
import random

from PIL import Image

from puente_kvm import config, vigilancia
from puente_kvm.simulador import FRANJA_AVISOS, ICONO_TEAMS, Simulador

from .ayuda import PERSONA, puente_simulado


def _ajustes(limpia: dict | None = None, **mas) -> dict:
    return {"vigilancia": {"activa": True, "insignia": list(ICONO_TEAMS), "franja": list(FRANJA_AVISOS),
                           "limpia": limpia or {}, "personas": [], "solo_personas": False, **mas}}


class Ruidoso:
    """El Mac simulado visto como llega del JetKVM: cada fotograma, recomprimido en
    JPEG a una calidad distinta (con más ruido que el H.264 del aparato)."""

    def __init__(self, sim: Simulador, calidad: int = 60):
        self.sim, self.calidad, self.azar = sim, calidad, random.Random(7)

    def estado(self):
        return self.sim.estado()

    async def foto(self):
        img = await self.sim.foto()
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=self.calidad - self.azar.randint(0, 15))
        return Image.open(io.BytesIO(buf.getvalue())).convert("RGB")


def _vueltas(vig, disp, ajustes, n: int, t0: float, ocupado: bool = False) -> tuple[list[dict], float]:
    salen = []
    for i in range(n):
        salen += asyncio.run(vigilancia.vuelta(vig, disp, ajustes, ocupado, ahora=t0 + i))
    return salen, t0 + n


def _calibrado(disp) -> tuple[vigilancia.Vigilante, dict]:
    sim = disp.sim if isinstance(disp, Ruidoso) else disp
    img = asyncio.run(sim.foto())
    ajustes = _ajustes()
    ajustes["vigilancia"]["limpia"] = vigilancia.calibrar(img, ajustes)
    return vigilancia.Vigilante(), ajustes


def test_el_globo_de_teams_avisa_una_vez_y_leerlo_no_avisa():
    sim = Simulador(lineas=["SELECT 1"])
    asyncio.run(sim.conectar())
    disp = Ruidoso(sim)
    vig, ajustes = _calibrado(disp)
    salen, t = _vueltas(vig, disp, ajustes, 5, 1000.0)
    assert salen == [], "sin nada nuevo no hay novedad"
    sim.poner_insignia(1)
    salen, t = _vueltas(vig, disp, ajustes, 5, t)
    assert [s["zona"] for s in salen] == ["insignia"]
    # Se queda: no repite, ni al volverse fondo. Que pase de 1 a 2 no se
    # distingue del ruido (medido: un 3 % del bloque): cada mensaje lo dice su aviso.
    sim.poner_insignia(2)
    salen, t = _vueltas(vig, disp, ajustes, 40, t)
    assert salen == []
    # Lo lee: el globo se va y vuelve a «así se ve sin nada nuevo».
    sim.poner_insignia(0)
    salen, t = _vueltas(vig, disp, ajustes, 40, t)
    assert salen == []
    # Y uno nuevo después vuelve a avisar.
    sim.poner_insignia(1)
    salen, t = _vueltas(vig, disp, ajustes, 4, t)
    assert [s["zona"] for s in salen] == ["insignia"]


def test_el_aviso_de_arriba_avisa_al_aparecer_y_no_al_irse():
    sim = Simulador(lineas=["SELECT 1"])
    asyncio.run(sim.conectar())
    disp = Ruidoso(sim)
    vig, ajustes = _calibrado(disp)
    _, t = _vueltas(vig, disp, ajustes, 3, 1000.0)
    sim.notificar("Ana Pérez", "¿Tienes un minuto?")
    salen, t = _vueltas(vig, disp, ajustes, 5, t)
    assert [s["zona"] for s in salen] == ["franja"]
    assert "quien" not in salen[0], "sin lista de personas no se dice de quién"
    # Otro que sustituye al primero también es nuevo.
    sim.notificar("Luis Gómez", "Te mandé el informe")
    salen, t = _vueltas(vig, disp, ajustes, 4, t)
    assert [s["zona"] for s in salen] == ["franja"]
    sim.quitar_notificacion()
    salen, t = _vueltas(vig, disp, ajustes, 6, t)
    assert salen == []
    # Uno que se queda (estilo «alerta») se vuelve fondo y no repite.
    sim.notificar("Luis", "Reunión en 15 min")
    salen, t = _vueltas(vig, disp, ajustes, 50, t)
    assert len(salen) == 1


def test_el_ruido_del_video_no_es_una_novedad():
    sim = Simulador(lineas=["SELECT 1"])
    asyncio.run(sim.conectar())
    disp = Ruidoso(sim, calidad=50)
    vig, ajustes = _calibrado(disp)
    salen, _ = _vueltas(vig, disp, ajustes, 60, 1000.0)
    assert salen == []


def test_mientras_alguien_usa_el_mac_nada_cuenta_como_nuevo():
    sim = Simulador(lineas=["SELECT 1"])
    asyncio.run(sim.conectar())
    vig, ajustes = _calibrado(sim)
    _, t = _vueltas(vig, sim, ajustes, 3, 1000.0)
    sim.notificar("Ana", "hola")
    salen, t = _vueltas(vig, sim, ajustes, 5, t, ocupado=True)
    assert salen == []
    # Al soltarlo, lo que quedó en pantalla es el fondo: no avisa tarde.
    salen, t = _vueltas(vig, sim, ajustes, 5, t)
    assert salen == []


def test_sin_imagen_dice_por_que_no_se_ve_el_mac():
    sim = Simulador(lineas=["SELECT 1"])
    vig, ajustes = vigilancia.Vigilante(), _ajustes()
    _vueltas(vig, sim, ajustes, 1, 1000.0)
    assert vig.vista == "sin_aparato"
    asyncio.run(sim.conectar())
    sim.dormido = True
    _vueltas(vig, sim, ajustes, 1, 1001.0)
    assert vig.vista == "reposo" and vig.vista_desde == 1001.0
    sim.dormido = False
    _vueltas(vig, sim, ajustes, 1, 1002.0)
    assert vig.vista == "ok"


def test_apagada_no_mira_nada():
    sim = Simulador(lineas=["SELECT 1"])
    asyncio.run(sim.conectar())
    vig = vigilancia.Vigilante()
    sim.poner_insignia(3)
    salen, _ = _vueltas(vig, sim, {"vigilancia": {"activa": False}}, 5, 1000.0)
    assert salen == [] and vig._pantalla is None


def test_con_solo_personas_el_globo_calla_y_el_aviso_dice_quien():
    sim = Simulador(lineas=["SELECT 1"])
    asyncio.run(sim.conectar())
    vig, ajustes = _calibrado(sim)
    ajustes["vigilancia"].update(solo_personas=True, personas=["Ana Pérez"])

    vistas = []

    async def lector(franja):
        vistas.append(franja.size)
        return "Ana Pérez" if sim.aviso and "Ana" in sim.aviso[0] else None
    vig.leer_quien = lector
    _, t = _vueltas(vig, sim, ajustes, 3, 1000.0)
    sim.poner_insignia(1)
    sim.notificar("Luis", "hola")
    salen, t = _vueltas(vig, sim, ajustes, 5, t)
    assert salen == [], "ni el globo ni el aviso de alguien que no está en la lista"
    sim.notificar("Ana Pérez", "¿subes?")
    salen, t = _vueltas(vig, sim, ajustes, 5, t)
    assert [(s["zona"], s.get("quien")) for s in salen] == [("franja", "Ana Pérez")]
    assert vistas and vistas[-1] == FRANJA_AVISOS[2:], "el lector recibe la franja entera, a su tamaño"


def test_la_api_de_novedades_no_lleva_huellas_ni_capturas(hogar_aparte):
    with puente_simulado() as (c, sim):
        # Sin la persona, no se cambia nada.
        assert c.post("/api/vigilancia", json={"activa": True}).status_code == 403
        r = c.post("/api/vigilancia", json={"activa": True, "insignia": list(ICONO_TEAMS),
                                            "franja": list(FRANJA_AVISOS)}, headers=PERSONA)
        assert r.status_code == 200, r.text
        r = c.post("/api/vigilancia", json={"limpia": True}, headers=PERSONA)
        assert r.status_code == 200 and r.json()["limpia"] == {"insignia": True, "franja": False}
        p = c.app.state.puente
        p.vigilante.zonas = {n: vigilancia.Zona() for n in vigilancia.ZONAS}
        ajustes = config.leer_ajustes()
        _, t = _vueltas(p.vigilante, sim, ajustes, 3, 5000.0)
        sim.poner_insignia(4)
        _vueltas(p.vigilante, sim, ajustes, 4, t)
        n = c.get("/api/novedades").json()
        assert set(n) == {"activa", "zonas", "limpia", "vista", "vista_desde", "ultima", "arranque",
                          "solo_personas", "personas", "novedades", "agenda"}
        assert n["ultima"] >= 1 and n["novedades"][-1]["zona"] == "insignia"
        assert set(n["novedades"][-1]) <= {"n", "t", "zona", "quien"}
        assert c.get(f"/api/novedades?desde={n['ultima']}").json()["novedades"] == []
        # Otra web no la lee.
        assert c.get("/api/novedades", headers={"Origin": "http://otra.web"}).status_code == 403
    # Sólo zonas y huellas en los ajustes: ninguna imagen en los datos del puente.
    imagenes = [f for f in hogar_aparte.rglob("*") if f.suffix.lower() in (".png", ".jpg", ".jpeg")]
    assert imagenes == []
    v = config.leer_ajustes()["vigilancia"]
    assert set(v["limpia"]) == {"insignia"}, "de la franja no se guarda nada: es lo que hay debajo de los avisos"
    assert len(v["limpia"]["insignia"]["datos"]) < 3000, "la huella del icono, no una captura"


def test_una_zona_mal_escrita_no_se_guarda():
    with puente_simulado() as (c, _):
        r = c.post("/api/vigilancia", json={"insignia": [1, 2, 3]}, headers=PERSONA)
        assert r.status_code == 400
        r = c.post("/api/vigilancia", json={"limpia": True}, headers=PERSONA)
        assert r.status_code == 400, "sin el icono marcado no hay nada que tomar"
