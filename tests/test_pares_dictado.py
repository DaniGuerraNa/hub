"""Los pares de corrección del dictado (C-0594, decisión 517).

Whisper escribe «Cloud» por «Claude» también con el glosario puesto, sobre todo
pasados los primeros 30 s. Un par lo cambia después, en el texto. Lo que se
vigila aquí es sobre todo lo contrario: que no estropee lo que estaba bien.
"""

from __future__ import annotations

import sys

import pytest

from hub import registry, transcribir


@pytest.fixture
def casa(tmp_path, monkeypatch):
    from hub import config

    monkeypatch.setattr(config, "HUB_HOME", tmp_path / "h")
    monkeypatch.setattr(registry, "nombres_activos", lambda: ["Proyecto Uno"])
    (tmp_path / "h" / "voz").mkdir(parents=True)
    return tmp_path / "h" / "voz"


def _base(texto: str) -> tuple[str, int]:
    return transcribir.aplicar_pares(texto, transcribir.leer_pares(transcribir.PARES_BASE)[0])


# ── lo que corrige ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("oido, corregido, n", [
    ("Dile a Cloud que lo revise.", "Dile a Claude que lo revise.", 1),
    ("Cloud, abre Cloud Code y ponlo en Cloud.md.", "Claude, abre Claude Code y ponlo en Claude.md.", 3),
    ("Conecta el MSP y los otros MSPs.", "Conecta el MCP y los otros MCPs.", 2),
    ("Ábrelo en Quiro, por Tilescale.", "Ábrelo en Kiro, por Tailscale.", 2),
    ("El ticket está en Gira.", "El ticket está en Jira.", 1),
    ("(Cloud) «Cloud» ¿Cloud?", "(Claude) «Claude» ¿Claude?", 3),
])
def test_los_pares_de_base_corrigen_lo_que_whisper_confunde(oido, corregido, n):
    assert _base(oido) == (corregido, n)


# ── lo que no puede tocar ────────────────────────────────────────────────────

@pytest.mark.parametrize("texto", [
    "Súbelo a Google Cloud.", "Está en Oracle Cloud y en AWS Cloud.", "Lo de google  Cloud ya está.",
    "Despliega en Cloud Run.", "El cloud es caro.", "Está en mi iCloud y detrás de Cloudflare.",
    "Mira CloudWatch y Cloud Watch.", "Es Cloud Native.", "Es Cloud-native.", "Cloud computing es lo mismo.",
    "Está en Microsoft Cloud, en Adobe Cloud y en Sales Cloud.", "IBM Cloud y Alibaba Cloud.", "Una Cloud Function.",
    "El MSP430 es un chip.", "Es un proveedor MSP.", "Un proveedor de MSP.", "Los proveedores MSPs.",
    "Los proveedores de MSPs.", "Voy al hospital Quirón.", "Me toca quiro el martes.",
    "La gira empieza en mayo.", "Gira a la derecha.", "Ve recto. Gira a la derecha.", "¡Gira ya!",
    "Dijo: «Gira a la derecha».", "Ve recto\nGira a la derecha", "Ve recto - Gira a la derecha",
    "- Gira a la derecha", "Ve recto – Gira a la derecha", "Me voy a la Gira de mayo.", "",
])
def test_los_pares_de_base_no_estropean_un_texto_que_estaba_bien(texto):
    assert _base(texto) == (texto, 0)


def test_la_excepcion_protege_esa_aparicion_y_no_las_demas_de_la_frase():
    assert _base("Dile a Cloud que lo suba a Google Cloud, y que Cloud avise.") == (
        "Dile a Claude que lo suba a Google Cloud, y que Claude avise.", 2)


def test_mirar_si_empieza_frase_no_crece_con_el_cuadrado_del_dictado():
    import time
    def tarda(n):
        texto = "vete a Gira " * n
        t0 = time.perf_counter()
        for i in range(n):
            transcribir.empieza_frase(texto, i * 12 + 7)
        return time.perf_counter() - t0
    tarda(100)
    assert min(tarda(16000) for _ in range(3)) < 40 * min(tarda(1000) for _ in range(3))   # lineal: 16


def test_un_par_no_corrige_lo_que_acaba_de_escribir_otro():
    pares, _ = transcribir.leer_pares(["uno → dos", "dos → tres"])
    assert transcribir.aplicar_pares("uno dos", pares) == ("dos tres", 2)


