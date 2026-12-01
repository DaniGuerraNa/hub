"""`gestor.js` y `soltar.js`, ejecutándolos (regla dura 11; C-0526).

🔴 El DOM sale de la página que sirve FastAPI (lección de la decisión 202):
se pide `/archivos` y `/archivos/abrir` de verdad con el gestor encendido, se
convierte el HTML en un árbol y es ese árbol el que ve el script, con un
buscador de selectores que los evalúa de verdad. Si la plantilla deja de pintar
`data-carpeta-destino`, o le cambia el id a la barra, esto se pone rojo.

Lo que se comprueba es lo que el script manda al hub: a qué ruta, con qué
campos y con `Accept: application/json`. Que el hub lo haga bien es de
`test_gestor.py`.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hub import db, gestor, opcionales, web

ESTATICOS = Path(__file__).resolve().parents[1] / "src" / "hub" / "static"
VACIOS = {"input", "img", "br", "meta", "link", "hr", "source"}


class _Arbol(HTMLParser):
    """El HTML servido, como árbol de {tag, attrs, hijos, texto}."""

    def __init__(self):
        super().__init__()
        self.raiz = {"tag": "#doc", "attrs": {}, "hijos": [], "texto": ""}
        self.pila = [self.raiz]

    def handle_starttag(self, tag, attrs):
        nodo = {"tag": tag, "attrs": {k: (v if v is not None else "") for k, v in attrs}, "hijos": [], "texto": ""}
        self.pila[-1]["hijos"].append(nodo)
        if tag not in VACIOS:
            self.pila.append(nodo)

    def handle_endtag(self, tag):
        for i in range(len(self.pila) - 1, 0, -1):
            if self.pila[i]["tag"] == tag:
                del self.pila[i:]
                break

    def handle_data(self, datos):
        self.pila[-1]["texto"] += datos


def _arbol(html: str) -> dict:
    p = _Arbol()
    p.feed(html)
    return p.raiz


ARNES = r"""
const ARBOL = __ARBOL__;
const ESCENA = __ESCENA__;
const llamadas = [], avisos = [];
let recargas = 0;

