"""El menú del modelo del dictado, ejecutando su JavaScript (regla dura 11, C-0313).

Lo que promete: cerrado no pregunta nada (nvidia-smi cuesta), al abrirse
pinta lo que dice el hub, y elegir manda el modelo y repinta con la respuesta.
"""

from __future__ import annotations

from arnes_js import ejecutar, script_estatico

GUION = script_estatico("modelo-dictado.js")

ESTADO = {"eleccion": "large-v3-turbo", "selector": True, "motivo": "",
          "modelos": [{"modelo": "small", "nombre": "Ligero (small)", "disponible": True},
                      {"modelo": "large-v3-turbo", "nombre": "Preciso (turbo, en la GPU)", "disponible": True},
                      {"modelo": "apagado", "nombre": "Apagado (por la CPU, más lento)", "disponible": True}],
          "cargado": {"modelo": "large-v3-turbo", "dispositivo": "cuda"},
          "gpu": {"usada_mb": 3947, "total_mb": 12282}}

ABRIR = """
  const m = document.querySelectorAll('[data-modelo-dictado]')[0];
  m.open = true;
  m.disparar('toggle');
  setTimeout(() => {
    registro.nota = m.querySelector('[data-md-nota]').textContent;
    registro.resumen = m.querySelector('[data-md-resumen]').textContent;
  }, 10);
"""

ELEGIR = """
  const m = document.querySelectorAll('[data-modelo-dictado]')[0];
  m.disparar('click', { target: { closest: () => ({ dataset: { mdModelo: 'apagado' }, disabled: false }) } });
  setTimeout(() => { registro.nota = m.querySelector('[data-md-nota]').textContent; }, 10);
"""


def test_cerrado_solo_pregunta_lo_elegido_para_el_rotulo(tmp_path):
    r = ejecutar(GUION, tmp_path, respuestas={"GET /api/voz/estado?solo": {"eleccion": "apagado", "selector": True}},
                 accion="""setTimeout(() => { registro.resumen = document.querySelectorAll('[data-modelo-dictado]')[0]
                     .querySelector('[data-md-resumen]').textContent; }, 10);""")
    assert r["errores"] == []
    assert [p for p in r["peticiones"] if "/api/voz" in str(p)] == ["/api/voz/estado?solo=eleccion"]
    assert r["resumen"] == "Dictado: apagado"


def test_al_abrirse_pinta_lo_cargado_y_la_memoria_de_la_gpu(tmp_path):
    r = ejecutar(GUION, tmp_path, accion=ABRIR, respuestas={"GET /api/voz/estado": ESTADO})
    assert r["errores"] == []
    assert "/api/voz/estado?gpu=1" in r["peticiones"]
    assert r["nota"] == "En memoria: turbo en la GPU. GPU: 3,9 de 12,0 GB en uso."
    assert r["resumen"] == "Dictado: turbo"


def test_elegir_manda_el_modelo_y_repinta_con_lo_que_contesta(tmp_path):
    apagado = {**ESTADO, "ok": True, "eleccion": "apagado", "cargado": None}
    r = ejecutar(GUION, tmp_path, accion=ELEGIR, respuestas={"POST /api/voz/modelo": apagado})
    assert r["errores"] == []
    assert {"url": "/api/voz/modelo", "metodo": "POST", "cuerpo": "modelo=apagado"} in r["enviados"]
    assert r["nota"].startswith("Apagado: cada frase se transcribe en la CPU")


def test_si_no_se_puede_cambiar_dice_por_que(tmp_path):
    r = ejecutar(GUION, tmp_path, accion=ELEGIR, respuestas={
        "POST /api/voz/modelo": {"ok": False, "error": "no se pudo cargar Preciso (turbo, en la GPU)"},
        "GET /api/voz/estado": ESTADO})
    assert r["errores"] == []
    assert r["nota"] == "no se pudo cargar Preciso (turbo, en la GPU)"


def test_junto_al_microfono_lo_elegido_va_al_titulo_y_no_borra_la_flecha(tmp_path):
    """La forma `flecha` (C-0480) es un icono: escribir el rótulo en su texto
    borraba el SVG. Lo elegido va al `title` y al `aria-label`."""
    r = ejecutar(GUION, tmp_path, respuestas={"GET /api/voz/estado?solo": {"eleccion": "large-v3-turbo", "selector": True}},
                 previo="""
      const m = document.querySelectorAll('[data-modelo-dictado]')[0];
      m.dataset.mdForma = 'flecha';
      const s = m.querySelector('[data-md-resumen]');
      s.textContent = '<svg flecha>';
      s.attrs = {}; s.setAttribute = (k, v) => { s.attrs[k] = v; };
    """, accion="""setTimeout(() => {
      const s = document.querySelectorAll('[data-modelo-dictado]')[0].querySelector('[data-md-resumen]');
      registro.resumen = [s.textContent, s.title, s.attrs['aria-label']]; }, 10);""")
    assert r["errores"] == []
    assert r["resumen"] == ["<svg flecha>", "Modelo del dictado: turbo", "Modelo del dictado: turbo"]


