"""Agente de reuniones para Windows. Graba cuando el hub se lo pide.

Por qué así:
- Corre en Windows y en TU sesión (tarea programada al iniciar sesión): sólo
  ahí se ve el escritorio y el audio de las aplicaciones. Lanzado desde WSL
  caería en la sesión 0, que no ve ninguna de las dos cosas.
- No escucha en ningún puerto: PREGUNTA al hub cada segundo («¿grabo?»).
  Desde Windows se llega al hub de WSL; al revés, con WSL en NAT, no. Y un
  puerto que no se abre no hay que protegerlo.
- Graba tres cosas por separado:
    reunion.wav  el audio SÓLO de la aplicación elegida (WASAPI process
                 loopback vía proctap): otra música o un vídeo no entran.
    micro.wav    tu micrófono, aparte: así se sabe qué dijiste tú.
    fotos/       el monitor donde está la ventana de la app (o el elegido),
                 a 1 fps, guardando sólo los fotogramas que CAMBIAN (una
                 diapositiva quieta es una foto).
- Si el hub está en OTRA máquina, al terminar le sube la grabación por partes.
  Lo dice el hub en cada latido (`subir`): en la misma máquina, o con un hub de
  antes, se queda aquí y punto. Su copia no la borra nunca.
"""
import argparse
import base64
import hashlib
import io
import json
import os
import platform
import queue
import re
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import wave
from pathlib import Path

VERSION = "0.6.0"
HUB = os.environ.get("REUNIONES_HUB", "http://127.0.0.1:8787")
# Las grabaciones y el log van junto a la carpeta del agente (`<base>\agente`
# → `<base>\grabaciones`, `<base>\agente.log`): así el agente funciona donde lo
# pongas, y el hub encuentra las grabaciones sabiendo sólo dónde está él.
AQUI = Path(__file__).resolve().parent
RAIZ = Path(os.environ.get("REUNIONES_RAIZ") or AQUI.parent / "grabaciones")
LOG = Path(os.environ.get("REUNIONES_LOG") or AQUI.parent / "agente.log")
UMBRAL_CAMBIO = float(os.environ.get("REUNIONES_UMBRAL", "4.0"))   # media de |diferencia| en 0-255
ANCHO_MAX = 1600
TOPE_FOTO = 700_000        # el mismo que admite el hub (`reuniones.TOPE_FOTO`)


def log(*a):
    linea = time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(x) for x in a)
    print(linea, flush=True)
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(linea + "\n")
    except OSError:
        pass


TOKEN = Path(os.environ.get("REUNIONES_TOKEN_ARCHIVO") or Path(__file__).with_name("token"))


class SinLlave(Exception):
    """El hub no acepta la llave: falta el archivo `token` o es una vieja. Desde
    otra máquina lo dice la puerta, con un 403 (`puerta`)."""

    def __init__(self, puerta=False):
        super().__init__()
        self.puerta = puerta


def llave():
    """La llave con la que el agente demuestra al hub que es él (decisión 280
    del hub). Se lee en CADA llamada: así, al sacar una nueva desde la pantalla
    Reuniones —que la escribe en este archivo— vale al momento, sin reiniciar."""
    if os.environ.get("REUNIONES_TOKEN"):
        return os.environ["REUNIONES_TOKEN"].strip()
    try:
        return TOKEN.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _cabeceras(tipo):
    c = {"Content-Type": tipo}
    if (k := llave()):
        c["X-Reuniones-Token"] = k
    return c


def _post(ruta, datos=None, cuerpo=None, tipo="application/json", timeout=5):
    data = cuerpo if cuerpo is not None else json.dumps(datos or {}).encode()
    req = urllib.request.Request(HUB + ruta, data=data, method="POST", headers=_cabeceras(tipo))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise SinLlave(e.code == 403) from None
        raise


# ─────────────────────────── qué hay en la máquina ───────────────────────────

def monitores():
    import mss
    with mss.MSS() as s:
        # s.monitors[0] es el escritorio entero; los demás, uno por pantalla.
        return [{"n": i, "izq": m["left"], "arr": m["top"], "ancho": m["width"], "alto": m["height"]}
                for i, m in enumerate(s.monitors) if i > 0]


def miniatura(n: int) -> bytes:
    import mss
    from PIL import Image
    with mss.MSS() as s:
        img = s.grab(s.monitors[n])
    im = Image.frombytes("RGB", img.size, img.rgb)
    im.thumbnail((480, 270))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=70)
    return b.getvalue()


def microfonos():
    import sounddevice as sd
    hostapis = sd.query_hostapis()
    out = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0 and "WASAPI" in hostapis[d["hostapi"]]["name"]:
            out.append({"n": i, "nombre": d["name"]})
    return out


def apps_con_audio():
    """Aplicaciones con una sesión de audio abierta (las que pueden sonar), y si
    está SONANDO ahora. Teams abre la suya al entrar en una llamada.

    Un mismo nombre tiene muchos procesos (Teams, Spotify, el navegador): el que
    importa es el dueño de la sesión de audio, y de ése se da el pid. Si hay
    varias sesiones, gana la activa."""
    from pycaw.pycaw import AudioUtilities
    vistas = {}
    for s in AudioUtilities.GetAllSessions():
        if not s.Process:
            continue
        try:
            nombre, pid, activa = s.Process.name(), s.Process.pid, s.State == 1
        except Exception:
            continue
        if nombre not in vistas or (activa and not vistas[nombre]["activa"]):
            vistas[nombre] = {"nombre": nombre, "pid": pid, "activa": activa}
    return [vistas[n] for n in sorted(vistas)]


def pid_de(nombre: str) -> int | None:
    for a in apps_con_audio():
        if a["nombre"].lower() == nombre.lower():
            return a["pid"]
    return None


