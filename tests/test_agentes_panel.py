"""El panel «Agentes» de Trabajo (C-0604, decisión 525): los datos y su pantalla."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from hub import api, avisos, recursos, reparto, transcripts
from test_talleres import QUIETA, SESION, TRABAJANDO, _muestra, _subagentes

ESTATICOS = Path(api.__file__).parent / "static"


@pytest.fixture
def recursos_de(monkeypatch):
    """Lo que diría `recursos.leer`, sin leer la máquina de quien prueba."""
    def _poner(sesiones=None, cosas=()):
        base = {"clave": "1:1", "tipo": "servidor", "tecnologia": "Node", "nombre": "web", "puertos": [], "sesion": None,
                "sesion_viva": False, "sesion_nombre": None, "servicio": None, "en_tmux": False, "carpeta": "/x", "huella": {"pid": 1},
                "lanzador": None, "desde": "2026-12-22T10:00:00+00:00"}
        monkeypatch.setattr(recursos, "leer", lambda: {
            "sesiones": dict(sesiones or {}), "cosas": [{**base, **c} for c in cosas], "ajenos": []})
        monkeypatch.setattr(reparto, "_carpeta", lambda: Path("/no/existe"))
    _poner()
    return _poner


def _una(con, titulo=QUIETA, **panel):
    _muestra(con, {"pane_id": "%1", "comando": "claude", "titulo": titulo, "claude_sesion": SESION, **panel})


# ── Los datos ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("titulo", "pide", "dice", "sale"), [
    (TRABAJANDO, False, None, "trabaja"), (QUIETA, False, None, "libre"), (QUIETA, True, None, "espera"),
    (QUIETA, False, "busy", "trabaja"), (QUIETA, False, "waiting", "espera"),
    (QUIETA, False, "shell", "fondo"),            # su turno acabó y algo suyo sigue de fondo (270)
    (TRABAJANDO, False, "shell", "trabaja"), (QUIETA, True, "shell", "espera"),
    (TRABAJANDO, False, "idle", "trabaja"),       # sirve para afirmar, nunca para negar (regla 15)
    (QUIETA, True, "busy", "trabaja")])           # ya le contestaron y el relé no lo ha visto
def test_el_estado_sale_del_muestreo_y_claude_solo_lo_afirma(con, recursos_de, titulo, pide, dice, sale):
    _una(con, titulo)
    if pide:
        avisos.anotar(con, "%1", "preguntando", "2026-11-09T10:00:00+00:00")
    recursos_de({SESION: {"nombre": "Pagos", "estado": dice, "estado_desde": "2026-11-09T09:00:00+00:00"}} if dice else {})
    (s,) = api.agentes(con)["sesiones"]
    assert s["estado"] == sale


def test_desde_cuando_solo_se_dice_si_los_dos_hablan_del_mismo_estado(con, recursos_de):
    _una(con, TRABAJANDO)
    dice = {"nombre": "Pagos", "estado_desde": "2026-11-09T09:00:00+00:00"}
    recursos_de({SESION: {**dice, "estado": "idle"}})
    assert api.agentes(con)["sesiones"][0]["desde"] is None, "esa hora es de cuando quedó libre"
    recursos_de({SESION: {**dice, "estado": "busy"}})
    assert api.agentes(con)["sesiones"][0]["desde"] == dice["estado_desde"]


def test_una_shell_no_es_una_sesion_y_lo_que_espera_va_primero(con, recursos_de):
    _muestra(con, {"pane_id": "%1", "comando": "bash", "titulo": QUIETA},
             {"pane_id": "%2", "comando": "claude", "titulo": TRABAJANDO, "etiqueta": "A"},
             {"pane_id": "%3", "comando": "claude", "titulo": QUIETA, "etiqueta": "B"})
    avisos.anotar(con, "%3", "preguntando", "2026-11-09T10:00:00+00:00")
    assert [s["clave"] for s in api.agentes(con)["sesiones"]] == ["%3", "%2"]


def test_varias_en_el_mismo_slot_se_llaman_como_su_conversacion(con, recursos_de):
    con.execute("INSERT INTO proyecto (id, nombre) VALUES ('demo', 'Demo')")
    con.execute("INSERT INTO slot (id, proyecto_id, nombre, ruta, creado_en) VALUES (7, 'demo', 'Desarrollo', '/x', '')")
    otra = "0" + SESION[1:]
    _muestra(con, *({"pane_id": f"%{n}", "comando": "claude", "titulo": QUIETA, "slot_id": 7, "window_idx": n,
                     "claude_sesion": s} for n, s in ((1, SESION), (2, otra), (3, ""))))
    recursos_de({SESION: {"nombre": "Pagos"}, otra: {"nombre": "Correos"}})
    assert sorted(s["nombre"] for s in api.agentes(con)["sesiones"]) == ["Correos", "Desarrollo", "Pagos"]


def test_el_nombre_que_le_puso_el_dueno_manda_en_agentes_y_en_talleres(con, recursos_de):
    _una(con)
    con.execute("INSERT INTO equipo_sesion (sesion, apodo) VALUES (?, 'Pagos')", (SESION,))
    recursos_de({SESION: {"nombre": "Título largo de Claude"}}, [{"sesion": SESION}])
    d = api.agentes(con)
    assert [(s["nombre"], s["sin_apodo"], s["tema"]) for s in d["sesiones"]] == [("Pagos", "Título largo de Claude", "Título largo de Claude")]
    assert d["cosas"][0]["de"] == "Pagos" == api.talleres(con)["talleres"][0]["nombre"]


def test_dos_con_el_mismo_nombre_puesto_se_distinguen_y_a_las_demas_no_se_les_toca(con, recursos_de):
    ids = [f"{n}{SESION[1:]}" for n in "0123"]
    _muestra(con, *({"pane_id": f"%{n}", "session": f"s{n}", "comando": "claude", "titulo": QUIETA, "window_idx": n if n < 2 else 5,
                     "claude_sesion": s} for n, s in enumerate(ids)))
    for s in ids[:2]:
        con.execute("INSERT INTO equipo_sesion (sesion, apodo) VALUES (?, 'Pagos')", (s,))
    recursos_de({s: {"nombre": f"T{n}" if n < 2 else "Igual"} for n, s in enumerate(ids)})
    assert sorted(s["nombre"] for s in api.agentes(con)["sesiones"]) == ["Igual · ventana 5", "Igual · ventana 5", "Pagos · ventana 0", "Pagos · ventana 1"]


def test_lo_encendido_lleva_el_nombre_de_su_sesion_y_solo_se_revisa_lo_que_no_es_de_nadie(con, recursos_de, monkeypatch):
    _una(con, etiqueta="Web")
    monkeypatch.setattr(recursos, "se_quedan", lambda con: {"9:9"})
    recursos_de({SESION: {"nombre": "Pagos"}}, [
        {"nombre": "dejada", "clave": "9:9"}, {"nombre": "claude", "tecnologia": "Claude Code"},
        {"nombre": "suyo", "sesion": SESION, "sesion_viva": True, "sesion_nombre": "Pagos"},
        {"nombre": "cerrada", "sesion": "x", "sesion_nombre": "Rediseño"}, {"nombre": "nadie"},
        {"nombre": "servicio", "servicio": "hub-web"}, {"nombre": "terminal", "en_tmux": True}])
    d = api.agentes(con)
    assert {c["nombre"]: (c["de"], c["por_revisar"]) for c in d["cosas"]} == {
        "suyo": (d["sesiones"][0]["nombre"], False), "cerrada": ("Rediseño", True), "nadie": ("", True),
        "servicio": ("", False), "terminal": ("", False), "dejada": ("", False), "claude": ("", True)}
    assert {c["nombre"] for c in d["cosas"] if not c["apagable"]} == {"servicio", "claude"}
    assert not any({"carpeta", "huella"} & c.keys() for c in d["cosas"])


def test_sin_muestra_se_ve_igual_lo_encendido(con, recursos_de):
    recursos_de(cosas=[{"nombre": "web"}])
    d = api.agentes(con)
    assert d["sesiones"] == [] and d["tomado_en"] is None and len(d["cosas"]) == 1


# ── Los subagentes que ya acabaron ───────────────────────────────────────────


def _linea(tipo, cuando, fin=None, uso=None):
    return json.dumps({"type": tipo, "timestamp": datetime.fromtimestamp(cuando, timezone.utc).isoformat(),
                       "message": {"stop_reason": fin, "content": [{"type": "text", "text": "x"}], "usage": uso}}) + "\n"


def test_de_un_subagente_se_sabe_si_acabo_cuanto_tardo_y_cuanto_lleva(con, recursos_de, tmp_path, monkeypatch):
    _subagentes(tmp_path, monkeypatch, "/srv/demo", ("viva", "revisor", "El diff"), ("lista", "Explore", "Buscar"),
                ("parada", "Plan", "Pensar"), ("vieja", "Plan", "De ayer"))
    sub = tmp_path / "projects" / transcripts.slug_de("/srv/demo") / SESION / "subagents"
    ahora, uso = time.time(), {"input_tokens": 1000, "cache_read_input_tokens": 30000, "output_tokens": 500}
    for quien, hace, lineas in (
            ("viva", 5, _linea("user", ahora - 125) + _linea("assistant", ahora - 60, "tool_use", uso) + _linea("user", ahora - 5)),
            ("lista", 300, _linea("user", ahora - 390) + _linea("assistant", ahora - 300, "end_turn", uso)),
            ("parada", 3000, _linea("user", ahora - 3060)), ("vieja", 30 * 3600, _linea("user", ahora - 30 * 3600))):
        ruta = sub / f"agent-{quien}.jsonl"
        ruta.write_text(lineas)
        os.utime(ruta, (ahora - hace, ahora - hace))
    _una(con)
    (s,) = api.agentes(con)["sesiones"]
    assert [(a["id"], a["estado"], a["tokens"]) for a in s["subagentes"]] == [
        ("viva", "trabaja", 31500), ("lista", "listo", 31500), ("parada", "parado", None)]
    assert [round(a["segundos"] / 10) for a in s["subagentes"]] == [12, 9, 6]
    assert s["activos"] == 1 and s["estado"] == "trabaja", "quieta con uno en marcha está delegando"


def test_de_los_que_acabaron_solo_se_traen_los_ultimos(tmp_path, monkeypatch):
    _subagentes(tmp_path, monkeypatch, "/srv/demo", *((f"a{n:02}", "Plan", "x") for n in range(20)))
    ruta = tmp_path / "projects" / transcripts.slug_de("/srv/demo") / f"{SESION}.jsonl"
    for j in (ruta.with_suffix("") / "subagents").glob("*.jsonl"):
        os.utime(j, (time.time() - 3600,) * 2)
    assert len(transcripts.subagentes_recientes(ruta)) == transcripts.SUBAGENTES_RECIENTES


# ── La pantalla, ejecutando su JavaScript (regla dura 11) ────────────────────

ARNES = r"""
const REG = { peticiones: 0, vistas: {}, enviado: [] };
const oyentes = {}, deHoja = {};
let plegado = false;
const caja = { innerHTML: '', getClientRects: () => plegado ? [] : [1], dataset: Object.assign({ tmux: 'trabajo' }, SOLA ? { vista: 'ventanita' } : {}), contains: () => false,
  querySelector: () => null, querySelectorAll: () => [], addEventListener: (e, f) => { oyentes[e] = f; } };
