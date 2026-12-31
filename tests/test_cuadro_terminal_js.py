"""El cuadro de texto de la terminal, ejecutado contra un programa simulado (C-0639, 551).

Lo que aquí se mira es CUÁNDO sale el Enter: cada caso es una forma de mandar algo
que no se quería. El reloj es fingido —esperar tres segundos a que no pase nada
costaría tres segundos por caso—. Con programas y navegador de verdad,
`test_cuadro_terminal_navegador.py`.
"""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from arnes_js import script_estatico

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node no disponible")

ARNES = r"""
// ── un reloj que se adelanta solo ──
let AHORA = 0, serie = 0, pendientes = [];
const _luego = setImmediate;
globalThis.setTimeout = (f, ms = 0) => { pendientes.push({ id: ++serie, f, t: AHORA + ms }); return serie; };
globalThis.clearTimeout = (id) => { pendientes = pendientes.filter(p => p.id !== id); };
Date.now = () => AHORA;
async function pasar(ms) {
  const hasta = AHORA + ms;
  for (;;) {
    for (let i = 0; i < 4; i++) await new Promise(r => _luego(r));
    pendientes.sort((a, b) => a.t - b.t || a.id - b.id);
    if (!pendientes.length || pendientes[0].t > hasta) break;
    const p = pendientes.shift(); AHORA = p.t; p.f();
  }
  AHORA = hasta;
}
globalThis.window = globalThis;
globalThis.document = { activeElement: null };
globalThis.localStorage = { setItem(k, v) { R.guardado.push([k, v]); }, getItem() { return null; } };
const R = { salida: [], avisos: [], guardado: [], bajadas: [], consola: [] };
for (const m of ['log', 'warn', 'error']) { const f = console[m]; console['_' + m] = f; console[m] = (...a) => R.consola.push(a.map(String).join(' ')); }

function nodo() {
  const o = {};
  return { value: '', textContent: 'Enviar', style: {}, scrollHeight: 40, selectionStart: 0, selectionEnd: 0,
    addEventListener(ev, f) { (o[ev] ||= []).push(f); },
    disparar(ev) { (o[ev] || []).forEach(f => f({ preventDefault() {} })); },
    setSelectionRange(a, b) { this.selectionStart = a; this.selectionEnd = b; },
    setRangeText(t, a, b) { this.value = this.value.slice(0, a) + t + this.value.slice(b); this.selectionStart = this.selectionEnd = a + t.length; } };
}

// ── el programa de dentro: su pantalla, y qué contesta el servidor de él ──
const RAYA = '─'.repeat(40);
const P = { tipo: 'agente', caja: '', historia: ['● listo', ''], tarda: 20, mudo: false, resume: false,
            banderas: {}, panel: '%1' };
function pantalla() {
  if (P.tipo === 'shell') { const l = [...P.historia, '$ ' + P.caja]; return { l, y: l.length - 1, x: ('$ ' + P.caja).length }; }
  const caja = ('❯ ' + (P.resume && P.caja.length > 60 ? '[Pasted text #1 +3 lines]' : P.caja)).split('\n');
  const l = [...P.historia, RAYA, ...caja, RAYA, '  ? for shortcuts'];
  const y = P.historia.length + caja.length;
  return { l, y, x: l[y].length };
}
let vista = pantalla();
const pintar = () => setTimeout(() => { vista = pantalla(); }, P.tarda);
function recibe(d) {
  if (P.mudo) return;
  if (d === '\r') { P.historia.push((P.tipo === 'shell' ? '$ ' : '❯ ') + P.caja, '● vale', ''); P.caja = ''; }
  else P.caja += d;
  pintar();
}
const term = { rows: 30, buffer: { active: { baseY: 0, get cursorX() { return vista.x; }, get cursorY() { return vista.y; },
    getLine: (n) => ({ translateToString: (_, a = 0, b) => (vista.l[n] || '').slice(a, b) }) } },
  paste(d) { R.salida.push('pega:' + d); if (red) recibe(d); } };

let red = { id: 1 }, activa = '%1', alaVista;   // `alaVista`: lo que enseña tmux, si no es la activa
const texto = nodo(), boton = nodo();
const banderas = () => ({ panel: P.panel, agente: P.tipo === 'agente' ? 'claude' : null, listo: P.tipo === 'agente', conocido: true,
  pregunta: false, resumido: P.resume && P.caja.length > 60, clave: false, pantalla_completa: false, historial: null,
  renglon_max: null, ...P.banderas });
let preguntas = 0, alPreguntar = () => {};
__CUADRO__
const cuadro = HubCuadroTerminal({ term, texto, boton,
  ventana: () => activa, conexion: () => red,
  preguntar: async () => { preguntas++; alPreguntar(preguntas); return P.sinRespuesta ? null : banderas(); },
  aLaVista: async () => { R.vistas = (R.vistas || 0) + 1; return alaVista === undefined ? activa : alaVista; },
  mandar: (d) => { R.salida.push(d); recibe(d); },
  bajar: (n) => { R.bajadas.push(n); P.banderas.historial = null; },
  avisar: (dice, directo) => { if (dice) R.avisos.push([dice, !!directo]); } });
cuadro.seguirVentana();
const escribir = (t) => { texto.value = t; texto.selectionStart = texto.selectionEnd = t.length; texto.disparar('input'); };
const enviar = async (t, ms = 9000) => { if (t !== undefined) escribir(t); boton.disparar('click'); await pasar(ms); };
(async () => {
  try { __CASO__ } catch (e) { R.error = String(e && e.stack || e); }
  R.queda = texto.value; R.boton = boton.textContent;
  console._log(JSON.stringify(R));
})();
"""