# ─────────────────── en qué monitor está la ventana de la app ───────────────────
# El monitor se repetía de la grabación anterior y, al mover Teams a otra
# pantalla, se grabó semanas la que no era. Ahora se mira dónde está la ventana.
# Medido con Teams en una llamada: dos ventanas visibles del proceso, la de la
# reunión («<asunto> | Microsoft Teams») y la principal («Chat | Microsoft
# Teams»). Y sus ventanas son de OTRO proceso que la sesión de audio: se buscan
# por nombre, no por el pid de la orden.

# Primer tramo del título de la ventana PRINCIPAL de Teams, según la sección
# abierta. Una ventana que no empieza así es la de la reunión.
SECCIONES_PRINCIPAL = {
    "chat", "actividad", "calendario", "teams", "llamadas", "archivos", "onedrive", "aplicaciones",
    "comunidades", "personas", "copilot", "activity", "calendar", "calls", "files", "apps",
    "communities", "people", "microsoft teams",
}
REVISAR_MONITOR_S = 15
MINIMA = (200, 150)        # menos que esto es un aviso o una miniatura, no la reunión


def elegir_ventana(ventanas: list[dict], preferida=None) -> dict | None:
    """La ventana de la reunión entre las de la app (en orden Z, la de arriba primero).

    Se queda con la que ya seguía mientras exista: así no salta de pantalla
    porque alguien abra el chat principal en otra."""
    utiles = [v for v in ventanas if v["ancho"] >= MINIMA[0] and v["alto"] >= MINIMA[1]]
    if not utiles:
        return None
    if preferida is not None:
        for v in utiles:
            if v["hwnd"] == preferida:
                return v
    reunion = [v for v in utiles
               if (v.get("titulo") or "").split("|")[0].strip().lower() not in SECCIONES_PRINCIPAL]
    return (reunion or utiles)[0]


def monitor_de(ventana: dict, monitores: list[dict]) -> int | None:
    """El monitor que más superficie tiene de la ventana (una maximizada asoma
    8 px a los lados, así que no vale mirar una esquina)."""
    mejor, area_mejor = None, 0
    for m in monitores:
        ancho = min(ventana["izq"] + ventana["ancho"], m["izq"] + m["ancho"]) - max(ventana["izq"], m["izq"])
        alto = min(ventana["arr"] + ventana["alto"], m["arr"] + m["alto"]) - max(ventana["arr"], m["arr"])
        area = max(0, ancho) * max(0, alto)
        if area > area_mejor:
            mejor, area_mejor = m["n"], area
    return mejor


