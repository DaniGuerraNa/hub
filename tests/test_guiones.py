"""Los guiones funcionan en la máquina de otro: bash, sin zsh y, bajo `#!/bin/sh`, sin bashismos (C-0509 #1, decisión 478)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from hub import guiones

RAIZ = Path(__file__).resolve().parents[1]


def _guion(tmp_path: Path, texto: str, nombre: str = "x.sh") -> Path:
    ruta = tmp_path / nombre
    ruta.write_text(texto)
    return ruta


def test_los_guiones_del_hub_no_tienen_nada_que_arreglar():
    hallazgos = [h for h in guiones.revisar(con_shellcheck=False)]
    assert not hallazgos, "\n".join(map(str, hallazgos))
    assert len(guiones.guiones_de(RAIZ)) >= 15, "se dejaron de encontrar los guiones"


def test_lo_de_zsh_en_un_guion_de_bash_se_ve(tmp_path):
    ruta = _guion(tmp_path, "#!/usr/bin/env bash\nwhence git\nsetopt NULL_GLOB\necho ${(U)nombre}\n"
                            "command -v -a uv\n")
    motivos = [h.motivo for h in guiones.revisar_archivo(ruta)]
    assert len(motivos) == 4, motivos
    assert any("whence" in m for m in motivos) and any("setopt" in m for m in motivos)


def test_los_bashismos_bajo_bin_sh_se_ven_y_bajo_bash_no(tmp_path):
    cuerpo = '[[ -n "$x" ]] && echo si\nsource ./otro\nlista=(a b)\ncat <<< "$x"\nset -o pipefail\n'
    en_sh = guiones.revisar_archivo(_guion(tmp_path, "#!/bin/sh\n" + cuerpo, "a"))
    en_bash = guiones.revisar_archivo(_guion(tmp_path, "#!/usr/bin/env bash\n" + cuerpo, "b"))
    assert len(en_sh) == 5, [str(h) for h in en_sh]
    assert en_bash == []


def test_lo_que_no_se_puede_leer_se_dice_con_su_linea(tmp_path):
    [h] = guiones.revisar_archivo(_guion(tmp_path, "#!/usr/bin/env bash\nif true; then\necho x\n"))
    assert "no lo puede leer" in h.motivo


def test_los_comentarios_y_los_heredocs_no_cuentan(tmp_path):
    ruta = _guion(tmp_path, "#!/bin/sh\n# aquí se habla de [[ y de source\ncat <<EOF\n[[ esto es texto ]]\n"
                            "source no es orden aquí\nEOF\necho bien  # y [[ en un comentario\n")
    assert guiones.revisar_archivo(ruta) == []


def test_sin_shellcheck_no_cambia_el_resultado(tmp_path, monkeypatch):
    ruta = _guion(tmp_path, "#!/usr/bin/env bash\necho hola\n")
    real = guiones.shutil.which
    monkeypatch.setattr(guiones.shutil, "which", lambda p: None if p == "shellcheck" else real(p))
    assert guiones.revisar([ruta], raiz=tmp_path) == []


def test_la_orden_sale_con_1_si_hay_algo_que_arreglar(tmp_path):
    malo = _guion(tmp_path, "#!/bin/sh\n[[ 1 ]]\n")
    r = subprocess.run([sys.executable, "-m", "hub.guiones", "revisar", str(malo)], capture_output=True,
                       text=True, cwd=tmp_path, env={"PYTHONPATH": str(RAIZ / "src"), "PATH": "/usr/bin:/bin"})
    assert r.returncode == 1 and "[[" in r.stdout


def test_publicar_y_las_skills_de_kits_lo_llaman():
    publicar = RAIZ / "scripts" / "publicar.sh"   # en el producto no está: no hay nada que publicar
    if publicar.is_file():
        assert "hub.guiones revisar" in publicar.read_text(encoding="utf-8")
    for skill in ("nuevo-kit", "mantener-kit"):
        assert "hub.guiones revisar" in (RAIZ / ".claude" / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
