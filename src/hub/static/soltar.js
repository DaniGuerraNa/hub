/* HubSoltar: soltar archivos sobre una zona, o pegarlos del portapapeles.
 *
 * Nace con el gestor de archivos (C-0526). Antes había tres copias de lo
 * mismo —el chat del secretario, el tablero y la terminal— y el gestor iba a
 * ser la cuarta; éste es el componente al que deberían pasar las tres.
 *
 *   HubSoltar.zona(elemento, (archivos, evento) => …)
 *   HubSoltar.pegar(elemento, (archivos, evento) => …)
 *
 * Sólo reacciona a ARCHIVOS: arrastrar una fila de la propia página o un
 * texto no es soltar, y lo deja pasar para quien lo maneje. Quien recibe el
 * evento puede pararlo (`stopPropagation`) para que una zona de dentro —una
 * carpeta de la lista— gane a la de fuera.
 *
 * Se prueba ejecutándolo (`tests/test_gestor_js.py`, regla dura 11).
 */
(function () {
  function traeArchivos(evento) {
    const tipos = evento.dataTransfer && evento.dataTransfer.types;
    return !!tipos && Array.from(tipos).includes('Files');
  }

  function archivosDe(datos) {
    return datos && datos.files ? Array.from(datos.files) : [];
  }

  const HubSoltar = {
    zona(elemento, alSoltar) {
      elemento.addEventListener('dragover', (e) => {
        if (!traeArchivos(e)) return;
        e.preventDefault();
        elemento.classList.add('encima');
      });
      elemento.addEventListener('dragleave', (e) => {
        // Pasar por encima de un hijo también dispara `dragleave`: sólo se
        // quita la marca al salir de la zona de verdad.
        if (!e.relatedTarget || !elemento.contains(e.relatedTarget)) elemento.classList.remove('encima');
      });
      elemento.addEventListener('drop', (e) => {
        elemento.classList.remove('encima');
        if (!traeArchivos(e)) return;
        e.preventDefault();
        const archivos = archivosDe(e.dataTransfer);
        if (archivos.length) alSoltar(archivos, e);
      });
    },

    pegar(elemento, alPegar) {
      elemento.addEventListener('paste', (e) => {
        const archivos = archivosDe(e.clipboardData);
        if (!archivos.length) return;   // texto: que lo pegue el campo, como siempre
        e.preventDefault();
        alPegar(archivos, e);
      });
    },
  };

  window.HubSoltar = HubSoltar;
})();
