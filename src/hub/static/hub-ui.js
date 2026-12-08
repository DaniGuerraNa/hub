/* Diálogos propios en lugar de alert/confirm/prompt del navegador.
 *
 * Los nativos bloquean el hilo, no se pueden estilar y en una app donde se pasan
 * horas se sienten ajenos. Se usa <dialog>, que ya trae Esc, foco y backdrop sin
 * ninguna librería.
 *
 * Todas devuelven una promesa: `if (await HubUI.confirmar({...}))`.
 */
(function () {
  // Cada diálogo se nombra con su título (C-0347): sin `aria-labelledby` un
  // lector de pantalla anunciaba «diálogo» sin decir cuál. Un id por diálogo:
  // uno puede abrirse mientras se cierra otro.
  let dialogos = 0;
  function construir({ titulo, cuerpo, botones }) {
    const dlg = document.createElement('dialog');
    const id = `hub-dlg-${++dialogos}`;
    dlg.className = 'dlg';
    dlg.setAttribute('aria-labelledby', id);
    dlg.innerHTML = `
      <form method="dialog">
        <h3 id="${id}">${titulo || ''}</h3>
        <div class="dlg-cuerpo">${cuerpo || ''}</div>
        <div class="dlg-pie">${botones}</div>
      </form>`;
    document.body.appendChild(dlg);
    // Enter en un campo envía el formulario con su PRIMER botón de envío, que
    // es «Cancelar»: renombrar con Enter cerraba el cuadro sin guardar y la
    // ventana seguía con el título de Claude Code (C-0543). Se envía con el de
    // aceptar, y `requestSubmit` respeta la validación (un `required` vacío no
    // cierra). Un textarea quiere su Enter para la línea nueva.
    const formulario = dlg.querySelector('form');
    formulario.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter' || e.isComposing || e.target.tagName !== 'INPUT') return;
      const acepta = formulario.querySelector('button[value="si"]');
      if (!acepta) return;
      e.preventDefault();
      formulario.requestSubmit(acepta);
    });
    return dlg;
  }

  function escapar(s) {
    return String(s ?? '').replace(/[&<>"']/g, c =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function cerrarDespues(dlg, resolver, valor) {
    dlg.addEventListener('close', () => { dlg.remove(); resolver(valor()); }, { once: true });
  }

  const HubUI = {
    confirmar({ titulo, mensaje, aceptar = 'Aceptar', peligro = false }) {
      return new Promise(resolver => {
        const dlg = construir({
          titulo: escapar(titulo),
          cuerpo: `<p>${escapar(mensaje)}</p>`,
          botones: `
            <button value="no" class="declinar">Cancelar</button>
            <button value="si" class="${peligro ? 'peligro' : 'aceptar'}">${escapar(aceptar)}</button>`,
        });
        cerrarDespues(dlg, resolver, () => dlg.returnValue === 'si');
        dlg.showModal();
        dlg.querySelector('button[value="no"]').focus();
      });
    },

    /* `obligatorio`: aceptar con el campo vacío no cierra el diálogo; lo dice el
     * navegador, como en `formulario`. Sin él, vacío daba `null`, igual que
     * cancelar, y quien llamaba no podía distinguirlos: «Descartar» en el
     * Tablero se cerraba sin hacer nada y sin decir por qué (C-0230). */
    preguntar({ titulo, etiqueta, valor = '', aceptar = 'Guardar',
                multilinea = false, nota = '', cta = false, obligatorio = false }) {
      return new Promise(resolver => {
        const exige = obligatorio ? ' required' : '';
        const campoHtml = multilinea
          ? `<textarea name="dato" rows="9"${exige}>${escapar(valor)}</textarea>`
          : `<input type="text" name="dato" value="${escapar(valor)}" autocomplete="off"${exige}${obligatorio ? ' pattern=".*\\S.*"' : ''}>`;
        const dlg = construir({
          titulo: escapar(titulo),
          cuerpo: `
            <label>${escapar(etiqueta || '')}</label>
            ${campoHtml}
            ${nota ? `<p class="tenue" style="margin-top:10px">${escapar(nota)}</p>` : ''}`,
          botones: `
            <button value="no" class="declinar" formnovalidate>Cancelar</button>
            <button value="si" class="${cta ? 'cta' : 'aceptar'}">${escapar(aceptar)}</button>`,
        });
        const campo = dlg.querySelector(multilinea ? 'textarea[name=dato]' : 'input[name=dato]');
        cerrarDespues(dlg, resolver, () =>
          dlg.returnValue === 'si' && campo.value.trim() ? campo.value.trim() : null);
        dlg.showModal();
        multilinea ? campo.focus() : campo.select();
      });
    },

    /* Varios campos de una vez, para lo que no cabe en `preguntar`.
     *
     * Existe porque crear un proyecto pide cinco datos a la vez y encadenar
     * cinco `preguntar` es peor de tres formas: no se ve lo que ya se contestó,
     * cancelar a mitad deja medio formulario escrito, y no hay forma de volver
     * atrás a corregir el primero.
     *
     * `required` en el campo y no una validación propia: `<form method="dialog">`
     * respeta la validación nativa del navegador, que además ya avisa en el
     * idioma del usuario. Un `<dialog>` no se cierra si el formulario no valida.
     *
     * Devuelve un objeto {nombre: valor} o null si se cancela.
     */
    formulario({ titulo, campos, aceptar = 'Crear', nota = '', cta = true }) {
      return new Promise(resolver => {
        const html = campos.map(c => {
          const id = `f-${c.nombre}`;
          const pista = c.pista
            ? `<p class="tenue" style="margin:2px 0 0;font-size:12px">${escapar(c.pista)}</p>` : '';
          if (c.opciones) {
            const opts = c.opciones.map(([v, t]) =>
              `<option value="${escapar(v)}"${v === c.valor ? ' selected' : ''}>${escapar(t)}</option>`
            ).join('');
            return `<label for="${id}">${escapar(c.etiqueta)}</label>
                    <select id="${id}" name="${escapar(c.nombre)}">${opts}</select>${pista}`;
          }
          if (c.multilinea) {
            return `<label for="${id}">${escapar(c.etiqueta)}</label>
                    <textarea id="${id}" name="${escapar(c.nombre)}" rows="3"
                              placeholder="${escapar(c.marca || '')}"
                              spellcheck="false">${escapar(c.valor || '')}</textarea>${pista}`;
          }
          return `<label for="${id}">${escapar(c.etiqueta)}</label>
                  <input type="text" id="${id}" name="${escapar(c.nombre)}"
                         value="${escapar(c.valor || '')}"
                         ${c.requerido ? 'required' : ''}
                         ${c.patron ? `pattern="${escapar(c.patron)}"` : ''}
                         placeholder="${escapar(c.marca || '')}"
                         autocomplete="off" spellcheck="false">${pista}`;
        }).join('');

        const dlg = construir({
          titulo: escapar(titulo),
          cuerpo: html + (nota
            ? `<p class="tenue" style="margin-top:12px">${escapar(nota)}</p>` : ''),
          botones: `
            <button value="no" class="declinar" formnovalidate>Cancelar</button>
            <button value="si" class="${cta ? 'cta' : 'aceptar'}">${escapar(aceptar)}</button>`,
        });

        cerrarDespues(dlg, resolver, () => {
          if (dlg.returnValue !== 'si') return null;
          const datos = {};
          campos.forEach(c => {
            const nodo = dlg.querySelector(`[name="${c.nombre}"]`);
            datos[c.nombre] = nodo ? nodo.value.trim() : '';
          });
          return datos;
        });
        dlg.showModal();
        const primero = dlg.querySelector('input, select');
        if (primero) primero.focus();
      });
    },

    avisar({ titulo, mensaje }) {
      return new Promise(resolver => {
        const dlg = construir({
          titulo: escapar(titulo),
          cuerpo: `<p>${escapar(mensaje)}</p>`,
          botones: `<button value="ok" class="aceptar">Entendido</button>`,
        });
        cerrarDespues(dlg, resolver, () => undefined);
        dlg.showModal();
      });
    },
  };

  window.HubUI = HubUI;
})();

