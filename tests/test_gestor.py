"""El gestor de archivos (C-0526, decisión 489): lo que hace encendido y, sobre todo,
lo que no hace nunca.

Sobre un árbol de verdad en el disco: lo que se prueba es qué queda escrito y
qué no, y eso un doble no lo dice. La garantía de siempre —apagado, `/archivos`
no enseña contenido— sigue en `test_archivos.py`; aquí, lo que cambia al
encenderlo y las paredes que no se mueven.
"""

from __future__ import annotations

import json
import os
import stat

import pytest
from fastapi.testclient import TestClient

from hub import acceso, api, config, db, gestor, opcionales, web

SECRETO = "contraseña-que-no-debe-salir-jamas"
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360f8cf000000030101001899f05e"
    "0000000049454e44ae426082")


@pytest.fixture
def arbol(tmp_path):
    raiz = tmp_path / "proyectos"
    (raiz / "app/.git").mkdir(parents=True)
    (raiz / "app/.git/config").write_text(SECRETO)
    (raiz / "app/src").mkdir()
    (raiz / "app/src/main.py").write_text("print('hola')\n")
    (raiz / "app/.env").write_text(SECRETO)
    (raiz / "app/secrets").mkdir()
    (raiz / "app/secrets/token.txt").write_text(SECRETO)
    (raiz / "app/foto.png").write_bytes(PNG)
    (raiz / "app/pagina.html").write_text("<script>alert(1)</script>")
    (raiz / "app/dibujo.svg").write_text("<svg onload='alert(1)'/>")
    (raiz / "app/datos.bin").write_bytes(b"\x00\x01\x02")
    (raiz / "vedado/notas.txt").parent.mkdir(parents=True)
    (raiz / "vedado/notas.txt").write_text(SECRETO)
    (tmp_path / "fuera").mkdir()
    (tmp_path / "fuera/claves.txt").write_text(SECRETO)
    return tmp_path


@pytest.fixture
def con(arbol, tmp_path):
    con = db.conectar(tmp_path / "hub.db")
    db.inicializar(con)
    raiz = arbol / "proyectos"
    con.execute("INSERT INTO proyecto (id, nombre, asiento, estado_ref, guardrail) VALUES ('demo','Demo',?,'E.md','ask')",
                (str(raiz / "app"),))
    con.execute("INSERT INTO proyecto (id, nombre, asiento, estado_ref, guardrail) VALUES ('cerrado','Cerrado',?,'E.md','never')",
                (str(raiz / "vedado"),))
    for pid, ruta in (("demo", raiz / "app"), ("cerrado", raiz / "vedado")):
        con.execute("INSERT INTO proyecto_ruta (proyecto_id, ruta, tipo) VALUES (?,?,'asiento')", (pid, str(ruta)))
    con.commit()
    yield con
    con.close()


@pytest.fixture
def encendido():
    opcionales.poner_experimental(gestor.CLAVE, True)


def _app(arbol):
    return arbol / "proyectos" / "app"


def _registro() -> list[dict]:
    f = config.HUB_HOME / "gestor" / "registro.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


# ───────────────────────────── el interruptor ─────────────────────────────


def test_viene_apagado_y_apagado_no_abre_ni_escribe_nada(con, arbol):
    assert not gestor.encendido()
    with pytest.raises(gestor.Apagado):
        gestor.abrir(con, str(_app(arbol) / "src/main.py"), de_casa=True)
    with pytest.raises(gestor.Apagado):
        gestor.subir(con, str(_app(arbol)), "x.txt", b"x", de_casa=True, aparato="pc")
    assert not (_app(arbol) / "x.txt").exists()


def test_desde_fuera_hace_falta_la_terminal_remota_tambien_para_leer(con, arbol, encendido, monkeypatch):
    monkeypatch.setattr(acceso, "terminal_remota", lambda: False)
    with pytest.raises(gestor.Apagado):
        gestor.abrir(con, str(_app(arbol) / "src/main.py"), de_casa=False)
    monkeypatch.setattr(acceso, "terminal_remota", lambda: True)
    assert gestor.abrir(con, str(_app(arbol) / "src/main.py"), de_casa=False)["texto"] == "print('hola')\n"


