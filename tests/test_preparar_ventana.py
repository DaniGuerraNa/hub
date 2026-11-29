"""La puerta común de «Preparar con Claude» (decisiones 468 y 480, C-0517 y C-0522).

Antes la copiaban tres sitios, y uno (aplicar kits) nacía sin modo de
permisos. Desde C-0522 se abre en uno de dos modos —pidiendo permiso para
cada orden o sin pedirlo—, y aquí se prueba lo que se promete en los dos: que
las prohibiciones fijas van siempre en la línea, entre comillas de shell, que
sin pedir permiso no se abre donde no se ofrece, y que la frase del encargo
dice lo que hace la ventana.
"""
from __future__ import annotations

import json
import shlex
import subprocess

import pytest

from hub import acceso, agentes, componentes, config, modelos, permisos_ventana, slots, tmux


def _ajustes_de(texto: str) -> dict:
    partes = shlex.split(texto)
    return json.loads(partes[partes.index("--settings") + 1])


def _encargo_de(texto: str) -> str:
    """El prompt es el último argumento (`modelos.linea_claude`)."""
    return shlex.split(texto)[-1]


@pytest.fixture
def abiertas(monkeypatch):
    lista: list[tuple] = []
    monkeypatch.setattr(slots, "abrir_en", lambda ruta, nombre, sesion, texto: lista.append(
        (ruta, nombre, sesion, agentes.linea_completa(texto))) or "%7")
    monkeypatch.setattr(tmux, "listar_paneles", lambda: [{"pane_id": "%7", "window_idx": 3}])
    return lista


def _registro(proyectos: list[tuple[str, str, str]]) -> None:
    filas = "".join(f"  - id: {pid}\n    nombre: {pid.title()}\n    asiento: {ruta}\n    guardrail: {g}\n"
                    for pid, ruta, g in proyectos)
    config.projects_yml().write_text("proyectos:\n" + filas, encoding="utf-8")


def test_los_ajustes_van_como_settings_entre_comillas_y_se_leen_igual():
    """Regla dura 10: el JSON lleva comillas y asteriscos; sin `shlex.quote`
    la shell lo partiría o lo expandiría."""
    ajustes = {"permissions": {"deny": ["Bash(ssh -R:*)", "Read(~/.ssh/**)"]}}
    linea = modelos.linea_claude(modelos.AGENTE, permisos="manual", ajustes=ajustes, prompt="hola").comando
    partes = shlex.split(linea)
    i = partes.index("--settings")
    assert json.loads(partes[i + 1]) == ajustes
    # El prompt sigue siendo el último: lo exige la forma de un comando simple.
    assert partes[-1] == "hola" and partes.index("--permission-mode") < i


def test_sin_ajustes_la_linea_no_cambia():
    assert "--settings" not in modelos.linea_claude(modelos.AGENTE, permisos="manual").comando


def test_abre_en_manual_con_el_encargo_sin_enter_y_las_prohibiciones_fijas(tmp_path, abiertas):
    hecho = agentes.preparar_ventana(tmp_path, "publicar-x", "Publica esto.",
                                     ajustes={"permissions": {"deny": ["Bash(tailscale:*)"]}})

    assert hecho == {"session": "hub", "ventana": 3, "modo": "manual"}
    ruta, nombre, sesion, texto = abiertas[0]
    assert ruta == str(tmp_path) and nombre == "publicar-x"
    assert "--permission-mode manual" in texto and not texto.endswith("\n")
    deny = _ajustes_de(texto)["permissions"]["deny"]
    # Las fijas y, detrás, la propia de quien llama, sin repetir.
    assert deny[:len(permisos_ventana.PROHIBIDO)] == list(permisos_ventana.PROHIBIDO)
    assert deny[-1] == "Bash(tailscale:*)" and len(deny) == len(set(deny))
    assert "skipDangerousModePermissionPrompt" not in _ajustes_de(texto)
    assert _encargo_de(texto).endswith("Pide permiso antes de cada orden.")


def test_sin_pedir_permiso_lleva_las_mismas_prohibiciones_y_no_el_aviso_de_claude_code(tmp_path, abiertas):
    """Medido el 28-nov: sin la clave, Claude Code enseña su aviso con «No,
    exit» marcado y un Enter lo cierra con el encargo dentro (480)."""
    hecho = agentes.preparar_ventana(tmp_path, "x", "Instala esto.", modo="bypassPermissions")

    assert hecho["modo"] == "bypassPermissions"
    texto = abiertas[0][3]
    assert "--permission-mode bypassPermissions" in texto
    ajustes = _ajustes_de(texto)
    assert ajustes["permissions"]["deny"] == list(permisos_ventana.PROHIBIDO)
    assert ajustes["skipDangerousModePermissionPrompt"] is True
    encargo = _encargo_de(texto)
    assert "sin pedir permiso" in encargo and "Pide permiso antes de cada orden" not in encargo
    # Lo que el encargo dice que se haga sólo con su sí, se sigue preguntando.
    assert "sólo si te digo que sí, pregúntamelo" in encargo


