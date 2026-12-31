"""«Voy a jugar»: deja sitio al juego y se quita solo al cerrarlo (C-0615, 538)."""

from __future__ import annotations

import os
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from hub import cupo, db, juego, maquina, procesos, recursos, reparto, vigilancia, web

GB = 1024
INICIO = datetime.now(timezone.utc).replace(microsecond=0)


@pytest.fixture
def pc(con, tmp_path, monkeypatch):
    """Una PC de 63 GB y un reloj que se mueve a mano. `ve(…)`, una medida un minuto después."""
    monkeypatch.setattr(maquina, "_meminfo", lambda: {"MemTotal": 47.0, "MemAvailable": 43.0})
    monkeypatch.setattr(os, "cpu_count", lambda: 24)
    monkeypatch.setattr(maquina, "en_wsl", lambda: True)
    monkeypatch.setattr(vigilancia, "_fino", lambda: False)
    hoy = {"t": INICIO}

    class Reloj(datetime):
        @classmethod
        def now(cls, tz=None):
            return hoy["t"]
    monkeypatch.setattr(juego, "datetime", Reloj)
    monkeypatch.setattr(juego, "ahora", lambda: hoy["t"].isoformat())
    monkeypatch.setattr(maquina, "ahora", lambda: hoy["t"].isoformat())
    monkeypatch.setattr(juego.time, "time", lambda: hoy["t"].timestamp())

    class Pc:
        def pasa(self, minutos=1.0):
            hoy["t"] += timedelta(minutes=minutos)

        def memoria(self, libre=21):
            maquina._guardar(con, [maquina.Medida(f"win.{k}", v * GB) for k, v in (("ram_total", 63), ("ram_libre", libre), ("ram_vm", 10))])

        def ve(self, *quien, minutos=1.0, libre=21):
            """`quien`: (pid, nombre, arranque, mb). Sin nadie: se miró y no hay juego."""
            self.pasa(minutos)
            self.memoria(libre)
            pid, nombre, arranque, mb = (*quien, *(0, "", 100, 6 * GB)[len(quien):])
            maquina._guardar(con, [maquina.Medida("win.juego", float(pid), texto=f"{arranque}|{mb}|{nombre}" if pid else "")])
            return juego.repasar(con)

        def puesto(self):
            return juego.estado(con)["puesto"]
    x = Pc()
    x.memoria()
    return x


def test_se_quita_solo_a_los_cinco_minutos_de_cerrarlo(con, pc):
    juego.poner(con, True)
    assert pc.ve(7, "javaw") == "" and not pc.puesto()["sigue"], "una vez puede ser un vídeo"
    pc.ve(7, "javaw")
    assert pc.puesto()["sigue"] == "Minecraft (Java)" and juego.que_mirar(con) == (7, 100)
    assert [pc.ve() for _ in range(5)] == [""] * 5 and pc.puesto()["cerrado"]
    assert "se cerró" in pc.ve() and pc.puesto() is None and juego.que_mirar(con) is None


def test_no_saber_no_es_haber_cerrado(con, pc):
    juego.poner(con, True)
    pc.ve(7, "javaw"), pc.ve(7, "javaw")
    for _ in range(20):         # Windows no contesta: la última medida se queda como estaba
        pc.pasa()
        assert juego.repasar(con) == ""
    assert pc.puesto()["sigue"]
    pc.ve()
    pc.pasa(10)
    assert juego.repasar(con) == "" and pc.puesto(), "una sola medida mala, por vieja que sea, tampoco"


def test_una_medida_de_antes_de_encenderlo_no_cuenta(con, pc):
    pc.ve(7, "javaw")
    pc.pasa()
    juego.poner(con, True)
    assert juego.repasar(con) == "" and juego._fila(con)["candidato"] is None


def test_del_lanzador_al_juego_sigue_puesto_y_un_pid_reutilizado_es_otro(con, pc):
    juego.poner(con, True)
    pc.ve(7, "lanzador"), pc.ve(7, "lanzador")
    pc.ve(8, "eljuego"), pc.ve(8, "eljuego")
    assert pc.puesto()["sigue"] == "eljuego" and not pc.puesto()["cerrado"]
    pc.ve(8, "otracosa", 999)
    assert pc.puesto()["cerrado"], "mismo número y otro arranque: el juego se cerró"


def test_sin_ver_ninguno_se_quita_a_las_dos_horas_y_encenderlo_otra_vez_empieza_de_nuevo(con, pc):
    juego.poner(con, True)
    assert pc.ve(minutos=119) == ""
    juego.poner(con, True)
    assert pc.ve(minutos=119) == "" and "dos horas" in pc.ve(minutos=2)
    juego.poner(con, True)
    pc.ve(7, "javaw"), pc.ve(7, "javaw")
    assert [pc.ve(7, "javaw", minutos=60) for _ in range(5)] == [""] * 5, "una partida larga no lo quita"


