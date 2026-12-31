"""Un micrófono que entrega siempre la misma muestra: `FALSO_MICRO` (3000)."""
import os
import struct
import threading
import time

TASA = 16000


def query_hostapis():
    return [{"name": "Windows WASAPI"}]


def query_devices(_n=None, _tipo=None):
    d = {"name": "Micrófono de prueba", "max_input_channels": 1, "hostapi": 0, "default_samplerate": TASA}
    return d if _tipo else [d]


class RawInputStream:
    def __init__(self, callback, **_):
        self._dar, self._fin = callback, threading.Event()
        self._trozo = struct.pack("<h", int(os.environ.get("FALSO_MICRO", "3000"))) * (TASA // 10)

    def _correr(self):
        while not self._fin.wait(0.1):
            self._dar(self._trozo, TASA // 10, time.time(), None)

    def __enter__(self):
        self._hilo = threading.Thread(target=self._correr, daemon=True)
        self._hilo.start()
        return self

    def __exit__(self, *_):
        self._fin.set()
        self._hilo.join()
        return False
