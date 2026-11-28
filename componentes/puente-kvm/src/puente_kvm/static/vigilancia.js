/* Ajustes → «Avisos de Teams en tu teléfono» (C-0512 del hub, decisión 471).
   La persona marca dos zonas arrastrando sobre la captura y pulsa «Así se ve
   sin nada nuevo»; cada botón guarda en el acto por /api/vigilancia (la
   persona: con Origin), sin «Guardar ajustes». Usa PuenteUI de app.js. */
(function () {
  'use strict';
  const caja = document.getElementById('vigilancia');
  if (!caja || !window.PuenteUI) return;
  const { api, fugaz } = window.PuenteUI;
  const $ = (s) => caja.querySelector(s);
  const cont = $('#pantalla-vigilancia');
  const img = $('#captura-vigilancia');
  const sel = $('.seleccion');
  const estado = $('#vigilancia-estado');
  const zonas = { insignia: JSON.parse(caja.dataset.insignia || 'null'), franja: JSON.parse(caja.dataset.franja || 'null') };
  const NOMBRES = { insignia: 'el icono de Teams', franja: 'la franja de avisos' };
  const VISTAS = {
    ok: 'se ve el Mac', sin_aparato: 'no está conectado al aparato', reposo: 'el Mac está en reposo',
    sin_usb: 'el JetKVM no ve el Mac por USB', sin_senal: 'no llega la imagen del Mac', sin_imagen: 'no llega la imagen del Mac',
  };
  let marcando = null;

  function pintar() {
    const ancho = Number(cont.dataset.ancho), alto = Number(cont.dataset.alto);
    const ex = img.clientWidth / ancho, ey = img.clientHeight / alto;
    for (const nombre of Object.keys(zonas)) {
      const r = zonas[nombre];
      const d = cont.querySelector('[data-zona="' + nombre + '"]');
      d.hidden = !r;
      if (r) Object.assign(d.style, { left: r[0] * ex + 'px', top: r[1] * ey + 'px', width: r[2] * ex + 'px', height: r[3] * ey + 'px' });
    }
  }

  function contar(v) {
    const faltan = Object.keys(NOMBRES).filter((z) => !v.zonas[z]).map((z) => NOMBRES[z]);
    const partes = [];
    if (!v.activa) partes.push('Apagada: no se mira nada.');
    else partes.push('Encendida: ' + (VISTAS[v.vista] || v.vista) + '.');
    if (faltan.length) partes.push('Falta marcar ' + faltan.join(' y ') + '.');
    else if (!v.limpia.insignia) partes.push('Falta «Así se ve sin nada nuevo».');
    if (v.ultima) partes.push('Desde que arrancó el puente, ' + v.ultima + (v.ultima === 1 ? ' novedad.' : ' novedades.'));
    estado.textContent = partes.join(' ');
  }

  async function poner(cuerpo, exito) {
    try {
      const v = await api('/api/vigilancia', cuerpo);
      zonas.insignia = v.insignia; zonas.franja = v.franja;
      pintar(); contar(v);
      if (exito) fugaz(exito);
      return v;
    } catch (e) { fugaz(e.message, true); throw e; }
  }

  $('#vigilancia-activa').addEventListener('change', async (ev) => {
    const activa = ev.target.checked;
    try { await poner({ activa }, activa ? 'Vigilando Teams' : 'Vigilancia apagada'); } catch (e) { ev.target.checked = !activa; }
  });
  for (const b of caja.querySelectorAll('[data-marcar-zona]')) {
    b.addEventListener('click', () => {
      marcando = b.dataset.marcarZona;
      fugaz('Arrastra sobre la imagen rodeando ' + NOMBRES[marcando]);
    });
  }
  $('[data-vigilancia-limpia]').addEventListener('click', () => poner({ limpia: true }, 'Hecho: así se ve sin nada nuevo').catch(() => {}));

  let inicio = null;
  const punto = (e) => {
    const r = img.getBoundingClientRect();
    const ex = Number(cont.dataset.ancho) / r.width, ey = Number(cont.dataset.alto) / r.height;
    return { x: Math.round((e.clientX - r.left) * ex), y: Math.round((e.clientY - r.top) * ey), px: e.clientX - r.left, py: e.clientY - r.top };
  };
  cont.addEventListener('mousedown', (e) => {
    if (!marcando) { fugaz('Pulsa antes «Marcar el icono de Teams» o «Marcar la franja de avisos»'); return; }
    e.preventDefault(); inicio = punto(e); sel.hidden = false;
  });
  window.addEventListener('mousemove', (e) => {
    if (!inicio) return;
    const p = punto(e);
    Object.assign(sel.style, { left: Math.min(p.px, inicio.px) + 'px', top: Math.min(p.py, inicio.py) + 'px',
                               width: Math.abs(p.px - inicio.px) + 'px', height: Math.abs(p.py - inicio.py) + 'px' });
  });
  window.addEventListener('mouseup', async (e) => {
    if (!inicio) return;
    const p = punto(e);
    const r = [Math.min(p.x, inicio.x), Math.min(p.y, inicio.y), Math.abs(p.x - inicio.x), Math.abs(p.y - inicio.y)];
    inicio = null; sel.hidden = true;
    if (r[2] < 8 || r[3] < 8) { fugaz('Muy pequeña: arrastra un poco más', true); return; }
    const nombre = marcando; marcando = null;
    try { await poner({ [nombre]: r }, 'Marcada ' + NOMBRES[nombre] + (nombre === 'insignia' ? ': pulsa «Así se ve sin nada nuevo»' : '')); } catch (err) { /* ya dicho */ }
  });
  img.addEventListener('load', pintar);
  window.addEventListener('resize', pintar);

  // «De ciertas personas» (fase 3) y la agenda de la mañana (473).
  const guardarLista = document.getElementById('vigilancia-personas-guardar');
  if (guardarLista) {
    guardarLista.addEventListener('click', async () => {
      const personas = document.getElementById('vigilancia-personas').value.split('\n').map((x) => x.trim()).filter(Boolean);
      await poner({ personas, solo_personas: document.getElementById('vigilancia-solo').checked },
        personas.length ? 'Lista guardada: ' + personas.length + (personas.length === 1 ? ' persona' : ' personas')
          : 'Lista vacía: el aviso no dirá de quién').catch(() => {});
    });
  }
  const guardarHora = document.getElementById('vigilancia-agenda-guardar');
  if (guardarHora) {
    guardarHora.addEventListener('click', async () => {
      const hora = document.getElementById('vigilancia-agenda').value;
      try {
        await api('/api/vigilancia', { agenda_manana: hora });
        fugaz(hora ? 'Claude leerá la agenda a las ' + hora + ', de lunes a viernes' : 'La agenda de la mañana no se leerá');
      } catch (e) { fugaz(e.message, true); }
    });
  }
  const instalarOcr = document.getElementById('ocr-instalar');
  async function mirarOcr() {
    try {
      const o = (await api('/api/vigilancia')).ocr || {};
      const placa = document.getElementById('ocr-placa');
      placa.textContent = { instalado: 'lector instalado', instalando: 'instalando… (unos minutos)', error: 'falló: ' + (o.error || '') }[o.estado] || 'sin lector';
      instalarOcr.hidden = o.estado === 'instalado' || o.estado === 'instalando';
      if (o.estado === 'instalando') setTimeout(mirarOcr, 5000);
    } catch (e) { /* lo dirá la próxima vez */ }
  }
  if (instalarOcr) {
    instalarOcr.addEventListener('click', async () => {
      try { await api('/api/ocr', {}); fugaz('Instalando el lector: tarda unos minutos'); mirarOcr(); } catch (e) { fugaz(e.message, true); }
    });
  }

  // «Ver el Mac desde el teléfono» (decisión 472 del hub y su enmienda): aquí o desde el teléfono, y se guarda.
  const botonMovil = document.getElementById('movil-boton');
  if (botonMovil) {
    botonMovil.addEventListener('click', async () => {
      const encender = botonMovil.dataset.encendido !== 'si';
      try {
        const m = await api('/api/movil', { encendido: encender });
        botonMovil.dataset.encendido = m.encendido ? 'si' : 'no';
        botonMovil.textContent = m.encendido ? 'Apagar' : 'Encender';
        document.getElementById('movil-placa').textContent = m.encendido ? 'encendido' : 'apagado';
        fugaz(m.encendido ? 'Puedes ver el Mac desde el teléfono, también si el puente se reinicia' : 'Apagado: el teléfono ya no ve el Mac (desde él se puede volver a encender)');
      } catch (e) { fugaz(e.message, true); }
    });
  }
  api('/api/vigilancia').then(contar).catch(() => { estado.textContent = 'No pude preguntar cómo está la vigilancia.'; });
  window.PuenteVigilancia = { zonas, pintar };
})();