/* ── un DOM mínimo sobre el árbol servido ── */
class Nodo {
  constructor(d, padre) {
    this.tagName = d.tag.toUpperCase(); this.attrs = d.attrs; this.parentNode = padre;
    this.children = d.hijos.map(h => new Nodo(h, this));
    this._oyentes = {}; this._clases = new Set((d.attrs.class || '').split(/\s+/).filter(Boolean));
    this.value = d.tag === 'textarea' ? d.texto : (d.attrs.value || '');
    this.textContent = ''; this.files = null;
    const n = this;
    this.classList = { add: c => n._clases.add(c), remove: c => n._clases.delete(c), contains: c => n._clases.has(c) };
    this.dataset = new Proxy({}, { get: (_, k) => n.attrs['data-' + k.replace(/[A-Z]/g, m => '-' + m.toLowerCase())] });
    this.selectionStart = this.selectionEnd = this.value.length;
  }
  get id() { return this.attrs.id; }
  addEventListener(ev, fn) { (this._oyentes[ev] ||= []).push(fn); }
  async lanzar(ev, e = {}) {
    e.type = ev; e.target ||= this; e._parado = false;
    e.preventDefault ||= () => { e.defaultPrevented = true; };
    e.stopPropagation = () => { e._parado = true; };
    for (let n = this; n && !e._parado; n = n.parentNode) {
      for (const fn of (n._oyentes[ev] || [])) await fn(e);
    }
    return e;
  }
  dispatchEvent(e) { this.lanzar(e.type, e); }
  todos() { return this.children.flatMap(h => [h, ...h.todos()]); }
  matches(sel) { return sel.split(',').some(s => casa(this, s.trim())); }
  querySelectorAll(sel) { return this.todos().filter(n => n.matches(sel)); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  closest(sel) { for (let n = this; n && n.tagName !== '#DOC'; n = n.parentNode) if (n.matches(sel)) return n; return null; }
  contains(o) { for (let n = o; n; n = n.parentNode) if (n === this) return true; return false; }
  setRangeText(t) { this.value += t; }
  requestSubmit() { return this.lanzar('submit', {}); }
}
function simple(n, s) {
  if (!n.attrs) return false;
  const re = /([a-z0-9-]+)|\.([a-z0-9_-]+)|#([a-z0-9_-]+)|\[([a-z0-9-]+)(?:=["']?([^"'\]]*)["']?)?\]/gi;
  let m, algo = false;
  while ((m = re.exec(s))) {
    algo = true;
    if (m[1] && n.tagName.toLowerCase() !== m[1].toLowerCase()) return false;
    if (m[2] && !n._clases.has(m[2])) return false;
    if (m[3] && n.attrs.id !== m[3]) return false;
    if (m[4] && !(m[4] in n.attrs)) return false;
    if (m[4] && m[5] !== undefined && n.attrs[m[4]] !== m[5]) return false;
  }
  return algo;
}
function casa(n, sel) {
  const partes = sel.split(/\s+/);
  if (!simple(n, partes.pop())) return false;
  let p = n.parentNode;
  while (partes.length) {
    while (p && !simple(p, partes[partes.length - 1])) p = p.parentNode;
    if (!p) return false;
    partes.pop(); p = p.parentNode;
  }
  return true;
}

const doc = new Nodo(ARBOL, null);
doc.tagName = '#DOC';
global.document = doc;
doc.getElementById = id => doc.todos().find(n => n.attrs.id === id) || null;
global.window = { location: { reload() { recargas++; }, href: '' }, addEventListener() {} };
global.Event = class { constructor(t) { this.type = t; } };
global.FormData = class {
  constructor(form) {
    this.campos = [];
    if (form) form.querySelectorAll('input, textarea').forEach(c => { if (c.attrs.name) this.campos.push([c.attrs.name, c.value]); });
  }
  append(k, v, nombre) { this.campos.push([k, nombre || (v && v.name) || v]); }
};
global.fetch = async (url, op) => {
  llamadas.push({ url, campos: op.body.campos, accept: op.headers.Accept, metodo: op.method });
  const r = (ESCENA.respuestas || {})[url] || { estado: 200, json: { ok: true, huella: 'nueva', ruta: '/x/nuevo' } };
  return { ok: r.estado < 400, status: r.estado, json: async () => r.json };
};
window.HubUI = {
  avisar: async (o) => { avisos.push(o.mensaje); },
  preguntar: async () => ESCENA.preguntar || null,
};
window.HubSoltar = undefined;

__SOLTAR__
__GESTOR__

(async () => {
  __ACCION__
  await new Promise(r => setTimeout(r, 0));
  console.log(JSON.stringify({ llamadas, avisos, recargas,
    estado: (doc.getElementById('gestor-estado') || doc.getElementById('editor-estado') || {}).textContent,
    huella: (doc.querySelector('input[name=huella]') || {}).value }));
})();
"""


def _ejecutar(html: str, accion: str, tmp_path, escena: dict | None = None) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node no disponible")
    archivo = tmp_path / "arnes-gestor.js"
    archivo.write_text(
        ARNES.replace("__ARBOL__", json.dumps(_arbol(html)))
             .replace("__ESCENA__", json.dumps(escena or {}))
             .replace("__SOLTAR__", (ESTATICOS / "soltar.js").read_text(encoding="utf-8"))
             .replace("__GESTOR__", (ESTATICOS / "gestor.js").read_text(encoding="utf-8"))
             .replace("__ACCION__", accion),
        encoding="utf-8")
    salida = subprocess.run([node, str(archivo)], capture_output=True, text=True, timeout=30)
    assert salida.returncode == 0, salida.stderr
    return json.loads(salida.stdout.strip().splitlines()[-1])


@pytest.fixture
def paginas(tmp_path, monkeypatch):
    """Las dos pantallas del gestor, servidas de verdad sobre un árbol en disco."""
    app = tmp_path / "proyectos" / "app"
    (app / "docs").mkdir(parents=True)
    (app / "nota.txt").write_text("hola\n")
    ruta_db = tmp_path / "hub.db"
    con = db.conectar(ruta_db)
    db.inicializar(con)
    con.execute("INSERT INTO proyecto (id, nombre, asiento, estado_ref, guardrail) VALUES ('demo','Demo',?,'E.md','ask')",
                (str(app),))
    con.execute("INSERT INTO proyecto_ruta (proyecto_id, ruta, tipo) VALUES ('demo',?,'asiento')", (str(app),))
    con.commit()
    con.close()
    monkeypatch.setattr(web, "conexion", lambda: db.conectar(ruta_db))
    opcionales.poner_experimental(gestor.CLAVE, True)
    cliente = TestClient(web.app)
    lista = cliente.get("/archivos", params={"ruta": str(app)}).text
    archivo = cliente.get("/archivos/abrir", params={"ruta": str(app / "nota.txt")}).text
    return {"app": app, "lista": lista, "archivo": archivo}


def test_guardar_manda_lo_editado_y_se_queda_con_la_huella_nueva(paginas, tmp_path):
    r = _ejecutar(paginas["archivo"], """
      const area = document.querySelector('textarea');
      area.value = 'adiós\\n';
      await area.lanzar('input');
      await document.getElementById('editor-gestor').lanzar('submit');
    """, tmp_path)
    (llamada,) = r["llamadas"]
    assert llamada["url"] == "/archivos/guardar" and llamada["accept"] == "application/json"
    campos = dict(llamada["campos"])
    assert campos["texto"] == "adiós\n" and campos["ruta"] == str(paginas["app"] / "nota.txt")
    assert r["huella"] == "nueva" and r["estado"] == "Guardado."


def test_si_cambio_debajo_lo_dice_y_no_da_por_guardado(paginas, tmp_path):
    r = _ejecutar(paginas["archivo"], """
      document.querySelector('textarea').value = 'otro';
      await document.getElementById('editor-gestor').lanzar('submit');
    """, tmp_path, {"respuestas": {"/archivos/guardar": {"estado": 409, "json": {"ok": False, "error": "cambió debajo"}}}})
    assert r["avisos"] == ["cambió debajo"] and r["estado"] == "Sin guardar"


def test_pegar_una_captura_la_nombra_con_la_hora_y_un_archivo_conserva_el_suyo(paginas, tmp_path):
    r = _ejecutar(paginas["lista"], """
      await document.lanzar('paste', { clipboardData: { files: [{ name: 'image.png' }, { name: 'informe.pdf' }] } });
    """, tmp_path)
    pegada, con_nombre = r["llamadas"]
    assert ["pegado", "1"] in pegada["campos"] and ["archivo", "image.png"] in pegada["campos"]
    assert ["archivo", "informe.pdf"] in con_nombre["campos"] and not any(k == "pegado" for k, _ in con_nombre["campos"])
    assert ["carpeta", str(paginas["app"])] in pegada["campos"] and r["recargas"] == 1


def test_soltar_archivos_sobre_una_carpeta_los_sube_dentro_de_ella(paginas, tmp_path):
    r = _ejecutar(paginas["lista"], """
      const docs = document.querySelectorAll('[data-carpeta-destino]').find(n => n.dataset.carpetaDestino.endsWith('/docs'));
      await docs.lanzar('drop', { dataTransfer: { types: ['Files'], files: [{ name: 'a.txt' }] } });
    """, tmp_path)
    (llamada,) = r["llamadas"]
    assert llamada["url"] == "/archivos/subir"
    assert ["carpeta", str(paginas["app"] / "docs")] in llamada["campos"]


def test_arrastrar_una_fila_sobre_una_carpeta_la_mueve(paginas, tmp_path):
    origen = str(paginas["app"] / "nota.txt")
    r = _ejecutar(paginas["lista"], f"""
      const docs = document.querySelectorAll('[data-carpeta-destino]').find(n => n.dataset.carpetaDestino.endsWith('/docs'));
      await docs.lanzar('drop', {{ dataTransfer: {{ types: ['text/x-hub-ruta'], getData: () => {json.dumps(origen)} }} }});
    """, tmp_path)
    (llamada,) = r["llamadas"]
    assert llamada["url"] == "/archivos/mover"
    assert dict(llamada["campos"]) == {"origen": origen, "carpeta": str(paginas["app"] / "docs"), "nombre": ""}


def test_renombrar_manda_el_nombre_nuevo_en_la_misma_carpeta(paginas, tmp_path):
    r = _ejecutar(paginas["lista"], """
      const fila = document.querySelectorAll('.fila-arch[data-ruta]').find(n => n.dataset.ruta.endsWith('nota.txt'));
      await fila.querySelector('.renombrar').lanzar('click');
      await new Promise(r => setTimeout(r, 0));
    """, tmp_path, {"preguntar": "apuntes.txt"})
    (llamada,) = r["llamadas"]
    assert llamada["url"] == "/archivos/mover"
    assert dict(llamada["campos"])["nombre"] == "apuntes.txt"
    assert dict(llamada["campos"])["carpeta"] == str(paginas["app"])


def test_un_texto_soltado_no_es_un_archivo_y_no_sube_nada(paginas, tmp_path):
    r = _ejecutar(paginas["lista"], """
      const docs = document.querySelectorAll('[data-carpeta-destino]').find(n => n.dataset.carpetaDestino.endsWith('/docs'));
      await docs.lanzar('drop', { dataTransfer: { types: ['text/plain'], getData: () => 'hola' } });
    """, tmp_path)
    assert r["llamadas"] == []
