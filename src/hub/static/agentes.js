/* El panel «Agentes» de Trabajo: qué sesiones hay, qué hace cada una, con qué
 * subagentes y qué tiene encendido en la máquina (C-0604, decisión 525).
 *
 * Todo sale de `/api/agentes`, y se pide sólo mientras su hoja está abierta y
 * la pestaña del navegador a la vista. Lo único que hace es lo que el dueño
 * pulsa: apagar una cosa, tras confirmarlo, o decir que se queda (526).
 *
 * Al abrirlo se ve la sesión de la ventana que se está mirando, y la sigue si
 * cambias de ventana; en cuanto eliges otra a mano, se queda en la tuya.
 *
 * Es también la ventanita (`/ventanita`, decisión 529): la misma pantalla a
 * solas, en tres tamaños. El tamaño sale de lo que mide la ventana, también si
 * se estira a mano; los botones sólo la estiran.
 *
 * Vive en /trabajo: si revienta al arrancar se lleva la terminal por delante
 * (regla dura 11). Por eso se prueba ejecutándolo.
 */
(function () {
  const caja = document.getElementById('agentes');
  if (!caja) return;
  const sola = caja.dataset.vista === 'ventanita';
  /* Lo que la ventana flotante le presta a esta página, que va dentro en un
   * marco (`ventanita.js`). Abierta en una pestaña normal, no hay nada. */
  const flota = sola && window.parent !== window ? window.parent.hubVentanita : null;

  const CADENCIA = 5000;
  /* Pasado esto, la muestra no es «ahora» y se dice: el snapshotter late cada
   * 20 s y una parada suya dejaría la pantalla mintiendo en silencio. */
  const MUESTRA_VIEJA_S = 90;
  const PUNTA = '<svg viewBox="0 0 10 10" aria-hidden="true"><path d="M3 1l4 4-4 4"/></svg>';
  const TIPOS = { servidor: ['Servidor', 'Servidores'], navegador: ['Navegador', 'Navegadores'],
                  script: ['Script o comando', 'Scripts y comandos'] };
  const DIBUJO = {
    servidor: '<rect x="2" y="2.500" width="12" height="4.500" rx="1.200"/><rect x="2" y="9" width="12" height="4.500" rx="1.200"/><path d="M4.500 4.700h.01M4.500 11.200h.01"/>',
    navegador: '<circle cx="8" cy="8" r="6"/><path d="M2 8h12M8 2c2 1.700 2.600 3.800 2.600 6S10 12.300 8 14C6 12.300 5.400 10.200 5.400 8S6 3.700 8 2z"/>',
    script: '<path d="M2.500 4l4 4-4 4M8.500 12.500h5"/>',
  };
  const ESTADO = { espera: 'te espera', trabaja: 'trabajando', fondo: 'terminó, con algo suyo corriendo', libre: 'libre' };
  const SUB = { listo: ['Terminó', '<path d="M2.500 8.500l3.500 3.500 7-8"/>'],
                parado: ['Se detuvo sin terminar', '<path d="M4 4l8 8M12 4l-8 8"/>'] };

  const st = { tab: 'ses', dentro: null, cosa: null, sigue: true, busca: '', off: null, plan: null, dijo: '', deja: null,
               abierto: { libre: false, pasados: false, tareas: false, windows: false } };
  let datos = null, fallo = false, abierta = sola, pintado = '';
  const talla = () => !sola ? 'panel' : window.innerHeight < 150 ? 'chico' : window.innerWidth >= 640 ? 'grande' : 'medio';

  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const cuantos = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;
  const mem = (mb) => mb === null || mb === undefined ? '' : mb < 1000 ? `${mb} MB`
    : `${(mb / 1024).toFixed(1).replace('.', ',')} GB`;
  const lapso = (s) => s === null || s === undefined || !isFinite(s) ? '' : s < 60 ? 'ahora'
    : s < 3600 ? `${Math.floor(s / 60)} min` : s < 172800 ? `${Math.floor(s / 3600)} h` : `${Math.floor(s / 86400)} días`;
  const dura = (s) => s !== null && s !== undefined && s < 60 ? `${s} s` : lapso(s);
  const hace = (iso) => iso ? Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000) : null;
  const icono = (tipo) => `<svg viewBox="0 0 16 16" role="img" aria-label="${TIPOS[tipo] ? TIPOS[tipo][0] : ''}">${DIBUJO[tipo] || DIBUJO.script}</svg>`;
  const punto = (e) => `<span class="ag-pt ${e}" role="img" aria-label="${ESTADO[e]}" title="${ESTADO[e]}"></span>`;
  const puertos = (c) => c.puertos.length
    ? `<span class="ag-pto" title="${c.puertos.length > 1 ? 'Puertos' : 'Puerto'} ${c.puertos.join(' y ')}">:${c.puertos[0]}${c.puertos.length > 1 ? ` +${c.puertos.length - 1}` : ''}</span>`
    : '<span></span>';

  const suyas = (s) => s.sesion ? datos.cosas.filter((c) => c.sesion === s.sesion) : [];
  function cuenta(cosas) {
    const p = cosas.reduce((n, c) => n + c.puertos.length, 0);
    return [cosas.length ? cuantos(cosas.length, 'encendido', 'encendidos') : '',
            p ? cuantos(p, 'puerto', 'puertos') : ''].filter(Boolean).join(', ');
  }

  // ── Piezas ─────────────────────────────────────────────────────────────

  const medidor = (nombre, valor, parte, titulo) => valor === null || valor === undefined ? '' :
    `<div title="${esc(titulo)}">${nombre} <b>${valor}</b>${parte === null ? ''
      : `<div class="ag-barra"><i style="width:${Math.min(100, Math.max(0, parte))}%"></i></div>`}</div>`;
  const porciento = (n) => n === null || n === undefined ? null : `${Math.round(n)} %`;

  const megas = (b) => { const m = b / 1e6; return `${m >= 10 ? Math.round(m) : m.toFixed(1).replace('.', ',')} MB/s`; };
  const velocidad = (x, titulo) => x.lee === null || x.lee === undefined ? ''
    : `<div class="ag-disco" title="${esc(titulo)}">${datos.wsl ? 'Disco de Linux' : 'Disco'} <span>Lee <b>${megas(x.lee)}</b></span><span>Escribe <b>${megas(x.escribe)}</b></span></div>`;

  function seccion(clave, titulo, n, cuerpo) {
    // Buscando se enseña lo encontrado aunque su sección esté plegada.
    const si = st.abierto[clave] !== false || !!(st.busca.trim() && st.tab === 'inv' && !st.dentro);
    return `<button type="button" class="ag-sec" data-sec="${clave}" aria-expanded="${si}">${PUNTA}${titulo}<span>${n}</span></button>${si ? cuerpo : ''}`;
  }

  const BAJO = { espera: 'Espera tu respuesta', fondo: 'Claude terminó; sigue lo que dejó corriendo' };
  function filaSesion(s) {
    const usa = [s.activos ? cuantos(s.activos, 'subagente', 'subagentes') : '', cuenta(suyas(s))].filter(Boolean).join(', ');
    return `<button type="button" class="ag-r sesion ${s.estado} ${talla() === 'grande' && s.clave === st.dentro ? 'on' : ''}" data-ir="${esc(s.clave)}">${punto(s.estado)}`
      + `<span class="ag-corta"><b>${esc(s.nombre)}</b><small>${esc(s.proyecto)}</small></span>`
      + `<span class="ag-n">${mem(s.ram_mb)}</span><span class="ag-n">${lapso(hace(s.desde))}</span>`
      + (usa || BAJO[s.estado] ? `<span class="ag-bajo">${[BAJO[s.estado], usa].filter(Boolean).join('. ')}</span>` : '')
      + '</button>';
  }

  function filaSub(a) {
    const [dicho, trazo] = SUB[a.estado] || [];
    const bajo = [a.que ? esc(a.tipo) : '', a.tokens ? `${Math.round(a.tokens / 1000)} mil tokens` : '',
      cuenta(datos.cosas.filter((c) => c.agente && c.agente === a.id))].filter(Boolean).join('. ');
    return `<div class="ag-r sub ${a.estado === 'trabaja' ? '' : 'acabado'}">`
      + (dicho ? `<svg viewBox="0 0 16 16" role="img" aria-label="${dicho}"><title>${dicho}</title>${trazo}</svg>` : punto('trabaja'))
      + `<span class="ag-corta"><b>${esc(a.que || a.tipo || 'Subagente')}</b></span>`
      + `<span class="ag-n" title="Desde que empezó hasta ${a.estado === 'trabaja' ? 'ahora' : 'su último mensaje'}, con sus pausas">${dura(a.segundos)}</span>`
      + (bajo ? `<span class="ag-bajo" title="Los tokens que ocupa ahora su conversación">${bajo}</span>` : '') + '</div>';
  }

  /* De quién es algo encendido, en palabras. */
  function dueno(c) {
    if (c.servicio) return 'Servicio del sistema';
    if (c.motivo && !c.sesion_viva) return `Lo dejó ${esc(c.de || 'una sesión')}: ${esc(c.motivo)}`;
    if (c.se_queda && !c.sesion_viva) return 'Se queda: lo decidiste tú';
    if (!c.sesion) return c.en_tmux ? 'En una ventana de terminal' : 'No se sabe quién lo abrió';
    if (!c.sesion_viva) return `Lo abrió ${esc(c.de || 'una sesión')}, que ya se cerró`;
    return esc(c.de || 'Una sesión sin nombre');
  }

  function filaCosa(c, conDueno) {
    const bajo = [c.para_que && !conDueno ? esc(c.para_que) : c.nombre === c.tecnologia ? '' : esc(c.tecnologia), conDueno ? dueno(c)
      : c.lanzador ? `Lo sostiene ${esc(c.lanzador)}` : c.procesos > 1 ? cuantos(c.procesos, 'proceso', 'procesos') : '']
      .filter(Boolean).join('. ');
    // En el panel estrecho la RAM no cabe en su columna: baja a la segunda línea.
    const ram = mem(c.ram_mb);
    // En la lista la fila entera lleva a su detalle; en su sesión ya se está,
    // y lo que hace falta a mano es apagarla.
    const abre = conDueno ? '<button type="button"' : '<div', cierra = conDueno ? '</button>' : '</div>';
    return `${abre} class="ag-r ${conDueno ? '' : 'propia'} ${c.por_revisar ? 'revisar' : ''} ${st.cosa === c.clave ? 'on' : ''}" ${conDueno ? 'data-cosa' : 'data-vista'}="${esc(c.clave)}">`
      + `${icono(c.tipo)}<b class="ag-corta">${esc(c.nombre)}</b>${puertos(c)}`
      + `<span class="ag-n ag-ram">${ram}</span><span class="ag-n">${lapso(hace(c.desde))}</span>`
      + (conDueno ? '' : c.apagable ? botonApagar(c) : '<span></span>')
      + `<span class="ag-bajo">${ram ? `<span class="ag-estrecho">${ram}${bajo ? '. ' : ''}</span>` : ''}${bajo}</span>`
      + (!conDueno && st.off === c.clave ? confirmar(c) : '') + cierra;
  }

  /* Lo que no es un proceso de aquí: un contenedor, un programa de Windows o
   * una tarea programada. Sólo se enseña; no hay nada que abrir. */
  function filaFuera(dibujo, nombre, bajo, derecha, titulo) {
    return `<div class="ag-r sub"><svg viewBox="0 0 16 16" aria-hidden="true">${dibujo}</svg><b class="ag-corta">${esc(nombre)}</b>`
      + `<span class="ag-n"${titulo ? ` title="${esc(titulo)}"` : ''}>${esc(derecha)}</span>${bajo ? `<span class="ag-bajo">${esc(bajo)}</span>` : ''}</div>`;
  }

  const losPuertos = (l) => l.length ? `:${l[0]}${l.length > 1 ? ` +${l.length - 1}` : ''}` : '';
  const ORIGEN = { cron: 'Cron', systemd: 'Temporizador del sistema', windows: 'Tarea de Windows' };
  const hora = (iso) => new Date(iso).toLocaleString('es', { weekday: 'short', hour: 'numeric', minute: '2-digit' });

  function deFuera(casa) {
    const seccionDe = (k, t, l, fila, resto = '') => l.length || resto ? seccion(k, t, l.length, l.map(fila).join('') + resto) : '';
    const propias = datos.tareas.filter((t) => t.propia && t.activa);
    const otras = datos.tareas.length - propias.length;
    return seccionDe('contenedores', 'Contenedores', datos.contenedores.filter((c) => casa([c.contenedor, 'contenedor', ...c.puertos])),
      (c) => filaFuera('<path d="M8 1.800l5.500 3v6.400L8 14.200l-5.500-3V4.800zM2.500 4.800L8 8l5.500-3.200M8 8v6.200"/>', c.contenedor, '', losPuertos(c.puertos), c.puertos.join(', ')))
      + seccionDe('tareas', 'Tareas programadas', propias.filter((t) => casa([t.nombre, ORIGEN[t.origen], 'tarea programada'])),
        (t) => filaFuera('<circle cx="8" cy="8" r="6"/><path d="M8 4.500V8l2.500 1.500"/>', t.nombre,
          [ORIGEN[t.origen], t.cuando, t.proxima ? `próxima: ${hora(t.proxima)}` : ''].filter(Boolean).join('. '), '', ''),
        otras && !st.busca.trim() ? `<p class="ag-nada">Y ${otras} de programas instalados o paradas.</p>` : '')
      + seccionDe('windows', 'En Windows', (datos.windows ? datos.windows.programas : []).filter((p) => casa([p.nombre, 'windows', ...p.puertos])),
        (p) => filaFuera('<rect x="2" y="3" width="12" height="8.500" rx="1"/><path d="M6 14h4"/>', p.nombre, '', losPuertos(p.puertos), p.puertos.join(', ')));
  }

  /* El hook y la regla de Claude Code: qué hace, antes de ponerlo. */
  function declara() {
    const d = datos.declara;
    if (d.puesto) return '<div class="ag-seguro ag-declara"><p>Cada sesión de Claude dice para qué enciende cada cosa.</p><button type="button" data-declara="no">Quitarlo</button></div>';
    return `<div class="ag-seguro ag-declara"><p>${d.error ? esc(d.error) : 'Haz que cada sesión de Claude diga para qué enciende cada cosa y la cierre al terminar. Añade una regla y un apunte automático a tu Claude Code; tu CLAUDE.md no se toca.'}</p>`
      + (d.error ? '' : `<button type="button" data-declara="si">${d.gancho || d.regla ? 'Ponerlo al día' : 'Ponerlo'}</button>`) + '</div>';
  }

  /* Quién tiene un puerto cuando no es un proceso de aquí. «Libre» sólo se
   * dice si se miraron los dos lados: Windows no se nota desde WSL. */
  function quienUsa(n) {
    const w = datos.windows, c = datos.contenedores.find((x) => x.puertos.includes(n));
    if (c) return `El ${n} lo usa el contenedor ${esc(c.contenedor)}.`;
    if (w && w.puertos[n]) return `El ${n} lo usa ${esc(w.puertos[n])}, en Windows.`;
    if (datos.ajenos.includes(n)) return `El ${n} lo usa algo que el hub no puede ver: de otro usuario del sistema, o protegido.`;
    if (!datos.puertos_leidos) return 'No se pudo leer qué puertos hay abiertos.';
    if (datos.wsl && !(w && w.vigente)) return `Nadie usa el ${n} donde corre el hub. De Windows no se sabe ahora mismo.`;
    return `El ${n} está libre.${w ? ` En Windows se miró ${hace(w.medido_en) < 60 ? 'ahora' : `hace ${lapso(hace(w.medido_en))}`}.` : ''}`;
  }

  // ── Apagar ─────────────────────────────────────────────────────────────

  const botonApagar = (c) => `<button type="button" class="ag-ic ag-off" data-off="${esc(c.clave)}" title="Apagar" aria-label="Apagar ${esc(c.nombre)}"><svg viewBox="0 0 16 16"><path d="M8 2v5.500M4.700 4.300a5 5 0 106.600 0"/></svg></button>`;

  /* Qué caería lo dice el hub (`GET /api/agentes/apagar`), que lo mira en el
   * momento; aquí sólo se enseña. Lo que se confirma lleva su firma: si entre
   * la pregunta y el botón cambia, el hub no apaga nada. */
  function confirmar(c) {
    const p = st.plan;
    if (!p) return '<div class="ag-seguro" role="status"><p>Mirando qué se apagaría…</p></div>';
    const no = '<button type="button" data-no>No</button></div>';
    const abre = `<div class="ag-seguro" role="group" aria-label="Apagar ${esc(c.nombre)}">`;
    if (!p.ok) return `${abre}<p>${esc(p.error)}</p>${no.replace('>No<', '>Entendido<')}`;
    const lista = (l) => l.map(esc).join(', ');
    const dice = [p.lanzador ? `Lo sostiene ${esc(p.lanzador)}, que puede volver a encenderlo.` : '',
      p.uno.otras.length ? `Al apagarlo puede caer también: ${lista(p.uno.otras)}.` : '',
      p.todo && p.todo.otras.length ? `Todo eso es también: ${lista(p.todo.otras)}.` : ''].filter(Boolean).join(' ') || '¿Apagarlo?';
    const boton = (que, texto, clase) => `<button type="button" class="${clase}" data-si="${que}">${texto}</button>`;
    return `${abre}<p>${dice}</p>${p.todo ? boton('todo', 'Apagar todo eso', 'peligro') + boton('uno', 'Sólo esto', '')
      : boton('uno', 'Sí, apagar', 'peligro')}${no}`;
  }

  async function preguntar(clave) {
    st.off = clave; st.plan = null; pintar();
    let p;
    try { p = await (await fetch('/api/agentes/apagar?clave=' + encodeURIComponent(clave))).json(); }
    catch (e) { p = { ok: false, error: 'No se pudo hablar con el hub.' }; }
    // Mientras contestaba pudo pulsar otra.
    if (st.off === clave) { st.plan = p; pintar(); }
  }

  // ── Lo que le dejas a Claude (530) ─────────────────────────────────────

  /* `st.deja` es lo que se está cambiando, sin guardar: `{ram, hilos}` en GB e
   * hilos, con el máximo como «sin tope». `aviso`, lo que hay que confirmar. */
  const maximoGb = (r) => Math.floor(r.maximo_mb / 1024);
  const gb = (mb) => (mb / 1024).toFixed(1).replace(/\.0$/, '').replace('.', ',');
  function deja() {
    const r = datos.reparto;
    if (r && r.motivo) return `<div class="ag-disco">Claude <span title="${esc(r.motivo)}">aquí no se le puede poner un tope</span></div>`;
    if (!r || !(r.disponible || r.puede_crearse)) return '';
    const d = st.deja;
    if (!d) {
      const usa = r.usa_mb === null ? '' : `usa ${gb(r.usa_mb)}`;
      const partes = [r.ram_mb ? `${usa ? usa + ' de' : 'hasta'} ${gb(r.ram_mb)} GB` : usa ? usa + ' GB' : '', r.hilos_ahora ? `${r.hilos_ahora} de ${r.maximo_hilos} hilos` : '',
        r.ram_mb || r.hilos ? (r.puesto ? '' : r.disponible ? 'poniéndolo…' : 'se pone al abrir una sesión') : 'sin tope tuyo'].filter(Boolean);
      return `<div class="ag-disco">Claude <span>${partes.join(' · ')}</span><button type="button" data-deja="abrir">Cambiar</button></div>`;
    }
    const paso = (k, titulo, valor, maximo, unidad) => `<div class="ag-paso"><span>${titulo}</span>`
      + `<button type="button" data-deja="${k}-" aria-label="Bajar ${titulo.toLowerCase()}">−</button><output>${valor >= maximo ? 'Sin tope' : `${valor} ${unidad}`}</output>`
      + `<button type="button" data-deja="${k}+" aria-label="Subir ${titulo.toLowerCase()}">+</button></div>`;
    return '<div class="ag-deja"><p>Lo que les dejas a todas tus sesiones de Claude juntas, con lo que abran. Vale al momento, sin reiniciarlas.</p>'
      + (r.ram_no ? `<p>${esc(r.ram_no)}</p>` : paso('ram', 'RAM', d.ram, maximoGb(r), 'GB'))
      + (r.puede_hilos === false ? '<p>En este Linux no se pueden limitar los hilos: el sistema sólo deja la memoria.</p>' : paso('hilos', 'Hilos del procesador', d.hilos, r.maximo_hilos, `de ${r.maximo_hilos}`))
      + (r.por_ssh ? `<p>${cuantos(r.por_ssh, 'sesión abierta', 'sesiones abiertas')} por SSH no ${r.por_ssh === 1 ? 'entra' : 'entran'}: aquí lo tuyo se apaga al desconectarte, y se ${r.por_ssh === 1 ? 'cerraría' : 'cerrarían'}. En Salud dice cómo arreglarlo.</p>` : '')
      + (r.fuera - (r.por_ssh || 0) > 0 ? `<p>${cuantos(r.fuera - (r.por_ssh || 0), 'sesión queda', 'sesiones quedan')} fuera de este tope: ${r.fuera - (r.por_ssh || 0) === 1 ? 'es del hub o la abriste' : 'son del hub o las abriste'} sin límite.</p>` : '')
      + (d.aviso ? `<p class="ojo">${esc(d.aviso)}</p>` : '')
      + `<div class="ag-seguro"><button type="button" data-deja="${d.aviso ? 'aunque' : 'guardar'}">${d.aviso ? 'Ponerlo igual' : 'Guardar'}</button><button type="button" data-deja="cerrar">Cancelar</button></div></div>`;
  }

  // «Voy a jugar» (538): lo enciende él y se quita solo. El mismo texto en `equipos.js`.
  function juego() {
    const j = datos.juego, p = j && j.puesto;
    if (!j || !(j.puede || p)) return '';
    const hora = (t) => new Date(t).toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit' });
    const va = !p ? '' : p.sigue ? 'se quita al cerrarlo' : p.cerrado ? 'cerrado: se quita en unos minutos' : `se quita a las ${hora(p.se_quita_a)} si no veo un juego`;
    const sitio = datos.reparto && (datos.reparto.motivo || datos.reparto.puede_hilos === false) ? 'memoria' : 'hilos del procesador y memoria';
    return `<div class="ag-disco">${p ? 'Jugando' : 'Juego'} <span${p && p.sigue ? ` title="Sigo a ${esc(p.sigue)}"` : ''}>${va}</span><button type="button" data-juego="${p ? 'no' : 'si'}"${p ? '' : ` title="Claude deja ${sitio} para tu juego. No cierra nada."`}>${p ? 'Ya terminé' : 'Voy a jugar'}</button></div>`;
  }

  async function cambiarJuego(si) {
    const x = await mandar('/api/juego', { si });
    st.dijo = !x.ok ? x.error : x.nota ? x.nota : si ? 'Listo: Claude deja sitio para tu juego.' : 'Listo: Claude vuelve a tener lo suyo.';
    await refrescar();
  }

  async function cambiarDeja(que) {
    const r = datos.reparto, d = st.deja;
    if (que === 'abrir') st.deja = { ram: r.ram_mb ? Math.round(r.ram_mb / 1024) : maximoGb(r), hilos: r.hilos || r.maximo_hilos, aviso: '' };
    else if (que === 'cerrar') st.deja = null;
    else if (que === 'guardar' || que === 'aunque') {
      const x = await mandar('/api/agentes/reparto', { ram_mb: d.ram >= maximoGb(r) ? null : d.ram * 1024, hilos: d.hilos >= r.maximo_hilos ? null : d.hilos, aunque: que === 'aunque' });
      if (x.confirma) d.aviso = x.error;
      else { st.dijo = x.ok ? x.nota || 'Guardado: ya vale.' : x.error; if (x.ok) st.deja = null; await refrescar(); return; }
    } else {
      const k = que.slice(0, -1), va = que.endsWith('+') ? 1 : -1;
      d.aviso = '';
      if (k === 'ram') d.ram = Math.min(maximoGb(r), Math.max(Math.ceil(r.minimo_mb / 1024), d.ram + va));
      else d.hilos = Math.min(r.maximo_hilos, Math.max(1, d.hilos + va));
    }
    pintar();
  }

  // ── Vistas ─────────────────────────────────────────────────────────────

  function centro() {
    const esperan = datos.sesiones.filter((s) => s.estado === 'espera').length;
    const revisar = datos.cosas.filter((c) => c.por_revisar).length;
    const m = datos.maquina || {};
    const espacio = `${datos.wsl ? 'Lo que mueve Windows no se ve desde aquí. ' : ''}${datos.discos.map((d) => `${d.nombre}: ${d.libre_gb} GB libres`).join('. ')}`;
    return `<div class="ag-cab"><h3>Agentes</h3><p>${esperan ? `<b>${esperan}</b> te ${esperan > 1 ? 'esperan' : 'espera'}` : 'Nadie te espera'}</p>${talla() === 'grande' ? '' : mandos()}</div>`
      + `<div class="ag-mini">${medidor('RAM', porciento(m.ram), m.ram, 'Memoria ocupada donde corre el hub')}`
      + `${medidor('CPU', porciento(m.cpu), m.cpu, 'Procesador ocupado donde corre el hub')}`
      + `${medidor('Semana', porciento(m.semana), m.semana, 'Lo gastado de tu semana de Claude, en toda la cuenta')}</div>${velocidad(m, espacio)}${deja()}${juego()}`
      + `<div class="ag-tabs" role="tablist"><button type="button" role="tab" data-tab="ses" aria-selected="${st.tab === 'ses'}">Sesiones</button>`
      + `<button type="button" role="tab" data-tab="inv" aria-selected="${st.tab === 'inv'}">Encendido${revisar ? `<i title="${revisar} por revisar">${revisar}</i>` : ''}</button></div>`
      + (st.tab === 'inv'
        ? `<input class="ag-bus" type="search" data-busca placeholder="Nombre, sesión o puerto" aria-label="Buscar en lo encendido" value="${esc(st.busca)}"><div class="ag-cuerpo">${inventario()}</div>`
        : `<div class="ag-cuerpo">${sesiones()}</div>`)
      + pie();
  }

  function sesiones() {
    return [['espera', 'Te esperan'], ['trabaja', 'Trabajando'], ['fondo', 'Con algo de fondo'], ['libre', 'Libres']].map(([e, titulo]) => {
      const l = datos.sesiones.filter((s) => s.estado === e);
      return l.length ? seccion(e, titulo, l.length, l.map(filaSesion).join('')) : '';
    }).join('') || '<p class="ag-nada">No hay ninguna sesión de Claude Code ni de Codex abierta.</p>';
  }

  function inventario() {
    const b = st.busca.trim().toLowerCase();
    const n = /^\d{2,5}$/.test(b) && Number(b) < 65536 ? Number(b) : 0;
    const casa = (cosas) => !b || cosas.some((x) => String(x || '').toLowerCase().includes(b));
    const vistas = datos.cosas.filter((c) => casa([c.nombre, c.tecnologia, c.de, c.servicio, TIPOS[c.tipo] && TIPOS[c.tipo][0], ...c.puertos]));
    const nota = n && !datos.cosas.some((c) => c.puertos.includes(n)) ? quienUsa(n) : '';
    const grupo = (k, t, l) => l.length ? seccion(k, t, l.length, l.map((c) => filaCosa(c, true)).join('')) : '';
    const html = grupo('revisar', 'Por revisar', vistas.filter((c) => c.por_revisar))
      + Object.keys(TIPOS).map((t) => grupo('t-' + t, TIPOS[t][1], vistas.filter((c) => c.tipo === t && !c.por_revisar))).join('')
      + deFuera(casa);
    return (nota ? `<p class="ag-nada">${nota}</p>` : '') + (html || (nota ? '' : '<p class="ag-nada">Nada con ese nombre.</p>')) + (b ? '' : declara());
  }

  const volver = () => talla() === 'grande' ? '' : '<button type="button" class="ag-todas" data-atras title="Ver todas las sesiones"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3L5 8l5 5"/></svg>Todas</button>';

  /* Los tamaños de la ventanita, o el botón que la saca desde Trabajo. */
  const TALLAS = { chico: ['Tamaño pequeño', '<path d="M2 8h12"/>', 360, 100],
                   medio: ['Tamaño moderado', '<rect x="4" y="2.500" width="8" height="11" rx="1.500"/>', 420, 600],
                   grande: ['Tamaño expandido', '<rect x="1.500" y="2.500" width="13" height="11" rx="1.500"/><path d="M8 2.500v11"/>', 840, 600] };
  function mandos() {
    if (!sola) return '<button type="button" class="ag-ic" data-ventanita title="Sacar en una ventanita que flota sobre lo demás" aria-label="Sacar en una ventanita"><svg viewBox="0 0 16 16"><rect x="1.500" y="2.500" width="13" height="11" rx="1.500"/><rect x="8" y="8" width="4.500" height="3.500" rx=".5"/></svg></button>';
    return flota ? Object.keys(TALLAS).filter((k) => k !== talla())
      .map((k) => `<button type="button" class="ag-ic" data-talla="${k}" title="${TALLAS[k][0]}" aria-label="${TALLAS[k][0]}"><svg viewBox="0 0 16 16">${TALLAS[k][1]}</svg></button>`).join('') : '';
  }

  function barrita() {
    const m = datos.maquina || {};
    const cifra = (n, v) => v === null || v === undefined ? '' : `<span>${n} <b>${porciento(v)}</b></span>`;
    const subs = datos.sesiones.reduce((n, s) => n + s.subagentes.filter((a) => a.estado === 'trabaja').length, 0);
    return `<div class="ag-chico">${cifra('RAM', m.ram)}${cifra('CPU', m.cpu)}${cifra('Semana', m.semana)}<i></i>`
      + ['espera', 'trabaja', 'fondo'].map((e) => { const n = datos.sesiones.filter((s) => s.estado === e).length;
        return e === 'fondo' && !n ? '' : `<span class="${e}" title="${n} ${ESTADO[e]}">${punto(e)}<b>${n}</b></span>`; }).join('')
      + `<span class="ag-subs" title="${cuantos(subs, 'subagente trabajando', 'subagentes trabajando')}, de todas tus sesiones"><svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="3.500" r="2"/><circle cx="3.500" cy="12.500" r="2"/><circle cx="12.500" cy="12.500" r="2"/><path d="M8 5.500v2.500M3.500 10.500V8h9v2.500"/></svg><b>${subs}</b></span>`
      + (flota ? mandos() : '') + '</div>';
  }

  function detalle(s) {
    const vivos = s.subagentes.filter((a) => a.estado === 'trabaja');
    const pasados = s.subagentes.filter((a) => a.estado !== 'trabaja');
    const suyo = suyas(s);
    const aqui = s.tmux === caja.dataset.tmux && String(s.ventana_idx) === String(ventanaVista());
    const total = datos.maquina && datos.maquina.ram_total_mb;
    return `<div class="ag-cab">${volver()}${punto(s.estado)}<h3 class="ag-corta">${esc(s.nombre)}</h3>`
      + (aqui ? '' : `<a class="ag-ic" data-abre href="/trabajo?session=${encodeURIComponent(s.tmux)}&ventana=${s.ventana_idx}" title="Abrir su ventana" aria-label="Abrir su ventana"><svg viewBox="0 0 16 16"><path d="M6 3h7v7M13 3L6 10M10 13H3V6"/></svg></a>`)
      + (talla() === 'grande' ? mandos() : '') + '</div>'
      + `<div class="ag-mini">${medidor('RAM', mem(s.ram_mb) || null, total ? s.ram_mb / total * 100 : null, 'La de Claude y todo lo que tiene encendido')}`
      + `${medidor('CPU', porciento(s.cpu), s.cpu, 'De todo el procesador')}</div>${velocidad(s, 'La de Claude y todo lo que tiene encendido')}`
      + `<div class="ag-cuerpo">`
      + `<p class="ag-nada">${[esc(s.proyecto), s.tema !== s.nombre ? esc(s.tema) : '', [ESTADO[s.estado], lapso(hace(s.desde))].filter(Boolean).join(', ')].filter(Boolean).join(' · ')}</p>`
      + seccion('subs', 'Subagentes', vivos.length, vivos.length ? vivos.map(filaSub).join('') : '<p class="ag-nada">Ninguno trabajando.</p>')
      + seccion('propio', 'Encendido', cuenta(suyo) || 0, suyo.length ? suyo.map((c) => filaCosa(c, false)).join('') : '<p class="ag-nada">Nada.</p>')
      + (pasados.length ? seccion('pasados', 'Ya terminaron', pasados.length, pasados.map(filaSub).join('')) : '')
      + `</div>${pie(true)}`;
  }

  function ficha(c) {
    const f = (t, v) => v ? `<dt>${t}</dt><dd>${v}</dd>` : '';
    return `<div class="ag-cab">${volver()}<h3 class="ag-corta">${esc(c.nombre)}</h3>${talla() === 'grande' ? mandos() : ''}</div><div class="ag-cuerpo"><dl class="ag-ficha">`
      + f('Qué es', `${TIPOS[c.tipo] ? TIPOS[c.tipo][0] : ''}, ${esc(c.tecnologia)}`)
      + f('Para qué', esc(c.para_que)) + f('Se queda', esc(c.motivo))
      + f('Lo abrió', c.agente ? `Un subagente${c.agente_tipo ? ` (${esc(c.agente_tipo)})` : ''}` : '')
      + f(c.puertos.length > 1 ? 'Puertos' : 'Puerto', c.puertos.join(', ') || 'Ninguno')
      + f('De quién', dueno({ ...c, motivo: '' })) + f('Lo sostiene', esc(c.lanzador)) + f('Encendido', `hace ${dura(Math.round(hace(c.desde)))}`)
      + f('RAM', mem(c.ram_mb)) + '</dl>'
      + (st.off === c.clave ? confirmar(c) : '<div class="ag-seguro">'
        + (c.apagable ? `<button type="button" class="peligro" data-off="${esc(c.clave)}">Apagar</button>` : '')
        + (c.se_queda ? `<button type="button" data-queda="no">Ya no se queda</button>`
          : c.por_revisar ? `<button type="button" data-queda="si">Que se quede</button>` : '') + '</div>')
      + '</div>' + pie(true);
  }

  function pie(enElDetalle) {
    if (enElDetalle && talla() === 'grande') return '';    // ya sale bajo la lista
    const vieja = hace(datos.tomado_en);
    const partes = [];
    if (st.dijo) partes.push(`<b>${esc(st.dijo)}</b>`);
    if (fallo) partes.push('No se pudo actualizar: esto es lo último que se supo.');
    if (datos.sesiones.length && vieja > MUESTRA_VIEJA_S) partes.push(`Las sesiones son de hace ${lapso(vieja)}.`);
    return partes.length ? `<div class="ag-pie" role="status">${partes.join(' ')}</div>` : '';
  }

  // ── Pintar ─────────────────────────────────────────────────────────────

  function ventanaVista() {
    const bloque = document.querySelector('.por-ventana.viendo');
    return bloque ? bloque.dataset.ventana : null;
  }

  function pintar() {
    if (!datos) { caja.innerHTML = `<p class="ag-nada">${fallo ? 'No se pudo leer. Se vuelve a intentar solo.' : 'Mirando qué hay…'}</p>`; return; }
    if (st.sigue && !sola) {
      const v = ventanaVista();
      const s = datos.sesiones.find((x) => x.tmux === caja.dataset.tmux && String(x.ventana_idx) === String(v));
      st.dentro = s ? s.clave : null;
    }
    const s = st.dentro && datos.sesiones.find((x) => x.clave === st.dentro);
    const c = !s && st.cosa && datos.cosas.find((x) => x.clave === st.cosa);
    const tam = talla();
    const uno = s ? detalle(s) : c ? ficha(c) : '';
    const html = tam === 'chico' ? barrita()
      : tam === 'grande' ? `<div class="ag-dos"><section>${centro()}</section><section>${uno || `<div class="ag-cab">${mandos()}</div><p class="ag-nada">Elige una sesión o algo encendido.</p>`}</section></div>`
      : uno || centro();
    // Sin cambios no se toca: repintar cada 5 s quitaría el foco y la selección.
    if (html === pintado) return;
    const arriba = [...caja.querySelectorAll('.ag-cuerpo')].map((x) => x.scrollTop);
    const activo = caja.contains(document.activeElement) ? document.activeElement : null;
    const cual = activo && ['sec', 'ir', 'cosa', 'tab', 'off', 'deja'].find((k) => activo.dataset[k]);
    const valor = cual && activo.dataset[cual];
    const buscando = activo && activo.dataset.busca !== undefined ? activo.selectionStart : null;
    caja.innerHTML = html;
    pintado = html;
    caja.querySelectorAll('.ag-cuerpo').forEach((x, i) => { x.scrollTop = arriba[i] || 0; });
    if (cual) { const n = [...caja.querySelectorAll(`[data-${cual}]`)].find((x) => x.dataset[cual] === valor); if (n) n.focus(); }
    if (buscando !== null) { const n = caja.querySelector('[data-busca]'); if (n) { n.focus(); n.setSelectionRange(buscando, buscando); } }
  }

  async function mandar(ruta, cuerpo) {
    try {
      const r = await fetch(ruta, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cuerpo) });
      return await r.json();
    } catch (e) { return { ok: false, error: 'No se pudo hablar con el hub.' }; }
  }

  async function apagar(clave, todo) {
    const firma = st.plan[todo ? 'todo' : 'uno'].firma;
    st.off = null; st.dijo = 'Apagando…'; pintar();
    const r = await mandar('/api/agentes/apagar', { clave, todo, firma });
    const puertos = r.libres || [];
    st.dijo = !r.ok ? r.error : r.motivo ? r.motivo : puertos.length
      ? `Apagado. ${puertos.length > 1 ? 'Quedaron libres los puertos' : 'Quedó libre el puerto'} ${puertos.join(' y ')}.` : 'Apagado.';
    // Fuera ya: la próxima lectura tarda, y un botón sobre algo apagado confunde.
    if (r.ok && r.apagado) datos.cosas = datos.cosas.filter((c) => c.clave !== clave);
    pintar();
    await refrescar();
  }

  async function dejar(clave, si) {
    const r = await mandar('/api/agentes/quedarse', { clave, si });
    st.dijo = r.ok ? '' : r.error;
    await refrescar();
  }

  async function ponerDeclara(si) {
    const r = await mandar('/api/agentes/declara', { si });
    st.dijo = !r.ok ? r.error : si ? 'Puesto. Vale para las sesiones que abras desde ahora.' : `Quitado. ${r.aviso || ''}`.trim();
    await refrescar();
  }

  let pidiendo = false;
  async function refrescar() {
    // Con el panel plegado la hoja sigue «abierta» y no la ve nadie.
    if (!abierta || pidiendo || !caja.getClientRects().length) return;
    pidiendo = true;
    try {
      const r = await fetch('/api/agentes');
      if (!r.ok) throw new Error(String(r.status));
      datos = await r.json();
      fallo = false;
    } catch (e) { fallo = true; } finally { pidiendo = false; }
    pintar();
  }

  caja.addEventListener('click', (e) => {
    const de = (sel) => e.target.closest(sel);
    let b;
    if (st.dijo && st.dijo !== 'Apagando…') st.dijo = '';
    if ((b = de('[data-off]'))) { if (st.off !== b.dataset.off) { preguntar(b.dataset.off); return; } st.off = null; }
    else if ((b = de('[data-talla]'))) { flota.talla(TALLAS[b.dataset.talla][2], TALLAS[b.dataset.talla][3]); return; }
    else if ((b = de('[data-abre]'))) { if (flota) { e.preventDefault(); flota.ir(b.getAttribute('href')); } return; }
    else if (de('[data-no]')) st.off = null;
    else if ((b = de('[data-si]'))) { if (st.off && st.plan) apagar(st.off, b.dataset.si === 'todo'); return; }
    else if ((b = de('[data-juego]'))) { cambiarJuego(b.dataset.juego === 'si'); return; }
    else if ((b = de('[data-deja]'))) { cambiarDeja(b.dataset.deja); return; }
    else if ((b = de('[data-declara]'))) { ponerDeclara(b.dataset.declara === 'si'); return; }
    else if ((b = de('[data-queda]'))) { dejar(st.cosa, b.dataset.queda === 'si'); return; }
    else if ((b = de('[data-sec]'))) st.abierto[b.dataset.sec] = b.getAttribute('aria-expanded') !== 'true';
    else if ((b = de('[data-tab]'))) st.tab = b.dataset.tab;
    else if (de('[data-atras]')) { st.dentro = st.cosa = st.off = null; st.sigue = false; }
    else if ((b = de('[data-ir]'))) { st.dentro = b.dataset.ir; st.cosa = null; st.sigue = false; }
    else if ((b = de('[data-cosa]'))) {
      const c = datos.cosas.find((x) => x.clave === b.dataset.cosa);
      if (!c) return;
      const s = c.sesion && datos.sesiones.find((x) => x.sesion === c.sesion);
      st.cosa = c.clave; st.dentro = s ? s.clave : null; st.off = null; st.sigue = false;
      if (s) { st.abierto.propio = true; pintar(); const n = caja.querySelector('.ag-r.on'); if (n) n.scrollIntoView({ block: 'nearest' }); return; }
    } else return;
    pintar();
  });
  caja.addEventListener('input', (e) => { if (e.target.dataset.busca !== undefined) { st.busca = e.target.value; pintar(); } });

  document.querySelectorAll('.pest-lado button[data-hoja]').forEach((bt) => bt.addEventListener('click', () => {
    const antes = abierta;
    abierta = bt.dataset.hoja === 'agentes';
    if (abierta && !antes) { st.sigue = true; st.cosa = null; pintar(); refrescar(); }
  }));
  if (sola) { window.addEventListener('resize', pintar); pintar(); refrescar(); }
  window.HubSondeo.cada(refrescar, CADENCIA);
})();