def test_el_permiso_experimental_es_una_lista_cerrada_aparte_de_las_herramientas():
    with pytest.raises(ValueError):
        opcionales.poner_experimental("borrar-todo", True)
    opcionales.poner("estudio", True)
    opcionales.poner_experimental(gestor.CLAVE, True)
    assert opcionales.encendida("estudio") and opcionales.experimental(gestor.CLAVE)
    # No es una herramienta: no sale en los menús ni se puede encender como tal.
    assert gestor.CLAVE not in opcionales.encendidas()
    opcionales.poner_experimental(gestor.CLAVE, False)
    assert opcionales.encendida("estudio") and not opcionales.experimental(gestor.CLAVE)


# ──────────────────────────────── las paredes ────────────────────────────────


@pytest.mark.parametrize("relativa", [
    "../fuera/claves.txt",                  # fuera del confín
    "proyectos/app/.env",                   # una llave por nombre
    "proyectos/app/secrets/token.txt",      # una carpeta de llaves
    "proyectos/app/.git/config",            # el interior de .git
    "proyectos/vedado/notas.txt",           # un proyecto `never` (regla dura 7)
])
def test_lo_que_no_se_abre_ni_encendido(con, arbol, encendido, relativa):
    ruta = str(arbol / relativa) if not relativa.startswith("..") else str(_app(arbol) / ".." / ".." / relativa[3:])
    with pytest.raises(gestor.NoPermitido):
        gestor.abrir(con, ruta, de_casa=True)


def test_un_enlace_que_apunta_fuera_no_saca_del_confin(con, arbol, encendido):
    (_app(arbol) / "atajo").symlink_to(arbol / "fuera")
    with pytest.raises(gestor.NoPermitido):
        gestor.abrir(con, str(_app(arbol) / "atajo/claves.txt"), de_casa=True)
    with pytest.raises(gestor.NoPermitido):
        gestor.subir(con, str(_app(arbol) / "atajo"), "x.txt", b"x", de_casa=True, aparato="pc")
    assert not (arbol / "fuera/x.txt").exists()


def test_los_datos_del_hub_no_se_tocan_aunque_caigan_dentro_de_una_raiz(con, arbol, encendido, monkeypatch):
    casa = _app(arbol) / "datos-hub"
    casa.mkdir()
    (casa / "hub.db").write_text("x")
    monkeypatch.setattr(config, "HUB_HOME", casa)
    opcionales.poner_experimental(gestor.CLAVE, True)
    with pytest.raises(gestor.NoPermitido):
        gestor.abrir(con, str(casa / "hub.db"), de_casa=True)


def test_en_un_proyecto_never_no_se_escribe_ni_se_ofrece(con, arbol, encendido):
    vedado = arbol / "proyectos/vedado"
    with pytest.raises(gestor.NoPermitido):
        gestor.subir(con, str(vedado), "x.txt", b"x", de_casa=True, aparato="pc")
    assert not (vedado / "x.txt").exists()
    assert api.explorar(con, str(vedado), gestor=True)["gestor"] is False
    assert api.explorar(con, str(_app(arbol)), gestor=True)["gestor"] is True


def test_resolver_en_confin_dice_el_proyecto_y_su_guardrail(con, arbol):
    destino, proyecto, guardrail = api.resolver_en_confin(con, str(_app(arbol) / "src"), respetar_never=True)
    assert (destino, proyecto, guardrail) == (_app(arbol) / "src", "demo", "ask")
    with pytest.raises(api.ProyectoNever):
        api.resolver_en_confin(con, str(arbol / "proyectos/vedado"), respetar_never=True)


# ─────────────────────────────────── abrir ───────────────────────────────────