def test_entre_dos_pares_gana_el_mas_largo():
    pares, _ = transcribir.leer_pares(["modo → nodo", "modo wild → SQLite WAL"])
    assert transcribir.aplicar_pares("el modo wild y el modo", pares) == ("el SQLite WAL y el nodo", 2)


def test_el_destino_se_escribe_tal_cual_aunque_lleve_barras():
    pares, _ = transcribir.leer_pares([r"ruta → C:\1\g<0>"])
    assert transcribir.aplicar_pares("la ruta", pares) == (r"la C:\1\g<0>", 1)


# ── cómo se escriben ─────────────────────────────────────────────────────────

def test_una_linea_de_par_lleva_sus_excepciones_y_vale_la_flecha_de_teclado():
    (a, b), mal = transcribir.leer_pares(["Cloud → Claude !Google Cloud !AWS Cloud", "Gira -> Jira !al empezar"])
    assert (a.mal, a.bien, a.excepto, a.al_empezar) == ("Cloud", "Claude", ("Google Cloud", "AWS Cloud"), False)
    assert (b.mal, b.bien, b.excepto, b.al_empezar) == ("Gira", "Jira", (), True)
    assert mal == []


@pytest.mark.parametrize("linea", [
    "Cloud --> Claude", "Cloud ---> Claude", "Cloud => Claude", "Cloud –> Claude", "- Cloud -> Claude",
    "* Cloud → Claude", "Cloud → Claude # nota", "Cloud → Claude  #nota", "Cloud→Claude",
])
def test_las_formas_corrientes_de_escribir_un_par_se_entienden_igual(linea):
    assert transcribir.leer_pares([linea]) == ([transcribir.Par("Cloud", "Claude")], [])


@pytest.mark.parametrize("marca", ["al empezar", "Al empezar", "AL  EMPEZAR"])
def test_al_empezar_vale_con_cualquier_mayuscula(marca):
    ((par,), mal) = transcribir.leer_pares([f"Gira → Jira !{marca}"])
    assert par.al_empezar and par.excepto == () and mal == []


@pytest.mark.parametrize("linea", ["→ Claude", "Cloud →", "Cloud → !Google Cloud", "a → b → c",
                                   'Cloud → "Claude"', "Cloud → Claude.", "Cloud → Claude (no la nube)",
                                   "Cloud → Claude, Claudio", "Cloud → - Claude",
                                   "Cloud → Claude !Google Cloud, AWS Cloud", "Cloud → Claude !Google"])
def test_una_linea_que_no_se_entiende_se_dice_y_no_corrige_nada(linea):
    """Lo que se escribiría es lo que se lee en el dictado: ni comillas ni notas.
    Las dos últimas: unas excepciones que no protegerían nunca nada."""
    assert transcribir.leer_pares([linea]) == ([], [linea])


def test_los_pares_de_base_se_entienden_todos_y_sus_destinos_estan_en_el_glosario():
    pares, mal = transcribir.leer_pares(transcribir.PARES_BASE)
    assert len(pares) == len(transcribir.PARES_BASE) and mal == []
    assert {p.bien for p in pares} <= set(transcribir.GLOSARIO_BASE)


def test_el_plural_de_unas_siglas_va_en_su_mismo_par_y_el_de_una_palabra_no():
    pares, _ = transcribir.leer_pares(["MSP → MCP", "Gira → Jira"])
    assert transcribir.aplicar_pares("los MSPs y las Giras", pares) == ("los MCPs y las Giras", 1)


def test_una_linea_propia_para_el_plural_manda_sobre_la_de_las_siglas():
    pares, _ = transcribir.leer_pares(["MSP → MCP", "MSPs → proveedores"])
    assert transcribir.aplicar_pares("MSP MSPs", pares) == ("MCP proveedores", 2)


# ── de dónde salen ───────────────────────────────────────────────────────────

def test_la_base_ampliada_cabe_entera_en_el_tope(casa):
    g = transcribir.glosario()
    assert {"MCP", "Kiro", "Jira", "AWS", "Lambda", "Ollama"} <= set(g["terminos_lista"])
    assert not g["recortado"] and "→" not in g["texto"]
    assert [p.mal for p in g["pares"]] == ["Cloud", "MSP", "Quiro", "Gira", "Tilescale"]


def test_un_glosario_guardado_sin_pares_manda_lo_mismo_a_whisper_y_corrige_con_los_de_base(casa):
    transcribir.ruta_glosario().write_text("Cometa\n")
    g = transcribir.glosario()
    assert g["texto"] == "Cometa, Proyecto Uno."
    assert g["pares"] == transcribir.leer_pares(transcribir.PARES_BASE)[0]