# ── Un modelo sin descargar se baja desde el menú (C-0505) ──────────────────

SIN_TURBO = {**ESTADO, "eleccion": "small", "mirado": True, "descarga": None,
             "cargado": {"modelo": "small", "dispositivo": "cuda"},
             "modelos": [{"modelo": "small", "nombre": "Ligero (small)", "disponible": True,
                          "tamano": 486212372, "solo_gpu": False},
                         {"modelo": "large-v3-turbo", "nombre": "Preciso (turbo, en la GPU)",
                          "disponible": False, "tamano": 1621665983, "solo_gpu": True},
                         {"modelo": "apagado", "nombre": "Apagado (por la CPU, más lento)", "disponible": True}]}

# Lo que se añade a las opciones, en orden: `appendChild` del arnés no guarda nada.
HIJOS = """
  const m = document.querySelectorAll('[data-modelo-dictado]')[0];
  const caja = m.querySelector('[data-md-opciones]');
  registro.hijos = [];
  caja.appendChild = (h) => registro.hijos.push(h);
"""

VER_HIJOS = """
  const m = document.querySelectorAll('[data-modelo-dictado]')[0];
  m.open = true;
  m.disparar('toggle');
  setTimeout(() => {
    registro.vistos = registro.hijos.map(h => [h.textContent, !!h.disabled, h.dataset.mdDescargar || null]);
    registro.nota = m.querySelector('[data-md-nota]').textContent;
  }, 10);
"""


def test_sin_descargar_se_lee_y_trae_su_boton_de_descargar_con_lo_que_pesa(tmp_path):
    r = ejecutar(GUION, tmp_path, previo=HIJOS, accion=VER_HIJOS,
                 respuestas={"GET /api/voz/estado": SIN_TURBO})
    assert r["errores"] == []
    assert ["Preciso (turbo, en la GPU) — sin descargar", True, None] in r["vistos"]
    assert ["↓ Descargar (≈1,6 GB)", False, "large-v3-turbo"] in r["vistos"]


def test_si_no_se_pudo_mirar_no_dice_sin_descargar_ni_ofrece_bajarlo(tmp_path):
    r = ejecutar(GUION, tmp_path, previo=HIJOS, accion=VER_HIJOS,
                 respuestas={"GET /api/voz/estado": {**SIN_TURBO, "mirado": False}})
    assert r["errores"] == []
    assert not any("sin descargar" in t or d for t, _, d in r["vistos"])


def test_sin_gpu_turbo_no_ofrece_bajarse(tmp_path):
    r = ejecutar(GUION, tmp_path, previo=HIJOS, accion=VER_HIJOS,
                 respuestas={"GET /api/voz/estado": {**SIN_TURBO, "gpu": None}})
    assert r["errores"] == []
    assert not any(d for _, _, d in r["vistos"])
    assert any("GPU NVIDIA" in t for t, _, _ in r["vistos"])


def test_mientras_baja_lo_dice_y_no_deja_lanzar_otra(tmp_path):
    bajando = {**SIN_TURBO, "descarga": {"modelo": "large-v3-turbo", "nombre": "Preciso (turbo, en la GPU)",
                                         "estado": "bajando", "error": "", "desde": None}}
    # Cerrado tras mirarlo: abierto, el menú sigue preguntando mientras baje.
    cerrar = VER_HIJOS.replace("registro.nota = m.querySelector('[data-md-nota]').textContent;",
                               "registro.nota = m.querySelector('[data-md-nota]').textContent; m.open = false;")
    r = ejecutar(GUION, tmp_path, previo=HIJOS, accion=cerrar,
                 respuestas={"GET /api/voz/estado?gpu": bajando,
                             "GET /api/voz/estado?solo=descarga": {"descarga": bajando["descarga"]}})
    assert r["errores"] == []
    assert ["Descargando…", False, None] in r["vistos"]
    assert not any(d for _, _, d in r["vistos"])
    assert "Puedes cerrar el menú: sigue sola" in r["nota"]


