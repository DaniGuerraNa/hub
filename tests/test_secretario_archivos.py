"""Los archivos de sus proyectos y de su PC, en sólo lectura (decisiones 336 y 506)."""

import shutil
import zipfile
from pathlib import Path

import pytest

from hub import config, registry
from hub.models import Proyecto
from hub.secretario import archivos, conversacion, herramientas, memoria


@pytest.fixture
def proyecto(tmp_path, monkeypatch):
    raiz = tmp_path / "Mis-Cosas" / "ws"
    (raiz / "hu-knowledge" / "traces" / "migracion-stream").mkdir(parents=True)
    (raiz / "hu-knowledge" / "traces" / "migracion-stream" / "plan-actividades.md").write_text(
        "# Plan\n\n- Sprint 1: revisar HLS (8 h)\n- Sprint 2: validar 80% visto (5 h)\n")
    (raiz / "interno" / "secrets").mkdir(parents=True)
    (raiz / "interno" / "secrets" / "llaves.txt").write_text("nada")
    (raiz / ".env").write_text("TOKEN=abc")
    (raiz / "application-prod.yml").write_text("clave: x")
    (raiz / "node_modules").mkdir()
    (tmp_path / "fuera.txt").write_text("fuera")
    monkeypatch.setattr(archivos, "lugares", lambda: {"ws": raiz})
    return raiz


def test_lee_el_plan_por_la_ruta_relativa_o_la_de_windows_que_dicta(proyecto, monkeypatch):
    r = archivos.leer("ws", "hu-knowledge/traces/migracion-stream/plan-actividades.md")
    assert "Sprint 1: revisar HLS" in r["texto"] and r["lineas"] == 4
    monkeypatch.setattr(archivos, "lugares", lambda: {"ws": proyecto})
    absoluta = str(proyecto / "hu-knowledge" / "traces" / "migracion-stream" / "plan-actividades.md")
    assert "Sprint 2" in archivos.leer("ws", absoluta)["texto"]


@pytest.mark.parametrize("ruta", ["../../fuera.txt", "/etc/passwd", ".env", "application-prod.yml",
                                  "interno/secrets/llaves.txt", "interno/secrets"])
def test_no_sale_del_proyecto_ni_abre_llaves(proyecto, ruta):
    with pytest.raises(archivos.FueraDeAlcance):
        archivos.leer("ws", ruta) if "." in ruta.rsplit("/", 1)[-1] else archivos.listar("ws", ruta)


def test_listar_y_lo_reciente_no_ensenan_llaves_ni_carpetas_pesadas(proyecto):
    nombres = {e["ruta"] for e in archivos.listar("ws")["entradas"]}
    assert nombres == {"hu-knowledge", "interno", "application-prod.yml"} - {"application-prod.yml"}
    rec = [a["ruta"] for a in archivos.recientes("ws")["archivos"]]
    assert rec == ["hu-knowledge/traces/migracion-stream/plan-actividades.md"]


def test_busca_por_nombre_y_por_contenido(proyecto):
    b = archivos.buscar("ws", "hls")
    assert b["por_contenido"][0]["ruta"].endswith("plan-actividades.md") and b["por_contenido"][0]["linea"] == 3
    assert [x["ruta"] for x in archivos.buscar("ws", "migracion")["por_nombre"]] == ["hu-knowledge/traces/migracion-stream"]


def test_lo_que_lee_pasa_por_el_filtro_de_secretos(proyecto):
    (proyecto / "notas.md").write_text("la llave es sk-ant-api03-" + "x" * 40)
    assert "sk-ant-api03" not in archivos.leer("ws", "notas.md")["texto"]


def test_como_herramienta_un_error_se_le_dice_al_modelo(proyecto):
    con = memoria.conectar()
    r = herramientas.todas()["leer_archivo"].funcion(con, {"proyecto": "ws", "ruta": "../../fuera.txt"})
    assert "fuera de ws" in r["error"]
    r = herramientas.todas()["leer_archivo"].funcion(con, {"proyecto": "otro", "ruta": "x"})
    assert "ws" in r["error"]


