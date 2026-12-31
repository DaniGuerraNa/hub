"""La pantalla del organigrama, ejecutando su JavaScript (C-0603, 531)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from hub import api

GUION = Path(api.__file__).parent / "static" / "equipos.js"
S = [f"{x * 8}-0000-4000-8000-{x * 12}" for x in "abcd"]


def _abierta(nombre, **mas):
    return {"nombre": nombre, "sin_apodo": nombre, "tema": nombre, "proyecto": "hub", "estado": "libre", "tmux": "t", "ventana_idx": 0, "ram_mb": 512, "activos": 0, **mas}


def _fila(equipo, lider=False):
    return {"equipo": equipo, "lider": lider, "rol": "", "nombre": "", "apodo": "", "ram_mb": None, "blando": None, "duro": None}


DATOS = {
    "version": "v1", "ram_total_mb": 32768, "recados": [], "vedadas": [], "cumplir": "no", "semana": 41, "avisa": False, "cupo": {"vale": False}, "pc": {"total": 64512, "windows": 32768, "linux": 4096, "reservada": 6144, "libre": 21504, "cabe": 28672, "le_dejas": 32768}, "vigila": {"modo": "avisar", "cierres": [{"id": 1, "cuando": "2026-12-23T20:00:00+00:00", "sesion": S[1], "que": "vite :5173", "mb": 3072, "usaba_mb": 9216, "limite_mb": 8192, "motivo": "limite", "hecho": 1}]}, "limites": {"general": [None, 80], "chat": {S[3]: [60, 65]}, "equipos": {}}, "tomado_en": "",
    "equipos": [{"id": "p", "nombre": "Pagos", "icono": "bolsa", "color": 0, "prioridad": 3, "ram_mb": 8192},
                {"id": "w", "nombre": "Web", "icono": "nube", "color": 1, "prioridad": 2, "ram_mb": None}],
    "sesiones": {S[0]: _fila("p", True), S[1]: _fila("p"), S[2]: _fila("w", True)},
    "habla": [[f"s:{S[1]}", f"s:{S[2]}"]],
    "abiertas": {S[0]: _abierta("api"), S[1]: _abierta("<img src=x>", activos=3), S[3]: _abierta("suelta")},
    "juego": {"puede": True, "puesto": None},
    "reparto": {"ram_mb": 32768, "hilos": 16, "hilos_ahora": 16, "disponible": True, "usa_mb": 9000, "maximo_mb": 40960, "maximo_hilos": 24, "minimo_mb": 4096, "fuera": 0, "puesto": True},
}

ARNES = r"""
const REG = { enviado: [], vistas: {} }, oye = {};
let vistoUltimo = null;
const el = (mas = {}) => ({ innerHTML: '', textContent: '', hidden: false, style: {}, dataset: {}, scrollTop: 0, offsetHeight: 300, classList: { toggle() {}, add() {}, remove() {}, contains: () => false }, remove() {}, append() {}, ...mas });
const lienzo = el({ clientWidth: 1300, clientHeight: 800 }), dice = el(), otros = { '[data-plegar]': el(), '[data-recados]': el() };
const caja = { querySelector: (s) => s === '.eq-lienzo' ? lienzo : s === '.eq-dice' ? dice : otros[s] || null, querySelectorAll: () => [], contains: () => false,
  addEventListener: (e, f) => { oye[e] = f; } };