def correr(tmp_path, caso: str) -> dict:
    guion = tmp_path / "caso.js"
    guion.write_text(ARNES.replace("__CUADRO__", script_estatico("cuadro-terminal.js")).replace("__CASO__", caso),
                     encoding="utf-8")
    r = subprocess.run(["node", str(guion)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    datos = json.loads(r.stdout.strip().splitlines()[-1])
    assert "error" not in datos, datos["error"]
    assert datos["guardado"] == [] and datos["consola"] == []   # lo escrito no se guarda ni se apunta, nunca
    assert datos["boton"] == "Enviar"
    return datos


# ── lo que sí sale ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("tipo,t", [
    ("agente", "hola, ¿qué tal?"),
    ("agente", "uno\n\ntres ¡ya!"),
    ("agente", "👍"),
    ("agente", "?!"),
    ("agente", "vale\n\n¿?"),
    ("shell", "echo hola"),
])
def test_un_mensaje_se_pega_se_ve_y_sale_con_su_enter(tmp_path, tipo, t):
    r = correr(tmp_path, f"P.tipo = {tipo!r}; vista = pantalla(); await enviar({json.dumps(t)});")
    assert r["salida"] == ["pega:" + t, "\r"]
    assert (r["queda"], r["avisos"]) == ("", [])


def test_uno_largo_que_claude_ensena_resumido_tambien_sale(tmp_path):
    """No se ve su texto, sino «[Pasted text #1 +3 lines]»: eso lo dice el servidor."""
    t = "palabra " * 30 + "fin"
    r = correr(tmp_path, f"P.resume = true; await enviar({t!r});")
    assert r["salida"] == ["pega:" + t, "\r"]
    assert (r["queda"], r["avisos"]) == ("", [])


def test_el_enter_espera_a_ver_el_texto_aunque_la_terminal_vaya_lenta(tmp_path):
    r = correr(tmp_path, """
      P.tarda = 1800; escribir('va lento'); boton.disparar('click');
      await pasar(1500); R.antes = [...R.salida];
      await pasar(9000);""")
    assert r["antes"] == ["pega:va lento"]
    assert r["salida"] == ["pega:va lento", "\r"]


def test_un_fin_de_pegado_dentro_del_texto_no_llega(tmp_path):
    """Dejaría lo de detrás como teclas sueltas, con su Enter (como `tmux.limpiar_pegado`)."""
    r = correr(tmp_path, r"await enviar('a\x1b[201~\x03b');")
    assert r["salida"] == ["pega:a[201~b", "\r"]
    assert r["queda"] == ""


# ── lo que no ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("tipo,banderas,t,dice,directo", [
    ("shell", {"clave": True, "renglon_max": 4095}, "secreto", "contraseña", True),
    ("shell", {"pantalla_completa": True}, "dd", "ocupa toda la pantalla", True),
    ("shell", {"conocido": False}, "status", "No conozco el programa", True),
    ("shell", {}, "uno\ndos", "cada renglón", False),
    ("shell", {"renglon_max": 4095}, "ñ" * 2048, "se cortaría", False),   # 4.096 bytes, 2.048 letras
    ("agente", {"pregunta": True, "listo": False}, "espera, no borres nada", "preguntando algo", False),
    ("agente", {"listo": False}, "hola", "No veo dónde escribirle a Claude", True),
])
def test_ante_algo_que_no_es_para_un_mensaje_no_sale_nada_y_lo_escrito_se_queda(
        tmp_path, tipo, banderas, t, dice, directo):
    r = correr(tmp_path, f"P.tipo = {tipo!r}; P.banderas = {json.dumps(banderas)}; vista = pantalla(); "
                         f"await enviar({json.dumps(t)});")
    assert r["salida"] == []
    assert r["queda"] == t
    assert len(r["avisos"]) == 1 and dice in r["avisos"][0][0] and r["avisos"][0][1] is directo


