/* «Archivos» (C-0633, decisión 544 del hub): lo que Claude le dejó a la persona,
   para bajarlo sin salir del puente, y subirle uno a él. Un panel encima: ni el
   vídeo del Mac ni la terminal se enteran.
   En su propio archivo: si esto falla, espacio.js, que lleva la terminal, sigue.
   Todo con textContent: los nombres vienen de fuera, nunca son HTML. */
(function () {
  'use strict';

  // El de la cabecera y, en el teléfono con Claude delante, el de su barra.
  const botones = document.querySelectorAll('[data-archivos-abrir]');
  const UI = window.PuenteUI;
  if (!botones.length || !UI) return;

  const LIMITE = 64 * 1024 * 1024;
  // El programa de antes sirve ya esta página, pero no conoce la ruta.
  const VIEJO = 'Falta reiniciar el puente para usar Archivos: pulsa «Reiniciar el puente» en el aviso de arriba. '
    + 'Mientras, los tienes en el Intercambio del hub.';

  // Un 404 del hub trae su motivo; el de quien no conoce la ruta, no.
  const esViejo = (estado, dicho) => estado === 405
    || (estado === 404 && ['', 'Not Found', 'HTTP 404', 'Aquí no hay nada.'].includes(dicho || ''));

  let panel = null;    // el abierto: { cargar }
  let subiendo = '';   // lo que se está subiendo, dicho para la persona; sigue si se cierra el panel
  let cancelar = null; // con la red muda, el navegador tarda minutos en rendirse

  function crear(etiqueta, clase, texto) {
    const e = document.createElement(etiqueta);
    if (clase) e.className = clase;
    if (texto !== undefined) e.textContent = texto;
    return e;
  }

  function peso(b) {
    if (typeof b !== 'number') return '';
    if (b < 1024) return b + ' B';
    if (b < 1024 * 1024) return Math.round(b / 1024) + ' KB';
    return (b / 1024 / 1024).toFixed(1).replace('.', ',') + ' MB';
  }

  function cuando(iso) {
    const d = new Date(iso);
    if (!iso || isNaN(d)) return '';
    const hora = d.toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit' });
    if (d.toDateString() === new Date().toDateString()) return 'hoy, ' + hora;
    return d.toLocaleDateString('es', { day: 'numeric', month: 'short' }) + ', ' + hora;
  }

  function pintarLista(ul, archivos, cual, vacio) {
    ul.textContent = '';
    if (!archivos.length) { ul.append(crear('li', 'sub', vacio)); return; }
    for (const a of archivos) {
      const li = crear('li');
      const datos = crear('div');
      datos.append(crear('div', '', a.nombre), crear('p', 'sub', [peso(a.bytes), cuando(a.cuando)].filter(Boolean).join(' · ')));
      const bajar = crear('a', cual === 'de-claude' ? 'boton cta' : 'boton', 'Descargar');
      bajar.href = '/api/archivos/' + cual + '/' + encodeURIComponent(a.nombre);
      bajar.download = a.nombre;
      bajar.setAttribute('aria-label', 'Descargar ' + a.nombre);
      li.append(datos, bajar);
      ul.append(li);
    }
  }

  function decirSubida(texto) {
    subiendo = texto;
    if (panel) panel.pintarSubida();
  }

  // Con XMLHttpRequest y no con fetch: es el que dice cuánto va, y con la red de un
  // teléfono un archivo grande tarda.
  function subir(archivo) {
    if (archivo.size > LIMITE) { UI.fugaz('Pesa ' + peso(archivo.size) + ' y caben hasta 64 MB.', true); return; }
    if (!archivo.size) { UI.fugaz('Ese archivo está vacío.', true); return; }
    const x = new XMLHttpRequest();
    const cuerpo = new FormData();
    cuerpo.append('archivo', archivo, archivo.name);
    const fin = (error, nombre) => {
      cancelar = null;
      decirSubida('');
      if (error) UI.fugaz('No se subió: ' + error, true);
      else UI.fugaz('Subido. Dile a Claude: «recoge ' + nombre + '».');
      if (panel) panel.cargar();
    };
    x.upload.onprogress = (e) => {
      if (e.lengthComputable) decirSubida('Subiendo «' + archivo.name + '»… ' + Math.round(e.loaded / e.total * 100) + ' %');
    };
    x.onload = () => {
      let d = null;
      try { d = JSON.parse(x.responseText); } catch (e) { d = null; }
      if (x.status === 200 && d) fin('', d.nombre);
      else fin(esViejo(x.status, d && d.detail) ? VIEJO : (d && d.detail) || 'HTTP ' + x.status);
    };
    x.onabort = () => fin('la cancelaste.');
    x.onerror = () => fin('se cortó la conexión. Vuelve a intentarlo.');
    x.open('POST', '/api/archivos');
    cancelar = () => x.abort();
    decirSubida('Subiendo «' + archivo.name + '»…');
    x.send(cuerpo);
  }

  function abrir() {
    if (panel) return;
    const velo = crear('div', 'velo');
    const caja = crear('div', 'dialogo dialogo-reuniones dialogo-archivos');
    caja.setAttribute('role', 'dialog');
    caja.setAttribute('aria-modal', 'true');
    caja.setAttribute('aria-labelledby', 'archivos-titulo');
    const titulo = crear('h2', '', 'Archivos');
    titulo.id = 'archivos-titulo';
    const estado = crear('p', 'reuniones-estado', 'Pidiendo los archivos…');
    estado.setAttribute('role', 'status');

    const cuerpo = crear('div', 'archivos-cuerpo');
    cuerpo.hidden = true;
    const deClaude = crear('section'), paraClaude = crear('section');
    const listaDe = crear('ul', 'archivos-lista'), listaPara = crear('ul', 'archivos-lista');
    deClaude.append(crear('h3', '', 'De Claude'), listaDe);
    const elegir = crear('input');
    elegir.type = 'file';
    elegir.hidden = true;
    const subirlo = crear('button', 'archivos-subir', 'Subir un archivo');
    subirlo.type = 'button';
    const progreso = crear('p', 'sub');
    progreso.setAttribute('role', 'status');
    paraClaude.append(crear('h3', '', 'Para Claude'),
      crear('p', 'sub', 'Sube uno y dile en el chat que lo recoja. Hasta 64 MB.'), elegir, subirlo, progreso, listaPara);
    cuerpo.append(deClaude, paraClaude);

    const fila = crear('div', 'fila');
    const cerrarlo = crear('button', '', 'Cerrar');
    cerrarlo.type = 'button';
    fila.append(cerrarlo);
    caja.append(titulo, estado, cuerpo, fila);
    velo.append(caja);

    const tecla = (e) => { if (e.key === 'Escape') cerrar(); };
    function cerrar() {
      velo.remove();
      document.removeEventListener('keydown', tecla);
      panel = null;
    }
    const este = {
      pintarSubida() {
        progreso.textContent = subiendo;
        progreso.hidden = !subiendo;
        subirlo.textContent = subiendo ? 'Cancelar la subida' : 'Subir un archivo';
      },
      async cargar() {
        try {
          const r = await UI.api('/api/archivos');
          if (panel !== este) return;  // se cerró mientras llegaba
          pintarLista(listaDe, r.de_claude, 'de-claude', 'Aún no hay ninguno. Pídeselo: «hazme un PDF con esto y déjamelo».');
          pintarLista(listaPara, r.para_claude, 'para-claude', 'No le has subido ninguno.');
          estado.hidden = true;
          cuerpo.hidden = false;
        } catch (e) {
          if (panel !== este) return;
          estado.hidden = false;
          estado.className = 'aviso riesgo reuniones-estado';
          estado.textContent = esViejo(e.status, e.message) ? VIEJO : 'No pude pedir los archivos: ' + e.message;
        }
      },
    };
    panel = este;
    subirlo.addEventListener('click', () => { if (cancelar) cancelar(); else elegir.click(); });
    elegir.addEventListener('change', () => {
      const a = elegir.files[0];
      elegir.value = '';  // el mismo, otra vez, también cuenta
      if (a) subir(a);
    });
    cerrarlo.addEventListener('click', cerrar);
    velo.addEventListener('click', (e) => { if (e.target === velo) cerrar(); });
    document.addEventListener('keydown', tecla);
    document.body.append(velo);
    cerrarlo.focus();
    este.pintarSubida();
    este.cargar();
  }

  for (const b of botones) b.addEventListener('click', abrir);
  window.PuenteArchivos = {
    abrir,
    /** Si está abierto, vuelve a pedir las listas; dice si lo estaba. */
    refrescar() { if (panel) panel.cargar(); return !!panel; },
  };
})();
