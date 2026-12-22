"""Registro de proyectos.

`projects.yml` es la fuente de verdad de qué proyectos existen (decisión 7): un
archivo editable a mano, para que un problema se arregle con un editor de texto y
no con una consulta SQL. La base sólo lo indexa.

Sin descubrimiento automático (decisión 8): los proyectos son fijos y los nuevos
se registran al crearse.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import re
import sqlite3
import tempfile
import threading
from pathlib import Path

import yaml

from typing import get_args

from . import config, db, recordar, tiempos
from .models import Conexion, Dominio, EstadoProyecto, Guardrail, Proyecto, Ruta


@contextlib.contextmanager
def _en_exclusiva(ruta: Path):
    """Una sola escritura del registro a la vez, en toda la máquina.

    🔴 Medido, no supuesto: con ocho altas simultáneas el `projects.yml` acabó
    **ilegible** —una línea `l` suelta, resto de «personal» truncado a medias—
    porque cada hilo leía el archivo, le añadía su bloque y lo reescribía
    entero, pisándose unos a otros. La comprobación de duplicados que hay más
    abajo no protegía de nada: entre leer y escribir no había cerrojo.

    Y no hacen falta dos personas para provocarlo. El snapshotter lee este
    archivo cada 20 s mientras la web lo reescribe.

    El cerrojo es de fichero (`flock`) y no un `threading.Lock` porque los que
    compiten son **procesos distintos** —web y snapshotter—, no dos hilos.
    """
    ruta.parent.mkdir(parents=True, exist_ok=True)
    cerrojo = ruta.with_name(ruta.name + ".lock")
    with open(cerrojo, "w", encoding="utf-8") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            _barrer_temporales(ruta)
            yield
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def _barrer_temporales(ruta: Path) -> None:
    """Restos de escrituras que no llegaron a terminar.

    Un `SIGKILL` o un corte de luz entre el `write` y el `os.replace` deja un
    `.tmp` que nadie recoge. Se midió: 40 muertes a mitad de escritura dejaron
    38 huérfanos. No rompen nada, pero se acumulan en el directorio que el
    usuario abre con un editor para tocar su registro a mano — y basura ahí
    hace dudar de cuál es el archivo bueno.

    Se barre **bajo el cerrojo**, que es lo que lo hace seguro: aquí no hay
    ninguna escritura en curso con la que competir.
    """
    for resto in ruta.parent.glob(f"{ruta.name}.*.tmp"):
        with contextlib.suppress(OSError):
            resto.unlink()


def _escribir_atomico(ruta: Path, texto: str) -> None:
    """Escribe entero o no escribe: nunca deja el registro a medias.

    `write_text` trunca el archivo y *después* escribe, así que cualquier lector
    que llegue en ese hueco ve un archivo vacío o cortado. Se midió: 104 de 230
    lecturas concurrentes vieron CERO proyectos — y una lectura vacía dispara
    los `DELETE FROM` de respaldo, inventario y conexiones.

    Con `os.replace` el cambio es atómico a nivel de inode: quien lea verá la
    versión vieja completa o la nueva completa. Nunca un trozo de cada. El
    `fsync` es lo que hace que un corte de luz tampoco lo rompa.
    """
    # Si es un enlace simbólico se escribe sobre su DESTINO, no sobre el enlace:
    # `os.replace` lo sustituiría por un fichero normal y el archivo real —al
    # que alguien apuntó a propósito— dejaría de recibir las altas sin que nada
    # lo dijera.
    destino = ruta.resolve() if ruta.is_symlink() else ruta

    # El modo previo se conserva. `NamedTemporaryFile` crea con 0600, así que
    # sin esto cada alta cambiaba un `projects.yml` de 0644 a 0600 en silencio.
    try:
        modo = destino.stat().st_mode & 0o777
    except OSError:
        modo = 0o644

    tmp = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=destino.parent,
        prefix=destino.name + ".", suffix=".tmp", delete=False,
    )
    try:
        tmp.write(texto)
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp.close()
        os.chmod(tmp.name, modo)
        os.replace(tmp.name, destino)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp.name)
        raise


class _SinDuplicados(config.cargador_yaml()):
    """YAML que se queja si una clave aparece dos veces.

    🔴 Por defecto PyYAML se queda con la última y no dice nada. En un registro
    editado a mano —copiar un bloque, pegarlo abajo y olvidar borrar la línea
    `proyectos:`— eso significa **perder medio registro en silencio**: los
    proyectos del primer bloque desaparecen del hub, y con ellos sus slots y sus
    notas dejan de verse. Es la misma pérdida callada que ya se cerró para los
    ids repetidos, por otra puerta.
    """


def _mapa_sin_duplicados(loader, nodo, deep=False):
    visto = set()
    for clave, _ in nodo.value:
        k = loader.construct_object(clave, deep=deep)
        if k in visto:
            raise yaml.constructor.ConstructorError(
                None, None,
                f"la clave «{k}» está dos veces; el segundo bloque haría "
                "desaparecer al primero sin avisar",
                clave.start_mark,
            )
        visto.add(k)
    # Del constructor y no de `SafeLoader`: el cargador puede ser el de libyaml
    # (C-0279), que comparte constructor pero no analizador.
    return yaml.constructor.SafeConstructor.construct_mapping(loader, nodo, deep)


_SinDuplicados.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapa_sin_duplicados
)


def _leer(ruta: Path | None, *, estricto: bool = False) -> dict:
    ruta = ruta or config.projects_yml()
    if not ruta.exists():
        # Para quien protege con el registro (`estricto`), que no esté —la
        # ruta mal puesta, el disco sin montar— es no saber, como que no se
        # lea: devolver «sin proyectos» abría la red (C-0314, EJE-26).
        if estricto:
            raise YamlInvalido(f"No encuentro `{ruta}`: sin el registro no sé qué proyectos hay.")
        return {}
    try:
        crudo = ruta.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        # 🔴 Un editor de Windows guarda en latin-1 sin avisar, y este registro
        # lleva nombres con tildes. `UnicodeDecodeError` es `ValueError`, no
        # `YAMLError`, así que se escapaba y salía como 500 desnudo — el mismo
        # síntoma que todo esto vino a quitar.
        raise YamlInvalido(
            f"`{ruta}` no está guardado en UTF-8, así que no se puede leer.\n\n"
            "Vuelve a guardarlo con codificación UTF-8 (en VS Code, abajo a la "
            f"derecha: «Guardar con codificación»).\n\nDetalle: {exc}"
        ) from exc
    except OSError as exc:
        raise YamlInvalido(f"No se puede leer `{ruta}`: {exc}") from exc

    try:
        return yaml.load(crudo, _SinDuplicados) or {}
    except yaml.YAMLError as exc:
        # Con la línea y la columna que trae PyYAML: es lo único que sirve para
        # arreglar un archivo que se edita a mano.
        raise YamlInvalido(f"`{ruta}` no es YAML válido.\n\n{exc}") from exc


def cargar(ruta: Path | None = None, *, estricto: bool = False) -> list[Proyecto]:
    """Los proyectos declarados, o `YamlInvalido` diciendo qué está mal.

    `estricto`: un patrón que no se deja leer lanza su `OSError` en vez de
    servir su última expansión buena (o ninguna) y marcarlo en
    `Proyecto.patrones_sin_leer` (C-0435), y un registro que no existe lanza
    `YamlInvalido` en vez de dar la lista vacía. Es para quien protege con
    ellas (`orden_pc.rutas_vetadas`): ahí una ruta que falta abre la red
    (EJE-26, C-0314).

    🔴 Todo error de formato sale por `YamlInvalido` y ninguno como `KeyError`,
    `TypeError` o `AttributeError` crudos. La diferencia se midió: de 20
    variantes de `projects.yml` roto, **9 producían un 500 desnudo** en las
    acciones que releen el archivo, mientras las demás pantallas seguían en 200
    enseñando datos viejos. El usuario veía «Internal Server Error» sin saber
    qué línea de su archivo lo causaba — y este archivo se edita a mano a
    propósito (decisión 7), así que equivocarse al escribirlo es lo normal, no
    un caso raro.
    """
    datos = _leer(ruta, estricto=estricto)
    if not isinstance(datos, dict):
        raise YamlInvalido(
            "`projects.yml` debe empezar por `proyectos:` con la lista debajo."
        )
    crudos = datos.get("proyectos") or []
    if not isinstance(crudos, list):
        raise YamlInvalido("`proyectos:` tiene que ser una lista.")

    proyectos = []
    desconocidos: list[str] = []
    for i, crudo in enumerate(crudos, 1):
        if not isinstance(crudo, dict):
            raise YamlInvalido(
                f"El proyecto nº{i} no es un bloque de campos: «{crudo}». "
                "Cada uno empieza por `- id:`."
            )
        if not crudo.get("id"):
            raise YamlInvalido(
                f"El proyecto nº{i} no tiene `id`, y el id es su identidad."
            )
        id_ = str(crudo["id"])
        declaradas = crudo.get("rutas") or []
        if isinstance(declaradas, str):
            # 🔴 `rutas: /home/x/dev/mio` en vez de una lista. Python itera la
            # CADENA carácter a carácter, así que salían 18 «rutas» de un
            # carácter —incluida la vacía— y con una ruta vacía el `Atribuidor`
            # le adjudicaba a ese proyecto TODOS los paneles de la máquina. Una
            # coma que falta y el inventario entero pasa a ser de un proyecto.
            raise YamlInvalido(
                f"Las `rutas` de «{id_}» son una lista, aunque sólo haya una:\n\n"
                f"    rutas:\n      - ruta: {declaradas}"
            )
        if not isinstance(declaradas, list):
            raise YamlInvalido(f"Las `rutas` de «{id_}» tienen que ser una lista.")
        asiento = _normalizar(str(crudo["asiento"])) if crudo.get("asiento") else None
        try:
            rutas: list[Ruta] = []
            sin_leer: list[str] = []
            for r in declaradas:
                if isinstance(r, dict) and "patron" in r:
                    expandidas, leido = _expandir_patron(asiento, str(r["patron"]), id_, estricto=estricto)
                    rutas.extend(expandidas)
                    if not leido:
                        sin_leer.append(str(r["patron"]))
                elif isinstance(r, dict):
                    rutas.append(Ruta(ruta=_normalizar(r["ruta"]), tipo=r.get("tipo", "repo")))
                else:
                    rutas.append(Ruta(ruta=_normalizar(str(r))))
        except (KeyError, TypeError) as exc:
            raise YamlInvalido(
                f"Las `rutas` de «{id_}» están mal: cada una es una ruta, un "
                f"bloque con `ruta:` o un bloque con `patron:`. ({exc})"
            ) from exc
        try:
            proyectos.append(
                Proyecto(
                    id=id_,
                    nombre=str(crudo.get("nombre", id_)),
                    dominio=crudo.get("dominio", "personal"),
                    tipo=crudo.get("tipo", "proyecto"),
                    asiento=asiento,
                    rutas=rutas,
                    estado_ref=crudo.get("estado_ref"),
                    base_version=crudo.get("base_version"),
                    guardrail=crudo.get("guardrail", "ask"),
                    status=crudo.get("status", "activo"),
                    nota=crudo.get("nota", ""),
                    contenedores=[str(c) for c in crudo.get("contenedores", []) or []],
                    patrones_sin_leer=sin_leer,
                )
            )
        except Exception as exc:  # pydantic y cía.
            raise YamlInvalido(f"El proyecto «{id_}» no es válido: {exc}") from exc

    repetidos = {p.id for p in proyectos if [x.id for x in proyectos].count(p.id) > 1}
    if repetidos:
        # Antes ganaba el último y los demás desaparecían sin decir nada. Un id
        # es la identidad de la que cuelgan slots, notas e índice: perder uno en
        # silencio es perder sus notas.
        raise YamlInvalido(
            f"Hay más de un proyecto con el mismo id: {', '.join(sorted(repetidos))}."
        )
    return proyectos


def nombres_activos() -> list[str]:
    """Los nombres de los proyectos activos con carpeta (C-0036). Los de
    ejemplo del registro recién instalado tienen rutas inventadas y no son de
    nadie. Lo usan el banco de dictado y el glosario del dictado; un registro
    roto o ausente da una lista vacía."""
    try:
        proyectos = cargar()
    except (YamlInvalido, OSError):
        return []
    return [p.nombre for p in proyectos
            if p.tipo == "proyecto" and p.status == "activo" and p.asiento
            and Path(p.asiento).expanduser().is_dir()]


def cargar_conexiones(ruta: Path | None = None) -> list[Conexion]:
    """Conexiones declaradas en el mismo `projects.yml`, bajo `conexiones:`.

    Van en el mismo archivo a propósito: son pocas y separarlas crearía un
    segundo sitio que recordar, que es el problema que el hub existe para
    resolver. Nunca llevan el secreto, sólo un puntero (decisión 28).
    """
    from .conexiones import revisar_secretos

    cargadas = []
    for crudo in _leer(ruta).get("conexiones", []) or []:
        # Si alguien pegó una contraseña "temporalmente", se dice en voz alta y
        # el campo se ignora. Guardarla en silencio sería exactamente lo que la
        # decisión 28 existe para impedir.
        sospechosos = revisar_secretos(crudo)
        if sospechosos:
            print(
                f"[registry] «{crudo.get('alias')}» trae {', '.join(sospechosos)} en "
                f"projects.yml. El hub NO guarda secretos: se ignoran. Deja sólo un "
                f"puntero en `referencia_secreto`.",
                flush=True,
            )
        cargadas.append(
            Conexion(
                alias=crudo["alias"],
                host=crudo.get("host"),
                usuario=crudo.get("usuario"),
                proposito=crudo.get("proposito", ""),
                proyectos=[str(p) for p in crudo.get("proyectos", []) or []],
                referencia_secreto=crudo.get("referencia_secreto"),
                nota=crudo.get("nota", ""),
            )
        )
    return cargadas


class YamlInvalido(RuntimeError):
    """El registro no se puede usar, y el mensaje dice por qué.

    Vale para las dos direcciones: al ESCRIBIR («el archivo quedaría roto: no se
    escribe nada») y al LEER, que es lo que se añadió después de ver que 9 de 20
    variantes de `projects.yml` mal escrito salían como `KeyError` o `TypeError`
    crudos y acababan en un 500 sin texto.

    El mensaje es la mitad del valor: este archivo se edita a mano a propósito,
    así que hay que decir qué proyecto y qué campo, no sólo que algo falla.
    """


def añadir_conexion(datos: dict, ruta: Path | None = None) -> None:
    """Añade una conexión a `projects.yml` sin reescribir el archivo.

    Escribe TEXTO, no un volcado de YAML. `safe_dump` del documento entero
    devolvería un archivo equivalente pero distinto: sin comentarios, sin el
    orden en que están las cosas y con las comillas que le apetezcan. Y este
    archivo es la fuente de verdad *editable a mano* (decisión 7) — su formato
    es parte de lo que lo hace editable. Así que se inserta un bloque y lo demás
    se queda exactamente como estaba.

    Nunca escribe un secreto (decisión 28): los campos sospechosos se descartan
    aquí, igual que al leer. Un formulario que aceptara una contraseña «sólo por
    esta vez» convertiría el índice en un almacén de credenciales.
    """
    alias = (datos.get("alias") or "").strip()
    if not alias:
        raise YamlInvalido("La conexión necesita un alias.")

    ruta = ruta or config.projects_yml()
    actual = _leer(ruta)
    if any(c.get("alias") == alias for c in (actual.get("conexiones") or [])):
        raise YamlInvalido(f"Ya existe una conexión con el alias «{alias}».")

    # Sólo estos campos, y en este orden. Una lista blanca y no `datos` entero:
    # así un campo nuevo en el formulario no puede acabar en el archivo sin que
    # alguien lo haya decidido aquí.
    campos = ["alias", "host", "usuario", "proposito", "referencia_secreto", "nota"]
    limpio = {k: (datos.get(k) or "").strip() for k in campos}
    limpio = {k: v for k, v in limpio.items() if v}
    limpio["alias"] = alias
    proyectos = [p.strip() for p in (datos.get("proyectos") or []) if p.strip()]

    # No hace falta pasar `revisar_secretos` sobre esto: la lista blanca de
    # arriba ya hace imposible que llegue un campo con nombre de credencial. La
    # comprobación sigue viva donde sí puede pasar — al LEER el archivo, que
    # alguien edita a mano.
    if proyectos:
        limpio["proyectos"] = proyectos

    _insertar(ruta, "conexiones", limpio, "alias", alias,
              duplicado=f"Ya existe una conexión con el alias «{alias}».")


def añadir_proyecto(datos: dict, ruta: Path | None = None) -> None:
    """Da de alta un proyecto en `projects.yml`, con el mismo cuidado.

    El alta la hace el HUB y no el agente que crea el proyecto, y no es un
    reparto arbitrario: `projects.yml` es el registro del hub —suyo, no de nadie
    más—, mientras que el contenido del proyecto es del proyecto. Dejárselo al
    agente obligaría a darle permiso de escritura fuera de la carpeta que se le
    acota, y ese permiso es justo lo que no queremos conceder.
    """
    id_ = (datos.get("id") or "").strip()
    if not id_:
        raise YamlInvalido("El proyecto necesita un `id`.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", id_):
        raise YamlInvalido(
            f"«{id_}» no sirve como id: minúsculas, números y guiones, y empieza"
            " por letra o número. El id no se puede cambiar después."
        )

    ruta = ruta or config.projects_yml()
    actual = _leer(ruta)
    if any(str(p.get("id") or "") == id_ for p in (actual.get("proyectos") or [])):
        raise YamlInvalido(f"Ya hay un proyecto con el id «{id_}».")

    # `tipo` está en la lista porque un kit se da de alta por aquí igual que un
    # proyecto, y sin él nacía como `proyecto`: el hub lo medía, pero no salía en
    # la vista de kits ni el CLI lo reconocía como tal. Los vacíos se filtran
    # justo debajo, así que un alta que no lo traiga sigue sin escribirlo.
    campos = ["id", "nombre", "tipo", "dominio", "asiento", "estado_ref",
              "guardrail", "status", "nota"]
    limpio = {k: str(datos.get(k) or "").strip() for k in campos}
    limpio = {k: v for k, v in limpio.items() if v}
    limpio["id"] = id_

    # `rutas` va aparte porque es una LISTA y no un escalar, y porque su forma
    # —`- ruta: …`— es la que lee `cargar()`. Sin esto, un proyecto cuyo código
    # vive fuera del asiento sólo se podía declarar editando el YAML a mano: el
    # caso de quien orquesta desde una carpeta y tiene los repos en otras, que
    # es exactamente el que no puede tocar esos repos.
    # 🔴 Un texto donde va una lista se recorrería letra a letra: «*/repos/*»
    # saldría como nueve patrones y «mi-p» como los prefijos m, i, -, p, que
    # atribuirían al proyecto contenedores ajenos (C-0039, regla 13).
    for campo in ("rutas", "patrones", "contenedores"):
        if isinstance(datos.get(campo), str):
            raise YamlInvalido(
                f"`{campo}` de «{id_}» es una lista, aunque sólo haya una: "
                f"[{datos[campo]!r}]"
            )
    rutas = datos.get("rutas") or []
    limpias = [{"ruta": str(r).strip()} for r in rutas if str(r).strip()]
    # Los patrones (decisión 150) y los prefijos de contenedores, por la misma
    # razón: eran lo único que obligaba a editar el YAML a mano (C-0039).
    limpias += [{"patron": str(p).strip()} for p in (datos.get("patrones") or []) if str(p).strip()]
    if limpias:
        limpio["rutas"] = limpias
    contenedores = [str(c).strip() for c in (datos.get("contenedores") or []) if str(c).strip()]
    if contenedores:
        limpio["contenedores"] = contenedores

    _insertar(ruta, "proyectos", limpio, "id", id_,
              duplicado=f"Ya hay un proyecto con el id «{id_}».")


def _insertar(
    ruta: Path, seccion: str, limpio: dict, clave: str, valor: str,
    duplicado: str = "",
) -> None:
    """Un alta en el registro, serializada y atómica.

    El cerrojo envuelve **leer y escribir**, no sólo escribir: el defecto era el
    hueco entre las dos cosas.

    Por eso la comprobación de duplicados se repite AQUÍ aunque quien llama ya
    la haya hecho. La de fuera del cerrojo da un mensaje rápido y no decide
    nada: entre que mira y escribe, otro puede haber escrito. Se midió — dos
    altas del mismo id decían las dos que sí, y sólo quedaba una.
    """
    with _en_exclusiva(ruta):
        if duplicado:
            actual = _leer(ruta)
            if any(
                str(x.get(clave) or "") == valor for x in (actual.get(seccion) or [])
            ):
                raise YamlInvalido(duplicado)
        _insertar_bajo_cerrojo(ruta, seccion, limpio, clave, valor)


def _abrir_seccion(filas: list[str], seccion: str) -> tuple[int | None, list[str]]:
    """Encuentra la sección y, si está escrita en línea y vacía, la abre.

    🔴 Esto es el fallo que rompía el registro entero, y era de primer uso: la
    plantilla que se publica trae `conexiones: []` —vacía a propósito—, y aquí
    se buscaba una línea **exactamente igual** a `conexiones:`. Como no casaba,
    se caía a «no existe la sección» y se añadía otra al final: clave duplicada.
    A partir de ahí `projects.yml` no carga, y con él se caen el snapshotter, el
    asistente y todo lo que pida el registro. Medido: **la primera conexión que
    alguien da de alta desde la UI** dejaba el hub sin registro.

    Una sección en línea y **vacía** se convierte en cabecera (`conexiones:`), que
    es exactamente lo mismo en YAML. Una en línea **con contenido** no se toca:
    ahí no se puede insertar un bloque sin reescribir el valor, y reescribir a
    ciegas el archivo que alguien edita a mano es peor que decir que no.
    """
    cabecera = f"{seccion}:"
    for i, linea in enumerate(filas):
        limpia = linea.rstrip("\n").rstrip()
        if limpia == cabecera:
            return i, filas
        if limpia.startswith(cabecera):
            resto = limpia[len(cabecera):].strip()
            if resto in ("[]", "{}", "~", "null", ""):
                filas = list(filas)
                filas[i] = cabecera + "\n"
                return i, filas
            raise YamlInvalido(
                f"`{seccion}` está escrita en una sola línea con contenido "
                f"(`{limpia}`) y aquí no se puede insertar sin reescribirla.\n\n"
                "Pásala a la forma de lista, con un guion por elemento, y "
                "vuelve a intentarlo."
            )
    return None, filas


def _insertar_bajo_cerrojo(
    ruta: Path, seccion: str, limpio: dict, clave: str, valor: str
) -> None:
    """Mete un bloque en una sección de `projects.yml` sin tocar lo demás.

    Escribe TEXTO, no un volcado de YAML: `safe_dump` del documento entero
    devolvería un archivo equivalente pero distinto —sin comentarios, sin el
    orden en que están las cosas y con las comillas que le apetezcan—, y este
    archivo es la fuente de verdad *editable a mano* (decisión 7). Su formato es
    parte de lo que lo hace editable.
    """
    # El bloque lo serializa PyYAML y aquí sólo se le pone la sangría. Escribir
    # `f"{k}: {v}"` a mano parecía más simple y no lo es: un valor con dos
    # puntos, o una nota con una almohadilla, rompen el archivo.
    cuerpo = yaml.safe_dump(
        limpio, allow_unicode=True, default_flow_style=False, sort_keys=False
    ).rstrip("\n").split("\n")
    bloque = "  - " + cuerpo[0] + "\n" + "".join(f"    {l}\n" for l in cuerpo[1:])

    texto = ruta.read_text(encoding="utf-8") if ruta.exists() else ""
    if not texto.endswith("\n") and texto:
        texto += "\n"
    filas = texto.splitlines(keepends=True)

    inicio, filas = _abrir_seccion(filas, seccion)
    if inicio is None:
        nuevo = texto + ("\n" if texto else "") + f"{seccion}:\n" + bloque
    else:
        # Hasta la siguiente clave de primer nivel: dentro de la sección van las
        # líneas indentadas, las vacías y los comentarios.
        fin = len(filas)
        for i in range(inicio + 1, len(filas)):
            if filas[i].strip() and not filas[i][0].isspace():
                fin = i
                break
        nuevo = "".join(filas[:fin]) + bloque + "".join(filas[fin:])

    # Se comprueba ANTES de tocar el disco. Dejar `projects.yml` sin parsear
    # dejaría al hub sin proyectos, y por un formulario.
    #
    # 🔴 Con el MISMO lector estricto que usa `_leer`, no con `safe_load`.
    # `safe_load` admite claves duplicadas en silencio —se queda con la última—
    # así que esta comprobación daba por bueno un archivo que el propio hub
    # rechaza al leerlo: escribía, y a partir de ahí el registro no cargaba. Un
    # validador más laxo que el lector no valida nada.
    try:
        comprobado = yaml.load(nuevo, _SinDuplicados) or {}
    except yaml.YAMLError as exc:
        raise YamlInvalido(f"El resultado no sería YAML válido: {exc}") from exc
    if not any(
        str(x.get(clave) or "") == valor for x in (comprobado.get(seccion) or [])
    ):
        raise YamlInvalido("El bloque no habría quedado donde debe. No se escribió.")

    _escribir_atomico(ruta, nuevo)


def poner_estado(id: str, estado: EstadoProyecto, ruta: Path | None = None) -> None:
    """Cambia el `status` de un proyecto en `projects.yml`, y nada más (C-0567).

    Es el botón «Archivar»/«Desarchivar» del dueño. Archivar sólo esconde: la
    entrada se queda, y con ella su guardrail, sus rutas y su confín (un
    `never` archivado sigue siendo `never`); quitarla borraría en cascada sus
    slots y los datos del canal.

    Edita el TEXTO, como las altas, por la misma razón (decisión 7): cambia el
    valor de la línea `status:` o, si no la hay, añade una con la sangría de
    `id:`. Antes de escribir comprueba con el lector estricto que el documento
    nuevo es el viejo salvo ese campo; si no, no escribe. Un registro ilegible
    no se pisa, y una entrada escrita en una línea (`{id: …}`) no se reescribe:
    las dos cosas se dicen con `YamlInvalido`. Si ya tiene ese estado, no se
    toca el archivo.
    """
    if estado not in get_args(EstadoProyecto):
        raise YamlInvalido(f"«{estado}» no es un estado de proyecto.")
    _poner_campo(id, "status", estado, ruta=ruta)


def poner_guardrail(id: str, nivel: Guardrail, de: Guardrail, ruta: Path | None = None) -> None:
    """Cambia el `guardrail` de un proyecto en `projects.yml`, y nada más (C-0588, decisión 515).

    Es el botón del dueño en la pantalla del proyecto: la regla dura 7 pide
    cambiar el guardrail antes de actuar sobre un `never`, y hasta ahora el
    único camino era el YAML a mano. Lo llama sólo `web.py`; ni el secretario,
    ni el orquestador, ni el MCP (lo fija un test): algo que actúa solo no se
    afloja la cerradura a sí mismo.

    `de` es el nivel que el dueño tenía delante al pulsar, y se comprueba bajo
    el cerrojo: si entretanto alguien lo cambió —otra pestaña, el YAML a
    mano—, su sí era a otra cosa y no se escribe. Lo demás, como `poner_estado`.
    """
    niveles = get_args(Guardrail)
    for x in (nivel, de):
        if x not in niveles:
            raise YamlInvalido(f"«{x}» no es un guardrail: son {', '.join(niveles)}.")
    _poner_campo(id, "guardrail", nivel, de=de, ruta=ruta)


#: El valor que rige cuando la entrada no trae el campo: lo que pone `cargar`.
_POR_OMISION = {"status": "activo", "guardrail": "ask"}


def _poner_campo(id: str, campo: str, valor: str, de: str | None = None,
                 ruta: Path | None = None) -> None:
    """Pone `campo: valor` en la entrada `id` editando sólo esa línea.

    Con `de`, sólo si el valor actual sigue siendo ése. Si ya vale `valor`, no
    toca el archivo. Antes de escribir comprueba con el lector estricto que el
    documento nuevo es el viejo salvo ese campo."""
    ruta = ruta or config.projects_yml()
    with _en_exclusiva(ruta):
        if not ruta.exists():
            raise YamlInvalido(f"No encuentro `{ruta}`.")
        viejo = _leer(ruta)
        crudos = viejo.get("proyectos") if isinstance(viejo, dict) else None
        if not isinstance(crudos, list):
            raise YamlInvalido("`projects.yml` no tiene una lista `proyectos:`.")
        i = next((n for n, c in enumerate(crudos)
                  if isinstance(c, dict) and str(c.get("id") or "") == id), None)
        if i is None:
            raise YamlInvalido(f"No hay ningún proyecto «{id}» en `projects.yml`.")
        actual = crudos[i].get(campo, _POR_OMISION[campo])
        if de is not None and actual != de:
            raise YamlInvalido(
                f"El {campo} de «{id}» ya no es «{de}» sino «{actual}»: alguien lo "
                "cambió mientras mirabas. Vuelve a mirarlo antes de decidir."
            )
        if actual == valor:
            return

        texto = ruta.read_text(encoding="utf-8")
        nuevo = _texto_con_campo(texto, i, id, campo, valor)

        esperado = {**viejo, "proyectos": list(crudos)}
        esperado["proyectos"][i] = {**crudos[i], campo: valor}
        try:
            comprobado = yaml.load(nuevo, _SinDuplicados) or {}
        except yaml.YAMLError as exc:
            raise YamlInvalido(f"El resultado no sería YAML válido: {exc}") from exc
        if comprobado != esperado:
            raise YamlInvalido(
                f"Cambiar el {campo} de «{id}» habría tocado algo más que su línea "
                f"`{campo}:`. No se escribió: cámbialo a mano en `projects.yml`."
            )
        _escribir_atomico(ruta, nuevo)


def _texto_con_campo(texto: str, i: int, id: str, campo: str, valor: str) -> str:
    """`texto` con la línea `campo:` del proyecto `i` puesta a `valor`.

    Las posiciones salen de `yaml.compose` con el cargador de Python puro: sus
    columnas cuentan caracteres, y aquí se corta por columna. Sólo se acepta
    `campo:` con su valor en la misma línea; un valor en otra (un bloque, un
    alias que apunta a otro sitio) haría cortar donde no es."""
    raiz = yaml.compose(texto, Loader=yaml.SafeLoader)
    lista = None
    if isinstance(raiz, yaml.MappingNode):
        lista = next((v for k, v in raiz.value if k.value == "proyectos"), None)
    if not isinstance(lista, yaml.SequenceNode) or i >= len(lista.value):
        raise YamlInvalido("No encuentro la lista `proyectos:` en el texto.")
    entrada = lista.value[i]
    if lista.flow_style or not isinstance(entrada, yaml.MappingNode) or entrada.flow_style:
        raise YamlInvalido(
            f"«{id}» está escrito en una sola línea (`{{id: …}}`) y aquí no se "
            "reescribe a ciegas. Pásalo a la forma de bloque, un campo por "
            f"línea, o cambia su `{campo}:` a mano."
        )
    filas = texto.splitlines(keepends=True)
    campos = {k.value: (k, v) for k, v in entrada.value if isinstance(k, yaml.ScalarNode)}

    if campo in campos:
        clave, actual = campos[campo]
        if (not isinstance(actual, yaml.ScalarNode)
                or actual.start_mark.line != clave.start_mark.line
                or actual.end_mark.line != clave.start_mark.line):
            raise YamlInvalido(
                f"El `{campo}:` de «{id}» no está escrito en una sola línea, así "
                "que no se toca. Cámbialo a mano en `projects.yml`."
            )
        n = clave.start_mark.line
        fila = filas[n]
        filas[n] = fila[:actual.start_mark.column] + valor + fila[actual.end_mark.column:]
        return "".join(filas)

    clave, actual = campos["id"]
    if actual.end_mark.line != clave.start_mark.line:
        raise YamlInvalido(f"El `id:` de «{id}» ocupa más de una línea: no sé dónde añadir `{campo}:`.")
    n = clave.start_mark.line
    fin = "\r\n" if filas[n].endswith("\r\n") else "\n"
    if not filas[n].endswith("\n"):
        filas[n] += fin
    filas.insert(n + 1, " " * clave.start_mark.column + f"{campo}: {valor}{fin}")
    return "".join(filas)


def _normalizar(ruta: str) -> str:
    return str(Path(ruta).expanduser()).rstrip("/")


#: Cuánto se fía lo que encontró un `patron` (C-0415): un repo recién clonado
#: debajo tarda hasta esto en aparecer. Lo aceptó el dueño el 13-nov.
PLAZO_PATRON = 60


def _coincidencias(raiz: Path, relativo: str) -> tuple[str, ...]:
    """Las carpetas con `.git` que encajan en `relativo` bajo `raiz`, ordenadas.

    Sin memoria: es lo caro (un `stat` por candidata, sobre 9p en el disco de
    Windows). `()` si la raíz no existe; `OSError` si existe y no se deja leer.
    Una tupla de cadenas, para que lo recordado no lo pueda cambiar nadie."""
    if not raiz.is_dir():
        return ()
    return tuple(sorted(
        str(c).rstrip("/") for c in raiz.glob(relativo)
        if c.is_dir() and (c / ".git").exists()
    ))


#: Los patrones `(id, raíz, relativo)` que están en racha de no dejarse leer,
#: para decirlo al empezar y al acabar y no en cada lectura: el latido lee el
#: registro cada 20 s y una racha de OneDrive dura horas (regla 21 sin ruido).
#: No guarda nada leído: lo leído vive en `recordar`.
_ILEGIBLES: set[tuple[str, str, str]] = set()
_CERROJO_ILEGIBLES = threading.Lock()


def _decir_racha(racha: tuple[str, str, str], mensaje: str | None) -> None:
    """`mensaje` al empezar una racha de un patrón ilegible; con None, que
    terminó, si había una."""
    with _CERROJO_ILEGIBLES:
        if mensaje is None:
            if racha not in _ILEGIBLES:
                return
            _ILEGIBLES.discard(racha)
            mensaje = f"[registro] «{racha[0]}»: {racha[1]} vuelve a leerse"
        elif racha in _ILEGIBLES:
            return
        else:
            _ILEGIBLES.add(racha)
    print(mensaje, flush=True)


def _expandir_patron(asiento: str | None, patron: str, id_: str, *,
                     estricto: bool = False) -> tuple[list[Ruta], bool]:
    """`- patron: "*/repos/*"` → un `Ruta` por cada repo git que encaje (decisión 150),
    y si se pudo leer.

    Para un asiento que **contiene** repos —un workspace con `{ambiente}/repos/`—
    listarlos uno a uno en `projects.yml` es una lista que caduca en cuanto se
    clona el siguiente. El patrón declara la intención y se resuelve al leer,
    contra el disco, que es lo que la regla dura 1 pide: nada aquí que no se
    pueda reconstruir escaneando.

    Sólo entran las carpetas con `.git` (directorio o archivo, para que los
    worktrees cuenten): lo demás bajo `repos/` no se mide, y medirlo daría un
    cero que se lee como «todo a salvo». Un patrón sin coincidencias no es un
    error: un workspace recién instalado está vacío a propósito.

    Lo encontrado se recuerda `PLAZO_PATRON` segundos en este proceso
    (`recordar.por_tiempo`, C-0415): eran 0,48 de los 0,53 s de `cargar`, en
    cada latido, en cada vuelta del secretario y en cada portada. La clave
    lleva la raíz ya resuelta, no el patrón escrito: dos asientos con
    `*/repos/*` no se pisan. `estricto` expande en fresco y ni lee ni escribe
    lo recordado: quien protege con esto no se fía de ello (decisión 410).

    Si el disco no deja leer (C-0435), lo que no se pudo leer no es «no hay»:
    sin `estricto` se sirve la última expansión buena si la hubo
    (`recordar.ultimo`, de cuando sea: no es lo recordado un minuto, y no lo
    renueva), y el segundo valor dice `False` para que `cargar` lo marque en
    `Proyecto.patrones_sin_leer`. Con `estricto`, el `OSError` sube.
    """
    if not patron:
        raise KeyError("patron vacío")
    raiz = Path(patron).expanduser()
    if not raiz.is_absolute():
        if not asiento:
            raise YamlInvalido(
                f"El `patron` «{patron}» de «{id_}» es relativo y el proyecto no "
                "tiene `asiento` contra el que resolverlo."
            )
        raiz = Path(asiento)
        relativo = patron
    else:
        # `Path.glob` no acepta patrones absolutos: se separa la raíz fija.
        partes = raiz.parts
        fijas = []
        for parte in partes:
            if any(c in parte for c in "*?["):
                break
            fijas.append(parte)
        raiz = Path(*fijas) if fijas else Path("/")
        relativo = str(Path(*partes[len(fijas):]))
    clave = ("registry.patron", str(raiz), relativo)
    racha = (id_, str(raiz), relativo)
    try:
        if estricto:
            encontradas = _coincidencias(raiz, relativo)
        else:
            # Un fallo de lectura no se recuerda: `por_tiempo` no guarda si
            # calcular lanza, así que la llamada siguiente lo reintenta.
            encontradas = recordar.por_tiempo(
                clave, lambda: _coincidencias(raiz, relativo), PLAZO_PATRON)
    except OSError as exc:
        # Una carpeta que existe pero no se deja leer (OneDrive a medio
        # sincronizar dio EIO el 7-nov) lanzaba aquí, y `cargar` lo usa todo el
        # hub: el snapshotter dejó de latir. No tumba el registro y se dice en
        # voz alta, una vez por racha (reglas duras 2 y 21).
        if estricto:
            raise
        ultima = recordar.ultimo(clave)
        if ultima is None:
            que = "sin sus rutas hasta que se pueda"
        else:
            que = f"se usan las {len(ultima)} rutas de la última lectura buena hasta que se pueda"
        _decir_racha(racha, f"[registro] «{id_}»: no se puede leer {raiz} ({exc.strerror or exc}); "
                            f"{que}, y sus repos no se dan por desaparecidos (se apunta una vez por racha)")
        return [Ruta(ruta=r) for r in ultima or ()], False
    if not estricto:
        _decir_racha(racha, None)
    return [Ruta(ruta=r) for r in encontradas], True


def _filas_del_registro(proyectos: list[Proyecto]) -> tuple[dict[str, tuple], list[tuple]]:
    """Lo que dejaría escrito `sincronizar`: `{id: fila de proyecto}` y las
    filas de `proyecto_ruta` en el orden en que quedarían (por `rowid`)."""
    filas: dict[str, tuple] = {}
    rutas: dict[str, list[tuple]] = {}
    for p in proyectos:
        filas[p.id] = (p.id, p.nombre, p.dominio, p.tipo, p.asiento, p.estado_ref,
                       p.base_version, p.guardrail, p.status, p.nota)
        propias: list[tuple] = []
        vistas: set[str] = set()
        if p.asiento:
            propias.append((p.id, p.asiento, "asiento"))
            vistas.add(p.asiento)
        for r in p.rutas:
            if r.ruta not in vistas:
                vistas.add(r.ruta)
                propias.append((p.id, r.ruta, r.tipo))
        # Borrar y reinsertar las rutas de un proyecto las manda al final de
        # la tabla: sacar la clave y volver a ponerla imita ese orden.
        rutas.pop(p.id, None)
        rutas[p.id] = propias
    return filas, [fila for propias in rutas.values() for fila in propias]


def sincronizar(con: sqlite3.Connection, proyectos: list[Proyecto]) -> bool:
    """Refleja projects.yml en el índice. El YAML manda: lo que no está, se va.

    Devuelve si escribió. El latido lo llama cada 20 s y el registro casi nunca
    cambia: reescribirlo igual eran ~350 filas en autocommit y 1,6 MB de WAL
    por ciclo (C-0275). Así que primero se compara lo que se escribiría con lo
    que hay, y sólo si difiere se escribe, todo en una transacción —entre el
    `DELETE` de las rutas y sus `INSERT`, otra conexión veía un proyecto sin
    rutas—. Se compara con la base y no con una huella en memoria: otro proceso
    (la web al arrancar, un alta) también escribe aquí, y la base es la que
    lee todo el mundo. Rehacerlo entero sigue siendo correcto (regla dura 1).
    """
    if not proyectos:
        # Como siempre: un registro vacío no vacía el índice.
        return False
    filas, rutas = _filas_del_registro(proyectos)
    hay = {f[0]: tuple(f) for f in con.execute(
        "SELECT id, nombre, dominio, tipo, asiento, estado_ref, base_version,"
        " guardrail, status, nota FROM proyecto")}
    hay_rutas = [tuple(f) for f in con.execute(
        "SELECT proyecto_id, ruta, tipo FROM proyecto_ruta ORDER BY rowid")]
    if hay == filas and hay_rutas == rutas:
        return False

    # Si quien llama ya tiene una transacción abierta, se escribe dentro de la suya.
    with contextlib.nullcontext() if con.in_transaction else db.transaccion(con):
        for p in proyectos:
            con.execute(
                """INSERT INTO proyecto (id, nombre, dominio, tipo, asiento, estado_ref,
                                         base_version, guardrail, status, nota)
                   VALUES (?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     nombre=excluded.nombre, dominio=excluded.dominio,
                     tipo=excluded.tipo, asiento=excluded.asiento,
                     estado_ref=excluded.estado_ref,
                     base_version=excluded.base_version, guardrail=excluded.guardrail,
                     status=excluded.status, nota=excluded.nota""",
                filas[p.id],
            )
            con.execute("DELETE FROM proyecto_ruta WHERE proyecto_id=?", (p.id,))
            con.executemany(
                "INSERT INTO proyecto_ruta (proyecto_id, ruta, tipo) VALUES (?,?,?)",
                [fila for fila in rutas if fila[0] == p.id],
            )
        marcas = ",".join("?" * len(filas))
        con.execute(f"DELETE FROM proyecto WHERE id NOT IN ({marcas})", tuple(filas))
    return True


class Atribuidor:
    """Asigna un panel a un proyecto por la ruta más específica que lo contenga.

    Un proyecto tiene asiento y repos, y pueden estar en filesystems distintos:
    se orquesta desde /mnt/c mientras su código vive en ~/dev.
    """

    def __init__(self, proyectos: list[Proyecto]):
        pares: list[tuple[str, str]] = []
        for p in proyectos:
            for ruta in p.todas_las_rutas():
                pares.append((ruta, p.id))
        # Más larga primero: ~/dev/app-front gana sobre ~/dev.
        self._rutas = sorted(pares, key=lambda par: len(par[0]), reverse=True)

    def atribuir(self, cwd: str) -> str | None:
        cwd = _normalizar(cwd)
        for ruta, proyecto_id in self._rutas:
            if cwd == ruta or cwd.startswith(ruta + "/"):
                return proyecto_id
        return None


def de_carpeta(carpeta: str | Path) -> Proyecto | None:
    """El proyecto del registro al que pertenece `carpeta`, o None si no es de ninguno.

    Lee `projects.yml` en fresco, no el índice: lo usa quien decide si algo
    se puede hacer en esa carpeta por su guardrail (regla dura 7, C-0522), y
    ahí vale lo que el dueño escribió, no la última vuelta del snapshotter.
    Un registro que no se puede leer lanza su `YamlInvalido`: quien protege
    con él tiene que tratarlo como «no sé», nunca como «no es de nadie».
    """
    proyectos = cargar()
    pid = Atribuidor(proyectos).atribuir(str(Path(carpeta).expanduser()))
    return next((p for p in proyectos if p.id == pid), None)


@tiempos.medido
def atribuidor(con: sqlite3.Connection) -> Atribuidor:
    """El mismo repartidor que usa el snapshotter, armado desde el índice.

    Reutilizarlo en vez de reescribir el criterio es lo que evita que un mismo
    directorio sea de dos proyectos distintos según quién pregunte: el panel lo
    vería de uno y el comando de otro, y sólo se notaría el día que importe.
    Vive junto a `Atribuidor` y no en `api` (C-0102): de quién es una ruta lo
    decide el registro, y `sincronizar`, que llena `proyecto_ruta`, es suyo.
    """
    rutas: dict[str, list[Ruta]] = {}
    for f in con.execute("SELECT proyecto_id, ruta, tipo FROM proyecto_ruta"):
        rutas.setdefault(f["proyecto_id"], []).append(Ruta(ruta=f["ruta"], tipo=f["tipo"]))
    # `nombre` no lo mira el repartidor; se rellena porque el modelo lo exige.
    return Atribuidor([Proyecto(id=pid, nombre=pid, rutas=rs) for pid, rs in rutas.items()])
