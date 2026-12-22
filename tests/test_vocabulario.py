"""El vocabulario del dictado: contar palabras sin guardar lo dictado (C-0594, entrega 3, decisión 518).

Lo que se vigila: que a la base no llegue nada con lo que rehacer una frase ni
nada con pinta de llave, que contar no pueda romper ni frenar un dictado, y que
nada entre en el glosario sin que el dueño lo acepte. Las llaves son inventadas.
"""

from __future__ import annotations

import os
import random
import re
import sqlite3
import stat
import string
from pathlib import Path

import pytest

from hub import config, registry, transcribir, vocabulario


@pytest.fixture
def casa(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HUB_HOME", tmp_path / "h")
    monkeypatch.setattr(registry, "nombres_activos", lambda: ["Huerto urbano"])
    (tmp_path / "h" / "voz").mkdir(parents=True)
    return tmp_path / "h" / "voz"


def _dicta(texto: str, veces: int = 3) -> None:
    for _ in range(veces):
        vocabulario.apuntar(texto)


def _propuestas() -> list[tuple[str, str]]:
    return [(c["palabra"], c["propuesta"]) for c in vocabulario.candidatos()]


# ── qué se cuenta ────────────────────────────────────────────────────────────

def test_cuenta_lo_que_no_es_espanol_corriente_y_nada_mas():
    contadas = vocabulario.palabras(
        "Quiero que mires el proyecto y coordines con el proveedor, que lean y crean. Abre Postgres con kubectl, y después el script de GitHub. "
        "Luego Postgres otra vez; el PVC está lleno.")
    assert contadas == {"Postgres": 2, "kubectl": 1, "script": 1, "GitHub": 1, "PVC": 1}


def test_la_mayuscula_que_empieza_una_frase_no_cuenta_y_el_plural_de_unas_siglas_va_con_ellas():
    assert vocabulario.palabras("Mañana lo vemos. ¿Puedes? Marte está lejos.") == {}
    assert vocabulario.palabras("El transporte del club claro que llega, y gracias por el psicólogo de las ocho.") == {}
    assert vocabulario.palabras("Hay dos PVCs y un PVC.") == {"PVC": 2}


# ── lo que no puede llegar a la base ─────────────────────────────────────────

LLAVES = [
    "sk-ant-api03-Qw7eRt9yUi2oPa5sDf8gHj1kLz", "ghp_a1B2c3D4e5F6g7H8i9J0k1L2m3N4", "AKIAQWERTYUIOPASDFGH",
    "AIzaSyQwertyuiopasdfghjklzxcvbnmQWER", "xoxb-1234567890-abcdefghij", "Tr0ub4dor", "hunter2", "4f9a2c7e",
    "https://ejemplo.test/Token/Kwyjibo", "www.kwyjibo.test", "kwyjibo@ejemplo.test", "/home/kwyjibo/Kwyjibo",
    r"C:\Kwyjibo", "~/kwyjibo", "KWYJIBO_TOKEN", "kwyjibo=Kwyjibo", "555-12-34", "kwyj-ibok-wyji", "+525512345678",
    "Kwyjibokwyjibokwyjibokwyjibo", "XkQzRtVbNmLp", "qzxkwvtrpl", "KQJXZWVBNM", "aBcDeFgHiJ",
]


@pytest.mark.parametrize("llave", LLAVES)
def test_lo_que_tiene_pinta_de_llave_o_de_dato_no_se_cuenta_ni_a_trozos(llave):
    assert vocabulario.palabras(f"Pon esto: {llave} en el archivo, y sigue con {llave}.") == {}


@pytest.mark.parametrize("frase", [
    "La contraseña es Perro Wombat Kiwi. Y el usuario, Wendy.", "Mi clave: Wombat Kiwi", "El token es Wombat.",
    "password Wombat, y ya", "Te dicto el PIN. Wombat Kiwi.", "la llave de la API es Wombat",
    "La passphrase es Wombat Kiwi", "la frase semilla empieza por Wombat", "la contra es Wombat",
    "el código de acceso, Wombat", "el codigo de verificación es Wombat", "El NIP. Wombat", "el usuario es Wombat",
    "Authorization Bearer Wombat", "credenciales de Wombat", "sk-ant-api03-Qw7eRt9yUi2oPa5sDf8gHj1kLz y Wombat",
    # Antes, mucho después y con saltos de línea.
    "Mira Wombat. Luego otra cosa. Y otra. Ésa es la contraseña.",
    "Te dicto la clave.\n\nEspera.\n\nUn momento.\n\nWombat Kiwi",
])
def test_un_dictado_que_anuncia_un_secreto_no_cuenta_nada(frase):
    """Un secreto dicho en prosa no tiene forma de llave: se descarta el dictado entero."""
    assert vocabulario.palabras(frase) == {}


@pytest.mark.parametrize("dicho", [
    "Pon KWZX RTPL QMNB VCXZ ahí.", "Pon kwzx rtpl qmnb vcxz ahí.", "Pon KWZX, RTPL, QMNB, VCXZ.",
    "Pon KWZX. RTPL. QMNB. VCXZ.", "Pon KWZX\nRTPL\nQMNB", "Pon 4F9A KWZX 77TR ahí.", "Es K W Z X RTPL.",
    "Pon abcd efgh ijkl mnop ahí.",
])
def test_una_llave_dictada_en_trozos_no_se_cuenta(dicho):
    assert vocabulario.palabras(dicho) == {}


@pytest.mark.parametrize("dicho", [
    "Escribe a kwyjibo @ejemplo.test hoy", "Escribe a kwyjibo@ ejemplo.test", "Escribe a kwyjibo @ ejemplo .test",
    "Entra en https:// kwyjibo .test y mira", "Entra en https: // kwyjibo . test / kwyjibas y mira",
    "Escribe a kwyjibo arroba ejemplo punto test", "Entra en www. kwyjibo .test", "Está en /srv/ kwyjibo / kwyjibas",
    "Se llama kwyjibo guion bajo kwyjibas",
])
def test_un_correo_o_una_direccion_con_espacios_no_deja_sus_trozos(dicho):
    assert not [p for p in vocabulario.palabras(dicho) if "wyjib" in p]


def test_una_llave_al_azar_de_solo_letras_casi_nunca_pasa():
    """La red de patrones no es una garantía (regla 22): se mide cuánto deja pasar.
    Desde 12 letras; de 8 a 10 pasa cerca de un tercio, que no se distingue de una palabra inglesa."""
    azar = random.Random(594)
    llaves = ["".join(azar.choice(letras) for _ in range(n)) for letras in (string.ascii_letters, string.ascii_lowercase)
              for n in (12, 16, 20, 24) for _ in range(500)]
    pasan = [k for k in llaves if vocabulario.palabras(f"Pon {k} ahí.")]
    assert len(pasan) / len(llaves) < 0.02


def _todo_lo_escrito(casa) -> bytes:
    return b"".join(a.read_bytes() for a in sorted(casa.iterdir()) if a.is_file())


def test_hasta_el_tercer_dictado_ninguna_palabra_queda_legible(casa):
    """Lo dicho una o dos veces sólo existe como huella con clave: una llave no se repite."""
    for n in (1, 2, 3):
        vocabulario.apuntar("Sube el Zorzal con kubectl a la sala y avisa a Beatriz.")
        escrito = _todo_lo_escrito(casa)
        for palabra in (b"Zorzal", b"kubectl", b"Beatriz"):
            assert (palabra in escrito) is (n == 3), (palabra, n)
        assert b"Sube" not in escrito and b"sala" not in escrito
    assert [c["dictados"] for c in vocabulario.candidatos()] == [3, 3, 3]
    with sqlite3.connect(casa / "vocabulario.db") as con:
        assert con.execute("SELECT COUNT(*) FROM recuento").fetchone() == (0,)   # y su huella se va


def test_la_huella_no_se_puede_rehacer_sin_la_clave_y_nada_dice_la_hora_ni_el_orden(casa):
    import hashlib
    vocabulario.apuntar("Sube el Zorzal con kubectl.")
    assert len((casa / "vocabulario.clave").read_bytes()) == 32
    for archivo in ("vocabulario.db", "vocabulario.clave"):
        assert stat.S_IMODE((casa / archivo).stat().st_mode) == 0o600
    with sqlite3.connect(casa / "vocabulario.db") as con:
        filas = con.execute("SELECT huella, primera, ultima FROM recuento").fetchall()
        for tabla in ("recuento", "palabra"):
            with pytest.raises(sqlite3.OperationalError):
                con.execute(f"SELECT rowid FROM {tabla}")      # el orden de llegada no existe
    assert len(filas) == 2 and all(re.fullmatch(r"\d{4}-\d\d-\d\d", f[1]) and f[1] == f[2] for f in filas)
    assert hashlib.sha256(b"Zorzal").hexdigest() not in {f[0] for f in filas}


def test_perder_la_clave_solo_reinicia_los_recuentos(casa):
    _dicta("Mira el Wombat.", 2)
    (casa / "vocabulario.clave").unlink()
    _dicta("Mira el Wombat.", 2)
    assert _propuestas() == []
    _dicta("Mira el Wombat.", 1)
    assert _propuestas() == [("Wombat", "")]


def test_una_base_que_ya_existia_abierta_a_todos_se_cierra(casa):
    vocabulario.apuntar("Mira el Wombat.")
    (casa / "vocabulario.db").chmod(0o644)
    vocabulario.apuntar("Mira el Wombat.")
    assert stat.S_IMODE((casa / "vocabulario.db").stat().st_mode) == 0o600


def test_lo_que_se_oyo_una_vez_y_no_volvio_se_olvida(casa, monkeypatch):
    monkeypatch.setattr(vocabulario, "_hoy", lambda: "2026-01-10")
    _dicta("Mira el Zorzal.", 1)
    _dicta("Mira el Wombat.", 3)
    monkeypatch.setattr(vocabulario, "_hoy", lambda: "2026-06-10")
    _dicta("Mira el Kakapo.", 1)
    with sqlite3.connect(casa / "vocabulario.db") as con:
        assert con.execute("SELECT primera FROM recuento").fetchall() == [("2026-06-10",)]
        assert con.execute("SELECT palabra FROM palabra").fetchall() == [("Wombat",)]


# ── qué se propone ───────────────────────────────────────────────────────────

def test_hacen_falta_tres_dictados_distintos_no_tres_veces_en_uno(casa):
    _dicta("El Wombat, otro Wombat y otro Wombat.", 2)
    assert _propuestas() == []
    _dicta("Y un Wombat más.", 1)
    assert vocabulario.candidatos() == [{"palabra": "Wombat", "propuesta": "", "veces": 7, "dictados": 3}]


@pytest.mark.parametrize("oido, propuesta", [
    ("Claud", "Claude"), ("Cloude", "Claude"), ("MCB", "MCP"), ("Olama", "Ollama"), ("Taylscale", "Tailscale"),
    ("Kodex", "Codex"), ("Wisper", "Whisper"), ("Jason", "JSON"), ("Uerto", "Huerto"),
])
def test_lo_que_suena_como_algo_conocido_se_propone_como_correccion(casa, oido, propuesta):
    _dicta(f"Mira el {oido} de hoy.")
    assert _propuestas() == [(oido, propuesta)]


@pytest.mark.parametrize("oido", ["URL", "Opus", "opus", "Postgres", "tests", "Dockers", "Claude", "AWS", "Beatriz"])
def test_lo_conocido_no_se_propone_y_lo_que_no_se_parece_no_se_empareja(casa, oido):
    _dicta(f"Mira el {oido} de hoy.")
    assert all(p == "" for _, p in _propuestas())
    if oido in ("Opus", "opus", "tests", "Dockers", "Claude", "AWS"):
        assert _propuestas() == []


def test_entre_dos_que_se_confunden_gana_la_que_mas_se_repite(casa):
    _dicta("Entra en Grafana.", 9)
    _dicta("Entra en Grafena.", 3)
    assert _propuestas() == [("Grafana", ""), ("Grafena", "Grafana")]


def test_lo_que_ya_corrige_un_par_no_se_propone(casa):
    _dicta("Está en Google Cloud y es un proveedor MSP.")
    assert _propuestas() == [("Google", "")]      # «Cloud» y «MSP», no


def test_sin_base_no_hay_candidatos_y_mirar_no_la_crea(casa):
    assert vocabulario.candidatos() == [] and not (casa / "vocabulario.db").exists()


# ── decidir ──────────────────────────────────────────────────────────────────

def test_aceptar_un_termino_no_deja_sin_los_de_base(casa):
    antes = transcribir.glosario()
    _dicta("Entra en Grafana.")
    vocabulario.decidir("Grafana", "", "aceptada")
    g = transcribir.glosario()
    assert set(transcribir.GLOSARIO_BASE) < set(g["terminos_lista"]) and "Grafana" in g["terminos_lista"]
    assert g["pares"] == antes["pares"] and _propuestas() == []
    assert "sin «+»" in transcribir.ruta_glosario().read_text()    # quien lo abra a mano, avisado
    assert stat.S_IMODE(transcribir.ruta_glosario().stat().st_mode) == 0o600


def test_aceptar_una_correccion_la_aplica_el_siguiente_dictado(casa):
    _dicta("Dile a Cloude que mire.")
    vocabulario.decidir("Cloude", "Claude", "aceptada")
    g = transcribir.glosario()
    assert transcribir.aplicar_pares("Dile a Cloude.", g["pares"]) == ("Dile a Claude.", 1)
    assert g["texto"] == transcribir._componer(None, ["Huerto urbano"])["texto"] and _propuestas() == []


def test_descartar_no_vuelve_a_proponerlo_ni_toca_el_glosario(casa):
    _dicta("Mira el MCB.")
    vocabulario.decidir("MCB", "MCP", "descartada")
    _dicta("Mira el MCB.", 5)
    assert _propuestas() == [] and not transcribir.ruta_glosario().exists()
    # Lo que descartó no queda legible en ningún sitio, tampoco en el registro.
    assert b"MCB" not in _todo_lo_escrito(casa) and vocabulario.decisiones()[0]["palabra"] == ""


def test_lo_decidido_queda_apuntado_con_quien_y_cuando(casa):
    _dicta("Mira el MCB y Grafana.")
    vocabulario.decidir("MCB", "MCP", "descartada")
    vocabulario.decidir("Grafana", "", "aceptada")
    ultima, primera = vocabulario.decisiones()
    assert (primera["palabra"], primera["propuesta"], primera["que"], primera["quien"]) == (
        "", "", "descartada", "dueno")
    assert ultima["palabra"] == "Grafana" and ultima["cuando"].endswith("+00:00")


@pytest.mark.parametrize("palabra, propuesta, que", [
    ("MCB", "Otra", "aceptada"), ("Inventada", "", "aceptada"), ("MCB\nCloud", "MCP", "aceptada"), ("MCB", "MCP", "quizá"),
])
def test_solo_se_decide_lo_que_se_estaba_ensenando(casa, palabra, propuesta, que):
    _dicta("Mira el MCB.")
    with pytest.raises(ValueError):
        vocabulario.decidir(palabra, propuesta, que)
    assert not transcribir.ruta_glosario().exists() and vocabulario.decisiones() == []


def test_si_el_glosario_no_se_puede_escribir_no_queda_como_aceptada(casa):
    transcribir.ruta_glosario().write_bytes("Árbol\n".encode("latin-1"))
    _dicta("Entra en Grafana.")
    with pytest.raises(ValueError, match="glosario.txt"):
        vocabulario.decidir("Grafana", "", "aceptada")
    assert _propuestas() == [("Grafana", "")]
    assert transcribir.ruta_glosario().read_bytes() == "Árbol\n".encode("latin-1")


def test_con_la_base_ocupada_no_se_escribe_el_glosario_y_se_puede_repetir(casa, monkeypatch):
    monkeypatch.setattr(vocabulario, "ESPERA_DECIDIR_S", 0.05)
    _dicta("Entra en Grafana.")
    otra = sqlite3.connect(casa / "vocabulario.db", isolation_level=None)
    otra.execute("BEGIN IMMEDIATE")
    with pytest.raises(ValueError, match="ocupad"):
        vocabulario.decidir("Grafana", "", "aceptada")
    assert not transcribir.ruta_glosario().exists()
    otra.execute("ROLLBACK")
    otra.close()
    vocabulario.decidir("Grafana", "", "aceptada")
    assert "+ Grafana" in transcribir.ruta_glosario().read_text()


def test_con_alguien_leyendo_la_base_nunca_queda_la_linea_escrita_y_dicho_que_no(casa, monkeypatch):
    """Una lectura abierta no deja cerrar la transacción: tiene que saberse antes de escribir el glosario."""
    monkeypatch.setattr(vocabulario, "ESPERA_DECIDIR_S", 0.05)
    _dicta("Entra en Grafana.")
    lector = sqlite3.connect(casa / "vocabulario.db", isolation_level=None)
    lector.execute("BEGIN")
    lector.execute("SELECT * FROM palabra").fetchone()
    try:
        vocabulario.decidir("Grafana", "", "aceptada")
        guardada = True
    except ValueError:
        guardada = False
    lector.close()
    assert transcribir.ruta_glosario().exists() is guardada
    assert len(vocabulario.decisiones()) == guardada


def test_si_falla_al_cerrar_con_la_linea_ya_escrita_no_dice_que_no_se_guardo(casa, monkeypatch, capsys):
    """Un disco lleno en el último paso: la línea ya vale, y no se vuelve a proponer."""
    import contextlib
    _dicta("Entra en Grafana.")
    abrir = vocabulario._abrir

    class Falla:
        def __init__(self, con):
            self.con = con

        def execute(self, orden, *a):
            if orden == "COMMIT":
                raise sqlite3.OperationalError("disk is full")
            return self.con.execute(orden, *a)

    @contextlib.contextmanager
    def con_fallo(espera):
        with abrir(espera) as con:
            yield Falla(con)
    monkeypatch.setattr(vocabulario, "_abrir", con_fallo)
    assert vocabulario.decidir("Grafana", "", "aceptada") == []
    assert "+ Grafana" in transcribir.ruta_glosario().read_text() and _propuestas() == []
    assert "sin apuntar" in capsys.readouterr().err


def test_dos_peticiones_a_la_vez_dejan_una_decision(casa, monkeypatch):
    import threading
    _dicta("Entra en Grafana.")
    original, juntas, salidas = transcribir.anadir_al_glosario, threading.Barrier(2), []

    def despacio(linea):
        import time
        time.sleep(0.2)
        return original(linea)
    monkeypatch.setattr(transcribir, "anadir_al_glosario", despacio)

    def pulsar():
        juntas.wait()
        try:
            vocabulario.decidir("Grafana", "", "aceptada")
            salidas.append("ok")
        except ValueError as exc:
            salidas.append(str(exc))
    hilos = [threading.Thread(target=pulsar) for _ in range(2)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert sorted(salidas) == ["esa palabra ya no está por revisar", "ok"]
    assert len(vocabulario.decisiones()) == 1
    assert transcribir.ruta_glosario().read_text().count("+ Grafana") == 1


def test_solo_deciden_la_pantalla_y_el_juez():
    """Nada se acepta por otro camino (regla 3): ni un ciclo, ni el MCP, ni el chat."""
    raiz = Path(vocabulario.__file__).parent
    quien = {str(p.relative_to(raiz)) for p in raiz.rglob("*.py")
             if re.search(r"vocabulario\.decidir\(|anadir_al_glosario\(", p.read_text(encoding="utf-8"))}
    assert quien == {"web.py", "vocabulario.py", "transcribir.py", "secretario/juez_vocabulario.py"}


# ── desde el dictado ─────────────────────────────────────────────────────────

@pytest.fixture
def oye(casa, monkeypatch):
    monkeypatch.setattr(transcribir, "_python_del_servidor", lambda aj: "")
    monkeypatch.setattr(transcribir, "eleccion", lambda: "small")
    monkeypatch.setattr(transcribir, "_servidor", lambda *a, **k: "Dile a Cloud que abra Grafana.")


def test_el_dictado_cuenta_lo_que_queda_despues_de_corregir_y_dice_cuanto_tardo(oye, casa):
    medidas: dict = {}
    for _ in range(3):
        assert transcribir.dictado(b"x", "a.webm", medidas=medidas) == "Dile a Claude que abra Grafana."
    with sqlite3.connect(casa / "vocabulario.db") as con:
        assert {f[0] for f in con.execute("SELECT palabra FROM palabra")} == {"Claude", "Grafana"}
    linea = transcribir.linea_de_medidas(medidas)
    assert re.search(r" ms_vocabulario=\d+ ", linea) and "Grafana" not in linea


@pytest.mark.parametrize("como", [{"usar_glosario": False}, {"idioma": "en"}])
def test_la_voz_de_otra_persona_no_se_cuenta(oye, casa, monkeypatch, como):
    monkeypatch.setattr(vocabulario, "apuntar", lambda t: pytest.fail("contó palabras"))
    transcribir.dictado(b"x", "a.webm", **como)
    assert not (casa / "vocabulario.clave").exists()


def test_una_base_rota_no_rompe_el_dictado_y_se_dice_sin_lo_dictado(oye, casa, capsys):
    (casa / "vocabulario.db").write_bytes(b"esto no es una base de datos, " * 50)
    assert transcribir.dictado(b"x", "a.webm") == "Dile a Claude que abra Grafana."
    dicho = capsys.readouterr().err
    assert "[voz] no se pudo contar el vocabulario" in dicho and "Grafana" not in dicho
    assert not list(casa.glob("*.webm"))


def test_una_base_ocupada_no_hace_esperar_al_dictado(oye, casa, capsys):
    import time
    vocabulario.apuntar("Mira el Wombat.")
    otra = sqlite3.connect(casa / "vocabulario.db", isolation_level=None)
    otra.execute("BEGIN IMMEDIATE")
    t0 = time.perf_counter()
    assert transcribir.dictado(b"x", "a.webm")
    otra.close()
    dicho = capsys.readouterr().err
    assert time.perf_counter() - t0 < 1 and "no se pudo contar" in dicho
    assert "no se pudo registrar" not in dicho   # no se la espera dos veces


# ── la web ───────────────────────────────────────────────────────────────────

CASA = {"Origin": "http://127.0.0.1:8787"}


@pytest.fixture
def cliente(casa):
    from fastapi.testclient import TestClient

    from hub import web
    return TestClient(web.app, base_url="http://127.0.0.1:8787")


def test_el_menu_pide_los_candidatos_y_decide_uno(cliente):
    _dicta("Mira el MCB y Grafana.")
    r = cliente.get("/api/voz/vocabulario").json()
    assert {(c["palabra"], c["propuesta"]) for c in r["candidatos"]} == {("MCB", "MCP"), ("Grafana", "")}
    r = cliente.post("/api/voz/vocabulario", headers=CASA,
                     data={"palabra": "MCB", "propuesta": "MCP", "que": "aceptada"}).json()
    assert r["ok"] and [c["palabra"] for c in r["candidatos"]] == ["Grafana"]
    otra = cliente.post("/api/voz/vocabulario", headers=CASA,
                        data={"palabra": "MCB", "propuesta": "MCP", "que": "aceptada"}).json()
    assert not otra["ok"] and "ya no está" in otra["error"]
    assert transcribir.ruta_glosario().read_text().count("MCB → MCP") == 1


def test_otro_origen_no_decide_nada(cliente):
    _dicta("Mira el MCB.")
    r = cliente.post("/api/voz/vocabulario", headers={"Origin": "https://malo.example"},
                     data={"palabra": "MCB", "propuesta": "MCP", "que": "aceptada"})
    assert r.status_code == 403 and _propuestas() == [("MCB", "MCP")]


def test_al_aceptar_se_dice_que_nombres_dejan_de_caber(cliente, monkeypatch):
    monkeypatch.setattr(registry, "nombres_activos", lambda: ["Huerto urbano", "x" * 57])
    assert "x" * 57 in transcribir.glosario()["terminos_lista"]
    _dicta("Entra en Grafana.")
    r = cliente.post("/api/voz/vocabulario", headers=CASA, data={"palabra": "Grafana", "que": "aceptada"}).json()
    assert r["ok"] and "x" * 57 in r["aviso"]


@pytest.mark.parametrize("habia", [None, "Zeta → Ceta\n+ Cometa\n", "+ Cometa"])
def test_si_la_escritura_del_glosario_se_corta_a_medias_queda_como_estaba(casa, monkeypatch, habia):
    """Media línea («Clou») sería un término suelto, y uno suelto sustituye la base."""
    ruta = transcribir.ruta_glosario()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    if habia is not None:
        ruta.write_text(habia)
    _dicta("Hoy toca Grafana otra vez")
    de_verdad, veces = os.write, []

    def se_llena(fd, datos):
        veces.append(1)
        if len(veces) > 1:
            raise OSError(28, "No space left on device")
        return de_verdad(fd, bytes(datos)[:4])

    with monkeypatch.context() as m:
        m.setattr(os, "write", se_llena)
        with pytest.raises(OSError):
            vocabulario.decidir("Grafana", "", "aceptada")
    assert (ruta.read_text() if ruta.exists() else None) == habia
    assert vocabulario.decisiones() == []
    assert vocabulario.decidir("Grafana", "", "aceptada") == [], "con sitio, se puede repetir"


def test_una_clave_que_estaba_abierta_a_todos_se_cierra(casa):
    _dicta("Hoy toca Grafana otra vez", 1)
    clave = vocabulario.ruta().with_suffix(".clave")
    antes = clave.read_bytes()
    clave.chmod(0o644)
    _dicta("Hoy toca Grafana otra vez", 1)
    assert clave.stat().st_mode & 0o777 == 0o600 and clave.read_bytes() == antes


# ── el registro de dictados: sin una palabra de lo dicho (decisión 521) ──────

SECRETO = "La contraseña del Grafana es Zanahoria"


def test_cada_dictado_que_sale_bien_deja_una_fila_sin_lo_dicho(oye, casa, monkeypatch):
    def servidor(ruta, python, idioma, medidas, glosario):
        medidas.update(modelo="large-v3-turbo", s_audio=3.2)
        return "Dile a Cloud que abra Grafana."
    monkeypatch.setattr(transcribir, "_servidor", servidor)
    transcribir.dictado(b"x", "a.webm", medidas={"origen": "terminal"})
    monkeypatch.setattr(transcribir, "_servidor", lambda *a: SECRETO)
    transcribir.dictado(b"x", "a.webm", medidas={"origen": "secretario"})
    segundo, primero = vocabulario.dictados()
    assert primero.pop("cuando") and primero == {
        "origen": "terminal", "s_audio": 3.2, "palabras": 6, "pares": 1, "modelo": "large-v3-turbo"}
    # Uno que anuncia un secreto cuenta igual: la fila no lleva contenido.
    assert segundo.pop("cuando") and segundo == {
        "origen": "secretario", "s_audio": None, "palabras": 6, "pares": 0, "modelo": None}
    todo = b"".join(p.read_bytes() for p in casa.glob("vocabulario.db*")).lower()
    for dicho in ("claude", "cloud", "grafana", "contrase", "zanahoria", "dile"):
        assert dicho.encode() not in todo, dicho


def test_el_registro_no_acepta_el_texto():
    """Sólo recibe números y nombres cerrados: el texto no tiene por dónde entrar."""
    import inspect
    assert set(inspect.signature(vocabulario.registrar_dictado).parameters) == {
        "origen", "palabras", "s_audio", "pares", "modelo"}


def test_dictar_en_ingles_se_registra_y_el_audio_de_otra_persona_no(oye):
    transcribir.dictado(b"x", "a.webm", "en", {"origen": "secretario"})
    transcribir.dictado(b"x", "a.webm", medidas={"origen": "estudio"}, usar_glosario=False)
    [uno] = vocabulario.dictados()
    assert uno["origen"] == "secretario" and uno["pares"] is None, "en inglés no hay correcciones"


def test_lo_que_no_se_entendio_no_deja_fila(oye, monkeypatch):
    monkeypatch.setattr(transcribir, "_servidor", lambda *a: "Gracias por ver el video.")
    with pytest.raises(transcribir.NoSeEntendio):
        transcribir.dictado(b"x", "a.webm")
    assert vocabulario.dictados() == []


@pytest.mark.parametrize("fallo", [sqlite3.OperationalError("database is locked"), OSError(28, "sin sitio"),
                                   ValueError("Grafana"), RuntimeError("Grafana")])
def test_si_el_registro_falla_el_dictado_sale_igual_y_se_dice_sin_lo_dictado(oye, casa, monkeypatch, capsys, fallo):
    def rompe(**_):
        raise fallo
    monkeypatch.setattr(vocabulario, "registrar_dictado", rompe)
    assert transcribir.dictado(b"x", "a.webm") == "Dile a Claude que abra Grafana."
    dicho = capsys.readouterr().err
    assert "[voz] no se pudo registrar el dictado" in dicho and "Grafana" not in dicho
    assert not list(casa.glob("*.webm"))


def test_una_base_de_antes_del_registro_se_lee_callada_y_gana_su_tabla_sin_perder_nada(casa, capsys):
    _dicta("Mira Grafana otra vez")
    assert vocabulario.dictados() == [] and capsys.readouterr().err == ""
    vocabulario.registrar_dictado(origen="terminal", palabras=4)
    vocabulario.registrar_dictado(origen="tablero", palabras=5)
    assert [d["palabras"] for d in vocabulario.dictados()] == [5, 4]
    assert [d["palabras"] for d in vocabulario.dictados(1)] == [5]
    assert _propuestas() == [("Grafana", "")]
    assert stat.S_IMODE(os.stat(casa / "vocabulario.db").st_mode) == 0o600


def test_un_origen_que_no_es_de_la_lista_queda_como_desconocido(casa):
    vocabulario.registrar_dictado(origen="<b>lo que dije</b>", palabras=4)
    assert vocabulario.dictados()[0]["origen"] == "desconocido"


def test_la_orden_dictados_los_ensena(casa, capsys):
    assert vocabulario.main(["dictados"]) == 0
    assert "ningún dictado" in capsys.readouterr().out
    vocabulario.registrar_dictado(origen="terminal", palabras=34, s_audio=12.44, pares=2, modelo="small")
    vocabulario.main(["dictados"])
    linea = capsys.readouterr().out
    assert "terminal" in linea and "34 palabras" in linea and "12.4 s" in linea and "2 corregidas" in linea


def test_la_orden_dictados_los_ensena_todos(casa, capsys):
    for i in range(205):
        vocabulario.registrar_dictado(origen="terminal", palabras=i)
    vocabulario.main(["dictados"])
    assert len(capsys.readouterr().out.splitlines()) == 205
