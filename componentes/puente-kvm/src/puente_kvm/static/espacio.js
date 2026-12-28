/* El espacio de trabajo: el puente en el marco de la izquierda y la terminal
   de Claude Code a la derecha, sin salir de la página.

   La terminal es un `tmux attach` por WebSocket: la conversación vive en tmux
   y sobrevive a recargar la página o reiniciar el servicio. Lo aprendido en
   otra terminal web, aplicado tal cual: el padding en `.xterm` (no en el
   marco), recortar columnas si aun así no caben, y Ctrl+V para pegar. */
(function () {
  'use strict';

  const $ = (s, r) => (r || document).querySelector(s);
  const UI = window.PuenteUI;
  const V = window.PuenteVista;
  const marco = $('#marco');
  const rejilla = $('#espacio');

  // ── preferencias de quien mira (sólo comodidad: si no hay almacenamiento, da igual) ──
  const leer = (k, d) => { try { const v = localStorage.getItem(k); return v === null ? d : v; } catch (e) { return d; } };
  const guardar = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* sin almacenamiento */ } };

  // ── la terminal ──────────────────────────────────────────────────────────
  // El fondo, el cursor y la selección salen de los colores de la página (los
  // del hub o los de este aparato, decisión 498 del hub), y cambian con ellos.
  // El texto y la paleta ANSI son fijos, como en la terminal del hub: lo que
  // pinta Claude tiene que leerse igual con cualquier juego.
  const token = (nombre) => getComputedStyle(document.documentElement).getPropertyValue(nombre).trim();
  const deLaPagina = () => ({ background: token('--lienzo-hondo'), cursor: token('--acento'),
                              selectionBackground: token('--elevado') });
  const term = new Terminal({
    fontFamily: "ui-monospace, 'SF Mono', Menlo, 'DejaVu Sans Mono', monospace",
    fontSize: Number(leer('puente.fuente', '13')),
    cursorBlink: true,
    scrollback: 5000,
    allowProposedApi: true,
    theme: {
      ...deLaPagina(), foreground: '#e3e9f2',
      black: '#1a232e', red: '#e8735c', green: '#4ec98a', yellow: '#e0a95c', blue: '#7aa2f7',
      magenta: '#b48ce8', cyan: '#3fb9d4', white: '#c9d3ee', brightBlack: '#6b7a91', brightRed: '#ffab94',
      brightGreen: '#9ae0c2', brightYellow: '#f0cd97', brightBlue: '#aed0ef', brightMagenta: '#d9c0f7',
      brightCyan: '#a3e0e0', brightWhite: '#ffffff',
    },
  });
  const ajuste = new FitAddon.FitAddon();
  term.loadAddon(ajuste);
  term.open($('#terminal'));
  window.addEventListener('puente-colores', () => { term.options.theme = { ...term.options.theme, ...deLaPagina() }; });

  // Copiar. Con el ratón selecciona tmux (así la rueda recorre su historial), y al
  // soltar avisa de lo copiado con OSC 52: sin atenderlo, lo seleccionado no
  // llegaba nunca al portapapeles de la PC, y el Ctrl+C de después le mandaba ^C
  // a Claude (20-nov). Sólo justo después de soltar el ratón en la terminal: si
  // no, lo que se pinta en ella podría escribir en el portapapeles por su cuenta.
  let soltadoEn = 0, copiadoEn = 0;
  $('#terminal').addEventListener('mouseup', () => { soltadoEn = Date.now(); });
  function copiar(texto) {
    const fugaz = (m, r) => window.PuenteUI && window.PuenteUI.fugaz(m, r);
    navigator.clipboard.writeText(texto).then(() => { copiadoEn = Date.now(); fugaz('Copiado'); },
      () => fugaz('El navegador no dejó copiar: selecciona con Mayús y pulsa Ctrl+C', true));
  }
  term.parser.registerOscHandler(52, (datos) => {
    const b64 = datos.slice(datos.indexOf(';') + 1);
    if (!b64 || b64 === '?' || Date.now() - soltadoEn > 2000) return true;  // leer el portapapeles, nunca
    try {
      copiar(new TextDecoder().decode(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))));
    } catch (e) { /* no era base64: nada que copiar */ }
    return true;
  });

  // Ctrl+V (y Cmd+V) es pegar, no mandar ^V a la terminal: se le deja al navegador.
  // Ctrl+C con algo seleccionado (con Mayús, la selección es del navegador) o
  // recién copiado es copiar, no interrumpir a Claude: para eso está Esc.
  term.attachCustomKeyEventHandler((e) => {
    if (e.type !== 'keydown') return true;
    const tecla = (e.key || '').toLowerCase();
    const atajo = (e.ctrlKey || e.metaKey) && !e.altKey;
    if (atajo && tecla === 'v') return false;
    if (e.shiftKey && e.key === 'Insert') return false;
    if (atajo && tecla === 'c') {
      if (term.hasSelection()) {
        copiar(term.getSelection());
        term.clearSelection();
        return false;
      }
      if (Date.now() - copiadoEn < 15000) {
        copiadoEn = 0;
        if (window.PuenteUI) window.PuenteUI.fugaz('Ya estaba copiado. Para interrumpir a Claude, Esc');
        return false;
      }
    }
    if (!['control', 'meta', 'shift', 'alt'].includes(tecla)) copiadoEn = 0;
    return true;
  });

  let ws = null;
  let cortada = false, cerradaPor = '', recibidos = 0;
  let espera = 500;
  const placa = $('#placa-terminal');
  const codificar = new TextEncoder();

  function estadoTerminal(texto, clase) {
    placa.textContent = texto;
    placa.className = 'placa ' + clase;
    pintarSinConexion();
  }

  // Con el dedo la placa no cabe, y con el teclado abierto no hay ni barra: si no hay
  // conexión se dice encima del cuadro de escribir. Un WebSocket sin cobertura sigue
  // «abierto» durante minutos: lo que avisa es que el puente deje de contestar.
  const CALLADO_MS = 4500;
  const sinConexion = $('#terminal-sin-conexion');
  let oido = performance.now(), desdeCuando = 0;
  const callado = () => !document.hidden && performance.now() - oido > CALLADO_MS;
  function pintarSinConexion() {
    const mal = !cerradaPor && aLaVista() && (callado() || !ws || ws.readyState !== 1);
    if (!mal) { desdeCuando = 0; sinConexion.hidden = true; return; }
    desdeCuando = desdeCuando || performance.now();
    // Al abrirla se conecta en nada: decirlo entonces sería un parpadeo.
    if (performance.now() - desdeCuando < 900 && !callado()) return;
    sinConexion.textContent = callado() ? 'Sin conexión con el puente: lo que escribas se queda aquí'
      : cortada ? 'El puente se está reiniciando…' : 'Volviendo a conectar con Claude: lo que escribas se queda aquí';
    sinConexion.hidden = false;
  }
  setInterval(pintarSinConexion, 500);
  document.addEventListener('puente-estado', () => { oido = performance.now(); });

  // En estrecho hay una pestaña para cada parte; en ancho, las dos a la vez, salvo
  // plegada o apartada por la pantalla grande.
  let pestana = leer('puente.pestana', 'mac') === 'claude' ? 'claude' : 'mac';
  const aLaVista = () => (V.estrecho() ? pestana === 'claude'
    : !rejilla.classList.contains('plegado') && !document.body.classList.contains('pantalla-grande'));
  let anchoEncajado = 0;

  function encajar() {
    // Sin verse, la terminal mide cero: encajarla ahí le quitaría columnas a la
    // sesión de Claude, que se repinta a lo estrecho.
    if (!aLaVista()) return;
    // Con el teclado del teléfono abierto queda la mitad de alto: decírselo a tmux
    // repintaría la conversación entera dos veces por mensaje, y encogería también
    // la de la PC. Se queda como estaba y terminal-tactil.js enseña su final. Sí se
    // encaja si cambió el ancho: es que giraron el teléfono.
    const ancho = $('#terminal').clientWidth;
    if (V.tactil() && ancho === anchoEncajado && window.PuenteTerminalTactil && window.PuenteTerminalTactil.escribiendo()) return;
    anchoEncajado = ancho;
    try { ajuste.fit(); } catch (e) { return; }
    // Si aun así la pantalla de xterm no cabe en su caja, se quitan columnas:
    // una letra cortada en silencio es peor que una columna de menos.
    const pantalla = $('.xterm-screen'), caja = $('.xterm-viewport');
    const celda = term._core && term._core._renderService ? term._core._renderService.dimensions.css.cell.width : 8;
    let guardia = 8;
    while (pantalla && caja && pantalla.offsetWidth > caja.clientWidth - celda * 1.5 && term.cols > 20 && guardia-- > 0) {
      term.resize(term.cols - 1, term.rows);
    }
    decirTamano();
  }
  function decirTamano() {
    if (ws && ws.readyState === 1) ws.send(JSON.stringify({ filas: term.rows, columnas: term.cols }));
  }

  // Cortada mientras el puente se reinicia (app.js, «Reiniciar el puente»): no
  // se reengancha al viejo mientras para; al reanudar, al nuevo.
  // (Es `cortada`, de arriba.)

  // Un 1013 (el hub no contesta ahora) es un corte como otro: se reintenta, cada vez
  // más despacio. Cerrada con motivo (C-0601 del hub): 4410, el hub tiene cerrada la terminal
  // remota; 4403, este aparato ya no puede entrar. No se reintenta en bucle: se
  // dice qué hacer, y se prueba al volver a la página, con el botón, o cuando el
  // estado diga que ya está abierta.
  const cajaCerrada = $('#terminal-cerrada');
  let cerradaEn = 0;
  function cerradaCon(motivo, dicho) {
    cerradaPor = motivo;
    cerradaEn = Date.now();
    ws = null;
    const deLaTerminal = motivo === 'terminal';
    const hub = (UI.fuera() || {}).hub || '';
    $('#terminal-cerrada-titulo').textContent = deLaTerminal ? 'La terminal está cerrada a propósito.'
      : 'Este aparato ya no puede entrar.';
    $('#terminal-cerrada-texto').textContent = deLaTerminal
      ? 'Ábrela en el hub, en la pantalla «Puente KVM». La conversación con Claude sigue ahí: al volver aquí la verás donde estaba.'
      : dicho || 'Lo quitaron en el hub, o se apagó «Usar el puente completo desde fuera». En casa, desde la PC, se vuelve a permitir.';
    const enlace = $('#terminal-cerrada-hub');
    enlace.hidden = !deLaTerminal || !/^https?:\/\//.test(hub);
    if (!enlace.hidden) enlace.href = hub.replace(/\/+$/, '') + '/puente';
    cajaCerrada.hidden = false;
    estadoTerminal('cerrada', 'riesgo');
  }
  function volverAProbar() {
    if (!cerradaPor || cortada) return;
    cerradaPor = '';
    espera = 500;
    abrirSiToca();
  }
  // Si se cierra antes de abrirse, el navegador no da el código: se pregunta.
  async function porQueNoAbre() {
    // Con plazo: sin cobertura esta pregunta no acabaría nunca, y con ella pendiente
    // no se vuelve a intentar.
    const plazo = new AbortController();
    const reloj = setTimeout(() => plazo.abort(), 5000);
    try {
      const r = await fetch('/api/estado', { signal: plazo.signal });
      if (r.status === 403) return 'aparato';
      const f = r.ok ? (await r.json()).fuera : null;
      return f && f.terminal === false ? 'terminal' : '';
    } catch (e) { return ''; } finally { clearTimeout(reloj); }  // el puente se reinicia: se reintenta
  }
  // Volver a la página (de otra app, de la pantalla apagada): no se espera al
  // siguiente intento. Y tras un rato fuera, la conexión del teléfono suele estar
  // muerta sin que se sepa: se hace otra. La conversación vive en tmux.
  let escondidaEn = 0;
  function volver() {
    if (cerradaPor) { volverAProbar(); return; }
    const fuera = escondidaEn ? Date.now() - escondidaEn : 0;
    escondidaEn = 0;
    if (!V.tactil() || cortada) return;
    if (ws && (ws.readyState > 1 || fuera > 15000)) { const v = ws; ws = null; v.close(); }
    if (!ws) { espera = 500; abrirSiToca(); }
  }

  // En estrecho se conecta la primera vez que se abre su pestaña, y no se vuelve a
  // enganchar con ella escondida: tmux tomaría el tamaño con que nace la conexión.
  function abrirSiToca() {
    if (ws || cortada || cerradaPor || (V.estrecho() && !aLaVista())) return;
    conectar();
  }

  function conectar() {
    const proto = location.protocol === 'https:' ? 'wss://' : 'ws://';
    const este = new WebSocket(proto + location.host + '/ws/terminal');
    ws = este;
    este.binaryType = 'arraybuffer';
    estadoTerminal('conectando…', 'espera');
    let abrio = false;
    // Sin cobertura, el navegador puede tardar minutos en rendirse.
    const plazo = setTimeout(() => { if (este.readyState === 0) este.close(); }, 8000);
    este.onopen = () => {
      abrio = true;
      clearTimeout(plazo);
      estadoTerminal('conectada', 'ok');
      encajar();
      // Una conexión nueva nace a 120 columnas. Con el teclado abierto no se encaja,
      // pero el tamaño que ya tenía hay que decírselo, o Claude pinta a lo ancho.
      decirTamano();
      if (!V.tactil()) term.focus();  // con el dedo, el foco es del cuadro de escribir
    };
    este.onmessage = (ev) => {
      if (ws !== este) return;  // ya hay otra
      espera = 500;  // al primer dato, no al abrir: puede abrirse sólo para decir que no
      recibidos++;
      oido = performance.now();
      cajaCerrada.hidden = true;
      term.write(typeof ev.data === 'string' ? ev.data : new Uint8Array(ev.data));
    };
    este.onclose = async (ev) => {
      clearTimeout(plazo);
      if (ws !== este) return;  // ya hay otra: la de reanudar
      if (cortada) { ws = null; estadoTerminal('en pausa', 'espera'); return; }
      const motivo = ev.code === 4410 ? 'terminal' : ev.code === 4403 ? 'aparato' : abrio ? '' : await porQueNoAbre();
      if (ws !== este) return;
      // El motivo viaja recortado a lo que cabe en un cierre: a medias, mejor el nuestro.
      if (motivo) { cerradaCon(motivo, /[.]$/.test(ev.reason || '') ? ev.reason : ''); return; }
      ws = null;
      estadoTerminal('reconectando…', 'riesgo');
      setTimeout(abrirSiToca, espera);
      espera = Math.min(espera * 2, 8000);
    };
  }
  const abierta = () => !!ws && ws.readyState === 1;
  const mandar = (d) => { if (abierta()) ws.send(codificar.encode(d)); };
  term.onData(mandar);
  term.onBinary((d) => {
    if (!ws || ws.readyState !== 1) return;
    const b = new Uint8Array(d.length);
    for (let i = 0; i < d.length; i++) b[i] = d.charCodeAt(i) & 0xff;
    ws.send(b);
  });

  // Para el botón «Usar» de una skill (en el marco): escribe en la terminal, sin Enter.
  // Y para el aviso de código viejo (app.js): cortarla y reanudarla alrededor del
  // reinicio del puente, y reengancharla tras reabrir la conversación.
  window.PuenteTerminal = {
    escribir(texto) {
      if (V.tactil() && window.PuenteTerminalTactil) {  // en su cuadro: ahí se completa y se envía
        ponerPestana('claude');
        window.PuenteTerminalTactil.proponer(texto);
        return;
      }
      mandar(texto);
      term.focus();
    },
    term, mandar, encajar,
    abierta: () => abierta() && !callado(),
    // Para saber si lo mandado llegó: qué conexión es, y cuánto se ha recibido.
    conexion: () => ws, recibidos: () => recibidos,
    cortar() {
      cortada = true;
      if (ws) ws.close();
    },
    reanudar() {
      if (!cortada) return;
      cortada = false;
      espera = 500;
      ws = null;  // la de antes puede estar aún cerrándose
      abrirSiToca();
    },
    reenganchar() { reenganchar(); },
  };

  // «Pantalla grande» en el panel (app.js): la pantalla del Mac ocupa la ventana,
  // sin la cabecera ni la terminal; al volver, la terminal se encaja otra vez.
  window.PuenteEspacio = {
    ampliar(si) {
      document.body.classList.toggle('pantalla-grande', !!si);
      if (!si) requestAnimationFrame(encajar);
    },
  };

  // Con el dedo, los cambios de tamaño vienen a ráfagas (la barra de direcciones, el
  // teclado que sube): sólo cuenta el último.
  let relojEncaje = 0;
  new ResizeObserver(() => {
    if (!V.tactil()) { encajar(); return; }
    clearTimeout(relojEncaje);
    relojEncaje = setTimeout(encajar, 250);
  }).observe($('#terminal'));

  // ── las pestañas de la pantalla estrecha ─────────────────────────────────
  const botonesPestana = Array.from(document.querySelectorAll('[role=tab][data-pestana]'));
  function pintarPestana() {
    document.body.dataset.pestana = pestana;
    for (const b of botonesPestana) b.setAttribute('aria-selected', b.dataset.pestana === pestana ? 'true' : 'false');
  }
  function ponerPestana(cual) {
    pestana = cual;
    guardar('puente.pestana', cual);
    pintarPestana();
    if (!aLaVista()) { if (document.activeElement) document.activeElement.blur(); return; }
    abrirSiToca();
    requestAnimationFrame(encajar);
  }
  for (const b of botonesPestana) b.addEventListener('click', () => ponerPestana(b.dataset.pestana));
  // Lo que se abre en el marco, en estrecho, es para verlo: a su pestaña.
  function verMarco() { if (V.estrecho()) ponerPestana('mac'); }
  for (const a of document.querySelectorAll('[data-nav]')) a.addEventListener('click', verMarco);

  // Plegar es de la pantalla ancha: en estrecho escondería la terminal en su pestaña.
  function acomodar() {
    rejilla.classList.toggle('plegado', !V.estrecho() && leer('puente.plegado', '0') === '1');
    abrirSiToca();
    requestAnimationFrame(encajar);
  }
  pintarPestana();
  document.addEventListener('puente-vista', acomodar);
  acomodar();

  $('#terminal-reintentar').addEventListener('click', volverAProbar);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { escondidaEn = Date.now(); return; }
    oido = performance.now();
    volver();
  });
  window.addEventListener('focus', volver);
  document.addEventListener('puente-estado', (e) => {
    // El estado dice si ya está abierta, y sólo contesta a quien puede entrar. Con un
    // respiro: si dijera una cosa y la terminal otra, sería un bucle de una por segundo.
    if (!cerradaPor || Date.now() - cerradaEn < 5000) return;
    const f = e.detail.fuera;
    if (cerradaPor === 'aparato' || (f && f.terminal)) volverAProbar();
  });

  // ── reparto entre el puente y la terminal ───────────────────────────────
  const anchoGuardado = leer('puente.dock', '');
  if (anchoGuardado) rejilla.style.setProperty('--ancho-dock', anchoGuardado);
  const divisor = $('#divisor');
  divisor.addEventListener('pointerdown', (e) => {
    e.preventDefault();
    divisor.setPointerCapture(e.pointerId);
    divisor.classList.add('arrastrando');
    marco.style.pointerEvents = 'none'; // si no, el marco se traga el arrastre
  });
  divisor.addEventListener('pointermove', (e) => {
    if (!divisor.classList.contains('arrastrando')) return;
    const r = rejilla.getBoundingClientRect();
    const px = Math.max(320, Math.min(r.right - e.clientX, r.width - 360));
    const pct = (px / r.width * 100).toFixed(1) + '%';
    rejilla.style.setProperty('--ancho-dock', pct);
  });
  const soltar = () => {
    if (!divisor.classList.contains('arrastrando')) return;
    divisor.classList.remove('arrastrando');
    marco.style.pointerEvents = '';
    guardar('puente.dock', rejilla.style.getPropertyValue('--ancho-dock'));
    encajar();
  };
  divisor.addEventListener('pointerup', soltar);
  divisor.addEventListener('pointercancel', soltar);

  document.addEventListener('click', async (ev) => {
    const b = ev.target.closest('button');
    if (!b) return;
    if ('plegar' in b.dataset) {
      rejilla.classList.toggle('plegado');
      guardar('puente.plegado', rejilla.classList.contains('plegado') ? '1' : '0');
      setTimeout(encajar, 50);
    }
    if ('reiniciarClaude' in b.dataset) await nuevaConversacion();
  });

  // ── las conversaciones con Claude ───────────────────────────────────────
  // Una sola abierta a la vez: cambiar cierra la abierta (Claude Code la guarda)
  // y abre la otra en la misma terminal; el control del Mac vuelve a la persona.
  const botonConv = $('#conv-boton');
  const menuConv = $('#conv-menu');
  const AVISO_CAMBIO = 'La abierta se cierra (Claude Code la guarda) y el control del Mac vuelve a ti.';

  function haceCuanto(t) {
    const s = Math.max(0, Date.now() / 1000 - t);
    if (s < 90) return 'hace un momento';
    if (s < 3600) return 'hace ' + Math.round(s / 60) + ' min';
    if (s < 86400) return 'hace ' + Math.round(s / 3600) + ' h';
    return 'hace ' + Math.round(s / 86400) + ' días';
  }

  function nombrePorOmision() {
    const d = new Date();
    const dos = (n) => String(n).padStart(2, '0');
    return 'Conversación del ' + dos(d.getDate()) + '-' + dos(d.getMonth() + 1) + ' ' + dos(d.getHours()) + ':' + dos(d.getMinutes());
  }

  // Tras cambiar, la terminal se engancha sola a la conversación nueva.
  function reenganchar() { term.reset(); if (ws) ws.close(); }

  async function nuevaConversacion() {
    cerrarMenu(false);
    const nombre = await UI.pedir('Nombre de la conversación nueva', nombrePorOmision(),
      { si: 'Abrir', nota: AVISO_CAMBIO + ' El nombre no sale del puente ni va a la bitácora.' });
    if (nombre === null) return;
    try {
      const c = await UI.cambiarConversacion('/api/conversaciones', { nombre });
      if (!c) return;
      UI.fugaz('Conversación nueva: ' + c.nombre + ' (' + c.modelo_texto + ')');
      reenganchar();
    } catch (e) { UI.fugaz(e.message, true); }
  }

  function elemento(tipo, clase, texto) {
    const e = document.createElement(tipo);
    if (clase) e.className = clase;
    if (texto !== undefined) e.textContent = texto;
    return e;
  }

  function pintarMenu(d) {
    menuConv.replaceChildren();
    const cab = elemento('div', 'conv-cab');
    cab.append(elemento('b', '', 'Conversaciones'),
      elemento('p', 'sub', 'Una sola abierta a la vez. ' + AVISO_CAMBIO + ' La siguiente se abre con ' + d.modelo_siguiente + ' (Ajustes → Modelo de Claude).'));
    menuConv.append(cab);
    const lista = elemento('ul', 'conv-lista');
    if (d.anterior) {
      const li = elemento('li', 'conv-item abierta');
      li.append(elemento('span', 'conv-nombre', 'Conversación anterior'),
        elemento('span', 'sub', 'Abierta ahora, de antes de que el puente llevara la lista. Al cambiar se cierra y desde aquí no se puede retomar (en Claude Code, /resume la encuentra).'));
      lista.append(li);
    }
    for (const c of d.lista) {
      const abierta = d.actual && d.actual.id === c.id;
      const li = elemento('li', 'conv-item' + (abierta ? ' abierta' : ''));
      const fila = elemento('div', 'conv-fila');
      fila.append(elemento('span', 'conv-nombre', c.nombre));
      if (abierta) fila.append(elemento('span', 'placa accion', 'abierta'));
      if (c.otra_carpeta) {
        const p = elemento('span', 'placa espera', 'otra carpeta');
        // Desde fuera no vienen las rutas: se dice sin ellas.
        p.title = (c.espacio && d.espacio ? 'Nació en ' + c.espacio + '; el espacio de trabajo ahora es ' + d.espacio + '.' : 'Nació en otra carpeta.')
          + ' Claude Code la retoma igual, pero trabajará en la carpeta de ahora.';
        fila.append(p);
      }
      li.append(fila, elemento('span', 'sub', c.modelo_texto + (c.claude_code ? ' · Claude Code ' + c.claude_code : '') + ' · usada ' + haceCuanto(c.usada)));
      const acciones = elemento('div', 'fila conv-acciones');
      const abrir = elemento('button', '', abierta ? 'Reabrir' : 'Abrir');
      abrir.title = abierta ? 'Cerrarla y volver a abrirla: carga el código del puente y el modelo de ahora' : 'Cambiar a esta conversación';
      abrir.onclick = async () => {
        const texto = (abierta ? '¿Reabrir «' + c.nombre + '»? Claude Code se cierra y la retoma, con el modelo elegido ahora.'
          : '¿Cambiar a «' + c.nombre + '»? ' + AVISO_CAMBIO) + (c.otra_carpeta ? ' Ojo: nació en otra carpeta; se retoma en la de ahora.' : '');
        if (!await UI.confirmar(texto, { si: abierta ? 'Reabrir' : 'Cambiar' })) return;
        try {
          if (!await UI.cambiarConversacion('/api/conversaciones/' + c.id + '/abrir', {})) return;
          cerrarMenu(false); UI.fugaz('Abierta: ' + c.nombre); reenganchar();
        } catch (e) { UI.fugaz(e.message, true); }
      };
      const renombrar = elemento('button', '', 'Renombrar');
      renombrar.onclick = async () => {
        const nuevo = await UI.pedir('Nombre nuevo', c.nombre,
          { si: 'Renombrar', nota: abierta ? 'Claude Code lo enseña al reabrirla.' : '' });
        if (nuevo === null) return;
        try { await UI.api('/api/conversaciones/' + c.id + '/renombrar', { nombre: nuevo }); await abrirMenu(); } catch (e) { UI.fugaz(e.message, true); }
      };
      const quitar = elemento('button', '', 'Quitar');
      quitar.disabled = abierta;
      quitar.title = abierta ? 'Es la abierta: cambia a otra antes de quitarla' : 'Quitarla de esta lista (no borra nada de Claude Code)';
      quitar.onclick = async () => {
        const ok = await UI.confirmar('¿Quitar «' + c.nombre + '» de la lista del puente? No se borra nada de Claude Code: su /resume la sigue encontrando.', { si: 'Quitar', peligro: true });
        if (!ok) return;
        try { const r = await UI.api('/api/conversaciones/' + c.id + '/quitar', {}); UI.fugaz(r.aviso); await abrirMenu(); } catch (e) { UI.fugaz(e.message, true); }
      };
      acciones.append(abrir, renombrar, quitar);
      li.append(acciones);
      lista.append(li);
    }
    if (!d.anterior && !d.lista.length) lista.append(elemento('li', 'vacio', 'Aún no hay conversaciones en la lista.'));
    menuConv.append(lista);
    const pie = elemento('div', 'conv-pie');
    const nueva = elemento('button', 'cta', 'Nueva conversación…');
    nueva.onclick = nuevaConversacion;
    pie.append(nueva);
    menuConv.append(pie);
  }

  async function abrirMenu() {
    try { pintarMenu(await UI.api('/api/conversaciones')); } catch (e) { UI.fugaz(e.message, true); return; }
    menuConv.hidden = false;
    botonConv.setAttribute('aria-expanded', 'true');
  }

  function cerrarMenu(devolverFoco) {
    if (menuConv.hidden) return;
    menuConv.hidden = true;
    botonConv.setAttribute('aria-expanded', 'false');
    if (devolverFoco) botonConv.focus();
  }

  botonConv.addEventListener('click', async () => {
    if (!menuConv.hidden) { cerrarMenu(true); return; }
    await abrirMenu();
    const primero = menuConv.querySelector('button:not([disabled])');
    if (primero) primero.focus();
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !menuConv.hidden && !document.querySelector('.velo')) cerrarMenu(true);
  });
  document.addEventListener('pointerdown', (e) => {
    if (!menuConv.hidden && !menuConv.contains(e.target) && !botonConv.contains(e.target) && !e.target.closest('.velo')) cerrarMenu(false);
  });

  // ── la navegación del marco, reflejada arriba ───────────────────────────
  marco.addEventListener('load', () => {
    window.PuenteEspacio.ampliar(false);  // otra página en el marco: la pantalla grande era de la anterior
    let ruta = '/panel';
    try { ruta = marco.contentWindow.location.pathname + marco.contentWindow.location.search; } catch (e) { /* otro origen */ }
    for (const a of document.querySelectorAll('[data-nav]')) a.classList.toggle('activa', ruta.startsWith(a.dataset.nav));
    history.replaceState(null, '', ruta === '/panel' ? '/' : '/?ver=' + encodeURIComponent(ruta));
  });

  // ── avisos: lo que Claude deja listo para ti ────────────────────────────
  let ultima = null;
  let aviso = null;
  // `ruta`, lo que se abre en el marco, o una función que lo enseña sin tocarlo.
  function avisar(texto, ruta, boton) {
    if (aviso) aviso.remove();
    aviso = document.createElement('div');
    aviso.className = 'aviso-flotante';
    const t = document.createElement('span'); t.textContent = texto;
    const ir = document.createElement('button'); ir.className = 'cta'; ir.textContent = boton;
    const cerrar = document.createElement('button'); cerrar.textContent = '×'; cerrar.title = 'Cerrar';
    ir.onclick = () => {
      if (typeof ruta === 'function') ruta(); else { marco.src = ruta; verMarco(); }
      aviso.remove(); aviso = null;
    };
    cerrar.onclick = () => { aviso.remove(); aviso = null; };
    aviso.append(t, ir, cerrar);
    document.body.appendChild(aviso);
  }
  function enElPanel() {
    try { return marco.contentWindow.location.pathname === '/panel'; } catch (e) { return false; }
  }
  async function vigilar() {
    try {
      const nuevas = await UI.api('/api/bitacora?desde=' + (ultima || 0));
      if (ultima === null) { // la primera vez sólo se mira dónde va: lo viejo no se anuncia
        ultima = nuevas.length ? nuevas[nuevas.length - 1].n : 0;
        return;
      }
      for (const e of nuevas) {
        ultima = Math.max(ultima, e.n);
        if (e.tipo === 'propuesta' && e.cambio) avisar('Claude propone un cambio: ' + e.detalle, '/cambios/' + e.cambio, 'Revisar');
        else if (e.tipo === 'lectura' && e.lectura && /páginas$/.test(e.detalle)) avisar('Lectura capturada: ' + e.detalle, '/lecturas/' + e.lectura, 'Ver');
        else if (e.tipo === 'tramo' && e.cambio && /escrito/.test(e.detalle)) { /* el aviso llega al terminar */ }
        else if (e.tipo === 'archivos' && e.dejado && window.PuenteArchivos) {
          // Con el panel ya abierto, aparece en su lista.
          if (!window.PuenteArchivos.refrescar()) avisar('Claude te dejó un archivo', window.PuenteArchivos.abrir, 'Ver');
        }
        // Claude pide una reunión (decisión 494 del hub): en el panel se abre sola; desde otra página, el aviso.
        else if (e.tipo === 'reunion_pedida' && !enElPanel()) avisar('Claude te pide una reunión', '/panel', 'Elegir');
      }
    } catch (e) { /* el servicio se reinicia: se reintenta */ }
  }
  vigilar();
  setInterval(vigilar, 1500);
})();
