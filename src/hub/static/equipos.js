/* El organigrama: equipos, líderes, quién le habla a quién, prioridad y RAM
 * (C-0603, decisión 531). Sale de la maqueta que aprobó el dueño.
 *
 * Todo viene de `/api/equipos` y se guarda ahí mismo, entero, en cada cambio:
 * por eso «Deshacer» es mandar lo de antes. Si el hub dice que no, se vuelve a
 * lo que él tiene y se dice por qué.
 *
 * Claves de aquí: `s<id>` una sesión y `p<id>` un equipo; una conexión es
 * `desde>hacia`. Fuera viajan como `s:<id>` y `e:<id>`.
 */
(function () {
  const caja = document.getElementById('equipos');
  if (!caja) return;
  const $ = (s) => caja.querySelector(s), $$ = (s) => [...caja.querySelectorAll(s)];
  const lienzo = $('.eq-lienzo'), dice = $('.eq-dice');

  const CADENCIA = 5000, CLAVE_PLEGADOS = 'hub.equipos.plegados';
  const ICONOS = {
    bolsa: '<path d="M3 5.500h10l.7 8H2.300zM5.500 7V4.500a2.500 2.500 0 015 0V7"/>', tarjeta: '<rect x="1.800" y="3.500" width="12.400" height="9" rx="1.500"/><path d="M1.800 6.500h12.400M4.500 10h2.500"/>',
    pin: '<path d="M8 14.200S3.300 10 3.300 6.600a4.700 4.700 0 019.400 0C12.700 10 8 14.200 8 14.200z"/><circle cx="8" cy="6.600" r="1.600"/>', lapiz: '<path d="M2.500 13.500l.8-3.300 7.600-7.600 2.500 2.500-7.600 7.600zM9.300 4.200l2.500 2.500"/>',
    casa: '<path d="M2 7.800L8 2.500l6 5.300M3.800 6.700v6.800h8.400V6.700M6.500 13.500V9.800h3v3.700"/>', libro: '<path d="M8 4C6.500 2.800 4.500 2.600 2 2.800v9.700c2.500-.2 4.500 0 6 1.200 1.500-1.200 3.500-1.400 6-1.200V2.800C11.500 2.600 9.500 2.800 8 4zM8 4v9.700"/>',
    llave: '<path d="M13.600 4.600a3.600 3.600 0 01-4.900 4.200l-4.500 4.500-1.500-1.500 4.500-4.500a3.600 3.600 0 014.200-4.900L9.300 4.500l2.200 2.200z"/>', barras: '<path d="M2.500 13.500h11M4.500 11V8M8 11V3.500M11.500 11V6"/>',
    mando: '<rect x="1.500" y="4.800" width="13" height="7" rx="3.500"/><path d="M5 7v2.600M3.700 8.300h2.600M10.500 7.500h.01M12 9.200h.01"/>', nube: '<path d="M4.500 12.500a3 3 0 01-.3-6 4 4 0 017.700.7 2.700 2.700 0 01-.4 5.300z"/>',
    foto: '<rect x="1.800" y="4.500" width="12.400" height="8.500" rx="1.500"/><circle cx="8" cy="8.700" r="2.300"/><path d="M5.500 4.500l1-1.700h3l1 1.700"/>', rayo: '<path d="M9 1.800L3.500 9H8l-1 5.200L12.500 7H8z"/>',
  };
  const PRIORIDAD = { 3: ['Va primero', 'Le toca más memoria'], 2: ['Normal', 'A partes iguales'], 1: ['Puede esperar', 'Le toca menos'] };
  const ESTADO = { espera: 'Te espera', trabaja: 'Trabajando', fondo: 'Terminó, con algo suyo corriendo', libre: 'Libre', cerrada: 'Cerrada' };
  /* Si las sesiones hacen caso a esto (`/api/equipos/cumplir`). */
  const CUMPLIR = { no: ['Apagado', 'Tus sesiones no se enteran de su equipo ni de su papel. La prioridad sí cuenta al repartir.'],
    observa: ['Sólo avisar', 'Cada sesión sabe su equipo y con quién habla. No se impide nada: los mensajes que no tocan pasan y quedan apuntados.'],
    aplica: ['Aplicar', 'Además, un mensaje entre dos que no conectaste no sale, y los que sí llegan sin pedirte permiso.'] };
  /* Lo que se lee en la caja de arriba. Repartir la memoria y hacer caso al
   * organigrama se encienden aparte: apagado lo segundo, decía «Apagada» con
   * el hub repartiendo (C-0620). */
  const haceCima = () => datos.cumplir === 'a medias' ? 'A medias · ' : datos.vigila.modo !== 'apagado' ? 'Repartiendo · '
    : { no: 'Apagada · ', observa: 'Sólo avisa · ' }[datos.cumplir] || '';
  const ROLES = ['Backend', 'Frontend', 'Pruebas', 'Diseño', 'Orquestador'];
  /* Límites por sesión: de dónde sale el primer valor, y de cuánto en cuánto. */
  const LIMITES = { blando: ['Límite blando', 'Al llegar, baja el ritmo', 60, 5, 5, 100, ' %'],
                    duro: ['Límite duro', 'Al llegar, guarda y para', 65, 5, 5, 100, ' %'] };

  // Medidas del dibujo, en px: las comparten el trazado y el HTML.
  const ANCHO = 212, CAB = 62, ALTO = 44, AIRE = 6;

  let datos = null, M = null, L = null, ses = [], version = '', guardando = Promise.resolve(), pendientes = 0, cambios = 0, pintado = '', soltando = false;
  const st = { sel: null, une: null, dijo: '', error: false, busca: '', deja: null };
  const hist = [];
  let plegados = new Set();
  try { plegados = new Set(JSON.parse(localStorage.getItem(CLAVE_PLEGADOS) || '[]')); } catch (e) { /* sin almacén, abiertos */ }

  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const svg = (d, v = '0 0 16 16', clase = '') => `<svg viewBox="${v}" class="${clase}" aria-hidden="true">${d}</svg>`;
  const ESTRELLA = '<svg class="eq-est" viewBox="0 0 12 12" role="img" aria-label="Líder"><path d="M6 .6l1.600 3.400 3.700.5-2.700 2.600.7 3.700L6 9l-3.300 1.800.7-3.700L.7 4.500l3.700-.5z"/></svg>';
  const UNA = '<path d="M3 7h20M18 2.500L23 7l-5 4.500"/>', DOS = UNA + '<path d="M8 2.500L3 7l5 4.500"/>';
  const color = (i) => `var(--equipo-${i})`;
  const gb = (mb) => `${(mb / 1024).toFixed(1).replace(/\.0$/, '').replace('.', ',')} GB`;

  /* Lo que usa y lo que le toca (C-0623): `toca` nulo es que ahora no entra al
   * reparto —está parada— o que nadie reparte, y se dice sólo lo que usa. */
  const usaDe = (usa, toca) => toca ? `${gb(usa).slice(0, -3)} de ${gb(toca)}` : gb(usa);

  // ── El modelo ──────────────────────────────────────────────────────────

  /* De lo que da el hub a lo que se dibuja: `S` sesiones, `P` equipos, `or` su
   * orden, `D` conexiones. La RAM va en GB enteros; null es sin repartir. */
  function leer(d) {
    const gigas = (mb) => mb ? Math.round(mb / 1024) : null;
    const S = {}, P = {};
    for (const [id, s] of Object.entries(d.sesiones)) S[id] = { p: s.equipo || '', lider: s.lider, rol: s.rol, ram: gigas(s.ram_mb), nombre: s.nombre, apodo: s.apodo, blando: s.blando, duro: s.duro };
    for (const id of Object.keys(d.abiertas)) S[id] = S[id] || { p: '', lider: false, rol: '', ram: null, nombre: '', apodo: '', blando: null, duro: null };
    for (const e of d.equipos) P[e.id] = { n: e.nombre, ic: e.icono, c: e.color, pr: e.prioridad, ram: gigas(e.ram_mb) };
    const mio = (x) => (x[0] === 'e' ? 'p' : 's') + x.slice(2);
    return { S, P, or: d.equipos.map((e) => e.id), D: d.habla.map(([a, b]) => `${mio(a)}>${mio(b)}`) };
  }

  function escribir() {
    const mb = (g) => g ? g * 1024 : null, suyo = (k) => (k[0] === 'p' ? 'e:' : 's:') + k.slice(1);
    return { version, equipos: M.or.map((id) => { const e = M.P[id]; return { id, nombre: e.n, icono: e.ic, color: e.c, prioridad: e.pr, ram_mb: mb(e.ram) }; }),
      sesiones: Object.fromEntries(Object.entries(M.S).map(([id, s]) => [id, { equipo: s.p || null, lider: s.lider, rol: s.rol, ram_mb: s.p ? mb(s.ram) : null, nombre: (datos.abiertas[id] || {}).tema || s.nombre, apodo: s.apodo, blando: s.blando, duro: s.duro }])),
      habla: M.D.map((d) => d.split('>').map(suyo)) };
  }

  /* Cómo se vería sin él, y el que le puso el dueño, que es el que manda (C-0608). */
  const sinApodo = (id) => (datos.abiertas[id] || {}).sin_apodo || M.S[id].nombre || id.slice(0, 8);
  const nombreDe = (id) => M.S[id].apodo || sinApodo(id);
  function derivar() {
    ses = Object.entries(M.S).map(([id, s]) => { const a = datos.abiertas[id];
      return { id, ...s, n: nombreDe(id), e: a ? a.estado : 'cerrada', sub: a ? a.activos : 0, usa: a ? a.ram_mb : null, toca: s.ram ? s.ram * 1024 : a ? a.toca_mb || null : null, proyecto: a ? a.proyecto : '', abierta: a }; })
      // Una cerrada sin equipo sólo guarda sus límites y su nombre, por si vuelve.
      .filter((s) => s.p || s.abierta);
    // Dos con el mismo nombre se distinguen por su proyecto.
    const veces = {};
    ses.forEach((s) => { veces[s.n] = (veces[s.n] || 0) + 1; });
    ses.forEach((s) => { if (veces[s.n] > 1 && s.proyecto) s.n = `${s.n} (${s.proyecto})`; });
  }

  const S = (k) => k && ses.find((s) => 's' + s.id === k);
  const esEquipo = (k) => k[0] === 'p';
  const equipoDe = (k) => esEquipo(k) ? k.slice(1) : (S(k) || {}).p;
  const col = (k) => M.P[equipoDe(k)] ? color(M.P[equipoDe(k)].c) : 'var(--texto-3)';
  const nom = (k) => esEquipo(k) ? 'todo ' + M.P[k.slice(1)].n : S(k).n;
  const Nom = (k) => nom(k).replace(/^todo/, 'Todo');
  const del = (p) => ses.filter((s) => s.p === p).sort((a, b) => b.lider - a.lider);
  const usada = (p) => del(p).reduce((a, s) => a + (s.ram || 0), 0);
  const suma = (l, q) => l.reduce((a, s) => a + (s[q] || 0), 0);
  const total = () => Math.floor(datos.ram_total_mb / 1024);
  const dada = () => M.or.reduce((a, p) => a + (M.P[p].ram || 0), 0);
  const hay = (a, b) => M.D.includes(a + '>' + b);
  const dentro = (k, s) => k === 's' + s.id || k === 'p' + s.p;
  const jerarquia = (a, b) => !!a.p && a.p === b.p && (a.lider || b.lider);
  function pares() {
    const v = [];
    for (const d of M.D) { const [a, b] = d.split('>'); if (!v.some((x) => x.a === b && x.b === a)) v.push({ a, b, dos: hay(b, a), k: d }); }
    return v;
  }

  // ── Cambiar y guardar ──────────────────────────────────────────────────

  const copia = (x) => JSON.parse(JSON.stringify(x));
  /* Lo que ya no tiene sentido se quita aquí igual que lo quita el hub: si no,
   * se vería una flecha que no existe hasta la próxima lectura. */
  function limpiar() {
    derivar();
    M.D = M.D.filter((d) => { const [a, b] = d.split('>'), A = S(a), B = S(b);
      const vale = (k, x) => esEquipo(k) ? !!M.P[k.slice(1)] : !!(x && x.p);
      if (!vale(a, A) || !vale(b, B)) return false;
      return equipoDe(a) !== equipoDe(b) || (!!A && !!B && !jerarquia(A, B)); });
  }
  function cambia(texto, f) {
    hist.push(copia(M)); if (hist.length > 50) hist.shift();
    f(); limpiar(); st.dijo = texto; st.error = false; pintar(); mandar();
  }
  const avisa = (texto) => { st.dijo = texto; st.error = true; pintar(); };

  /* De uno en uno: cada guardado lleva la versión que dejó el anterior. */
  function mandar() {
    pendientes += 1; cambios += 1;
    guardando = guardando.then(async () => {
      let r;
      try {
        r = await (await fetch('/api/equipos', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(escribir()) })).json();
      } catch (e) { r = { ok: false, error: 'No se pudo hablar con el hub: el cambio no se guardó.' }; }
      pendientes -= 1;
      if (r.ok) { version = r.version; return; }
      hist.length = 0; st.sel = st.une = null; version = '';     // se relee entero, ahora o cuando el hub conteste
      await refrescar(true);
      avisa(r.error);
    });
    return guardando;
  }

  function puedeUnir(a, b) {
    if (a === b || !b || (!esEquipo(b) && !(S(b) || {}).p)) return false;
    const A = !esEquipo(a) && S(a), B = !esEquipo(b) && S(b);
    return A && B ? !jerarquia(A, B) : equipoDe(a) !== equipoDe(b);
  }
  function une(a, b) {
    if (!puedeUnir(a, b)) return avisa('No hace falta: ya se hablan por ser del mismo equipo, o aún no tiene equipo.');
    const v = hay(b, a);
    st.sel = 'l' + (v ? `${b}>${a}` : `${a}>${b}`);
    if (hay(a, b)) { if (v && !pares().some((l) => 'l' + l.k === st.sel)) st.sel = `l${a}>${b}`; return avisa('Esa conexión ya existía.'); }
    return cambia(v ? `${Nom(a)} y ${nom(b)} se hablan en los dos sentidos.` : `${Nom(a)} ya puede hablarle a ${nom(b)}.`, () => M.D.push(`${a}>${b}`));
  }
  function corta(k) {
    const [a, b] = k.split('>');
    cambia('Conexión quitada.', () => { M.D = M.D.filter((d) => d !== `${a}>${b}` && d !== `${b}>${a}`); if (st.sel && st.sel[0] === 'l') st.sel = null; });
  }

  /* Mete una sesión en un equipo; `+` crea uno con ella de líder y '' la saca. */
  function mueve(id, p, prioridad) {
    const s = S('s' + id), P = M.P[s.p];
    if (p === s.p) return pintar();
    if (P && s.lider && del(s.p).length > 1) return avisa(`${s.n} es líder de ${P.n}. Elige antes otro líder.`);
    st.sel = 's' + id;
    const quita = () => { if (P && del(s.p).length === 1) { M.or = M.or.filter((x) => x !== s.p); delete M.P[s.p]; } };
    if (p === '+') {
      const usados = M.or.map((x) => M.P[x].c), libre = [0, 1, 2, 3, 4, 5, 6, 7].find((i) => !usados.includes(i));
      const nuevo = 'e' + Date.now().toString(36);
      st.sel = 'p' + nuevo;
      return cambia(`Equipo nuevo con ${s.n} de líder.`, () => {
        quita();
        M.P[nuevo] = { n: s.n.slice(0, 40), ic: 'rayo', c: libre === undefined ? 0 : libre, pr: prioridad || 2, ram: null };
        M.or.push(nuevo); Object.assign(M.S[id], { p: nuevo, lider: true, ram: null });
      });
    }
    return cambia(p ? `${s.n} ahora es del equipo ${M.P[p].n}.` : `${s.n} quedó sin equipo.`, () => {
      quita(); Object.assign(M.S[id], { p, lider: false, ram: null, rol: p ? s.rol : '' });
    });
  }

  // ── El trazado: cada línea tiene su propio carril ──────────────────────

  /* Coloca los equipos por franjas y busca, probando acomodos al azar (con
   * semilla: el mismo dibujo da el mismo trazado), el que menos cruces y
   * líneas encimadas deja. */
  function plano(W) {
    const chi = W < 700, LX = chi ? 14 : 134, R = chi ? 30 : 44, GG = chi ? 56 : 92;
    const cols = Math.max(1, Math.floor((W - LX - R + GG) / (ANCHO + GG)));
    const x0 = Math.round(LX + ((W - LX - R) - (cols * ANCHO + (cols - 1) * GG)) / 2), pos = {}, fil = [], fr = [];
    for (const n of [3, 2, 1]) {
      const l = M.or.filter((p) => M.P[p].pr === n), f = { n, f: [] };
      fr.push(f);
      for (let i = 0; i < Math.max(1, l.length); i += cols) {
        const g = l.slice(i, i + cols), r = fil.length, c0 = (cols - g.length) / 2;
        f.f.push(r); fil.push({ g, n: 0, h: g.length ? 0 : 60 });
        g.forEach((p, j) => {
          const c = (cols - g.length) % 2 ? j + Math.floor(c0) + (cols % 2 && j >= g.length / 2 ? 1 : 0) : j + c0;
          const m = del(p), ple = plegados.has(p), h = ple ? CAB + 26 : CAB + m.length * (ALTO + AIRE) + 28, x = x0 + c * (ANCHO + GG);
          pos['p' + p] = { r, c, h, x, dy: 22, m };
          fil[r].h = Math.max(fil[r].h, h);
          m.forEach((s, k) => { pos['s' + s.id] = ple ? pos['p' + p] : { r, c, x, dy: CAB + k * (ALTO + AIRE) + ALTO / 2 }; });
        });
      }
    }
    const v = pares().map((l) => ({ ...l, A: pos[l.a], B: pos[l.b] })).filter((l) => l.A && l.B && l.A !== l.B), paso = chi ? 9 : 15;
    let y;
    const arma = () => {
      const gr = {}, mete = (k, l, o) => (gr[k] ??= []).push([l, o]);
      v.forEach((l) => {
        l.ga = l.A.c + l.la; l.gb = l.B.c + l.lb; l.r = l.arr ? l.A.r : l.B.r; l.rec = l.ga === l.gb;
        mete('g' + l.ga, l, 'x'); if (!l.rec) { mete('g' + l.gb, l, 'z'); mete('c' + l.r, l, 'w'); }
        mete('n' + l.a + l.la, l, 'a'); mete('n' + l.b + l.lb, l, 'b');
      });
      for (const k in gr) { gr[k].sort((p, q) => p[0]['k' + p[1]] - q[0]['k' + q[1]]); gr[k].forEach((p, i) => { p[0]['i' + p[1]] = i; p[0]['n' + p[1]] = gr[k].length; }); }
      y = chi ? 122 : 120;
      fr.forEach((f) => {
        f.y = y; if (chi) y += 22;
        f.f.forEach((r) => { const q = fil[r]; q.n = (gr['c' + r] || []).length; q.y0 = y; y += 16 + (q.n ? q.n * paso + 8 : 0); q.y = y; y += q.h + 16; });
        f.h = y - f.y; y += 8;
      });
      for (const q of Object.values(pos)) q.y = fil[q.r].y;
      const gx = (g, i, n) => x0 + g * (ANCHO + GG) - GG / 2 + (i - (n - 1) / 2) * Math.min(paso, (GG - 32) / n), po = (i, n) => (i - (n - 1) / 2) * Math.min(14, 30 / n);
      v.forEach((l) => {
        const { A, B } = l, ya = A.y + A.dy + po(l.ia, l.na), yb = B.y + B.dy + po(l.ib, l.nb), ax = A.x + (l.la ? ANCHO + 6 : -6), bx = B.x + (l.lb ? ANCHO + 6 : -6), g1 = gx(l.ga, l.ix, l.nx);
        if (l.rec) { l.pts = [[ax, ya], [g1, ya], [g1, yb], [bx, yb]]; return; }
        const g2 = gx(l.gb, l.iz, l.nz), yl = fil[l.r].y0 + 14 + l.iw * paso;
        l.pts = [[ax, ya], [g1, ya], [g1, yl], [g2, yl], [g2, yb], [bx, yb]];
      });
    };
    const mide = () => {
      arma();
      let coste = 0, cruces = 0, encima = 0;
      const sg = v.map((l) => {
        const z = [];
        for (let i = 1; i < l.pts.length; i++) {
          const a = l.pts[i - 1], b = l.pts[i];
          coste += (Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1])) * .03;
          z.push([Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])]);
        }
        coste += l.pts.length * 3; return z;
      });
      for (let i = 0; i < sg.length; i++) for (let j = i + 1; j < sg.length; j++) for (const p of sg[i]) for (const q of sg[j]) {
        const hp = p[1] === p[3], hq = q[1] === q[3];
        if (hp !== hq) { if (p[0] <= q[2] && q[0] <= p[2] && p[1] <= q[3] && q[1] <= p[3]) cruces++; continue; }
        const d = hp ? Math.abs(p[1] - q[1]) : Math.abs(p[0] - q[0]), s = hp ? Math.min(p[2], q[2]) - Math.max(p[0], q[0]) : Math.min(p[3], q[3]) - Math.max(p[1], q[1]);
        if (d < 7 && s > -6) encima++;
      }
      return coste + cruces * 60 + encima * 160;
    };
    const firma = JSON.stringify([W, M.D, Object.entries(pos).map(([k, q]) => [k, q.r, q.c, q.dy])]), campos = ['la', 'lb', 'arr', 'kx', 'kz', 'kw', 'ka', 'kb'];
    if (plano.firma === firma) v.forEach((l, i) => Object.assign(l, plano.mejor[i]));
    else {
      let semilla = 7, tope = Infinity;
      const azar = () => (semilla = (semilla * 16807) % 2147483647) / 2147483647;
      for (let z = 0; z < 4; z++) {
        v.forEach((l, i) => { const d = l.B.c - l.A.c;
          Object.assign(l, { la: z % 2 ? +(azar() > .5) : +(d >= 0), lb: z % 2 ? +(azar() > .5) : +(d <= 0), arr: 0 });
          ['kx', 'kz', 'kw', 'ka', 'kb'].forEach((k) => { l[k] = z ? azar() : i / 50; }); });
        let coste = mide();
        for (let n = 0; n < (v.length ? 500 : 0); n++) {
          const l = v[Math.floor(azar() * v.length)], k = campos[Math.floor(azar() * 8)], a = l[k];
          l[k] = k === 'la' || k === 'lb' || k === 'arr' ? 1 - a : azar();
          const x = mide(); if (x <= coste) coste = x; else l[k] = a;
        }
        if (coste < tope) { tope = coste; plano.mejor = v.map((l) => Object.fromEntries(campos.map((k) => [k, l[k]]))); }
      }
      plano.firma = firma; v.forEach((l, i) => Object.assign(l, plano.mejor[i]));
    }
    arma();
    const su = ses.filter((s) => !s.p), sw = 184, sc = Math.max(1, Math.floor((W - LX - R) / (sw + 10))), sy = y + (chi ? 26 : 12);
    su.forEach((s, i) => { pos['s' + s.id] = { x: LX + 6 + (i % sc) * (sw + 10), y: sy + Math.floor(i / sc) * 50, dy: 22, sw }; });
    const sf = { y, h: Math.max(76, (chi ? 14 : 0) + 24 + Math.max(1, Math.ceil(su.length / sc)) * 50) };
    return { pos, fil, fr, v, W, H: y + sf.h + 58, LX, chi, su, sf, sw };
  }

  function curva(pts) {
    const q = pts.filter((p, i) => !i || p[0] !== pts[i - 1][0] || p[1] !== pts[i - 1][1]);
    let d = `M${q[0]}`;
    for (let i = 1; i < q.length; i++) {
      if (i === q.length - 1) { d += `L${q[i]}`; break; }
      const a = q[i - 1], b = q[i], c = q[i + 1];
      const t = (w) => { const e = Math.hypot(w[0] - b[0], w[1] - b[1]) || 1, r = Math.min(9, e / 2); return [b[0] + (w[0] - b[0]) / e * r, b[1] + (w[1] - b[1]) / e * r]; };
      d += `L${t(a)}Q${b} ${t(c)}`;
    }
    return d;
  }
  const punta = (derecha, x, y, c) => { const s = derecha ? 1 : -1; return `<path class="eq-punta" d="M${x - s * 3} ${y}l${s * 9} -5.500v11z" style="fill:${c}"/>`; };

  // ── Piezas ─────────────────────────────────────────────────────────────

  const pt = (e) => `<span class="eq-pt ${e}" title="${ESTADO[e]}" role="img" aria-label="${ESTADO[e]}"></span>`;
  const nivel = (n) => `<span class="eq-niv">${[1, 2, 3].map((i) => `<i class="${i <= n ? 'si' : ''}"></i>`).join('')}</span>`;
  const logo = (k) => `<span class="eq-logo" style="--c:${col(k)}">${svg(ICONOS[(M.P[equipoDe(k)] || { ic: 'rayo' }).ic])}</span>`;
  const cierra = '<button type="button" class="eq-x" data-cierra aria-label="Cerrar">×</button>';
  const paso = (k, texto) => `<div class="eq-paso"><button type="button" data-paso="${k}-" aria-label="Bajar">−</button><output>${texto}</output><button type="button" data-paso="${k}+" aria-label="Subir">+</button></div>`;
  const ajuste = (k, titulo, ayuda, texto) => `<div class="eq-linea-aj"><div>${titulo}<small>${ayuda}</small></div>${paso(k, texto)}</div>`;

  function nodo(s, i, v) {
    const k = 's' + s.id, con = v.filter((l) => dentro(l.a, s) || dentro(l.b, s)).map((l) => [dentro(l.a, s) ? l.b : l.a, l.k]);
    const unos = [...new Map(con.map((c) => [equipoDe(c[0]), c])).values()];
    return `<div class="eq-nodo ${s.lider ? 'lider' : 'sub'}" data-n="${k}" tabindex="0" role="button" style="top:${CAB + i * (ALTO + AIRE)}px">${pt(s.e)}<span class="g"><span><b class="eq-corta" title="${esc(s.n)}">${esc(s.n)}</b>${s.lider ? ESTRELLA : ''}</span>`
      + `<small class="eq-corta">${[s.usa ? `<span title="${s.toca ? 'Memoria que usa y la que le toca' : 'Memoria que usa'}">${usaDe(s.usa, s.toca)}</span>` : '', s.sub ? `${s.sub} sub.` : '', esc(s.rol)].filter(Boolean).join(' · ') || 'Sin papel'}</small></span><span class="der">`
      + (unos.length ? `<span class="eq-con">${unos.slice(0, 3).map(([c, l]) => `<i data-lin="${l}" style="--c:${col(c)}" title="Ver su conexión con ${esc(nom(c))}">${svg(ICONOS[M.P[equipoDe(c)].ic])}</i>`).join('')}</span>` : '')
      + `</span><span class="eq-asa i" data-asa="${k}"></span><span class="eq-asa d" data-asa="${k}"></span></div>`;
  }

  function equipo(p, v) {
    const q = L.pos['p' + p], P = M.P[p], ple = plegados.has(p), usa = suma(q.m, 'usa'), toca = P.ram ? P.ram * 1024 : suma(q.m, 'toca'), tope = Math.max(toca || total() * 1024, usa);
    return `<section class="eq-equipo" data-n="p${p}" style="--c:${color(P.c)};left:${q.x}px;top:${q.y}px;width:${ANCHO}px;height:${q.h}px"><header data-cab="${p}">${logo('p' + p)}<h2 class="eq-corta">${esc(P.n)}</h2>`
      + `<button type="button" class="eq-ib" data-conf="${p}" aria-label="Configurar ${esc(P.n)}" title="Configurar">${svg('<path d="M2 4.500h7M12.500 4.500H14M2 11.500h1.500M7 11.500h7"/><circle cx="10.700" cy="4.500" r="1.700"/><circle cx="5.200" cy="11.500" r="1.700"/>')}</button>`
      + `<button type="button" class="eq-ib" data-ple="${p}" aria-expanded="${!ple}" aria-label="${ple ? 'Abrir' : 'Plegar'} ${esc(P.n)}">${svg(ple ? '<path d="M6 3l5 5-5 5"/>' : '<path d="M3 6l5 5 5-5"/>')}</button></header>`
      + `<div class="eq-ram"><span class="eq-tramo">${q.m.map((s, i) => `<i style="width:${(s.usa || 0) / tope * 100}%;opacity:${Math.max(.3, 1 - i * .22)}"></i>`).join('')}</span>${usaDe(usa, toca)}</div>`
      + (ple ? `<div class="eq-puntos">${q.m.map((s) => pt(s.e)).join('')}<span>${q.m.length} ${q.m.length > 1 ? 'sesiones' : 'sesión'}</span></div>`
        : q.m.map((s, i) => nodo(s, i, v)).join('') + `<button type="button" class="eq-mas" data-mas="${p}" style="top:${CAB + q.m.length * (ALTO + AIRE) - 2}px">+ Agregar sesión</button>`) + '</section>';
  }

  function mesa() {
    const W = lienzo.clientWidth, cx = W / 2;
    L = plano(W);
    let g = '', d = '', o = '';
    const je = `M${cx} 44V56M${cx - 180} 77H28V${L.fr[0].y}M28 ${L.fr[1].y - 8}v8M28 ${L.fr[2].y - 8}v8`;
    L.v.forEach((l, i) => {
      const D = curva(l.pts), ca = col(l.a), cb = col(l.b), p = l.pts, z = p[p.length - 1];
      if (l.dos) d += `<linearGradient id="eqg${i}" gradientUnits="userSpaceOnUse" x1="${p[0][0]}" y1="${p[0][1]}" x2="${z[0] + .1}" y2="${z[1] + .1}"><stop offset=".25" style="stop-color:${ca}"/><stop offset=".75" style="stop-color:${cb}"/></linearGradient>`;
      g += `<g class="eq-linea" data-l="${l.k}"><path class="eq-halo" d="${D}"/><path class="eq-hilo" d="${D}" style="stroke:${l.dos ? `url(#eqg${i})` : ca}"/>${punta(l.lb, z[0], z[1], ca)}${l.dos ? punta(l.la, p[0][0], p[0][1], cb) : ''}`
        + `<path class="eq-toca" d="${D}"><title>${esc(Nom(l.a))} ${l.dos ? 'y' : 'le habla a'} ${esc(nom(l.b))}${l.dos ? ' se hablan' : ''}</title></path></g>`;
    });
    L.fr.forEach((f) => { o += `<div class="eq-franja" data-fr="${f.n}" style="top:${f.y}px;height:${f.h}px"><div>${nivel(f.n)}<b>${PRIORIDAD[f.n][0]}</b><small>${PRIORIDAD[f.n][1]}</small></div>${M.or.some((p) => M.P[p].pr === f.n) ? '' : '<em>Arrastra aquí un equipo o una sesión</em>'}</div>`; });
    o += `<svg width="${W}" height="${L.H}"><defs>${d}</defs><g class="eq-jeras"><path class="eq-jer" d="${je}"/></g>${g}<path class="eq-tirando"/></svg>`;
    const r = datos.reparto;
    o += `<div class="eq-cima" style="left:${cx - 50}px;top:10px;width:100px;height:34px">Tú</div><button type="button" class="eq-cima" data-cima style="left:${cx - 180}px;top:56px;width:360px;height:42px">`
      + svg('<circle cx="8" cy="8" r="2.200"/><path d="M8 1.800v2M8 12.200v2M1.800 8h2M12.200 8h2M3.600 3.600L5 5M11 11l1.400 1.400M12.400 3.600L11 5M5 11l-1.400 1.400"/>') + '<span>Coordinación</span>'
      + `<span class="eq-tramo">${M.or.map((p) => `<i style="--c:${color(M.P[p].c)};width:${suma(del(p), 'usa') / 1024 / total() * 100}%"></i>`).join('')}</span><small>${haceCima()}${usaDe(suma(ses, 'usa'), total() * 1024)}${r && r.hilos_ahora ? ` · ${r.hilos_ahora} hilos` : ''}</small></button>`;
    const v = pares();
    M.or.forEach((p) => { o += equipo(p, v); });
    o += `<div class="eq-franja" data-fr="0" style="top:${L.sf.y}px;height:${L.sf.h}px"><div><b>Sin equipo</b><small>Arrástralas a su lugar</small></div>${L.su.length ? '' : '<em>Todas tienen equipo</em>'}</div>`
      + L.su.map((s) => { const q = L.pos['s' + s.id]; return `<div class="eq-nodo suelta" data-n="s${s.id}" tabindex="0" role="button" style="left:${q.x}px;top:${q.y}px;width:${L.sw}px">${pt(s.e)}<span class="g"><b class="eq-corta" title="${esc(s.n)}">${esc(s.n)}</b><small class="eq-corta">${esc(s.proyecto) || ESTADO[s.e]}</small></span></div>`; }).join('');
    return `<div class="eq-mesa ${st.une ? 'uniendo' : ''}" style="height:${L.H}px">${o}</div>`;
  }

  // ── Lo que se abre junto a lo que tocas ────────────────────────────────

  const filaConexion = (l) => `<div class="eq-fila"><button type="button" data-sel="l${l.k}">${logo(l.a)}<span class="eq-corta">${esc(Nom(l.a))}</span>${svg(l.dos ? DOS : UNA, '0 0 26 14', 'eq-flecha')}${logo(l.b)}<span class="eq-corta">${esc(nom(l.b))}</span></button><button type="button" class="eq-x" data-corta="${l.k}" aria-label="Quitar">×</button></div>`;
  const general = (k) => ({ blando: datos.limites.general[0], duro: datos.limites.general[1] })[k] ?? null;
  const limites = (s) => {
    const chat = datos.limites.chat[s.id];
    return Object.entries(LIMITES).map(([k, [t, ayuda, , , , , u]]) => ajuste(k, t, s[k] !== null ? ayuda : general(k) !== null ? `El de todas: ${general(k)} %` : 'Sin límite', s[k] === null ? '—' : s[k] + u)).join('')
      + (chat ? `<p>En su chat le dijiste ${[['blando', chat[0]], ['duro', chat[1]]].filter((x) => x[1] !== null).map((x) => `${x[0]} ${x[1]} %`).join(' y ')}, y vale ése. Si lo cambias aquí, manda el de aquí.</p>` : '')
      + ((!datos.avisa || datos.semana === null) && (chat || s.blando !== null || s.duro !== null) ? `<p>Aún no se le dice: ${datos.avisa ? 'falta la cifra de tu semana' : 'enciéndelo en Coordinación'}.</p>` : '');
  };
  /* El límite de la semana para todas, y si se les dice (`/api/semana`). */
  function popSemana() {
    const va = datos.semana;
    return `<p class="t">Tu semana de Claude</p><p>${va === null ? 'Sin cifra: nada la está apuntando, así que tus sesiones todavía no se enteran de estos límites. Para tenerla, pídele a Claude: «haz que mi barra de estado guarde en ~/.claude/ultimo-uso.json todo lo que recibe».' : `Va en ${va} %.`} Este límite vale para todas; en cada sesión puedes poner otro.</p>`
      + ['blando', 'duro'].map((k) => ajuste('sem-' + k, LIMITES[k][0], general(k) === null ? 'Sin límite' : LIMITES[k][1], general(k) === null ? '—' : general(k) + ' %')).join('')
      + `<p class="t">Al reiniciarse la semana</p><div class="eq-tres">${[['no', 'Siguen'], ['si', 'Se paran']].map(([k, t]) => `<button type="button" data-paran="${k}" aria-pressed="${!!datos.se_paran === (k === 'si')}">${t}</button>`).join('')}</div>`
      + `<p class="t">¿Se lo digo a tus sesiones?</p><div class="eq-tres">${[['no', 'No'], ['si', 'Sí']].map(([k, t]) => `<button type="button" data-avisa="${k}" aria-pressed="${datos.avisa === (k === 'si')}">${t}</button>`).join('')}</div>`
      + `<p>${datos.avisa && va === null ? 'En cuanto haya cifra, cada una sabrá cuánto lleva y cuánto le queda.' : datos.avisa ? 'Cada una sabe cuánto lleva y cuánto le queda, y se le avisa 5 puntos antes de cada límite, al llegar y si se pasa del duro. Con 100 % no se le frena antes.' : 'Ninguna se entera de estos límites.'}</p>`;
  }

  /* Cuántos subagentes hay, y si se frena al que no cabe en la memoria (`/api/cupo`). */
  function popCupo() {
    const con = ses.filter((s) => s.sub).sort((a, b) => b.sub - a.sub), vale = datos.cupo.vale;
    return '<p class="t">Subagentes</p>'
      + (con.length ? con.map((s) => `<div class="eq-linea-aj"><div>${esc(s.n)}<small>${s.usa === null ? '' : `Usa ${gb(s.usa)}, con lo que abren`}</small></div><b>${s.sub}</b></div>`).join('') : '<p>Ninguno trabajando ahora.</p>')
      + `<p class="t">¿Freno al que no quepa en la memoria?</p><div class="eq-tres">${[['no', 'No'], ['si', 'Sí']].map(([k, x]) => `<button type="button" data-cupo="${k}" aria-pressed="${vale === (k === 'si')}">${x}</button>`).join('')}</div>`
      + `<p>${vale ? 'No hay un número máximo: cada sesión lanza los que necesite. ' + (datos.vigila.modo === 'apagado' ? 'Sólo si a la PC le queda poca memoria, el siguiente no arranca. Con la vigilancia de la RAM en «Nada» no se mira si se pasó de la suya.' : 'Sólo si ya se pasó de su memoria y no sobra, o a la PC le queda poca, el siguiente no arranca y se le dice por qué.') : 'Lanzan los que quieran, aunque no quede memoria.'}</p>`;
  }

  /* Qué pasa si una sesión se pasa de su RAM (`/api/vigilancia`). */
  const VIGILA = { apagado: ['Nada', 'La RAM que repartes no se vigila.'],
    avisar: ['Avisarle', 'El hub reparte la memoria entre las que trabajan, según su prioridad. Al 80 % de su parte se le dice a la sesión, con lo que más ocupa. No se cierra nada.'],
    cerrar: ['Cerrar', 'El hub reparte la memoria entre las que trabajan, según su prioridad, y avisa al 80 %. Si una se pasa y falta para las demás, cierra lo que más ocupe de lo suyo y le dice por qué. Si le fijaste una cantidad, lo cierra al pasarla. Nunca a Claude, ni lo que marcaste «Que se quede», ni lo de un proyecto con «no tocar nunca».'] };
  function popVigila() {
    const v = datos.vigila, porque = { limite: (c) => `iba en ${gb(c.usaba_mb)} de ${gb(c.limite_mb)}`, parte: (c) => `iba en ${gb(c.usaba_mb)}, le tocaban ${gb(c.limite_mb)} y faltaba para las demás`, apuro: () => 'la máquina se quedaba sin memoria' };
    const l = v.cierres.map((c) => `<p>${esc(new Date(c.cuando).toLocaleString('es', { weekday: 'short', hour: 'numeric', minute: '2-digit' }))}. ${c.hecho ? 'Cerró' : 'Pidió cerrar, sin éxito,'} ${esc(c.que)} (${gb(c.mb)})${c.con_ello ? `, y con ello ${esc(c.con_ello)},` : ''} de ${esc(M.S[c.sesion] ? nombreDe(c.sesion) || sinApodo(c.sesion) : 'una sesión cerrada')}: ${porque[c.motivo](c)}.</p>`).join('');
    return `<p class="t">Si una se pasa de su RAM</p><div class="eq-tres">${Object.entries(VIGILA).map(([k, [t]]) => `<button type="button" data-vigila="${k}" aria-pressed="${v.modo === k}">${t}</button>`).join('')}</div>`
      + `<p>${VIGILA[v.modo][1]}</p>${l ? `<p class="t">Lo último que cerró</p>${l}` : ''}`;
  }

  /* La memoria de la PC entera: lo que Linux tiene reservado sin usar no es uso. */
  function popPC() {
    const p = datos.pc;
    if (!p) return '';
    const partes = [['w', 'Windows', p.windows], ['l', 'Linux, de verdad', p.linux], ['r', 'Reservada por Linux, sin usar', p.reservada], ['', 'Libre', p.libre]];
    const cabe = p.cabe === null ? '' : p.cabe >= p.le_dejas ? `Cabe entero lo que le dejas a Claude (${gb(p.le_dejas)}).`
      : `Ahora caben unos ${gb(p.cabe)} para Claude de los ${gb(p.le_dejas)} que le dejas: las partes encogen, y vuelven a crecer cuando Windows suelte.`;
    return `<p class="t">La memoria de tu PC: ${gb(p.total)}</p><span class="eq-tramo eq-pc">${partes.map(([c, , mb]) => `<i class="${c}" style="width:${mb / p.total * 100}%"></i>`).join('')}</span>`
      + `<div class="eq-pcs">${partes.map(([c, n, mb]) => `<span class="${c}">${n}</span><b>${gb(mb)}</b>`).join('')}</div><p>${cabe}</p>`;
  }

  /* «Voy a jugar» (`/api/juego`, 538): lo enciende él y se quita solo. */
  function popJuego() {
    const j = datos.juego, p = j && j.puesto;
    if (!j || !(j.puede || p)) return '';
    const hora = (t) => new Date(t).toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit' });
    const sin = !p && datos.reparto && (datos.reparto.motivo || datos.reparto.puede_hilos === false);
    const va = !p ? `${sin ? 'Claude aparta memoria para tu juego; el procesador no se le puede limitar aquí.' : 'Claude deja parte del procesador y aparta memoria para tu juego.'} No cierra nada, y se quita solo cuando lo cierras.`
      : `${p.hilos ? `Claude no pasa de ${p.hilos} hilos y sus partes de memoria encogen.` : 'Las partes de memoria de Claude encogen; el procesador no se le puede limitar aquí.'} ` + (p.sigue ? `Sigo a ${esc(p.sigue)}: al cerrarlo se quita solo.` : p.cerrado ? 'Ya lo cerraste: se quita solo en unos minutos.' : `Aún no veo un juego: si no abres ninguno, se quita a las ${hora(p.se_quita_a)}.`);
    return `<p class="t">Jugar</p><p>${va}</p><button type="button" class="eq-bt${p ? '' : ' principal'}" data-juego="${p ? 'no' : 'si'}">${p ? 'Ya terminé' : 'Voy a jugar'}</button>`;
  }
  function popCima() {
    const r = datos.reparto, d = st.deja;
    let tope = '';
    if (r && r.motivo) tope = `<p class="t">Lo que le dejas a Claude</p><p>${esc(r.motivo)}</p>`;
    else if (r && (r.disponible || r.puede_crearse)) {
      const max = Math.floor(r.maximo_mb / 1024);
      tope = `<p class="t">Lo que le dejas a Claude</p>${r.ram_no ? `<p>${esc(r.ram_no)}</p>` : ajuste('deja-ram', 'RAM', r.usa_mb === null ? 'Entre todas' : `Ahora usan ${gb(r.usa_mb)}`, d.ram >= max ? 'Sin tope' : `${d.ram} GB`)}`
        + (r.puede_hilos === false ? '<p>En este Linux no se pueden limitar los hilos: el sistema sólo deja la memoria.</p>' : ajuste('deja-hilos', 'Hilos', `De los ${r.maximo_hilos} que ve el hub`, d.hilos >= r.maximo_hilos ? 'Todos' : d.hilos))
        + (d.aviso ? `<p>${esc(d.aviso)}</p>` : '') + (d.tocado ? `<button type="button" class="eq-bt principal" data-deja="${d.aviso ? 'aunque' : 'si'}">${d.aviso ? 'Ponerlo igual' : 'Guardar'}</button>` : '');
    }
    const hoy = datos.cumplir;
    return `<h3><span class="crece">Coordinación</span>${cierra}</h3><p>Es el hub, no una sesión: no gasta tu límite de Claude.</p>`
      + `<p class="t">¿Tus sesiones saben su equipo y con quién hablar?</p><div class="eq-tres">${Object.entries(CUMPLIR).map(([k, [t]]) => `<button type="button" data-cumplir="${k}" aria-pressed="${hoy === k}">${t}</button>`).join('')}</div>`
      + `<p>${hoy === 'a medias' ? 'Algo lo cambió por fuera y quedó a medias. Vuelve a elegir.' : CUMPLIR[hoy][1]}</p>${popJuego()}${popPC()}${popCupo()}${popVigila()}${popSemana()}${tope}`
      + `<p class="t">Repartido entre equipos: ${dada()} de ${total()} GB</p>${dada() > total() ? `<p>Sobran ${dada() - total()} GB: bájasela a algún equipo.</p>` : ''}<div class="eq-lista">${M.or.map((p) => `<div class="eq-fila"><button type="button" data-sel="p${p}">${logo('p' + p)}<span class="eq-corta crece">${esc(M.P[p].n)}</span><small>${M.P[p].ram ? `${M.P[p].ram} GB` : '—'}</small></button></div>`).join('') || '<p>Aún no hay equipos. Arrastra una sesión a una franja.</p>'}</div>`;
  }
  function popRecados() {
    const quien = (id) => { const s = S('s' + id); return s ? esc(s.n) : 'Otra sesión'; };
    return `<h3><span class="crece">Mensajes entre sesiones</span>${cierra}</h3><p>Quién y a quién. El texto no se guarda.</p><div class="eq-lista">${datos.recados.map((r) => `<p><b>${quien(r.de)}</b> a <b>${quien(r.a)}</b>${r.motivo ? `: ${r.paso ? 'pasó, pero no estaba permitido' : 'no pasó'}, ${esc(r.motivo)}` : ''}</p>`).join('')}</div>`;
  }
  function popAgregar(p) {
    const l = ses.filter((s) => !s.p);
    return `<h3>${logo('p' + p)}<span class="crece eq-corta">Agregar a ${esc(M.P[p].n)}</span>${cierra}</h3><p class="t">Una que ya tienes abierta</p><div class="eq-lista">${l.map((s) => `<div class="eq-fila"><button type="button" data-mete="${s.id}">${pt(s.e)}<span class="eq-corta">${esc(s.n)}</span></button></div>`).join('') || '<p>No queda ninguna sin equipo. Abre otra en Trabajo y aparecerá aquí.</p>'}</div>`;
  }
  function popLinea(k) {
    const [a, b] = k.split('>'), dos = hay(b, a), q = (x) => `<div>${logo(x)}<span>${esc(Nom(x))}</span></div>`;
    return `<h3><span class="crece">¿Quién puede empezar?</span>${cierra}</h3><div class="eq-pares">${q(a)}${svg(dos ? DOS : UNA, '0 0 26 14')}${q(b)}</div><div class="eq-tres"><button type="button" data-dir="uno" aria-pressed="${!dos}">Sólo ${esc(nom(a))}</button><button type="button" data-dir="dos" aria-pressed="${dos}">Las dos</button></div>`
      + `<p>${dos ? 'Cualquiera puede empezar.' : `${esc(Nom(b))} puede contestar, pero no empezar.`}</p><button type="button" class="eq-bt" data-corta="${a}>${b}">Quitar conexión</button>`;
  }
  function popEquipo(p) {
    const P = M.P[p], c = color(P.c), queda = (P.ram || 0) - usada(p);
    return `<h3>${logo('p' + p)}<input data-nombre value="${esc(P.n)}" maxlength="40" aria-label="Nombre del equipo">${cierra}</h3><p class="t">Prioridad</p><div class="eq-tres">${[3, 2, 1].map((n) => `<button type="button" data-pri="${n}" aria-pressed="${P.pr === n}">${nivel(n)}${PRIORIDAD[n][0]}</button>`).join('')}</div>`
      + ajuste('eq', 'RAM del equipo', !P.ram ? 'La reparte el hub, según lo que trabajan' : queda ? `Quedan ${queda} GB sin repartir` : 'Toda repartida', P.ram ? `${P.ram} GB` : '—')
      + `<p class="t">Líder</p><div class="eq-tres lista eq-lista" style="--c:${c}">${del(p).map((s) => `<button type="button" data-lider="${s.id}" aria-pressed="${s.lider}">${pt(s.e)}<span class="eq-corta">${esc(s.n)}</span>${s.lider ? ESTRELLA : ''}</button>`).join('')}</div>`
      + `<p class="t">Color e icono</p><div class="eq-colores">${[0, 1, 2, 3, 4, 5, 6, 7].map((i) => `<button type="button" data-color="${i}" style="--c:${color(i)}" aria-pressed="${P.c === i}" aria-label="Color ${i + 1}"></button>`).join('')}</div>`
      + `<div class="eq-iconos" style="--c:${c}">${Object.keys(ICONOS).map((i) => `<button type="button" data-icono="${i}" aria-pressed="${P.ic === i}" aria-label="Icono ${i}">${svg(ICONOS[i])}</button>`).join('')}</div>`
      + `<button type="button" class="eq-bt" data-une="p${p}">Conectar todo el equipo con…</button>`;
  }
  function popSesion(k) {
    const s = S(k), abre = s.abierta ? `<a href="/trabajo?session=${encodeURIComponent(s.abierta.tmux)}&ventana=${s.abierta.ventana_idx}">Abrir su ventana</a>` : 'Vuelve a su sitio al reabrirla con --resume.',
      titulo = `<input data-apodo value="${esc(nombreDe(s.id))}" placeholder="${esc(sinApodo(s.id))}" maxlength="60" aria-label="Nombre de la sesión" title="Vacío, vuelve al que tenía">`;
    if (!s.p) {
      return `<h3>${pt(s.e)}${titulo}${cierra}</h3><p>${ESTADO[s.e]}. ${abre}</p><p class="t">Ponerla en</p><div class="eq-lista">${M.or.map((p) => `<div class="eq-fila"><button type="button" data-equipo="${p}">${logo('p' + p)}<span class="eq-corta">${esc(M.P[p].n)}</span></button></div>`).join('')}</div>`
        + `<button type="button" class="eq-bt" data-equipo="+">Equipo nuevo, con ella de líder</button><p class="t">Límites</p>${limites(s)}`;
    }
    const P = M.P[s.p], l = pares().filter((x) => dentro(x.a, s) || dentro(x.b, s)), jefa = del(s.p)[0], roles = [...ROLES, ...(s.rol && !ROLES.includes(s.rol) ? [s.rol] : [])];
    const veda = datos.vedadas.includes(s.id) ? '<p>Es de un proyecto con «no tocar nunca»: no habla con nadie.</p>' : '';
    return `<h3>${logo(k)}${titulo}${cierra}</h3>${veda}<p>${ESTADO[s.e]}. ${s.lider ? `Es líder de ${esc(P.n)}.` : `Su líder es ${esc(jefa.n)}.`} ${abre}</p>`
      + `<p class="t">Papel</p><div class="eq-roles" style="--c:${color(P.c)}">${roles.map((x) => `<button type="button" data-rol="${esc(x)}" aria-pressed="${x === s.rol}">${esc(x)}</button>`).join('')}</div><input data-otro maxlength="30" placeholder="Otro papel" aria-label="Otro papel">`
      + ajuste('se', 'RAM', s.usa === null ? 'De la de su equipo' : `Ahora usa ${gb(s.usa)}${s.toca && !s.ram ? ` y le tocan ${gb(s.toca)}` : ''}`, s.ram ? `${s.ram} GB` : '—')
      + (s.sub ? `<p>${s.sub === 1 ? 'Un subagente trabajando' : `${s.sub} subagentes trabajando`}. Lo que abren cuenta en su RAM.</p>` : '') + limites(s)
      + (l.length ? `<p class="t">Habla directo con</p>${l.map(filaConexion).join('')}` : '')
      + `<p class="t">Con los demás</p><p>${s.lider ? 'Con los de su equipo, siempre. Con nadie más hasta que lo conectes.' : `Sólo con su líder, ${esc(jefa.n)}.`}</p><button type="button" class="eq-bt principal" data-une="${k}">Conectar con…</button>`
      + (s.lider ? '' : `<button type="button" class="eq-bt" data-lider="${s.id}">Hacer líder de ${esc(P.n)}</button><button type="button" class="eq-bt" data-equipo="">Sacar del equipo</button>`);
  }
  function pop() {
    const k = st.sel;
    if (!k) return '';
    const cuerpo = k === 'h' ? popCima() : k === 'r' ? popRecados() : k[0] === 'a' ? popAgregar(k.slice(1)) : k[0] === 'l' ? popLinea(k.slice(1)) : k[0] === 'p' ? popEquipo(k.slice(1)) : popSesion(k);
    return `<div class="eq-pop" role="dialog" aria-label="Configurar">${cuerpo}</div>`;
  }
  function coloca() {
    const e = $('.eq-pop'), k = st.sel;
    if (!e || L.chi) return;
    let x, y, w = 0;
    if (k === 'h') { x = L.W / 2 - 140; y = 56; w = 280; }
    else if (k === 'r') { x = 0; y = lienzo.scrollTop + 8; }
    else if (k[0] === 'l') {
      const l = L.v.find((q) => q.k === k.slice(1));
      if (!l) { e.style.left = e.style.top = '140px'; return; }
      const p = l.pts;
      [x, y] = p.length > 4 ? [(p[2][0] + p[3][0]) / 2 - 154, p[2][1]] : [p[1][0], (p[1][1] + p[2][1]) / 2]; y += 6;
    } else { const q = k[0] === 'a' ? L.pos['p' + k.slice(1)] : L.pos[k] || L.pos['p' + equipoDe(k)]; x = q.x; w = q.sw || ANCHO; y = esEquipo(k) ? q.y : k[0] === 'a' ? q.y + 60 : q.y + q.dy - 22; }
    let i = x + w + 20;
    if (i + 300 > L.W) i = x - 312;
    e.style.left = `${Math.max(8, Math.min(L.W - 300, i))}px`;
    e.style.maxHeight = `${lienzo.clientHeight - 16}px`; e.style.overflow = 'auto';
    e.style.top = `${Math.max(lienzo.scrollTop + 8, Math.min(y, lienzo.scrollTop + lienzo.clientHeight - e.offsetHeight - 8))}px`;
  }

  /* Enciende a alguien y a su red, y apaga lo demás. */
  function ilumina(k) {
    const b = st.busca.trim().toLowerCase(), E = new Set();
    let N = null;
    if (k === 'h' || k === 'r' || (k && k[0] === 'a')) k = null;
    if (k) {
      N = new Set();
      const mete = (q) => { N.add(q); if (esEquipo(q)) ses.filter((s) => s.p === q.slice(1)).forEach((s) => N.add('s' + s.id)); };
      if (k[0] === 'l') { E.add(k.slice(1)); k.slice(1).split('>').forEach(mete); }
      else {
        const yo = esEquipo(k) ? ses.filter((s) => s.p === k.slice(1)) : [S(k)].filter(Boolean);
        mete(k);
        pares().forEach((l) => { if (l.a === k || l.b === k || yo.some((s) => dentro(l.a, s) || dentro(l.b, s))) { E.add(l.k); mete(l.a); mete(l.b); } });
        yo.forEach((a) => ses.forEach((s) => { if (s !== a && jerarquia(a, s)) N.add('s' + s.id); }));
      }
    } else if (b) N = new Set(ses.filter((s) => `${s.n} ${sinApodo(s.id)} ${(M.P[s.p] || {}).n || ''} ${s.rol} ${s.proyecto}`.toLowerCase().includes(b)).map((s) => 's' + s.id));
    $$('.eq-nodo').forEach((n) => n.classList.toggle('tenue', !!N && !N.has(n.dataset.n)));
    $$('.eq-equipo').forEach((n) => n.classList.toggle('tenue', !!N && !ses.some((s) => s.p === n.dataset.n.slice(1) && N.has('s' + s.id))));
    $$('.eq-linea').forEach((n) => { n.classList.toggle('tenue', !!N && !E.has(n.dataset.l)); n.classList.toggle('on', E.has(n.dataset.l)); });
    const j = $('.eq-jeras'); if (j) j.classList.toggle('tenue', !!N);
    $$('[data-n]').forEach((n) => n.classList.toggle('on', n.dataset.n === (st.une || st.sel)));
  }

  function pintar() {
    if (!M || soltando) return;
    // Lo que se tocaba pudo irse: se cerró, o lo quitaron desde otro sitio.
    const k = st.sel;
    if (k && (k[0] === 's' && !S(k) || k[0] === 'p' && !M.P[k.slice(1)] || k[0] === 'a' && !M.P[k.slice(1)] || k[0] === 'l' && !M.D.includes(k.slice(1)))) st.sel = null;
    if (st.une && (esEquipo(st.une) ? !M.P[st.une.slice(1)] : !S(st.une))) st.une = null;
    const html = mesa() + (st.sel && !st.une ? pop() : '');
    if (html !== pintado) {
      const arriba = lienzo.scrollTop, dentroPop = $('.eq-pop'), bajado = dentroPop ? dentroPop.scrollTop : 0;
      lienzo.innerHTML = html; pintado = html; lienzo.scrollTop = arriba;
      coloca();
      const n = $('.eq-pop'); if (n && dentroPop) n.scrollTop = bajado;
    }
    ilumina(st.une || st.sel);
    const texto = st.une ? `Toca con quién puede hablar ${nom(st.une)}.` : st.dijo;
    dice.hidden = !texto;
    dice.innerHTML = `<span>${esc(texto)}</span>${st.une ? '<button type="button" data-no>Cancelar</button>' : texto && !st.error && hist.length ? '<button type="button" data-deshacer>Deshacer</button>' : ''}`;
    const todos = M.or.length && M.or.every((p) => plegados.has(p)), bp = $('[data-plegar]'), br = $('[data-recados]');
    bp.hidden = !M.or.length; bp.textContent = todos ? 'Abrir todos' : 'Plegar todos';
    br.hidden = !datos.recados.length; br.textContent = 'Mensajes';
  }

  // ── Tocar ──────────────────────────────────────────────────────────────

  const recordar = () => { try { localStorage.setItem(CLAVE_PLEGADOS, JSON.stringify([...plegados].filter((p) => M.P[p]))); } catch (e) { /* no se recuerda */ } };
  const fin = () => { st.sel = st.une = null; st.dijo = ''; pintar(); };
  const elige = (k) => { st.sel = k; st.dijo = ''; st.une = null;
    if (k === 'h' && datos.reparto) { const r = datos.reparto; st.deja = { ram: Math.floor((r.ram_mb || r.maximo_mb) / 1024), hilos: r.hilos || r.maximo_hilos, aviso: '', tocado: false }; }
    pintar(); };

  function darPaso(cual, va) {
    const k = st.sel;
    if (cual.startsWith('sem-')) {
      const que = cual.slice(4), [, , inicio, de, min, max] = LIMITES[que], hoy = general(que), v = hoy === null ? inicio : hoy + va * de;
      const g = { blando: general('blando'), duro: general('duro') };
      g[que] = v < min ? null : Math.min(max, v);
      if (g[que] === hoy) return undefined;
      if (g.blando !== null && g.duro !== null && g.blando > g.duro) g[que === 'blando' ? 'duro' : 'blando'] = g[que];
      datos.limites.general = [g.blando, g.duro]; pintar();
      return mandarSemana(g, `Para todas: ${LIMITES[que][0].toLowerCase()}, ${g[que] === null ? 'sin límite' : g[que] + ' %'}.`);
    }
    if (cual.startsWith('deja-')) {
      const r = datos.reparto, d = st.deja, que = cual.slice(5);
      if (que === 'ram') d.ram = Math.min(Math.floor(r.maximo_mb / 1024), Math.max(Math.ceil(r.minimo_mb / 1024), d.ram + va));
      else d.hilos = Math.min(r.maximo_hilos, Math.max(1, d.hilos + va));
      d.tocado = true; d.aviso = ''; return pintar();
    }
    if (cual === 'eq') {
      const p = k.slice(1), P = M.P[p], v = (P.ram || 0) + va;
      if (v < 0) return undefined;
      if (v < usada(p)) return avisa('Sus sesiones ya tienen esa RAM: bájales primero.');
      if (va > 0 && dada() + va > total()) return avisa('Ya no queda RAM: bájale a otro equipo.');
      return cambia(`${P.n}: ${v ? `${v} GB` : 'sin RAM repartida'}.`, () => { P.ram = v || null; });
    }
    const s = S(k);
    if (cual === 'se') {
      const P = M.P[s.p], v = (s.ram || 0) + va;
      if (v < 0) return undefined;
      if (usada(s.p) + va > (P.ram || 0)) return avisa(`${P.n} no tiene más RAM: súbesela al equipo.`);
      return cambia(`${s.n}: ${v ? `${v} GB` : 'sin RAM repartida'}.`, () => { M.S[s.id].ram = v || null; });
    }
    const [titulo, , inicio, de, min, max, u] = LIMITES[cual], hoy = s[cual], v = hoy === null ? inicio : hoy + va * de;
    // Bajar del mínimo lo quita: así se vuelve a «sin límite», o al de todas.
    const nuevo = v < min ? null : Math.min(max, v);
    if (nuevo === hoy) return undefined;
    return cambia(`${s.n}: ${titulo.toLowerCase()}, ${nuevo === null ? 'sin límite' : nuevo + u}.`, () => {
      const x = M.S[s.id]; x[cual] = nuevo;
      if (x.blando !== null && x.duro !== null && x.blando > x.duro) x[cual === 'blando' ? 'duro' : 'blando'] = nuevo;
    });
  }

  /* De uno en uno, en la misma cola que el organigrama: dos toques seguidos no se cruzan. */
  const mandarSemana = (que, texto) => mandarLimite('/api/semana', que, texto);
  function mandarLimite(ruta, que, texto) {
    pendientes += 1; cambios += 1;
    guardando = guardando.then(async () => {
      let x;
      try {
        x = await (await fetch(ruta, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(que) })).json();
      } catch (e) { x = { ok: false, error: 'No se pudo hablar con el hub.' }; }
      pendientes -= 1;
      if (!x.ok) {
        // Sólo lo suyo: releer entero pisaría un cambio del organigrama que espera en la cola.
        try { const d = await (await fetch('/api/equipos')).json(); datos.limites = d.limites; datos.avisa = d.avisa; datos.cupo = d.cupo; datos.vigila = d.vigila; datos.pc = d.pc; datos.juego = d.juego; } catch (e) { /* lo trae el próximo sondeo */ }
        return avisa(x.error);
      }
      if ('si' in que) { try { const d = await (await fetch('/api/equipos')).json(); datos.juego = d.juego; datos.reparto = d.reparto; datos.pc = d.pc; } catch (e) { /* lo trae el próximo sondeo */ } }
      if ('modo' in que) datos.vigila.modo = que.modo;
      if ('avisa' in que) { if (ruta === '/api/cupo') datos.cupo.vale = que.avisa; else datos.avisa = que.avisa; }
      hist.length = 0; st.dijo = x.nota || texto; st.error = false;
      return pintar();
    });
    return guardando;
  }

  async function guardarDeja(aunque) {
    const r = datos.reparto, d = st.deja;
    let x;
    try {
      x = await (await fetch('/api/agentes/reparto', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ram_mb: d.ram >= Math.floor(r.maximo_mb / 1024) ? null : d.ram * 1024, hilos: d.hilos >= r.maximo_hilos ? null : d.hilos, aunque }) })).json();
    } catch (e) { x = { ok: false, error: 'No se pudo hablar con el hub.' }; }
    if (x.confirma) { d.aviso = x.error; return pintar(); }
    if (!x.ok) return avisa(x.error);
    await guardando;        // un cambio en la cola no se pierde al releer
    st.sel = null; await refrescar(true);
    hist.length = 0; st.dijo = x.nota || 'Guardado: ya vale para todas.'; st.error = false;
    return pintar();
  }

  async function cumplir(modo) {
    if (modo === datos.cumplir) return undefined;
    if (modo === 'aplica' && !await window.HubUI.confirmar({ titulo: 'Aplicar el organigrama', aceptar: 'Aplicar',
      mensaje: 'Vale desde ya, también en las sesiones abiertas: sólo se escriben las del mismo equipo con su líder y las que conectaste. Los mensajes que esperaban tu permiso entran, y también los de tus sesiones en otras máquinas si usas Remote Control.' })) return undefined;
    let x;
    try {
      x = await (await fetch('/api/equipos/cumplir', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ modo }) })).json();
    } catch (e) { x = { ok: false, error: 'No se pudo hablar con el hub.' }; }
    if (!x.ok) return avisa(x.error);
    await guardando;
    await refrescar(true); hist.length = 0;
    st.dijo = { no: 'Apagado: tus sesiones ya no lo miran.', observa: 'Encendido: cada sesión lo sabe en su próximo mensaje.', aplica: 'Aplicado en todas tus sesiones.' }[modo]; st.error = false;
    return pintar();
  }

  let tira = null, salta = false;
  caja.addEventListener('click', (e) => {
    if (salta) { salta = false; return; }
    if (!M) return;
    const q = (x) => e.target.closest(x);
    let b;
    if (q('[data-plegar]')) { const todos = M.or.every((p) => plegados.has(p)); plegados = new Set(todos ? [] : M.or); recordar(); st.sel = null; pintar(); return; }
    if (q('[data-recados]')) { elige(st.sel === 'r' ? null : 'r'); return; }
    if (q('.eq-util')) return;
    if (q('[data-deshacer]')) { if (hist.length) { M = hist.pop(); derivar(); st.dijo = ''; pintar(); mandar(); } return; }
    if (q('[data-no]') || q('[data-cierra]')) { fin(); return; }
    if (q('.eq-dice')) return;
    if (q('[data-cima]')) { elige(st.sel === 'h' ? null : 'h'); return; }
    if ((b = q('[data-mas]'))) { elige('a' + b.dataset.mas); return; }
    if (q('.eq-pop')) {
      const k = st.sel, s = k[0] === 's' && S(k), P = k[0] === 'p' && M.P[k.slice(1)];
      if ((b = q('[data-mete]'))) mueve(b.dataset.mete, k.slice(1));
      else if ((b = q('[data-equipo]'))) mueve(s.id, b.dataset.equipo, 2);
      else if ((b = q('[data-rol]'))) cambia(`${s.n}: ${b.dataset.rol.toLowerCase()}.`, () => { M.S[s.id].rol = b.dataset.rol; });
      else if ((b = q('[data-paso]'))) darPaso(b.dataset.paso.slice(0, -1), b.dataset.paso.endsWith('+') ? 1 : -1);
      else if ((b = q('[data-deja]'))) guardarDeja(b.dataset.deja === 'aunque');
      else if ((b = q('[data-cumplir]'))) cumplir(b.dataset.cumplir);
      else if ((b = q('[data-paran]'))) { const si = b.dataset.paran === 'si'; if (si !== !!datos.se_paran) mandarSemana({ parar: si }, si ? 'Listo: al reiniciarse la semana guardan y se paran.' : 'Listo: al reiniciarse la semana siguen.'); }
      else if ((b = q('[data-avisa]'))) { const si = b.dataset.avisa === 'si'; if (si !== datos.avisa) mandarSemana({ avisa: si }, si ? 'Encendido: cada sesión lo sabe en su próximo mensaje.' : 'Apagado: ya no se les dice.'); }
      else if ((b = q('[data-juego]'))) { const si = b.dataset.juego === 'si'; mandarLimite('/api/juego', { si }, si ? 'Listo: Claude deja sitio para tu juego.' : 'Listo: Claude vuelve a tener lo suyo.'); }
      else if ((b = q('[data-cupo]'))) { const si = b.dataset.cupo === 'si'; if (si !== datos.cupo.vale) mandarLimite('/api/cupo', { avisa: si }, si ? 'Encendido: vale desde ya.' : 'Apagado: lanzan aunque no quede memoria.'); }
      else if ((b = q('[data-vigila]'))) { if (b.dataset.vigila !== datos.vigila.modo) mandarLimite('/api/vigilancia', { modo: b.dataset.vigila }, `Si una se pasa de su RAM: ${VIGILA[b.dataset.vigila][0].toLowerCase()}.`); }
      else if ((b = q('[data-corta]'))) corta(b.dataset.corta);
      else if ((b = q('[data-sel]'))) elige(b.dataset.sel);
      else if ((b = q('[data-dir]'))) {
        const [x, y] = k.slice(1).split('>'), dos = b.dataset.dir === 'dos';
        if (dos !== hay(y, x)) cambia(dos ? `${Nom(x)} y ${nom(y)} se hablan en los dos sentidos.` : `Ahora sólo empieza ${nom(x)}.`, () => { if (dos) M.D.push(`${y}>${x}`); else M.D = M.D.filter((d) => d !== `${y}>${x}`); });
      } else if ((b = q('[data-pri]'))) cambia(`${P.n}: ${PRIORIDAD[b.dataset.pri][0].toLowerCase()}.`, () => { P.pr = Number(b.dataset.pri); });
      else if ((b = q('[data-lider]'))) {
        const n = S('s' + b.dataset.lider);
        if (!n.lider) cambia(`${n.n} ahora es líder de ${M.P[n.p].n}.`, () => { del(n.p).forEach((x) => { M.S[x.id].lider = x.id === n.id; }); });
      } else if ((b = q('[data-color]'))) cambia('Color cambiado.', () => { P.c = Number(b.dataset.color); });
      else if ((b = q('[data-icono]'))) cambia('Icono cambiado.', () => { P.ic = b.dataset.icono; });
      else if ((b = q('[data-une]'))) { st.une = b.dataset.une; st.dijo = ''; pintar(); }
      return;
    }
    if ((b = q('[data-ple]'))) { const p = b.dataset.ple; if (plegados.has(p)) plegados.delete(p); else plegados.add(p); recordar(); st.sel = null; st.dijo = ''; pintar(); return; }
    const donde = q('[data-n]'), n = donde && donde.dataset.n;
    if (st.une) { if (n) { const a = st.une; st.une = null; une(a, n); } return; }
    if ((b = q('[data-l]'))) elige('l' + b.dataset.l);
    else if ((b = q('[data-lin]'))) elige('l' + b.dataset.lin);
    else if ((b = q('[data-conf]'))) elige('p' + b.dataset.conf);
    else elige(n && st.sel !== n ? n : null);
  });
  /* Pulsar un botón con un nombre a medio escribir lo guarda al bajar el dedo, y
   * repintar ahí se llevaría el botón antes del clic: se espera a que suelte. */
  caja.addEventListener('pointerdown', (e) => {
    const a = document.activeElement;
    if (a && a.tagName === 'INPUT' && a !== e.target && a.closest('.eq-pop')) soltando = true;
  }, true);
  ['pointerup', 'pointercancel'].forEach((q) => window.addEventListener(q, () => { if (soltando) setTimeout(() => { soltando = false; pintar(); }, 50); }));
  caja.addEventListener('change', (e) => {
    const v = e.target.value.trim();
    if (e.target.dataset.apodo !== undefined) {
      const s = S(st.sel);
      if (!s) return undefined;       // Escape a medio escribir: ya no hay a quién
      const { id } = s, nuevo = v === sinApodo(id) ? '' : v;
      if (nuevo === M.S[id].apodo) { pintado = ''; return pintar(); }
      return cambia(nuevo ? `Ahora se llama ${nuevo}.` : `Vuelve a llamarse ${sinApodo(id)}.`, () => { M.S[id].apodo = nuevo; });
    }
    if (!v) return undefined;
    if (e.target.dataset.nombre !== undefined) { const p = st.sel.slice(1); cambia('Nombre cambiado.', () => { M.P[p].n = v; }); }
    if (e.target.dataset.otro !== undefined) { const s = S(st.sel); cambia(`${s.n}: ${v}.`, () => { M.S[s.id].rol = v; }); }
    return undefined;
  });
  caja.addEventListener('input', (e) => { if (e.target.dataset.busca !== undefined && M) { st.busca = e.target.value; st.sel = null; pintar(); } });
  // Pasar por encima ilumina sin tocar nada.
  caja.addEventListener('mouseover', (e) => {
    if (!M || tira || st.sel || st.une || st.busca) return;
    const u = e.target.closest('[data-lin]'), l = e.target.closest('[data-l]'), n = e.target.closest('.eq-nodo');
    ilumina(u ? 'l' + u.dataset.lin : l ? 'l' + l.dataset.l : n ? n.dataset.n : null);
  });

  // ── Arrastrar: del puntito, una conexión; del encabezado, la prioridad; una sesión, su equipo ──

  const rel = (e) => { const r = $('.eq-mesa').getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  const bajo = (e, sel) => document.elementsFromPoint(e.clientX, e.clientY).map((x) => x.closest && x.closest(sel)).find((x) => x && !x.classList.contains('copia') && !x.classList.contains('vuela'));
  function franja(e) {
    const y = rel(e)[1];
    if (tira && tira.s && y >= L.sf.y - 4) return { n: 0 };
    return L.fr.reduce((a, f) => y >= f.y - 4 ? f : a, L.fr[0]);
  }
  const sinMarcas = () => $$('.cae').forEach((n) => n.classList.remove('cae'));
  const empieza = () => { tira.m = true; const p = $('.eq-pop'); if (p) p.remove(); pintado = ''; ilumina(null); };

  caja.addEventListener('pointerdown', (e) => {
    if (e.button || st.une || !M) return;
    const a = e.target.closest('[data-asa]'), c = e.target.closest('[data-cab]'), n = e.target.closest('.eq-nodo');
    if (a) {
      e.preventDefault();
      const r = a.getBoundingClientRect(), [x, y] = rel({ clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 });
      tira = { a: a.dataset.asa, x, y };
    } else if (e.pointerType !== 'mouse' || e.target.closest('button')) return;
    else if (c) tira = { p: c.dataset.cab, x: e.clientX, y: e.clientY, el: c.parentNode };
    else if (n) tira = { s: n.dataset.n.slice(1), x: e.clientX, y: e.clientY, el: n };
  });
  window.addEventListener('pointermove', (e) => {
    if (!tira) return;
    if (tira.a) {
      if (!tira.m) { empieza(); $$('.eq-nodo').forEach((n) => n.classList.toggle('tenue', n.dataset.n !== tira.a && !puedeUnir(tira.a, n.dataset.n))); }
      const [x, y] = rel(e), d = Math.max(30, Math.abs(x - tira.x) / 2) * (x < tira.x ? -1 : 1), t = $('.eq-tirando');
      t.setAttribute('d', `M${tira.x} ${tira.y}C${tira.x + d} ${tira.y} ${x - d} ${y} ${x} ${y}`); t.style.stroke = col(tira.a);
      sinMarcas(); const n = bajo(e, '[data-n]'); if (n && puedeUnir(tira.a, n.dataset.n)) n.classList.add('cae');
      return;
    }
    const dx = e.clientX - tira.x, dy = e.clientY - tira.y;
    if (!tira.m && Math.hypot(dx, dy) < 6) return;
    if (!tira.m) {
      empieza(); $('.eq-mesa').classList.add('volando');
      if (tira.s) {
        const r = tira.el.getBoundingClientRect(), m = $('.eq-mesa').getBoundingClientRect(), g = tira.el.cloneNode(true);
        g.classList.add('copia'); g.classList.remove('sub');
        g.style.cssText = `--c:${col('s' + tira.s)};left:${r.left - m.left}px;top:${r.top - m.top}px;right:auto;width:${r.width}px`;
        g.querySelectorAll('.eq-asa').forEach((a) => a.remove());
        tira.el.style.opacity = .3; tira.g = g; $('.eq-mesa').append(g);
        dice.hidden = false; dice.innerHTML = '<span>Suéltala en un equipo, o en un hueco para crear otro.</span>';
      } else tira.el.classList.add('vuela');
    }
    (tira.g || tira.el).style.transform = `translate(${dx}px,${dy}px)`;
    sinMarcas();
    const p = tira.s && bajo(e, '.eq-equipo'), f = $(`.eq-franja[data-fr="${franja(e).n}"]`);
    if (p || f) (p || f).classList.add('cae');
  });
  window.addEventListener('pointerup', (e) => {
    if (!tira) return;
    const t = tira;
    if (!t.m && !t.a) { tira = null; return; }
    salta = true; setTimeout(() => { salta = false; }, 0);
    if (t.a) {
      tira = null;
      const d = t.m && bajo(e, '[data-n]'), n = d && d.dataset.n;
      if (!t.m || n === t.a) { st.une = t.a; st.sel = null; st.dijo = ''; pintar(); return; }
      if (!n) { st.sel = null; pintar(); return; }
      une(t.a, n); return;
    }
    const f = franja(e);
    if (t.s) { const p = bajo(e, '.eq-equipo'); tira = null; mueve(t.s, p ? p.dataset.n.slice(1) : f.n ? '+' : '', f.n); return; }
    tira = null;
    const [x, y] = rel(e), r = f.f.find((i) => y < L.fil[i].y + L.fil[i].h + 14) ?? f.f[f.f.length - 1], otros = L.fil[r].g.filter((p) => p !== t.p);
    const sig = otros.find((p) => L.pos['p' + p].x + ANCHO / 2 > x), ult = otros[otros.length - 1], antes = M.P[t.p].pr;
    st.sel = null;
    cambia(antes === f.n ? `${M.P[t.p].n} cambió de lugar.` : `${M.P[t.p].n}: ${PRIORIDAD[f.n][0].toLowerCase()}.`, () => {
      M.P[t.p].pr = f.n; M.or = M.or.filter((p) => p !== t.p);
      M.or.splice(sig ? M.or.indexOf(sig) : ult ? M.or.indexOf(ult) + 1 : M.or.length, 0, t.p);
    });
  });
  window.addEventListener('pointercancel', () => { if (tira) { tira = null; pintado = ''; pintar(); } });
  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && M && (tira || st.sel || st.une)) { tira = null; pintado = ''; fin(); }
    if ((e.key === 'Enter' || e.key === ' ') && e.target.matches && e.target.matches('.eq-nodo')) { e.preventDefault(); e.target.click(); }
  });
  window.addEventListener('resize', pintar);

  // ── Leer ───────────────────────────────────────────────────────────────

  let pidiendo = false;
  /* Cada pocos segundos sólo se refresca cómo está cada sesión. La estructura se
   * vuelve a leer si cambió fuera (o con `todo`), nunca encima de un cambio a
   * medio guardar ni con algo a medio escribir o arrastrar. */
  async function refrescar(todo) {
    if (todo !== true && (pidiendo || tira || pendientes || (document.activeElement && document.activeElement.tagName === 'INPUT' && caja.contains(document.activeElement)))) return;
    pidiendo = true;
    const desde = cambios;
    let d;
    try {
      const r = await fetch('/api/equipos');
      if (!r.ok) throw new Error(String(r.status));
      d = await r.json();
    } catch (e) { if (!M) lienzo.innerHTML = '<p class="eq-nada">No se pudo leer. Se vuelve a intentar solo.</p>'; return; } finally { pidiendo = false; }
    // Lo que se pidió antes de un cambio ya no vale: lo pisaría.
    if (todo !== true && (tira || pendientes) || desde !== cambios) return;
    if (!M || todo === true || d.version !== version) { if (M && todo !== true) hist.length = 0; datos = d; M = leer(d); version = d.version; } else {
      // Las que se abrieron desde entonces, sin equipo todavía; y se van las que se cerraron.
      datos = d; const nuevo = leer(d);
      for (const id of Object.keys(nuevo.S)) M.S[id] = M.S[id] || nuevo.S[id];
      for (const id of Object.keys(M.S)) if (!nuevo.S[id]) delete M.S[id];
    }
    derivar(); pintar();
  }
  window.HubSondeo.cada(refrescar, CADENCIA);
  refrescar();
})();
