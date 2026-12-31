/* La ventanita de «Agentes», flotando sobre cualquier programa (C-0604,
 * decisión 529).
 *
 * Es una ventana de «imagen en imagen» del navegador (Document
 * Picture-in-Picture): siempre encima, y sin instalar nada. Dentro va
 * `/ventanita` en un marco: tiene sus propios temporizadores, que siguen
 * aunque la pestaña del hub quede detrás.
 *
 * El navegador la cierra cuando la página que la abrió cambia, y no deja
 * abrirla sin un clic. Así que, si seguía abierta al cambiar de página, vuelve
 * sola con tu primer clic en la siguiente. Cerrada por ti, no vuelve.
 *
 * Donde el navegador no la tiene (Firefox, Safari, el teléfono) se abre como
 * una ventana normal: igual, pero no se queda encima.
 */
(function () {
  const CLAVE = 'hub.ventanita', TALLA = 'hub.ventanita.talla';
  let v = null, yendose = false, abriendo = false;
  const guarda = (donde, k, x) => { try { if (x === null) donde.removeItem(k); else donde.setItem(k, x); } catch (e) { /* sin almacén, no vuelve sola */ } };
  const lee = (donde, k) => { try { return donde.getItem(k); } catch (e) { return null; } };

  async function abrir() {
    if (v && !v.closed) { v.focus(); return; }
    if (abriendo) return;
    const [width, height] = (/^\d+x\d+$/.test(lee(localStorage, TALLA) || '') ? lee(localStorage, TALLA) : '420x600').split('x').map(Number);
    if (!('documentPictureInPicture' in window)) {
      v = window.open('/ventanita', 'hub-ventanita', `popup,width=${width},height=${height}`);
      return;
    }
    abriendo = true;
    try { v = await documentPictureInPicture.requestWindow({ width, height }); }
    catch (e) {
      if (window.HubUI) window.HubUI.avisar({ titulo: 'No se pudo abrir la ventanita', mensaje: 'El navegador no dejó abrirla. Prueba otra vez, o ábrela en una pestaña: /ventanita.' });
      return;
    } finally { abriendo = false; }
    const suya = v;
    suya.document.title = 'Agentes';
    suya.document.body.style.margin = '0';
    const marco = suya.document.createElement('iframe');
    marco.src = '/ventanita';
    marco.title = 'Agentes';
    marco.style.cssText = 'position:fixed;inset:0;width:100%;height:100%;border:0';
    suya.hubVentanita = {
      talla: (w, h) => suya.resizeTo(w + suya.outerWidth - suya.innerWidth, h),
      ir: (ruta) => { if (/^\/trabajo\?/.test(ruta)) { window.focus(); location.href = ruta; } },
    };
    suya.document.body.append(marco);
    suya.addEventListener('resize', () => guarda(localStorage, TALLA, `${suya.innerWidth}x${suya.innerHeight}`));
    suya.addEventListener('pagehide', () => { if (!yendose) guarda(sessionStorage, CLAVE, null); });
    guarda(sessionStorage, CLAVE, '1');
  }

  function volver() {
    if (lee(sessionStorage, CLAVE) !== '1') return;
    const una = () => {
      removeEventListener('click', una, true); removeEventListener('keydown', una, true);
      if (lee(sessionStorage, CLAVE) === '1') abrir();
    };
    addEventListener('click', una, true); addEventListener('keydown', una, true);
  }

  // Dentro de la propia ventanita no: hereda la marca e intentaría abrirse a sí misma.
  if (document.body.classList.contains('ventanita')) return;
  addEventListener('pagehide', () => { yendose = true; });
  addEventListener('pageshow', (e) => { if (e.persisted) { yendose = false; v = null; volver(); } });
  document.addEventListener('click', (e) => { if (e.target.closest && e.target.closest('[data-ventanita]')) abrir(); });
  volver();
})();