def test_un_renglon_que_justo_cabe_si_sale(tmp_path):
    r = correr(tmp_path, "P.tipo = 'shell'; P.banderas = { renglon_max: 4095 }; vista = pantalla(); "
                         "await enviar('ñ'.repeat(2047) + 'a');")
    assert r["salida"][-1] == "\r"


def test_si_el_servidor_no_sabe_que_hay_no_se_manda(tmp_path):
    r = correr(tmp_path, "P.sinRespuesta = true; await enviar('hola');")
    assert r["salida"] == [] and r["queda"] == "hola" and r["avisos"][0][1] is True


def test_si_tmux_renumero_las_ventanas_no_se_manda_a_la_que_ocupo_su_sitio(tmp_path):
    r = correr(tmp_path, "P.panel = '%9'; await enviar('hola');")
    assert r["salida"] == [] and r["queda"] == "hola"


def test_sin_verlo_escrito_no_hay_enter(tmp_path):
    """Una clave que pide la otra máquina por ssh no se nota desde aquí: no se
    ve lo pegado, y ahí se para."""
    r = correr(tmp_path, "P.tipo = 'shell'; P.mudo = true; vista = pantalla(); await enviar('secreto');")
    assert r["salida"] == ["pega:secreto"]
    assert r["queda"] == "secreto" and "no pulsé Enter" in r["avisos"][0][0]


MENU = """vista = { l: ['● Bash(rm)', RAYA, ' ¿Lo hago?', ' ❯ 1. Sí', '   2. No', '', ' Esc to cancel'], y: 0, x: 0 };
  while (vista.l.length < 29) vista.l.push('');
  vista.l.push('[work] 0:claude*  10:41'); P.mudo = true;
  P.banderas = { pregunta: true, listo: false };
  const cambia = (n, t) => setTimeout(() => { vista = { ...vista, l: vista.l.map((x, k) => (k === n ? t : x)) }; }, 700);
"""


def test_solo_signos_sin_verlos_no_hay_enter(tmp_path):
    """Valía cualquier cambio de la pantalla, y ésta cambia sola."""
    r = correr(tmp_path, """
      P.tipo = 'shell'; P.mudo = true; vista = pantalla(); escribir('?!'); boton.disparar('click');
      await pasar(500); vista = { l: [...vista.l, 'otra cosa'], y: vista.y + 1, x: 9 }; await pasar(9000);""")
    assert r["salida"] == ["pega:?!"]
    assert r["queda"] == "?!" and "no lo veo" in r["avisos"][0][0]


def test_con_un_menu_un_numero_suelto_va_sin_enter(tmp_path):
    r = correr(tmp_path, MENU + "cambia(2, ' ¿Y esto otro?'); await enviar('2');")
    assert r["salida"] == ["2"] and (r["queda"], r["avisos"]) == ("", [])


def test_un_numero_que_no_mueve_el_menu_no_se_da_por_enviado(tmp_path):
    """Un «9» con dos opciones. Que cambie la hora de la barra de tmux, o parpadee
    lo de encima del menú, no quiere decir que lo tomara."""
    r = correr(tmp_path, MENU + "cambia(29, '[work] 0:claude*  10:42'); cambia(0, '  Bash(rm)'); await enviar('9');")
    assert r["salida"] == ["9"]
    assert r["queda"] == "9" and "no cambió" in r["avisos"][0][0]


def test_si_se_corta_tras_mandar_el_numero_no_pide_repetirlo(tmp_path):
    """Ya salió: mandarlo otra vez contestaría la pregunta siguiente."""
    r = correr(tmp_path, MENU + "setTimeout(() => { red = {}; }, 100); const p = enviar('2'); await pasar(400); await p;")
    assert r["salida"] == ["2"]
    assert "Mira el menú antes" in r["avisos"][0][0] and "otra vez" not in r["avisos"][0][0]