def test_aparta_memoria_y_lo_que_el_juego_ya_ocupa_no_cuenta_dos_veces(con, pc):
    antes = reparto.cabe_mb(con, 2 * GB)
    juego.poner(con, True)
    assert reparto.cabe_mb(con, 2 * GB) == antes - 10 * GB
    pc.ve(7, "javaw", libre=15), pc.ve(7, "javaw", libre=15)
    assert reparto.cabe_mb(con, 2 * GB) == antes - 10 * GB, "ocupa 6 y se le guardan 4"
    pc.ve(7, "javaw", 100, 20 * GB, libre=1)
    assert juego.reserva_mb(con) == 0


def test_la_reserva_cuenta_tambien_para_los_subagentes(con, pc, tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(cupo, "archivo", lambda: tmp_path / "e" / "cupo.json")

    def suma():
        cupo.publicar(con)
        return json.loads(cupo.archivo().read_text())["pc"]["suma_mb"]
    antes = suma()
    juego.poner(con, True)
    assert suma() == antes - 10 * GB


def test_sin_ver_windows_no_se_enciende_pero_si_se_apaga(con, pc):
    juego.poner(con, True)
    con.execute("DELETE FROM maquina")
    assert juego.estado(con)["puede"] is False and juego.estado(con)["puesto"]
    with pytest.raises(juego.NoSePuede):
        juego.poner(con, True)
    juego.poner(con, False)
    assert juego.estado(con)["puesto"] is None


@pytest.fixture
def grupo(tmp_path, monkeypatch):
    """El grupo de Claude, de mentira: lo que acepta systemd aparece en sus archivos."""
    hoy = {"hilos": None, "ram": 36 * GB, "falla": False}

    def limitar(_u, *, alto_mb=None, hilos=None, peso=None, timeout=5):
        if hoy["falla"]:
            return False
        if alto_mb is not None:
            hoy["ram"] = alto_mb
        if hilos is not None:
            hoy["hilos"] = hilos or None
        return True
    monkeypatch.setattr(procesos, "limitar", limitar)
    monkeypatch.setattr(reparto, "_carpeta", lambda: tmp_path)
    monkeypatch.setattr(reparto, "_mb", lambda que: hoy["ram"] if que == "memory.high" else 40 * GB)
    monkeypatch.setattr(reparto, "_hilos_puestos", lambda: hoy["hilos"])
    monkeypatch.setattr(reparto, "_usa_mb", lambda: 5 * GB)
    monkeypatch.setattr(recursos, "sesiones", dict)
    monkeypatch.setattr(reparto, "_espera", {"hasta": 0.0, "fallos": 0})
    return hoy


def test_al_quitarse_devuelve_los_hilos_aunque_systemd_falle_la_primera_vez(con, pc, grupo):
    juego.poner(con, True)
    assert reparto.cumplir(con) and grupo["hilos"] == 8
    juego.poner(con, False)
    grupo["falla"] = True
    with pytest.raises(OSError):
        reparto.cumplir(con)
    assert juego.quitando(con), "se queda apuntado hasta que se pueda"
    grupo["falla"] = False
    reparto._espera.update(hasta=0.0, fallos=0)
    assert reparto.cumplir(con) and grupo["hilos"] is None and juego._fila(con) is None
    assert not reparto.cumplir(con)


def test_su_tope_no_se_toca_y_manda_el_menor(con, pc, grupo):
    reparto.poner(con, ram_mb=30 * GB, hilos=8)
    juego.poner(con, True)
    reparto.cumplir(con)
    assert grupo["hilos"] == 8
    reparto.poner(con, ram_mb=30 * GB, hilos=20)
    assert grupo["hilos"] == 8 and reparto.estado(con)["hilos"] == 20 and reparto.estado(con)["hilos_ahora"] == 8 and reparto.estado(con)["puesto"]
    juego.poner(con, False)
    reparto.cumplir(con)
    assert grupo["hilos"] == 20 and juego._fila(con) is None
    juego.poner(con, True)
    reparto.poner(con, ram_mb=30 * GB, hilos=None)
    assert grupo["hilos"] == 8, "quitar su tope a media partida no quita el del juego"


def test_la_grafica_solo_se_mira_con_el_modo_encendido_y_detras_de_todo(con, monkeypatch):
    pedidas = []

    def salida(orden):
        pedidas.append(orden[-1])
        return "nombre=SAI\r\nestado=2\r\njuego=5|1|900|chrome\r\njuego=7|2|6000|javaw\r\njuego_fin=1\r\n"
    monkeypatch.setattr(maquina, "_salida", salida)
    maquina.escanear_ups(con)
    assert "GPUEngine" not in pedidas[0]
    maquina.escanear_ups(con, (0, 0))
    m = maquina.ultimas(con)
    assert pedidas[1].index("Win32_Battery") < pedidas[1].index("GPUEngine") and "GPUEngine" in pedidas[1] and "if (0)" in pedidas[1]
    assert (m["win.juego"]["valor"], m["win.juego"]["texto"]) == (7, "2|6000|javaw"), "un navegador no es un juego"
    monkeypatch.setattr(maquina, "_salida", lambda _o: "juego=7|999|100|chrome\r\njuego_fin=1\r\n")
    maquina.escanear_ups(con, (7, 2))
    assert maquina.ultimas(con)["win.juego"]["valor"] == 0, "Windows reutilizó su número para otro programa"
    monkeypatch.setattr(maquina, "_salida", lambda _o: "nombre=SAI\r\nestado=1\r\njuego_fin=1\r\n")
    maquina.escanear_ups(con, (7, 2))
    assert maquina.ultimas(con)["win.juego"]["valor"] == 0

    def atascada(_o):
        raise subprocess.TimeoutExpired("powershell", 10, output=b"nombre=SAI\r\nestado=3\r\njuego=7|2|6000|javaw\r\n")
    monkeypatch.setattr(maquina, "_salida", atascada)
    maquina.escanear_ups(con, (0, 0))
    m = maquina.ultimas(con)
    assert m["ups.estado"]["valor"] == 3 and m["win.juego"]["valor"] == 0, "sin `juego_fin` no se da por visto nada"
    maquina.escanear_ups(con)
    assert "win.juego" not in maquina.ultimas(con), "a qué jugó no se queda apuntado"


def test_mirar_la_grafica_no_puede_llevarse_la_medida_del_sai(con, monkeypatch, tmp_path):
    """Con un `powershell` de mentira que acaba como el de verdad: si lo último
    cae en su `catch` sale con 1, salvo que la orden acabe en `exit 0`; y un
    nombre con acento llega en la página de códigos de Windows."""
    falso = tmp_path / "powershell.exe"
    falso.write_text("#!/usr/bin/env python3\nimport sys\nsys.stdout.buffer.write('nombre=SAI\\r\\nestado=2\\r\\njuego=7|2|6000|Pokémon\\r\\njuego_fin=1\\r\\n'.encode('cp850'))\n"
                     "sys.exit(0 if sys.argv[-1].rstrip().endswith('exit 0') else 1)\n")
    falso.chmod(0o755)
    monkeypatch.setattr(maquina, "_programa", lambda _n: str(falso))
    maquina.escanear_ups(con, (0, 0))
    m = maquina.ultimas(con)
    assert m["ups.estado"]["valor"] == 2 and m["win.juego"]["valor"] == 7


def test_si_windows_falla_siempre_las_dos_horas_corren_igual(con, pc, grupo, monkeypatch, capsys):
    from hub import snapshotter
    for modulo, nombre in ((snapshotter.salud, "latir"), (snapshotter, "un_ciclo"), (snapshotter, "ciclo_mensajes"), (snapshotter.orquestador, "bombear")):
        monkeypatch.setattr(modulo, nombre, lambda *_a, **_k: None)

    def falla(*_a):
        raise subprocess.CalledProcessError(1, "powershell")
    monkeypatch.setattr(snapshotter.maquina, "escanear_ups", falla)
    juego.poner(con, True)
    pc.pasa(121)
    snapshotter.vuelta(con, snapshotter.CADA_CUANTOS_CICLOS_EL_SAI)
    assert juego._puesto(con) is None and "dos horas" in capsys.readouterr().out


def test_lo_apartado_para_el_juego_no_puede_hacer_que_se_cierre_algo(con, pc, monkeypatch):
    vigilancia._pc.update(medido=None, malas=0, cerro=None, techo=None, crece=None)
    monkeypatch.setattr(reparto, "para_claude_mb", lambda _c: 32 * GB)
    vivas = {s: {"viva": True, "estado": "busy", "carpeta": "/"} for s in "ab"}
    pc.memoria(libre=12)

    def partes():
        return {g["clave"]: (g["limite"], g["apuro"], g["tope"]) for g in vigilancia._repartir(con, vivas, {"a": 2 * GB, "b": 2 * GB})[0]}
    antes = partes()["s:a"]
    juego.poner(con, True)
    limite, apuro, tope = partes()["s:a"]
    assert limite < antes[0] and (apuro, tope) == antes[1:], "la parte que se le dice encoge; con la que se cierra, no"
    # Y al cargar uno grande lo apartado cae a cero de golpe: la parte tarda una
    # medida en volver, y en ésa tampoco se cierra con ella.
    pc.ve(7, "grande", 100, 12 * GB, libre=12), pc.ve(7, "grande", 100, 12 * GB, libre=12)
    assert juego.reserva_mb(con) == 0 and partes()["s:a"][1:] == antes[1:]


def test_la_puerta_de_la_web_lo_pone_y_lo_quita(con, pc, grupo, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(web, "conexion", lambda: db.conectar(tmp_path / "hub.db"))
    monkeypatch.setattr(cupo, "archivo", lambda: tmp_path / "e" / "cupo.json")
    c = TestClient(web.app)
    assert not c.post("/api/juego", json={"si": "quizá"}).json()["ok"]
    assert c.post("/api/juego", json={"si": True}).json()["ok"] and juego.estado(con)["puesto"] and grupo["hilos"] == 8
    grupo["falla"] = True
    r = c.post("/api/juego", json={"si": False}).json()
    assert r["ok"] and "en cuanto conteste" in r["nota"] and juego.quitando(con)
    grupo["falla"] = False
    assert c.post("/api/juego", json={"si": False}).json() == {"ok": True, "nota": ""} and grupo["hilos"] is None and juego._fila(con) is None
