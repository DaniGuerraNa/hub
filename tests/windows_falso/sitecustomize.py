"""Lo carga Python al arrancar: hace que `FALSO_NOMBRE` (el nombre del hub en la
red privada) resuelva a esta máquina. Así el agente manda ese `Host` de verdad,
como llega por `tailscale serve`, sin tocar el DNS de nadie."""
import os
import socket

_nombre, _de_verdad = os.environ.get("FALSO_NOMBRE"), socket.getaddrinfo


def _resolver(host, *a, **k):
    return _de_verdad("127.0.0.1" if _nombre and host == _nombre else host, *a, **k)


socket.getaddrinfo = _resolver
