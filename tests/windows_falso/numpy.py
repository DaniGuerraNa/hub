"""Lo justo de numpy que usa el agente para saber si la pantalla cambió: aquí
cambia siempre, así cada segundo da una foto."""
int16 = "int16"


class _Matriz:
    def __sub__(self, _):
        return self

    def mean(self):
        return 99.0


def asarray(*_, **__):
    return _Matriz()


def abs(m):  # noqa: A001 — el nombre es el de numpy
    return m