def test_de_una_linea_de_par_solo_su_destino_va_a_whisper(casa):
    transcribir.ruta_glosario().write_text("Cometa\nZeta → Ceta !Zeta Jones\nPulsar\n")
    g = transcribir.glosario()
    assert g["terminos_lista"] == ["Cometa", "Ceta", "Pulsar", "Proyecto Uno"]
    assert "Zeta" not in g["texto"] and "Jones" not in g["texto"]
    assert transcribir.aplicar_pares("Zeta y Cloud", g["pares"]) == ("Ceta y Claude", 2)   # se suma a los de base


def test_un_par_del_archivo_sustituye_al_de_base_y_uno_a_si_mismo_lo_apaga(casa):
    transcribir.ruta_glosario().write_text("Cloud → Nube\nMSP → MSP\n")
    pares = transcribir.glosario()["pares"]
    assert transcribir.aplicar_pares("Cloud MSP MSPs Quiro", pares) == ("Nube MSP MSPs Kiro", 2)


def test_apagar_solo_el_plural_deja_el_singular_corrigiendo(casa, capsys):
    transcribir.ruta_glosario().write_text("MSPs → MSPs\n")
    assert transcribir.aplicar_pares("MSP MSPs", transcribir.glosario()["pares"]) == ("MCP MSPs", 1)
    from hub import banco_dictado
    assert banco_dictado.main(["glosario"]) == 0
    assert "MSPs: se deja como sale" in capsys.readouterr().out


def test_una_linea_de_par_mal_escrita_no_llega_a_whisper_y_se_cuenta(casa, capsys):
    transcribir.ruta_glosario().write_text("Cometa\nZeta →\n")
    g = transcribir.glosario()
    assert g["terminos_lista"] == ["Cometa", "Proyecto Uno"] and g["pares_mal"] == ["Zeta →"]
    from hub import banco_dictado
    assert banco_dictado.main(["glosario"]) == 0
    salida = capsys.readouterr().out
    assert "Zeta →" in salida and "no entiendo" in salida and "Cloud → Claude" in salida


def test_sembrar_ensena_los_pares_de_base_sin_cambiar_lo_que_ya_hacian(casa):
    antes = transcribir.glosario()
    assert transcribir.sembrar_glosario()
    assert "Cloud → Claude" in transcribir.ruta_glosario().read_text()
    despues = transcribir.glosario()
    assert despues["texto"] == antes["texto"] and despues["pares"] == antes["pares"]


# ── en el dictado ────────────────────────────────────────────────────────────

@pytest.fixture
def oye(casa, monkeypatch):
    """El dictado con un Whisper que siempre oye lo mismo."""
    monkeypatch.setattr(transcribir, "_python_del_servidor", lambda aj: "")
    monkeypatch.setattr(transcribir, "eleccion", lambda: "small")
    monkeypatch.setattr(transcribir, "_servidor", lambda *a, **k: "Dile a Cloud que mire el MSP.")


def test_el_dictado_sale_corregido_y_el_registro_solo_lleva_cuantas(oye):
    medidas: dict = {}
    assert transcribir.dictado(b"x", "a.webm", medidas=medidas) == "Dile a Claude que mire el MCP."
    assert medidas["pares"] == 2
    linea = transcribir.linea_de_medidas(medidas)
    assert " pares=2 " in linea and "Clou" not in linea and "Claude" not in linea and "MCP" not in linea


@pytest.mark.parametrize("como", [{"usar_glosario": False}, {"idioma": "en"}])
def test_la_voz_de_otra_persona_y_el_ingles_salen_sin_corregir(oye, como):
    medidas: dict = {}
    assert transcribir.dictado(b"x", "a.webm", medidas=medidas, **como) == "Dile a Cloud que mire el MSP."
    assert "pares" not in medidas and " pares=- " in transcribir.linea_de_medidas(medidas)


def test_por_el_camino_frio_y_con_otro_transcriptor_tambien_se_corrige(casa, monkeypatch):
    eco = [sys.executable, "-c", "print('Dile a Cloud.')", "{audio}"]
    monkeypatch.setattr(transcribir, "_ajustes", lambda: {"transcripcion": {"comando": eco}})
    medidas: dict = {}
    assert transcribir.dictado(b"x", "a.webm", medidas=medidas) == "Dile a Claude."
    assert medidas["camino"] == "declarado" and medidas["pares"] == 1