def test_abrir_distingue_texto_imagen_y_lo_demas(con, arbol, encendido):
    texto = gestor.abrir(con, str(_app(arbol) / "src/main.py"), de_casa=True)
    assert texto["tipo"] == "texto" and texto["huella"] == gestor.huella((_app(arbol) / "src/main.py").read_bytes())
    assert gestor.abrir(con, str(_app(arbol) / "foto.png"), de_casa=True)["tipo"] == "imagen"
    assert gestor.abrir(con, str(_app(arbol) / "datos.bin"), de_casa=True)["tipo"] == "otro"


@pytest.mark.parametrize("nombre", ["pagina.html", "dibujo.svg", "datos.bin"])
def test_html_y_svg_nunca_se_sirven_en_linea(con, arbol, encendido, nombre):
    _, tipo, cabeceras = gestor.servir(con, str(_app(arbol) / nombre), de_casa=True)
    assert tipo == "application/octet-stream"
    assert cabeceras["X-Content-Type-Options"] == "nosniff"


def test_una_imagen_raster_va_en_linea_encerrada(con, arbol, encendido):
    _, tipo, cabeceras = gestor.servir(con, str(_app(arbol) / "foto.png"), de_casa=True)
    assert tipo == "image/png" and cabeceras["Content-Security-Policy"] == "sandbox"


# ────────────────────────────────── guardar ──────────────────────────────────


def test_guardar_escribe_conserva_el_modo_y_lo_apunta_sin_contenido(con, arbol, encendido):
    guion = _app(arbol) / "src/main.py"
    guion.chmod(0o755)
    abierto = gestor.abrir(con, str(guion), de_casa=True)
    nueva = gestor.guardar_texto(con, str(guion), "print('adiós')\r\n", abierto["huella"], de_casa=True, aparato="esta PC")
    # El navegador manda `\r\n`; el archivo era de `\n` y lo sigue siendo.
    assert guion.read_text() == "print('adiós')\n"
    assert stat.S_IMODE(guion.stat().st_mode) == 0o755
    assert nueva == gestor.huella(guion.read_bytes())
    linea = _registro()[-1]
    assert linea["que"] == "guardar" and linea["aparato"] == "esta PC" and "adiós" not in json.dumps(linea)


def test_un_archivo_de_saltos_windows_los_conserva(con, arbol, encendido):
    f = _app(arbol) / "win.txt"
    f.write_bytes(b"uno\r\ndos\r\n")
    h = gestor.abrir(con, str(f), de_casa=True)["huella"]
    gestor.guardar_texto(con, str(f), "uno\r\ndos\r\ntres\r\n", h, de_casa=True, aparato="pc")
    assert f.read_bytes() == b"uno\r\ndos\r\ntres\r\n"


def test_si_cambio_debajo_no_se_pisa(con, arbol, encendido):
    f = _app(arbol) / "src/main.py"
    h = gestor.abrir(con, str(f), de_casa=True)["huella"]
    f.write_text("lo cambió otra sesión\n")
    with pytest.raises(gestor.CambioDebajo):
        gestor.guardar_texto(con, str(f), "lo mío\n", h, de_casa=True, aparato="pc")
    assert f.read_text() == "lo cambió otra sesión\n"


# ─────────────────────────────── subir y carpetas ───────────────────────────────


def test_subir_no_pisa_y_conserva_el_nombre_con_tildes(con, arbol, encendido):
    carpeta = str(_app(arbol))
    a = gestor.subir(con, carpeta, "Factura enero.pdf", b"1", de_casa=True, aparato="pc")
    b = gestor.subir(con, carpeta, "Factura enero.pdf", b"2", de_casa=True, aparato="pc")
    assert a.name == "Factura enero.pdf" and b.name == "Factura enero-2.pdf"
    assert a.read_bytes() == b"1" and b.read_bytes() == b"2"


