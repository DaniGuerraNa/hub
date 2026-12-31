"""Una imagen que sólo sabe su tamaño y guardarse como algo que empieza por JPEG."""


class _Imagen:
    def __init__(self, tam):
        self.width, self.height = tam

    def convert(self, _):
        return self

    def resize(self, tam):
        return _Imagen(tam)

    def thumbnail(self, _):
        pass

    def save(self, destino, *_, **__):
        datos = b"\xff\xd8 una foto inventada \xff\xd9"
        if hasattr(destino, "write"):
            destino.write(datos)
        else:
            with open(destino, "wb") as f:
                f.write(datos)


def frombytes(_, tam, __):
    return _Imagen(tam)
