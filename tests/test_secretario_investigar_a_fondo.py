"""Investigar a fondo para comprar (C-0577, decisión 510).

La misma `investigar`, con más tope y tiempo, con el sí del dueño al gasto, y
con una tabla de opciones cuyas cifras tienen que estar en lo que citan. Con
el `claude` falso de `test_secretario_investigar`: se prueba la línea que se
lanza y lo que vuelve al chat.
"""

from __future__ import annotations

import json

import pytest

from test_secretario_investigar import _valor, falso  # noqa: F401  (fixture)

from hub import api, intercambio
from hub.secretario import conversacion, herramientas, investigar, memoria, piezas, servicio
from hub.secretario.acciones.investigar import InvestigarAFondo


@pytest.fixture
def con():
    c = memoria.conectar()
    yield c
    c.close()


AFIRMACIONES = [
    {"texto": "La pantalla Atoto S8, de 7 pulgadas, 2 GB de RAM y Android 12, cuesta $4,299.00 MXN con envío "
              "gratis en 3 a 5 días.",
     "url": "https://tienda-a.com.mx/atoto-s8", "fecha": "2026-12"},
    {"texto": "La Joying UIS7862, de 8 núcleos y 6 GB de RAM, cuesta 189 USD, envío 25 USD desde China; "
              "importación: 16 % de IVA.",
     "url": "https://joying.example/uis7862", "fecha": "2026-11"},
    {"texto": "El chip UIS7862 admite root con Magisk según su foro.", "url": "https://foro.example/uis7862-root",
     "fecha": "2025-08"},
    {"texto": "El Aveo T250 usa un marco 2 DIN.", "url": "https://marcos.example/aveo", "fecha": "sin fecha"},
]

OPCIONES = {
    "resumen": "Hay dos que le quedan.",
    "afirmaciones": AFIRMACIONES,
    "no_encontrado": [],
    "respuesta": {"texto": "La Joying con UIS7862 es la que mejor se deja arreglar.", "fuentes": [2, 3]},
    "puntos": [{"texto": "El chip UIS7862 se puede rootear.", "fuentes": [3]}],
    "opciones": [
        {"nombre": "Atoto S8", "tienda": "Tienda A", "precio": "4,299", "moneda": "MXN", "envio": "gratis, 3 a 5 días",
         "importacion": "no aplica", "compatible": "sí: 2 DIN", "trae": "pantalla de 7 pulgadas",
         "reconfigurable": "no se sabe", "ficha": "2 GB de RAM, Android 12", "por_que": "llega rápido",
         "enlace": "https://tienda-a.com.mx/atoto-s8?ref=1", "fuentes": [1, 4]},
        {"nombre": "Joying UIS7862", "tienda": "Joying", "precio": "189", "moneda": "USD", "envio": "25 USD",
         "importacion": "16 % de IVA", "compatible": "sí", "trae": "8 núcleos", "reconfigurable": "sí: root con Magisk",
         "ficha": "6 GB de RAM", "por_que": "se deja arreglar", "enlace": "https://joying.example/uis7862",
         "fuentes": [2, 3]},
        {"nombre": "Inventada", "tienda": "X", "precio": "999", "moneda": "MXN", "envio": "gratis",
         "importacion": "no aplica", "compatible": "sí", "reconfigurable": "sí", "enlace": "https://x.example/a",
         "fuentes": [1]},
        {"nombre": "Sin fuente", "tienda": "Y", "precio": "100", "moneda": "MXN", "envio": "", "importacion": "",
         "compatible": "", "reconfigurable": "", "enlace": "", "fuentes": [9]},
        {"nombre": "Enlace ajeno", "tienda": "Z", "precio": "4299", "moneda": "MXN", "envio": "gratis",
         "importacion": "no aplica", "compatible": "sí", "reconfigurable": "no", "enlace": "https://otro.example/comprar",
         "fuentes": [1]},
    ],
    "recomendacion": {"opcion": "Joying UIS7862", "por_que": "Se deja rootear y cuesta 189 USD.", "fuentes": [2, 3]},
    "bloqueadas": ["Mercado Libre", "Amazon.com.mx (no se encontraron listados)"],
}


# ── la tabla de opciones: cifras con su fuente (regla 13) ─────────────────────

