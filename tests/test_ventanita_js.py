"""La ventana flotante de «Agentes» (C-0604, decisión 529), ejecutando su JavaScript."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from hub import api

GUION = Path(api.__file__).parent / "static" / "ventanita.js"

ARNES = r"""
const REG = { abiertas: 0, normales: 0, marcos: [], dialogos: 0 };
const almacen = (d) => ({ getItem: (k) => k in d ? d[k] : null, setItem: (k, v) => { d[k] = String(v); }, removeItem: (k) => { delete d[k]; } });
const SES = { ...SESION }, LOC = {};
global.sessionStorage = almacen(SES); global.localStorage = almacen(LOC);
const oye = {}, enDoc = {};
global.addEventListener = (e, f) => { (oye[e] ??= []).push(f); };
global.removeEventListener = (e, f) => { oye[e] = (oye[e] || []).filter((x) => x !== f); };
global.location = {};
global.document = { body: { classList: { contains: () => DENTRO } }, addEventListener: (e, f) => { enDoc[e] = f; } };
let ultima = null;
const nueva = (o) => { REG.abiertas += 1; REG.pide = o; const l = {}; ultima = { closed: false, l, innerWidth: 420, outerWidth: 430, innerHeight: 600, focus: () => { REG.foco = true; },
  resizeTo: (w, h) => { REG.estira = [w, h]; }, addEventListener: (e, f) => { l[e] = f; },
  document: { title: '', body: { style: {}, append: (m) => REG.marcos.push(m.src) }, createElement: () => ({ style: {} }) } }; return ultima; };
global.window = { focus: () => {}, open: () => { REG.normales += 1; return { closed: false }; }, HubUI: { avisar: () => { REG.dialogos += 1; } } };
if (FLOTA) { global.documentPictureInPicture = window.documentPictureInPicture = { requestWindow: async (o) => { if (NIEGA) throw new Error('no'); return nueva(o); } }; }
const pasa = () => new Promise((r) => setImmediate(r));
const clic = async (boton) => { (oye.click || []).forEach((f) => f()); enDoc.click({ target: { closest: () => boton ? {} : null } }); await pasa(); };
"""


def _ejecutar(pasos: str, *, flota=True, niega=False, sesion=None, dentro=False) -> dict:
    if not shutil.which("node"):
        pytest.skip("sin node")
    codigo = (f"const FLOTA = {json.dumps(flota)}, NIEGA = {json.dumps(niega)}, SESION = {json.dumps(sesion or {})}, DENTRO = {json.dumps(dentro)};\n{ARNES}\n"
              + GUION.read_text(encoding="utf-8")
              + f"\n(async () => {{ {pasos}; REG.ses = SES; REG.loc = LOC; process.stdout.write(JSON.stringify(REG)); }})();")
    r = subprocess.run(["node", "-e", codigo], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


VUELVE = {"hub.ventanita": "1"}


def test_se_abre_con_su_boton_y_una_segunda_vez_solo_se_trae_delante():
    r = _ejecutar("await clic(false); await clic(true); await clic(true)")
    assert (r["abiertas"], r["marcos"], r["foco"], r["ses"]) == (1, ["/ventanita"], True, VUELVE)


def test_si_cambias_de_pagina_vuelve_con_el_primer_clic_y_solo_una():
    r = _ejecutar("const sin = REG.abiertas; await clic(false); await clic(false); REG.sin = sin", sesion=VUELVE)
    assert (r["sin"], r["abiertas"]) == (0, 1)


def test_cerrada_por_ti_no_vuelve_pero_cerrada_por_cambiar_de_pagina_si():
    assert _ejecutar("await clic(true); ultima.l.pagehide()")["ses"] == {}
    assert _ejecutar("await clic(true); oye.pagehide.forEach((f) => f({})); ultima.l.pagehide()")["ses"] == VUELVE


def test_recuerda_el_tamaño_en_que_la_dejaste():
    r = _ejecutar("await clic(true); ultima.innerWidth = 840; ultima.l.resize(); ultima.closed = true; await clic(true)")
    assert r["pide"] == {"width": 840, "height": 600}


def test_donde_el_navegador_no_flota_sale_como_ventana_normal():
    r = _ejecutar("await clic(true)", flota=False)
    assert (r["abiertas"], r["normales"]) == (0, 1)


def test_si_el_navegador_no_deja_se_dice():
    r = _ejecutar("await clic(true)", niega=True)
    assert (r["dialogos"], r["ses"]) == (1, {})


def test_desde_la_ventanita_solo_se_va_a_trabajo():
    r = _ejecutar("await clic(true); const h = ultima.hubVentanita; h.ir('https://otro.sitio/'); h.ir('//otro/trabajo?x'); REG.nada = location.href ?? null;"
                  "h.ir('/trabajo?session=a&ventana=1'); REG.va = location.href; h.talla(840, 600)")
    assert (r["nada"], r["va"], r["estira"]) == (None, "/trabajo?session=a&ventana=1", [850, 600])


def test_dentro_de_la_ventanita_no_intenta_abrirse_a_si_misma():
    """El marco hereda la marca de la página que la abrió: el primer clic
    dentro decía «No se pudo abrir la ventanita»."""
    r = _ejecutar("(oye.click || []).forEach((f) => f()); await pasa()", sesion=VUELVE, flota=False, dentro=True)
    assert (r["abiertas"], r["normales"], r["dialogos"]) == (0, 0, 0)
