/* Usar el Mac con el dedo y con el teclado del teléfono (C-0601 del hub).

   Va aparte de app.js, que tiene el mando de siempre (ratón y teclado): aquí sólo
   se traduce lo que hace el dedo y sale por el mismo sitio, `PuenteMando`.

   Los gestos, con «Usar el Mac desde aquí» puesto:
     tocar                       clic (dos toques, doble clic)
     mantener y soltar           clic derecho
     mantener y arrastrar        arrastrar con el botón pulsado (seleccionar, mover)
     arrastrar                   lo mismo, si la imagen se ve entera; si está
                                 ampliada, recorrerla
     dos dedos                   desplazar (la rueda)
     pellizcar                   ampliar la vista
   Arrastrar tiene dos sentidos a propósito: con la imagen ampliada, lo que más se
   hace es moverse por ella, y un arrastre sin querer movería una ventana o un
   archivo. «Mantener» lo distingue siempre, y se nota (vibra y sale un aro).

   Con «Puntero», el dedo mueve la flecha del Mac como en un touchpad, y tocar es
   clic donde esté la flecha: para acertar en un botón de 12 px, que con la yema
   encima no se ve. Los demás gestos son los mismos.

   Sin «Usar el Mac», dos dedos amplían y uno recorre la imagen: nada llega al Mac. */