def ventanas_de(nombre: str) -> list[dict]:
    """Ventanas visibles, sin minimizar ni ocultas por el sistema, de los
    procesos que se llaman `nombre`, en orden Z. Sólo en Windows.

    Las coordenadas salen en píxeles reales porque mss ya hizo el proceso
    consciente del DPI, igual que las de sus monitores."""
    import ctypes
    from ctypes import wintypes
    u32, k32, dwm = ctypes.windll.user32, ctypes.windll.kernel32, ctypes.windll.dwmapi
    # Tipos declarados: sin ellos un HWND o un handle pasan como int de 32 bits.
    H, P = wintypes.HWND, ctypes.POINTER
    for f, args, res in (
            (u32.IsWindowVisible, [H], wintypes.BOOL), (u32.IsIconic, [H], wintypes.BOOL),
            (u32.GetWindowThreadProcessId, [H, P(wintypes.DWORD)], wintypes.DWORD),
            (u32.GetWindowRect, [H, P(wintypes.RECT)], wintypes.BOOL),
            (u32.GetWindowTextW, [H, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
            (dwm.DwmGetWindowAttribute, [H, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD], ctypes.c_long),
            (k32.OpenProcess, [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE),
            (k32.QueryFullProcessImageNameW, [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                              P(wintypes.DWORD)], wintypes.BOOL),
            (k32.CloseHandle, [wintypes.HANDLE], wintypes.BOOL)):
        f.argtypes, f.restype = args, res
    nombre = nombre.lower()
    nombres: dict[int, str] = {}

    def proceso(pid: int) -> str:
        if pid not in nombres:
            nombres[pid] = ""
            h = k32.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
            if h:
                try:
                    buf = ctypes.create_unicode_buffer(1024)
                    tam = wintypes.DWORD(1024)
                    if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(tam)):
                        nombres[pid] = buf.value.rsplit("\\", 1)[-1].lower()
                finally:
                    k32.CloseHandle(h)
        return nombres[pid]

    vistas = []
    fallos = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cada(hwnd, _):
        # Una excepción aquí dentro no sale de EnumWindows: ctypes la tira a
        # stderr, donde nadie la ve, y la lista se queda a medias. Se guarda
        # y se relanza fuera (regla 21 del hub: un fallo no se calla).
        try:
            return _cada(hwnd)
        except Exception as e:
            fallos.append(e)
            return False

    def _cada(hwnd):
        if not u32.IsWindowVisible(hwnd) or u32.IsIconic(hwnd):
            return True
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if proceso(pid.value) != nombre:
            return True
        oculta = wintypes.DWORD()
        dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(oculta), 4)     # DWMWA_CLOAKED
        if oculta.value:
            return True
        r = wintypes.RECT()
        u32.GetWindowRect(hwnd, ctypes.byref(r))
        titulo = ctypes.create_unicode_buffer(300)
        u32.GetWindowTextW(hwnd, titulo, 300)
        vistas.append({"hwnd": int(hwnd), "titulo": titulo.value, "izq": r.left, "arr": r.top,
                       "ancho": r.right - r.left, "alto": r.bottom - r.top})
        return True

    u32.EnumWindows(cada, 0)
    if fallos:
        raise fallos[0]
    return vistas


# ─────────────────────────────── la grabación ───────────────────────────────

_TOMA = re.compile(r"(?:reunion|micro)(?:-(\d+))?\.wav")


class Grabacion:
    def __init__(self, orden: dict):
        self.id = orden["id"]
        self.dir = RAIZ / self.id
        (self.dir / "fotos").mkdir(parents=True, exist_ok=True)
        self.orden = orden
        self.inicio = self.inicio_toma = time.time()
        self.toma, self.tomas = 1, []
        self.parar_ = threading.Event()
        self.fin = None
        self.hilos = []
        self.fotos = 0
        self.errores = []
        self.proc_audio = None
        # El monitor que se graba de verdad y de dónde salió: «ventana» (donde
        # está la de la app), «heredado» (se pidió seguirla y no se encontró:
        # el de la orden) o «elegido» (la orden dice cuál).
        self.monitor = int(orden.get("monitor") or 1)
        self.monitor_origen = "elegido"
        self.cambios_monitor: list[dict] = []
        self.ventana = None
        self._fallo_ventanas = False
        self._retomar()

    def _retomar(self):
        """Si esta orden ya se estaba grabando —el agente se reinició a medias—,
        sigue en otra toma: `reunion-2.wav`, `micro-2.wav`. Antes se abrían otra
        vez los mismos archivos y se perdía lo grabado hasta ahí (C-0583 del hub).

        El inicio es el de la primera: los segundos de las fotos y los de la
        pantalla cuentan desde él, y cada toma dice cuándo empezó para que el
        procesado las una en su sitio."""
        audios = {}
        for p in self.dir.iterdir():
            if (m := _TOMA.fullmatch(p.name)):
                audios.setdefault(int(m[1] or 1), []).append(p.stat().st_mtime)
        try:
            meta = json.loads((self.dir / "meta.json").read_text(encoding="utf-8"))
            meta["inicio"] = float(meta["inicio"])
            for t in meta.get("tomas") or []:
                t["n"], t["inicio"] = int(t["n"]), float(t["inicio"])
        except FileNotFoundError:
            meta = {}
        except (OSError, ValueError, KeyError, TypeError) as e:
            log("meta.json no se entiende (el corte pudo pillarlo escribiéndose):", repr(e)[:200])
            meta = {}
        if not audios and not meta:
            return
        try:
            self.inicio = meta.get("inicio") or time.mktime(time.strptime(self.id[:15], "%Y%m%d-%H%M%S"))
        except ValueError:
            pass
        self.tomas = meta.get("tomas") or [{"n": 1, "inicio": self.inicio}]
        ultima = self.tomas[-1]
        if not ultima.get("fin"):
            # Nadie apuntó cuándo se cortó: lo dice la última vez que se
            # escribió su audio, que el relleno de silencio mantiene al día.
            fin = meta.get("fin") or max(audios.get(ultima["n"], [0]))
            if fin:
                ultima["fin"] = fin
        self.toma = max([*audios, *(t["n"] for t in self.tomas)]) + 1
        self.tomas.append({"n": self.toma, "inicio": self.inicio_toma})
        self.cambios_monitor = list(meta.get("cambios_monitor") or [])
        self.fotos = sum(1 for _ in (self.dir / "fotos").glob("*.jpg"))
        log("retomo", self.id, "en la toma", self.toma)

    def _abrir_pista(self, pista):
        """El archivo de esta toma, sólo si no existe (`x`): pase lo que pase,
        el agente no trunca un audio ya grabado."""
        nombre = pista if self.toma == 1 else f"{pista}-{self.toma}"
        return open(self.dir / f"{nombre}.wav", "xb")

    def meta(self, **extra):
        if self.tomas:
            extra = {"tomas": self.tomas, **extra}
        m = {"id": self.id, "inicio": self.inicio, "monitor": self.monitor,
             "monitor_pedido": self.orden.get("monitor"), "monitor_origen": self.monitor_origen,
             "cambios_monitor": self.cambios_monitor,
             "proceso": {"nombre": self.orden.get("app")}, "micro": self.orden.get("micro"),
             "titulo": self.orden.get("titulo", ""), "agente": VERSION, **extra}
        (self.dir / "meta.json").write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")

    def empezar(self):
        self.meta()
        for nombre, f in (("pantalla", self._pantalla), ("micro", self._micro), ("app", self._app)):
            h = threading.Thread(target=self._seguro, args=(nombre, f), daemon=True)
            h.start()
            self.hilos.append(h)
        log("grabando", self.id, self.orden)

    def _seguro(self, nombre, f):
        try:
            f()
        except Exception as e:
            self.errores.append(f"{nombre}: {e}")
            log("ERROR", nombre, traceback.format_exc())

    def _pantalla(self):
        import mss
        import numpy as np
        from PIL import Image
        anterior = None
        seguir = bool(self.orden.get("seguir_app") and self.orden.get("app"))
        with mss.MSS() as s:
            monitores = [{"n": i, "izq": m["left"], "arr": m["top"], "ancho": m["width"], "alto": m["height"]}
                         for i, m in enumerate(s.monitors) if i > 0]
            if self.monitor >= len(s.monitors):
                self.monitor = 1
            if seguir:
                self.monitor_origen = "heredado"
                self._seguir_ventana(monitores, int(time.time() - self.inicio), al_empezar=True)
                if self.monitor_origen == "heredado":
                    log("no encontré la ventana de", self.orden.get("app"), "→ monitor", self.monitor,
                        "de la orden")
                self.cambios_monitor.append({"segundo": int(self.inicio_toma - self.inicio), "monitor": self.monitor, "origen": self.monitor_origen})
                self.meta()
            mon = s.monitors[self.monitor]
            revisado = time.time()
            while not self.parar_.is_set():
                t0 = time.time()
                if seguir and t0 - revisado >= REVISAR_MONITOR_S:
                    revisado = t0
                    antes = len(self.cambios_monitor)
                    if self._seguir_ventana(monitores, int(t0 - self.inicio)):
                        mon = s.monitors[self.monitor]
                        anterior = None          # pantalla nueva: su primera foto se guarda
                    if len(self.cambios_monitor) != antes:
                        self.meta()              # también si sólo dejó de ser heredado
                img = s.grab(mon)
                im = Image.frombytes("RGB", img.size, img.rgb)
                huella = np.asarray(im.convert("L").resize((96, 54)), dtype=np.int16)
                if anterior is None or np.abs(huella - anterior).mean() > UMBRAL_CAMBIO:
                    anterior = huella
                    if im.width > ANCHO_MAX:
                        im = im.resize((ANCHO_MAX, round(im.height * ANCHO_MAX / im.width)))
                    seg = int(t0 - self.inicio)
                    im.save(self.dir / "fotos" / f"{seg:06d}.jpg", "JPEG", quality=72)
                    self.fotos += 1
                self.parar_.wait(max(0.0, 1.0 - (time.time() - t0)))

    def _seguir_ventana(self, monitores: list[dict], seg: int, al_empezar: bool = False) -> bool:
        """Mira dónde está ahora la ventana de la app. True si hay que cambiar
        de monitor. Si no la encuentra, se queda donde estaba: perder la
        reunión de vista un rato es mejor que saltar a una pantalla cualquiera."""
        try:
            ventanas = ventanas_de(str(self.orden["app"]))
        except Exception as e:      # sin ventanas no se para la grabación: se graba el que había
            if not self._fallo_ventanas:
                self._fallo_ventanas = True
                self.errores.append(f"ventanas: {e}")
                log("ERROR buscando la ventana", traceback.format_exc())
            return False
        v = elegir_ventana(ventanas, self.ventana)
        n = monitor_de(v, monitores) if v else None
        if n is None:
            return False
        self.ventana = v["hwnd"]
        cambia = n != self.monitor
        if cambia or self.monitor_origen != "ventana":
            if not al_empezar:   # la entrada del segundo 0 la pone _pantalla, con su origen
                self.cambios_monitor.append({"segundo": seg, "monitor": n, "origen": "ventana"})
            log(f"la ventana de {self.orden['app']} está en el monitor {n}")
        self.monitor, self.monitor_origen = n, "ventana"
        return cambia

    def _micro(self):
        import sounddevice as sd
        micro = self.orden.get("micro")
        if micro in (None, "", "ninguno"):
            return
        dev = int(micro) if str(micro).isdigit() else None
        info = sd.query_devices(dev, "input")
        tasa = int(info["default_samplerate"])
        with self._abrir_pista("micro") as f, wave.open(f, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(tasa)
            cola = queue.Queue()
            with sd.RawInputStream(device=dev, samplerate=tasa, channels=1, dtype="int16",
                                   callback=lambda d, f, t, s: cola.put(bytes(d))):
                while not self.parar_.is_set():
                    try:
                        w.writeframes(cola.get(timeout=0.5))
                    except queue.Empty:
                        pass
                while not cola.empty():
                    w.writeframes(cola.get())

    def _app(self):
        """El audio de la aplicación, con el CLI de proctap (s16le 48 kHz estéreo,
        formato documentado en su README).

        🔴 Windows sólo entrega audio mientras la aplicación SUENA: en silencio
        llegan unos pocos KB. Escrito tal cual, la pista se encoge y sus horas
        dejan de coincidir con el micro y las capturas (medido: 26 KB en 4 s).
        Así que se rellena con silencio según el reloj: la muestra N de la
        pista es siempre el instante en que empezó la toma + N/48000."""
        nombre = self.orden.get("app")
        if not nombre:
            return
        pid = self.orden.get("pid") or pid_de(nombre)
        exe = Path(sys.executable).with_name("proctap.exe")
        cmd = [str(exe) if exe.exists() else "proctap", "--stdout", "--format", "int16"]
        cmd += ["--pid", str(pid)] if pid else ["--name", nombre]
        self.proc_audio = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        TASA, BPF = 48000, 4                      # bytes por fotograma: 2 canales × 2 bytes
        cola = queue.Queue()

        def leer():
            while True:
                b = self.proc_audio.stdout.read1(65536) if hasattr(self.proc_audio.stdout, "read1") \
                    else self.proc_audio.stdout.read(4096)
                if not b:
                    cola.put(None)
                    return
                cola.put((time.time(), b))
        threading.Thread(target=leer, daemon=True).start()
        escritos = 0
        resto = b""
        with self._abrir_pista("reunion") as f, wave.open(f, "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(TASA)

            def rellenar_hasta(t):
                nonlocal escritos
                faltan = int((t - self.inicio_toma) * TASA) - escritos
                if faltan > 0:
                    w.writeframes(b"\x00" * (faltan * BPF))
                    escritos += faltan
            ultimo = time.time()
            while True:
                try:
                    x = cola.get(timeout=0.2)
                except queue.Empty:
                    if self.parar_.is_set():
                        break
                    # Sólo tras un rato SIN datos, y quedándose 0,5 s por detrás
                    # del reloj: lo que llega lo hace con retraso, y rellenar
                    # hasta «ahora» lo duplicaba (medido: 8 s daban 14,9 s).
                    if time.time() - ultimo > 0.5:
                        rellenar_hasta(time.time() - 0.5)
                    continue
                if x is None:
                    break
                ultimo, b = x
                b = resto + b
                n = len(b) // BPF
                resto = b[n * BPF:]
                w.writeframes(b[:n * BPF])
                escritos += n
            rellenar_hasta(time.time())
        err = self.proc_audio.stderr.read().decode(errors="replace").strip()
        if self.proc_audio.returncode not in (0, None) and not self.parar_.is_set():
            raise RuntimeError(f"proctap terminó ({self.proc_audio.returncode}): {err[-300:]}")

    def parar(self):
        """Se puede repetir si apuntarlo falló: el final es el de la primera
        vez. Uno más tarde que el audio parece una frecuencia mal declarada, y
        el procesado «corrige» un WAV que estaba bien (`tasa.py`)."""
        if self.fin is None:
            self.parar_.set()
            if self.proc_audio and self.proc_audio.poll() is None:
                self.proc_audio.terminate()
            for h in self.hilos:
                h.join(timeout=10)
            self.fin = time.time()
        if self.tomas:
            self.tomas[-1]["fin"] = self.fin
        self.meta(fin=self.fin, fotos=self.fotos, errores=self.errores)
        log("parada", self.id, f"{self.fin - self.inicio:.0f} s, {self.fotos} fotos", self.errores or "")

    def pantalla_ahora(self) -> dict | None:
        """La última captura, para el hub de otra máquina, que la pide cuando
        quiere saber si la reunión sigue en pantalla. Es la que ya está en
        disco: si la pantalla no cambia no hay otra, y sigue diciendo lo que
        se ve. Una que pese de más se manda más pequeña."""
        fotos = sorted((self.dir / "fotos").glob("*.jpg"))
        if not fotos:
            return None
        jpg = fotos[-1].read_bytes()
        if len(jpg) > TOPE_FOTO:
            from PIL import Image
            b = io.BytesIO()
            im = Image.open(io.BytesIO(jpg))
            im.thumbnail((1280, 1280))
            im.save(b, "JPEG", quality=60)
            jpg = b.getvalue()
        return {"id": self.id, "jpg": base64.b64encode(jpg).decode()} if len(jpg) <= TOPE_FOTO else None

    def estado(self):
        return {"id": self.id, "segundos": int(time.time() - self.inicio), "fotos": self.fotos,
                "errores": self.errores[-3:], "monitor": self.monitor, "monitor_origen": self.monitor_origen}


# ─────────────────────────────── el bucle ───────────────────────────────

# Lo que se abre además de pantallas del hub (desde la 0.4.0, decisión 505 del
# hub): una página http(s) y un archivo o carpeta que el hub ya comprobó que
# está en un lugar de la PC que se puede leer. 🔴 Se vuelve a comprobar aquí:
# `os.startfile` sobre un archivo es EJECUTARLO, así que sólo extensiones de
# ver. Fuera: ejecutables, guiones, accesos directos, instaladores, Office
# con macros (y el Office viejo, que también las lleva), HTML y lo que no
# esté en la lista. Lo mismo que `reuniones.EXTENSIONES_DE_VER` del hub.
EXTENSIONES_DE_VER = frozenset({
    ".pdf", ".txt", ".md", ".csv", ".log",
    ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".heic",
    ".mp3", ".wav", ".m4a", ".ogg", ".flac",
    ".mp4", ".mkv", ".mov", ".avi", ".webm",
})


def _url_valida(url: str) -> bool:
    """Sólo http o https, con su sitio, sin usuario delante, sin espacios ni
    caracteres de control: lo demás (`ms-settings:`, `file:`, `search-ms:`…)
    lo abriría Windows con el programa que tenga asociado."""
    from urllib.parse import urlsplit
    import unicodedata
    # Ni espacios, ni de control, ni invisibles (U+202E, de ancho cero): la
    # dirección que se aprueba tiene que decir lo que parece.
    if not url or len(url) > 2000 or any(unicodedata.category(c)[0] in "CZ" for c in url):
        return False
    try:
        u = urlsplit(url)
    except ValueError:
        return False
    # El sitio, en ASCII (un nombre internacional, en punycode): uno con
    # letras de otro alfabeto puede imitar a otro.
    return (u.scheme in ("http", "https") and bool(u.hostname) and u.netloc.isascii() and "@" not in u.netloc
            and "\\" not in url)


def abrir_web(url: str) -> bool:
    """Una página web en el navegador de esta PC."""
    if not _url_valida(url):
        log("dirección rechazada:", url[:120])
        return False
    import webbrowser
    webbrowser.open(url)
    log("abierta la web:", url[:120])
    return True


def _ruta_valida(ruta: str) -> str | None:
    """La ruta absoluta de un disco (`C:\\…`), ya resuelta, o None. Nada de red
    (`\\\\servidor`), de dispositivos (`\\\\?\\`), de flujos (`archivo:flujo`)
    ni de rutas relativas. Resuelta antes de mirar su extensión: un enlace
    `x.pdf` que apunte a un `.exe` no pasa."""
    import ntpath
    if not ruta or len(ruta) > 1000 or any(ord(c) < 32 for c in ruta) or "/" in ruta:
        return None
    if not (len(ruta) >= 3 and ruta[0].isalpha() and ruta[1:3] == ":\\") or ":" in ruta[2:]:
        return None
    real = os.path.realpath(ruta) if os.name == "nt" else ntpath.normpath(ruta)
    if not (len(real) >= 3 and real[0].isalpha() and real[1:3] == ":\\") or ":" in real[2:]:
        return None
    return real


def abrir_archivo(ruta: str) -> bool:
    """Un archivo de ver con su programa, o una carpeta en el Explorador."""
    real = _ruta_valida(ruta)
    if not real:
        log("ruta rechazada:", ruta[:120])
        return False
    if os.path.isdir(real):
        # Con `startfile`, como un doble clic: a `explorer.exe` las comas del
        # nombre le parecen separadores de sus opciones.
        os.startfile(real)
        log("abierta la carpeta:", real[:120])
        return True
    import ntpath
    if ntpath.splitext(real)[1].lower() not in EXTENSIONES_DE_VER or not os.path.isfile(real):
        log("archivo rechazado:", real[:120])
        return False
    os.startfile(real)
    log("abierto el archivo:", real[:120])
    return True


def abrir_pedido(p: dict) -> bool:
    """Lo que pide el hub, por su tipo. Sin tipo, una pantalla del hub (lo de
    antes de la 0.4.0)."""
    tipo = str(p.get("tipo") or "hub")
    destino = str(p.get("ruta") or "")
    if tipo == "hub":
        return abrir(destino)
    if tipo == "web":
        return abrir_web(destino)
    if tipo == "archivo":
        return abrir_archivo(destino)
    log("tipo de apertura desconocido:", tipo[:40])
    return False


def abrir(ruta: str) -> bool:
    """Una pantalla del hub en el navegador de esta PC (la pide el secretario).

    Sólo rutas del hub («/trabajo?slot=3»), pegadas a la dirección del hub que
    conoce el agente: aunque alguien escribiera una URL en la orden, no podría
    mandar el navegador a otra web."""
    if not ruta.startswith("/") or ruta.startswith("//") or "\\" in ruta:
        log("ruta rechazada:", ruta[:120])
        return False
    url = HUB.rstrip("/") + ruta
    if hasattr(os, "startfile"):
        os.startfile(url)
    else:
        import webbrowser
        webbrowser.open(url)
    log("abierta:", ruta[:120])
    return True


# ─────────────────────── subir lo grabado a otra máquina ───────────────────────

_ID = re.compile(r"\d{8}-\d{6}")
_SE_SUBE = re.compile(r"meta\.json|(?:reunion|micro)(?:-\d+)?\.wav|fotos/\d{6}\.jpg")


def _leer(p: Path) -> dict:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def marcar(d: Path, estado: str, **mas):
    """`subida.json`, junto a la grabación: «pendiente», «subida» o «rechazada».
    Se pone al EMPEZAR a grabar: si el agente muere entre parar y subir, al
    volver sabe que ésa falta. Sin marca no se sube: lo grabado antes de tener
    el hub en otra máquina es de aquí."""
    tmp = d / "subida.tmp"
    tmp.write_text(json.dumps({"estado": estado, "cuando": time.time(), **mas}), encoding="utf-8")
    os.replace(tmp, d / "subida.json")


def marcadas(estado: str) -> list[Path]:
    """Las terminadas (con `fin`) en ese estado, de la más vieja a la más nueva."""
    if not RAIZ.is_dir():
        return []
    return [d for d in sorted(RAIZ.iterdir()) if _ID.fullmatch(d.name)
            and _leer(d / "subida.json").get("estado") == estado and _leer(d / "meta.json").get("fin")]


def cerrar_cortadas(en_marcha: str | None) -> None:
    """Las que se quedaron a medias (se apagó la PC) y ya no se van a retomar:
    se les pone fin donde acabó su audio, para que lo grabado también llegue.
    `en_marcha` es la que el hub sigue pidiendo: ésa se retoma, no se cierra."""
    for d in sorted(RAIZ.iterdir()) if RAIZ.is_dir() else []:
        meta = _leer(d / "meta.json") if _ID.fullmatch(d.name) and d.name != en_marcha else {}
        if not meta.get("inicio") or meta.get("fin") or _leer(d / "subida.json").get("estado") != "pendiente":
            continue
        fin = max((p.stat().st_mtime for p in d.glob("*.wav")), default=(d / "meta.json").stat().st_mtime)
        meta.update(fin=max(fin, meta["inicio"]), cortada="el agente se cerró a mitad de la grabación")
        if meta.get("tomas"):
            meta["tomas"][-1].setdefault("fin", meta["fin"])
        (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        log("cierro", d.name, "que se quedó a medias")


class Rechazo(Exception):
    """El hub contestó que no, con su motivo."""

    def __init__(self, codigo, datos):
        super().__init__(str(datos.get("error") or f"el hub contestó {codigo}"))
        self.codigo, self.datos = codigo, datos


class Pausa(Exception):
    """Ha empezado una grabación, o el hub ya no deja subir."""


class Subidor(threading.Thread):
    """Sube lo pendiente, de una en una y sin estorbar: mientras se graba no
    sube nada, que la red es de la llamada."""

    CADA_S = 5
    ESPERA_MAX_S = 600

    def __init__(self, en_marcha: str | None = None):
        super().__init__(daemon=True)
        self.en_marcha = en_marcha
        self.permiso = threading.Event()
        self.ahora = {"id": "", "hechos": 0, "total": 0, "error": ""}
        self.resumen = {}
        self._sha = {}

    def cuenta(self) -> dict:
        """Lo que la pantalla del hub enseña de esto."""
        return {**self.ahora, **self.resumen, "carpeta": str(RAIZ)}

    def _resumir(self):
        subidas = marcadas("subida")
        self.resumen = {
            "pendientes": len(marcadas("pendiente")), "rechazadas": len(marcadas("rechazada")),
            "guardadas": len(subidas),
            "ocupa": sum(f.stat().st_size for d in subidas for f in d.rglob("*") if f.is_file())}

    def run(self):
        try:
            for d in marcadas("rechazada"):      # al arrancar, otra oportunidad
                marcar(d, "pendiente")
            cerrar_cortadas(self.en_marcha)
            self._resumir()
        except (OSError, ValueError, TypeError) as e:
            log("no pude mirar lo que falta por subir:", repr(e)[:200])
        fallos = 0
        while True:
            self.permiso.wait()
            try:
                pendientes = marcadas("pendiente")
                if not pendientes:
                    time.sleep(self.CADA_S)
                    continue
                self.resumen["pendientes"] = len(pendientes)
                self._una(pendientes[0])
                fallos = 0
            except Pausa:
                continue
            except Exception as e:
                fallos += 1
                motivo = "el hub no acepta la llave" if isinstance(e, SinLlave) else (str(e) or repr(e))[:300]
                if motivo != self.ahora["error"]:
                    log("no se pudo subir", self.ahora["id"], "—", motivo)
                self.ahora = {**self.ahora, "error": motivo}
                time.sleep(min(self.ESPERA_MAX_S, self.CADA_S * 2 ** min(fallos, 10)))

    def _una(self, d: Path):
        try:
            self.subir(d)
        except Rechazo as e:
            # Lo que no se arregla insistiendo no puede tapar a las siguientes.
            if not e.datos.get("definitivo"):
                raise
            log("el hub no quiere", d.name, "—", e)
            marcar(d, "rechazada", motivo=str(e))
            self.ahora = {"id": d.name, "hechos": 0, "total": 0, "error": str(e)}
        else:
            log("subida", d.name)
            marcar(d, "subida")
            self.ahora = {"id": "", "hechos": 0, "total": 0, "error": ""}
        self._resumir()

    def _seguir(self):
        if not self.permiso.is_set():
            raise Pausa()

    def _huella(self, p: Path) -> str:
        e = p.stat()
        clave = (str(p), e.st_size, e.st_mtime_ns)
        if clave not in self._sha:
            h = hashlib.sha256()
            with open(p, "rb") as f:
                while b := f.read(4 << 20):
                    self._seguir()
                    h.update(b)
            self._sha[clave] = h.hexdigest()
        return self._sha[clave]

    def _pedir(self, ruta, cuerpo=b"", timeout=120):
        req = urllib.request.Request(HUB + ruta, data=cuerpo, method="POST",
                                     headers=_cabeceras("application/octet-stream"))
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise SinLlave() from None
            try:
                datos = json.loads(e.read())
            except (OSError, ValueError):
                datos = {}
            raise Rechazo(e.code, datos if isinstance(datos, dict) else {}) from None

    def subir(self, d: Path):
        """Una grabación entera, desde donde se quedó. Vuelve sólo cuando el hub
        ha comprobado el SHA-256 de cada archivo; si no, lanza."""
        base = f"/api/reuniones/subida/{d.name}"
        archivos = {}
        for p in sorted(d.rglob("*")):
            ruta = p.relative_to(d).as_posix()
            if p.is_file() and _SE_SUBE.fullmatch(ruta):
                archivos[ruta] = p
        total = sum(p.stat().st_size for p in archivos.values())
        self.ahora = {"id": d.name, "hechos": 0, "total": total, "error": self.ahora["error"]}
        r = self._pedir(base + "/plan", json.dumps({"archivos": [
            {"ruta": ruta, "bytes": p.stat().st_size, "sha256": self._huella(p)}
            for ruta, p in archivos.items()]}).encode())
        if r.get("hecha"):
            return
        faltan = r["faltan"]
        hechos = total - sum(archivos[f["ruta"]].stat().st_size - f["desde"] for f in faltan)
        for f in faltan:
            desde = f["desde"]
            with open(archivos[f["ruta"]], "rb") as a:
                while True:
                    self._seguir()
                    self.ahora = {"id": d.name, "hechos": hechos, "total": total, "error": ""}
                    a.seek(desde)
                    if not (b := a.read(int(r["parte"]))):
                        break
                    donde = urllib.parse.urlencode({"ruta": f["ruta"], "desde": desde})
                    try:
                        hasta = self._pedir(f"{base}/parte?{donde}", b)["hasta"]
                    except Rechazo as e:
                        # Una parte que sí llegó y cuya respuesta se perdió.
                        hasta = e.datos.get("hasta")
                        if e.codigo != 409 or type(hasta) is not int or hasta <= desde:
                            raise
                    hechos, desde = hechos + hasta - desde, hasta
        self._seguir()
        self._pedir(base + "/cerrar", timeout=900)


_CANDADO = []            # vivo mientras lo esté el proceso: al morir lo suelta el sistema


def candado() -> bool:
    """Un solo agente en este Windows: dos contestan a la misma orden y graban
    los dos. False si ya hay otro.

    En Windows, un mutex con nombre de la sesión del usuario: lo suelta el
    sistema aunque al agente lo cierren de golpe, así que no puede quedarse
    puesto. Si no se puede ni preguntar, se arranca: peor que dos agentes es
    ninguno. `REUNIONES_CANDADO` da otro nombre, para probar uno al lado."""
    if os.name != "nt":                       # las pruebas, en Linux
        import fcntl
        import tempfile
        f = open(os.environ.get("REUNIONES_CANDADO") or Path(tempfile.gettempdir(), "reuniones-agente.lock"), "a")
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return False
        _CANDADO.append(f)
        return True
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        nombre = os.environ.get("REUNIONES_CANDADO") or "reuniones-agente"
        h = k32.CreateMutexW(None, False, "Local\\" + nombre)
        error = ctypes.get_last_error()
        if error == 183 or (not h and error == 5):      # ya existe, o es de uno con más permisos
            if h:
                k32.CloseHandle(h)
            return False
        _CANDADO.append(h)
    except Exception as e:
        log("no pude comprobar si hay otro agente:", repr(e)[:200])
    return True


def unico(intentos: int = 10) -> bool:
    """Se insiste unos segundos: al reiniciarlo, el de antes tarda en irse."""
    for i in range(intentos):
        if i:
            time.sleep(1)
        if candado():
            return True
    return False


# Lo que se aguanta grabando sin que el hub acepte la llave: cambiarla corta un
# momento, y eso no puede parar una reunión.
SIN_PERMISO_S = 300


def bucle():
    log(f"agente {VERSION} → {HUB}, graba en {RAIZ}")
    grab = None
    inventario, cuando_inv = {}, 0.0
    avisado_llave = 0.0
    abiertas: list[str] = []      # se confirman en el latido siguiente
    subidor = None                # sólo con el hub en otra máquina, y lo dice él
    rechazado = None              # desde cuándo no acepta la llave
    avisar: list[str] = []        # terminadas que el hub aún no sabe
    foto = None                   # la pantalla de ahora, si la pidió
    while True:
        try:
            if time.time() - cuando_inv > 15:
                inventario = {"monitores": monitores(), "microfonos": microfonos(), "apps": apps_con_audio()}
                cuando_inv = time.time()
            # Una vez y sin insistir: si no llega, el hub la vuelve a pedir.
            mando, foto = foto, None
            r = _post("/api/reuniones/latido", {"agente": VERSION, "equipo": platform.node(),
                                                **({"foto": mando} if mando else {}),
                                                "grabando": grab.estado() if grab else None,
                                                "abiertas": abiertas, **inventario,
                                                **({"subida": subidor.cuenta()} if subidor else {})})
            abiertas, rechazado = [], None
            if r.get("subir") and not subidor:
                o = r.get("orden") or {}
                subidor = Subidor(en_marcha=o.get("id") if o.get("grabar") else None)
                subidor.start()
            for p in r.get("abrir") or []:
                try:
                    if abrir_pedido(p if isinstance(p, dict) else {}):
                        abiertas.append(str(p.get("id")))
                except Exception as e:  # una pantalla que no abre no para el agente
                    log("no se pudo abrir:", repr(e)[:200])
            orden = r.get("orden") or {}
            if orden.get("grabar") and not grab:
                if subidor:
                    subidor.permiso.clear()
                grab = Grabacion(orden)
                grab.empezar()
                if r.get("subir"):
                    try:
                        marcar(grab.dir, "pendiente")
                    except OSError as e:     # grabar es lo primero
                        log("no pude apuntar que", grab.id, "hay que subirla:", repr(e)[:200])
            elif not orden.get("grabar") and grab:
                grab.parar()
                avisar.append(grab.id)
                grab = None
            if r.get("foto") and grab:
                try:
                    foto = grab.pantalla_ahora()
                except Exception as e:  # grabar es lo primero
                    log("no pude mandar la pantalla:", repr(e)[:200])
            if subidor:
                (subidor.permiso.set if r.get("subir") and not grab else subidor.permiso.clear)()
            # Aparte de la parada: si el hub se está reiniciando justo ahora, se
            # repite el aviso y no la parada.
            while avisar:
                _post("/api/reuniones/latido", {"agente": VERSION, "grabando": grab.estado() if grab else None,
                                                "terminada": avisar[0], **inventario})
                avisar.pop(0)
            if r.get("miniaturas"):
                for m in inventario.get("monitores", []):
                    _post(f"/api/reuniones/miniatura/{m['n']}", cuerpo=miniatura(m["n"]), tipo="image/jpeg")
                cuando_inv = 0
        except SinLlave as e:
            # Una vez por minuto, no por segundo: el log es lo que se mira para
            # saber qué pasa, y mil líneas iguales esconden la única distinta.
            if time.time() - avisado_llave > 60:
                log(f"el hub rechaza la llave ({'no hay' if not llave() else 'no vale'}): "
                    + (f"en el hub, pantalla Reuniones → «Conectar el agente»; se escribe en {TOKEN}" if not e.puerta
                       else "quizá quitaron este Windows en la pantalla Reuniones del hub: vuelve a bajar el agente"))
                avisado_llave = time.time()
            rechazado = rechazado or time.time()
            if grab and subidor and time.time() - rechazado > SIN_PERMISO_S:
                # Quitado en el hub: nadie va a mandarle parar, y grabar sin que
                # nadie lo sepa no es una opción. Lo grabado se queda aquí.
                log("el hub ya no acepta este Windows: paro la grabación")
                grab.parar()
                grab = None
            # Quitado en el hub y encendido días: que no llame a la puerta cada
            # cinco segundos, que allí cada rechazo es una línea del registro.
            time.sleep(30 if e.puerta and time.time() - rechazado > 60 else 4)
        except Exception as e:
            log("sin hub o fallo:", repr(e)[:200])
            time.sleep(4)
        time.sleep(1)


def main():
    a = argparse.ArgumentParser(prog="reuniones-agente")
    a.add_argument("que", nargs="?", default="correr", choices=["correr", "inventario", "prueba", "ventana"])
    a.add_argument("--segundos", type=int, default=10)
    a.add_argument("--app")
    a.add_argument("--pid", type=int)
    a.add_argument("--monitor", type=int, default=1)
    a.add_argument("--micro")
    a.add_argument("--seguir", action="store_true", help="grabar donde esté la ventana de --app")
    args = a.parse_args()
    if args.que == "ventana":
        # Qué ventana elegiría y en qué monitor, sin grabar nada.
        import mss
        with mss.MSS():
            vs = ventanas_de(args.app or "ms-teams.exe")
            v = elegir_ventana(vs)
            print(json.dumps({"ventanas": vs, "elegida": v, "monitor": monitor_de(v, monitores()) if v else None},
                             ensure_ascii=False, indent=1))
        return
    if args.que == "inventario":
        print(json.dumps({"monitores": monitores(), "microfonos": microfonos(), "apps": apps_con_audio()},
                         ensure_ascii=False, indent=1))
        return
    if args.que == "prueba":
        g = Grabacion({"id": time.strftime("%Y%m%d-%H%M%S"), "monitor": args.monitor, "app": args.app,
                       "pid": args.pid, "seguir_app": args.seguir,
                       "micro": args.micro, "titulo": "prueba"})
        g.empezar()
        time.sleep(args.segundos)
        g.parar()
        print(json.dumps(g.estado(), ensure_ascii=False))
        return
    if not unico():
        log("ya hay un agente en marcha en este Windows: no arranco otro. Para cambiarlo por éste, cierra "
            "pythonw.exe en el Administrador de tareas y vuelve a abrir instalar.cmd")
        return
    bucle()


if __name__ == "__main__":
    main()