@pytest.mark.parametrize("regla", ["Bash(sudo:*)", "Bash(tailscale funnel:*)", "Bash(cloudflared:*)",
                                   "Bash(ngrok:*)", "Bash(ssh -R:*)", "Read(~/.ssh/**)", "Read(./.env)",
                                   "Bash(docker compose down -v:*)", "Bash(ufw disable:*)",
                                   "Bash(rm -rf /*)", "Bash(rm -rf ~*)", "Bash(git push:*)"])
def test_lo_peligroso_esta_prohibido_en_los_dos_modos(regla):
    for modo in agentes.MODOS_PREPARAR:
        assert regla in permisos_ventana.ajustes(modo)["permissions"]["deny"]


def test_tailscale_serve_no_esta_prohibido_porque_lo_usa_acceso():
    """El encargo de /acceso corre `tailscale serve` y `status`: prohibir
    `tailscale` entero lo dejaría sin poder hacer su trabajo."""
    assert not any(r.startswith("Bash(tailscale:") or r == "Bash(tailscale serve:*)"
                   for r in permisos_ventana.PROHIBIDO)


def test_no_se_escribe_ninguna_regla_write_que_claude_code_ignora():
    assert not any(r.startswith("Write(") for r in permisos_ventana.PROHIBIDO)


def test_los_ajustes_del_llamante_no_se_tocan():
    propios = {"permissions": {"deny": ["Bash(tailscale:*)"]}}
    permisos_ventana.ajustes("bypassPermissions", propios)
    assert propios == {"permissions": {"deny": ["Bash(tailscale:*)"]}}


@pytest.mark.parametrize("modo", ["auto", "acceptEdits", "dontAsk", "plan", "default", ""])
def test_un_modo_que_no_es_ninguno_de_los_dos_no_abre_nada(tmp_path, monkeypatch, modo):
    monkeypatch.setattr(slots, "abrir_en", lambda *a: pytest.fail("no debía abrir nada"))
    with pytest.raises(ValueError, match="permiso"):
        agentes.preparar_ventana(tmp_path, "x", "encargo", modo=modo)


def test_una_carpeta_que_no_existe_no_abre_nada(tmp_path, monkeypatch):
    monkeypatch.setattr(slots, "abrir_en", lambda *a: pytest.fail("no debía abrir nada"))
    with pytest.raises(ValueError, match="no está"):
        agentes.preparar_ventana(tmp_path / "no-hay", "x", "encargo")


@pytest.mark.parametrize("guardrail", ["never"])
def test_sin_pedir_permiso_no_se_abre_en_un_proyecto_never(tmp_path, monkeypatch, guardrail):
    """Regla dura 7: la puerta lo mira en el instante, aunque la ruta ya lo
    hubiera mirado (quien cae a `manual` es la ruta, nunca la puerta)."""
    carpeta = tmp_path / "proy"
    (carpeta / "sub").mkdir(parents=True)
    _registro([("proy", str(carpeta), guardrail)])
    monkeypatch.setattr(slots, "abrir_en", lambda *a: pytest.fail("no debía abrir nada"))
    with pytest.raises(permisos_ventana.NoAqui, match=f"guardrail {guardrail}"):
        agentes.preparar_ventana(carpeta / "sub", "x", "encargo", modo="bypassPermissions")


def test_en_un_proyecto_auto_o_sin_registrar_si_se_ofrece(tmp_path):
    carpeta = tmp_path / "proy"
    carpeta.mkdir()
    _registro([("proy", str(carpeta), "auto")])
    assert permisos_ventana.posible(carpeta) == (True, "")
    assert permisos_ventana.posible(tmp_path / "otra") == (True, "")


def test_con_el_registro_ilegible_no_se_ofrece(tmp_path, abiertas):
    config.projects_yml().write_text("proyectos: [esto no es\n", encoding="utf-8")
    se_puede, motivo = permisos_ventana.posible(tmp_path)
    assert not se_puede and "registro" in motivo
    with pytest.raises(permisos_ventana.NoAqui):
        agentes.preparar_ventana(tmp_path, "x", "encargo", modo="bypassPermissions")
    # En manual sí: no se sabe el guardrail, pero cada orden se aprueba.
    agentes.preparar_ventana(tmp_path, "x", "encargo")
    assert len(abiertas) == 1


def test_lo_que_cambia_la_red_siempre_pide_permiso(tmp_path, monkeypatch):
    """/acceso y el puerto del teléfono del puente: un `deny` no distingue un
    puerto bueno de uno con terminal (reglas duras 8, decisión 480)."""
    monkeypatch.setattr(slots, "abrir_en", lambda *a: pytest.fail("no debía abrir nada"))
    with pytest.raises(permisos_ventana.NoAqui, match="red"):
        agentes.preparar_ventana(tmp_path, "x", "encargo", modo="bypassPermissions", red=True)
    assert componentes.permisos("puente-kvm-movil")[0] is False


