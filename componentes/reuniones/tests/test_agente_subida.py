"""El agente sube lo grabado cuando el hub está en otra máquina, y sólo entonces
(C-0215 del hub, decisión 545). El hub de aquí es de mentira y sólo guarda; el
de verdad, con este mismo agente, se prueba en el repo del hub."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

RAIZ = Path(__file__).resolve().parents[1]
ID = "20261230-101500"


class Hub(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        h, u = self.server, urlsplit(self.path)
        cuerpo = self.rfile.read(int(self.headers.get("content-length") or 0))
        que = u.path.rsplit("/", 1)[-1]
        h.pedidos.append(u.path)
        codigo, r = h.contesta(que, parse_qs(u.query), cuerpo)
        b = json.dumps(r).encode()
        self.send_response(codigo)
        self.send_header("content-length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


@pytest.fixture
def hub():
    s = ThreadingHTTPServer(("127.0.0.1", 0), Hub)
    s.pedidos, s.recibido, s.plan, s.antes = [], {}, {}, lambda que, q: None

    def contesta(que, q, cuerpo):
        if (corte := s.antes(que, q)):
            return corte
        if que == "plan":
            s.plan = {a["ruta"]: a for a in json.loads(cuerpo)["archivos"]}
            return 200, {"parte": 1000, "faltan": [
                {"ruta": r, "desde": len(s.recibido.get(r, b""))} for r, a in s.plan.items()
                if len(s.recibido.get(r, b"")) < a["bytes"]]}
        if que == "parte":
            r, desde = q["ruta"][0], int(q["desde"][0])
            va = s.recibido.get(r, b"")
            if desde != len(va):
                return 409, {"error": "va por otro byte", "hasta": len(va)}
            s.recibido[r] = va + cuerpo
            return 200, {"hasta": len(s.recibido[r])}
        ok = all(hashlib.sha256(s.recibido.get(r, b"")).hexdigest() == a["sha256"] for r, a in s.plan.items())
        return (200, {"ok": True}) if ok else (409, {"error": "distinto"})
    s.contesta = contesta
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


@pytest.fixture
def agente(tmp_path, monkeypatch, hub):
    monkeypatch.setenv("REUNIONES_HUB", f"http://127.0.0.1:{hub.server_port}")
    monkeypatch.setenv("REUNIONES_LOG", str(tmp_path / "agente.log"))
    monkeypatch.setenv("REUNIONES_RAIZ", str(tmp_path / "grabaciones"))
    spec = importlib.util.spec_from_file_location("agente_subida", RAIZ / "agente" / "agente.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m.Subidor, "CADA_S", 0.02)
    return m


def _grabada(agente, id_=ID, estado="pendiente", **meta) -> Path:
    d = agente.RAIZ / id_
    (d / "fotos").mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"id": id_, "inicio": 1000.0, "fin": 1060.0, **meta}))
    (d / "reunion.wav").write_bytes(b"RIFF" + bytes(range(256)) * 20)
    (d / "fotos" / "000003.jpg").write_bytes(b"\xff\xd8")
    (d / "notas.txt").write_text("esto no es de la grabación")
    if estado:
        agente.marcar(d, estado)
    return d


def _contenido(d: Path) -> dict:
    return {str(p.relative_to(d)): p.read_bytes() for p in d.rglob("*") if p.is_file() and p.name != "subida.json"}


def _estado(d: Path) -> str:
    return json.loads((d / "subida.json").read_text())["estado"]


def _correr(agente, hasta, segundos=10):
    s = agente.Subidor()
    s.permiso.set()
    s.start()
    fin = time.monotonic() + segundos
    while not hasta(s):
        assert time.monotonic() < fin, s.cuenta()
        time.sleep(0.02)
    s.permiso.clear()
    return s


def test_sube_lo_pendiente_comprobado_y_su_copia_se_queda(agente, hub):
    d = _grabada(agente)
    antes = _contenido(d)
    s = _correr(agente, lambda s: _estado(d) == "subida" and s.resumen.get("guardadas"))
    assert hub.recibido == {n: b for n, b in antes.items() if n != "notas.txt"}
    assert _contenido(d) == antes, "el agente no borra ni toca su copia"
    assert s.cuenta()["guardadas"] == 1 and s.cuenta()["ocupa"] > 5000 and s.cuenta()["pendientes"] == 0


def test_tras_un_corte_a_media_subida_sigue_sin_repetir_lo_que_llego(agente, hub):
    d = _grabada(agente)
    partes = []

    def cortar(que, q):
        if que == "parte" and q["ruta"][0] == "reunion.wav":
            partes.append(int(q["desde"][0]))
            if len(partes) == 3:
                return 500, {}
    hub.antes = cortar
    _correr(agente, lambda s: _estado(d) == "subida")
    assert partes == [0, 1000, 2000, 2000, 3000, 4000, 5000]
    assert hub.recibido["reunion.wav"] == (d / "reunion.wav").read_bytes()


def test_una_parte_que_llego_y_cuya_respuesta_se_perdio_no_se_manda_dos_veces(agente, hub):
    d = _grabada(agente)
    contesta, partes = hub.contesta, []

    def ya_estaba(que, q, cuerpo):
        r = contesta(que, q, cuerpo)
        if que == "parte" and q["ruta"][0] == "reunion.wav":
            partes.append(int(q["desde"][0]))
            if len(partes) == 1:
                return contesta(que, q, cuerpo)      # la misma otra vez: 409, y por dónde va
        return r
    hub.contesta = ya_estaba
    _correr(agente, lambda s: _estado(d) == "subida")
    assert partes == [0, 1000, 2000, 3000, 4000, 5000]
    assert hub.recibido["reunion.wav"] == (d / "reunion.wav").read_bytes()


def test_mientras_se_graba_no_sube_y_al_parar_sigue(agente, hub):
    d = _grabada(agente)
    s = agente.Subidor()
    hub.antes = lambda que, q: s.permiso.clear() if q.get("desde") == ["1000"] and q["ruta"] == ["reunion.wav"] else None
    s.permiso.set()
    s.start()
    time.sleep(0.6)
    assert _estado(d) == "pendiente" and len(hub.recibido["reunion.wav"]) == 2000
    hub.antes = lambda que, q: None
    s.permiso.set()
    fin = time.monotonic() + 5
    while _estado(d) != "subida":
        assert time.monotonic() < fin
        time.sleep(0.02)
    s.permiso.clear()


def test_una_que_el_hub_no_quiere_no_tapa_a_las_siguientes_y_se_dice(agente, hub):
    mala, buena = _grabada(agente, "20261230-080000"), _grabada(agente, "20261230-090000")
    hub.antes = lambda que, q: (404, {"error": "no se le encargó", "definitivo": True}) \
        if mala.name in hub.pedidos[-1] else None
    s = _correr(agente, lambda s: _estado(buena) == "subida" and s.resumen.get("rechazadas"))
    assert _estado(mala) == "rechazada" and s.cuenta()["rechazadas"] == 1
    assert (mala / "reunion.wav").exists()


def test_lo_que_no_cabe_o_un_hub_caido_se_reintenta_y_dice_por_que(agente, hub):
    d = _grabada(agente)
    hub.antes = lambda que, q: (507, {"error": "no cabe en el hub"})
    s = _correr(agente, lambda s: s.cuenta()["error"])
    assert s.cuenta()["error"] == "no cabe en el hub" and _estado(d) == "pendiente"


def test_lo_grabado_sin_marca_o_sin_terminar_no_se_sube(agente, hub):
    _grabada(agente, "20261201-080000", estado=None)
    _grabada(agente, "20261202-080000", fin=None)
    s = agente.Subidor(en_marcha="20261202-080000")
    s.permiso.set()
    s.start()
    time.sleep(0.3)
    s.permiso.clear()
    assert hub.pedidos == []


def test_una_que_se_quedo_a_medias_se_cierra_donde_acaba_su_audio_salvo_la_que_sigue_en_marcha(agente):
    cortada, viva = _grabada(agente, "20261230-080000", fin=None), _grabada(agente, "20261230-090000", fin=None)
    agente.cerrar_cortadas(viva.name)
    m = json.loads((cortada / "meta.json").read_text())
    assert m["fin"] == (cortada / "reunion.wav").stat().st_mtime and "a mitad" in m["cortada"]
    assert json.loads((viva / "meta.json").read_text())["fin"] is None


# ── el bucle: quién decide si se sube es el hub ──

class _Fin(BaseException):
    pass


def _bucle(agente, monkeypatch, respuestas, esperas=None, fallan_avisos=None):
    """El bucle de verdad con un hub que contesta `respuestas` a cada latido."""
    vistos = []

    class Falsa:
        def __init__(self, orden):
            self.id, self.dir = orden["id"], agente.RAIZ / orden["id"]
            self.dir.mkdir(parents=True, exist_ok=True)

        def empezar(self):
            vistos.append("empieza")

        def parar(self):
            vistos.append("para")

        def estado(self):
            return {"id": self.id}

    def post(ruta, datos=None, **_):
        if datos and datos.get("terminada"):
            vistos.append(f"avisa {datos['terminada']}")
            if fallan_avisos and (e := fallan_avisos.pop(0)):
                raise e
            return {}
        if not respuestas:
            raise _Fin()
        r = respuestas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    for n in ("monitores", "microfonos", "apps_con_audio"):
        monkeypatch.setattr(agente, n, lambda: [])
    monkeypatch.setattr(agente, "Grabacion", Falsa)
    monkeypatch.setattr(agente, "_post", post)
    monkeypatch.setattr(agente.time, "sleep", (esperas if esperas is not None else []).append)
    monkeypatch.setattr(agente, "Subidor", lambda **k: vistos.append("subidor") or type("S", (), {
        "start": lambda self: None, "permiso": threading.Event(), "cuenta": lambda self: {}})())
    with pytest.raises(_Fin):
        agente.bucle()
    return vistos


ORDEN = {"grabar": True, "id": ID}


def test_con_un_hub_de_antes_o_en_la_misma_maquina_se_queda_en_local(agente, monkeypatch):
    vistos = _bucle(agente, monkeypatch, [{"orden": ORDEN}, {"orden": {"grabar": False}}, {"orden": {"grabar": False}}])
    assert vistos == ["empieza", "para", f"avisa {ID}"] and not (agente.RAIZ / ID / "subida.json").exists()


def test_si_el_hub_no_contesta_al_parar_se_repite_el_aviso_y_no_la_parada(agente, monkeypatch):
    """Repetir la parada ponía `fin` más tarde de lo que dura el audio, y el
    procesado lo tomaba por una frecuencia mal declarada (también en la 0.4.0)."""
    para = {"orden": {"grabar": False}}
    vistos = _bucle(agente, monkeypatch, [{"orden": ORDEN}, para, para, para, para],
                    fallan_avisos=[OSError("reiniciando"), OSError("aún no"), None])
    assert vistos == ["empieza", "para"] + [f"avisa {ID}"] * 3


def test_el_aviso_pendiente_no_se_pierde_aunque_empiece_otra(agente, monkeypatch):
    otra = {"grabar": True, "id": "20261230-111500"}
    vistos = _bucle(agente, monkeypatch, [{"orden": ORDEN}, {"orden": {"grabar": False}}, {"orden": otra}],
                    fallan_avisos=[OSError("reiniciando"), None])
    assert vistos == ["empieza", "para", f"avisa {ID}", "empieza", f"avisa {ID}"]


def test_con_el_hub_en_otra_maquina_queda_apuntada_desde_que_empieza(agente, monkeypatch):
    vistos = _bucle(agente, monkeypatch, [{"orden": ORDEN, "subir": True}])
    assert vistos == ["subidor", "empieza"] and _estado(agente.RAIZ / ID) == "pendiente"


def test_un_403_de_la_puerta_espacia_las_llamadas_y_un_401_de_este_equipo_no(agente, monkeypatch):
    esperas = []
    reloj = [1_000_000.0]
    monkeypatch.setattr(agente.time, "time", lambda: reloj.__setitem__(0, reloj[0] + 30) or reloj[0])
    for puerta in (True, False):
        esperas.clear()
        real = agente.SinLlave
        respuestas = [real(puerta) for _ in range(6)]
        _bucle(agente, monkeypatch, respuestas, esperas)
        assert (30 in esperas) is puerta


def test_si_quitan_este_windows_mientras_graba_deja_de_grabar_pero_no_por_un_corte(agente, monkeypatch):
    reloj = [1_000_000.0]
    monkeypatch.setattr(agente.time, "time", lambda: reloj.__setitem__(0, reloj[0] + 30) or reloj[0])
    sin = agente.SinLlave
    assert "para" not in _bucle(agente, monkeypatch, [{"orden": ORDEN, "subir": True}, sin(), {"orden": ORDEN, "subir": True}, sin()])
    assert "para" in _bucle(agente, monkeypatch, [{"orden": ORDEN, "subir": True}, *(sin() for _ in range(12))])
    # En la misma máquina, como siempre: una llave cambiada no para nada.
    assert "para" not in _bucle(agente, monkeypatch, [{"orden": ORDEN}, *(sin() for _ in range(12))])


# ── la pantalla, sólo si el hub la pide (decisión 548) ──

def test_manda_la_ultima_captura_una_vez_y_solo_si_se_la_piden(agente, monkeypatch):
    from types import SimpleNamespace
    mandado, respuestas = [], iter([{"orden": ORDEN}, {"orden": ORDEN, "foto": True}, {"orden": ORDEN}, {"orden": ORDEN}])

    def post(ruta, datos=None, **_):
        mandado.append(datos.get("foto"))
        try:
            return next(respuestas)
        except StopIteration:
            raise KeyboardInterrupt from None
    monkeypatch.setattr(agente, "_post", post)
    for n in ("monitores", "microfonos", "apps_con_audio"):
        monkeypatch.setattr(agente, n, lambda: [])
    monkeypatch.setattr(agente.time, "sleep", lambda s: None)
    monkeypatch.setattr(agente, "Grabacion", lambda o: SimpleNamespace(
        id=o["id"], empezar=lambda: None, parar=lambda: None, estado=lambda: {"id": o["id"]},
        pantalla_ahora=lambda: {"id": o["id"], "jpg": "x"}))
    with pytest.raises(KeyboardInterrupt):
        agente.bucle()
    assert mandado == [None, None, {"id": ID, "jpg": "x"}, None, None]


def test_la_captura_es_la_ultima_y_cabe_en_un_latido(agente, tmp_path):
    import base64
    import os
    from PIL import Image
    g = object.__new__(agente.Grabacion)
    g.id, g.dir = ID, tmp_path / ID
    assert g.pantalla_ahora() is None
    (g.dir / "fotos").mkdir(parents=True)
    Image.new("RGB", (64, 64), "red").save(g.dir / "fotos" / "000001.jpg")
    ruido = Image.frombytes("RGB", (1600, 900), os.urandom(1600 * 900 * 3))
    ruido.save(g.dir / "fotos" / "000009.jpg", quality=95)
    assert (g.dir / "fotos" / "000009.jpg").stat().st_size > agente.TOPE_FOTO
    jpg = base64.b64decode(g.pantalla_ahora()["jpg"])
    assert jpg.startswith(b"\xff\xd8") and len(jpg) <= agente.TOPE_FOTO
