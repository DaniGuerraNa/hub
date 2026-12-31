"""Cuándo hay un menú de Claude Code abierto y cuándo sólo se está citando uno.

Las pantallas son de la 2.1.354, capturadas con `capture-pane` de sesiones
reales, con las dos vistas y de 34 a 100 columnas, y recortadas (C-0639).
"""

import pytest

from hub import asistente

RAYA = "─" * 40
CAJA = f"{RAYA}\n❯ {{}}\n{RAYA}\n  [Haiku] demo\n  Contexto 13% y mas\n"

PERMISO = f"""● Bash(touch hola.txt)
  ⎿  Running…

{RAYA}
 Bash command

   touch hola.txt
   Run touch command to create file

 Do you want to proceed?
 ❯ 1. Yes
  2.Yes, and always allow access to
    nada/ from this project
   3. No

 Esc to cancel · Tab to amend · ctrl+e
 to explain
"""
PREGUNTA = f"""❯ Use the AskUserQuestion tool now to
  ask me: tea or coffee? Two options,

{RAYA}
 ☐ Drink

Tea or coffee?

❯ 1. Tea
     Tea
  2. Coffee
     Coffee
  3. Type something.
{RAYA}
  4. Chat about this

Enter to select · ↑/↓ to navigate · Esc
to cancel
"""
MODELO = f"""{RAYA}
   Select model
   Switch between Claude models.

     1. Default (recommended)  Opus
   ❯ 3. Haiku ✔                Haiku

   Enter to confirm · Esc to exit
"""
REBOBINAR = f"""{RAYA}
 Rewind

 Restore the code and/or conversation
 to the point before…

   Use the AskUserQuestion tool …
   No code changes

 ❯ (current)

 Enter to continue · Esc to exit
"""
CONFIANZA = f"""{RAYA}
 Accessing workspace:

 Security guide

 ❯ 1. Yes, I trust this folder
   2. No, exit

 Enter to confirm · Esc to cancel
"""
# Sin pie. Sale al cambiar de modelo a media conversación.
CAMBIAR = f"""❯ /model
{RAYA}
  Switch model?

  This conversation is cached for the
  current model.

  ❯ 1. Yes, switch to Haiku 4.5
    2. No, go back
"""
MENUS = {"cambiar de modelo": CAMBIAR, "permiso": PERMISO, "pregunta": PREGUNTA, "/model": MODELO,
         "/rewind": REBOBINAR, "confianza": CONFIANZA}


@pytest.mark.parametrize("pantalla", MENUS.values(), ids=MENUS)
def test_un_menu_de_verdad_se_ve_aunque_arriba_quede_conversacion(pantalla):
    assert asistente.menu_abierto(pantalla)
    # Encima pueden quedar restos de otra cosa, también un cuadro ya cerrado.
    assert asistente.menu_abierto(CAJA.format("hola") + "\n● Listo.\n\n" + pantalla)


@pytest.mark.parametrize("pie", ["Enter to confirm · Esc to cancel", "Enter to\n confirm · Esc\n to cancel",
                                 "Esc\n to exit", "ESC TO CANCEL"])
def test_el_pie_partido_por_el_ancho_del_telefono_sigue_siendo_un_menu(pie):
    assert asistente.menu_abierto(f"{RAYA}\n Titulo\n\n ❯ 1. Uno\n   2. Dos\n\n {pie}\n")


@pytest.mark.parametrize("respuesta", [
    "● Listo. En el visor, press Esc to exit full screen.",
    "● El diálogo dice «Press Esc\n  to cancel» y se cierra.",
    "● In the dialog press Enter to\n  confirm, Esc to cancel.",
    "● Contesta «Yes, I trust this folder».",
])
def test_una_respuesta_que_cita_el_pie_de_un_menu_no_es_un_menu(respuesta):
    assert not asistente.menu_abierto(f"{respuesta}\n\n{CAJA.format('')}")


@pytest.mark.parametrize("escrito", [
    "el pie dice esc to cancel",
    "el pie dice esc to cancel y enter to\n  confirm",
    "1. primero esto\n  2. y luego esto",
])
def test_lo_que_se_esta_escribiendo_en_el_cuadro_no_es_un_menu(escrito):
    assert not asistente.menu_abierto(f"● Todo bien.\n\n{CAJA.format(escrito)}")


def test_el_cuadro_de_una_sesion_con_nombre_tambien_se_reconoce():
    pantalla = f"● Pulsa Esc to cancel.\n\n{'─' * 20} Revisar los menús ─\n❯ \n{RAYA}\n  ? for shortcuts\n"
    assert not asistente.menu_abierto(pantalla)


def test_ante_la_duda_es_un_menu():
    # Sin cuadro a la vista no se sabe de quién es la frase.
    assert asistente.menu_abierto("● Pulsa Esc to cancel.\n")
    # Sólo el borde de abajo: el de arriba se ha salido de la pantalla.
    assert asistente.menu_abierto(f"  Esc to cancel\n❯ hola\n{RAYA}\n")
    # La opción marcada, sola entre dos rayas, se parece a un cuadro.
    assert asistente.menu_abierto(
        f"{RAYA}\n❯ 4. Chat about this\n\nEnter to select · Esc to cancel\n{RAYA}\n")
    # Una lista que mandó la persona, sin su cuadro a la vista, no se distingue.
    assert asistente.menu_abierto("❯ 1. primero\n  2. luego\n")
    assert not asistente.menu_abierto("❯ 1. primero\n  2. luego\n\n● Vale.\n\n" + CAJA.format(""))
    # Y si la lista está en el cuadro, lo que se citó más arriba no cuenta.
    assert not asistente.menu_abierto("● Pulsa Esc to cancel.\n\n" + CAJA.format("1. primero\n  2. luego"))
    # Debajo del cuadro no escribe nadie: lo que haya ahí lo pinta Claude Code.
    assert asistente.menu_abierto(f"{RAYA}\n❯ hola\n{RAYA}\n  Esc to cancel\n")


def test_un_mensaje_llega_a_una_sesion_cuya_ultima_respuesta_cita_un_menu(monkeypatch):
    """Antes, `listo` daba falso y las entregas se quedaban esperando."""
    monkeypatch.setattr(asistente.tmux, "capturar_panel",
                        lambda pane, *a, **k: "● Se cierra con Esc to cancel.\n\n" + CAJA.format(""))
    assert asistente.listo("%1")
