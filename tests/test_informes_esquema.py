"""Un informe de fallo no lleva datos de la persona, ni metiéndoselos a propósito (C-0510, decisión 475).

El test que importa es el primero: se meten el HOME, el usuario, el nombre del
equipo, ids del registro, repos y cada patrón de `publicacion.BLOQUEANTES` en
TODOS los campos del informe crudo, y no sale ninguno. Lo demás comprueba que
lo que sí interesa —la falla y por qué— llega entero.
"""

from __future__ import annotations

import getpass
import json
import re
import socket
from pathlib import Path

import pytest

from hub import informes_esquema as esquema

CAMPOS = ("clase", "id", "instalacion", "fecha", "de", "paso", "resultado", "causa", "esquivo",
          "excepcion", "version", "python", "shell", "systemd")


def _muestra_de(patron: str) -> str | None:
    """Un texto que casa con un patrón de BLOQUEANTES, sacado del propio patrón:
    escribirlos aquí los publicaría (este test viaja)."""
    muestra = re.sub(r"\(\?![^)]*\)", "", patron)
    muestra = muestra.replace(r"\b", "").replace("\\.", ".").replace("[0-9a-f]+", "abc123")
    muestra = muestra.replace("\\", "")
    return muestra if re.search(patron, muestra, re.IGNORECASE) else None


def _personales(tmp_path: Path) -> list[str]:
    datos = [str(Path.home()), str(tmp_path), "/home/persona-de-prueba/proyectos/cliente-secreto",
             "persona-de-prueba", "equipo-secreto-42", "mi-proyecto-del-registro", "cliente-secreto",
             "git@github.com:persona-de-prueba/cliente-secreto.git",
             "https://usuario:token123@github.com/persona/repo.git", "C:\\Users\\persona-de-prueba"]
    for real in (getpass.getuser(), socket.gethostname()):
        if real and len(real) >= 4:
            datos.append(real)
    try:
        from hub import publicacion
    except ImportError:   # en el producto no hay frontera que vigilar
        return datos
    muestras = [m for m in (_muestra_de(p) for p in publicacion.BLOQUEANTES) if m]
    assert len(muestras) >= len(publicacion.BLOQUEANTES) * 0.8, "se dejaron de poder sacar muestras"
    return datos + muestras


def test_no_sale_ningun_dato_personal_aunque_se_meta_en_todos_los_campos(tmp_path):
    personales = _personales(tmp_path)
    for dato in personales:
        sucio = {campo: dato for campo in CAMPOS}
        sucio["clase"] = "kit"   # una clase válida, o no hay informe
        sucio["error"] = {"plantilla": "orden", "orden": dato, "opciones": [dato, "--quiet"], "codigo": dato}
        sucio["sistema"] = {"familia": dato, "distro": dato, "distro_version": dato, "nucleo": dato}
        sucio["marcos"] = [
            {"archivo": dato, "funcion": dato, "linea": 3},
            {"archivo": str(esquema.SRC_HUB / "web.py"), "funcion": dato, "linea": 3},
            {"archivo": f"{dato}/src/hub/web.py", "funcion": "inicio", "linea": 3},
        ]
        sucio["mensaje"] = dato
        sucio["traza"] = dato
        for clase in esquema.CLASES:
            sucio["clase"] = clase
            for receptor in (False, True):
                texto = json.dumps(esquema.limpiar(sucio, kits=frozenset({"estudio"}), receptor=receptor),
                                   ensure_ascii=False)
                assert dato not in texto, (clase, receptor, dato, texto)
    try:
        from hub import publicacion
    except ImportError:
        return
    # Y ninguno casa con la lista de lo que no puede salir, mirado todo junto.
    for dato in personales:
        sucio = {campo: dato for campo in CAMPOS} | {"clase": "web"}
        assert not publicacion._BLOQUEANTE.search(json.dumps(esquema.limpiar(sucio)))


def test_un_kit_del_catalogo_propio_no_sale_por_su_nombre():
    """Los del catálogo propio pueden llamarse como un proyecto suyo."""
    informe = esquema.limpiar({"clase": "kit", "de": "kit-de-mi-cliente"}, kits=frozenset({"estudio"}))
    assert "de" not in informe
    assert esquema.limpiar({"clase": "kit", "de": "estudio"}, kits=frozenset({"estudio"}))["de"] == "estudio"


