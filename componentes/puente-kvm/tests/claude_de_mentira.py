"""La pantalla de Claude Code, imitada: su cuadro de escribir entre dos rayas y el
cuadro de un permiso, tal como los pinta la 2.1.354 a 50 columnas (medido con una de
verdad). El puente les pone nombre a sus conversaciones, y con él Claude lo escribe en
la raya de arriba del cuadro y añade una más DEBAJO del permiso; con `$CRUDO.sin-nombre`,
sin él. Apunta en `$CRUDO` lo que recibe, byte a byte.

Con `$CRUDO.menu` empieza con un permiso abierto; con `$CRUDO.menu-al-pegar`, se le
abre al recibir el primer pegado; con `$CRUDO.arrancando` aún no ha puesto su cuadro
ni entiende el pegado con marcas; con `$CRUDO.largo` resume lo pegado, como hace con lo largo.
"""

import os
import re
import signal
import tty

CRUDO = os.environ["CRUDO"]


def hay(que):
    return os.path.exists(f"{CRUDO}.{que}")


def ancho():
    return os.get_terminal_size(1).columns


def pintar(dicho, cuadro, menu):
    raya = "─" * ancho()
    con_nombre = raya if hay("sin-nombre") else "─" * (ancho() - 25) + " Conversación del 22-12 ─"
    lineas = ["● Claude Code de mentira", ""] + dicho + [""]
    if menu:
        lineas += [raya, " Bash command", "", " Borrar los informes", "╌" * ancho(), " rm -rf informes/", "╌" * ancho(), "",
                   " Do you want to proceed?", " ❯ 1. Yes", "   2. Yes, and switch to auto mode · auto mode",
                   "      handles these prompts for you", "   3. No", "", " tab to amend · esc to", " cancel"]
        lineas += [] if hay("sin-nombre") else [con_nombre]
    elif not hay("arrancando"):
        partes = cuadro.split("\r")
        lineas += [con_nombre, "❯ " + partes[0]] + ["  " + p for p in partes[1:]] + [raya, "  ? for shortcuts"]
    os.write(1, ("\x1b[H\x1b[2J" + "\r\n".join(lineas)).encode())


def main():
    tty.setraw(0)
    os.write(1, b"" if hay("arrancando") else b"\x1b[?2004h")
    dicho, cuadro, menu, pendiente = [], "", hay("menu"), hay("menu-al-pegar")
    pintar(dicho, cuadro, menu)
    signal.signal(signal.SIGWINCH, lambda *_: pintar(dicho, cuadro, menu))
    with open(CRUDO, "ab", buffering=0) as f:
        while datos := os.read(0, 65536):
            f.write(repr(datos).encode() + b"\n")
            for trozo in re.findall(r"\x1b\[200~.*?\x1b\[201~|\x1b\[[0-9;?]*[A-Za-z]|\x1bO.|.", datos.decode("utf-8", "replace"), re.S):
                if trozo.startswith("\x1b[200~"):
                    if not menu:
                        texto = trozo[6:-6]
                        cuadro += f"[Pasted text #1 +{texto.count(chr(13))} lines]" if hay("largo") else texto
                    if pendiente:
                        menu, pendiente = True, False
                elif menu:
                    if trozo in "\r1":
                        dicho.append("EJECUTADO rm -rf informes/")
                    if trozo in "\r123\x1b":
                        menu = False
                elif trozo == "\r":
                    if cuadro:
                        dicho.append("❯ " + cuadro.replace("\r", "\r\n  "))
                    cuadro = ""
                elif trozo.isprintable():
                    cuadro += trozo
            pintar(dicho, cuadro, menu)


if __name__ == "__main__":
    main()
