"""Lo que parece una llave, por su nombre o por la carpeta en que vive.

Lo usan quienes abren archivos de un proyecto: el secretario, que los lee
para el modelo (decisión 336), y el gestor de archivos, que los abre y los
cambia en la web (C-0526). Vivía en `secretario.archivos`; con dos lectores
pasa aquí, para que la lista sea una sola y el gestor no dependa del
secretario.

🔴 Es una red, no una garantía (decisión 203 y regla dura 22): un nombre que
no casa con ningún patrón puede guardar una llave igual. Sirve para no abrir
lo evidente por descuido, no para prometer que nada sensible se abre.
"""

from __future__ import annotations

import fnmatch
from collections.abc import Iterable

#: Lo que nunca se abre, por nombre de archivo.
LLAVES = (".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*", "*.keystore",
          ".npmrc", ".pypirc", ".pgpass", ".netrc", "credentials", "credentials.json", "*.kdbx",
          "*credential*", "*secret*", "*password*", "*keystore*", "*truststore*", "application-prod.y*ml")
#: Carpetas que no se abren nunca, estén donde estén.
CARPETAS_LLAVE = {"secrets", "secretos", ".secretos", ".ssh", ".aws", ".gnupg"}


def es_llave(nombre: str) -> bool:
    return any(fnmatch.fnmatch(nombre.lower(), patron) for patron in LLAVES)


def en_carpeta_llave(partes: Iterable[str]) -> bool:
    """Si alguno de los tramos de una ruta es una carpeta de llaves."""
    return any(parte.lower() in CARPETAS_LLAVE for parte in partes)
