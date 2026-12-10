/* Los colores de este aparato (decisión 498 del hub, C-0561).
 *
 * Se carga en <head>, sin `defer`: pone `data-colores` en <html> antes de
 * pintar, para que la página no salga un instante con otros colores.
 *
 * <html> llega del servidor con `data-colores-hub` (el juego que eligió el hub
 * para todo) y `data-juegos` (los que hay). Lo elegido en este aparato vive
 * en `localStorage` («puente-colores»): «hub» o nada, los del hub; una clave
 * del catálogo, ésa. Una clave que ya no está en el catálogo vale lo que «hub».
 *
 * Un `<select data-colores-elegir>` en la página lo cambia. Las demás páginas
 * abiertas de esta web (el marco del espacio, otra pestaña) se enteran por el
 * evento `storage`, y quien pinta con los colores en JavaScript (la terminal)
 * escucha `puente-colores` en `window`.
 */
(function () {
  'use strict';
  var CLAVE = 'puente-colores';
  var raiz = document.documentElement;

  function guardado() {
    try { return localStorage.getItem(CLAVE) || 'hub'; } catch (e) { return 'hub'; }
  }
  function existe(v) {
    return (' ' + (raiz.getAttribute('data-juegos') || '') + ' ').indexOf(' ' + v + ' ') >= 0;
  }
  function aplicar() {
    var v = guardado();
    var juego = existe(v) ? v : (raiz.getAttribute('data-colores-hub') || 'pizarra');
    if (raiz.getAttribute('data-colores') !== juego) {
      raiz.setAttribute('data-colores', juego);
      window.dispatchEvent(new Event('puente-colores'));
    }
  }
  aplicar();

  window.addEventListener('storage', function (e) {
    if (e.key === CLAVE || e.key === null) aplicar();
  });

  function enlazar() {
    var selectores = document.querySelectorAll('select[data-colores-elegir]');
    Array.prototype.forEach.call(selectores, function (sel) {
      var v = guardado();
      sel.value = existe(v) ? v : 'hub';
      sel.addEventListener('change', function () {
        try {
          if (sel.value === 'hub') localStorage.removeItem(CLAVE);
          else localStorage.setItem(CLAVE, sel.value);
        } catch (e) { /* sin almacenamiento: se ve ahora, pero no se recuerda */
          raiz.setAttribute('data-colores', sel.value === 'hub' ? raiz.getAttribute('data-colores-hub') : sel.value);
          window.dispatchEvent(new Event('puente-colores'));
          return;
        }
        aplicar();
      });
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', enlazar);
  else enlazar();
})();