def test_ningun_encargo_lleva_escrito_pide_permiso_porque_lo_pone_la_puerta():
    """Con la ventana sin permisos, esa frase haría que Claude preguntara en el
    chat a cada paso. La añade `permisos_ventana.frase`, según el modo."""
    for nombre, encargo in componentes.ENCARGOS.items():
        assert "Pide permiso antes" not in encargo, nombre
    assert "Pide permiso antes" not in acceso.encargo_red()


def test_acceso_siempre_abre_pidiendo_permiso(abiertas, monkeypatch):
    hecho = acceso.preparar_red()
    assert hecho["modo"] == "manual"
    assert "--permission-mode manual" in abiertas[0][3]


# ── la elección que se recuerda ────────────────────────────────────────────


def test_sin_elegir_nada_la_ventana_pide_permiso():
    assert permisos_ventana.preferencia() == "pedir"


def test_lo_elegido_se_recuerda_y_conserva_lo_que_no_conoce():
    permisos_ventana.archivo().write_text(json.dumps({"otra": 1}), encoding="utf-8")
    permisos_ventana.elegir("sin-preguntar")
    assert permisos_ventana.preferencia() == "sin-preguntar"
    assert json.loads(permisos_ventana.archivo().read_text()) == {"otra": 1, "modo": "sin-preguntar"}


def test_un_archivo_que_no_se_entiende_no_se_pisa_y_al_leerlo_vale_pedir():
    permisos_ventana.archivo().write_text("{esto no", encoding="utf-8")
    assert permisos_ventana.preferencia() == "pedir"
    with pytest.raises(permisos_ventana.Ilegible):
        permisos_ventana.elegir("sin-preguntar")
    assert permisos_ventana.archivo().read_text() == "{esto no"


def test_una_forma_que_no_esta_en_la_lista_no_se_guarda():
    with pytest.raises(ValueError):
        permisos_ventana.elegir("auto")
    assert not permisos_ventana.archivo().exists()


def test_la_orden_de_cada_ventana_cabe_entera_en_una_shell_recien_nacida(tmp_path, monkeypatch):
    """C-0524 (29-nov): lo escrito en una shell antes de que arranque readline
    cabe en 4095 bytes y lo demás se pierde. El encargo del estudio sin pedir
    permiso ocupaba 4207: la orden se cortaba sin su comilla de cierre y Enter
    no arrancaba Claude. El encargo va en un archivo y la línea lo lee."""
    from hub import informes, informes_esquema
    monkeypatch.setattr(permisos_ventana, "posible", lambda *a, **k: (True, ""))
    lineas = []
    monkeypatch.setattr(slots, "abrir_en", lambda ruta, nombre, sesion, texto: lineas.append(texto) or "%7")
    monkeypatch.setattr(tmux, "listar_paneles", lambda: [])
    cierre = informes.instruccion_de_cierre("0" * 32)
    for nombre in sorted(informes_esquema.PREPARABLES):
        try:
            encargo = componentes._encargo(nombre) + cierre
        except (KeyError, ValueError):
            continue
        for modo in agentes.MODOS_PREPARAR:
            agentes.preparar_ventana(tmp_path, f"preparar-{nombre}", encargo, modo=modo)
            assert len(lineas[-1].encode()) < 2000, (nombre, modo, len(lineas[-1].encode()))
            assert agentes.linea_completa(lineas[-1]).endswith(shlex.quote(encargo + permisos_ventana.frase(modo)))
    archivo = config.HUB_HOME / "ventanas" / "preparar-estudio.txt"
    assert archivo.stat().st_mode & 0o777 == 0o600


def test_en_un_tmux_de_verdad_la_orden_llega_entera_y_lee_el_encargo(tmp_path, monkeypatch):
    monkeypatch.setattr(permisos_ventana, "posible", lambda *a, **k: (True, ""))
    encargo = "Encargo de prueba con «comillas» 'simples', $HOME y `tildes` " * 80  # ~5 KB
    try:
        agentes.preparar_ventana(tmp_path, "preparar-largo", encargo, modo="bypassPermissions", session="prueba-c0524")
        pane = tmux.panel_de_sesion("prueba-c0524")
        pantalla = tmux.capturar_panel(pane, unir_lineas=True, con_historia=True)
        linea = next(l for l in pantalla.splitlines() if "claude " in l)
        assert '.txt)"' in linea, linea  # la shell pinta su prompt detrás de lo que le llegó antes de arrancar
        # Lo que esa línea le pasaría a Claude, evaluado por una shell de verdad.
        archivo = config.HUB_HOME / "ventanas" / "preparar-largo.txt"
        visto = subprocess.run(["bash", "-c", f'printf %s "$(cat {shlex.quote(str(archivo))})"'],
                               capture_output=True, text=True, check=True).stdout
        assert visto == encargo + permisos_ventana.frase("bypassPermissions")
    finally:
        tmux._correr(["kill-session", "-t", "=prueba-c0524"])
