"""Que los guiones de shell funcionen en la máquina de otro (C-0509 #1, decisión 478).

El hub lo usan personas con otras máquinas: su shell puede ser zsh, su `sh`
puede ser `dash`, y no tienen por qué tener `shellcheck`. Un guion que sólo
funciona en la del autor se descubre cuando a otro le falla, y ese otro no
sabe leer el error. `revisar` lo mira antes:

- `bash -n`: que se pueda leer.
- Lo que sólo existe en zsh (`whence`, `setopt`, `print -P`, `${(…)var}`,
  `autoload`…) en un guion de bash o de sh: allí no existe.
- Los bashismos bajo `#!/bin/sh`: `[[`, `function`, `source`, arrays, `<<<`,
  `&>`, `${var//…}`, `{a..b}`, `pipefail`, `$'…'`… En Debian y Ubuntu `sh` es
  `dash`, que no los entiende.
- `shellcheck`, si está instalado, **sólo informa**: no está en todas las
  máquinas, y que una revisión dependa de lo que haya instalado haría que en
  una saliera verde y en otra roja.

Lo llaman su test (sobre todos los guiones del repo), `scripts/publicar.sh`
antes de publicar, y las skills de kits antes de etiquetar una versión:

    uv run python -m hub.guiones revisar [rutas…]      # sin rutas, los del repo
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import config

#: Lo que sólo entiende zsh. Cada uno, con por qué falla fuera.
SOLO_ZSH: tuple[tuple[str, str], ...] = (
    (r"^\s*whence\b", "`whence` sólo existe en zsh: usa `command -v`"),
    (r"^\s*(setopt|unsetopt)\b", "`setopt` sólo existe en zsh: en bash es `set -o` o `shopt`"),
    (r"\bprint\s+-P\b", "`print -P` sólo existe en zsh: usa `printf`"),
    (r"\$\{\([^)]*\)[A-Za-z_]", "las banderas `${(…)var}` sólo existen en zsh"),
    (r"^\s*autoload\b", "`autoload` sólo existe en zsh"),
    (r"^\s*(compdef|zmodload|zstyle)\b", "es de zsh"),
    (r"\$\{[A-Za-z_][A-Za-z0-9_]*:[luUL]\}", "`${var:l}` y `${var:u}` sólo existen en zsh: usa `${var,,}` o `tr`"),
    (r"\bcommand\s+-v\s+-a\b|\bcommand\s+-a\b", "`command -a` no existe en bash: usa `type -a`"),
)

#: Bashismos: valen en bash, no en `sh` (dash).
BASHISMOS: tuple[tuple[str, str], ...] = (
    (r"\[\[", "`[[` es de bash: en sh, `[`"),
    (r"^\s*function\s+\w+", "`function nombre` es de bash: en sh, `nombre() {`"),
    (r"^\s*(source)\s+", "`source` es de bash: en sh, `.`"),
    (r"^\s*(local\s+)?\w+=\(", "los arrays son de bash"),
    (r"<<<", "`<<<` es de bash"),
    (r"&>", "`&>` es de bash: en sh, `>x 2>&1`"),
    (r"\$\{\w+//", "`${var//a/b}` es de bash"),
    (r"\{\d+\.\.\d+\}", "`{1..5}` es de bash: en sh, `seq`"),
    (r"\bpipefail\b", "`pipefail` es de bash (dash lo admite desde hace poco, pero no siempre está)"),
    (r"\$'", "`$'…'` es de bash"),
    (r"^\s*(declare|typeset|shopt|mapfile|readarray)\b", "es de bash"),
    (r"\$RANDOM\b|\$BASH_SOURCE|\$\{BASH_SOURCE", "es una variable de bash"),
    (r"\[\s[^]]*\s==\s", "`==` dentro de `[` es de bash: en sh, `=`"),
)


@dataclass(frozen=True)
class Hallazgo:
    archivo: str
    linea: int
    motivo: str
    solo_informa: bool = False

    def __str__(self) -> str:
        marca = " (sólo informa)" if self.solo_informa else ""
        return f"{self.archivo}:{self.linea}: {self.motivo}{marca}"


def interprete(texto: str, ruta: Path) -> str | None:
    """`bash`, `sh` o `zsh` según su primera línea; un `.sh` sin ella, bash
    (así los lanza el hub: `bash guion.sh`)."""
    primera = texto.split("\n", 1)[0]
    if primera.startswith("#!"):
        nombre = primera.split()[-1] if "env" in primera else primera[2:].split()[0].rsplit("/", 1)[-1]
        nombre = nombre.rsplit("/", 1)[-1]
        if nombre in ("bash", "sh", "zsh", "dash"):
            return "sh" if nombre == "dash" else nombre
        return None
    return "bash" if ruta.suffix == ".sh" else None


def _sin_comentarios(linea: str) -> str:
    """La línea sin su comentario. Aproximado: un `#` tras un espacio o al
    principio, fuera de comillas simples."""
    dentro = False
    for i, c in enumerate(linea):
        if c == "'":
            dentro = not dentro
        elif c == "#" and not dentro and (i == 0 or linea[i - 1] in " \t;"):
            return linea[:i]
    return linea


def _cuerpos_de_heredoc(lineas: list[str]) -> set[int]:
    """Las líneas dentro de un heredoc (`<<EOF … EOF`): texto, no órdenes."""
    dentro: set[int] = set()
    fin = None
    for n, linea in enumerate(lineas, 1):
        if fin is not None:
            dentro.add(n)
            if linea.strip() == fin:
                fin = None
            continue
        m = re.search(r"<<-?\s*['\"]?(\w+)['\"]?", linea)
        if m and "<<<" not in linea:
            fin = m.group(1)
    return dentro


def revisar_archivo(ruta: Path, raiz: Path | None = None) -> list[Hallazgo]:
    try:
        texto = ruta.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    nombre = str(ruta.relative_to(raiz)) if raiz and ruta.is_relative_to(raiz) else str(ruta)
    cual = interprete(texto, ruta)
    if cual not in ("bash", "sh"):
        return []
    hallazgos: list[Hallazgo] = []
    bash = shutil.which("bash")
    if bash:
        r = subprocess.run([bash, "-n", str(ruta)], capture_output=True, text=True, timeout=20)
        if r.returncode != 0:
            m = re.search(r"line (\d+)", r.stderr)
            hallazgos.append(Hallazgo(nombre, int(m.group(1)) if m else 1,
                                      f"bash no lo puede leer: {r.stderr.strip().splitlines()[-1][:160]}"))
    lineas = texto.splitlines()
    heredoc = _cuerpos_de_heredoc(lineas)
    reglas = SOLO_ZSH + (BASHISMOS if cual == "sh" else ())
    for n, linea in enumerate(lineas, 1):
        if n == 1 or n in heredoc:
            continue
        codigo = _sin_comentarios(linea)
        for patron, motivo in reglas:
            if re.search(patron, codigo):
                hallazgos.append(Hallazgo(nombre, n, motivo))
    return hallazgos


def _shellcheck(rutas: list[Path], raiz: Path | None) -> list[Hallazgo]:
    programa = shutil.which("shellcheck")
    if not programa or not rutas:
        return []
    try:
        r = subprocess.run([programa, "-f", "gcc", "-S", "warning", *map(str, rutas)],
                           capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return []
    salida = []
    for linea in r.stdout.splitlines():
        m = re.match(r"(.+?):(\d+):\d+: \w+: (.*)", linea)
        if m:
            archivo = Path(m.group(1))
            nombre = str(archivo.relative_to(raiz)) if raiz and archivo.is_relative_to(raiz) else str(archivo)
            salida.append(Hallazgo(nombre, int(m.group(2)), f"shellcheck: {m.group(3)}", solo_informa=True))
    return salida


def guiones_de(raiz: Path) -> list[Path]:
    """Los guiones de shell de una carpeta, sin `.venv`, `node_modules` ni `.git`."""
    fuera = {".venv", "node_modules", ".git", "__pycache__"}
    salida = []
    for ruta in sorted(raiz.rglob("*")):
        if not ruta.is_file() or fuera & set(ruta.relative_to(raiz).parts):
            continue
        if ruta.suffix == ".sh":
            salida.append(ruta)
        elif not ruta.suffix:
            try:
                with ruta.open("rb") as f:
                    if f.read(2) == b"#!" and interprete(ruta.read_text(encoding="utf-8", errors="replace"), ruta):
                        salida.append(ruta)
            except OSError:
                continue
    return salida


def revisar(rutas: list[Path] | None = None, raiz: Path | None = None,
            con_shellcheck: bool = True) -> list[Hallazgo]:
    """Los hallazgos de cada guion. Sin rutas, los del repo del hub. Los de
    shellcheck llevan `solo_informa`: no cuentan para dar por mala la revisión."""
    raiz = raiz or config.RAIZ_REPO
    archivos: list[Path] = []
    for ruta in rutas or [raiz]:
        archivos += guiones_de(ruta) if ruta.is_dir() else [ruta]
    hallazgos = [h for a in archivos for h in revisar_archivo(a, raiz)]
    if con_shellcheck:
        hallazgos += _shellcheck(archivos, raiz)
    return hallazgos


def main(argv: list[str] | None = None) -> int:
    lector = argparse.ArgumentParser(prog="python -m hub.guiones")
    lector.add_argument("accion", choices=("revisar",))
    lector.add_argument("rutas", nargs="*", type=Path)
    args = lector.parse_args(argv)
    raiz = Path.cwd() if args.rutas else config.RAIZ_REPO
    hallazgos = revisar([r.resolve() for r in args.rutas] or None, raiz=raiz)
    for h in hallazgos:
        print(h)
    malos = [h for h in hallazgos if not h.solo_informa]
    if not shutil.which("shellcheck"):
        print("(shellcheck no está instalado: sólo se revisa lo propio)", file=sys.stderr)
    print(f"{len(malos)} que arreglar" + (f", {len(hallazgos) - len(malos)} de shellcheck sólo informan"
                                          if len(hallazgos) > len(malos) else ""), file=sys.stderr)
    return 1 if malos else 0


if __name__ == "__main__":
    raise SystemExit(main())