def test_lo_pegado_se_nombra_con_la_hora(con, arbol, encendido):
    hecho = gestor.subir(con, str(_app(arbol)), "image.png", PNG, de_casa=True, aparato="pc", pegado=True)
    assert hecho.name.startswith("pegado-") and hecho.suffix == ".png"


@pytest.mark.parametrize("nombre", ["", "..", "a/b.txt", ".oculto", ".env", "id_rsa"])
def test_un_nombre_que_no_vale_no_se_crea(con, arbol, encendido, nombre):
    with pytest.raises(gestor.NoPermitido):
        gestor.subir(con, str(_app(arbol)), nombre, b"x", de_casa=True, aparato="pc")


def test_lo_que_pesa_demasiado_no_entra(con, arbol, encendido, monkeypatch):
    monkeypatch.setattr(gestor, "LIMITE", 3)
    with pytest.raises(gestor.NoPermitido):
        gestor.subir(con, str(_app(arbol)), "grande.bin", b"1234", de_casa=True, aparato="pc")


def test_crear_una_carpeta_que_ya_existe_se_dice(con, arbol, encendido):
    gestor.crear_carpeta(con, str(_app(arbol)), "docs", de_casa=True, aparato="pc")
    with pytest.raises(gestor.NoPermitido):
        gestor.crear_carpeta(con, str(_app(arbol)), "docs", de_casa=True, aparato="pc")


# ─────────────────────────────────── mover ───────────────────────────────────


def test_renombrar_es_mover_en_la_misma_carpeta_y_mover_la_cambia(con, arbol, encendido):
    app = _app(arbol)
    nuevo = gestor.mover(con, str(app / "src/main.py"), str(app / "src"), "inicio.py", de_casa=True, aparato="pc")
    assert nuevo == app / "src/inicio.py" and nuevo.exists()
    movido = gestor.mover(con, str(nuevo), str(app), "", de_casa=True, aparato="pc")
    assert movido == app / "inicio.py" and not nuevo.exists()
    assert _registro()[-1]["que"] == "mover"


def test_mover_nunca_pisa(con, arbol, encendido):
    app = _app(arbol)
    (app / "src/otro.py").write_text("lo de antes")
    with pytest.raises(gestor.NoPermitido):
        gestor.mover(con, str(app / "src/main.py"), str(app / "src"), "otro.py", de_casa=True, aparato="pc")
    assert (app / "src/otro.py").read_text() == "lo de antes"
    assert (app / "src/main.py").exists()


def test_una_carpeta_no_entra_en_si_misma_ni_se_mueve_una_raiz(con, arbol, encendido):
    app = _app(arbol)
    with pytest.raises(gestor.NoPermitido):
        gestor.mover(con, str(app / "src"), str(app / "src"), "dentro", de_casa=True, aparato="pc")
    with pytest.raises(gestor.NoPermitido):
        gestor.mover(con, str(app), str(arbol / "proyectos"), "otra", de_casa=True, aparato="pc")


def test_no_se_mueve_hacia_un_proyecto_never(con, arbol, encendido):
    with pytest.raises(gestor.NoPermitido):
        gestor.mover(con, str(_app(arbol) / "src/main.py"), str(arbol / "proyectos/vedado"), "",
                     de_casa=True, aparato="pc")
    assert (_app(arbol) / "src/main.py").exists()


# ──────────────────────────────────── la web ────────────────────────────────────


@pytest.fixture
def cliente(con, monkeypatch, tmp_path):
    monkeypatch.setattr(web, "conexion", lambda: db.conectar(tmp_path / "hub.db"))
    return TestClient(web.app)


JSON = {"Accept": "application/json"}


def test_apagado_las_rutas_del_gestor_no_existen(cliente, arbol):
    assert cliente.get("/archivos/abrir", params={"ruta": str(_app(arbol) / "src/main.py")}).status_code == 404
    r = cliente.post("/archivos/subir", data={"carpeta": str(_app(arbol))},
                     files={"archivo": ("x.txt", b"x")}, headers=JSON)
    assert r.status_code == 404 and not (_app(arbol) / "x.txt").exists()
    assert 'id="gestor-barra"' not in cliente.get("/archivos", params={"ruta": str(_app(arbol))}).text