def test_lo_que_interesa_llega_entero(tmp_path):
    crudo = {
        "clase": "actualizar", "id": "a" * 32, "instalacion": "b" * 32, "fecha": "2026-11-28T10:00Z",
        "paso": "dependencias", "causa": "sin_red", "version": "0.18.9", "python": "3.12.3",
        "error": {"plantilla": "orden", "orden": "uv", "opciones": ["sync", "--quiet", "/home/x"], "codigo": 2},
        "sistema": {"familia": "wsl2", "distro": "ubuntu", "distro_version": "24.04", "nucleo": "6.18"},
        "shell": "zsh", "systemd": False,
    }
    informe = esquema.limpiar(crudo)
    assert informe["paso"] == "dependencias" and informe["causa"] == "sin_red"
    assert informe["error"] == {"plantilla": "orden", "orden": "uv", "opciones": ["sync", "--quiet"], "codigo": 2}
    assert informe["sistema"]["distro"] == "ubuntu" and informe["shell"] == "zsh"
    assert informe["systemd"] is False and informe["version"] == "0.18.9"
    assert "dependencias" in esquema.resumen(informe)


def test_de_una_excepcion_salen_su_clase_y_los_marcos_del_hub_y_nada_del_mensaje():
    import traceback

    with pytest.raises(ValueError) as fallo:
        esquema.limpiar({"clase": "/home/persona-de-prueba/no-existe"})
    marcos = [{"archivo": f.filename, "funcion": f.name, "linea": f.lineno}
              for f in traceback.extract_tb(fallo.value.__traceback__)]
    informe = esquema.limpiar({"clase": "web", "de": "pantalla", "excepcion": "ValueError",
                               "marcos": marcos, "mensaje": str(fallo.value)})
    assert informe["excepcion"] == "ValueError"
    assert informe["marcos"][-1]["archivo"] == "informes_esquema.py"
    assert informe["marcos"][-1]["funcion"] == "limpiar"
    assert len(informe["marcos"]) == 1, "el marco del test no es del hub"
    assert all(not m["archivo"].startswith("/") for m in informe["marcos"])
    assert "no-existe" not in json.dumps(informe) and "persona" not in json.dumps(informe)


def test_una_excepcion_que_no_existe_no_se_nombra():
    assert "excepcion" not in esquema.limpiar({"clase": "web", "excepcion": "hub.registry.NoExisteEsto"})
    assert esquema.limpiar({"clase": "web", "excepcion": "hub.registry.YamlInvalido"})["excepcion"] \
        == "hub.registry.YamlInvalido"
    assert "excepcion" not in esquema.limpiar({"clase": "web", "excepcion": "hub.especial.Algo"})


def test_la_huella_no_cambia_con_la_version_ni_con_las_lineas():
    uno = esquema.limpiar({"clase": "web", "excepcion": "KeyError", "version": "0.18.9",
                           "marcos": [{"archivo": "web.py", "funcion": "inicio", "linea": 10}]})
    otro = esquema.limpiar({"clase": "web", "excepcion": "KeyError", "version": "0.19.0",
                            "marcos": [{"archivo": "web.py", "funcion": "inicio", "linea": 99}]})
    assert uno["huella"] == otro["huella"]
    distinto = esquema.limpiar({"clase": "web", "excepcion": "ValueError", "version": "0.18.9"})
    assert distinto["huella"] != uno["huella"]


def test_sin_clase_no_hay_informe():
    with pytest.raises(ValueError):
        esquema.limpiar({"clase": "lo-que-sea"})


def test_las_carpetas_del_codigo_son_las_que_hay():
    hay = {p.parent.relative_to(esquema.SRC_HUB).as_posix() for p in esquema.SRC_HUB.rglob("*.py")
           if "especial" not in p.parts and p.parent != esquema.SRC_HUB}
    assert hay == set(esquema.CARPETAS)


def test_las_listas_cerradas_cubren_lo_que_se_prepara_y_los_servicios():
    from hub import componentes, salud
    assert set(componentes.ENCARGOS) <= set(esquema.PREPARABLES)
    assert set(salud.SERVICIOS) == set(esquema.SERVICIOS)


def test_limpiar_lo_limpio_lo_deja_igual():
    """El servidor vuelve a limpiar lo que le llega: lo que mandó un hub
    tiene que llegar tal cual."""
    informe = esquema.limpiar({"clase": "preparar", "de": "estudio", "resultado": "mal",
                               "causa": "puerto_ocupado", "esquivo": "otra_orden", "id": "c" * 32,
                               "marcos": [{"archivo": "web.py", "funcion": "inicio", "linea": 1}]})
    assert esquema.limpiar(dict(informe), receptor=True) == informe
