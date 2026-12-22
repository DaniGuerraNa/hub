/* La terminal de Claude Code con el dedo (C-0601 del hub).

   Escribir directamente en la terminal con el teclado de Android no es de fiar: no
   manda teclas, va cambiando el texto de un campo, y con la corrección y las
   sugerencias la terminal recibe palabras repetidas o a medias. Aquí se escribe en
   un cuadro normal —con su corrección, su dictado y su pegar, y viendo el mensaje
   entero— y «Enviar» lo manda de una vez. Las teclas sueltas, en la barra.

   Un teclado de verdad (Bluetooth) sigue escribiendo en la terminal, como en la PC. */
(function () {
  'use strict';
  const T = window.PuenteTerminal, UI = window.PuenteUI, V = window.PuenteVista;
  const caja = document.getElementById('terminal');
  if (!T || !caja) return;
  const $ = (s) => document.querySelector(s);
  const term = T.term;
  const texto = $('#escribir-texto');
  const final = $('#terminal-final');

  const espera = (ms) => new Promise((r) => setTimeout(r, ms));
  const alto = () => (term._core && term._core._renderService
    ? term._core._renderService.dimensions.css.cell.height : 0) || 17;

  // Tocar la terminal no saca el teclado del teléfono; uno de verdad escribe igual.
  function modoDeEscribir() { term.textarea.inputMode = V.tactil() ? 'none' : ''; }
  modoDeEscribir();
  document.addEventListener('puente-vista', modoDeEscribir);

  // ── ver el final con el teclado abierto ──────────────────────────────────
  // La terminal conserva sus filas (espacio.js no la encaja mientras se escribe) y
  // no cabe entera: se sube hasta que se vea la última línea con algo.
  const pantalla = caja.querySelector('.xterm-screen');
  function recolocar() {
    let subir = 0;
    if (V.tactil()) {
      const b = term.buffer.active, celda = alto(), hueco = caja.clientHeight - 14;
      if (term.rows * celda > hueco + celda) {
        let ultima = term.rows - 1;
        while (ultima > 0) {
          const l = b.getLine(b.viewportY + ultima);
          if (l && l.translateToString(true).trim()) break;
          ultima--;
        }
        subir = Math.max(0, Math.ceil((ultima + 1) * celda - hueco));
      }
    }
    pantalla.style.transform = subir ? 'translateY(-' + subir + 'px)' : '';
  }
  term.onRender(recolocar);
  new ResizeObserver(recolocar).observe(caja);

  // ── recorrer lo de antes con el dedo ─────────────────────────────────────
  // Lo mismo que la rueda de la PC: tmux recorre su historial (o se lo pasa al
  // programa, si él atiende al ratón). Un paso son unas cinco líneas de tmux.
  const CADA = 34;
  let dedo = null, subido = 0;
  function rueda(sentido, x, y) {
    pantalla.dispatchEvent(new WheelEvent('wheel', { deltaY: sentido, deltaMode: 1, clientX: x, clientY: y,
      bubbles: true, cancelable: true }));
    subido = Math.max(0, subido - sentido);
    final.hidden = !subido || !V.tactil();
  }
  caja.addEventListener('touchstart', (e) => {
    const t = e.targetTouches[0];
    dedo = e.targetTouches.length === 1 ? { x: t.clientX, y: t.clientY, y0: t.clientY, mueve: false } : null;
  }, { passive: true });
  caja.addEventListener('touchmove', (e) => {
    if (!dedo) return;
    if (e.cancelable) e.preventDefault();
    e.stopPropagation();
    const y = e.targetTouches[0].clientY;
    if (!dedo.mueve && Math.abs(y - dedo.y0) < 10) return;
    dedo.mueve = true;
    while (Math.abs(y - dedo.y) >= CADA) {
      const s = y > dedo.y ? -1 : 1;  // el dedo baja: se ve lo de antes
      rueda(s, dedo.x, y);
      dedo.y -= s * CADA;
    }
  }, { passive: false, capture: true });
  caja.addEventListener('touchend', (e) => {
    if (dedo && dedo.mueve && e.cancelable) e.preventDefault();  // era deslizar, no un toque
    dedo = null;
  }, { passive: false });

  // 🔴 Con el historial de tmux abierto, lo que se escriba no llega a Claude: son
  // órdenes de ese modo, y el mensaje se perdería. Antes de mandar nada se baja del
  // todo, que es como se sale. Cuánto: lo que se subió aquí o, si lo abrieron desde
  // la PC, lo que diga tmux arriba a la derecha («[120/3000]»).
  function cuantoHaySubido() {
    const b = term.buffer.active, l = b.getLine(b.viewportY);
    const m = l && /\[(\d+)\/\d+\]\s*$/.exec(l.translateToString(true));
    return m ? Math.ceil(Number(m[1]) / 5) + 1 : 0;
  }
  async function alFinal() {
    let n = Math.max(subido, cuantoHaySubido());
    if (!n) return;
    const r = pantalla.getBoundingClientRect();
    for (n = Math.min(n + 1, 2000); n > 0; n--) rueda(1, r.left + 20, r.top + 20);
    subido = 0; final.hidden = true;
    await espera(120);
  }
  UI.botonTecla(final, alFinal);

  // ── escribir y enviar ────────────────────────────────────────────────────
  function medirCuadro() {
    texto.style.height = 'auto';
    texto.style.height = Math.min(texto.scrollHeight + 2, 132) + 'px';
  }
  texto.addEventListener('input', medirCuadro);

  // Qué hay en la pantalla de Claude, leído de lo que se ve. Medido con Claude Code
  // 2.1.354 a 40, 44, 50 y 100 columnas. El cuadro donde se le escribe va entre dos
  // rayas; un menú (un permiso, una pregunta, /model) quita ese cuadro y deja una sola
  // raya encima, y su pie («… esc to cancel») se parte en dos líneas en un teléfono.
  // 🔴 Las conversaciones del puente tienen nombre, y con él Claude cierra el menú con
  // otra raya, debajo de todo: buscarlo sólo debajo de la última raya no lo veía.
  const RAYA = /^\s*─{10,}/;
  const pelar = (s) => s.toLowerCase().replace(/[^\p{L}\p{N}]/gu, '');
  function lineas() {
    const b = term.buffer.active, todas = [];
    for (let i = 0; i < term.rows; i++) {
      const l = b.getLine(b.baseY + i);
      todas.push(l ? l.translateToString(true) : '');
    }
    return todas;
  }
  function claudePregunta() {
    const todas = lineas();
    while (todas.length && (!todas[todas.length - 1].trim() || RAYA.test(todas[todas.length - 1]))) todas.pop();
    const abajo = todas.slice(todas.reduce((n, l, i) => (RAYA.test(l) ? i + 1 : n), 0));
    return abajo.some((l) => /^\s+❯\s*\d+\.\s/.test(l))
      || /\besc to (cancel|close|exit|go back)\b|\benter to (confirm|select|save|continue)\b|yes, i trust this /
        .test(abajo.join(' ').replace(/\s+/g, ' ').toLowerCase());
  }
  // Lo que hay escrito en el cuadro de Claude, o null si no se ve ninguno (una shell).
  function cuadroDeClaude() {
    if (claudePregunta()) return null;  // la raya de debajo del menú haría pasar el menú por el cuadro
    const todas = lineas();
    const rayas = todas.map((l, i) => (RAYA.test(l) ? i : -1)).filter((i) => i >= 0);
    if (!rayas.length) return null;
    const fin = rayas[rayas.length - 1];
    let desde = rayas.length > 1 ? rayas[rayas.length - 2] + 1 : -1;
    if (desde < 0) for (let i = fin - 1; i >= 0 && desde < 0; i--) if (todas[i].trim().startsWith('❯')) desde = i;
    return desde < 0 ? null : todas.slice(desde, fin).join('\n').replace('❯', '').trim();
  }

  const PREGUNTA = 'Claude te está preguntando algo: contéstale antes con ↑ ↓ y Enter, o con el número';
  const NO_SE = 'No sé si llegó: míralo antes de reenviar';
  const LLEGAR_MS = 3000;
  const enviarBoton = $('#escribir-enviar');
  async function hasta(cumple, este, tope) {
    const fin = performance.now() + tope;
    while (performance.now() < fin) {
      if (T.conexion() !== este) return false;
      if (cumple()) return true;
      await espera(40);
    }
    return false;
  }

  // Lo enviado se quita del cuadro cuando se sabe que llegó, y sólo eso: lo que se
  // escribió mientras tanto, detrás, se queda. Mientras no se sepa, no se toca.
  let componiendo = false, porQuitar = '';
  function quitar(t) {
    if (componiendo) { porQuitar = t; return; }  // a media palabra, el teclado la volvería a escribir
    porQuitar = '';
    if (!texto.value.startsWith(t)) return;
    const queda = texto.value.slice(t.length).replace(/^\s+/, '');
    const cursor = Math.max(0, texto.selectionStart - (texto.value.length - queda.length));
    texto.value = queda;
    if (document.activeElement === texto) texto.setSelectionRange(cursor, cursor);
    medirCuadro();
  }
  texto.addEventListener('compositionstart', () => { componiendo = true; });
  texto.addEventListener('compositionend', () => {
    componiendo = false;
    if (porQuitar) setTimeout(() => { if (porQuitar) quitar(porQuitar); }, 0);
  });

  let enviando = false, pegado = '';
  async function enviar() {
    const t = texto.value.replace(/\s+$/, '');
    if (!t || enviando) return;
    if (!T.abierta()) { UI.fugaz('La terminal no está conectada: tu mensaje sigue aquí', true); return; }
    enviando = true;
    const lento = setTimeout(() => { enviarBoton.textContent = 'Enviando…'; }, 500);
    try {
      const mal = await mandarMensaje(t, T.conexion());
      if (mal) UI.fugaz(mal, true); else { pegado = ''; quitar(t); }
    } finally {
      enviando = false;
      clearTimeout(lento);
      enviarBoton.textContent = 'Enviar';
    }
  }
  // Devuelve por qué no se puede dar por enviado, o nada si llegó.
  async function mandarMensaje(t, este) {
    await alFinal();
    let vistos = T.recibidos();
    const algoNuevo = () => T.recibidos() > vistos;
    if (/^\d$/.test(t)) {
      // Un número suelto contesta a un menú de Claude, que lo toma sin Enter. Con él
      // detrás se aceptaría a ciegas lo siguiente que preguntara.
      T.mandar(t);
      if (!await hasta(algoNuevo, este, LLEGAR_MS)) return NO_SE;
      UI.fugaz('Mandado el ' + t + '. Si Claude no lo toma, pulsa Enter');
      return '';
    }
    // 🔴 Con un menú abierto, el Enter de un mensaje acepta la opción marcada: «espera,
    // no borres nada» daría permiso para borrar. No sale nada.
    if (claudePregunta()) return PREGUNTA;
    if (t.includes('\n') && !(term.modes.bracketedPasteMode && cuadroDeClaude() !== null)) {
      // Sin el pegado con marcas, cada línea se mandaría por su cuenta. Que la terminal
      // lo admita no basta —tmux lo dice siempre, y le quita las marcas a quien no lo
      // pidió—: hace falta ver a Claude con su cuadro puesto.
      return 'Claude aún no está listo para un mensaje de varias líneas: el tuyo sigue aquí. Prueba en unos segundos';
    }
    // El final del mensaje, sin espacios ni signos: Claude lo parte en líneas a su manera.
    const cola = pelar(t).slice(-24);
    const recortado = (c) => c !== null && /\[Pasted text/i.test(c);  // uno largo lo enseña resumido
    const escrito = () => {
      const c = cuadroDeClaude();
      if (c === null) return algoNuevo() && (!cola || pelar(lineas().join('')).endsWith(cola));
      return cola ? pelar(c).endsWith(cola) || (recortado(c) && algoNuevo()) : algoNuevo();
    };
    const c0 = cuadroDeClaude();
    // De un intento anterior que no se supo si llegó: ya está en el cuadro de Claude, y
    // pegarlo otra vez lo mandaría doble. Sólo falta el Enter.
    const yaEsta = c0 !== null && !!cola && (pelar(c0) === pelar(t) || (pegado === t && recortado(c0)));
    if (!yaEsta) {
      pegado = t;
      // Las órdenes («/skill …») van como tecleadas, para que Claude abra su menú;
      // lo demás, pegado, que así las líneas de un mensaje no se mandan por separado.
      if (/^\/\S/.test(t) && !t.includes('\n')) T.mandar(t); else term.paste(t);
      // Hasta verlo escrito no hay Enter: sin cobertura caería a ciegas, minutos
      // después, sobre lo que Claude estuviera preguntando entonces.
      if (!await hasta(escrito, este, LLEGAR_MS)) return claudePregunta() ? PREGUNTA : NO_SE;
      await espera(150);  // Enter pegado al texto se toma como una línea más
    }
    if (claudePregunta()) return PREGUNTA;
    if (T.conexion() !== este || !T.abierta()) return NO_SE;
    vistos = T.recibidos();
    T.mandar('\r');
    const salio = () => {
      if (!algoNuevo()) return false;
      const c = cuadroDeClaude();
      return c === null || claudePregunta() || !(cola && pelar(c).endsWith(cola)) && !recortado(c);
    };
    return await hasta(salio, este, LLEGAR_MS) ? '' : NO_SE;
  }
  UI.botonTecla(enviarBoton, enviar);

  // ── la barra de teclas ───────────────────────────────────────────────────
  const SECUENCIAS = { esc: '\x1b', tab: '\t', 'mayus-tab': '\x1b[Z', enter: '\r', 'ctrl-c': '\x03' };
  const FLECHAS = { arriba: 'A', abajo: 'B', derecha: 'C', izquierda: 'D' };
  for (const b of document.querySelectorAll('#terminal-teclas [data-secuencia]')) {
    const cual = b.dataset.secuencia;
    UI.botonTecla(b, async () => {
      if (!T.abierta()) { UI.fugaz('La terminal no está conectada', true); return; }
      await alFinal();
      T.mandar(cual in FLECHAS ? (term.modes.applicationCursorKeysMode ? '\x1bO' : '\x1b[') + FLECHAS[cual] : SECUENCIAS[cual]);
    }, cual in FLECHAS);
  }
  // Al cuadro, no a la terminal: se ve qué se va a mandar.
  UI.botonTecla($('#terminal-pegar'), async () => {
    let t = '';
    try { t = await navigator.clipboard.readText(); } catch (e) { t = ''; }
    if (t) texto.setRangeText(t, texto.selectionStart, texto.selectionEnd, 'end');
    else UI.fugaz('El navegador no deja leer lo copiado: mantén pulsado el cuadro y elige Pegar', true);
    medirCuadro();
    texto.focus();
  });

  texto.addEventListener('blur', () => setTimeout(T.encajar, 300));  // ya sin teclado: a su tamaño
  window.PuenteTerminalTactil = {
    escribiendo: () => document.activeElement === texto || V.teclado,
    // Lo que deja escrito otra parte de la web («Usar» una skill), para completarlo.
    proponer(t) {
      texto.value = t;
      medirCuadro();
      texto.focus();
      texto.setSelectionRange(t.length, t.length);
    },
  };
})();
