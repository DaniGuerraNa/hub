"""«De ciertas personas»: quién escribe en un aviso de Teams (C-0512 del hub, fase 3).

Lo que se protege: que sólo salga un nombre de la lista de la persona,
escrito como ella lo escribió, y nunca el texto leído; que el remitente se
busque donde va el remitente y no en el cuerpo del mensaje; que sin lector,
con uno colgado o con uno que contesta basura, la vigilancia siga sin saber
de quién; y que la imagen no toque el disco.

Las pruebas con el lector de verdad necesitan su entorno: `PUENTE_OCR_PYTHON`
apuntando a un Python con `rapidocr_onnxruntime` (si no, se saltan).
"""

from __future__ import annotations

import asyncio
import os
import stat
from pathlib import Path

import pytest

from puente_kvm import muestras, ocr, vigilancia
from puente_kvm.simulador import FRANJA_AVISOS, Simulador

from .ayuda import PERSONA, puente_simulado

# Lo que devolvió el lector con el aviso del Mac simulado (medido, C-0512).
LEIDO_ANA = ["Microsoft Teams", "Ana Perez", "Me pasas el informe?"]
LEIDO_LUIS = ["Microsoft Teams", "LuisGomez", "Ortega", "Reunionen15min"]


def test_contesta_el_nombre_como_lo_escribio_ella_aunque_el_ocr_pierda_tildes_y_espacios():
    assert ocr.quien_de(LEIDO_ANA, ["Ana Pérez"]) == "Ana Pérez"
    assert ocr.quien_de(LEIDO_LUIS, ["Luis Gómez"]) == "Luis Gómez"
    assert ocr.quien_de(["Microsoft Teams", "Maria José Nunez", "ok"], ["María José Núñez"]) == "María José Núñez"


def test_un_nombre_que_no_esta_en_su_lista_no_sale_nunca():
    assert ocr.quien_de(LEIDO_ANA, ["Luis Gómez", "Marta"]) is None
    assert ocr.quien_de(LEIDO_ANA, []) is None
    assert ocr.quien_de([], ["Ana Pérez"]) is None


def test_el_remitente_se_busca_en_su_linea_y_no_en_el_mensaje():
    # «Ana» en el cuerpo del mensaje no es quien escribe.
    assert ocr.quien_de(["Microsoft Teams", "Pedro Ruiz", "Ana dice que lo subas"], ["Ana"]) is None
    # Ni dentro de otra palabra.
    assert ocr.quien_de(["Microsoft Teams", "Mañana temprano"], ["Ana"]) is None
    # En un grupo, el remitente va delante de los dos puntos.
    assert ocr.quien_de(["Microsoft Teams", "Equipo Datos", "Ana Pérez: ¿subes?"], ["Ana Pérez"]) == "Ana Pérez"
    assert ocr.quien_de(["Equipo Datos", "Hola: Ana Pérez"], ["Ana Pérez"]) is None


def test_gana_el_nombre_mas_largo_de_la_lista():
    assert ocr.quien_de(LEIDO_ANA, ["Ana", "Ana Pérez"]) == "Ana Pérez"
    assert ocr.quien_de(["Microsoft Teams", "Ana Lopez"], ["Ana", "Ana Pérez"]) == "Ana"


def _falso(tmp_path: Path, cuerpo: str) -> str:
    p = tmp_path / "python-falso"
    p.write_text("#!/bin/sh\n" + cuerpo + "\n")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return str(p)


def _franja(sim):
    img = asyncio.run(sim.foto())
    x, y, w, h = FRANJA_AVISOS
    return img.crop((x, y, x + w, y + h))


