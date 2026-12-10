"""Los informes de fallos se apuntan solos donde debe: cada punto de disparo, con su prueba (C-0510 b, decisión 475).

«De nada sirve el mecanismo si no se acciona cuando debe»: aquí se provoca de
verdad cada fallo —`actualizar.sh` e `instalar.sh` corridos en un clon y un
`HUB_HOME` temporales, el `trap` de una migración, un encargo de «Preparar
con Claude» que se cierra mal o no se cierra, un 500, un servicio parado y un
kit que no se puede traer— y se mira que quede su informe, sin rutas.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from hub import config, informes
from hub import agentes
from hub import informes_esquema as esquema
from test_version import BASH, RAIZ, _correr, _git, _venv_compartido, clon_desechable  # noqa: F401


def _pendientes(casa: Path) -> list[dict]:
    return [json.loads(p.read_text()) for p in (casa / "informes" / "pendientes").glob("*.json")]


def _sin_rutas(informe: dict, *prohibidos: Path) -> None:
    texto = json.dumps(informe)
    for p in (*prohibidos, Path.home()):
        assert str(p) not in texto, texto


# ── la puerta ────────────────────────────────────────────────────────────────

def test_apuntar_deja_el_informe_en_pendientes_y_no_lo_repite_en_seis_horas():
    primero = informes.apuntar("web", de="pantalla", ahora=1000.0)
    assert primero and primero["clase"] == "web"
    assert (config.HUB_HOME / "informes" / "pendientes" / f"{primero['id']}.json").is_file()
    assert informes.apuntar("web", de="pantalla", ahora=1000.0 + 3600) is None
    assert informes.apuntar("web", de="pantalla", ahora=1000.0 + informes.REPETIDO_SEGUNDOS + 1)
    assert len(informes.pendientes()) == 2


def test_lo_que_se_guarda_es_exactamente_lo_que_se_enseña():
    informe = informes.apuntar("servicio", de="hub-canal", paso="parado", causa="servicio_parado")
    pendiente = informes.pendientes()[0]
    assert pendiente["texto"] == informes.como_texto(informe)
    assert (config.HUB_HOME / "informes" / "pendientes" / f"{informe['id']}.json").read_text() == pendiente["texto"]


def test_apuntar_nunca_lanza_aunque_no_se_pueda_escribir(monkeypatch, tmp_path):
    ocupado = tmp_path / "no-es-carpeta"
    ocupado.write_text("")
    monkeypatch.setattr(config, "HUB_HOME", ocupado)
    assert informes.apuntar("web") is None


def test_de_una_orden_sale_su_nombre_y_sus_opciones_y_nada_de_sus_argumentos():
    hecho = informes.error_de_orden('cd "/home/alguien/hub" && uv sync --quiet', 1)
    assert hecho == {"plantilla": "orden", "orden": "uv", "opciones": ["sync", "--quiet"], "codigo": 1}
    assert informes.error_de_orden('bash "/x/scripts/doctor.sh"')["orden"] == "doctor.sh"
    assert informes.error_de_orden("HUB_HOME=/x uv run --quiet python -m hub.copia_base antes")["orden"] \
        == "hub.copia_base"
    assert informes.error_de_orden("mi-programa-secreto --cliente x") is None


# ── el trap de actualizar.sh y de sus migraciones ────────────────────────────

def test_una_migracion_que_falla_deja_su_informe(clon_desechable):
    from hub import version
    destino, casa, entorno = clon_desechable
    (destino / "scripts" / "migraciones" / f"{version.del_codigo()}.sh").write_text("exit 3\n")
    _git("add", "-A", cwd=destino)
    _git("commit", "-q", "-m", "paso roto", cwd=destino)

    r = _correr(destino / "scripts" / "actualizar.sh", entorno, "--sin-bajar", cwd=destino)

    assert r.returncode != 0
    assert "Apuntado un informe de esto" in r.stderr
    [informe] = _pendientes(casa)
    assert informe["clase"] == "migracion" and informe["de"] == version.del_codigo()
    _sin_rutas(informe, destino, casa)


def test_cambios_sin_guardar_dejan_un_informe_con_su_causa(clon_desechable):
    destino, casa, entorno = clon_desechable
    (destino / "README.md").write_text("tocado\n")

    r = _correr(destino / "scripts" / "actualizar.sh", entorno, "--sin-bajar", cwd=destino)

    assert r.returncode != 0
    [informe] = _pendientes(casa)
    assert (informe["clase"], informe["paso"], informe["causa"]) == ("actualizar", "clon", "cambios_locales")


def test_el_asistente_que_no_se_pone_al_dia_no_frena_la_actualizacion(clon_desechable, tmp_path):
    """C-0509: el asistente es opcional; su fallo se dice y se apunta, y la
    versión se instala igual."""
    destino, casa, entorno = clon_desechable
    (destino / "scripts" / "sembrar-asistente.sh").write_text("#!/usr/bin/env bash\nexit 4\n")
    _git("add", "-A", cwd=destino)
    _git("commit", "-q", "-m", "asistente roto", cwd=destino)
    asiento = tmp_path / "asistente"
    asiento.mkdir()
    (casa / "projects.yml").write_text(
        f"proyectos:\n  - id: asistente\n    nombre: Asistente\n    tipo: asistente\n"
        f"    asiento: {asiento}\n")

    r = _correr(destino / "scripts" / "actualizar.sh", entorno, "--sin-bajar", cwd=destino)

    assert r.returncode == 0, r.stdout + r.stderr
    assert "el asistente no se pudo poner al día" in r.stdout + r.stderr
    assert json.loads((casa / "version.json").read_text())["version"]
    [informe] = _pendientes(casa)
    assert (informe["paso"], informe["error"]["orden"], informe["error"]["codigo"]) == \
        ("asistente", "sembrar-asistente.sh", 4)


def test_una_actualizacion_que_sale_bien_no_apunta_nada(clon_desechable):
    destino, casa, entorno = clon_desechable
    r = _correr(destino / "scripts" / "actualizar.sh", entorno, "--sin-bajar", cwd=destino)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not list((casa / "informes" / "pendientes").glob("*.json"))


# ── el instalador ────────────────────────────────────────────────────────────

def test_el_instalador_que_falla_deja_su_informe_aunque_aun_no_haya_entorno(tmp_path):
    destino = tmp_path / "hub"
    shutil.copytree(RAIZ / "scripts", destino / "scripts")
    shutil.copytree(RAIZ / "src", destino / "src", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(RAIZ / "pyproject.toml", destino / "pyproject.toml")
    (destino / "scripts" / "doctor.sh").write_text("#!/usr/bin/env bash\necho falta algo\nexit 1\n")
    casa = tmp_path / "casa"

    r = subprocess.run([BASH, str(destino / "scripts" / "instalar.sh"), "--sin-servicios"],
                       capture_output=True, text=True, timeout=120,
                       env={**os.environ, "HUB_HOME": str(casa), "XDG_CONFIG_HOME": str(tmp_path / "cfg")})

    assert r.returncode != 0
    assert "Apuntado un informe de este fallo" in r.stderr
    [informe] = _pendientes(casa)
    assert (informe["clase"], informe["paso"], informe["causa"]) == ("instalar", "entorno", "falta_programa")
    assert not (destino / ".venv").exists(), "lo apuntó con el python3 del sistema"
    _sin_rutas(informe, destino, casa)


# ── «Preparar con Claude» ────────────────────────────────────────────────────

@pytest.fixture
def ventanas(monkeypatch):
    from hub import slots, tmux
    abiertas = []
    monkeypatch.setattr(slots, "abrir_en", lambda ruta, nombre, sesion, texto: abiertas.append(agentes.linea_completa(texto)) or "%9")
    monkeypatch.setattr(tmux, "listar_paneles", lambda: [{"pane_id": "%9", "window_idx": 4}])
    return abiertas


def _id_de_cierre(texto: str) -> str:
    import re
    return re.search(r"informe\.sh'? cerrar ([0-9a-f]{32})", texto).group(1)


def test_cada_encargo_lleva_su_cierre_y_cerrarlo_mal_deja_un_informe(ventanas):
    from hub import componentes
    componentes.preparar("actualizacion")
    id_ = _id_de_cierre(ventanas[0])
    assert "--resultado bien|mal|a_medias" in ventanas[0]

    r = subprocess.run([BASH, str(RAIZ / "scripts" / "informe.sh"), "cerrar", id_, "--resultado", "mal",
                        "--causa", "sin_red", "--esquivo", "reintento"],
                       capture_output=True, text=True, timeout=60, env={**os.environ})

    assert r.returncode == 0, r.stderr
    [informe] = informes.pendientes()
    assert informe["informe"]["de"] == "actualizacion"
    assert (informe["informe"]["resultado"], informe["informe"]["causa"]) == ("mal", "sin_red")


def test_un_encargo_que_sale_bien_sin_rodear_nada_no_apunta_y_uno_que_rodea_si(ventanas):
    from hub import componentes
    componentes.preparar("actualizacion")
    componentes.preparar("actualizacion")
    uno, otro = (_id_de_cierre(t) for t in ventanas)
    assert informes.cerrar_preparacion(uno, "bien", esquivo="ninguno") is None
    rodeado = informes.cerrar_preparacion(otro, "bien", causa="puerto_ocupado", esquivo="otra_orden")
    assert rodeado and rodeado["esquivo"] == "otra_orden"
    with pytest.raises(ValueError):
        informes.cerrar_preparacion(uno, "bien")   # ya se cerró


def test_cerrar_con_valores_fuera_de_la_lista_no_cierra_y_dice_cuales_valen(ventanas):
    from hub import componentes
    componentes.preparar("actualizacion")
    id_ = _id_de_cierre(ventanas[0])
    r = subprocess.run([BASH, str(RAIZ / "scripts" / "informe.sh"), "cerrar", id_, "--resultado", "mal",
                        "--causa", "el disco de /home/alguien"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "sin_red" in r.stderr
    assert informes.cerrar_preparacion(id_, "mal", causa="disco_lleno")


def test_un_encargo_que_no_se_cierra_en_dos_horas_cuenta(ventanas):
    from hub import componentes
    componentes.preparar("actualizacion")
    assert informes.revisar_preparaciones(time.time() + 60) == 0
    assert informes.revisar_preparaciones(time.time() + informes.PLAZO_CIERRE + 1) == 1
    [informe] = informes.pendientes()
    assert informe["informe"]["resultado"] == "sin_cierre"


def test_si_la_ventana_no_se_abre_no_queda_un_encargo_que_esperar(monkeypatch):
    from hub import componentes, slots, tmux

    def falla(*a):
        raise tmux.TmuxNoDisponible("sin tmux")
    monkeypatch.setattr(slots, "abrir_en", falla)
    with pytest.raises(tmux.TmuxNoDisponible):
        componentes.preparar("actualizacion")
    assert informes.revisar_preparaciones(time.time() + informes.PLAZO_CIERRE + 1) == 0


# ── el 500 ───────────────────────────────────────────────────────────────────

def test_un_500_tiene_su_pagina_y_deja_su_informe_sin_el_mensaje(monkeypatch):
    from fastapi.testclient import TestClient
    from hub import api, web

    def revienta(con):
        raise RuntimeError("no se pudo leer /home/alguien/secreto")
    monkeypatch.setattr(api, "guia", revienta)
    cliente = TestClient(web.app, raise_server_exceptions=False)

    r = cliente.get("/guia", headers={"accept": "text/html"})

    assert r.status_code == 500
    assert "Algo falló" in r.text and "/guia#informes-fallos" in r.text
    [p] = informes.pendientes()
    assert p["informe"]["excepcion"] == "RuntimeError"
    assert {"archivo": "web.py", "funcion": "guia_vista"} in [
        {"archivo": m["archivo"], "funcion": m["funcion"]} for m in p["informe"]["marcos"]]
    assert "secreto" not in p["texto"]

    r = cliente.get("/api/guia")
    assert r.status_code == 500 and r.json()["ok"] is False


# ── salud: un servicio caído ─────────────────────────────────────────────────

def test_un_servicio_parado_se_apunta_una_vez_y_se_ofrece_un_boton(monkeypatch):
    from hub import salud
    monkeypatch.setattr(salud, "hay_systemd_de_usuario", lambda: True)
    monkeypatch.setattr(salud, "_estado", lambda n: {"activo": "inactive" if n == "hub-snapshotter" else "active",
                                                     "habilitado": True})
    revisiones = salud.servicios()
    salud.servicios()
    parado = next(r for r in revisiones if r["nombre"] == "hub-snapshotter")
    assert parado["estado"] == "mal" and parado["boton"]["accion"] == "/salud/levantar"
    assert not next(r for r in revisiones if r["nombre"] == "hub-web")["boton"]
    [p] = informes.pendientes()
    assert (p["informe"]["de"], p["informe"]["paso"]) == ("hub-snapshotter", "parado")


def test_levantar_un_servicio_que_no_arranca_lo_apunta(monkeypatch):
    from hub import salud
    monkeypatch.setattr(salud, "hay_systemd_de_usuario", lambda: True)
    monkeypatch.setattr(salud, "_estado", lambda n: {"activo": "inactive", "habilitado": True})
    monkeypatch.setattr(salud, "_orden", lambda *a, **k: (1, "Failed to start"))
    estado, texto = salud.levantar("hub-canal")
    assert estado == "no" and "no arrancó" in texto
    [p] = informes.pendientes()
    assert (p["informe"]["de"], p["informe"]["paso"]) == ("hub-canal", "no_arranca")
    with pytest.raises(ValueError):
        salud.levantar("hub-web")


def test_levantar_no_enciende_un_opcional_que_nunca_se_encendio(monkeypatch):
    from hub import salud
    monkeypatch.setattr(salud, "hay_systemd_de_usuario", lambda: True)
    monkeypatch.setattr(salud, "_estado", lambda n: {"activo": "inactive", "habilitado": False})
    monkeypatch.setattr(salud, "_orden", lambda *a, **k: pytest.fail("no debía accionar nada"))
    with pytest.raises(ValueError):
        salud.levantar("hub-encargos")


def test_el_boton_de_maquina_arranca_el_servicio(monkeypatch):
    from fastapi.testclient import TestClient
    from hub import salud, web
    pedidos = []
    monkeypatch.setattr(salud, "levantar", lambda n: pedidos.append(n) or ("encendido", "En marcha."))
    r = TestClient(web.app).post("/salud/levantar", data={"nombre": "hub-canal"},
                                 headers={"origin": "http://127.0.0.1:8787"}, follow_redirects=False)
    assert r.status_code == 303 and "/maquina" in r.headers["location"]
    assert pedidos == ["hub-canal"]


# ── kits.instalar ────────────────────────────────────────────────────────────

def test_un_kit_que_no_se_puede_traer_deja_su_informe_y_sin_su_origen(tmp_path):
    from hub import kits
    origen = tmp_path / "repo-de-alguien-que-no-existe"
    with pytest.raises(kits.KitInvalido):
        kits.instalar("estudio", "9.9", str(origen))
    [p] = informes.pendientes()
    assert (p["informe"]["clase"], p["informe"]["paso"]) == ("kit", "clonar")
    assert p["informe"]["de"] == "estudio", "es del catálogo público"
    assert str(origen) not in p["texto"]
    with pytest.raises(kits.KitInvalido):
        kits.instalar("kit-de-alguien", "1.0", str(origen))
    assert all("kit-de-alguien" not in q["texto"] for q in informes.pendientes())


def test_la_causa_de_git_sale_de_la_lista_cerrada():
    from hub import kits
    assert kits.causa_de_git("fatal: unable to access: Could not resolve host: github.com") == "sin_red"
    assert kits.causa_de_git("warning: Remote branch v9.9 not found in upstream origin") == "version_no_publicada"
    assert kits.causa_de_git("algo raro") is None
    assert all(c in esquema.CAUSAS for c in ("sin_red", "version_no_publicada", "sin_acceso_repo", "disco_lleno"))


# ── el estudio (C-0548, 495) ─────────────────────────────────────────────────
#
# El estudio vive en otro repo y apunta los suyos con la orden del hub, sin
# texto: la clase `estudio`, su versión como `de` y un paso de su lista.

def _orden_apuntar(casa: Path, *argumentos: str) -> subprocess.CompletedProcess:
    import sys
    return subprocess.run([sys.executable, "-m", "hub.informes", "apuntar", *argumentos],
                          capture_output=True, text=True, timeout=60, cwd=RAIZ,
                          env={**os.environ, "HUB_HOME": str(casa)})


def test_la_orden_del_estudio_deja_un_pendiente_limpio(tmp_path):
    casa = tmp_path / "casa"
    r = _orden_apuntar(casa, "--clase", "estudio", "--de", "0.18", "--paso", "arrancar",
                       "--causa", "falta_programa")
    assert r.returncode == 0 and r.stdout.startswith("apuntado"), r.stderr
    [informe] = _pendientes(casa)
    assert (informe["clase"], informe["de"], informe["paso"], informe["causa"]) == \
        ("estudio", "0.18", "arrancar", "falta_programa")
    assert esquema.limpiar(dict(informe)) == informe
    assert esquema.limpiar(dict(informe), receptor=True) == informe
    assert esquema.resumen(informe).startswith("En el estudio · 0.18 · paso «arrancar»")
    _sin_rutas(informe, tmp_path, RAIZ)


def test_la_orden_lleva_un_plazo_y_una_excepcion_que_existe_y_nada_mas(tmp_path):
    casa = tmp_path / "casa"
    r = _orden_apuntar(casa, "--clase", "estudio", "--de", "0.18", "--paso", "turno",
                       "--segundos", "30", "--excepcion", "FileNotFoundError")
    assert r.returncode == 0, r.stderr
    [informe] = _pendientes(casa)
    assert informe["error"] == {"plantilla": "plazo", "segundos": 30}
    assert informe["excepcion"] == "FileNotFoundError"
    otra = tmp_path / "otra"
    _orden_apuntar(otra, "--clase", "estudio", "--de", "/home/alguien/estudio", "--paso", "inventado",
                   "--excepcion", "estudio.ErrorPropio")
    [sucio] = _pendientes(otra)
    assert not {"de", "paso", "excepcion"} & set(sucio), sucio