def test_el_contexto_de_su_entorno_va_al_final_del_prompt():
    (memoria.carpeta() / "secretario.yml").write_text("dueno: Leo\ncontexto: |\n  Mi trabajo vive en ws.\n")
    s = conversacion.sistema()
    assert s.startswith("Eres el secretario personal de Leo") and s.endswith("Mi trabajo vive en ws.")


# --- Los lugares de la PC (decisión 506) -------------------------------------



def _docx(ruta, *parrafos, extra_xml=""):
    cuerpo = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in parrafos)
    with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", f'<?xml version="1.0"?>{extra_xml}<w:document xmlns:w="urn:w">'
                                        f"<w:body>{cuerpo}</w:body></w:document>")


def _xlsx(ruta):
    with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", '<workbook xmlns="urn:x" xmlns:r="urn:r"><sheets>'
                                      '<sheet name="Gastos" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="urn:p">'
                                                 '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/sharedStrings.xml", '<sst xmlns="urn:x"><si><t>Luz</t></si><si><t>Agua</t></si></sst>')
        z.writestr("xl/worksheets/sheet1.xml", '<worksheet xmlns="urn:x"><sheetData>'
                   '<row><c t="s"><v>0</v></c><c><v>420</v></c></row>'
                   '<row><c t="s"><v>1</v></c><c><v>180</v></c></row>'
                   '<row><c t="inlineStr"><is><t>Total</t></is></c><c><v>600</v></c></row>'
                   '</sheetData></worksheet>')


def _pptx(ruta):
    with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as z:
        for n, texto in ((2, "Segunda: el presupuesto"), (1, "Portada del proyecto"), (10, "Décima")):
            z.writestr(f"ppt/slides/slide{n}.xml", f'<p:sld xmlns:p="urn:p" xmlns:a="urn:a"><a:p><a:r><a:t>{texto}'
                                                    "</a:t></a:r></a:p></p:sld>")


def _pdf(ruta, texto):
    """Un PDF de una página con `texto`, escrito a mano: sin librerías."""
    contenido = f"BT /F1 12 Tf 72 720 Td ({texto}) Tj ET".encode()
    objetos = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n" % len(contenido) + contenido + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    salida, posiciones = b"%PDF-1.4\n", []
    for i, o in enumerate(objetos, 1):
        posiciones.append(len(salida))
        salida += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(salida)
    salida += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1)
    salida += b"".join(b"%010d 00000 n \n" % p for p in posiciones)
    salida += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objetos) + 1, xref)
    ruta.write_bytes(salida)


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """Un perfil de Windows de mentira, con OneDrive redirigiendo Documentos y
    Escritorio, como lo deja Windows con la copia de OneDrive encendida."""
    perfil = tmp_path / "Users" / "ana"
    for d in ("Documents", "Downloads", "OneDrive/Documentos", "OneDrive/Escritorio", "OneDrive/Imágenes",
              "AppData/Roaming", ".ssh", ".claude"):
        (perfil / d).mkdir(parents=True)
    (perfil / "OneDrive" / "Documentos" / "factura-luz-noviembre.txt").write_text("Importe total: 420\n")
    (perfil / "Downloads" / "manual-lavadora.txt").write_text("Programa eco a 40 grados\n")
    (perfil / "AppData" / "Roaming" / "factura-escondida.txt").write_text("no")
    (perfil / "NTUSER.DAT").write_text("registro")
    monkeypatch.setenv("HUB_PERFIL_WINDOWS", str(perfil))
    monkeypatch.setattr(registry, "cargar", lambda *a, **k: [])
    return perfil


def _proyectos(monkeypatch, *proyectos):
    monkeypatch.setattr(registry, "cargar", lambda *a, **k: list(proyectos))


def test_los_lugares_de_serie_salen_del_perfil_y_onedrive_gana_si_los_redirige(pc):
    ls = archivos.lugares_pc()
    assert ls == {"documentos": pc / "OneDrive" / "Documentos", "descargas": pc / "Downloads",
                  "escritorio": pc / "OneDrive" / "Escritorio", "imagenes": pc / "OneDrive" / "Imágenes",
                  "onedrive": pc / "OneDrive"}
    r = herramientas.todas()["proyectos"].funcion(memoria.conectar(), {})
    assert {x["lugar"] for x in r["lugares_pc"]} == set(ls)


