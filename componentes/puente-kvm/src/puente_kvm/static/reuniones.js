/* Reuniones para Claude (decisión 494 del hub): ella elige qué reunión grabada
   puede leer Claude y qué partes. La lista la da el hub, a través del puente;
   guardar es un POST por cada reunión que cambió. Se abre con su botón o sola
   cuando Claude la pide (`pedir_reunion`), con su motivo.
   Todo con textContent: los títulos y el motivo de Claude son texto, nunca HTML. */
(function () {
  'use strict';

  const tarjeta = document.getElementById('reuniones-claude');
  const UI = window.PuenteUI;
  if (!tarjeta || !UI) return;
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));

  const PARTES = [['transcripcion', 'Transcripción'], ['resumen', 'Resumen'], ['fotos', 'Fotos']];
  const ESTADOS = {
    grabando: ['grabando', 'riesgo'], 'sin-procesar': ['sin procesar', 'espera'],
    procesando: ['procesando', 'accion'], hecho: ['lista', 'ok'], fallo: ['falló al procesarla', 'riesgo'],
  };
  const MOTIVO_MAX = 300;
  const QUITAR = 'Lo que Claude ya leyó no se borra de su conversación.';

  let pedido = null;   // el pedido abierto de Claude, según el sondeo de app.js
  let visto = '';      // el último pedido que abrió el panel solo: cada uno, una vez
  let dialogo = null;  // el panel abierto: { cerrar, pintarPedido }

  function duracion(s) {
    if (typeof s !== 'number' || !(s >= 0)) return '';
    const m = Math.round(s / 60);
    if (m < 60) return (m || '<1') + ' min';
    return Math.floor(m / 60) + ' h ' + String(m % 60).padStart(2, '0') + ' min';
  }

  function fecha(iso) {
    const d = new Date(iso);
    if (!iso || isNaN(d)) return iso || '';
    return d.toLocaleDateString('es', { weekday: 'short', day: 'numeric', month: 'short' }) + ', '
      + d.toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit' });
  }

  const motivoDe = (p) => String((p && p.motivo) || '').slice(0, MOTIVO_MAX);

  // La tarjeta del panel: si Claude espera, lo dice con su motivo y «Elegir».
  function pintarTarjeta() {
    $('#reuniones-pedido').hidden = !pedido;
    $('#reuniones-pedido-motivo').textContent = pedido ? '«' + motivoDe(pedido) + '»' : '';
    if (dialogo) dialogo.pintarPedido();
  }

  window.PuenteReunionesClaude = (p) => {
    const antes = pedido ? pedido.id : '';
    pedido = p && p.id ? p : null;
    if ((pedido ? pedido.id : '') !== antes) pintarTarjeta();
    if (pedido && pedido.id !== visto) {
      visto = pedido.id;
      if (!dialogo) abrir();
    }
  };

  function crear(etiqueta, clase, texto) {
    const e = document.createElement(etiqueta);
    if (clase) e.className = clase;
    if (texto !== undefined) e.textContent = texto;
    return e;
  }

  function fila(r) {
    const li = crear('li', 'reunion-item');
    const cab = crear('div', 'reunion-cab');
    cab.append(crear('b', 'reunion-titulo', r.titulo || 'Reunión sin título'));
    const est = ESTADOS[r.estado] || [r.estado || '¿?', ''];
    const placa = crear('span', 'placa ' + est[1], est[0]);
    cab.append(placa);
    const datos = crear('div', 'sub reunion-datos', [fecha(r.fecha), duracion(r.duracion_s)].filter(Boolean).join(' · '));
    const partes = crear('div', 'fila reunion-partes');
    const antes = new Set(r.partes || []);
    for (const [clave, texto] of PARTES) {
      const l = crear('label', 'casilla');
      const c = document.createElement('input');
      c.type = 'checkbox';
      c.dataset.parte = clave;
      c.checked = antes.has(clave);
      l.append(c, crear('span', '', texto));
      partes.append(l);
    }
    li.append(cab, datos, partes);
    li.dataset.reunion = r.id;
    const marcadas = () => $$('input[data-parte]', li).filter((c) => c.checked).map((c) => c.dataset.parte);
    return {
      li, id: r.id, marcadas,
      cambio: () => marcadas().join() !== PARTES.map(([k]) => k).filter((k) => antes.has(k)).join(),
      // Algo que ya estaba compartido y ahora se desmarca.
      quita: () => [...antes].some((k) => PARTES.some(([p]) => p === k) && !marcadas().includes(k)),
    };
  }

  async function abrir() {
    if (dialogo) return;
    const velo = crear('div', 'velo');
    const caja = crear('div', 'dialogo dialogo-reuniones');
    caja.setAttribute('role', 'dialog');
    caja.setAttribute('aria-modal', 'true');
    caja.setAttribute('aria-labelledby', 'reuniones-titulo');
    const titulo = crear('h2', '', 'Reuniones para Claude');
    titulo.id = 'reuniones-titulo';
    const motivo = crear('div', 'aviso accion dialogo-motivo');
    motivo.setAttribute('role', 'status');
    const ayuda = crear('p', 'sub', 'Marca qué puede leer Claude de cada reunión. Queda compartido hasta que lo quites; '
      + 'el audio no se comparte nunca.');
    const estado = crear('p', 'reuniones-estado', 'Pidiendo las reuniones al hub…');
    estado.setAttribute('role', 'status');
    const lista = crear('ul', 'reuniones-lista');
    lista.hidden = true;
    const quitar = crear('p', 'aviso riesgo reuniones-quitar', QUITAR);
    quitar.hidden = true;
    const botones = crear('div', 'fila');
    const no = crear('button', '', 'Cancelar');
    no.type = 'button';
    const guardar = crear('button', 'cta', 'Guardar');
    guardar.type = 'button';
    guardar.disabled = true;
    botones.append(no, guardar);
    caja.append(titulo, motivo, ayuda, estado, lista, quitar, botones);
    velo.append(caja);

    let filas = [];
    const tecla = (e) => { if (e.key === 'Escape') cerrar(); };
    // Cerrar sin decidir (Esc, fuera): el pedido de Claude sigue abierto y la tarjeta lo dice.
    function cerrar() {
      velo.remove();
      document.removeEventListener('keydown', tecla);
      dialogo = null;
    }
    function pintarPedido() {
      motivo.hidden = !pedido;
      motivo.textContent = '';
      if (pedido) motivo.append(crear('b', '', 'Claude te pide una reunión: '), document.createTextNode('«' + motivoDe(pedido) + '»'));
      no.textContent = pedido ? 'Ahora no' : 'Cancelar';
    }
    dialogo = { cerrar, pintarPedido };
    pintarPedido();

    async function cerrarPedido(como) {
      const p = pedido;
      if (!p) return;
      try {
        await UI.api('/api/reuniones/pedido/' + encodeURIComponent(p.id) + '/cerrar', { como });
      } catch (e) {
        if (e.status !== 409) throw e;  // ya no estaba abierto (otro lo sustituyó): nada que cerrar
      }
      if (pedido === p) { pedido = null; pintarTarjeta(); }
    }

    no.addEventListener('click', async () => {
      no.disabled = true;
      try {
        if (pedido) { await cerrarPedido('descartado'); UI.fugaz('Claude sabe que ahora no le compartes ninguna.'); }
        cerrar();
      } catch (e) { UI.fugaz(e.message, true); no.disabled = false; }
    });

    guardar.addEventListener('click', async () => {
      guardar.disabled = true;
      try {
        for (const f of filas.filter((x) => x.cambio())) {
          await UI.api('/api/reuniones/' + encodeURIComponent(f.id) + '/compartir', { partes: f.marcadas() });
        }
        await cerrarPedido('guardado');
        const n = filas.filter((f) => f.marcadas().length).length;
        UI.fugaz(n ? 'Guardado: Claude puede leer ' + n + (n === 1 ? ' reunión' : ' reuniones') + ', sólo lo marcado.'
          : 'Guardado: Claude no tiene ninguna reunión compartida.');
        cerrar();
      } catch (e) {
        UI.fugaz(e.message, true);
        guardar.disabled = false;
      }
    });

    velo.addEventListener('click', (e) => { if (e.target === velo) cerrar(); });
    lista.addEventListener('change', () => { quitar.hidden = !filas.some((f) => f.quita()); });
    document.addEventListener('keydown', tecla);
    document.body.append(velo);
    no.focus();

    try {
      const r = await UI.api('/api/reuniones');
      if (!dialogo || dialogo.cerrar !== cerrar) return;  // se cerró mientras llegaba
      filas = (r.reuniones || []).map(fila);
      if (!filas.length) {
        guardar.hidden = true;
        estado.textContent = 'Aún no hay reuniones grabadas en el puente: se graban con «● Estoy en reunión», arriba de la pantalla del Mac.';
        return;
      }
      estado.hidden = true;
      lista.hidden = false;
      for (const f of filas) lista.append(f.li);
      guardar.disabled = false;
      const primera = $('input[data-parte]', lista);
      if (primera) primera.focus();
    } catch (e) {
      guardar.hidden = true;  // sin lista no hay nada que guardar
      estado.className = 'aviso riesgo reuniones-estado';
      estado.textContent = e.status === 503 ? e.message
        : 'No pude pedir las reuniones: ' + e.message;
    }
  }

  tarjeta.addEventListener('click', (e) => {
    if (e.target.closest('[data-reuniones-abrir]')) abrir();
  });
})();