def test_pulsar_descargar_manda_el_modelo_y_no_elige_nada(tmp_path):
    accion = """
      const m = document.querySelectorAll('[data-modelo-dictado]')[0];
      m.disparar('click', { target: { closest: (sel) => sel === '[data-md-descargar]'
          ? ({ dataset: { mdDescargar: 'large-v3-turbo' }, disabled: false }) : null } });
      setTimeout(() => { registro.nota = m.querySelector('[data-md-nota]').textContent; }, 10);
    """
    r = ejecutar(GUION, tmp_path, accion=accion, respuestas={
        "POST /api/voz/descargar": {"ok": False, "error": "ya se está bajando Preciso: de uno en uno"},
        "GET /api/voz/estado": SIN_TURBO})
    assert r["errores"] == []
    assert {"url": "/api/voz/descargar", "metodo": "POST", "cuerpo": "modelo=large-v3-turbo"} in r["enviados"]
    assert not any(e["url"] == "/api/voz/modelo" for e in r["enviados"])
    assert r["nota"] == "ya se está bajando Preciso: de uno en uno"


def test_un_fallo_de_la_descarga_se_dice_en_claro(tmp_path):
    fallo = {**SIN_TURBO, "descarga": {"modelo": "large-v3-turbo", "nombre": "Preciso (turbo, en la GPU)",
                                       "estado": "fallo", "error": "Connection reset by peer", "desde": None}}
    r = ejecutar(GUION, tmp_path, previo=HIJOS, accion=VER_HIJOS, respuestas={"GET /api/voz/estado": fallo})
    assert r["errores"] == []
    assert "No se pudo bajar Preciso (turbo, en la GPU): Connection reset by peer." in r["nota"]
    assert ["↓ Descargar (≈1,6 GB)", False, "large-v3-turbo"] in r["vistos"]


# ── Las palabras por revisar (C-0594, decisión 518) ─────────────────────────

VOCABULARIO = {"candidatos": [{"palabra": "Cloude", "propuesta": "Claude", "veces": 5, "dictados": 4},
                              {"palabra": "Grafana", "propuesta": "", "veces": 3, "dictados": 3}], "hay_mas": True}

# Un DOM que sí guarda los hijos, para leer lo que queda pintado.
CAJA = """
  const crear = document.createElement;
  document.createElement = (t) => { const e = crear(t); e.hijos = []; e.appendChild = (h) => e.hijos.push(h); return e; };
  const caja = document.querySelectorAll('[data-modelo-dictado]')[0].querySelector('[data-md-vocabulario]');
  caja.hijos = []; caja.hidden = true;
  Object.defineProperty(caja, 'textContent', { set() { caja.hijos = []; } });
  caja.appendChild = (h) => caja.hijos.push(h);
  globalThis.ver = () => {
    registro.oculta = caja.hidden;
    registro.filas = caja.hijos.filter(h => h.className === 'md-palabra').map(f => f.hijos.map(x => x.textContent));
    const p = caja.hijos.find(h => h.className === 'plegable-menu');
    registro.plegado = p ? p.hijos.map(h => h.hijos.length ? h.hijos.map(x => x.textContent) : [h.textContent]) : [];
    registro.pie = caja.hijos.length ? caja.hijos[caja.hijos.length - 1].textContent : '';
  };
"""
ABRE = """
  const m = document.querySelectorAll('[data-modelo-dictado]')[0];
  m.open = true; m.disparar('toggle');
  setTimeout(ver, 10);
"""
DECIDE = """
  const m = document.querySelectorAll('[data-modelo-dictado]')[0];
  const b = { dataset: { mdDecide: 'aceptada', mdPalabra: 'Cloude', mdPropuesta: 'Claude' }, disabled: false };
  const pulsar = () => m.disparar('click', { target: { closest: (s) => s === '[data-md-decide]' ? b : null } });
  pulsar(); pulsar();
  setTimeout(ver, 10);
"""


def test_al_abrirse_ensena_las_palabras_por_revisar_con_sus_dos_botones(tmp_path):
    r = ejecutar(GUION, tmp_path, previo=CAJA, accion=ABRE, respuestas={
        "GET /api/voz/estado": ESTADO, "GET /api/voz/vocabulario": VOCABULARIO})
    assert r["errores"] == [] and r["oculta"] is False
    assert r["filas"] == [["Cloude → Claude", "Aceptar", "Descartar"], ["Grafana", "Aceptar", "Descartar"]]
    assert "Hay más" in r["pie"]


def test_sin_palabras_por_revisar_no_se_ve_nada_y_cerrado_no_se_pregunta(tmp_path):
    r = ejecutar(GUION, tmp_path, previo=CAJA, accion=ABRE, respuestas={
        "GET /api/voz/estado": ESTADO, "GET /api/voz/vocabulario": {"candidatos": [], "hay_mas": False}})
    assert r["errores"] == [] and r["oculta"] is True and r["filas"] == []
    cerrado = ejecutar(GUION, tmp_path, respuestas={"GET /api/voz/estado?solo": {"eleccion": "small", "selector": True}})
    assert not [p for p in cerrado["peticiones"] if "vocabulario" in str(p)]