def test_secretario_yml_anade_y_quita_lugares(pc, tmp_path):
    notas = tmp_path / "notas"
    notas.mkdir()
    (memoria.carpeta() / "secretario.yml").write_text(
        f"pc:\n  lugares:\n    notas: {notas}\n    'Mal Nombre': {notas}\n  nunca: [imagenes]\n")
    ls = archivos.lugares_pc()
    assert ls["notas"] == notas and "imagenes" not in ls and "mal nombre" not in ls


def test_lee_un_documento_de_la_pc_y_por_la_ruta_de_windows_sin_lugar(pc):
    assert "420" in archivos.leer("documentos", "factura-luz-noviembre.txt")["texto"]
    r = archivos.leer("", str(pc / "Downloads" / "manual-lavadora.txt"))
    assert r["lugar"] == "descargas" and "eco" in r["texto"]


@pytest.mark.parametrize("ruta", ["AppData/Roaming/factura-escondida.txt", "AppData", ".ssh", ".claude",
                                  "NTUSER.DAT", "OneDrive/Personal Vault", "OneDrive/Almacén personal",
                                  "OneDrive/$Recycle.Bin", "OneDrive/.git", "OneDrive/.config", "OneDrive/.aws",
                                  "OneDrive/secrets"])
def test_nunca_entra_en_cada_exclusion_de_la_pc(pc, tmp_path, ruta):
    (pc / ruta).parent.mkdir(parents=True, exist_ok=True)
    if not (pc / ruta).exists():
        (pc / ruta).mkdir()
    (memoria.carpeta() / "secretario.yml").write_text(f"pc:\n  lugares:\n    perfil: {pc}\n")
    with pytest.raises(archivos.FueraDeAlcance):
        archivos.leer("perfil", ruta) if (pc / ruta).is_file() else archivos.listar("perfil", ruta)
    # Y al listar la carpeta de encima, ni se ve (de AppData/…, la de AppData).
    tramo = Path(ruta).parts[0] if ruta.startswith("AppData/") else ruta
    visibles = {Path(e["ruta"]).name for e in archivos.listar("perfil", str(Path(tramo).parent))["entradas"]}
    assert Path(tramo).name not in visibles


def test_nunca_entra_en_hub_home_aunque_un_lugar_lo_contenga(pc, tmp_path):
    (memoria.carpeta() / "secretario.yml").write_text(f"pc:\n  lugares:\n    todo: {config.HUB_HOME.parent}\n")
    with pytest.raises(archivos.FueraDeAlcance, match="no se abre"):
        archivos.leer("todo", f"{config.HUB_HOME.name}/secretario/secretario.yml")
    assert not any("secretario.yml" in x["ruta"] for x in archivos.buscar("todo", "secretario")["por_nombre"])


def test_un_enlace_que_sale_del_confin_no_se_sigue(pc, tmp_path):
    fuera = tmp_path / "fuera"
    fuera.mkdir()
    (fuera / "factura-ajena.txt").write_text("de otro")
    (pc / "Downloads" / "atajo").symlink_to(fuera)
    with pytest.raises(archivos.FueraDeAlcance, match="fuera de descargas"):
        archivos.leer("descargas", "atajo/factura-ajena.txt")
    assert not archivos.buscar("descargas", "ajena")["por_nombre"]