def test_encendido_la_pantalla_ofrece_subir_y_abre_el_texto_escapado(cliente, arbol, encendido):
    pagina = cliente.get("/archivos", params={"ruta": str(_app(arbol))}).text
    assert 'id="gestor-barra"' in pagina and "/archivos/abrir?ruta=" in pagina
    r = cliente.get("/archivos/abrir", params={"ruta": str(_app(arbol) / "pagina.html")})
    assert r.status_code == 200
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in r.text and "<script>alert(1)" not in r.text


def test_la_web_sube_guarda_y_dice_409_si_cambio_debajo(cliente, arbol, encendido):
    r = cliente.post("/archivos/subir", data={"carpeta": str(_app(arbol))},
                     files=[("archivo", ("uno.txt", b"1")), ("archivo", (".env", b"2"))], headers=JSON)
    j = r.json()
    assert j["subidos"] == ["uno.txt"] and len(j["fallos"]) == 1 and not (_app(arbol) / ".env-2").exists()
    f = _app(arbol) / "uno.txt"
    r = cliente.post("/archivos/guardar", data={"ruta": str(f), "texto": "dos", "huella": "vieja"}, headers=JSON)
    assert r.status_code == 409 and f.read_text() == "1"
    r = cliente.post("/archivos/guardar", data={"ruta": str(f), "texto": "dos", "huella": gestor.huella(f.read_bytes())},
                     headers=JSON)
    assert r.json()["ok"] and f.read_text() == "dos"


def test_un_svg_se_baja_y_no_se_pinta(cliente, arbol, encendido):
    r = cliente.get("/archivos/ver", params={"ruta": str(_app(arbol) / "dibujo.svg")})
    assert r.headers["content-type"] == "application/octet-stream"
    assert r.headers["content-disposition"].startswith("attachment")


def test_encenderlo_solo_desde_la_pc_y_apagarlo_desde_donde_sea(cliente, monkeypatch):
    monkeypatch.setattr(web, "_desde_casa", lambda request: False)
    cliente.post("/opcionales/experimental", data={"clave": gestor.CLAVE, "encendida": "si"})
    assert not gestor.encendido()
    monkeypatch.setattr(web, "_desde_casa", lambda request: True)
    cliente.post("/opcionales/experimental", data={"clave": gestor.CLAVE, "encendida": "si"})
    assert gestor.encendido()
    monkeypatch.setattr(web, "_desde_casa", lambda request: False)
    cliente.post("/opcionales/experimental", data={"clave": gestor.CLAVE, "encendida": "no"})
    assert not gestor.encendido()


def test_desde_fuera_sin_terminal_la_pantalla_dice_por_que_no(cliente, arbol, encendido, monkeypatch):
    monkeypatch.setattr(web, "_desde_casa", lambda request: False)
    monkeypatch.setattr(acceso, "terminal_remota", lambda: False)
    pagina = cliente.get("/archivos", params={"ruta": str(_app(arbol))}).text
    assert 'id="gestor-barra"' not in pagina and "pero no desde aquí" in pagina
    assert cliente.get("/archivos/abrir", params={"ruta": str(_app(arbol) / "src/main.py")}).status_code == 404


def test_una_llave_del_proyecto_no_sale_al_pedirla_por_la_web(cliente, arbol, encendido):
    r = cliente.get("/archivos/abrir", params={"ruta": str(_app(arbol) / ".env")}, follow_redirects=False)
    assert SECRETO not in r.text
    assert os.path.exists(_app(arbol) / ".env")


# ─────────────────── lo que encontró el revisor (C-0526) ───────────────────