const hoja = (n) => ({ dataset: { hoja: n }, addEventListener: (_, f) => { deHoja[n] = f; } });
let ventana = VENTANA, latido = null;
global.document = { getElementById: () => caja, activeElement: null,
  querySelector: () => ventana === null ? null : { dataset: { ventana } },
  querySelectorAll: () => [hoja('nota'), hoja('agentes')] };
global.window = { HubSondeo: { cada: (f) => { latido = f; } }, addEventListener: (_, f) => { REG.estira = f; } };
window.parent = SOLA ? { hubVentanita: { talla: (w, h) => { REG.talla = [w, h]; }, ir: (r) => { REG.va = r; } } } : window;
[window.innerWidth, window.innerHeight] = SOLA || [0, 0];
global.fetch = (ruta, o) => { if (o) { REG.enviado.push([ruta, JSON.parse(o.body)]);
    return Promise.resolve({ json: () => Promise.resolve(RESPUESTA) }); }
  if (ruta.includes('apagar?')) { REG.plan = ruta; return Promise.resolve({ json: () => Promise.resolve(PLAN) }); } REG.peticiones += 1; return FALLA ? Promise.reject(new Error('x'))
  : Promise.resolve({ ok: true, json: () => Promise.resolve(JSON.parse(JSON.stringify(DATOS))) }); };
