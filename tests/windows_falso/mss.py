"""Dos monitores inventados, para correr el agente de Windows en Linux."""


class _Foto:
    def __init__(self, m):
        self.size = (m["width"], m["height"])
        self.rgb = b""


class MSS:
    monitors = [{"left": 0, "top": 0, "width": 3840, "height": 1080},
                {"left": 0, "top": 0, "width": 1920, "height": 1080},
                {"left": 1920, "top": 0, "width": 1920, "height": 1080}]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def grab(self, m):
        return _Foto(m)
