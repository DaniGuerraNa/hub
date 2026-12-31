/* El modelo del dictado, junto al micrófono (C-0313, decisión 452).

   Un `<details data-modelo-dictado>` (marcado por `ui.modelo_dictado`): al
   abrirse pregunta `/api/voz/estado?gpu=1` —qué eligió, qué hay descargado,
   qué está cargado y cuánta memoria de la GPU hay en uso— y pinta las
   opciones. Elegir manda `POST /api/voz/modelo`, que contesta cuando el
   anterior ya soltó la memoria y el nuevo está cargado. Nada se pregunta
   mientras el menú está cerrado: `nvidia-smi` cuesta ~0,3 s y no va en un
   sondeo. Todo lo que llega se pinta con `textContent`.

   Un modelo sin descargar se lee «sin descargar» y lleva su «Descargar»
   (C-0505): `POST /api/voz/descargar` vuelve en el acto y, mientras baja y el
   menú sigue abierto, se pregunta `/api/voz/estado?solo=descarga` cada pocos
   segundos (sólo lee dos archivos). Al acabar se repinta: queda elegible, no
   se elige solo. Si no se pudo mirar qué hay, ni «sin descargar» ni botón.

   Debajo, las palabras que dicta mucho y el dictado no conoce (C-0594, decisión
   518), de `/api/voz/vocabulario`, también sólo al abrirse: cada una con
   «Aceptar» y «Descartar». Cerrado, el menú no dice que las haya: no es un
   aviso. Y con ellas, tres botones (decisión 520): que Claude revise la lista,
   deshacer lo que decidió, y contar lo escrito en las conversaciones. */