def test_sin_lector_colgado_o_con_basura_no_sabe_de_quien(tmp_path, monkeypatch):
    sim = Simulador(lineas=muestras.procedimiento(10))
    sim.notificar("Ana Pérez", "hola")
    recorte = _franja(sim)
    monkeypatch.delenv("PUENTE_OCR_PYTHON", raising=False)
    monkeypatch.setenv("PUENTE_OCR_DIR", str(tmp_path / "nada"))
    assert ocr.python() is None and asyncio.run(ocr.leer(recorte)) is None
    monkeypatch.setenv("PUENTE_OCR_PYTHON", _falso(tmp_path, "cat >/dev/null; echo 'no es json'"))
    assert asyncio.run(ocr.leer(recorte)) is None
    monkeypatch.setenv("PUENTE_OCR_PYTHON", _falso(tmp_path, "sleep 5"))
    monkeypatch.setattr(ocr, "ESPERA_S", 0.3)
    assert asyncio.run(ocr.leer(recorte)) is None
    monkeypatch.setenv("PUENTE_OCR_PYTHON", _falso(tmp_path, "cat >/dev/null; exit 3"))
    assert asyncio.run(ocr.leer(recorte)) is None


def test_la_imagen_va_por_la_entrada_y_no_por_disco(tmp_path, monkeypatch):
    llego = tmp_path / "bytes"
    monkeypatch.setenv("PUENTE_OCR_PYTHON", _falso(
        tmp_path, f"wc -c > {llego}; echo '{{\"textos\": [\"Microsoft Teams\", \"Ana Perez\"]}}'"))
    sim = Simulador(lineas=muestras.procedimiento(10))
    sim.notificar("Ana Pérez", "hola")
    leer = ocr.lector_de_personas(lambda: {"vigilancia": {"personas": ["Ana Pérez"]}})
    assert asyncio.run(leer(_franja(sim))) == "Ana Pérez"
    assert int(llego.read_text().strip()) > 1000, "el PNG llegó por la entrada estándar"
    # Sin personas en la lista, ni se lanza el lector.
    llego.unlink()
    assert asyncio.run(ocr.lector_de_personas(lambda: {"vigilancia": {"personas": []}})(_franja(sim))) is None
    assert not llego.exists()


REAL = os.environ.get("PUENTE_OCR_PYTHON_REAL") or os.environ.get("PUENTE_OCR_PYTHON")
con_lector = pytest.mark.skipif(not REAL or not Path(REAL).exists(),
                                reason="sin el entorno del lector (PUENTE_OCR_PYTHON)")


@con_lector
def test_con_el_lector_de_verdad_solo_avisa_de_las_personas_de_su_lista(monkeypatch):
    """La vigilancia entera con el OCR real sobre el Mac simulado: con «sólo de
    estas personas», un aviso de alguien que no está no sale, y el de alguien
    que está sale con su nombre tal como ella lo escribió."""
    monkeypatch.setenv("PUENTE_OCR_PYTHON", REAL)
    with puente_simulado(lineas=20) as (c, sim):
        p = c.app.state.puente
        p.vigilante.leer_quien = ocr.lector_de_personas(lambda: p.ajustes)
        assert c.post("/api/vigilancia", headers=PERSONA, json={
            "insignia": list(vigilancia_zona("insignia")), "franja": list(FRANJA_AVISOS),
            "personas": ["Ana Pérez"], "solo_personas": True, "activa": True}).status_code == 200
        assert c.post("/api/vigilancia", headers=PERSONA, json={"limpia": True}).status_code == 200

        def vueltas(n=4):
            salen = []
            for i in range(n):
                salen += asyncio.run(vigilancia.vuelta(p.vigilante, p.dispositivo, p.ajustes, False,
                                                       ahora=1000.0 + len(p.vigilante.novedades) * 100 + i))
            return salen

        vueltas()
        sim.notificar("Luis Gómez", "¿Tienes un minuto?")
        assert vueltas() == []
        sim.quitar_notificacion()
        vueltas()
        sim.notificar("Ana Pérez", "Te mandé el informe")
        salen = vueltas()
        assert [(s["zona"], s.get("quien")) for s in salen] == [("franja", "Ana Pérez")]
        # Al hub sólo le llega eso: ni el mensaje ni lo leído.
        assert "informe" not in str(c.get("/api/novedades").json())


def vigilancia_zona(nombre):
    from puente_kvm.simulador import ICONO_TEAMS
    return ICONO_TEAMS if nombre == "insignia" else FRANJA_AVISOS
