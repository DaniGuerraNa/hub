"""Un túnel entre el navegador y el puente que se congela sin cerrar nada: así es
quedarse sin cobertura. Los WebSocket siguen «abiertos» y lo mandado se guarda en
el camino hasta que vuelve (C-0601 del hub). Con `retraso`, los segundos que tarda
todo en cruzarlo, en cada sentido: una red viva y muy lenta."""

import asyncio
import contextlib
import threading

import httpx
import uvicorn

from puente_kvm import config
from puente_kvm.app import crear_app

from .conftest import puerto_libre


class Red:
    def __init__(self):
        self.bucle, self.paso, self.extremos = asyncio.new_event_loop(), None, []
        self.retraso = 0.0

    def cortar(self):
        self.bucle.call_soon_threadsafe(self.paso.clear)

    def volver(self):
        self.bucle.call_soon_threadsafe(self.paso.set)

    def matar(self):
        """Se cae del todo: lo que iba por el camino se pierde."""
        def ya():
            for e in self.extremos:
                with contextlib.suppress(Exception):
                    e.transport.abort()
            self.extremos.clear()
        self.bucle.call_soon_threadsafe(ya)


@contextlib.contextmanager
def con_red(aparato):
    """El puente servido detrás del túnel: (dirección, red)."""
    red, dentro, fuera = Red(), puerto_libre(), puerto_libre()
    base = f"127.0.0.1:{fuera}"
    config.PUERTO = fuera
    servidor = uvicorn.Server(uvicorn.Config(crear_app(aparato, hosts={base}), host="127.0.0.1", port=dentro,
                                             log_level="error", timeout_graceful_shutdown=2))
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    listo, fin = threading.Event(), asyncio.Event()

    async def pasar(de, a):
        # Leer y entregar, por separado: si no, el retraso se sumaría trozo a trozo.
        camino = asyncio.Queue(64)

        async def leer():
            with contextlib.suppress(OSError):
                while datos := await de.read(65536):
                    await camino.put((red.bucle.time() + red.retraso, datos))
            await camino.put(None)
        leyendo = asyncio.ensure_future(leer())
        with contextlib.suppress(OSError):
            while (trozo := await camino.get()) is not None:
                await asyncio.sleep(max(0, trozo[0] - red.bucle.time()))
                await red.paso.wait()
                a.write(trozo[1])
                await a.drain()
        leyendo.cancel()
        with contextlib.suppress(Exception):
            a.close()

    async def atender(lee, escribe):
        await red.paso.wait()
        try:
            lee2, escribe2 = await asyncio.open_connection("127.0.0.1", dentro)
        except OSError:
            escribe.close()
            return
        red.extremos += [escribe, escribe2]
        await asyncio.gather(pasar(lee, escribe2), pasar(lee2, escribe))

    async def servir():
        red.paso = asyncio.Event()
        red.paso.set()
        s = await asyncio.start_server(atender, "127.0.0.1", fuera)
        listo.set()
        await fin.wait()
        s.close()
        for t in asyncio.all_tasks():
            if t is not asyncio.current_task():
                t.cancel()

    def correr():
        asyncio.set_event_loop(red.bucle)
        red.bucle.run_until_complete(servir())
    tunel = threading.Thread(target=correr, daemon=True)
    tunel.start()
    assert listo.wait(5)
    for _ in range(100):
        with contextlib.suppress(httpx.HTTPError):
            httpx.get(f"http://{base}/api/estado", timeout=1)
            break
        threading.Event().wait(0.05)
    try:
        yield f"http://{base}", red
    finally:
        red.volver()
        red.matar()
        servidor.should_exit = True
        hilo.join(5)
        red.bucle.call_soon_threadsafe(fin.set)
        tunel.join(3)