/* Comportamientos compartidos de los componentes de `_ui.html`.
 *
 * Todo por DELEGACIÓN desde el documento: las vistas pintan menús y nombres
 * editables en sitios que no existen al cargar —la bandeja se repinta, las
 * pestañas se reconcilian— y engancharse a cada nodo obligaría a reengancharse
 * en cada pintado. Un oyente arriba funciona para lo que venga después. */
(function () {
  // Marca de que el JS vive. El CSS lo usa para esconder el formulario de
  // renombrar: sin script no se pone la clase, se ve el campo de siempre y la
  // página se degrada a lo que había en vez de a nada. La pone ya `base.html`
  // en `<html>`, en línea y antes del primer pintado (C-0167): puesta aquí, al
  // final del cuerpo, se veían el campo y el `<select>` nativo y luego se iban.
  // Se repite por si una página no hereda de `base.html`.
  (document.documentElement || document.body).classList.add('con-js');

  const menus = () => document.querySelectorAll('details.menu[open]');

  // Cerrar los menús que no contienen a lo que se ha pulsado. Sin esto quedan
  // dos abiertos a la vez y el segundo tapa al primero.
  //
  // En `pointerdown` y no sólo en `click`: se dispara antes y en casos donde el
  // `click` no llega a producirse —arrastrar el tirador del terminal, empezar a
  // seleccionar texto, pulsar sobre una barra de scroll—. Con `click` a secas el
  // menú se quedaba abierto en todos ellos.
  const cerrarAjenos = (e) => {
    for (const m of menus()) if (!m.contains(e.target)) m.open = false;
  };
  document.addEventListener('pointerdown', cerrarAjenos, true);

  document.addEventListener('click', (e) => {
    cerrarAjenos(e);

    const lapiz = e.target.closest && e.target.closest('.editable > .lapiz');
    if (lapiz) {
      const caja = lapiz.parentElement;
      caja.classList.add('editando');
      const campo = caja.querySelector('input[type=text]');
      if (campo) { campo.focus(); campo.select(); }
      return;
    }
    const cancelar = e.target.closest && e.target.closest('.editable .cancelar');
    if (cancelar) {
      const caja = cancelar.closest('.editable');
      const campo = caja.querySelector('input[type=text]');
      // Devolver el valor original: si no, cancelar y volver a abrir enseña lo
      // que se estaba escribiendo, que ya no es el nombre de nada.
      if (campo) campo.value = campo.defaultValue;
      caja.classList.remove('editando');
    }
  });

  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    let algo = false;
    for (const m of menus()) { m.open = false; algo = true; }
    const editando = document.querySelector('.editable.editando');
    if (editando) {
      const campo = editando.querySelector('input[type=text]');
      if (campo) campo.value = campo.defaultValue;
      editando.classList.remove('editando');
      algo = true;
    }
    // Sólo se traga la tecla si de verdad cerró algo: `Escape` también sirve
    // para salir de la paleta y del chat, y comérselo aquí los rompería.
    if (algo) e.stopPropagation();
  }, true);

  /* Los `<select>` de proyecto: acotados y con búsqueda.
   *
   * Un `<select>` nativo despliega tantas filas como opciones haya —con veinte
   * proyectos, media pantalla— y no deja escribir para encontrar una. Se le
   * pone delante un campo de texto que filtra, y la lista tiene altura máxima.
   *
   * Se construye sobre el `<select>` real, que sigue en el DOM y sigue siendo
   * lo que se envía: si esto falla, el formulario sigue funcionando. */
  function comboDe(sel) {
    if (sel.dataset.combo === 'listo' || sel.multiple) return;
    sel.dataset.combo = 'listo';

    const caja = document.createElement('div');
    caja.className = 'combo';
    sel.parentNode.insertBefore(caja, sel);
    caja.appendChild(sel);

    const boton = document.createElement('button');
    boton.type = 'button';
    boton.className = 'combo-abre';
    const pop = document.createElement('div');
    pop.className = 'combo-pop';
    const busca = document.createElement('input');
    busca.type = 'text';
    busca.className = 'combo-busca';
    busca.placeholder = 'Escribe para filtrar…';
    busca.setAttribute('aria-label', 'Filtrar opciones');
    const lista = document.createElement('div');
    lista.className = 'combo-lista';
    pop.append(busca, lista);
    caja.append(boton, pop);

    const opciones = [...sel.options];
    const pintarBoton = () => {
      const o = sel.options[sel.selectedIndex];
      boton.textContent = o ? o.textContent.trim() : '—';
    };
    const pintarLista = (filtro) => {
      const f = (filtro || '').toLowerCase();
      lista.innerHTML = '';
      const vistos = opciones.filter(o => o.textContent.toLowerCase().includes(f));
      if (!vistos.length) {
        const v = document.createElement('div');
        v.className = 'combo-vacio';
        v.textContent = 'Nada coincide';
        lista.appendChild(v);
        return;
      }
      for (const o of vistos) {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'combo-op' + (o.selected ? ' puesta' : '');
        b.textContent = o.textContent.trim();
        b.addEventListener('click', () => {
          sel.value = o.value;
          // `change` a mano: cambiar `value` por código no lo dispara, y las
          // vistas que filtran al vuelo escuchan justamente eso.
          sel.dispatchEvent(new Event('change', { bubbles: true }));
          pintarBoton();
          caja.classList.remove('abierto');
        });
        lista.appendChild(b);
      }
    };

    boton.addEventListener('click', () => {
      const abre = !caja.classList.contains('abierto');
      document.querySelectorAll('.combo.abierto').forEach(c => c.classList.remove('abierto'));
      caja.classList.toggle('abierto', abre);
      if (abre) { busca.value = ''; pintarLista(''); busca.focus(); }
    });
    busca.addEventListener('input', () => pintarLista(busca.value));
    busca.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { caja.classList.remove('abierto'); boton.focus(); e.stopPropagation(); }
      if (e.key === 'Enter') {
        e.preventDefault();
        const primera = lista.querySelector('.combo-op');
        if (primera) primera.click();
      }
    });
    pintarBoton();
  }

  // Cerrar el combo abierto al pulsar fuera: un oyente para todos y no uno
  // por combo. Uno por combo se acumulaba —los repintados sin recargar crean
  // combos nuevos (C-0167)— y los de los ya quitados no se iban nunca.
  document.addEventListener('click', (e) => {
    document.querySelectorAll('.combo.abierto').forEach((c) => {
      if (!c.contains(e.target)) c.classList.remove('abierto');
    });
  });

  /* Confirmación para formularios que hacen algo irreversible.
   *
   * `<form data-confirmar="mensaje" data-confirmar-titulo="…" data-confirmar-ok="…">`
   * y ya; o lo mismo en el `<button>` que envía, si en ese formulario sólo él
   * pregunta (si están en los dos, manda el botón). Existe porque las acciones destructivas del hub estaban repartidas
   * entre JavaScript —que sí preguntaba, con `HubUI.confirmar`— y formularios
   * normales, que no preguntaban nada: cerrar una ventana desde el raíl mataría
   * lo que corriera dentro con un solo clic y sin vuelta atrás.
   *
   * No se cuelga de `HubUI`: ése es el contrato de «las tres formas de
   * preguntar» y tiene un test que lo afirma entero. Esto es comportamiento,
   * como los combos de abajo.
   *
   * Delegado en `document` y no atado a cada formulario: hay listas que se
   * repintan solas, y un enganche por nodo se pierde en el primer repintado. */
  document.addEventListener('submit', async (e) => {
    const form = e.target;
    const boton = e.submitter;
    // La pregunta puede ir en el botón: un formulario con «Guardar» y
    // «Borrar» sólo pregunta al borrar (las notas del secretario, C-0229).
    const pide = boton && boton.dataset && boton.dataset.confirmar ? boton.dataset : form.dataset;
    if (!pide || !pide.confirmar) return;
    if (form.dataset.confirmado) { delete form.dataset.confirmado; return; }
    e.preventDefault();
    const ok = await HubUI.confirmar({
      titulo: pide.confirmarTitulo || '¿Seguro?',
      mensaje: pide.confirmar,
      aceptar: pide.confirmarOk || 'Sí',
      peligro: true,
    });
    if (!ok) return;
    // La marca deja pasar el envío de verdad, el de abajo, y se va con él
    // (línea de arriba). Si se quedara, un formulario que sigue en la página
    // tras enviarse sin recargar (C-0167) borraría la segunda vez sin preguntar.
    form.dataset.confirmado = '1';
    // `requestSubmit` y no `submit`: `submit()` no dispara el evento —nadie
    // más se entera del envío, tampoco `sin-recarga.js`— y pierde el
    // `name=value` del botón pulsado (C-0167).
    if (form.requestSubmit) form.requestSubmit(boton && boton.form === form ? boton : undefined);
    else form.submit();
  }, true);

  /* `<form data-una-vez>`: al enviarlo, su botón se apaga. Para lo que crea
   * algo cada vez que se pulsa —«Lanzar» abre una ventana por pulsación— y
   * tarda lo bastante como para que se vuelva a pulsar. Va después de la
   * confirmación y la respeta: si ésta detuvo el envío, no se apaga nada. */
  document.addEventListener('submit', (e) => {
    const form = e.target;
    if (e.defaultPrevented || !form.dataset || form.dataset.unaVez === undefined) return;
    form.querySelectorAll('button, input[type=submit]').forEach(b => {
      b.disabled = true;
      if (b.tagName === 'BUTTON' && form.dataset.unaVez) b.textContent = form.dataset.unaVez;
    });
  });

  const combos = () => document.querySelectorAll('select[data-combo="si"]');
  combos().forEach(comboDe);
  // Global aparte y no colgado de `HubUI`: eso es el contrato de los diálogos
  // —«las tres formas de preguntar»— y tiene un test que lo afirma entero.
  // Meter aquí una cuarta cosa lo habría roto por mezclar dos conceptos.
  // Se expone porque hay listas que se repintan y hay que volver a pasar.
  window.HubCombos = { repasar: () => combos().forEach(comboDe) };
  // Lo que `sin-recarga.js` acaba de pintar trae sus `<select>` sin combo.
  document.addEventListener('hub:repintado', () => window.HubCombos.repasar());
})();
