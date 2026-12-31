/* El cuadro de texto de la terminal, para el teléfono (C-0639, decisión 551).
 *
 * El teclado de un teléfono no manda teclas: va cambiando el texto de una caja,
 * y con la corrección y las sugerencias la terminal puede recibir otra palabra
 * que la escrita. Aquí se escribe en un cuadro normal, viendo el mensaje entero,
 * y «Enviar» lo manda de una vez. Quien escribe es la persona, por su terminal.
 *
 * No sabe nada de Claude ni de lo que hay en pantalla: qué corre dentro lo dice
 * el servidor, sólo con banderas (`preguntar`), y aquí se mira una sola cosa que
 * vale para cualquier programa: si justo antes del cursor está lo que se acaba
 * de escribir. 🔴 Sin verlo no hay Enter (regla 17).
 *
 * No depende del resto del hub: todo le llega en `con`. El Puente KVM tiene el
 * suyo (`terminal-tactil.js`), que lee la pantalla él porque vive sin el hub.
 */
window.HubCuadroTerminal = function (con) {
  'use strict';
  /* con.term       la de xterm
   * con.texto      el <textarea>; con.boton, «Enviar»
   * con.ventana    () => qué ventana se ve (null: aún no se sabe)
   * con.preguntar  () => Promise de las banderas de esa ventana, o null
   * con.aLaVista   () => Promise del panel que enseña la terminal, o null
   * con.conexion   () => la conexión abierta, o null; otra es otra conexión
   * con.mandar     (bytes) => teclas sueltas
   * con.bajar      (líneas) => volver al final del historial
   * con.avisar     (texto, ofrecerTecladoDirecto) */
  const { term, texto, boton } = con;
  const LLEGAR_MS = 3000;       // lo que se espera a ver lo escrito
  const MIRAR_MS = 400;         // cada cuánto se pregunta si lo enseña resumido
  const LISTO_MS = 2000;        // lo que se espera a que el agente enseñe dónde se le escribe
  const ALTO_MAX = 110;         // unos cuatro renglones: cada uno se lo quita a la terminal
  const espera = (ms) => new Promise((r) => setTimeout(r, ms));

  // ── qué hay justo antes del cursor ───────────────────────────────────────
  // Letras y números: cada programa parte los renglones a su manera. Y si no los
  // hay («?!», un emoji), los signos tal cual, sin huecos.
  const pelar = (s) => s.toLowerCase().normalize('NFC').replace(/[^\p{L}\p{N}]/gu, '');
  const apretar = (s) => s.normalize('NFC').replace(/[\s\ufe0f]/g, '');
  // Un renglón vacío o de marco separa; el de Claude puede llevar un nombre dentro.
  const RAYA = /^[\s\u2500-\u257f]*$|^\s*\u2500{10}/;
  function alCursor() {
    const b = term.buffer.active;
    let fila = b.baseY + b.cursorY;
    const renglon = (n, hasta) => {
      const l = b.getLine(n);
      return l ? l.translateToString(true, 0, hasta) : '';
    };
    const partes = [renglon(fila, b.cursorX)];
    while (--fila >= 0 && partes.length < 40) {
      const l = renglon(fila);
      if (RAYA.test(l)) break;
      partes.unshift(l);
    }
    const crudo = partes.join('\n');
    // `caja` es sólo lo escrito: mientras un agente trabaja, su cuadro sube y baja.
    return { pelado: pelar(crudo), apretado: apretar(crudo), caja: `${b.cursorX}|${crudo}`,
      huella: `${b.cursorX},${b.baseY + b.cursorY}|${crudo}` };
  }

  const ultimo = (t) => t.split('\n').filter((l) => l.trim()).pop() || '';
  /* Si lo que hay justo antes del cursor es el final de `t`. */
  function acabaEn(t) {
    const v = alCursor(), u = ultimo(t);
    const [visto, cola] = pelar(u) ? [v.pelado, pelar(u)] : [v.apretado, apretar(u)];
    return !!cola && visto.endsWith(cola.slice(-24));
  }
  /* Si `t` está escrito justo detrás de `previo`, sin nada en medio. */
  function vaTras(previo, t) {
    const v = alCursor();
    return [[v.pelado, pelar], [v.apretado, apretar]].some(([visto, f]) => {
      const antes = f(ultimo(previo)).slice(-24);
      return !!antes && !!f(t) && visto.endsWith(antes + f(t));
    });
  }

  /* El menú numerado que se ve, para saber si un número le hizo algo: del marco
   * de encima del «1.» hacia abajo, sin el último renglón, que es la barra de
   * tmux y cambia sola con la hora. Lo de más arriba también se mueve solo. */
  function menuALaVista() {
    const b = term.buffer.active, l = [];
    for (let n = b.baseY; n < b.baseY + term.rows - 1; n++) {
      const r = b.getLine(n);
      l.push(r ? r.translateToString(true) : '');
    }
    let i = l.length - 1;
    while (i > 0 && !/^\W*1[.)]\s/.test(l[i])) i--;
    while (i > 0 && !/^\s*\u2500{10}/.test(l[i])) i--;
    return l.slice(i).join('\n');
  }

  // ── por qué no se manda ──────────────────────────────────────────────────
  const SIN_CONEXION = { dice: 'La terminal no está conectada. Tu mensaje sigue aquí.' };
  const NO_SE_SABE = { dice: 'No pude comprobar qué hay en la terminal, así que no mandé nada. Prueba otra vez.', directo: true };
  const CAMBIO = { dice: 'La terminal cambió mientras se enviaba y no pulsé Enter. Míralo antes de mandarlo otra vez.' };
  const NO_LO_VEO = { dice: 'Lo escribí, pero no lo veo en la terminal y no pulsé Enter. Míralo antes de mandarlo otra vez.', directo: true };
  const OTRA = 'La terminal está enseñando otra ventana';
  const OTRA_VENTANA = { dice: `${OTRA}, así que no mandé nada. Toca arriba la pestaña de la tuya y prueba otra vez.` };
  const OTRA_SIN_ENTER = { dice: `${OTRA} y no pulsé Enter. Toca arriba la pestaña de la tuya y míralo antes de mandarlo otra vez.` };
  const HAY_ALGO = { dice: 'Lo que intentaste mandar antes sigue escrito en la terminal, y esto iría pegado detrás. Bórralo con el teclado directo y prueba otra vez.', directo: true };
  const MENU_IGUAL = { dice: 'El menú no cambió con ese número. Míralo en la terminal antes de mandarlo otra vez.' };
  // El número ya salió: repetirlo contestaría lo siguiente que pregunte.
  const NUMERO_SIN_SABER = { dice: 'Mandé el número, pero no sé si llegó. Mira el menú antes de mandar otro.' };
  const SIN_SALIR = { dice: 'Está escrito en la terminal, pero no sé si salió. Míralo; si sigue ahí, pulsa Enviar otra vez.' };
  const NOMBRES = { claude: 'Claude', codex: 'Codex' };

  function impedimento(e, t) {
    if (e.clave) {
      return { dice: 'Te están pidiendo una contraseña. Escríbela con el teclado directo.', directo: true };
    }
    if (e.pregunta) {
      return { dice: 'Claude te está preguntando algo. Contéstale con las flechas y Enter, o manda sólo el número.' };
    }
    if (e.pantalla_completa) {
      return { dice: 'Ese programa ocupa toda la pantalla y tomaría tu texto como órdenes. Usa el teclado directo.', directo: true };
    }
    if (e.agente) return null;
    if (!e.conocido) {
      return { dice: 'No conozco el programa que está abierto, y podría tomar tu texto como órdenes. Usa el teclado directo.', directo: true };
    }
    if (t.includes('\n')) {
      return { dice: 'Aquí cada renglón se ejecutaría por separado. Manda sólo uno.' };
    }
    if (e.renglon_max && new TextEncoder().encode(t).length > e.renglon_max) {
      return { dice: 'Es demasiado largo para este programa y se cortaría. Mándalo en partes.' };
    }
    return null;
  }

  // ── enviar ───────────────────────────────────────────────────────────────
  let enviando = false;
  // Lo pegado sin su Enter, por ventana: `partes`, lo que aún puede estar en su
  // renglón; `visto`, si lo último se llegó a ver. Reintentar no lo duplica, y
  // editarlo no pega lo nuevo detrás de lo viejo.
  const pegados = new Map();

  /* Qué hay en la ventana, y si es la que enseña la terminal. 🔴 No son lo mismo:
   * se escribe en lo que tmux enseña, y eso cambia al tocar su barra o al
   * reconectar sin que la página se entere. Se pregunta lo último, porque es lo
   * que decide dónde cae lo escrito. */
  async function mirar(mia) {
    try {
      const e = await con.preguntar();
      // Otro panel es que tmux renumeró, o que esta lista va por detrás.
      if (!e || e.panel !== mia) return null;
      const vista = await con.aLaVista();
      return vista ? { ...e, otra: vista !== mia } : null;
    } catch { return null; }
  }

  /* Devuelve por qué no se puede dar por enviado, o `null` si salió. */
  async function mandarMensaje(t, mia, este) {
    if (!este) return SIN_CONEXION;
    if (mia === null) return NO_SE_SABE;
    const sigue = () => con.conexion() === este && con.ventana() === mia;
    let e = await mirar(mia);
    if (!sigue()) return CAMBIO;
    if (e && !e.otra && e.historial !== null) {
      // Con el historial de tmux abierto, el texto serían órdenes suyas.
      con.bajar(e.historial);
      await espera(150);
      e = await mirar(mia);
      if (e && !e.otra && e.historial !== null) {
        return { dice: 'Estás viendo lo de antes en la terminal. Baja hasta el final y prueba otra vez.' };
      }
    }
    if (!e) return NO_SE_SABE;
    if (!sigue()) return CAMBIO;
    if (e.otra) return OTRA_VENTANA;
    if (e.pregunta && /^\d$/.test(t)) {
      // Un menú de Claude lo toma sin Enter; con él, se aceptaría a ciegas lo siguiente.
      const menu = menuALaVista();
      con.mandar(t);
      for (const fin = Date.now() + LLEGAR_MS; Date.now() < fin;) {
        await espera(60);
        if (!sigue()) return NUMERO_SIN_SABER;
        if (menuALaVista() !== menu) return null;
      }
      return MENU_IGUAL;
    }
    // Arrancando, o repintándose porque el teclado le cambió el alto: se le da un
    // momento. Sin su cuadro a la vista puede haber otra cosa delante.
    for (const fin = Date.now() + LISTO_MS; e.agente && !e.listo && !impedimento(e, t) && Date.now() < fin;) {
      await espera(MIRAR_MS);
      e = await mirar(mia);
      if (!sigue()) return CAMBIO;
      if (!e) return NO_SE_SABE;
      if (e.otra) return OTRA_VENTANA;
    }
    const no = impedimento(e, t);
    if (no) return no;
    if (e.agente && !e.listo) {
      return { dice: `No veo dónde escribirle a ${NOMBRES[e.agente] || 'ese programa'}. Espera un poco, o esconde el teclado para ver más.`, directo: true };
    }

    let pegado = pegados.get(mia);
    let yaEsta = false;
    if (pegado) {
      const quedo = pegado.partes.filter((p) => e.resumido || acabaEn(p));
      yaEsta = quedo.length > 0 && pegado.partes.length === 1 && pegado.partes[0] === t;
      if (quedo.length && !yaEsta) return HAY_ALGO;
      // Se vio y ya no está: lo borraron, con lo que tuviera delante.
      if (!quedo.length && pegado.visto) pegado = null;
    }
    let resumido = yaEsta && e.resumido;
    if (!yaEsta) {
      const antes = alCursor().huella;
      // Lo de antes que nunca se vio puede llegar ahora, delante de esto.
      const previas = pegado ? pegado.partes : [];
      pegado = { partes: [...previas, t], visto: false };
      pegados.set(mia, pegado);
      term.paste(t);
      const fin = Date.now() + LLEGAR_MS;
      let pregunto = Date.now() + MIRAR_MS;
      for (;;) {
        await espera(40);
        if (!sigue()) return CAMBIO;
        const cambio = alCursor().huella !== antes;
        if (cambio && acabaEn(t)) break;
        if (cambio && e.agente && Date.now() >= pregunto) {
          const m = await mirar(mia);
          if (!sigue()) return CAMBIO;
          if (m && m.otra) return OTRA_SIN_ENTER;
          if (m && m.resumido) { resumido = true; break; }
          pregunto = Date.now() + MIRAR_MS;
        }
        if (Date.now() > fin) return NO_LO_VEO;
      }
      pegado.visto = true;
      await espera(150);   // un Enter pegado al texto se toma como otro renglón
      if (previas.some((p) => vaTras(p, t))) return HAY_ALGO;
      pegado.partes = [t];
    }

    // Otra vez, justo antes del Enter: en este rato pudo abrirse un menú. Aquí ya
    // no cuenta `listo`: el mensaje se está viendo, y uno largo tapa la marca.
    const caja = alCursor().caja;
    const ahora = await mirar(mia);
    if (!sigue()) return CAMBIO;
    if (!ahora) return NO_LO_VEO;
    if (ahora.otra) return OTRA_SIN_ENTER;
    if (ahora.agente !== e.agente || ahora.historial !== null) return CAMBIO;
    const yaNo = impedimento(ahora, t);
    if (yaNo) return yaNo;
    // 🔴 Y la pantalla, después de esa respuesta y sin esperar a nada más: un menú
    // puede haber llegado mientras venía. De lo que no se lee —resumido, o sólo
    // signos— se exige que no haya cambiado nada.
    const signos = !pelar(ultimo(t));
    if (!resumido && !acabaEn(t)) return CAMBIO;
    if ((resumido || signos) && alCursor().caja !== caja) return CAMBIO;

    const escrito = alCursor().huella;
    con.mandar('\r');
    const fin = Date.now() + LLEGAR_MS;
    while (Date.now() < fin) {
      await espera(60);
      if (con.conexion() !== este) return SIN_SALIR;
      // En otra ventana ya no se ve ésta, y el Enter salió.
      if (con.ventana() !== mia) break;
      if (alCursor().huella === escrito) continue;
      if (!e.agente) break;
      if (!resumido) { if (!acabaEn(t)) break; else continue; }
      const m = await mirar(mia);
      if (m && !m.resumido) break;
    }
    if (Date.now() >= fin) return SIN_SALIR;
    pegados.delete(mia);
    return null;
  }

  async function enviar() {
    // Sin caracteres de control: un «fin de pegado» dentro del texto dejaría el
    // resto como teclas sueltas (lo mismo que `tmux.limpiar_pegado`).
    const suyo = texto.value.replace(/\s+$/, '');
    const t = suyo.replace(/[\x00-\x08\x0b-\x1f\x7f-\x9f]/g, '');
    if (!t || enviando) return;
    enviando = true;
    con.avisar('');
    const mia = con.ventana();
    const lento = setTimeout(() => { boton.textContent = 'Enviando…'; }, 500);
    try {
      const mal = await mandarMensaje(t, mia, con.conexion());
      if (mal) con.avisar(mal.dice, !!mal.directo); else quitar(suyo, mia);
    } catch (e) {
      console.warn('cuadro de la terminal:', e);
      con.avisar(NO_SE_SABE.dice, true);
    } finally {
      enviando = false;
      clearTimeout(lento);
      boton.textContent = 'Enviar';
    }
  }

  // ── lo escrito es de su ventana ──────────────────────────────────────────
  // 🔴 Cambiar de ventana no recarga: con un solo texto, lo escrito para una
  // sesión se le mandaría a otra. Y sólo en memoria: puede llevar una contraseña.
  const borradores = new Map();
  let duena = null;
  function seguirVentana() {
    const v = con.ventana();
    if (v === duena) return;
    if (duena !== null) borradores.set(duena, texto.value);
    // Si aún no se sabía cuál era, lo ya escrito es de ésta.
    texto.value = [borradores.get(v), duena === null ? texto.value : ''].filter(Boolean).join('\n');
    borradores.delete(v);
    duena = v;
    porQuitar = '';
    con.avisar('');
    medir();
  }

  // Sólo lo enviado: lo que se escribió detrás mientras tanto se queda.
  const sinLoEnviado = (todo, t) => (todo.startsWith(t) ? todo.slice(t.length).replace(/^\s+/, '') : null);
  let componiendo = false, porQuitar = '';
  function quitar(t, mia) {
    if (mia !== duena) {
      const queda = sinLoEnviado(borradores.get(mia) || '', t);
      if (queda !== null) borradores.set(mia, queda);
      return;
    }
    if (componiendo) { porQuitar = t; return; }   // a media palabra, el teclado la repetiría
    porQuitar = '';
    const queda = sinLoEnviado(texto.value, t);
    if (queda === null) return;
    const cursor = Math.max(0, texto.selectionStart - (texto.value.length - queda.length));
    texto.value = queda;
    if (document.activeElement === texto) texto.setSelectionRange(cursor, cursor);
    medir();
  }
  texto.addEventListener('compositionstart', () => { componiendo = true; });
  texto.addEventListener('compositionend', () => {
    componiendo = false;
    if (porQuitar) setTimeout(() => { if (porQuitar) quitar(porQuitar, duena); }, 0);
  });

  function medir() {
    texto.style.height = 'auto';
    texto.style.height = Math.min(texto.scrollHeight + 2, ALTO_MAX) + 'px';
  }
  texto.addEventListener('input', () => { con.avisar(''); medir(); });
  // Sin quitarle el foco al cuadro: se cerraría el teclado en cada envío.
  boton.addEventListener('pointerdown', (e) => e.preventDefault());
  boton.addEventListener('click', enviar);

  return {
    enviar, medir, seguirVentana,
    /* Lo dictado, donde está el cursor y separado de lo de antes. */
    insertar(t) {
      const antes = texto.value.slice(0, texto.selectionStart);
      texto.setRangeText((antes && !/\s$/.test(antes) ? ' ' : '') + t, texto.selectionStart, texto.selectionEnd, 'end');
      medir();
    },
  };
};