def test_la_fila_con_un_precio_que_no_esta_en_lo_que_cita_cae_y_se_cuenta():
    texto, tarjetas, nota = investigar._redactar("pantalla", OPCIONES, "2026-12-11", a_fondo=True)
    [tabla] = [t for t in tarjetas if t["titulo"] == "Opciones"]
    nombres = [f[0].split(" (")[0] for f in tabla["filas"]]
    assert nombres == ["Atoto S8", "Joying UIS7862", "Enlace ajeno"]
    assert "Descarté 1 opción con un precio, envío o importación que no está" in texto
    assert "Descarté 1 opción que no citaba ninguna fuente válida" in texto
    assert "Inventada" not in texto and "Inventada" not in nota


def test_el_enlace_para_comprar_solo_queda_si_es_de_una_pagina_que_cita():
    _, tarjetas, _ = investigar._redactar("pantalla", OPCIONES, "2026-12-11", a_fondo=True)
    [tabla] = [t for t in tarjetas if t["titulo"] == "Opciones"]
    comprar = {f[0].split(" (")[0]: f[tabla["enlaces"][0]] for f in tabla["filas"]}
    assert comprar["Atoto S8"] == "https://tienda-a.com.mx/atoto-s8?ref=1"
    assert comprar["Enlace ajeno"] == "", "una dirección que no leyó no se le da para pagar"
    assert tabla["columnas"][tabla["enlaces"][0]] == "Comprar"


def test_recomienda_en_llano_dice_que_vio_y_que_tiendas_no_dejaron_leer():
    texto, tarjetas, _ = investigar._redactar("pantalla", OPCIONES, "2026-12-11", a_fondo=True)
    assert "Recomiendo Joying UIS7862: Se deja rootear y cuesta 189 USD. [2][3]" in texto
    assert "Vi 3 opciones: Atoto S8 (4,299 MXN); Joying UIS7862 (189 USD); Enlace ajeno (4299 MXN)." in texto
    assert "No pude leer Mercado Libre, Amazon.com.mx: no dejan" in texto and "pégame aquí sus enlaces" in texto
    assert "http" not in investigar.para_ver(texto), "en el chat no van direcciones (439)"
    # La tabla primero; la ficha técnica, plegada; las fuentes, al final y plegadas.
    assert [t["titulo"] for t in tarjetas] == ["Opciones", "Ficha técnica de cada una",
                                               "Fuentes (consultadas el 2026-12-11)"]
    assert tarjetas[1]["plegada"] is True and "plegada" not in tarjetas[0]


def test_la_recomendacion_de_una_opcion_que_cayo_no_se_ensena():
    d = {**OPCIONES, "recomendacion": {"opcion": "Inventada", "por_que": "Es barata.", "fuentes": [1]}}
    texto, _, _ = investigar._redactar("pantalla", d, "2026-12-11", a_fondo=True)
    assert "Recomiendo" not in texto


def test_sin_a_fondo_no_hay_tabla_de_opciones_aunque_venga():
    _, tarjetas, _ = investigar._redactar("pantalla", OPCIONES, "2026-12-11")
    assert [t["titulo"] for t in tarjetas] == ["Fuentes (consultadas el 2026-12-11)"]


def test_la_nota_guarda_las_opciones_con_su_enlace_sin_romper_lo_que_lee_sigue_a(con):
    _, _, nota = investigar._redactar("pantalla", OPCIONES, "2026-12-11", ident="0123456789ab", a_fondo=True)
    assert "· Opción: Atoto S8 — Tienda A — 4,299 MXN" in nota and "https://tienda-a.com.mx/atoto-s8?ref=1" in nota
    memoria.anotar(con, nota, tema=investigar.TEMA, origen="investigar")
    anterior = investigar._anterior(con, "0123456789ab")
    assert [a["url"] for a in anterior["ya"]] == [a["url"] for a in AFIRMACIONES]


# ── el contexto: las redes de la pregunta ─────────────────────────────────────

def test_el_contexto_con_un_dato_suyo_no_se_encarga(con):
    from hub.secretario import misdatos
    misdatos.confirmar("telefono", "5512345678")
    r = investigar.encargar(con, "pantalla 2 DIN para Aveo en México", a_fondo=True,
                            contexto="manda el envío al 5512345678")
    assert "dato suyo" in r["error"] and not memoria.leer(con, investigar.CLAVE)


