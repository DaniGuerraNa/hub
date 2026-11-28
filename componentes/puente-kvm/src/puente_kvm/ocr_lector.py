"""Lee el texto de una imagen PNG que llega por la entrada estándar (C-0512 del hub, fase 3).

Corre con el Python de **su propio entorno** (`ocr.py` lo instala aparte,
`PUENTE_HOME/ocr/`), no con el del puente: el lector (RapidOCR con
onnxruntime) pesa cientos de MB y es opcional, y así el puente no depende de
él para arrancar. Por eso aquí no se importa nada del puente.

Lo que lee es un trozo de la pantalla de trabajo: **no se escribe a disco**,
ni la imagen ni el texto. Entra por stdin, sale por stdout (una línea JSON
con la lista de textos, de arriba abajo) y se olvida.

Se lanza una vez por aviso nuevo (~1,2 s con el modelo cargándose cada vez,
medido): los avisos son pocos, y así el modelo no ocupa memoria el resto del
día.
"""

import io
import json
import sys


def _lector():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR()


def leer(lector, png: bytes) -> list[str]:
    import numpy as np
    from PIL import Image

    img = Image.open(io.BytesIO(png)).convert("RGB")
    # Pequeño, el modelo de detección pierde letras: se amplía al doble.
    if img.height < 200:
        img = img.resize((img.width * 2, img.height * 2))
    resultado, _ = lector(np.asarray(img)[:, :, ::-1])
    cajas = sorted(resultado or [], key=lambda r: (min(p[1] for p in r[0]), min(p[0] for p in r[0])))
    return [str(r[1]) for r in cajas if r[1]]


def main() -> int:
    if "--probar" in sys.argv:
        _lector()
        print(json.dumps({"listo": True}))
        return 0
    print(json.dumps({"textos": leer(_lector(), sys.stdin.buffer.read())}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