(function () {
  'use strict';
  const M = window.PuenteMando, Z = window.PuenteZoom, UI = window.PuenteUI, V = window.PuenteVista;
  const pant = document.getElementById('pantalla');
  const marcoMac = document.getElementById('marco-mac');
  if (!pant || !marcoMac || !M || !Z || !UI) return;
  const $ = (s) => document.querySelector(s);
  const leer = (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } };
  const guardar = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* sin almacenamiento */ } };

  const MANTENER_MS = 450;     // lo de Android para una pulsación larga, algo menos
  const DOBLE_MS = 240;        // entre soltar un toque y empezar el segundo
  const SEGUNDO_MS = 330;      // y entre soltarlo y acabar el segundo
  const VIEJO_MS = 400;        // un toque que no salió en esto ya no sale: el Mac habrá cambiado
  // Los dedos de un pellizco no llegan a la vez: antes de esto no se pulsa nada.
  const PULSAR_MS = 110;
  // Lo que se mueve un dedo que quería estar quieto. Con «Puntero» o la imagen
  // ampliada, menos: ahí se empieza muy despacio, y tomarlo por «mantener»
  // arrastraría algo del Mac.
  const temblor = () => (conPuntero || pant.classList.contains('desplazable') ? 5 : 10);
  const PASO_RUEDA = 22;       // píxeles de dedo por paso de rueda (tres líneas)
  const distancia = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
  const enPagina = (t) => ({ x: t.clientX, y: t.clientY });

  // ── lo que se ve en el sitio donde actúa el dedo ─────────────────────────
  function marca(clase) {
    const d = document.createElement('div');
    d.className = clase; d.hidden = true;
    marcoMac.append(d);
    return d;
  }
  const flecha = marca('puntero-tactil');
  const aro = marca('aro-tactil');
  const letrero = document.createElement('span');
  aro.append(letrero);
  // En %, para que siga en su sitio al ampliar.
  const poner = (d, p) => { d.style.left = p.fx * 100 + '%'; d.style.top = p.fy * 100 + '%'; };
  function pulso(p) {
    const d = marca('pulso-tactil');
    poner(d, p); d.hidden = false;
    setTimeout(() => d.remove(), 450);
  }

  // ── el puntero: donde está la flecha cuando el dedo la mueve ─────────────
  const botonPuntero = $('#mando-puntero');
  let conPuntero = leer('puente-puntero') === 'si';
  let cursor = { fx: 0.5, fy: 0.5 };
  const aqui = () => M.puntoEn(cursor.fx, cursor.fy);
  function pintarPuntero() {
    botonPuntero.setAttribute('aria-pressed', conPuntero ? 'true' : 'false');
    flecha.hidden = !conPuntero || !M.activo();
    poner(flecha, cursor);
  }
  function centrarPuntero() {
    const r = pant.getBoundingClientRect();
    cursor = M.punto(r.left + r.width / 2, r.top + r.height / 2);
    poner(flecha, cursor);
  }
  // Que la flecha no se salga de lo que se ve: la imagen ampliada la sigue.
  function seguir() {
    const r = pant.getBoundingClientRect(), m = marcoMac.getBoundingClientRect();
    const x = m.left + cursor.fx * m.width, y = m.top + cursor.fy * m.height;
    const mx = Math.min(60, r.width / 4), my = Math.min(60, r.height / 4);
    if (x < r.left + mx) pant.scrollLeft -= r.left + mx - x;
    if (x > r.right - mx) pant.scrollLeft += x - (r.right - mx);
    if (y < r.top + my) pant.scrollTop -= r.top + my - y;
    if (y > r.bottom - my) pant.scrollTop += y - (r.bottom - my);
  }
  function moverPuntero(dx, dy, ms) {
    // Despacio afina (un tercio de lo que se mueve el dedo) y deprisa cruza la pantalla.
    const veloz = Math.hypot(dx, dy) / Math.max(1, ms);
    const k = Math.min(1.9, 0.35 + veloz * 1.3);
    const m = marcoMac.getBoundingClientRect();
    cursor = M.puntoEn(cursor.fx + dx * k / m.width, cursor.fy + dy * k / m.height);
    poner(flecha, cursor);
    seguir();
  }

  // ── mover el ratón del Mac, una vez por cuadro ───────────────────────────
  let ultimo = null, cuadro = 0, mandado = null;
  function mover(p, b) {
    ultimo = [p, b];
    if (!cuadro) cuadro = requestAnimationFrame(echar);
  }
  function echar() {
    cancelAnimationFrame(cuadro); cuadro = 0;
    if (ultimo) { const [p, b] = ultimo; ultimo = null; mandado = p; M.raton(p, b); }
  }

  // ── los gestos ───────────────────────────────────────────────────────────
  let g = null;        // el gesto en curso
  let toque = null;    // un toque que aún puede ser la mitad de un doble

  // Un aviso que se repetiría a cada toque, de vez en cuando.
  let dichoEn = -1e9;
  function decir(texto) {
    if (performance.now() - dichoEn < 4000) return;
    dichoEn = performance.now();
    UI.fugaz(texto);
  }

  function clic(p, b, veces) {
    escribirYa();
    pulso(p);
    M.enviar({ t: 'clic', ...p, b, veces });
  }
  // El clic espera a ver si llega el segundo toque: mandar el primero en el acto y
  // otro después dejaría el doble clic a merced de la red del teléfono (el Mac
  // sólo los junta si le llegan seguidos). Así sale entero, y lo hace el puente.
  function soltarToque() {
    if (!toque) return;
    clearTimeout(toque.reloj);
    const t = toque; toque = null;
    if (performance.now() - t.t <= VIEJO_MS) clic(t.p, 1, 1);
  }
  function olvidarToque() {
    if (toque) { clearTimeout(toque.reloj); toque = null; }
  }
  // Lo que se teclea va detrás de lo que se tocó: tocar un campo y escribir en él
  // enseguida no puede llegar al revés.
  function antesDeTeclear() { soltarToque(); escribirYa(); }

  function pulsar(p) {
    escribirYa();
    M.raton(p, 0);  // primero ahí, y luego el botón: arrastrar empieza donde se puso el dedo
    M.raton(p, 1);
    mandado = p;
    g.fase = 'arrastrar';
    requestAnimationFrame(borde);
  }
  function soltarBoton() {
    if (!g || g.fase !== 'arrastrar') return;
    echar();
    // Donde se vio por última vez, no donde caiga ahora el dedo: si la página se
    // movió debajo (el teclado que sube, el teléfono que gira), es otro sitio.
    M.raton(mandado, 0);
  }
  function dejar() {  // lo que hiciera un dedo, cuando llega otro o se corta
    if (!g) return;
    clearTimeout(g.reloj); clearTimeout(g.arranque);
    soltarBoton();
    aro.hidden = true;
  }
  // El puente ya soltó lo pulsado (otra ventana delante, sin conexión, Claude con el
  // Mac): el gesto acaba ahí, y seguir moviendo el dedo no vuelve a pulsar. Lo que
  // quedaba por teclear tampoco sale: sería la mitad de algo.
  // Salvo que sólo se soltara el gesto (`detail`), con un texto aún tecleándose.
  document.addEventListener('puente-soltado', (e) => {
    olvidarToque();
    if (!e.detail) {
      clearTimeout(relojCola); relojCola = 0; cola = [];
      if (antes !== CEBO) { frontera = antes.length; vaciar(); }  // ni se corrige lo que quizá no llegó
    }
    if (cuadro) { cancelAnimationFrame(cuadro); cuadro = 0; }
    ultimo = null;
    if (!g) return;
    clearTimeout(g.reloj); clearTimeout(g.arranque);
    aro.hidden = true;
    g = { fase: 'fin' };
  });
  // Faltan letras en el Mac: lo escrito después sale igual, pero sin borrar nada, que
  // sería una letra de otra palabra.
  document.addEventListener('puente-faltan-letras', () => {
    cola = cola.filter((o) => o.texto);
    if (antes !== CEBO) { frontera = antes.length; vaciar(); }
  });
  // La imagen cambió de sitio con el dedo puesto. Un arrastre se suelta donde iba; un
  // toque sigue valiendo —su punto del Mac es el de cuando se puso el dedo—, pero ya
  // no puede convertirse en otra cosa.
  function movida() {
    if (!g || g.fase === 'dos' || g.fase === 'fin') return;
    if (g.fase === 'pendiente') { clearTimeout(g.reloj); g.soloToque = true; return; }
    dejar();
    g = { fase: 'fin' };
  }
  window.addEventListener('resize', movida);
  let medida = '';
  new ResizeObserver(() => {
    const ahora = pant.clientWidth + '×' + pant.clientHeight;
    if (ahora === medida) return;
    medida = ahora;
    if (Z.ampliada()) Z.repintar();  // el teclado que sube no siempre da un `resize` con la caja ya en su sitio
    movida();
  }).observe(pant);
  // Arrastrando hasta el borde con la imagen ampliada, la imagen sigue.
  function borde() {
    if (!g || g.fase !== 'arrastrar' || conPuntero) return;
    const r = pant.getBoundingClientRect();
    const hacia = (v, a, b) => (v < a + 26 ? -7 : v > b - 26 ? 7 : 0);
    const dx = hacia(g.x, r.left, r.right), dy = hacia(g.y, r.top, r.bottom);
    if ((dx || dy) && pant.classList.contains('desplazable')) {
      const antes = [pant.scrollLeft, pant.scrollTop];
      pant.scrollLeft += dx; pant.scrollTop += dy;
      if (antes[0] !== pant.scrollLeft || antes[1] !== pant.scrollTop) mover(M.punto(g.x, g.y), 1);
    }
    requestAnimationFrame(borde);
  }

  function unDedo(t) {
    const p = enPagina(t);
    const segundo = !!toque && distancia(p, toque) < 32;
    const ya = performance.now();
    if (segundo) {
      // No espera a este dedo sin plazo: si no acaba en doble clic, el primero sale ya.
      clearTimeout(toque.reloj);
      toque.reloj = setTimeout(soltarToque, Math.max(0, SEGUNDO_MS - (ya - toque.t)));
    } else soltarToque();
    const img = marcoMac.getBoundingClientRect();
    g = { fase: 'pendiente', x0: p.x, y0: p.y, x: p.x, y: p.y, t: ya, t0: ya, segundo,
          // Qué punto del Mac había debajo al poner el dedo: es lo que se quiso tocar.
          p0: conPuntero ? aqui() : M.punto(p.x, p.y),
          // El margen negro de alrededor no es el Mac: tocar ahí haría clic en su borde.
          dentro: conPuntero || (p.x >= img.left && p.x <= img.right && p.y >= img.top && p.y <= img.bottom) };
    g.reloj = setTimeout(() => {
      if (!g || g.fase !== 'pendiente' || !g.dentro) return;
      // Ya se venía moviendo, muy despacio: es empezar a recorrer (o a apuntar), no mantener.
      if (temblor() < 10 && distancia(g, { x: g.x0, y: g.y0 }) >= 3) return;
      soltarToque();
      g.fase = 'mantenido';
      poner(aro, g.p0);
      letrero.textContent = 'Suelta: clic derecho · Arrastra: mover';
      aro.classList.remove('sin-letrero');
      aro.hidden = false;
      centrarLetrero();
      if (navigator.vibrate) navigator.vibrate(30);
    }, MANTENER_MS);
  }
  // El letrero no se sale por los lados de lo que se ve.
  function centrarLetrero() {
    letrero.style.marginLeft = '0px';
    const r = pant.getBoundingClientRect(), l = letrero.getBoundingClientRect();
    const falta = l.left < r.left + 6 ? r.left + 6 - l.left : l.right > r.right - 6 ? r.right - 6 - l.right : 0;
    letrero.style.marginLeft = 2 * falta + 'px';  // centrado con translate: el margen cuenta la mitad
    letrero.classList.toggle('debajo', l.top < r.top + 4);
  }
  function dosDedos(ts) {
    const a = enPagina(ts[0]), b = enPagina(ts[1]);
    const m = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
    const img = marcoMac.getBoundingClientRect();
    const parte = (v, desde, largo) => Math.min(1, Math.max(0, (v - desde) / largo));
    g = { fase: 'dos', d0: distancia(a, b), z0: Z.actual(), m0: m, m, que: '', acumulado: 0,
          fx: parte(m.x, img.left, img.width), fy: parte(m.y, img.top, img.height) };
  }

  // Tumbado y con el teclado abierto, el Mac queda del tamaño de un sello: un toque
  // ahí caería a 100 px de donde se quiso.
  const seAcierta = () => marcoMac.getBoundingClientRect().width >= 240;

  // Empieza el arrastre de un dedo que ya se movió: con su plazo, por si era la
  // mitad de un pellizco.
  function arrancar() {
    const falta = PULSAR_MS - (performance.now() - g.t0);
    if (falta <= 0) { pulsar(g.p0); return; }
    const este = g;
    g.fase = 'arranca';
    g.arranque = setTimeout(() => {
      if (g !== este || g.fase !== 'arranca') return;
      pulsar(g.p0);
      if (!conPuntero) mover(M.punto(g.x, g.y), 1);
    }, falta);
  }

  pant.addEventListener('touchstart', (e) => {
    const n = e.targetTouches.length;
    if (!M.activo()) {
      // Sólo mirando, un dedo es de la página (bajar por ella, recorrer la imagen).
      if (n === 2 && e.cancelable) { e.preventDefault(); dosDedos(e.targetTouches); }
      return;
    }
    if (e.cancelable) e.preventDefault();
    if (n === 1 && !seAcierta()) {
      dejar(); soltarToque();
      g = { fase: 'fin' };
      decir('Aquí el Mac se ve muy pequeño para tocarlo: cierra el teclado o amplíalo con dos dedos');
    } else if (n === 1) { dejar(); unDedo(e.targetTouches[0]); }
    else { dejar(); soltarToque(); if (n === 2) dosDedos(e.targetTouches); else g = { fase: 'fin' }; }
  }, { passive: false });

  pant.addEventListener('touchmove', (e) => {
    if (!g) return;
    if (e.cancelable) e.preventDefault();
    if (g.fase === 'fin') return;
    if (g.fase === 'dos') { if (e.targetTouches.length === 2) moverDos(e.targetTouches); return; }
    const p = enPagina(e.targetTouches[0]);
    const dx = p.x - g.x, dy = p.y - g.y;
    if (g.fase === 'pendiente' || g.fase === 'mantenido') {
      if (distancia(p, { x: g.x0, y: g.y0 }) < temblor()) { g.x = p.x; g.y = p.y; g.t = performance.now(); return; }
      clearTimeout(g.reloj);
      soltarToque();
      if (g.soloToque) { g = { fase: 'fin' }; return; }
      if (g.fase === 'mantenido') {
        aro.classList.add('sin-letrero');
        pulsar(g.p0);
      } else if (conPuntero) g.fase = 'apuntar';
      else if (pant.classList.contains('desplazable') || !g.dentro) g.fase = 'recorrer';
      else arrancar();
    }
    if (g.fase === 'arranca') { g.x = p.x; g.y = p.y; return; }
    const ahora = performance.now();
    if (g.fase === 'recorrer') { pant.scrollLeft -= dx; pant.scrollTop -= dy; }
    else if (conPuntero) {
      moverPuntero(dx, dy, ahora - g.t);
      mover(aqui(), g.fase === 'arrastrar' ? 1 : 0);
      poner(aro, cursor);
    } else {
      mover(M.punto(p.x, p.y), 1);
      poner(aro, M.punto(p.x, p.y));
    }
    g.x = p.x; g.y = p.y; g.t = ahora;
  }, { passive: false });

  function moverDos(ts) {
    const a = enPagina(ts[0]), b = enPagina(ts[1]);
    const m = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }, d = distancia(a, b);
    if (!g.que) {
      const abierto = Math.abs(d - g.d0), corrido = distancia(m, g.m0);
      if (abierto > 18 && abierto > corrido) { g.que = 'ampliar'; g.d0 = d; }
      else if (corrido > 12) { g.que = 'desplazar'; empezarRueda(); }
      else return;
      g.m = m;
      return;
    }
    if (g.que === 'ampliar') {
      if (!Z.ampliada()) {  // en la tarjeta no cabe más grande: pasa a «Pantalla grande»
        if (d > g.d0) Z.ampliar(true);
      } else Z.acercar(g.z0 * d / g.d0, m.x, m.y, g.fx, g.fy);
    } else if (M.activo()) {
      g.acumulado += g.m.y - m.y;  // los dedos suben: se ve lo de más abajo, como en el teléfono
      const pasos = Math.trunc(g.acumulado / PASO_RUEDA);
      if (pasos) { g.acumulado -= pasos * PASO_RUEDA; M.enviar({ t: 'rueda', pasos }); }
    } else { pant.scrollLeft -= m.x - g.m.x; pant.scrollTop -= m.y - g.m.y; }
    g.m = m;
  }
  function empezarRueda() {
    if (!M.activo()) return;
    escribirYa();
    // El Mac desplaza lo que hay bajo su flecha: se lleva a donde están los dedos.
    if (!conPuntero) M.raton(M.punto(g.m0.x, g.m0.y), 0);
  }

  function acabar(e) {
    if (!g) return;
    if (e.cancelable) e.preventDefault();
    const quedan = e.targetTouches.length;
    // Un toque que la página atiende tarde (se quedó colgada) es tan viejo como uno guardado.
    const tarde = performance.now() - e.timeStamp > VIEJO_MS;
    if (g.fase === 'dos') { if (g.que === 'ampliar') Z.guardar(); }
    else if (g.fase !== 'fin') {
      clearTimeout(g.reloj); clearTimeout(g.arranque);
      if (g.fase === 'arrastrar') soltarBoton();
      else if (g.fase === 'apuntar') echar();
      else if (g.dentro && !tarde && g.fase === 'mantenido') clic(g.p0, 2, 1);
      else if (g.dentro && !tarde && g.fase === 'pendiente') {
        if (g.segundo && toque && performance.now() - toque.t <= VIEJO_MS) { const q = toque.p; olvidarToque(); clic(q, 1, 2); }
        else {
          soltarToque();
          escribirYa();  // lo que se escriba desde ahora va en el sitio nuevo
          toque = { p: g.p0, x: g.x0, y: g.y0, t: performance.now(), reloj: setTimeout(soltarToque, DOBLE_MS) };
        }
      }
      if (g.fase !== 'pendiente' || !g.dentro) soltarToque();  // no hubo segundo toque: el primero, ya
      aro.hidden = true;
    }
    g = quedan ? { fase: 'fin' } : null;  // el dedo que queda de dos no empieza otro gesto
  }
  pant.addEventListener('touchend', acabar, { passive: false });
  pant.addEventListener('touchcancel', () => { dejar(); olvidarToque(); g = null; });

  // ── el teclado del teléfono ──────────────────────────────────────────────
  // En Android una tecla no dice cuál es: el teclado va cambiando el texto de un
  // campo (y lo vuelve a cambiar al corregir, al poner un acento o al deslizar el
  // dedo). Se mira qué cambió en el campo y al Mac va lo mismo: borrar lo que
  // sobra y teclear lo nuevo, con «pegar», que respeta su teclado. Lo que manda es
  // siempre el final: si corrige una palabra de antes, se rehace desde ahí.
  const campo = $('#mando-campo');
  const botonTeclado = $('#mando-abrir-teclado');
  // Con el campo vacío, borrar no avisaría de nada: siempre hay unos espacios delante.
  const CEBO = '        ';
  let antes = CEBO, cola = [], relojCola = 0, relojOlvido = 0, avisado = false;

  // Lo que un teclado de Mac no puede escribir (emojis) no se manda ni se cuenta.
  const limpiar = (s) => s.normalize('NFC').replace(/\u00a0/g, ' ')
    .replace(/[\ud800-\udfff\u200b-\u200d\ufe0f\ufffc]/g, '');
  function echarCola() {
    clearTimeout(relojCola); relojCola = 0;
    for (const o of cola.splice(0)) {
      if (o.borrar) for (let i = 0; i < o.borrar; i++) M.enviar({ t: 'combinacion', atajo: 'backspace' });
      else for (let i = 0; i < o.texto.length; i += 2000) M.enviar({ t: 'pegar', texto: o.texto.slice(i, i + 2000) });
    }
  }
  const pronto = () => { if (!relojCola) relojCola = setTimeout(echarCola, 70); };
  function teclear(texto) {
    if (!texto) return;
    const u = cola[cola.length - 1];
    if (u && u.texto) u.texto += texto; else cola.push({ texto });
    pronto();
  }
  function borrar(n) {
    const u = cola[cola.length - 1];
    if (n && u && u.texto) {  // aún no salió: se quita de lo que espera
      const m = Math.min(n, u.texto.length);
      u.texto = u.texto.slice(0, -m); n -= m;
      if (!u.texto) cola.pop();
      if (n) { borrar(n); return; }
    }
    if (!n) return;
    const v = cola[cola.length - 1];
    if (v && v.borrar) v.borrar += n; else cola.push({ borrar: n });
    pronto();
  }
  // Nada de lo tecleado se queda en la página: al Enter, al tocar otra cosa, al
  // cerrar el teclado y tras unos segundos parado.
  //
  // 🔴 Pero nunca a media palabra: mientras el teclado compone (o dicta), el texto
  // del campo es suyo, y al vaciárselo vuelve a escribir la palabra entera. Se vacía
  // cuando la suelte.
  let componiendo = false, porVaciar = false;
  // Hasta dónde llega lo que se escribió en otro sitio del Mac (se tocó después): ahí
  // ya no se corrige nada, que borraría lo que hay ahora junto al cursor.
  let frontera = 0;
  function vaciar() {
    if (componiendo) { porVaciar = true; return; }
    porVaciar = false; frontera = 0;
    clearTimeout(relojOlvido);
    campo.value = document.activeElement === campo ? CEBO : '';
    antes = CEBO;
    alFinal();
  }
  function alFinal() {
    if (componiendo) return;
    const n = campo.value.length;
    if (document.activeElement === campo && (campo.selectionStart !== n || campo.selectionEnd !== n)) campo.setSelectionRange(n, n);
  }
  function escribirYa() {
    if (cola.length) echarCola();
    if (antes !== CEBO) { frontera = antes.length; vaciar(); }
  }

  campo.addEventListener('compositionstart', () => { componiendo = true; });
  campo.addEventListener('compositionend', () => {
    componiendo = false;
    // El último cambio puede venir con el final de la composición, sin un `input` detrás.
    setTimeout(() => { if (!componiendo) { leerCampo(); if (porVaciar) vaciar(); } }, 0);
  });
  campo.addEventListener('input', () => { soltarToque(); leerCampo(); });
  function leerCampo() {
    const ahora = limpiar(campo.value);
    if (ahora === antes) return;
    if (!M.listo()) { antes = ahora; vaciar(); return; }  // no llega al Mac, ni ahora ni después
    let i = 0;
    while (i < antes.length && i < ahora.length && antes[i] === ahora[i]) i++;
    if (i < frontera) {
      if (i === ahora.length) frontera = i;  // borrando a mano: eso sí es para el sitio nuevo
      else i = Math.min(frontera, antes.length, ahora.length);
    }
    if (antes.length > i) borrar(antes.length - i);
    const nuevo = ahora.slice(i);
    antes = ahora;
    const partes = nuevo.split('\n');
    partes.forEach((texto, k) => {
      if (k) { echarCola(); M.enviar({ t: 'combinacion', atajo: 'enter' }); }
      teclear(texto);
    });
    if (!avisado && /[^\x00-\x7f]/.test(nuevo)) { avisado = true; M.acentos(); }
    if (partes.length > 1) { vaciar(); return; }
    clearTimeout(relojOlvido);
    relojOlvido = setTimeout(vaciar, 5000);
    if (campo.value.length < 3) vaciar();  // borró casi todo el cebo: se repone
  }
  // Se escribe siempre al final: lo que hay en el campo no es lo que se ve en el Mac.
  document.addEventListener('selectionchange', () => { if (document.activeElement === campo) alFinal(); });
  M.alNoPoder = (motivo) => {
    if (document.activeElement !== campo || !/^No pegué nada/.test(motivo)) return false;
    vaciar();
    UI.fugaz(motivo.replace('No pegué nada', 'Eso no se puede teclear'), true);
    return true;
  };

  // Con el gesto de atrás el teclado se esconde y el campo conserva el foco: pulsar
  // «Teclado» entonces es volver a sacarlo, no cerrarlo.
  const arriba = (() => { try { return window.top.PuenteVista || V; } catch (e) { return V; } })();
  let vioTeclado = false;
  function pintarTeclado() {
    const con = document.activeElement === campo;
    if (arriba.teclado) vioTeclado = true;
    const escribiendo = con && arriba.teclado, raiz = document.documentElement;
    if (raiz.classList.contains('escribiendo') !== escribiendo) {
      raiz.classList.toggle('escribiendo', escribiendo);
      if (Z.ampliada()) Z.repintar();  // la barra de arriba se quita o vuelve: otro alto
    }
    botonTeclado.setAttribute('aria-pressed', con && (arriba.teclado || !vioTeclado) ? 'true' : 'false');
  }
  UI.botonTecla(botonTeclado, () => {
    const con = document.activeElement === campo;
    if (con && (arriba.teclado || !vioTeclado)) { campo.blur(); return; }
    if (con) campo.blur();
    campo.focus({ preventScroll: true });
  });
  campo.addEventListener('focus', () => { vaciar(); pintarTeclado(); });
  campo.addEventListener('blur', () => { componiendo = false; echarCola(); vaciar(); pintarTeclado(); });
  window.addEventListener('resize', pintarTeclado);

  // Un teclado de verdad con el campo abierto (una tablet con Bluetooth): esa tecla
  // va por su camino, y lo que había en el campo ya no dice dónde está el cursor.
  window.addEventListener('keydown', (e) => {
    if (!M.activo()) return;
    if (e.target === campo && e.code) antesDeTeclear(); else soltarToque();
  }, true);

  // ── la barra de teclas ───────────────────────────────────────────────────
  const teclas = $('#mando-teclas');
  const REPITEN = ['backspace', 'left', 'right', 'up', 'down'];
  for (const b of teclas.querySelectorAll('[data-tecla]')) {
    UI.botonTecla(b, () => {
      antesDeTeclear();
      M.enviar({ t: 'combinacion', atajo: b.dataset.tecla });
    }, REPITEN.includes(b.dataset.tecla));
  }
  UI.botonTecla($('#mando-pegar-tel'), () => { antesDeTeclear(); $('#mando-pegar').click(); });

  UI.botonTecla(botonPuntero, () => {
    conPuntero = !conPuntero;
    guardar('puente-puntero', conPuntero ? 'si' : 'no');
    if (conPuntero) { centrarPuntero(); M.raton(aqui(), 0); }
    pintarPuntero();
    UI.fugaz(conPuntero ? 'Desliza el dedo para mover la flecha y toca para hacer clic donde esté'
      : 'Toca directamente donde quieras hacer clic');
  });

  // ── la ayuda de los gestos ───────────────────────────────────────────────
  const GESTOS = [
    ['Tocar', 'clic'], ['Dos toques', 'doble clic'], ['Mantener y soltar', 'clic derecho'],
    ['Mantener y arrastrar', 'seleccionar o mover algo'],
    ['Arrastrar', 'moverte por la imagen, si está ampliada; si se ve entera, seleccionar o mover'],
    ['Dos dedos', 'subir y bajar por lo que haya debajo'], ['Pellizcar', 'ampliar la imagen'],
    ['Botón «Puntero»', 'el dedo mueve la flecha, como en un touchpad: para acertar en botones pequeños'],
    ['Botón «Teclado»', 'escribir en el Mac con el teclado del teléfono, que puede recordar lo que escribes'],
    ['Contraseñas', 'cópialas de tu gestor y usa «Pegar texto»'],
  ];
  function ayuda() {
    guardar('puente-gestos-vistos', 'si');
    const velo = document.createElement('div');
    velo.className = 'velo';
    const caja = document.createElement('div');
    caja.className = 'dialogo dialogo-gestos';
    caja.setAttribute('role', 'dialog'); caja.setAttribute('aria-modal', 'true'); caja.setAttribute('aria-label', 'Usar el Mac con el dedo');
    const h = document.createElement('h2'); h.textContent = 'Usar el Mac con el dedo';
    const dl = document.createElement('dl');
    for (const [que, hace] of GESTOS) {
      const dt = document.createElement('dt'); dt.textContent = que;
      const dd = document.createElement('dd'); dd.textContent = hace;
      dl.append(dt, dd);
    }
    const ya = document.createElement('button');
    ya.className = 'cta'; ya.textContent = 'Entendido';
    ya.onclick = () => velo.remove();
    velo.onclick = (e) => { if (e.target === velo) velo.remove(); };
    const pie = document.createElement('div'); pie.className = 'fila'; pie.append(ya);
    caja.append(h, dl, pie); velo.append(caja); document.body.append(velo);
    ya.focus();
  }
  $('#mando-gestos').addEventListener('click', ayuda);

  // ── al empezar y al dejar de usar el Mac ─────────────────────────────────
  const deUso = document.querySelectorAll('[data-usando-tactil]');
  document.addEventListener('puente-mando', (e) => {
    const si = e.detail.activo;
    for (const b of deUso) b.hidden = !si;
    if (!si) {
      if (g) { clearTimeout(g.reloj); clearTimeout(g.arranque); g = null; }
      olvidarToque();
      clearTimeout(relojCola); relojCola = 0; cola = [];
      aro.hidden = true;
      campo.blur();
    } else if (V.tactil()) {
      // En el teléfono, en la tarjeta no se acierta a nada: a toda la pantalla.
      if (V.estrecho() && !Z.ampliada()) Z.ampliar(true);
      if (leer('puente-gestos-vistos') !== 'si') ayuda();
      requestAnimationFrame(() => requestAnimationFrame(centrarPuntero));
    }
    pintarPuntero();
  });
  // Y salir de la pantalla grande es dejar de usarlo: en la tarjeta no se sabría que sigue.
  $('#ampliar').addEventListener('click', () => {
    if (V.tactil() && V.estrecho() && M.activo() && !Z.ampliada()) M.parar();
  });
  window.PuenteTactil = { conPuntero: () => conPuntero };
})();