def test_aceptar_manda_la_que_se_ve_una_sola_vez_y_repinta_sin_ella(tmp_path):
    r = ejecutar(GUION, tmp_path, previo=CAJA, accion=DECIDE, respuestas={"POST /api/voz/vocabulario": {
        "ok": True, "aviso": "", "candidatos": VOCABULARIO["candidatos"][1:], "hay_mas": False}})
    assert r["errores"] == []
    assert r["enviados"] == [{"url": "/api/voz/vocabulario", "metodo": "POST",
                              "cuerpo": "palabra=Cloude&propuesta=Claude&que=aceptada"}]
    assert r["filas"] == [["Grafana", "Aceptar", "Descartar"]] and r["pie"].startswith("Aceptada: Cloude → Claude.")


def test_un_doble_toque_no_decide_la_palabra_que_queda_debajo(tmp_path):
    """Al repintar, la siguiente sube a donde estaba la decidida."""
    r = ejecutar(GUION, tmp_path, previo=CAJA, respuestas={"POST /api/voz/vocabulario": {
        "ok": True, "candidatos": VOCABULARIO["candidatos"][1:], "hay_mas": False}}, accion="""
      const m = document.querySelectorAll('[data-modelo-dictado]')[0];
      const pulsar = (p) => m.disparar('click', { target: { closest: (s) => s === '[data-md-decide]'
        ? { dataset: { mdDecide: 'aceptada', mdPalabra: p, mdPropuesta: '' }, disabled: false } : null } });
      pulsar('Cloude');
      setTimeout(() => pulsar('Grafana'), 100);
      setTimeout(ver, 150);
    """)
    assert r["errores"] == [] and len(r["enviados"]) == 1


def test_si_no_se_pudo_guardar_dice_por_que_y_deja_la_fila(tmp_path):
    r = ejecutar(GUION, tmp_path, previo=CAJA, accion=DECIDE, respuestas={"POST /api/voz/vocabulario": {
        "ok": False, "error": "la lista está llena", **VOCABULARIO}})
    assert r["errores"] == [] and len(r["filas"]) == 2
    assert r["pie"] == "No se guardó: la lista está llena."


JUEZ = {"candidatos": [], "hay_mas": False, "aprendido": False,
        "juez": {"encendido": True, "puede": True, "hizo": [
            {"id": 7, "palabra": "nzxt", "propuesta": "", "que": "aceptada"},
            {"id": 6, "palabra": "waf", "propuesta": "", "que": "descartada"}]}}


def test_el_menu_ensena_al_juez_lo_que_hizo_y_contar_lo_escrito(tmp_path):
    """Decisión 520: lo que decide el modelo se ve en el mismo sitio, con su «Deshacer»."""
    r = ejecutar(GUION, tmp_path, previo=CAJA, accion=ABRE, respuestas={
        "GET /api/voz/estado": ESTADO, "GET /api/voz/vocabulario": JUEZ})
    assert r["errores"] == [] and r["oculta"] is False
    assert r["filas"] == [["Contar también lo que has escrito a Claude", "Contar"],
                          ["Claude revisa esta lista", "Apagar"],
                          ["Claude añadió nzxt", "Deshacer"]]
    assert r["plegado"] == [["Claude descartó 1"], ["waf", "Recuperar"]]


def test_apagado_dice_que_le_llegaria_a_claude_antes_de_encenderlo(tmp_path):
    r = ejecutar(GUION, tmp_path, previo=CAJA, accion=ABRE, respuestas={
        "GET /api/voz/estado": ESTADO, "GET /api/voz/vocabulario": {
            **JUEZ, "aprendido": True, "juez": {"encendido": False, "puede": True, "hizo": []}}})
    assert r["filas"] == [["Que Claude revise esta lista", "Encender"]]
    assert "nunca frases" in r["pie"]


def test_deshacer_manda_la_fila_una_sola_vez_y_dice_lo_que_paso(tmp_path):
    r = ejecutar(GUION, tmp_path, previo=CAJA, respuestas={"POST /api/voz/vocabulario/deshacer": {
        "ok": True, "dicho": "«nzxt» ya no está en el dictado.", "candidatos": [], "hay_mas": False}}, accion="""
      const m = document.querySelectorAll('[data-modelo-dictado]')[0];
      const b = { dataset: { mdHace: 'deshacer', mdValor: '7' }, disabled: false };
      const pulsar = () => m.disparar('click', { target: { closest: (s) => s === '[data-md-hace]' ? b : null } });
      pulsar(); pulsar();
      setTimeout(ver, 10);
    """)
    assert r["errores"] == []
    assert r["enviados"] == [{"url": "/api/voz/vocabulario/deshacer", "metodo": "POST", "cuerpo": "id=7"}]
    assert r["pie"] == "«nzxt» ya no está en el dictado."