def test_un_proyecto_never_no_se_lee_ni_por_su_nombre_ni_dentro_de_documentos(pc, monkeypatch):
    trabajo = pc / "OneDrive" / "Documentos" / "trabajo"
    trabajo.mkdir()
    (trabajo / "factura-del-cliente.txt").write_text("confidencial")
    _proyectos(monkeypatch, Proyecto(id="trabajo", nombre="Trabajo", asiento=str(trabajo), guardrail="never"))
    with pytest.raises(archivos.FueraDeAlcance, match="never"):
        archivos.leer("trabajo", "factura-del-cliente.txt")
    with pytest.raises(archivos.FueraDeAlcance, match="never"):
        archivos.leer("documentos", "trabajo/factura-del-cliente.txt")
    with pytest.raises(archivos.FueraDeAlcance, match="never"):
        archivos.leer("", str(trabajo / "factura-del-cliente.txt"))
    assert "trabajo" not in archivos.lugares()
    listado = archivos.listar("documentos")
    assert "trabajo" not in {e["ruta"] for e in listado["entradas"]}
    assert "never" in listado["no_se_leen"][0], "se dice que está y por qué no se lee"
    b = archivos.buscar(None, "factura")
    assert [x["ruta"] for x in b["por_nombre"]] == ["Documentos/factura-luz-noviembre.txt"]
    assert not any("confidencial" in x["texto"] for x in archivos.buscar(None, "confidencial")["por_contenido"])
    assert "never" in archivos.buscar(None, "trabajo")["no_se_leen"][0]


def test_busca_en_toda_la_pc_sin_repetir_lo_que_onedrive_ya_contiene(pc):
    b = archivos.buscar(None, "FACTURA luz")
    assert b["por_nombre"] == [b["por_nombre"][0]] and b["por_nombre"][0]["lugar"] == "onedrive"
    assert "factura-escondida" not in str(b)
    assert archivos.buscar(None, "grados")["por_contenido"][0]["ruta"] == "manual-lavadora.txt"
    assert archivos.buscar(None, "imagenes")["por_nombre"][0]["ruta"] == "Imágenes", "sin tildes"
    assert archivos.buscar(None, "factura", extension="pdf")["por_nombre"] == []


def test_busca_dentro_de_un_pdf_y_un_docx_recientes(pc):
    if not shutil.which("pdftotext"):
        pytest.skip("sin pdftotext en esta máquina")
    _pdf(pc / "Downloads" / "garantia.pdf", "Garantia de dos anios")
    _docx(pc / "Downloads" / "carta.docx", "Querida Ana", "te escribo por la garantia")
    rutas = {x["ruta"] for x in archivos.buscar("descargas", "garantia")["por_contenido"]}
    assert rutas == {"garantia.pdf", "carta.docx"}


def test_si_no_da_tiempo_lo_dice(pc, monkeypatch):
    monkeypatch.setattr(archivos, "TOPE_BUSCAR_PC_S", 0)
    assert "cortado" in archivos.buscar(None, "factura")


def test_convierte_docx_xlsx_y_pptx_a_texto(pc):
    d = pc / "Downloads"
    _docx(d / "carta.docx", "Querida Ana:", "Te escribo por la factura.")
    _xlsx(d / "gastos.xlsx")
    _pptx(d / "charla.pptx")
    assert archivos.leer("descargas", "carta.docx")["texto"] == "Querida Ana:\nTe escribo por la factura."
    assert archivos.leer("descargas", "gastos.xlsx")["texto"] == "## Hoja: Gastos\nLuz\t420\nAgua\t180\nTotal\t600"
    t = archivos.leer("descargas", "charla.pptx")["texto"]
    assert t.index("Portada") < t.index("Segunda") < t.index("Décima"), "en orden de diapositiva, no de nombre"


def test_convierte_un_pdf_y_si_falta_pdftotext_lo_dice(pc, monkeypatch):
    _pdf(pc / "Downloads" / "manual.pdf", "Manual del horno")
    if shutil.which("pdftotext"):
        r = archivos.leer("descargas", "manual.pdf")
        assert "Manual del horno" in r["texto"] and r["convertido"]
    from hub import maquina
    monkeypatch.setattr(maquina, "encontrar", lambda *a, **k: None)
    with pytest.raises(archivos.FueraDeAlcance, match="pdftotext"):
        archivos.leer("descargas", "manual.pdf")


