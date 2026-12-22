/* /movil, en el teléfono (decisión 472 del hub): la imagen del Mac cada pocos
   segundos y lo nuevo de Teams; y pedirle a Claude que mire (473), que sólo
   navega. Desde aquí no se toca el Mac: para eso, «Abrir el puente completo» (C-0601).
   Sin app.js: esta página no es la web del puente. */
(function () {
  'use strict';
  const $ = (s) => document.querySelector(s);

  // El interruptor, también desde aquí (enmienda de la 472): encender o apagar y volver a cargar.
  async function interruptor(encendido) {
    try {
      const r = await fetch('/movil/interruptor', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ encendido }) });
      let d = {};
      try { d = await r.json(); } catch (e) { /* sin cuerpo */ }
      if (!r.ok) throw new Error(d.detail || ('HTTP ' + r.status));
      location.reload();
    } catch (e) { $('#movil-interruptor-estado').textContent = e.message; }
  }
  // «Usar el puente completo desde fuera», apagado: encenderlo pide que la terminal
  // remota esté abierta en el hub. Lo que conteste el puente se enseña tal cual.
  const botonCompleto = $('#movil-completo-encender');
  if (botonCompleto) {
    botonCompleto.addEventListener('click', async () => {
      const motivo = $('#movil-completo-motivo');
      try { await enviar('/movil/interruptor', { completo: true }); location.reload(); }
      catch (e) { motivo.textContent = e.message; motivo.hidden = false; }
    });
  }
  if ($('#movil-encender')) {
    $('#movil-encender').addEventListener('click', () => interruptor(true));
    window.PuenteMovil = { interruptor };
    return;  // apagado: ni imagen ni estado
  }
  $('#movil-apagar').addEventListener('click', () => interruptor(false));
  const CADA_MS = 2000;
  const VISTAS = {
    ok: ['Se ve el Mac', 'ok'], sin_aparato: ['Sin conexión con el JetKVM', 'riesgo'], reposo: ['Mac en reposo', 'espera'],
    sin_usb: ['El JetKVM no ve el Mac', 'riesgo'], sin_senal: ['Sin imagen del Mac', 'riesgo'], sin_imagen: ['Sin imagen del Mac', 'riesgo'],
  };
  const ZONAS = { insignia: 'Globo en el icono de Teams', franja: 'Un aviso de Teams' };
  const img = $('#movil-imagen');
  const sin = $('#movil-sin');
  const caja = $('#movil-pantalla');
  let urlAnterior = null;
  let cerca = false;

  function hace(t) {
    const s = Math.max(0, Math.round(Date.now() / 1000 - t));
    if (s < 60) return 'ahora';
    if (s < 3600) return 'hace ' + Math.round(s / 60) + ' min';
    return 'a las ' + new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }

  async function imagen() {
    const ancho = Math.min(1920, Math.round(caja.clientWidth * (window.devicePixelRatio || 1) * (cerca ? 2.2 : 1)));
    try {
      const r = await fetch('/movil/pantalla.jpg?ancho=' + Math.max(320, ancho), { cache: 'no-store' });
      if (!r.ok) {
        let motivo = 'HTTP ' + r.status;
        try { motivo = (await r.json()).detail || motivo; } catch (e) { /* sin cuerpo */ }
        throw new Error(motivo);
      }
      const url = URL.createObjectURL(await r.blob());
      img.src = url;
      img.hidden = false; sin.hidden = true;
      if (urlAnterior) URL.revokeObjectURL(urlAnterior);
      urlAnterior = url;
      $('#movil-hora').textContent = 'Imagen de ' + new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    } catch (e) {
      img.hidden = true; sin.hidden = false;
      sin.textContent = 'No llega la imagen: ' + e.message;
    }
  }

  async function estado() {
    try {
      const r = await fetch('/movil/estado', { cache: 'no-store' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const e = await r.json();
      pintarPedidos(e.pedidos);
      const [texto, clase] = VISTAS[e.vista] || [e.vista, 'espera'];
      const placa = $('#movil-vista');
      placa.textContent = texto; placa.className = 'placa ' + clase;
      const ul = $('#movil-novedades');
      const lista = (e.recientes || []).slice().reverse();
      ul.replaceChildren(...(lista.length ? lista.map((n) => {
        const li = document.createElement('li');
        li.textContent = (ZONAS[n.zona] || 'Algo nuevo') + (n.quien ? ' de ' + n.quien : '') + ' · ' + hace(n.t);
        return li;
      }) : [Object.assign(document.createElement('li'), {
        textContent: e.vigilancia && e.vigilancia.activa ? 'Nada desde que arrancó el puente.' : 'La vigilancia de Teams está apagada en el puente.',
      })]));
    } catch (e) { /* la imagen ya dice si no llega */ }
  }

  const ESTADOS = { trabajando: 'Claude está mirando…', hecho: 'Hecho', error: 'No salió', parado: 'Parado' };

  function pintarPedidos(pd) {
    if (!pd) return;
    const en = pd.en_marcha;
    $('#movil-parar').hidden = !en;
    $('#movil-enviar').disabled = !!en;
    $('#movil-pedido-estado').textContent = en ? ESTADOS.trabajando : '';
    const ul = $('#movil-respuestas');
    ul.replaceChildren(...(pd.ultimos || []).slice(0, 5).map((p) => {
      const li = document.createElement('li');
      const q = document.createElement('p');
      q.className = 'pregunta';
      q.textContent = p.texto + ' · ' + (ESTADOS[p.estado] || p.estado) + ' · ' + hace(p.t);
      const r = document.createElement('p');
      r.className = 'respuesta';
      r.textContent = p.respuesta || (p.estado === 'trabajando' ? '…' : '');
      li.append(q, r);
      return li;
    }));
  }

  async function enviar(ruta, cuerpo) {
    const r = await fetch(ruta, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cuerpo || {}) });
    let datos = {};
    try { datos = await r.json(); } catch (e) { /* sin cuerpo */ }
    if (!r.ok) throw new Error(datos.detail || ('HTTP ' + r.status));
    return datos;
  }

  $('#movil-pedir').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const texto = $('#movil-texto').value.trim();
    if (!texto) return;
    try {
      await enviar('/movil/pedir', { texto });
      $('#movil-texto').value = '';
      await estado();
    } catch (e) { $('#movil-pedido-estado').textContent = e.message; }
  });
  $('#movil-parar').addEventListener('click', async () => {
    try { await enviar('/movil/parar'); await estado(); } catch (e) { $('#movil-pedido-estado').textContent = e.message; }
  });

  $('#movil-cerca').addEventListener('click', () => {
    cerca = !cerca;
    caja.classList.toggle('cerca', cerca);
    $('#movil-cerca').textContent = cerca ? 'Ajustar' : 'Acercar';
    imagen();
  });

  async function vuelta() {
    if (!document.hidden) { await imagen(); await estado(); }
    setTimeout(vuelta, CADA_MS);
  }
  vuelta();
  window.PuenteMovil = { imagen, estado, enviar, interruptor };
})();
