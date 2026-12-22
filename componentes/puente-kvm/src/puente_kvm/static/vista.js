/* Cómo es la pantalla de quien mira, en un solo sitio (C-0601 del hub): si es
   estrecha (un teléfono), si se maneja con el dedo, y cuánto deja a la vista el
   teclado del teléfono. Va en la cabecera, antes de pintar, para que la página
   no salte de una forma a otra.

   Dentro del marco manda la ventana de fuera: junto a la terminal, en una PC, el
   marco mide menos de 900 px y no es un teléfono. */
(function () {
  'use strict';
  let fuera = window;
  try { if (window.top.document) fuera = window.top; } catch (e) { /* otro origen: la propia */ }
  // Un teléfono tumbado pasa de 900 px de ancho, pero no tiene alto para las dos
  // partes. El tope de 1000 deja fuera a una tablet tumbada con su teclado abierto.
  const ESTRECHO = '(max-width: 900px), (max-width: 1000px) and (max-height: 500px) and (pointer: coarse)';
  const estrecho = fuera.matchMedia(ESTRECHO);
  const tactil = fuera.matchMedia('(pointer: coarse)');
  const raiz = document.documentElement;
  const vista = { estrecho: () => estrecho.matches, tactil: () => tactil.matches, teclado: false };
  window.PuenteVista = vista;

  function clases() {
    raiz.classList.toggle('estrecho', estrecho.matches);
    raiz.classList.toggle('tactil', tactil.matches);
  }
  clases();
  const cambio = () => { clases(); document.dispatchEvent(new CustomEvent('puente-vista')); };
  estrecho.addEventListener('change', cambio);
  tactil.addEventListener('change', cambio);

  // El teclado del teléfono tapa la página sin encogerla: su alto a la vista lo
  // dice `visualViewport`, y la página de fuera se queda con eso. El marco se
  // encoge con ella. Con el ratón no se toca nada.
  const vv = window.visualViewport;
  if (fuera !== window || !vv) return;
  function medir() {
    if (!tactil.matches) {
      raiz.style.removeProperty('--alto-visible');
      raiz.style.removeProperty('--arriba-visible');
      vista.teclado = false;
      raiz.classList.remove('teclado-abierto');
      return;
    }
    if (vv.scale > 1.02) return;  // ampliada con dos dedos para leer: no es el teclado
    raiz.style.setProperty('--alto-visible', Math.round(vv.height) + 'px');
    raiz.style.setProperty('--arriba-visible', Math.round(vv.offsetTop) + 'px');
    vista.teclado = window.innerHeight - vv.height > 120;
    raiz.classList.toggle('teclado-abierto', vista.teclado);
  }
  vv.addEventListener('resize', medir);
  vv.addEventListener('scroll', medir);
  window.addEventListener('resize', medir);
  tactil.addEventListener('change', medir);
  medir();
})();