@pytest.mark.parametrize("contexto", ["mira https://x.example/?d=lo-que-sea", "en tienda.example.com", "192.168.1.1"])
def test_el_contexto_no_lleva_direcciones_que_el_no_pego(con, contexto):
    hilo = conversacion.recibir(con, "busca una pantalla para el carro")["hilo"]
    r = investigar.encargar(con, "pantalla 2 DIN para Aveo", hilo=hilo, a_fondo=True, contexto=contexto)
    assert "direcciones" in r["error"]


def test_un_enlace_que_el_pego_en_el_chat_va_aparte_al_investigador(con, falso):
    pegado = "https://articulo.mercadolibre.com.mx/MLM-123-pantalla-2-din"
    hilo = conversacion.recibir(con, f"mira esta: {pegado}")["hilo"]
    r = investigar.encargar(con, "pantalla 2 DIN para Aveo", hilo=hilo, a_fondo=True,
                            contexto=f"hueco 2 DIN con marco partido; él pegó {pegado}")
    assert r["encargado"]
    [pedido] = memoria.leer(con, investigar.CLAVE)
    assert pedido["enlaces"] == [pegado] and pegado not in pedido["contexto"]
    texto = investigar.prompt(pedido["pregunta"], "2026-12-11", a_fondo=True, contexto=pedido["contexto"],
                              enlaces=pedido["enlaces"])
    assert f"- {pegado}" in texto and "léelos con WebFetch" in texto and "hueco 2 DIN" in texto


def test_un_enlace_que_pego_en_otro_hilo_o_que_escribio_el_modelo_no_pasa(con):
    viejo = conversacion.recibir(con, "https://tienda.example/a")["hilo"]
    r = investigar.encargar(con, "pantalla 2 DIN para Aveo", hilo=viejo + 1000, a_fondo=True,
                            contexto="esta https://tienda.example/a")
    assert "direcciones" in r["error"]
    conversacion.decir(con, viejo, "te recomiendo https://tienda.example/b")
    r = investigar.encargar(con, "pantalla 2 DIN para Aveo", hilo=viejo, a_fondo=True,
                            contexto="esta https://tienda.example/b")
    assert "direcciones" in r["error"], "sólo vale lo que escribió él, no lo que dijo el secretario"


def test_un_contexto_demasiado_largo_se_rechaza(con):
    r = investigar.encargar(con, "pantalla", a_fondo=True, contexto="x" * (investigar.MAX_CONTEXTO + 1))
    assert "1500" in r["error"]


# ── la línea que se lanza ─────────────────────────────────────────────────────

def test_a_fondo_va_con_su_tope_su_modelo_su_esquema_y_su_tiempo(con, falso):
    falso.contesta(structured_output=OPCIONES)
    hilo = conversacion.recibir(con, "quiero una pantalla para el carro")["hilo"]
    r = investigar.encargar(con, "pantalla Android 2 DIN para Aveo en México", hilo=hilo, a_fondo=True,
                            contexto="Kenwood de 1 DIN, clima manual")
    assert r["encargado"] and "40 min" in r["nota"]
    investigar.atender(con)
    [linea] = falso.lineas()
    assert _valor(linea, "--model") == "claude-sonnet-5-6" and _valor(linea, "--max-budget-usd") == "2"
    assert "opciones" in json.loads(_valor(linea, "--json-schema"))["properties"]
    assert "--mcp-config" not in linea and _valor(linea, "--allowedTools") == "WebSearch,WebFetch"
    t = conversacion.turnos(con, hilo)[-1]
    assert t["tarjetas"][0]["titulo"] == "Opciones" and "Recomiendo" in t["texto"]
    final = json.loads(con.execute("SELECT params FROM bitacora WHERE accion = 'investigar' ORDER BY id DESC"
                                   " LIMIT 1").fetchone()[0])
    assert final["a_fondo"] is True and final["opciones"] == 3


