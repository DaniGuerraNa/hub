"""Lo de quien mantiene el hub no viaja, y sin ello el hub sigue igual (C-0510 c, decisión 477)."""

from __future__ import annotations

import importlib
import re
from pathlib import Path

import pytest

from hub import extensiones

RAIZ = Path(__file__).resolve().parents[1]


def test_sin_hub_especial_no_hay_extensiones_y_no_lanza(monkeypatch):
    """Es el producto: allí `hub.especial` no existe, y eso es lo normal."""
    real = importlib.import_module

    def sin_especial(nombre, *a, **k):
        if nombre == extensiones.PAQUETE:
            raise ModuleNotFoundError(f"No module named '{nombre}'", name=nombre)
        return real(nombre, *a, **k)
    monkeypatch.setattr(extensiones.importlib, "import_module", sin_especial)
    assert extensiones.cargar() == extensiones.VACIAS


@pytest.mark.parametrize("fallo", [RuntimeError("roto"), SyntaxError("mal escrito"),
                                   ModuleNotFoundError("falta otra cosa", name="otra")])
def test_un_hub_especial_roto_no_tumba_el_hub_y_se_dice(monkeypatch, capsys, fallo):
    real = importlib.import_module

    def roto(nombre, *a, **k):
        if nombre == extensiones.PAQUETE:
            raise fallo
        return real(nombre, *a, **k)
    monkeypatch.setattr(extensiones.importlib, "import_module", roto)
    assert extensiones.cargar() == extensiones.VACIAS
    assert "[extensiones]" in capsys.readouterr().err


def test_unas_extensiones_que_fallan_al_pedirlas_tampoco(monkeypatch, capsys):
    class Modulo:
        @staticmethod
        def extensiones():
            raise KeyError("x")
    monkeypatch.setattr(extensiones.importlib, "import_module", lambda n, *a, **k: Modulo)
    assert extensiones.cargar() == extensiones.VACIAS
    assert "falló" in capsys.readouterr().err


def test_lo_especial_no_viaja_y_nada_de_lo_que_viaja_lo_importa():
    publicacion = pytest.importorskip("hub.publicacion")
    publicados = publicacion.archivos_a_publicar(RAIZ)
    for carpeta in publicacion.ESPECIALES:
        assert carpeta in publicacion.EXCLUIDOS
        assert not [p for p in publicados if p.startswith(carpeta)], carpeta
    importa = re.compile(r"from\s+\.+especial\b|import\s+hub\.especial|from\s+hub\.especial|"
                         r"[\"']especial/[\w.-]+\.html")
    fuera = [p for p in publicados if p.endswith((".py", ".html", ".sh"))
             and p != "src/hub/extensiones.py" and importa.search((RAIZ / p).read_text(encoding="utf-8"))]
    assert not fuera, f"lo que viaja usa lo especial directamente: {fuera}"