def test_sin_menu_un_numero_es_un_mensaje_como_otro(tmp_path):
    r = correr(tmp_path, "await enviar('2');")
    assert r["salida"] == ["pega:2", "\r"]


def test_un_menu_que_se_abre_mientras_se_escribe_para_el_enter(tmp_path):
    """🔴 «espera, no borres nada» con su Enter daría permiso para borrar."""
    r = correr(tmp_path, "alPreguntar = (n) => { if (n === 2) P.banderas = { pregunta: true }; }; await enviar('espera');")
    assert r["salida"] == ["pega:espera"]
    assert r["queda"] == "espera" and "preguntando algo" in r["avisos"][0][0]


PINTA_UN_MENU = """vista = { l: [RAYA, '¿Borro todo?', '❯ 1. Sí', '  2. No', '', 'Esc to cancel'], y: 2, x: 0 };"""


@pytest.mark.parametrize("previo,t", [
    ("", "espera, no borres"),
    ("P.resume = true;", "palabra " * 30 + "fin"),
    ("", "👍"),
], ids=["texto", "resumido", "sólo signos"])
def test_un_menu_que_llega_mientras_contesta_el_servidor_para_el_enter(tmp_path, previo, t):
    """🔴 El servidor miró antes de que se abriera y dice que no hay nada; la
    terminal ya lo enseña. Entre esa respuesta y el Enter no se miraba."""
    r = correr(tmp_path, f"""{previo}
      alPreguntar = (n) => {{ if (n === (P.resume ? 3 : 2)) {PINTA_UN_MENU} }};
      await enviar({json.dumps(t)});""")
    assert r["salida"] == ["pega:" + t]
    assert r["queda"] == t and "no pulsé Enter" in r["avisos"][0][0]


# ── se escribe en lo que enseña tmux, no en lo que dice la pestaña ───────────

def test_si_la_terminal_ensena_otra_ventana_no_se_pega_nada(tmp_path):
    r = correr(tmp_path, "alaVista = '%7'; await enviar('hola');")
    assert r["salida"] == [] and r["queda"] == "hola" and "otra ventana" in r["avisos"][0][0]


def test_un_numero_tampoco_va_al_menu_de_otra_ventana(tmp_path):
    r = correr(tmp_path, MENU + "alaVista = '%7'; await enviar('1');")
    assert r["salida"] == [] and r["queda"] == "1"


def test_si_cambia_de_ventana_despues_de_pegar_no_hay_enter(tmp_path):
    r = correr(tmp_path, "alPreguntar = (n) => { if (n === 2) alaVista = '%7'; }; await enviar('hola');")
    assert r["salida"] == ["pega:hola"]
    assert r["queda"] == "hola" and "no pulsé Enter" in r["avisos"][0][0]


def test_si_no_se_sabe_que_ensena_la_terminal_no_se_manda(tmp_path):
    r = correr(tmp_path, "alaVista = null; await enviar('hola');")
    assert r["salida"] == [] and r["queda"] == "hola"


def test_si_el_agente_se_fue_y_quedo_una_shell_no_hay_enter(tmp_path):
    r = correr(tmp_path, "alPreguntar = (n) => { if (n === 2) P.banderas = { agente: null }; }; await enviar('rm algo');")
    assert "\r" not in r["salida"] and r["queda"] == "rm algo"


def test_un_corte_de_red_no_deja_un_enter_suelto_y_reintentar_no_lo_escribe_dos_veces(tmp_path):
    r = correr(tmp_path, """
      P.tarda = 300; escribir('hola'); boton.disparar('click');
      await pasar(100); red = null; await pasar(9000);
      R.cortado = [...R.salida]; R.quedaba = texto.value;
      red = { id: 2 }; await enviar();""")
    assert r["cortado"] == ["pega:hola"] and r["quedaba"] == "hola"
    assert r["salida"] == ["pega:hola", "\r"]
    assert r["queda"] == ""


def test_sin_conexion_no_se_intenta(tmp_path):
    r = correr(tmp_path, "red = null; await enviar('hola');")
    assert r["salida"] == [] and r["queda"] == "hola" and "no está conectada" in r["avisos"][0][0]


def test_con_el_historial_abierto_antes_se_baja_al_final(tmp_path):
    r = correr(tmp_path, "P.banderas = { historial: 60 }; await enviar('hola');")
    assert r["bajadas"] == [60] and r["salida"] == ["pega:hola", "\r"]


def test_dos_toques_en_enviar_mandan_una_vez(tmp_path):
    r = correr(tmp_path, "escribir('hola'); boton.disparar('click'); boton.disparar('click'); await pasar(9000);")
    assert r["salida"] == ["pega:hola", "\r"]