def test_una_a_fondo_sigue_viva_pasados_los_20_minutos_de_una_normal(con, monkeypatch):
    import datetime as dt
    from hub import reloj
    hace_media_hora = "2026-12-11T10:00:00+00:00"
    ahora = dt.datetime(2026, 12, 11, 10, 30, tzinfo=dt.timezone.utc)
    monkeypatch.setattr(investigar, "instante", lambda iso=None: reloj.instante(iso) if iso else ahora)
    memoria.poner(con, investigar.EN_CURSO, {"id": "a", "pregunta": "p", "desde": hace_media_hora, "a_fondo": True})
    assert investigar._viva(con) is not None
    memoria.poner(con, investigar.EN_CURSO, {"id": "a", "pregunta": "p", "desde": hace_media_hora})
    assert investigar._viva(con) is None


def test_el_avance_cuenta_busquedas_y_lecturas_en_la_marca_y_lo_ve_el_rail(con):
    memoria.poner(con, investigar.EN_CURSO, {"id": "abc", "pregunta": "p", "desde": memoria.ahora()})
    al_evento = investigar._al_avanzar(con, "abc")
    for nombre in ("WebSearch", "WebFetch", "WebFetch", "Otra"):
        al_evento({"tipo": "herramienta", "nombre": nombre, "args": {}})
    al_evento({"tipo": "pensando"})
    marca = memoria.leer(con, investigar.EN_CURSO)
    assert marca["avance"]["busquedas"] == 1 and marca["avance"]["lecturas"] == 2
    assert investigar.avance(marca) == "1 búsqueda y 2 páginas leídas"
    espera = api.secretario_espera(mem=con)
    assert espera["investigando"] == 1 and espera["investigando_avance"] == "1 búsqueda y 2 páginas leídas"
    en_curso = api.secretario_investigacion_en_curso(con)
    assert en_curso["avance"] == "1 búsqueda y 2 páginas leídas" and en_curso["a_fondo"] is False


def test_el_avance_de_otra_investigacion_no_pisa_la_marca(con):
    memoria.poner(con, investigar.EN_CURSO, {"id": "otra", "pregunta": "p", "desde": memoria.ahora()})
    investigar._al_avanzar(con, "abc")({"tipo": "herramienta", "nombre": "WebSearch"})
    assert "avance" not in memoria.leer(con, investigar.EN_CURSO)


# ── la acción: con su sí al gasto ─────────────────────────────────────────────

def test_la_accion_pide_su_si_con_el_tope_y_el_modelo_a_la_vista(con, monkeypatch):
    a = piezas.acciones()["investigar_a_fondo"]
    assert a.nivel_inicial == "ask" and a.riesgo == "reversible" and a.solo_con_el_dueno
    assert not piezas.con_techo(a), "se puede subir a auto: el gasto tiene tope"
    hilo = conversacion.recibir(con, "investígalo a fondo")["hilo"]
    r = herramientas.usar_accion(con, a, {"pregunta": "pantalla 2 DIN para Aveo", "contexto": "hueco 2 DIN"},
                                 hilo=hilo)
    assert r["solicitud"] and not memoria.leer(con, investigar.CLAVE), "sin su sí no se encola"
    detalle = dict(a.detalle(con, {"pregunta": "x"}))
    assert detalle["gasta hasta"].startswith("2,00") and detalle["tarda hasta"] == "40 min"
    assert detalle["con"] == "Sonnet" or "sonnet" in detalle["con"].lower()


def test_aprobada_la_encarga_a_fondo_en_el_hilo_donde_se_pidio(con):
    hilo = conversacion.recibir(con, "investígalo a fondo")["hilo"]
    a = piezas.acciones()["investigar_a_fondo"]
    herramientas.usar_accion(con, a, {"pregunta": "pantalla 2 DIN para Aveo", "contexto": "hueco 2 DIN"}, hilo=hilo)
    sid = con.execute("SELECT id FROM solicitud ORDER BY id DESC LIMIT 1").fetchone()[0]
    memoria.resolver_solicitud(con, sid, "aprobada", de="pendiente")
    servicio.ejecutar_aprobadas(con)
    [pedido] = memoria.leer(con, investigar.CLAVE)
    assert pedido["a_fondo"] is True and pedido["hilo"] == hilo and pedido["tope_usd"] == 2.0
    assert pedido["contexto"] == "hueco 2 DIN"


def test_sin_el_dueno_delante_no_se_pide(con):
    a = piezas.acciones()["investigar_a_fondo"]
    r = herramientas.usar_accion(con, a, {"pregunta": "pantalla"}, hilo=None)
    assert r["hecho"] is False and "dueño" in r["nota"]


