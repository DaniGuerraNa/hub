"""«Archivos» en la pantalla del puente (C-0633, decisión 544 del hub), por HTTP y
desde el teléfono: el puente publicado de verdad y un hub de mentira detrás.

Lo que se protege: que se vean y se bajen las dos carpetas y nada más; que subir
caiga en la de Claude; que sin aparato no se entre y la terminal cerrada no
estorbe; que un archivo grande no pase por la memoria; y que con un hub de antes
se diga, en vez de una lista vacía."""

from __future__ import annotations

import http.client
import json
import time

import httpx
import pytest

from puente_kvm import archivos, movil

from .test_fuera import AQUI, NOMBRE, TESTIGO, esperar, publicado  # noqa: F401 — el puente publicado, con su hub


@pytest.fixture
def telefono(publicado):  # noqa: F811
    host = f"{NOMBRE}:{publicado.puerto}"
    with httpx.Client(base_url=f"http://127.0.0.1:{publicado.puerto}", timeout=20, trust_env=False,
                      headers={"Host": host, "Sec-Fetch-Site": "same-origin", "Cookie": f"{movil.COOKIE}={TESTIGO}"}) as c:
        c.origen = {"Origin": f"https://{host}"}
        yield c, publicado.hub


def test_se_ven_se_bajan_y_se_sube_con_la_terminal_cerrada(telefono):
    c, hub = telefono
    hub.archivos["de-claude"]["informe.pdf"] = b"%PDF-1"
    assert hub.terminal is False
    r = c.post("/api/archivos", headers=c.origen, files={"archivo": ("del mac.xlsx", b"PK-datos")})
    assert r.json() == {"nombre": "del-mac.xlsx", "bytes": 8} and hub.archivos["para-claude"] == {"del-mac.xlsx": b"PK-datos"}
    d = c.get("/api/archivos").json()
    assert [a["nombre"] for a in d["de_claude"]] == ["informe.pdf"] and [a["nombre"] for a in d["para_claude"]] == ["del-mac.xlsx"]
    r = c.get("/api/archivos/de-claude/informe.pdf")
    assert r.content == b"%PDF-1" and r.headers["content-length"] == "6"
    assert r.headers["content-disposition"] == 'attachment; filename="informe.pdf"'
    assert r.headers["content-type"] == "application/octet-stream" and r.headers["x-content-type-options"] == "nosniff"
    assert c.get("/api/archivos/para-claude/del-mac.xlsx").content == b"PK-datos"
    detalles = [e["detalle"] for e in c.get("/api/bitacora").json()]
    assert "subiste «del-mac.xlsx» para Claude" in detalles


def test_lo_que_no_esta_o_no_es_de_ahi_da_404_y_no_se_baja_como_si_fuera_el_archivo(telefono):
    c, hub = telefono
    hub.archivos["de-claude"]["a.pdf"] = b"x"
    for ruta in ("de-claude/no.pdf", "para-claude/a.pdf", "otra/a.pdf", "de-claude/.oculto", "de-claude/a%20b"):
        r = c.get(f"/api/archivos/{ruta}")
        assert r.status_code == 404 and "content-disposition" not in r.headers and r.json()["detail"], ruta