const pasa = () => new Promise((r) => setImmediate(r));
/* Pulsar es encontrar el botón que de verdad se pintó: sin él, revienta. */
function pulsar(atributo, valor) {
  const etiqueta = [...caja.innerHTML.matchAll(/<(?:button|a) [^>]*>/g)].map((m) => m[0]).find((h) =>
    valor === undefined ? h.includes(`data-${atributo}`) : h.includes(`data-${atributo}="${valor}"`));
  if (!etiqueta) throw new Error(`no está pintado: ${atributo} ${valor}\n${caja.innerHTML}`);
  const b = { dataset: { [atributo]: valor }, getAttribute: (a) => (etiqueta.match(new RegExp(a + '="([^"]*)"')) || [])[1] };
  oyentes.click({ target: { closest: (s) => s === `[data-${atributo}]` ? b : null } });
}
const buscar = (t) => oyentes.input({ target: { dataset: { busca: '' }, value: t } });
const ver = (n) => { REG.vistas[n] = caja.innerHTML; };
"""

HACE = "@hace7min"     # se pone al ejecutar: al importar, una suite larga lo volvía «8 min»
MALO = "<img src=x onerror=alert(1)>"


def _s(clave, nombre, estado, **mas):
    return {"clave": clave, "sesion": f"s{clave}", "nombre": nombre, "tema": nombre, "estado": estado, "desde": HACE,
            "proyecto": "Tienda", "tmux": "trabajo", "ventana_idx": int(clave[1:]), "ram_mb": 300, "cpu": 3.2,
            "subagentes": [], "activos": 0, **mas}


def _t(nombre, **mas):
    return {"nombre": nombre, "origen": "cron", "cuando": "", "proxima": None, "propia": True, "activa": True, **mas}


def _c(clave, nombre, **mas):
    return {"clave": clave, "tipo": "servidor", "tecnologia": "Vite", "nombre": nombre, "puertos": [], "procesos": 1,
            "ram_mb": 120, "desde": HACE, "sesion": None, "sesion_viva": False, "de": "", "servicio": None,
            "en_tmux": False, "lanzador": None, "lanzador_clave": None, "para_que": "", "motivo": "", "agente": None, "agente_tipo": "", "por_revisar": False, "se_queda": False,
            "apagable": True, **mas}


DATOS = {
    "sesiones": [_s("%1", "Pagos", "espera"),
                 _s("%2", MALO, "trabaja", activos=1, proyecto=MALO, subagentes=[
                     {"id": "a", "tipo": MALO, "que": MALO, "estado": "trabaja", "segundos": 42, "tokens": 31500},
                     {"id": "b", "tipo": "Plan", "que": "Pensar", "estado": "parado", "segundos": 90, "tokens": None}]),
                 _s("%3", "Correos", "libre")],
    "cosas": [_c("1:1", "web", puertos=[5173, 5174], sesion="s%2", sesion_viva=True, de="Catálogo", lanzador=MALO),
              _c("2:2", MALO, puertos=[8802], sesion="x", de="Rediseño", por_revisar=True, ram_mb=None),
              _c("3:3", "Chrome", tipo="navegador", tecnologia="Chrome", en_tmux=True)],
    "ajenos": [53], "puertos_leidos": True, "wsl": True, "declara": {"puesto": False, "gancho": False, "regla": False, "error": ""},
    "contenedores": [{"contenedor": f"db{MALO}", "proyecto_id": None, "puertos": [5433, 5434]}],
    "tareas": [_t(f"respaldo{MALO}", cuando=f"cada 15 min{MALO}"), _t("wsl", origen="windows", proxima=HACE), _t("Updater", propia=False), _t("vieja", activa=False)],
    "windows": {"puertos": {"25565": f"java{MALO}", "445": "System"}, "programas": [{"nombre": f"java{MALO}", "puertos": [25565]}], "medido_en": HACE, "vigente": True},
    "maquina": {"ram": 41.2, "cpu": None, "semana": None, "ram_total_mb": 1000}, "tomado_en": HACE,
    "reparto": {"disponible": True, "ram_mb": None, "hilos": None, "hilos_ahora": None, "usa_mb": 5000, "maximo_mb": 40948, "maximo_hilos": 24,
                "minimo_mb": 4096, "fuera": 1, "puesto": True},
    "discos": [{"nombre": "Windows (C)", "uso": 79.5, "libre_gb": 195}, {"nombre": "Linux", "uso": 21.0, "libre_gb": 745}]}


def _ejecutar(pasos: str, datos=DATOS, ventana="'2'", falla=False, respuesta=None, plan=None, sola=None) -> dict:
    if not shutil.which("node"):
        pytest.skip("sin node")
    hace = (datetime.now(timezone.utc) - timedelta(minutes=7, seconds=5)).isoformat()
    codigo = (f"const DATOS = {json.dumps(datos).replace(HACE, hace)}, VENTANA = {ventana}, FALLA = {json.dumps(falla)}, RESPUESTA = {json.dumps(respuesta or {})}, "
              f"PLAN = {json.dumps(plan or PLAN)}, SOLA = {json.dumps(sola)};\n{ARNES}\n"
              + (ESTATICOS / "agentes.js").read_text(encoding="utf-8")
              + f"\n(async () => {{ {pasos}; process.stdout.write(JSON.stringify(REG)); }})();")
    r = subprocess.run(["node", "-e", codigo], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


ABRIR = "deHoja.agentes(); await pasa(); await pasa();"


def test_no_pregunta_nada_hasta_que_se_abre_y_calla_al_irse():
    r = _ejecutar(f"await latido(); REG.antes = REG.peticiones; {ABRIR} await latido(); REG.abierta = REG.peticiones;"
                  "plegado = true; await latido(); plegado = false; deHoja.nota(); await latido();")
    assert (r["antes"], r["abierta"], r["peticiones"]) == (0, 2, 2)


def test_abre_en_la_sesion_de_la_ventana_que_se_mira_y_la_sigue_hasta_que_eliges():
    r = _ejecutar(f"{ABRIR} ver('dos'); ventana = '3'; await latido(); await pasa(); ver('tres');"
                  "pulsar('atras'); ver('todas'); ventana = '1'; await latido(); await pasa(); ver('sigue');")["vistas"]
    assert "42 s" in r["dos"] and "32 mil tokens" in r["dos"] and ":5173 +1" in r["dos"]
    assert "Correos" in r["tres"] and "Ninguno trabajando" in r["tres"]
    assert "Te esperan" in r["todas"] and "<b>1</b> te espera" in r["todas"] and r["sigue"] == r["todas"]


def test_lo_que_escribe_otro_programa_sale_como_texto():
    """El nombre de una sesión o de un guion lo pone cualquiera, y esta página
    comparte origen con la terminal."""
    r = _ejecutar(f"{ABRIR} ver('a'); pulsar('atras'); ver('b'); pulsar('tab', 'inv'); ver('c'); pulsar('cosa', '2:2'); ver('d');")
    assert len(r["vistas"]) == 4
    for vista in r["vistas"].values():
        assert "<img" not in vista and "&lt;img" in vista


def test_lo_libre_y_lo_que_ya_termino_vienen_plegados_con_su_cuenta():
    r = _ejecutar(f"{ABRIR} ver('a'); pulsar('sec', 'pasados'); ver('b'); pulsar('atras'); ver('c');"
                  "pulsar('sec', 'libre'); ver('d');")["vistas"]
    assert "Ya terminaron<span>1</span>" in r["a"] and "Pensar" not in r["a"] and "Pensar" in r["b"]
    assert "Libres<span>1</span>" in r["c"] and "Correos" not in r["c"] and "Correos" in r["d"]


def test_lo_encendido_va_por_tipo_con_lo_de_nadie_arriba_y_dice_de_quien_es():
    r = _ejecutar(f"{ABRIR} pulsar('atras'); pulsar('tab', 'inv'); ver('a'); pulsar('cosa', '2:2'); ver('b');"
                  "pulsar('atras'); pulsar('cosa', '1:1'); ver('c');")["vistas"]
    assert r["a"].index("Por revisar") < r["a"].index("Servidores") < r["a"].index("Navegadores")
    assert "Lo abrió Rediseño, que ya se cerró" in r["a"] and "En una ventana de terminal" in r["a"]
    assert "<dt>Puerto</dt><dd>8802</dd>" in r["b"] and "<dt>RAM</dt>" not in r["b"], "sin medir no se inventa"
    assert "Subagentes" in r["c"] and 'class="ag-r propia  on" data-vista="1:1"' in r["c"], "lleva a su sesión y lo señala"


@pytest.mark.parametrize(("busca", "dice"), [
    ("8802", "Rediseño"), ("8090", "El 8090 está libre. En Windows se miró hace 7 min."),
    ("53", "El 53 lo usa algo que el hub no puede ver"), ("catálogo", "web"), ("25565", "El 25565 lo usa java"),
    ("445", "El 445 lo usa System, en Windows"), ("5434", "lo usa el contenedor db"), ("cron", "respaldo"), ("zzz", "Nada con ese nombre.")])
def test_buscar_un_puerto_dice_quien_lo_usa_y_no_promete_mas_de_lo_que_se_mira(busca, dice):
    r = _ejecutar(f"{ABRIR} pulsar('atras'); pulsar('tab', 'inv'); buscar({json.dumps(busca)}); ver('a');")
    assert dice in r["vistas"]["a"]


def test_una_cifra_que_no_se_midio_no_se_pinta():
    r = _ejecutar(f"{ABRIR} pulsar('atras'); ver('a');")["vistas"]["a"]
    assert "41 %" in r and "CPU" not in r and "Semana" not in r


def test_una_muestra_vieja_y_un_fallo_se_dicen():
    assert "Las sesiones son de hace 7 min." in _ejecutar(f"{ABRIR} ver('a');")["vistas"]["a"]
    assert "No se pudo leer" in _ejecutar(f"{ABRIR} ver('a');", falla=True)["vistas"]["a"]


# ── Apagar y dejar (526) ─────────────────────────────────────────────────────

def test_lo_de_fuera_sale_en_la_misma_lista_y_plegado_lo_que_no_encendio_nadie():
    r = _ejecutar(f"{ABRIR} pulsar('atras'); pulsar('tab', 'inv'); ver('a'); pulsar('sec', 'tareas'); pulsar('sec', 'windows'); ver('b');")
    a, b = r["vistas"]["a"], r["vistas"]["b"]
    assert "Contenedores<span>1" in a and ":5433 +1" in a
    assert "Tareas programadas<span>2" in a and "En Windows<span>1" in a
    assert "respaldo" not in a and "java" not in a
    assert "cada 15 min" in b and "Y 2 de programas instalados o paradas." in b and ":25565" in b and "próxima: " in b
    assert "vieja" not in b and "Updater" not in b and "<img" not in a + b


@pytest.mark.parametrize("w", [None, {**DATOS["windows"], "vigente": False}])
def test_sin_haber_mirado_windows_hace_poco_no_se_promete_que_este_libre(w):
    r = _ejecutar(f"{ABRIR} pulsar('atras'); pulsar('tab', 'inv'); buscar('8090'); ver('a');", datos={**DATOS, "windows": w})
    assert "Nadie usa el 8090 donde corre el hub. De Windows no se sabe ahora mismo." in r["vistas"]["a"]


def test_se_ve_para_que_es_quien_lo_abrio_y_por_que_se_queda():
    datos = {**DATOS, "cosas": [
        _c("1:1", "web", sesion="s%2", sesion_viva=True, para_que=f"Servir{MALO}", agente="a", agente_tipo="Explore"),
        _c("2:2", "api", puertos=[8802], sesion="x", de="Rediseño", para_que="La maqueta", motivo=f"La prueba{MALO}", agente="z", agente_tipo=MALO)]}
    r = _ejecutar(f"{ABRIR} ver('sesion'); pulsar('atras'); pulsar('tab', 'inv'); ver('lista'); pulsar('cosa', '2:2'); ver('ficha');", datos=datos)
    v = r["vistas"]
    assert "Servir" in v["sesion"] and "tokens. 1 encendido" in v["sesion"]
    assert "Lo dejó Rediseño: La prueba" in v["lista"]
    assert v["ficha"].count("La prueba") == 1 and "que ya se cerró" in v["ficha"]
    assert "La maqueta" in v["ficha"] and "Un subagente (" in v["ficha"]
    assert "<img" not in "".join(v.values())


def test_poner_lo_que_se_añade_a_claude_se_explica_y_se_pide():
    r = _ejecutar(f"{ABRIR} pulsar('atras'); pulsar('tab', 'inv'); ver('a'); pulsar('declara', 'si'); await pasa(); await pasa(); ver('b');",
                  respuesta={"ok": True})
    assert "CLAUDE.md no se toca" in r["vistas"]["a"] and "Vale para las sesiones que abras" in r["vistas"]["b"]
    assert r["enviado"] == [["/api/agentes/declara", {"si": True}]]
    datos = {**DATOS, "declara": {"puesto": False, "gancho": False, "regla": False, "error": MALO}}
    r = _ejecutar(f"{ABRIR} pulsar('atras'); pulsar('tab', 'inv'); ver('a');", datos=datos)
    assert "data-declara" not in r["vistas"]["a"] and "<img" not in r["vistas"]["a"]


def test_el_disco_dice_lo_que_lee_y_escribe_en_total_y_en_cada_sesion():
    datos = {**DATOS, "maquina": {**DATOS["maquina"], "lee": 12_400_000, "escribe": 340_000},
             "sesiones": [{**s, "lee": 1_250_000, "escribe": 0} for s in DATOS["sesiones"]]}
    v = _ejecutar(f"{ABRIR} ver('una'); pulsar('atras'); ver('todas');", datos=datos)["vistas"]
    assert "Disco de Linux <span>Lee <b>12 MB/s</b></span><span>Escribe <b>0,3 MB/s</b>" in v["todas"]
    assert "Windows (C): 195 GB libres. Linux: 745 GB libres" in v["todas"]
    assert "Lee <b>1,3 MB/s</b></span><span>Escribe <b>0,0 MB/s</b>" in v["una"]
    # Con una sola lectura no hay con qué comparar, y no se dice.
    assert "MB/s" not in _ejecutar(f"{ABRIR} pulsar('atras'); ver('a');")["vistas"]["a"]


def test_del_disco_vale_lo_medido_hace_poco(con, recursos_de):
    recientes = datetime.now(timezone.utc).isoformat()
    for clave, valor, cuando in (("disco.wsl.uso", 21, recientes), ("disco.wsl.libre", 745, recientes),
                                 ("disco.windows.uso", 79.5, recientes), ("disco.windows.libre", 195.4, recientes)):
        con.execute("INSERT INTO maquina (clave, valor, texto, unidad, medido_en) VALUES (?,?,'','',?)", (clave, valor, cuando))
    assert api.agentes(con)["discos"] == [{"nombre": "Windows (C)", "uso": 79.5, "libre_gb": 195}, {"nombre": "Linux", "uso": 21, "libre_gb": 745}]
    con.execute("UPDATE maquina SET medido_en = '2026-11-01T10:00:00+00:00'")
    assert api.agentes(con)["discos"] == []


A_REVISAR = f"{ABRIR} pulsar('atras'); pulsar('tab', 'inv'); pulsar('cosa', '2:2');"
PREGUNTAR = f"{A_REVISAR} pulsar('off', '2:2'); ver('mirando'); await pasa(); await pasa(); ver('pregunta');"
PLAN = {"ok": True, "lanzador": None, "uno": {"firma": "2:2", "otras": []}, "todo": None}


def test_apagar_pregunta_antes_y_manda_lo_que_se_confirmo():
    r = _ejecutar(f"{PREGUNTAR} REG.antes = REG.enviado.length; pulsar('si', 'uno'); await pasa(); await pasa(); ver('despues');",
                  respuesta={"ok": True, "apagado": True, "libres": [8802], "motivo": ""})
    assert r["plan"] == "/api/agentes/apagar?clave=2%3A2" and "Mirando qué" in r["vistas"]["mirando"]
    assert "¿Apagarlo?" in r["vistas"]["pregunta"] and "todo eso" not in r["vistas"]["pregunta"] and r["antes"] == 0
    assert r["enviado"] == [["/api/agentes/apagar", {"clave": "2:2", "todo": False, "firma": "2:2"}]]
    assert "Apagado. Quedó libre el puerto 8802." in r["vistas"]["despues"]


def test_decir_que_no_no_manda_nada():
    r = _ejecutar(f"{PREGUNTAR} pulsar('no'); ver('a');")
    assert r["enviado"] == [] and "¿Apagarlo?" not in r["vistas"]["a"]


def test_la_pregunta_dice_quien_lo_sostiene_y_todo_lo_que_caeria():
    plan = {"ok": True, "lanzador": MALO, "uno": {"firma": "2:2", "otras": [f"{MALO} :1"]},
            "todo": {"firma": "2:2 3:3", "otras": ["api :8803", MALO]}}
    r = _ejecutar(f"{PREGUNTAR} pulsar('si', 'todo'); await pasa();", plan=plan)
    p = r["vistas"]["pregunta"]
    assert "que puede volver a encenderlo" in p and "puede caer también" in p and "Todo eso es también: api :8803" in p
    assert "<img" not in p
    assert r["enviado"][0][1] == {"clave": "2:2", "todo": True, "firma": "2:2 3:3"}


def test_si_no_se_puede_se_dice_por_que_y_no_hay_boton_de_apagar():
    r = _ejecutar(PREGUNTAR, plan={"ok": False, "error": "Es de «Banco», que tiene puesto «no tocar nunca»."})
    assert "no tocar nunca" in r["vistas"]["pregunta"] and "data-si" not in r["vistas"]["pregunta"]


def test_si_al_confirmar_ya_era_otra_cosa_se_dice_y_sigue_ahi():
    r = _ejecutar(f"{PREGUNTAR} pulsar('si', 'uno'); await pasa(); await pasa(); ver('a');",
                  respuesta={"ok": False, "error": "Ha cambiado lo que se apagaría: míralo otra vez."})
    assert "Ha cambiado" in r["vistas"]["a"] and "8802" in r["vistas"]["a"]


def test_lo_de_nadie_se_puede_dejar_y_un_servicio_no_ofrece_apagarse():
    r = _ejecutar(f"{A_REVISAR} ver('nadie'); pulsar('queda', 'si'); await pasa(); await pasa();", respuesta={"ok": True})
    assert r["enviado"] == [["/api/agentes/quedarse", {"clave": "2:2", "si": True}]]
    datos = {**DATOS, "cosas": [_c("2:2", "hub-web", servicio="hub-web", apagable=False)]}
    assert "Apagar" not in _ejecutar(f"{A_REVISAR} ver('a');", datos=datos)["vistas"]["a"]


def test_una_ventana_sin_agente_enseña_la_lista():
    assert "Te esperan" in _ejecutar(f"{ABRIR} ver('a');", ventana="null")["vistas"]["a"]


# ── La ventanita (529) ───────────────────────────────────────────────────────


def test_la_ventanita_se_abre_sola_en_la_lista_y_su_tamaño_sale_de_lo_que_mide():
    r = _ejecutar("await pasa(); await pasa(); ver('medio'); pulsar('ir', '%2'); ver('una'); pulsar('atras');"
                  "window.innerWidth = 840; REG.estira(); pulsar('ir', '%2'); ver('grande'); window.innerHeight = 64; REG.estira(); ver('chico');",
                  sola=[420, 600])["vistas"]
    assert "Te esperan" in r["medio"] and "ag-dos" not in r["medio"]
    assert "Subagentes" in r["una"] and "Te esperan" not in r["una"]
    # Grande: la lista a un lado y el detalle al otro, sin «Todas» ni el pie dos veces.
    assert "Te esperan" in r["grande"] and "Subagentes" in r["grande"] and "data-atras" not in r["grande"]
    assert r["chico"].startswith('<div class="ag-chico">') and "RAM <b>41 %</b>" in r["chico"] and "CPU" not in r["chico"]
    # Los subagentes que trabajan de todas (hay uno parado), y no cuántas están libres (C-0619).
    assert "1 subagente trabajando" in r["chico"] and "</svg><b>1</b>" in r["chico"] and "libre" not in r["chico"]
    assert MALO not in "".join(r.values())


def test_los_botones_de_la_ventanita_la_estiran_y_abrir_una_ventana_va_al_hub():
    r = _ejecutar("await pasa(); await pasa(); pulsar('talla', 'chico'); const t = REG.talla; pulsar('ir', '%2');"
                  "oyentes.click({ preventDefault: () => { REG.parado = true; }, target: { closest: (s) => s === '[data-abre]' ? { getAttribute: () => '/trabajo?session=trabajo&ventana=2' } : null } }); REG.talla = t;",
                  sola=[420, 600])
    assert (r["talla"], r["va"], r["parado"]) == ([360, 100], "/trabajo?session=trabajo&ventana=2", True)


def test_en_trabajo_hay_un_boton_para_sacarla_y_otro_que_dice_todas():
    r = _ejecutar(f"{ABRIR} ver('una'); pulsar('atras'); ver('todas');")["vistas"]
    assert "</svg>Todas</button>" in r["una"] and "data-ventanita" in r["todas"] and "data-talla" not in r["todas"]


# ── Lo que le deja a Claude (530) ────────────────────────────────────────────


def test_dejarle_menos_maquina_a_claude_se_elige_y_se_manda():
    baja = "".join(["pulsar('deja', 'ram-');"] * 7 + ["pulsar('deja', 'hilos-');"] * 8)
    r = _ejecutar(f"{ABRIR} pulsar('atras'); ver('antes'); pulsar('deja', 'abrir'); ver('abre'); {baja} ver('elige'); pulsar('deja', 'guardar'); await pasa();",
                  respuesta={"ok": True})
    v = r["vistas"]
    assert "usa 4,9 GB · sin tope tuyo" in v["antes"]
    assert v["abre"].count("Sin tope") == 2 and "1 sesión queda fuera" in v["abre"]
    assert "32 GB" in v["elige"] and "16 de 24" in v["elige"]
    assert r["enviado"] == [["/api/agentes/reparto", {"ram_mb": 32768, "hilos": 16, "aunque": False}]]


def test_quitar_el_tope_es_subirlo_hasta_arriba_y_no_se_sale_de_los_limites():
    datos = {**DATOS, "reparto": {**DATOS["reparto"], "ram_mb": 39 * 1024, "hilos": 1, "hilos_ahora": 1}}
    sube = "pulsar('deja', 'ram+'); pulsar('deja', 'ram+'); pulsar('deja', 'hilos-');"
    r = _ejecutar(f"{ABRIR} pulsar('atras'); ver('antes'); pulsar('deja', 'abrir'); {sube} pulsar('deja', 'guardar'); await pasa();", datos, respuesta={"ok": True})
    assert "usa 4,9 de 39 GB · 1 de 24 hilos" in r["vistas"]["antes"]
    assert r["enviado"][0][1] == {"ram_mb": None, "hilos": 1, "aunque": False}


def test_si_ya_usan_mas_se_dice_y_hay_que_confirmarlo():
    r = _ejecutar(f"{ABRIR} pulsar('atras'); pulsar('deja', 'abrir'); pulsar('deja', 'ram-'); pulsar('deja', 'guardar'); await pasa(); ver('ojo'); pulsar('deja', 'aunque'); await pasa();",
                  respuesta={"ok": False, "confirma": True, "error": f"Ya usan más {MALO}"})
    assert "Ya usan más &lt;img" in r["vistas"]["ojo"] and "Ponerlo igual" in r["vistas"]["ojo"]
    assert [e[1]["aunque"] for e in r["enviado"]] == [False, True]


def test_sin_el_grupo_se_ofrece_si_se_puede_crear_y_si_no_se_dice_por_que():
    def ve(**r):
        return _ejecutar(f"{ABRIR} pulsar('atras'); ver('a');", {**DATOS, "reparto": {**DATOS["reparto"], "disponible": False, **r}})["vistas"]["a"]
    assert 'data-deja="abrir"' in ve(puede_crearse=True, motivo="") and "poniéndolo" not in ve(puede_crearse=True, ram_mb=4096, puesto=False)
    v = ve(puede_crearse=False, motivo=f"Falta {MALO}")
    assert "data-deja" not in v and "aquí no se le puede poner un tope" in v and "<img" not in v


def test_lo_que_aqui_no_se_puede_limitar_se_dice_y_no_se_ofrece():
    def abre(**r):
        return _ejecutar(f"{ABRIR} pulsar('atras'); pulsar('deja', 'abrir'); ver('a');", {**DATOS, "reparto": {**DATOS["reparto"], **r}})["vistas"]["a"]
    v = abre(puede_hilos=False)
    assert "no se pueden limitar los hilos" in v and "ram-" in v and "hilos-" not in v
    v = abre(ram_no="Esta máquina tiene 1,9 GB", fuera=2, por_ssh=2)
    assert "tiene 1,9 GB" in v and "ram-" not in v and "hilos-" in v and "2 sesiones abiertas por SSH no entran" in v and "fuera de este tope" not in v


def test_sin_un_grupo_que_limitar_no_se_ofrece():
    assert "data-deja" not in _ejecutar(f"{ABRIR} pulsar('atras'); ver('a');", {**DATOS, "reparto": {**DATOS["reparto"], "disponible": False}})["vistas"]["a"]


def test_voy_a_jugar_desde_la_ventanita():
    va = {"desde": "2026-12-23T20:00:00+00:00", "sigue": "", "cerrado": False, "se_quita_a": "2026-12-23T22:00:00+00:00", "hilos": 16}
    r = _ejecutar(f"{ABRIR} pulsar('atras'); ver('a'); pulsar('juego', 'si'); await pasa();", {**DATOS, "juego": {"puede": True, "puesto": None}})
    assert "Voy a jugar" in r["vistas"]["a"] and ["/api/juego", {"si": True}] in r["enviado"]
    assert "si no veo un juego" in _ejecutar(f"{ABRIR} pulsar('atras'); ver('a');", {**DATOS, "juego": {"puede": True, "puesto": va}})["vistas"]["a"]