(function () {
  'use strict';
  if (window.HubModeloDictado) return;

  const CORTO = { 'small': 'ligero', 'large-v3-turbo': 'turbo', 'apagado': 'apagado' };

  function gb(mb) {
    return (mb / 1024).toFixed(1).replace('.', ',');
  }

  // Lo que pesa en disco, en GB de los que dice el sistema (10^9 bytes).
  function peso(bytes) {
    return (bytes / 1e9).toFixed(1).replace('.', ',');
  }

  const SONDEO_MS = 3000;
  const PAUSA_MS = 600;

  function bajando(estado, modelo) {
    const d = estado.descarga;
    return !!(d && d.estado === 'bajando' && (!modelo || d.modelo === modelo));
  }

  function notaDescarga(estado) {
    const d = estado.descarga;
    if (!d) return '';
    if (d.estado === 'bajando') {
      const min = d.desde ? Math.floor((Date.now() / 1000 - d.desde) / 60) : 0;
      return 'Descargando ' + d.nombre + (min >= 1 ? ' (lleva ' + min + ' min)' : '') +
        '. Puedes cerrar el menú: sigue sola, y al acabar lo eliges tú.';
    }
    // Un fallo viejo sobra si el modelo ya está (se bajó por otro lado).
    const ya = (estado.modelos || []).some(function (m) { return m.modelo === d.modelo && m.disponible; });
    if (d.estado === 'fallo' && !ya) return 'No se pudo bajar ' + d.nombre + ': ' + (d.error || 'sin motivo') + '.';
    return '';
  }

  function nota(estado) {
    const partes = [];
    const c = estado.cargado;
    if (estado.eleccion === 'apagado') {
      partes.push('Apagado: cada frase se transcribe en la CPU con el ligero, tarda unos segundos más.');
    } else if (estado.ocupado) {
      partes.push('Está pasando a texto una frase: vuelve a abrir el menú en un momento.');
    } else if (c && c.modelo) {
      partes.push('En memoria: ' + (CORTO[c.modelo] || c.modelo) + ' en ' + (c.dispositivo === 'cuda' ? 'la GPU' : 'la CPU') + '.');
    } else {
      partes.push('Ninguno en memoria: se carga al empezar a dictar y se suelta tras 15 min sin uso.');
    }
    if (estado.gpu) partes.push('GPU: ' + gb(estado.gpu.usada_mb) + ' de ' + gb(estado.gpu.total_mb) + ' GB en uso.');
    return partes.join(' ');
  }

  /* Tres formas (`ui.modelo_dictado`, C-0480). La flecha junto al micrófono
   * es un icono: escribir en su `textContent` lo borraba, así que lo elegido
   * va a su `title` y a su `aria-label`. */
  function rotular(menu, eleccion) {
    const resumen = menu.querySelector('[data-md-resumen]');
    if (!resumen || !eleccion) return;
    const corto = CORTO[eleccion] || eleccion;
    const forma = (menu.dataset && menu.dataset.mdForma) || 'rotulo';
    if (forma === 'flecha') {
      resumen.title = 'Modelo del dictado: ' + corto;
      resumen.setAttribute('aria-label', 'Modelo del dictado: ' + corto);
    } else if (forma === 'seccion') {
      resumen.textContent = 'Modelo del dictado: ' + corto;
    } else {
      resumen.textContent = 'Dictado: ' + corto;
    }
  }

  function pintar(menu, estado) {
    const caja = menu.querySelector('[data-md-opciones]');
    const pie = menu.querySelector('[data-md-nota]');
    caja.textContent = '';
    if (!estado.selector) {
      pie.textContent = estado.motivo || 'No se puede elegir el modelo en esta máquina.';
      return;
    }
    rotular(menu, estado.eleccion);
    for (const m of estado.modelos || []) {
      const b = document.createElement('button');
      b.type = 'button';
      b.dataset.mdModelo = m.modelo;
      const elegido = m.modelo === estado.eleccion;
      b.textContent = (elegido ? '✓ ' : '') + m.nombre;
      b.setAttribute('aria-pressed', elegido ? 'true' : 'false');
      if (!m.disponible) {
        b.disabled = true;
        if (estado.mirado === false) {
          b.title = 'No pude comprobar si está descargado';
        } else {
          b.textContent = m.nombre + ' — sin descargar';
          b.title = 'No está descargado en esta máquina';
        }
      }
      caja.appendChild(b);
      if (!m.disponible && estado.mirado !== false && m.modelo !== 'apagado') caja.appendChild(descargador(estado, m));
    }
    const extra = notaDescarga(estado);
    pie.textContent = nota(estado) + (extra ? ' ' + extra : '');
    if (bajando(estado)) vigilar(menu);
  }

  // Lo que va debajo de un modelo sin descargar: el botón, o por qué no lo hay.
  function descargador(estado, m) {
    if (bajando(estado, m.modelo)) {
      const p = document.createElement('p');
      p.className = 'tenue md-nota';
      p.textContent = 'Descargando…';
      return p;
    }
    if (m.solo_gpu && 'gpu' in estado && !estado.gpu) {
      const p = document.createElement('p');
      p.className = 'tenue md-nota';
      p.textContent = 'Necesita una GPU NVIDIA, y en esta máquina no la veo.';
      return p;
    }
    const b = document.createElement('button');
    b.type = 'button';
    b.dataset.mdDescargar = m.modelo;
    b.textContent = '↓ Descargar' + (m.tamano ? ' (≈' + peso(m.tamano) + ' GB)' : '');
    b.title = 'Lo baja en segundo plano a esta máquina; al acabar lo eliges tú';
    if (bajando(estado)) b.disabled = true;   // de uno en uno
    return b;
  }

  // Mientras baja y el menú sigue abierto: cuando deja de bajar, se repinta entero.
  function vigilar(menu) {
    if (menu.dataset.vigilando === '1') return;
    menu.dataset.vigilando = '1';
    setTimeout(async () => {
      menu.dataset.vigilando = '';
      if (!menu.open) return;
      try {
        const r = await fetch('/api/voz/estado?solo=descarga');
        const e = await r.json();
        if (bajando(e)) vigilar(menu);
        else await cargar(menu);
      } catch (err) { vigilar(menu); }
    }, SONDEO_MS);
  }

  async function descargar(menu, modelo) {
    if (menu.dataset.ocupado === '1') return;
    menu.dataset.ocupado = '1';
    const pie = menu.querySelector('[data-md-nota]');
    for (const b of menu.querySelectorAll('[data-md-descargar]')) b.disabled = true;
    pie.textContent = 'Empezando a bajar ' + (CORTO[modelo] || modelo) + '…';
    try {
      const r = await fetch('/api/voz/descargar', {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body: new URLSearchParams({ modelo: modelo }).toString(),
      });
      const datos = await r.json();
      await cargar(menu);
      if (!datos.ok) pie.textContent = datos.error || 'No se pudo empezar a bajar.';
    } catch (e) {
      await cargar(menu);
      pie.textContent = 'No se pudo empezar a bajar: el hub no contestó.';
    } finally {
      menu.dataset.ocupado = '';
    }
  }

  async function cargar(menu) {
    const pie = menu.querySelector('[data-md-nota]');
    pie.textContent = 'Mirando…';
    try {
      const r = await fetch('/api/voz/estado?gpu=1');
      pintar(menu, await r.json());
    } catch (e) {
      pie.textContent = 'No pude preguntarle al hub qué modelo hay.';
    }
  }

  function fila(c) {
    const que = c.propuesta ? c.palabra + ' → ' + c.propuesta : c.palabra;
    const f = document.createElement('div');
    f.className = 'md-palabra';
    const texto = document.createElement('span');
    texto.textContent = que;
    texto.title = 'Sale en ' + c.dictados + ' dictados';
    f.appendChild(texto);
    for (const [decision, rotulo, clase] of [['aceptada', 'Aceptar', 'aceptar'], ['descartada', 'Descartar', 'sutil']]) {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = clase;
      b.textContent = rotulo;
      b.setAttribute('aria-label', rotulo + ' ' + que);
      b.dataset.mdDecide = decision;
      b.dataset.mdPalabra = c.palabra;
      b.dataset.mdPropuesta = c.propuesta || '';
      f.appendChild(b);
    }
    return f;
  }

  // Una línea con su botón: qué hace va en `data-md-hace`, con lo que manda.
  function accion(texto, rotulo, hace, valor) {
    const f = document.createElement('div');
    f.className = 'md-palabra';
    const t = document.createElement('span');
    t.textContent = texto;
    f.appendChild(t);
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'sutil';
    b.textContent = rotulo;
    b.setAttribute('aria-label', rotulo + ': ' + texto);
    b.dataset.mdHace = hace;
    b.dataset.mdValor = valor;
    f.appendChild(b);
    return f;
  }

  // Lo que descartó el juez son muchas y ninguna cambia el dictado: en su plegable.
  function descartes(lista) {
    const d = document.createElement('details');
    d.className = 'plegable-menu';
    const s = document.createElement('summary');
    s.textContent = 'Claude descartó ' + lista.length;
    d.appendChild(s);
    for (const x of lista) d.appendChild(accion(x.palabra, 'Recuperar', 'deshacer', String(x.id)));
    return d;
  }

  function pintarVocabulario(menu, datos, dicho) {
    const caja = menu.querySelector('[data-md-vocabulario]');
    if (!caja) return;
    const hay = datos.candidatos || [];
    caja.textContent = '';
    const juez = datos.juez || {};
    const hizo = juez.hizo || [];
    const conJuez = juez.puede || juez.encendido;
    caja.hidden = !hay.length && !dicho && !conJuez && !hizo.length && datos.aprendido !== false;
    if (caja.hidden) return;
    const rotulo = document.createElement('div');
    rotulo.className = 'rotulo-menu';
    rotulo.textContent = 'Palabras que dictas mucho';
    caja.appendChild(rotulo);
    const porRevisar = document.createElement('div');
    porRevisar.dataset.mdPorRevisar = '';
    for (const c of hay) porRevisar.appendChild(fila(c));
    caja.appendChild(porRevisar);
    if (datos.aprendido === false) caja.appendChild(accion('Contar también lo que has escrito a Claude', 'Contar', 'aprender', '1'));
    if (conJuez) {
      caja.appendChild(juez.encendido ? accion('Claude revisa esta lista', 'Apagar', 'juez', '0')
        : accion('Que Claude revise esta lista', 'Encender', 'juez', '1'));
    }
    const descartadas = hizo.filter(function (d) { return d.que !== 'aceptada'; });
    for (const d of hizo) {
      if (d.que !== 'aceptada') continue;
      caja.appendChild(accion('Claude añadió ' + (d.propuesta ? d.palabra + ' → ' + d.propuesta : d.palabra),
        'Deshacer', 'deshacer', String(d.id)));
    }
    if (descartadas.length) caja.appendChild(descartes(descartadas));
    const pie = document.createElement('p');
    pie.className = 'tenue md-nota';
    pie.setAttribute('role', 'status');
    const ayuda = [];
    if (hay.some(function (c) { return !c.propuesta; })) ayuda.push('Aceptar una palabra se la enseña al dictado.');
    if (hay.some(function (c) { return c.propuesta; })) ayuda.push('Con flecha, cambia siempre la primera por la segunda.');
    if (datos.hay_mas) ayuda.push('Hay más: salen según decides.');
    if (conJuez && !juez.encendido) ayuda.push('A Claude le llegarían palabras sueltas, nunca frases, y sin los nombres de personas y proyectos que el hub reconoce.');
    if (datos.aprendido === false) ayuda.push('Contar se hace en tu máquina.');
    pie.textContent = dicho || ayuda.join(' ');
    caja.appendChild(pie);
  }

  async function vocabulario(menu) {
    try {
      const r = await fetch('/api/voz/vocabulario');
      pintarVocabulario(menu, await r.json());
    } catch (e) {
      pintarVocabulario(menu, {}, 'No pude mirar las palabras por revisar.');
    }
  }

  const CAMPO = { juez: 'encendido', deshacer: 'id', aprender: 'si' };

  /* Decidir varias seguidas (C-0634): cada una se marca en su fila y lo demás no
     se mueve. Repintar la lista a cada clic cerraba el plegable, subía el menú
     arriba y dejaba otra palabra bajo el dedo. Lo decidido se va al reabrirlo. */
  const colas = new WeakMap();   // de una en una: la base admite a uno escribiendo
  function enCola(menu, tarea) {
    const p = (colas.get(menu) || Promise.resolve()).then(tarea);
    colas.set(menu, p);
    return p;
  }

  async function mandar(ruta, campos) {
    const r = await fetch('/api/voz/vocabulario' + ruta, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: new URLSearchParams(campos).toString(),
    });
    return r.json();
  }

  function decir(menu, texto) {
    const pie = menu.querySelector('[data-md-vocabulario] > .md-nota');
    if (pie && texto) pie.textContent = texto;
  }

  // Lo que crece por encima de `f` no puede correrla de debajo del dedo.
  function sinMoverla(f, cambiar) {
    const caja = f.closest('.menu-pop');
    const antes = f.getBoundingClientRect().top;
    cambiar();
    if (caja) caja.scrollTop += f.getBoundingClientRect().top - antes;
  }

  // Las que ahora entran en la lista, detrás de las que ya se ven.
  function sumar(menu, candidatos) {
    const caja = menu.querySelector('[data-md-por-revisar]');
    if (!caja) return;
    const clave = (p, q) => p + '\n' + (q || '');
    const vistas = new Set(Array.from(caja.querySelectorAll('.md-palabra:not(.hecha) [data-md-decide]'))
      .map((b) => clave(b.dataset.mdPalabra, b.dataset.mdPropuesta)));
    for (const c of candidatos || []) if (!vistas.has(clave(c.palabra, c.propuesta))) caja.appendChild(fila(c));
  }

  async function enSuFila(menu, b, ruta, campos, hecho, fallo, dicho) {
    const f = b.closest('.md-palabra');
    const botones = f.querySelectorAll('button');
    for (const x of botones) x.disabled = true;   // sólo los suyos: las demás se pueden ir pulsando
    const vieja = menu.querySelector('[data-md-fallo]');
    if (vieja) sinMoverla(f, () => vieja.remove());
    await enCola(menu, async () => {
      let datos;
      try { datos = await mandar(ruta, campos); } catch (e) { datos = { error: 'el hub no contestó' }; }
      if (datos.ok) {
        f.classList.add('hecha');
        b.textContent = hecho;
        for (const x of botones) if (x !== b) x.style.visibility = 'hidden';
        sinMoverla(f, () => sumar(menu, datos.candidatos));
        decir(menu, dicho(datos));
        return;
      }
      for (const x of botones) x.disabled = false;
      // Junto a la palabra y no al pie: ahí no se veía, y el botón parecía trabado.
      const otra = menu.querySelector('[data-md-fallo]');
      const nota = document.createElement('p');
      nota.className = 'md-nota md-fallo';
      nota.dataset.mdFallo = '';
      nota.setAttribute('role', 'alert');
      nota.textContent = fallo + (datos.error || 'sin motivo') + '.';
      sinMoverla(f, () => { if (otra) otra.remove(); f.after(nota); });
    });
  }

  function decidir(menu, b) {
    const d = b.dataset;
    const que = d.mdPropuesta ? d.mdPalabra + ' → ' + d.mdPropuesta : d.mdPalabra;
    const si = d.mdDecide === 'aceptada';
    return enSuFila(menu, b, '', { palabra: d.mdPalabra, propuesta: d.mdPropuesta, que: d.mdDecide },
      si ? 'Aceptada' : 'Descartada', 'No se guardó: ',
      (datos) => (si ? 'Aceptada: ' + que + '. Vale desde el próximo dictado.' : 'Descartada: ' + que + '. No vuelve a salir.')
        + (datos.aviso ? ' ' + datos.aviso : ''));
  }

  async function hacer(menu, b) {
    const que = b.dataset.mdHace;
    const campos = { [CAMPO[que]]: b.dataset.mdValor };
    if (que === 'deshacer') {
      return enSuFila(menu, b, '/deshacer', campos, b.textContent === 'Recuperar' ? 'Recuperada' : 'Deshecho',
        'No se hizo: ', (datos) => datos.dicho);
    }
    // Encender o apagar al juez, y contar, sí cambian el menú entero.
    if (menu.dataset.decidiendo === '1') return;
    menu.dataset.decidiendo = '1';
    const botones = menu.querySelectorAll('[data-md-hace], [data-md-decide]');
    for (const otro of botones) otro.disabled = true;
    if (que === 'aprender') decir(menu, 'Leyendo tus conversaciones… (unos segundos)');
    await enCola(menu, async () => {
      try {
        const datos = await mandar('/' + que, campos);
        pintarVocabulario(menu, datos, datos.ok ? datos.dicho : 'No se hizo: ' + (datos.error || 'sin motivo') + '.');
      } catch (e) {
        for (const otro of botones) otro.disabled = false;
        decir(menu, 'No se hizo: el hub no contestó.');
      }
    });
    setTimeout(() => { menu.dataset.decidiendo = ''; }, PAUSA_MS);
  }

  async function elegir(menu, modelo) {
    if (menu.dataset.ocupado === '1') return;
    menu.dataset.ocupado = '1';
    const pie = menu.querySelector('[data-md-nota]');
    for (const b of menu.querySelectorAll('[data-md-modelo]')) b.disabled = true;
    pie.textContent = modelo === 'apagado' ? 'Soltando la memoria…' : 'Cargando ' + (CORTO[modelo] || modelo) + '… (unos segundos)';
    try {
      const r = await fetch('/api/voz/modelo', {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body: new URLSearchParams({ modelo: modelo }).toString(),
      });
      const datos = await r.json();
      if (datos.ok) {
        pintar(menu, datos);
        // Los demás menús de la página dicen lo mismo.
        for (const otro of document.querySelectorAll('[data-modelo-dictado]')) {
          if (otro !== menu) pintar(otro, datos);
        }
      } else {
        await cargar(menu);
        pie.textContent = datos.error || 'No se pudo cambiar.';
      }
    } catch (e) {
      await cargar(menu);   // vuelve a pintar las opciones: no se quedan apagadas
      pie.textContent = 'No se pudo cambiar: el hub no contestó.';
    } finally {
      menu.dataset.ocupado = '';
    }
  }

  // Cerrado, el rótulo dice lo elegido («Dictado: apagado»): sólo lee un archivo.
  async function rotularTodos(menus) {
    if (!menus.length) return;
    try {
      const r = await fetch('/api/voz/estado?solo=eleccion');
      const e = await r.json();
      for (const m of menus) if (e.selector) rotular(m, e.eleccion);
    } catch (e) { /* el rótulo genérico sirve igual */ }
  }

  function enganchar(raiz) {
    const nuevos = [];
    for (const menu of (raiz || document).querySelectorAll('[data-modelo-dictado]')) {
      if (menu.dataset.enganchado === '1') continue;
      menu.dataset.enganchado = '1';
      nuevos.push(menu);
      menu.addEventListener('toggle', () => { if (menu.open) { cargar(menu); vocabulario(menu); } });
      menu.addEventListener('click', (ev) => {
        const cerca = (sel) => (ev.target && ev.target.closest ? ev.target.closest(sel) : null);
        const d = cerca('[data-md-descargar]');
        if (d && d.dataset && d.dataset.mdDescargar && !d.disabled) { descargar(menu, d.dataset.mdDescargar); return; }
        const v = cerca('[data-md-decide]');
        if (v && v.dataset && v.dataset.mdDecide) { if (!v.disabled) decidir(menu, v); return; }
        const h = cerca('[data-md-hace]');
        if (h && h.dataset && h.dataset.mdHace) { if (!h.disabled) hacer(menu, h); return; }
        const b = cerca('[data-md-modelo]');
        if (b && !b.disabled) elegir(menu, b.dataset.mdModelo);
      });
    }
    rotularTodos(nuevos);
  }

  window.HubModeloDictado = { enganchar: enganchar, pintar: pintar };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => enganchar(document));
  else enganchar(document);
})();