def test_sin_aparato_o_desde_otra_web_no_se_entra(telefono):
    c, hub = telefono
    hub.archivos["de-claude"]["a.pdf"] = b"x"
    pide = [lambda **k: c.get("/api/archivos", **k), lambda **k: c.get("/api/archivos/de-claude/a.pdf", **k)]
    for p in pide:
        assert p(headers={"Cookie": f"{movil.COOKIE}=otro"}).status_code == 403
        assert p(headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        assert p(headers={"Origin": "https://otra.web"}).status_code == 403
    for cabeceras in ({}, {"Origin": "https://otra.web"}, {**c.origen, "Cookie": "x=1"}):
        assert c.post("/api/archivos", headers=cabeceras, files={"archivo": ("a", b"x")}).status_code == 403
    assert hub.archivos["para-claude"] == {}


def test_uno_grande_va_por_trozos_y_al_irse_el_telefono_se_suelta_el_hub(telefono, monkeypatch):
    """64 MB para un teléfono lento: el hub no los da hasta que se van leyendo, así
    que no están en la memoria del puente; y al cortar, no sigue tirando de él."""
    c, hub = telefono
    sueltos, soltar = [], movil.soltar_del_hub

    async def apunta(r):
        await soltar(r)
        sueltos.append(r.is_closed)
    monkeypatch.setattr(movil, "soltar_del_hub", apunta)
    hub.archivos["de-claude"]["grande.zip"] = bytes(64 * 1024 * 1024)
    with c.stream("GET", "/api/archivos/de-claude/grande.zip") as r:
        assert r.status_code == 200 and r.headers["content-length"] == str(64 * 1024 * 1024)
        trozos = r.iter_raw(65536)  # sin guardarlo, httpx cierra al soltarlo
        next(trozos)
        time.sleep(1)
        assert hub.enviado < 24 * 1024 * 1024, "lo que cabe en los búferes de la red, y no todo"
        assert c.get("/api/estado").status_code == 200, "el puente sigue contestando mientras tanto"
        assert sueltos == [], "sigue bajando"
    esperar(lambda: sueltos == [True])
    assert hub.enviado < 24 * 1024 * 1024
    hub.archivos["de-claude"]["grande.zip"] = b"ab" * (4 * 1024 * 1024)
    assert c.get("/api/archivos/de-claude/grande.zip").content == b"ab" * (4 * 1024 * 1024)


def test_una_descarga_cortada_sigue_por_donde_iba(telefono):
    c, hub = telefono
    hub.archivos["de-claude"]["a.zip"] = b"0123456789"
    r = c.get("/api/archivos/de-claude/a.zip")
    assert r.headers["accept-ranges"] == "bytes" and r.headers["etag"]
    seguir = {"Range": "bytes=4-", "If-Range": r.headers["etag"]}
    r = c.get("/api/archivos/de-claude/a.zip", headers=seguir)
    assert r.status_code == 206 and r.content == b"456789" and r.headers["content-range"] == "bytes 4-9/10"
    assert r.headers["content-disposition"] == 'attachment; filename="a.zip"'
    # Si es otro con el mismo nombre, entero; y un trozo de otra forma, también.
    for cabeceras in ({**seguir, "If-Range": '"otro"'}, {"Range": "bytes=1-2,4-5"}, {"Range": "bytes=-3"}):
        r = c.get("/api/archivos/de-claude/a.zip", headers=cabeceras)
        assert r.status_code == 200 and r.content == b"0123456789", cabeceras


def test_una_subida_que_se_corta_no_guarda_nada_ni_rompe(telefono, publicado, capfd):  # noqa: F811
    c, hub = telefono
    host = f"{NOMBRE}:{publicado.puerto}"
    con = http.client.HTTPConnection("127.0.0.1", publicado.puerto, timeout=5)
    con.putrequest("POST", "/api/archivos", skip_host=True)
    for k, v in {"Host": host, "Origin": f"https://{host}", "Cookie": f"{movil.COOKIE}={TESTIGO}", "Content-Length": "5000",
                 "Content-Type": "multipart/form-data; boundary=x"}.items():
        con.putheader(k, v)
    con.endheaders(b'--x\r\nContent-Disposition: form-data; name="archivo"; filename="a"\r\n\r\nmedio')
    time.sleep(0.3)
    con.close()
    time.sleep(0.5)
    assert c.get("/api/archivos").json()["para_claude"] == [] and hub.archivos["para-claude"] == {}
    assert "Traceback" not in capfd.readouterr().err


def test_uno_demasiado_grande_se_rechaza_sin_leerlo(telefono, publicado):  # noqa: F811
    c, hub = telefono
    host = f"{NOMBRE}:{publicado.puerto}"
    for largo, estado in ((str(archivos.LIMITE + archivos.MARGEN_FORMULARIO + 1), 413), (None, 411)):
        con = http.client.HTTPConnection("127.0.0.1", publicado.puerto, timeout=5)
        con.putrequest("POST", "/api/archivos", skip_host=True)
        for k, v in {"Host": host, "Origin": f"https://{host}", "Cookie": f"{movil.COOKIE}={TESTIGO}",
                     "Content-Type": "multipart/form-data; boundary=x",
                     **({"Content-Length": largo} if largo else {"Transfer-Encoding": "chunked"})}.items():
            con.putheader(k, v)
        con.endheaders()  # y no se manda nada: tiene que contestar igual
        r = con.getresponse()
        assert r.status == estado and json.loads(r.read())["detail"]
        con.close()
    assert hub.archivos["para-claude"] == {}


def test_lo_que_no_quiere_el_hub_se_dice(telefono):
    c, _ = telefono
    r = c.post("/api/archivos", headers=c.origen, files={"archivo": ("a.pdf", b"")})
    assert r.status_code == 400 and "vacío" in r.json()["detail"]
    assert c.post("/api/archivos", headers=c.origen, data={"archivo": "texto"}).status_code == 400


def test_con_un_hub_de_antes_se_dice_y_no_se_guarda_donde_no_es(monkeypatch, request):
    """Entre actualizar uno y otro: la 0.30.0 no enseña lo de Claude, y subir por su
    puerta lo guardaría como si lo hubiera dejado él."""
    from . import hub_falso, test_fuera
    antes = hub_falso.HubFalso.__init__
    monkeypatch.setattr(hub_falso.HubFalso, "__init__",
                        lambda self, *a, **k: (antes(self, *a, **k), setattr(self, "archivos_de_antes", True))[0])
    assert test_fuera.HubFalso is hub_falso.HubFalso
    c, hub = request.getfixturevalue("telefono")
    hub.archivos["de-claude"]["a.pdf"] = b"x"
    for r in (c.get("/api/archivos"), c.post("/api/archivos", headers=c.origen, files={"archivo": ("b.pdf", b"x")})):
        assert r.status_code == 503 and "hay que actualizarlo" in r.json()["detail"]
    assert c.get("/api/archivos/de-claude/a.pdf").status_code in (404, 503)
    assert hub.archivos == {"de-claude": {"a.pdf": b"x"}, "para-claude": {}}