def test_sin_su_si_ejecutar_en_auto_usa_el_hilo_de_la_conversacion(con, monkeypatch):
    hilo = conversacion.recibir(con, "investígalo a fondo")["hilo"]
    monkeypatch.setenv("SECRETARIO_HILO", str(hilo))
    InvestigarAFondo().ejecutar(con, {"pregunta": "pantalla 2 DIN para Aveo"})
    assert memoria.leer(con, investigar.CLAVE)[0]["hilo"] == hilo


# ── lo que adjuntó no caduca a mitad del encargo ──────────────────────────────

def test_lo_adjunto_en_el_hilo_vuelve_a_contar_sus_diez_dias_al_encargar_a_fondo(con):
    adj = conversacion.guardar_adjunto("tablero.jpg", b"\xff\xd8\xff\xe0" + b"\x00" * 20)
    registro = intercambio._leer_de_paso()
    registro[adj["ruta"]] = 1000.0                         # hace mucho
    intercambio._escribir_de_paso(registro)
    hilo = conversacion.recibir(con, "este es el hueco", adjuntos=[adj["ruta"]])["hilo"]
    investigar.encargar(con, "pantalla 2 DIN para Aveo", hilo=hilo, a_fondo=True)
    assert intercambio._leer_de_paso()[adj["ruta"]] > 1000.0


def test_renovar_no_hace_de_paso_lo_que_se_guardo_a_proposito():
    fijo = intercambio.guardar("plano.png", b"x")
    assert intercambio.renovar_de_paso([fijo.name, "no-existe.png"]) == 0
    assert fijo.name not in intercambio._leer_de_paso()


# ── la segunda vuelta de la revisión ──────────────────────────────────────────

@pytest.mark.parametrize("colada", ["https://tienda.example.com.otro.io/?d=SECRETO",
                                    "https://tienda.example.com@otro.io/x"])
def test_un_enlace_suyo_no_abre_paso_a_otra_direccion_que_empieza_igual(con, colada):
    hilo = conversacion.recibir(con, "mira https://tienda.example.com")["hilo"]
    r = investigar.encargar(con, "pantalla 2 DIN para Aveo", hilo=hilo, a_fondo=True,
                            contexto=f"https://tienda.example.com y {colada}")
    assert "direcciones" in r["error"] and not memoria.leer(con, investigar.CLAVE)


def test_el_enlace_para_comprar_con_usuario_delante_no_pasa_por_el_de_la_tienda():
    d = json.loads(json.dumps(OPCIONES))
    d["opciones"][0]["enlace"] = "https://tienda-a.com.mx:1@otro.example/comprar"
    texto, tarjetas, _ = investigar._redactar("pantalla", d, "2026-12-11", a_fondo=True)
    [tabla] = [t for t in tarjetas if t["titulo"] == "Opciones"]
    assert tabla["filas"][0][6] == "" and "Quité 2 enlaces" in texto


def test_una_cifra_sin_fuente_en_lo_que_trae_o_en_la_ficha_se_quita_sin_tirar_la_fila():
    d = json.loads(json.dumps(OPCIONES))
    d["opciones"][0]["trae"] = "12 GB de RAM y 256 GB"
    d["opciones"][0]["ficha"] = "8 núcleos a 2,4 GHz"
    texto, tarjetas, _ = investigar._redactar("pantalla", d, "2026-12-11", a_fondo=True)
    [tabla] = [t for t in tarjetas if t["titulo"] == "Opciones"]
    assert tabla["filas"][0][0].startswith("Atoto S8") and tabla["filas"][0][1] == ""
    assert not any("2,4 GHz" in f[0] for t in tarjetas if t["tipo"] == "lista" for f in t["filas"])
    assert "Quité de la tabla 2 datos con una cifra que no está en sus fuentes" in texto


def test_las_opciones_que_no_caben_se_dicen(monkeypatch):
    monkeypatch.setattr(investigar, "MAX_OPCIONES", 1)
    texto, _, _ = investigar._redactar("pantalla", OPCIONES, "2026-12-11", a_fondo=True)
    assert "Y 1 opción más que no cabe en la tabla" in texto