global.document = { getElementById: () => caja, activeElement: null };
global.localStorage = { getItem: () => null, setItem() {} };
let datos = DATOS, sondeo;
global.window = { addEventListener() {}, HubSondeo: { cada: (f) => { sondeo = f; } }, HubUI: { confirmar: async () => true } };
global.fetch = async (url, o) => {
  if (!o) return { ok: true, json: async () => JSON.parse(JSON.stringify(datos)) };
  REG.enviado.push([url, JSON.parse(o.body)]);
  return { ok: true, json: async () => RESPUESTAS.shift() || { ok: true, version: 'v' + (REG.enviado.length + 1) } };
};
const pasa = async () => { for (let i = 0; i < 8; i++) await new Promise((r) => setImmediate(r)); };
/* Un clic en algo que lleva ese `data-…`; `enPop`, dentro de la ventanita. */
const pulsa = async (clave, valor = '', enPop = true) => {
  const b = { dataset: { [clave.replace(/-(.)/g, (_, c) => c.toUpperCase())]: valor } };
  oye.click({ target: { closest: (s) => s === `[data-${clave}]` ? b : s === '.eq-pop' && enPop ? {} : null } }); await pasa(); };
const ver = (n) => { REG.vistas[n] = lienzo.innerHTML; };
"""


def _ejecutar(pasos: str, datos=DATOS, respuestas=()) -> dict:
    if not shutil.which("node"):
        pytest.skip("sin node")
    codigo = (f"const DATOS = {json.dumps(datos)}, RESPUESTAS = {json.dumps(list(respuestas))}, S = {json.dumps(S)};\n{ARNES}\n" + GUION.read_text(encoding="utf-8")
              + f"\n(async () => {{ await pasa(); {pasos}; REG.dice = dice.innerHTML; process.stdout.write(JSON.stringify(REG)); }})();")
    r = subprocess.run(["node", "-e", codigo], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def test_pinta_lo_que_hay_y_no_se_cree_los_nombres():
    v = _ejecutar("ver('a')")["vistas"]["a"]
    assert "<img src=x>" not in v and "&lt;img src=x&gt;" in v
    assert "Pagos" in v and "1 de 8 GB" in v and "1,5 de 32 GB · 16 hilos" in v and "Repartiendo" in v and "Apagada" not in v
    assert v.count('class="eq-linea"') == 1 and 'eq-pt cerrada' in v, "la que está cerrada conserva su sitio"
    assert v.count("eq-nodo suelta") == 1


def test_cada_sesion_dice_lo_que_usa_y_lo_que_le_toca():
    datos = json.loads(json.dumps(DATOS))
    datos["equipos"][0]["ram_mb"] = None
    datos["abiertas"][S[0]].update(ram_mb=5734, toca_mb=10240)
    datos["abiertas"][S[1]].update(ram_mb=512, toca_mb=None)
    v = _ejecutar("ver('a')", datos)["vistas"]["a"]
    assert ">5,6 de 10 GB</span>" in v and ">0,5 GB</span>" in v, "la que está parada no tiene parte"
    assert "6,1 de 10 GB</div>" in v, "y su equipo, la suma"


def test_un_cambio_manda_la_estructura_entera_y_deshacer_la_de_antes():
    r = _ejecutar("await pulsa('n', 's' + S[1], false); await pulsa('rol', 'Pruebas'); await pulsa('deshacer', '', false)")
    (url, uno), (_, dos) = r["enviado"]
    assert url == "/api/equipos" and uno["version"] == "v1" and dos["version"] == "v2"
    assert uno["sesiones"][S[1]]["rol"] == "Pruebas" and dos["sesiones"][S[1]]["rol"] == ""
    assert uno["equipos"][0] == DATOS["equipos"][0] and uno["habla"] == dos["habla"] == DATOS["habla"]
    assert uno["sesiones"][S[1]]["nombre"] == "<img src=x>"


def test_si_el_hub_dice_que_no_se_vuelve_a_lo_suyo_y_se_dice():
    r = _ejecutar("await pulsa('n', 's' + S[1], false); await pulsa('rol', 'Pruebas'); ver('b')", respuestas=[{"ok": False, "error": "Cambió en otra ventana."}])
    assert "Cambió en otra ventana." in r["dice"] and "Deshacer" not in r["dice"] and "Pruebas ·" not in r["vistas"]["b"]


def test_el_lider_no_se_saca_sin_elegir_otro():
    r = _ejecutar("await pulsa('n', 's' + S[0], false); await pulsa('equipo', 'w')")
    assert r["enviado"] == [] and "Elige antes otro líder" in r["dice"]


def test_un_equipo_nuevo_nace_con_ella_de_lider():
    r = _ejecutar("await pulsa('n', 's' + S[3], false); await pulsa('equipo', '+')")
    d = r["enviado"][0][1]
    nuevo = d["equipos"][2]
    assert nuevo["nombre"] == "suelta" and d["sesiones"][S[3]]["equipo"] == nuevo["id"] and d["sesiones"][S[3]]["lider"] is True


def test_al_irse_la_ultima_el_equipo_se_va_y_sus_conexiones_tambien():
    r = _ejecutar("await pulsa('n', 's' + S[2], false); await pulsa('equipo', '')")
    d = r["enviado"][0][1]
    assert [e["id"] for e in d["equipos"]] == ["p"] and d["habla"] == []


def test_conectar_en_los_dos_sentidos_y_quitar():
    k = f"{S[1]}>s{S[2]}"
    r = _ejecutar(f"await pulsa('l', 's{k}', false); await pulsa('dir', 'dos'); await pulsa('corta', 's{k}')")
    assert [len(d["habla"]) for _, d in r["enviado"]] == [2, 0]


def test_la_ram_de_una_sesion_no_pasa_de_la_de_su_equipo():
    mas = "await pulsa('paso', 'se+'); " * 9
    r = _ejecutar(f"await pulsa('n', 's' + S[1], false); {mas}")
    assert [d["sesiones"][S[1]]["ram_mb"] for _, d in r["enviado"]] == [1024 * i for i in range(1, 9)] and "no tiene más RAM" in r["dice"]


def test_bajar_un_limite_del_todo_lo_quita_y_el_blando_no_pasa_del_duro():
    r = _ejecutar("await pulsa('n', 's' + S[1], false); await pulsa('paso', 'duro+'); await pulsa('paso', 'duro-'); await pulsa('paso', 'blando+'); " + "await pulsa('paso', 'blando-'); " * 12
                  + "await pulsa('paso', 'duro+'); await pulsa('paso', 'blando+'); await pulsa('paso', 'blando+'); await pulsa('paso', 'blando+')")
    f = [d["sesiones"][S[1]] for _, d in r["enviado"]]
    assert None in [x["blando"] for x in f[3:]]
    assert (f[-1]["blando"], f[-1]["duro"]) == (70, 70)


def test_el_tope_total_y_si_le_hacen_caso_van_por_su_puerta():
    r = _ejecutar("await pulsa('cima', '', false); await pulsa('paso', 'deja-ram-'); await pulsa('deja', 'si'); await pulsa('cima', '', false); await pulsa('cumplir', 'aplica')",
                  respuestas=[{"ok": True}, {"ok": True}])
    assert r["enviado"] == [["/api/agentes/reparto", {"ram_mb": 31744, "hilos": 16, "aunque": False}], ["/api/equipos/cumplir", {"modo": "aplica"}]]


def test_una_sesion_que_se_abre_aparece_sola_y_la_que_se_cierra_se_va():
    r = _ejecutar("datos = JSON.parse(JSON.stringify(DATOS)); const s = datos.abiertas[S[3]]; delete datos.abiertas[S[3]]; await sondeo(); ver('sin');"
                  " datos.abiertas[S[3]] = s; await sondeo(); ver('con')")
    assert "eq-nodo suelta" not in r["vistas"]["sin"] and "eq-nodo suelta" in r["vistas"]["con"]


def test_si_el_hub_se_cae_al_guardar_lo_que_no_se_guardo_no_se_queda_pintado():
    r = _ejecutar("const f = global.fetch; await pulsa('n', 's' + S[1], false); global.fetch = async () => { throw new Error('caído'); };"
                  " await pulsa('rol', 'Pruebas'); global.fetch = f; await sondeo(); await pasa(); await pulsa('cierra'); ver('b')")
    assert "Pruebas" not in r["vistas"]["b"]


def test_una_lectura_pedida_antes_de_un_cambio_no_lo_pisa():
    r = _ejecutar("const f = global.fetch; let suelta; global.fetch = (u, o) => o ? f(u, o) : new Promise((r) => { suelta = () => r(f(u)); });"
                  " const lee = sondeo(); await pulsa('n', 's' + S[1], false); await pulsa('rol', 'Pruebas'); suelta(); await lee; await pulsa('cierra'); ver('b')")
    assert "Pruebas" in r["vistas"]["b"]


def test_si_sobra_ram_repartida_se_dice():
    r = _ejecutar("await pulsa('cima', '', false); ver('b')", datos={**DATOS, "ram_total_mb": 4096})
    assert "Sobran 4 GB" in r["vistas"]["b"]


def test_un_cambio_en_la_cola_no_se_pierde_al_encenderlo():
    r = _ejecutar("const f = global.fetch, abre = []; global.fetch = (u, o) => o && u === '/api/equipos' ? new Promise((r) => { abre.push(() => r(f(u, o))); }) : f(u, o);"
                  " await pulsa('n', 's' + S[1], false); await pulsa('rol', 'Diseño'); await pulsa('rol', 'Pruebas'); await pulsa('cima', '', false); await pulsa('cumplir', 'observa');"
                  " abre[0](); await pasa(); await pasa(); abre[1](); await pasa()")
    assert [d["sesiones"][S[1]]["rol"] for u, d in r["enviado"] if u == "/api/equipos"] == ["Diseño", "Pruebas"]


ESCRIBE = "const escribe = async (v) => { oye.change({ target: { value: v, dataset: { apodo: '' } } }); await pasa(); };"


def test_se_le_cambia_el_nombre_a_una_sesion_ahi_mismo_y_vacio_vuelve_al_que_tenia():
    r = _ejecutar(ESCRIBE + "await pulsa('n', 's' + S[3], false); ver('a'); await escribe('Mi <b>sesión</b>'); ver('b'); await escribe(''); ver('c')")
    uno, dos = (d["sesiones"][S[3]] for _, d in r["enviado"])
    assert 'data-apodo value="suelta"' in r["vistas"]["a"]
    assert (uno["apodo"], uno["nombre"], dos["apodo"]) == ("Mi <b>sesión</b>", "suelta", "")
    assert "Mi &lt;b&gt;sesión" in r["vistas"]["b"] and "<b>sesión" not in r["vistas"]["b"]
    assert 'data-apodo value="suelta"' in r["vistas"]["c"] and "Vuelve a llamarse suelta" in r["dice"]


def test_dejar_el_nombre_como_estaba_no_guarda_nada():
    assert _ejecutar(ESCRIBE + "await pulsa('n', 's' + S[3], false); await escribe(' suelta ')")["enviado"] == []


def test_el_nombre_se_deshace_y_se_pinta_en_su_equipo():
    r = _ejecutar(ESCRIBE + "await pulsa('n', 's' + S[1], false); await escribe('Cobros'); await pulsa('cierra'); ver('b'); await pulsa('deshacer', '', false); ver('c')")
    assert "Cobros" in r["vistas"]["b"] and "Cobros" not in r["vistas"]["c"]


def test_escape_a_medio_escribir_un_nombre_no_revienta_ni_guarda():
    assert _ejecutar(ESCRIBE + "await pulsa('n', 's' + S[3], false); await pulsa('cierra'); await escribe('Otro')")["enviado"] == []


def test_el_limite_de_todas_se_pone_en_coordinacion_y_el_blando_no_pasa_del_duro():
    r = _ejecutar("await pulsa('cima', '', false); ver('a'); await pulsa('paso', 'sem-duro-'); await pulsa('paso', 'sem-blando+'); await pulsa('avisa', 'si'); await pulsa('avisa', 'no')")
    assert r["enviado"] == [["/api/semana", {"blando": None, "duro": 75}], ["/api/semana", {"blando": 60, "duro": 75}], ["/api/semana", {"avisa": True}], ["/api/semana", {"avisa": False}]]
    assert "Va en 41 %" in r["vistas"]["a"] and "Ninguna se entera" in r["vistas"]["a"]


def test_en_una_sesion_se_ve_el_de_todas_y_el_que_se_dijo_en_su_chat():
    r = _ejecutar("await pulsa('n', 's' + S[3], false); ver('a')")["vistas"]["a"]
    assert "El de todas: 80 %" in r and "le dijiste blando 60 % y duro 65 %" in r and "Aún no se le dice" in r


def test_encender_el_aviso_de_la_semana_no_se_lleva_un_cambio_que_espera():
    r = _ejecutar("const f = global.fetch, abre = []; global.fetch = (u, o) => o && u === '/api/semana' ? new Promise((r) => { abre.push(() => r(f(u, o))); }) : f(u, o);"
                  " await pulsa('cima', '', false); await pulsa('avisa', 'si'); await pulsa('cierra'); await pulsa('n', 's' + S[1], false); await pulsa('rol', 'Pruebas'); abre[0](); await pasa(); await pasa()")
    assert [d["sesiones"][S[1]]["rol"] for u, d in r["enviado"] if u == "/api/equipos"] == ["Pruebas"]


def test_se_elige_que_pasa_al_pasarse_de_ram_y_se_ve_lo_que_cerro():
    r = _ejecutar("await pulsa('cima', '', false); ver('a'); await pulsa('vigila', 'cerrar'); await pulsa('vigila', 'cerrar'); ver('b')")
    assert r["enviado"] == [["/api/vigilancia", {"modo": "cerrar"}]]
    assert "Cerró vite :5173 (3 GB)" in r["vistas"]["a"] and "iba en 9 GB de 8 GB" in r["vistas"]["a"] and "No se cierra nada" in r["vistas"]["a"] and "falta para las demás" in r["vistas"]["b"]


def test_la_coordinacion_solo_dice_apagada_si_no_hace_nada():
    # Repartir y hacer caso al organigrama se encienden aparte (C-0620).
    dice = lambda **k: _ejecutar("ver('v')", {**DATOS, **k})["vistas"]["v"]
    quieta = {**DATOS["vigila"], "modo": "apagado"}
    assert "Apagada" in dice(vigila=quieta) and "Sólo avisa" in dice(vigila=quieta, cumplir="observa")
    assert "A medias" in dice(cumplir="a medias") and "Repartiendo" in dice(cumplir="aplica")


def test_en_coordinacion_se_ve_la_memoria_de_la_pc_entera_y_lo_reservado_aparte():
    v = _ejecutar("await pulsa('cima', '', false); ver('a')")["vistas"]["a"]
    assert "Reservada por Linux, sin usar" in v and "6 GB" in v and "Ahora caben unos 28 GB para Claude de los 32 GB" in v


def test_los_subagentes_son_informacion_y_se_elige_si_frenar_al_que_no_cabe():
    r = _ejecutar("await pulsa('cima', '', false); ver('a'); await pulsa('cupo', 'si'); ver('b')")
    assert [d for u, d in r["enviado"] if u == "/api/cupo"] == [{"avisa": True}]
    assert "aunque no quede memoria" in r["vistas"]["a"] and "No hay un número máximo" in r["vistas"]["b"] and "cup-" not in r["vistas"]["b"]
    assert "con lo que abren" in r["vistas"]["a"]


def test_voy_a_jugar_se_enciende_se_ve_a_quien_sigue_y_se_quita():
    r = _ejecutar("await pulsa('cima', '', false); ver('a'); await pulsa('juego', 'si')")
    assert [d for u, d in r["enviado"] if u == "/api/juego"] == [{"si": True}]
    assert 'data-juego="si"' in r["vistas"]["a"] and "No cierra nada" in r["vistas"]["a"]
    va = {"desde": "2026-12-23T20:00:00+00:00", "sigue": "<b>x", "cerrado": False, "se_quita_a": "2026-12-23T22:00:00+00:00", "hilos": 16}
    r = _ejecutar("await pulsa('cima', '', false); ver('a')", {**DATOS, "juego": {"puede": False, "puesto": va}})
    assert "Sigo a &lt;b&gt;x" in r["vistas"]["a"] and 'data-juego="no"' in r["vistas"]["a"], "quitarlo siempre se puede"
    assert "data-juego" not in _ejecutar("await pulsa('cima', '', false); ver('a')", {**DATOS, "juego": {"puede": False, "puesto": None}})["vistas"]["a"]


def test_se_elige_si_se_paran_al_reiniciarse_la_semana():
    r = _ejecutar("await pulsa('cima', '', false); ver('a'); await pulsa('paran', 'no'); await pulsa('paran', 'si')")
    assert 'data-paran="no" aria-pressed="true"' in r["vistas"]["a"] and r["enviado"] == [["/api/semana", {"parar": True}]]


def test_el_tope_se_ofrece_aunque_nadie_lo_haya_puesto_y_si_no_se_puede_se_dice():
    def ve(**r):
        return _ejecutar("await pulsa('cima', '', false); ver('a')", {**DATOS, "reparto": {**DATOS["reparto"], "disponible": False, **r}})["vistas"]["a"]
    assert "Lo que le dejas a Claude" in ve(puede_crearse=True, motivo="") and "deja-ram" in ve(puede_crearse=True, motivo="")
    v = ve(puede_crearse=False, motivo="Aquí no se puede: <b>falta algo")
    assert "Aquí no se puede: &lt;b&gt;falta algo" in v and "deja-ram" not in v
    v = ve(puede_crearse=True, motivo="", ram_no="Tiene <b>1,9", puede_hilos=True)
    assert "Tiene &lt;b&gt;1,9" in v and "deja-ram" not in v and "deja-hilos" in v
    v = ve(puede_crearse=True, motivo="", ram_no="", puede_hilos=False)
    assert "no se pueden limitar los hilos" in v and "deja-ram" in v and "deja-hilos" not in v and "aparta memoria para tu juego; el procesador no" in v
    assert "Lo que le dejas a Claude" not in ve(), "una página abierta contra un hub anterior"


def test_jugar_no_promete_hilos_donde_no_se_pueden_limitar():
    va = {"desde": "2026-12-23T20:00:00+00:00", "sigue": "", "cerrado": False, "se_quita_a": "2026-12-23T22:00:00+00:00"}
    def ve(motivo="", **p):
        return _ejecutar("await pulsa('cima', '', false); ver('a')", {**DATOS, "reparto": {**DATOS["reparto"], "motivo": motivo}, "juego": {"puede": True, "puesto": {**va, **p} if p else None}})["vistas"]["a"]
    assert "Claude no pasa de 8 hilos" in ve(hilos=8) and "deja parte del procesador" in ve()
    assert "hilos y sus partes" not in ve(hilos=None) and "el procesador no se le puede limitar aquí" in ve(hilos=None)
    assert "deja parte del procesador" not in ve(motivo="Falta algo") and "Voy a jugar" in ve(motivo="Falta algo")


def test_sin_la_cifra_de_la_semana_no_se_dice_que_las_sesiones_se_enteran():
    def ve(**k):
        d = {**DATOS, "avisa": True, **k}
        return _ejecutar("await pulsa('cima', '', false); ver('a')", d)["vistas"]["a"], _ejecutar("await pulsa('n', 's' + S[3], false); ver('b')", d)["vistas"]["b"]
    con, suya = ve()
    assert "Aún no se le dice" not in suya
    assert "Cada una sabe cuánto lleva" in con and "Va en 41 %" in con
    sin, sesion = ve(semana=None)
    assert "Sin cifra" in sin and "todavía no se enteran" in sin and "Cada una sabe" not in sin and "En cuanto haya cifra" in sin and "falta la cifra de tu semana" in sesion