# ── editar lo que no llegó a salir ───────────────────────────────────────────

LENTA = "P.tipo = 'shell'; P.tarda = 3500; vista = pantalla(); await enviar('rm -rf build'); P.tarda = 20; R.uno = [...R.salida];"


def test_editar_lo_que_sigue_escrito_no_lo_pega_detras(tmp_path):
    """Se ejecutaba `rm -rf buildrm -rf build2`."""
    r = correr(tmp_path, LENTA + "await enviar('rm -rf build2');")
    assert r["uno"] == ["pega:rm -rf build"] == r["salida"]
    assert r["queda"] == "rm -rf build2"
    assert "sigue escrito" in r["avisos"][-1][0] and r["avisos"][-1][1] is True


def test_borrado_a_mano_lo_corregido_ya_sale(tmp_path):
    r = correr(tmp_path, LENTA + """await enviar('rm -rf build2');
      P.caja = ''; vista = pantalla(); await enviar();""")
    assert r["salida"][-2:] == ["pega:rm -rf build2", "\r"] and r["queda"] == ""
    assert r["salida"].count("\r") == 1


@pytest.mark.parametrize("otra_vez", ["ls -la", "ls -l"])
def test_lo_que_no_se_habia_visto_y_llega_a_la_vez_no_se_junta(tmp_path, otra_vez):
    """La shell tarda tanto que lo primero aparece después de mandar lo segundo."""
    r = correr(tmp_path, f"""
      P.tipo = 'shell'; P.tarda = 9000; vista = pantalla(); await enviar('ls -l', 4000); R.cuantos = R.salida.length;
      P.tarda = 5500; await enviar({otra_vez!r}, 9000); await enviar(undefined, 9000);""")
    assert r["cuantos"] == 1 and "\r" not in r["salida"]
    assert r["queda"] == otra_vez and "sigue escrito" in r["avisos"][-1][0]


# ── lo escrito es de su ventana ──────────────────────────────────────────────

def test_lo_que_se_escribe_mientras_se_envia_se_queda(tmp_path):
    r = correr(tmp_path, """
      P.tarda = 400; escribir('primero'); boton.disparar('click'); await pasar(200);
      escribir('primero y otra cosa'); await pasar(9000);""")
    assert r["salida"] == ["pega:primero", "\r"]
    assert r["queda"] == "y otra cosa"


def test_a_media_palabra_lo_enviado_se_quita_al_acabarla(tmp_path):
    r = correr(tmp_path, """
      escribir('hola'); texto.disparar('compositionstart'); boton.disparar('click'); await pasar(5000);
      R.durante = texto.value; texto.disparar('compositionend'); await pasar(10);""")
    assert (r["durante"], r["queda"]) == ("hola", "")


def test_cada_ventana_tiene_su_borrador(tmp_path):
    r = correr(tmp_path, """
      escribir('para la uno'); activa = '%2'; cuadro.seguirVentana(); R.dos = texto.value;
      escribir('para la dos'); activa = '%1'; cuadro.seguirVentana(); R.uno = texto.value;
      activa = '%2'; cuadro.seguirVentana();""")
    assert (r["dos"], r["uno"], r["queda"]) == ("", "para la uno", "para la dos")


def test_cambiar_de_ventana_a_medias_no_le_da_el_enter_a_la_otra(tmp_path):
    r = correr(tmp_path, """
      P.tarda = 400; escribir('para la uno'); boton.disparar('click'); await pasar(200);
      activa = '%2'; cuadro.seguirVentana(); await pasar(9000); R.dos = texto.value;
      activa = '%1'; cuadro.seguirVentana();""")
    assert r["salida"] == ["pega:para la uno"]
    assert r["dos"] == "" and r["queda"] == "para la uno"


def test_lo_escrito_antes_de_saber_la_ventana_es_de_ella(tmp_path):
    r = correr(tmp_path, """
      activa = null; cuadro.seguirVentana(); escribir('pronto'); await enviar(undefined, 500);
      R.sinSaber = [...R.salida]; activa = '%1'; cuadro.seguirVentana();""")
    assert r["sinSaber"] == [] and r["queda"] == "pronto"


def test_lo_dictado_entra_en_el_cursor_y_separado(tmp_path):
    r = correr(tmp_path, "escribir('hola'); cuadro.insertar('qué tal');")
    assert r["queda"] == "hola qué tal" and r["salida"] == []