def test_el_temporal_de_guardar_no_sigue_un_enlace_que_el_repo_traiga_puesto(con, arbol, encendido, monkeypatch):
    """Un nombre de temporal previsible abierto con «wb» escribía fuera del confín."""
    app = _app(arbol)
    victima = arbol / "fuera" / "victima.txt"
    victima.write_text("intacta")
    for pid in range(os.getpid() - 2, os.getpid() + 3):
        (app / "src" / f".main.py.gestor-{pid}.tmp").symlink_to(victima)
    h = gestor.abrir(con, str(app / "src/main.py"), de_casa=True)["huella"]
    gestor.guardar_texto(con, str(app / "src/main.py"), "nuevo\n", h, de_casa=True, aparato="pc")
    assert victima.read_text() == "intacta"
    assert (app / "src/main.py").read_text() == "nuevo\n" and not (app / "src/main.py").is_symlink()


def test_git_en_mayusculas_es_la_misma_carpeta_vedada(con, arbol, encendido):
    """En /mnt/c `.GIT` y `.git` son la misma; un hook subido ahí se ejecutaría."""
    (_app(arbol) / ".GIT/hooks").mkdir(parents=True)
    with pytest.raises(gestor.NoPermitido):
        gestor.subir(con, str(_app(arbol) / ".GIT/hooks"), "pre-commit", b"#!/bin/sh", de_casa=True, aparato="pc")


def test_no_se_mueve_la_carpeta_que_contiene_un_proyecto_never_ni_los_datos_del_hub(con, arbol, encendido, monkeypatch):
    app = _app(arbol)
    (app / "anidado/dentro").mkdir(parents=True)
    con.execute("INSERT INTO proyecto (id, nombre, asiento, estado_ref, guardrail) VALUES ('nido','Nido',?,'E.md','never')",
                (str(app / "anidado/dentro"),))
    con.execute("INSERT INTO proyecto_ruta (proyecto_id, ruta, tipo) VALUES ('nido',?,'asiento')", (str(app / "anidado/dentro"),))
    con.commit()
    with pytest.raises(gestor.NoPermitido):
        gestor.mover(con, str(app / "anidado"), str(app / "src"), "", de_casa=True, aparato="pc")
    assert (app / "anidado/dentro").is_dir()
    (app / "con-datos/casa").mkdir(parents=True)
    monkeypatch.setattr(config, "HUB_HOME", app / "con-datos/casa")
    opcionales.poner_experimental(gestor.CLAVE, True)
    with pytest.raises(gestor.NoPermitido):
        gestor.mover(con, str(app / "con-datos"), str(app / "src"), "", de_casa=True, aparato="pc")


def test_mover_un_enlace_mueve_el_enlace_y_no_aquello_a_lo_que_apunta(con, arbol, encendido):
    app = _app(arbol)
    (app / "enlace.py").symlink_to(app / "src/main.py")
    nuevo = gestor.mover(con, str(app / "enlace.py"), str(app), "renombrado.py", de_casa=True, aparato="pc")
    assert nuevo.is_symlink() and (app / "src/main.py").is_file()
    assert not (app / "enlace.py").exists()


def test_mover_un_archivo_no_pisa_ni_si_el_destino_aparece_al_final(con, arbol, encendido, monkeypatch):
    """Entre comprobar y mover puede aparecer el destino: `link` falla donde `rename` pisaría."""
    app = _app(arbol)
    real_exists = type(app).exists

    def aparece(self, *a, **k):
        if self.name == "tarde.py" and not real_exists(self):
            self.write_text("lo de otra sesión")
            return False
        return real_exists(self, *a, **k)
    monkeypatch.setattr(type(app), "exists", aparece)
    with pytest.raises(gestor.NoPermitido):
        gestor.mover(con, str(app / "src/main.py"), str(app / "src"), "tarde.py", de_casa=True, aparato="pc")
    monkeypatch.undo()
    assert (app / "src/tarde.py").read_text() == "lo de otra sesión" and (app / "src/main.py").exists()