def test_una_bomba_zip_se_corta_aunque_su_cabecera_mienta(pc, monkeypatch):
    monkeypatch.setattr(archivos, "MAX_DESCOMPRIMIDO", 50_000)
    _docx(pc / "Downloads" / "bomba.docx", "a" * 200_000)
    with pytest.raises(archivos.FueraDeAlcance, match="pesa demasiado"):
        archivos.leer("descargas", "bomba.docx")


def test_un_office_con_entidades_no_se_abre(pc):
    _docx(pc / "Downloads" / "risas.docx", "&lol;",
          extra_xml='<!DOCTYPE w [<!ENTITY lol "jajaja">]>')
    with pytest.raises(archivos.FueraDeAlcance, match="DTD"):
        archivos.leer("descargas", "risas.docx")


def test_lo_convertido_tambien_pasa_por_el_filtro_de_secretos(pc):
    _docx(pc / "Downloads" / "notas.docx", "la llave es sk-ant-api03-" + "x" * 40)
    assert "sk-ant-api03" not in archivos.leer("descargas", "notas.docx")["texto"]


def test_las_herramientas_aceptan_lugar_y_proyecto_como_alias(pc):
    con = memoria.conectar()
    leer = herramientas.todas()["leer_archivo"].funcion
    assert "420" in leer(con, {"lugar": "documentos", "ruta": "factura-luz-noviembre.txt"})["texto"]
    assert "420" in leer(con, {"proyecto": "documentos", "ruta": "factura-luz-noviembre.txt"})["texto"]
    b = herramientas.todas()["buscar_archivos"].funcion(con, {"texto": "lavadora"})
    assert b["por_nombre"][0]["lugar"] == "descargas"


def test_una_carpeta_con_tilde_mal_decodificada_se_encuentra_igual(tmp_path):
    (tmp_path / "OneDrive" / "Imágenes").mkdir(parents=True)
    assert archivos._seguir(tmp_path, ["onedrive", "Im�genes"]) == tmp_path / "OneDrive" / "Imágenes"
    assert archivos._seguir(tmp_path, ["OneDrive", "Videos"]) is None


def test_un_nombre_corto_de_windows_no_se_acepta(pc):
    """Desde /mnt/c, `TRABAJ~1` abre la carpeta `trabajo-cliente` y `resolve()`
    no lo alarga: ninguna comparación por nombre vería que es un `never`."""
    corto = pc / "OneDrive" / "Documentos" / "TRABAJ~1"
    corto.mkdir()
    (corto / "plan.md").write_text("de la empresa")
    with pytest.raises(archivos.FueraDeAlcance, match="nombre corto"):
        archivos.leer("documentos", "TRABAJ~1/plan.md")
    with pytest.raises(archivos.FueraDeAlcance, match="nombre corto"):
        archivos.buscar("documentos", "plan", ruta="TRABAJ~1")


def test_una_dtd_en_utf16_tambien_se_rechaza(pc):
    xml = ('<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE w [<!ENTITY a "jajaja">]>'
           '<w:document xmlns:w="urn:w"><w:body><w:p><w:r><w:t>&a;</w:t></w:r></w:p></w:body></w:document>')
    with zipfile.ZipFile(pc / "Downloads" / "risas16.docx", "w") as z:
        z.writestr("word/document.xml", xml.encode("utf-16"))
    with pytest.raises(archivos.FueraDeAlcance, match="DTD"):
        archivos.leer("descargas", "risas16.docx")


def test_un_proyecto_dentro_de_hub_home_no_se_ofrece(pc, monkeypatch):
    encargos = config.HUB_HOME / "encargos"
    encargos.mkdir(parents=True)
    _proyectos(monkeypatch, Proyecto(id="encargos", nombre="E", asiento=str(encargos)))
    assert "encargos" not in archivos.lugares()
    assert archivos.proyectos()["proyectos"] == []


def test_un_lugar_de_serie_vetado_no_tumba_la_busqueda_en_toda_la_pc(pc):
    (memoria.carpeta() / "secretario.yml").write_text(f"pc:\n  nunca:\n    - {pc / 'OneDrive'}\n")
    b = archivos.buscar(None, "lavadora")
    assert [x["lugar"] for x in b["por_nombre"]] == ["descargas"]
