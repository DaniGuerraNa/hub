/* El gestor de archivos en el navegador (C-0526, decisión 489).
 *
 * Sólo se carga con «Editar archivos» encendido. Lo que decide si algo se
 * puede hacer es el hub (`gestor.py`), no esto: aquí sólo se recogen los
 * gestos —soltar, pegar, arrastrar una fila sobre una carpeta, renombrar,
 * guardar— y se mandan. Si el hub dice que no, se dice en llano.
 *
 * Dos pantallas:
 *   /archivos         subir (elegir, soltar o pegar), nueva carpeta, mover, renombrar
 *   /archivos/abrir   guardar lo editado (Ctrl+S), renombrar
 *
 * Se prueba ejecutándolo (`tests/test_gestor_js.py`, regla dura 11).
 */
(function () {
  const estado = document.getElementById('gestor-estado') || document.getElementById('editor-estado');

  function decir(texto) {
    if (estado) estado.textContent = texto || '';
  }

  async function fallo(mensaje) {
    decir('');
    if (window.HubUI) await window.HubUI.avisar({ titulo: 'No se pudo', mensaje });
    else decir(mensaje);
  }

  /* Un POST que contesta JSON. El `Origin` lo pone el navegador, y el hub lo
   * exige (decisión 162). Un `ok: false` es un error con el mensaje del hub. */
  async function enviar(url, datos) {
    const r = await fetch(url, {
      method: 'POST', body: datos, credentials: 'same-origin', headers: { Accept: 'application/json' },
    });
    let j = null;
    try { j = await r.json(); } catch (_) { /* un 404 o un 500 sin JSON */ }
    if (!r.ok || !j || j.ok === false) {
      const motivo = (j && (j.error || (j.fallos || []).join('; '))) || `el hub contestó ${r.status}`;
      const error = new Error(motivo);
      error.respuesta = j;
      throw error;
    }
    return j;
  }

  function formulario(campos) {
    const datos = new FormData();
    Object.entries(campos).forEach(([k, v]) => datos.append(k, v));
    return datos;
  }

  function recargar() {
    window.location.reload();
  }

  /* Renombrar es mover a la misma carpeta con otro nombre. */
  async function renombrar(ruta, carpeta, nombre, alTerminar) {
    if (!window.HubUI) return;
    const nuevo = await window.HubUI.preguntar({
      titulo: 'Renombrar', etiqueta: 'Nombre nuevo', valor: nombre, aceptar: 'Renombrar',
    });
    if (!nuevo || nuevo === nombre) return;
    try {
      const j = await enviar('/archivos/mover', formulario({ origen: ruta, carpeta, nombre: nuevo }));
      alTerminar(j);
    } catch (e) {
      await fallo(e.message);
    }
  }

  // ───────────────────────────── la lista ─────────────────────────────
  const barra = document.getElementById('gestor-barra');
  if (barra) {
    const carpeta = barra.dataset.carpeta;
    const tarjeta = barra.closest('.tarjeta');

    /* Lo pegado del portapapeles llega como «image.png» o «blob»: ése se
     * renombra con la hora (`pegado`). Un archivo copiado en el explorador
     * trae su nombre de verdad y lo conserva. */
    const GENERICO = /^(image|blob)(\.[a-z0-9]+)?$/i;

    async function subir(archivos, destino, pegado) {
      if (tarjeta) tarjeta.classList.remove('encima');
      const datos = new FormData();
      datos.append('carpeta', destino || carpeta);
      if (pegado) datos.append('pegado', '1');
      archivos.forEach((a) => datos.append('archivo', a, a.name));
      decir(archivos.length === 1 ? `Subiendo «${archivos[0].name}»…` : `Subiendo ${archivos.length} archivos…`);
      try {
        await enviar('/archivos/subir', datos);
        return true;
      } catch (e) {
        await fallo(e.message);
        // Lo que sí entró, entró: se recarga igual para verlo.
        return !!(e.respuesta && e.respuesta.subidos && e.respuesta.subidos.length);
      }
    }

    async function subirYVer(archivos, destino) {
      if (await subir(archivos, destino, false)) recargar();
    }

    const elegir = document.getElementById('gestor-elegir');
    if (elegir) {
      elegir.addEventListener('change', () => {
        if (elegir.files && elegir.files.length) subirYVer(Array.from(elegir.files));
      });
    }

    if (tarjeta && window.HubSoltar) {
      window.HubSoltar.zona(tarjeta, (archivos) => subirYVer(archivos));
      window.HubSoltar.pegar(document, async (archivos) => {
        // Con «Nueva carpeta» o «Renombrar» abiertos, pegar no es subir.
        if (document.querySelector('dialog[open]')) return;
        const genericos = archivos.filter((a) => GENERICO.test(a.name));
        const conNombre = archivos.filter((a) => !GENERICO.test(a.name));
        let alguno = false;
        if (genericos.length) alguno = (await subir(genericos, null, true)) || alguno;
        if (conNombre.length) alguno = (await subir(conNombre, null, false)) || alguno;
        if (alguno) recargar();
      });
    }

    const nueva = document.getElementById('gestor-nueva-carpeta');
    if (nueva) {
      nueva.addEventListener('click', async () => {
        if (!window.HubUI) return;
        const nombre = await window.HubUI.preguntar({
          titulo: 'Nueva carpeta', etiqueta: 'Nombre', aceptar: 'Crear', cta: true,
        });
        if (!nombre) return;
        try {
          await enviar('/archivos/carpeta', formulario({ carpeta, nombre }));
          recargar();
        } catch (e) {
          await fallo(e.message);
        }
      });
    }

    /* Arrastrar una fila sobre una carpeta (o sobre «.. subir») la mueve allí.
     * Un tipo propio y no `text/plain`: así soltar un texto cualquiera de otra
     * ventana no mueve nada. */
    const TIPO = 'text/x-hub-ruta';
    document.querySelectorAll('.fila-arch[draggable="true"][data-ruta]').forEach((fila) => {
      fila.addEventListener('dragstart', (e) => {
        e.dataTransfer.setData(TIPO, fila.dataset.ruta);
        e.dataTransfer.effectAllowed = 'move';
      });
    });

    document.querySelectorAll('[data-carpeta-destino]').forEach((destino) => {
      const lleva = (e) => !!e.dataTransfer && Array.from(e.dataTransfer.types || []).includes(TIPO);
      destino.addEventListener('dragover', (e) => {
        if (!lleva(e)) return;
        e.preventDefault();
        destino.classList.add('encima');
      });
      destino.addEventListener('dragleave', (e) => {
        if (!e.relatedTarget || !destino.contains(e.relatedTarget)) destino.classList.remove('encima');
      });
      destino.addEventListener('drop', async (e) => {
        destino.classList.remove('encima');
        if (!lleva(e)) return;
        e.preventDefault();
        e.stopPropagation();
        const origen = e.dataTransfer.getData(TIPO);
        const hacia = destino.dataset.carpetaDestino;
        if (!origen || origen === hacia) return;
        decir('Moviendo…');
        try {
          await enviar('/archivos/mover', formulario({ origen, carpeta: hacia, nombre: '' }));
          recargar();
        } catch (err) {
          await fallo(err.message);
        }
      });
      // Archivos de fuera soltados sobre una carpeta: dentro de ella.
      if (window.HubSoltar) {
        window.HubSoltar.zona(destino, (archivos, e) => {
          e.stopPropagation();
          subirYVer(archivos, destino.dataset.carpetaDestino);
        });
      }
    });

    document.querySelectorAll('.fila-arch .renombrar').forEach((boton) => {
      boton.addEventListener('click', () => {
        const fila = boton.closest('[data-ruta]');
        if (fila) renombrar(fila.dataset.ruta, carpeta, boton.dataset.nombre, recargar);
      });
    });
  }

  // ──────────────────────────── el archivo ────────────────────────────
  const acciones = document.getElementById('archivo-acciones');
  if (acciones) {
    acciones.querySelectorAll('.renombrar').forEach((boton) => {
      boton.addEventListener('click', () => {
        renombrar(acciones.dataset.ruta, acciones.dataset.carpeta, boton.dataset.nombre, (j) => {
          window.location.href = '/archivos/abrir?ruta=' + encodeURIComponent(j.ruta);
        });
      });
    });
  }

  const editor = document.getElementById('editor-gestor');
  if (editor) {
    const area = editor.querySelector('textarea');
    const huella = editor.querySelector('input[name=huella]');
    let guardado = area.value;
    const sucio = () => area.value !== guardado;

    area.addEventListener('input', () => decir(sucio() ? 'Sin guardar' : ''));

    /* El tabulador escribe un tabulador: en un editor de código, saltar al
     * botón siguiente es perder lo que se estaba escribiendo. */
    area.addEventListener('keydown', (e) => {
      if (e.key === 'Tab' && !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        area.setRangeText('\t', area.selectionStart, area.selectionEnd, 'end');
        area.dispatchEvent(new Event('input'));
      }
    });

    document.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && (e.key === 's' || e.key === 'S')) {
        e.preventDefault();
        editor.requestSubmit ? editor.requestSubmit() : editor.dispatchEvent(new Event('submit'));
      }
    });

    editor.addEventListener('submit', async (e) => {
      e.preventDefault();
      decir('Guardando…');
      const enviado = area.value;
      try {
        const j = await enviar('/archivos/guardar', new FormData(editor));
        huella.value = j.huella;
        guardado = enviado;
        decir(sucio() ? 'Sin guardar' : 'Guardado.');
      } catch (err) {
        await fallo(err.message);
        decir('Sin guardar');   // después del aviso, que limpia el estado
      }
    });

    window.addEventListener('beforeunload', (e) => {
      if (!sucio()) return;
      e.preventDefault();
      e.returnValue = '';
    });
  }
})();
