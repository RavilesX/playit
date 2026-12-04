"""Entrada de audio externa (mic / guitarra por interfaz) para tocar encima de la canción.

Sin Qt. La entrada corre en su **propio** stream dúplex con callback (entrada → salida del SO),
separado de la reproducción de stems (`AudioPlayer._stream_writer`); el SO suma los dos en la
salida. Así la latencia es la del callback (bloque de 128, ~12 ms ida y vuelta medidos en Linux
con PipeWire) y la entrada sigue sonando con la canción en pausa o entre temas. Medición y
decisiones en PLAN_ENTRADA_EXTERNA.md.

**El stream vive en un proceso aparte** (`_worker_main`), con su propio GIL. En el proceso de
la app el callback competía con el hilo GUI (letras, visualizador) y con `_stream_writer`:
llegaba a 16 ms de los 2.9 ms de plazo y daba ~5 xruns/s audibles; en proceso aparte, con la
app en fullscreen al lado, 1 clic en 40 s. `InputMonitor` es el proxy del lado de la app: los
controles (ganancia, mute, ruteo) y lo que se lee (niveles, anillo del visualizador, contadores)
viajan por memoria compartida (`MonitorCore`); arrancar/parar, por un Pipe.

Regla del callback: solo numpy (indexar, sumar, multiplicar, clip). Nada de logs, Qt ni locks:
corre en el hilo de PortAudio con ~3 ms de plazo. Este módulo no debe importar Qt ni i18n
(i18n arrastra resources → PyQt6): el proceso hijo lo importa y tiene que arrancar liviano.
"""
import json
import logging
import multiprocessing as mp
import os
import queue
import shutil
import subprocess
import sys
import threading
import time

import numpy as np
import sounddevice as sd

logger = logging.getLogger(__name__)

DEFAULT_BLOCKSIZE = 128
BLOCKSIZE_CHOICES = (64, 128, 256)
DEFAULT_LATENCY_S = 0.006   # 'low' de PortAudio da 8.7 ms por lado; 3 ms ya da xruns
DEFAULT_GAIN = 0.5
# Los dispositivos virtuales (pipewire / pulse / default) reportan 32-64 canales que no
# existen. PipeWire entrega los canales reales en orden (AudioBox 44 VSL: 4) y el resto en
# silencio, así que basta con un tope.
# ponytail: tope fijo; leer el conteo real del nodo de PipeWire si una interfaz trae más de 8
MAX_INPUT_CHANNELS = 8
# Anillo con lo último que sonó de la entrada, para el visualizador (nunca para el audio)
TAP_SIZE = 8192


def system_input_only() -> bool:
    """Linux con PipeWire/PulseAudio: la entrada se elige en el sistema, como la salida.

    Abrir la interfaz directo (`hw:X,Y`) se probó y se descartó: la toma en exclusiva, choca
    con PipeWire (que la reabre a 48 kHz al reconectar: "Invalid sample rate"), tiene otro
    reloj que la salida y da xruns audibles. La ruta buena es el dispositivo por defecto, que
    pasa por PipeWire."""
    if not sys.platform.startswith("linux"):
        return False
    try:
        return any(d["name"] in ("pipewire", "pulse") for d in sd.query_devices())
    except Exception:
        return False


# hostapi con que se guardan las fuentes de PipeWire (no es un hostapi de PortAudio)
PIPEWIRE = "PipeWire"


def _pactl_sources() -> tuple[str, list[tuple[str, str, int]]] | None:
    """(fuente por defecto, [(node.name, descripción, canales)]) de PipeWire/Pulse vía
    `pactl`, sin los monitores de las salidas. None si no hay `pactl` o falla."""
    if not sys.platform.startswith("linux") or not shutil.which("pactl"):
        return None
    try:
        run = dict(capture_output=True, text=True, timeout=2)
        default = subprocess.run(["pactl", "get-default-source"], **run).stdout.strip()
        sources = json.loads(subprocess.run(["pactl", "-f", "json", "list", "sources"],
                                            **run).stdout)
    except Exception as e:
        logger.debug("pactl no disponible: %s", e)
        return None
    out = []
    for src in sources:
        name = src.get("name") or ""
        props = src.get("properties") or {}
        if not name or name.endswith(".monitor") or props.get("device.class") == "monitor":
            continue
        desc = src.get("description")
        if not desc or desc == "(null)":
            desc = props.get("device.description") or props.get("node.nick") or name
        n = len([c for c in str(src.get("channel_map", "")).split(",") if c])
        out.append((name, desc, max(1, min(n, MAX_INPUT_CHANNELS))))
    return default, out


def system_input_info() -> tuple[str, int] | None:
    """Nombre y canales reales de la fuente por defecto de PipeWire/Pulse.

    PortAudio solo ve un "default" de 64 canales; esto dice que es la AudioBox y que tiene 4."""
    info = _pactl_sources()
    if info is None:
        return None
    default, sources = info
    for name, desc, n in sources:
        if name == default:
            return desc, n
    return None


WASAPI, ASIO = "Windows WASAPI", "ASIO"
ASIO_MIN_BLOCK = 128


def _windows_api(name: str) -> dict | None:
    """El hostapi `name` de PortAudio, solo en Windows (None en otro SO o si no está)."""
    if sys.platform != "win32":
        return None
    return next((a for a in sd.query_hostapis() if a["name"] == name), None)


def follow_default_output() -> int | None:
    """Dispositivo de salida para la reproducción (`device=` de `sd.OutputStream`).

    PortAudio fija el dispositivo por defecto al inicializarse, así que en Windows el audio se
    quedaba en la salida vieja al cambiarla en el sistema. El "Asignador de sonido Microsoft"
    (WAVE_MAPPER de MME) sí lo sigue, incluso a mitad de canción. En otros SO: None (default)."""
    mme = _windows_api("MME")
    if mme is None:
        return None
    # PortAudio lista el asignador primero entre las salidas MME (el nombre viene traducido)
    for i in mme["devices"]:
        if sd.query_devices(i)["max_output_channels"] > 0:
            return i
    return None


def list_input_devices() -> list[dict]:
    """Dispositivos con entrada, como `{index, name, label, hostapi, channels}`.

    En Linux con servidor de sonido (`system_input_only`) son las fuentes de PipeWire
    (`hostapi` = PIPEWIRE, `name` = node.name): PortAudio no las ve por separado, y el
    proceso de la entrada las abre por el dispositivo "default" apuntando la captura con
    `PIPEWIRE_NODE` (ver `_try_open`)."""
    if system_input_only():
        info = _pactl_sources()
        return [{"index": None, "name": name, "label": desc, "hostapi": PIPEWIRE,
                 "channels": n} for name, desc, n in (info[1] if info else [])]
    apis = sd.query_hostapis()
    # Windows: WASAPI y ASIO. MME/DirectSound no aguantan la latencia del monitor (puro ruido)
    keep = (WASAPI, ASIO) if _windows_api(WASAPI) else None
    out = []
    for i, d in enumerate(sd.query_devices()):
        api = apis[d["hostapi"]]["name"]
        if d["max_input_channels"] > 0 and (keep is None or api in keep):
            out.append({
                "index": i,
                "name": d["name"],
                "hostapi": apis[d["hostapi"]]["name"],
                "label": f"{d['name']} [{apis[d['hostapi']]['name']}]",
                "channels": min(d["max_input_channels"], MAX_INPUT_CHANNELS),
            })
    return out


def find_device(name: str, hostapi: str) -> int | None:
    """Índice actual de un dispositivo guardado. Se persiste nombre + hostapi y no el índice,
    porque los índices cambian al conectar o desconectar USB."""
    apis = sd.query_hostapis()
    for i, d in enumerate(sd.query_devices()):
        if (d["max_input_channels"] > 0 and d["name"] == name
                and apis[d["hostapi"]]["name"] == hostapi):
            return i
    return None


def check_route(chans, stereo: bool, n_in: int) -> None:
    if not chans or min(chans) < 0 or max(chans) >= n_in:
        raise ValueError(f"canales {tuple(chans)} fuera de rango (el dispositivo tiene {n_in})")
    if stereo and len(chans) != 2:
        raise ValueError("estéreo necesita exactamente 2 canales")


def channel_options(n: int) -> list[tuple[tuple[int, ...], bool]]:
    """Ruteos posibles para un dispositivo de `n` canales, como `(canales 0-based, estéreo)`.

    Cada canal en mono (centrado), y por cada par 1+2, 3+4…: estéreo (L/R) y suma mono
    (mic + guitarra al centro)."""
    opts = [((i,), False) for i in range(n)]
    for i in range(0, n - 1, 2):
        opts.append(((i, i + 1), True))
        opts.append(((i, i + 1), False))
    return opts


def mix_input(indata: np.ndarray, chans: tuple[int, ...], stereo: bool, gain: float,
              out: np.ndarray) -> None:
    """Escribe en `out` (frames, 1 o 2) los canales elegidos de `indata`.

    Mono: las fuentes se **suman** (no se promedian: son independientes, promediar bajaría
    6 dB al mic con la guitarra callada) y van iguales a L y R. Estéreo sobre salida mono: se
    promedia el par, que es la misma fuente."""
    idx = list(chans)
    if stereo and out.shape[1] == 2:
        out[:] = indata[:, idx]
    else:
        mono = indata[:, idx].sum(axis=1, keepdims=True)
        if stereo:
            mono *= 0.5
        out[:] = mono
    out *= gain
    np.clip(out, -1.0, 1.0, out=out)


# Memoria compartida entre la app y el proceso de la entrada. `ctrl` (float64): controles
# que escribe la app y contadores que escribe el callback. `buf` (float32): niveles por canal
# y el anillo del visualizador.
_GAIN, _MUTED, _STEREO, _NROUTE, _ROUTE = 0, 1, 2, 3, 4
_TAP_POS = _ROUTE + MAX_INPUT_CHANNELS
_XRUNS = _TAP_POS + 1
_CB_MAX = _TAP_POS + 2
_RT = _TAP_POS + 3  # prioridad del hilo del callback: 0 sin intentar, 1 tiempo real, -1 normal
CTRL_SIZE = _RT + 1
# Por debajo de los hilos de datos de PipeWire (88): no adelantarse al grafo que nos alimenta
RT_PRIORITY = 70
BUF_SIZE = MAX_INPUT_CHANNELS + TAP_SIZE


class MonitorCore:
    """Estado del monitor sobre buffers compartidos (o locales, sin argumentos) y el callback.

    Sin locks a propósito: escribir un float es atómico y una carrera solo afecta un bloque
    (`set_route` invalida el ruteo mientras lo reescribe) o un cuadro del medidor."""

    def __init__(self, ctrl=None, buf=None):
        self.ctrl = (np.frombuffer(ctrl, dtype=np.float64) if ctrl is not None
                     else np.zeros(CTRL_SIZE))
        b = (np.frombuffer(buf, dtype=np.float32) if buf is not None
             else np.zeros(BUF_SIZE, dtype=np.float32))
        self.levels = b[:MAX_INPUT_CHANNELS]
        self.tap = b[MAX_INPUT_CHANNELS:]

    def reset(self):
        self.levels[:] = 0.0
        self.tap[:] = 0.0
        self.ctrl[[_TAP_POS, _XRUNS, _CB_MAX, _RT]] = 0.0

    def set_route(self, chans, stereo: bool):
        c = self.ctrl
        c[_NROUTE] = 0  # el callback calla este bloque en vez de leer un ruteo a medias
        c[_ROUTE:_ROUTE + len(chans)] = chans
        c[_STEREO] = float(stereo)
        c[_NROUTE] = len(chans)

    def read_tap(self, n: int) -> np.ndarray:
        n = min(n, TAP_SIZE)
        p = int(self.ctrl[_TAP_POS]) % TAP_SIZE
        return self.tap[np.arange(p - n, p) % TAP_SIZE]

    def callback(self, indata, outdata, frames, time_info, status):
        t0 = time.perf_counter()
        c = self.ctrl
        if c[_RT] == 0:
            c[_RT] = 1 if _make_thread_realtime() else -1
        if status and (status.output_underflow or status.input_overflow):
            c[_XRUNS] += 1
        lv = self.levels[:indata.shape[1]]
        np.maximum(lv, np.abs(indata).max(axis=0), out=lv)
        nr = int(c[_NROUTE])
        if c[_MUTED] or nr == 0:
            outdata.fill(0.0)
        else:
            chans = c[_ROUTE:_ROUTE + nr].astype(np.intp)
            mix_input(indata, chans, bool(c[_STEREO]), float(c[_GAIN]), outdata)
        # Canal izquierdo al anillo del visualizador: un slice, sin FFT aquí
        mono = outdata[:, 0]
        n = min(len(mono), TAP_SIZE)
        pos = int(c[_TAP_POS])
        p = pos % TAP_SIZE
        first = min(n, TAP_SIZE - p)
        self.tap[p:p + first] = mono[:first]
        self.tap[:n - first] = mono[first:n]
        c[_TAP_POS] = pos + n
        ms = (time.perf_counter() - t0) * 1000.0
        if ms > c[_CB_MAX]:
            c[_CB_MAX] = ms


def _make_thread_realtime() -> bool:
    """Pide SCHED_FIFO para el hilo que llama (el del callback; pid 0 = este hilo en Linux).

    Con prioridad normal, si el sistema atiende tarde al hilo más de lo que dura el buffer
    (~6 ms) se oye un clic al azar. Hace falta permiso (RLIMIT_RTPRIO): en Linux, estar en el
    grupo `pipewire` (o `audio`, según la distro). Sin permiso sigue con prioridad normal."""
    if not hasattr(os, "sched_setscheduler"):  # macOS/Windows: el driver ya lo maneja
        return False
    try:
        os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(RT_PRIORITY))
        return True
    except OSError:
        return False


def _reinit_portaudio():
    """Relee los dispositivos: PortAudio no ve lo que se conectó después de inicializarse.
    En el proceso de la entrada no rompe nada (no tiene otros streams), pero cuesta ~200 ms:
    solo se hace cuando abrir falla."""
    sd._terminate()
    sd._initialize()


def _open_stream(core, device, chans, stereo, blocksize, latency, finished):
    try:
        return _try_open(core, device, chans, stereo, blocksize, latency, finished)
    except ValueError:
        raise  # ruteo imposible: releer dispositivos no lo arregla
    except Exception:
        # USB conectado (o reconectado) después del último inicio de PortAudio
        _reinit_portaudio()
        return _try_open(core, device, chans, stereo, blocksize, latency, finished)


def _select_pipewire_source(name: str | None) -> None:
    """Apunta la captura del plugin ALSA de PipeWire a una fuente concreta (o la suelta).

    El plugin lee PIPEWIRE_NODE al abrir; también la aplica a la reproducción, pero un sink
    no puede tomar una fuente como destino y la salida cae en la del sistema (probado con
    pw-link). Solo toca el entorno de este proceso: la canción no se entera.
    No sirve `node.dont-reconnect` (PIPEWIRE_ALSA) para que, al desaparecer la fuente,
    PipeWire no mude la captura al mic de la laptop: también le prohíbe a la salida caer en
    la del sistema y PortAudio no logra abrirla. De eso se encarga `_SourceWatcher`."""
    if name is None:
        os.environ.pop("PIPEWIRE_NODE", None)
    else:
        os.environ["PIPEWIRE_NODE"] = name


class _SourceWatcher:
    """Avisa (`on_gone(self)`) si desaparece la fuente de PipeWire que se está capturando.

    Al desconectar el USB, PipeWire muda la captura a la entrada por defecto (el mic de la
    laptop) y la salida a las bocinas: acople. Escucha `pactl subscribe` (eventos, sin
    sondeo) y ante cada fuente quitada relee la lista. Corre en el proceso de la entrada."""

    def __init__(self, name: str, on_gone, popen=subprocess.Popen):
        self.name = name
        self._on_gone = on_gone
        self._stopped = False
        # LC_ALL=C: pactl traduce los eventos ("Evento 'quitar' en fuente #12" en español) y
        # el texto en inglés es lo único que se puede reconocer en cualquier idioma
        self._proc = popen(["pactl", "subscribe"], stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, text=True,
                           env={**os.environ, "LC_ALL": "C"})
        threading.Thread(target=self._run, daemon=True, name="PlayIt-fuente").start()

    def _run(self):
        for line in self._proc.stdout:
            if self._stopped:
                return
            if "'remove' on source" in line and not self._exists():
                if not self._stopped:
                    self._on_gone(self)
                return

    def _exists(self) -> bool:
        info = _pactl_sources()
        return info is None or self.name in [n for n, _, _ in info[1]]

    def stop(self):
        self._stopped = True
        try:
            self._proc.terminate()
        except Exception:
            pass


def _try_open(core, device, chans, stereo, blocksize, latency, finished):
    idx = None
    watched = None  # fuente de PipeWire a vigilar (_SourceWatcher)
    if device is not None and device[1] == PIPEWIRE:
        info = _pactl_sources()
        if info is not None and device[0] not in [n for n, _, _ in info[1]]:
            # Si no existe, PipeWire caería callado en la entrada por defecto
            raise LookupError(device[0])
        _select_pipewire_source(device[0])
        watched = device[0]
    else:
        _select_pipewire_source(None)
        if device is None and system_input_only():
            info = _pactl_sources()
            watched = info[0] if info else None
        if device is not None:
            idx = find_device(*device)
            if idx is None:
                raise LookupError(device[0])
    out_idx, extras = None, [None]
    wasapi = _windows_api(WASAPI)
    if device is not None and device[1] == ASIO:
        # Entrada y salida del mismo driver: suena por las salidas 1-2 de la interfaz, no por
        # la salida de Windows (es lo de menor latencia: ~10 ms con audífonos en la interfaz).
        # Bloque fijo y latencia 0: con bloque 0 PortAudio deja elegir al driver y cada
        # reapertura salía más grande (6.8 → 44 ms medidos). Mínimo 128: con 64 (1.33 ms)
        # el callback de Python a veces no llegaba a tiempo.
        # Unir entrada ASIO con la salida de Windows (dos streams + anillo) se probó y se
        # quitó: limpio, pero ~38 ms contra 41 de WASAPI, por las ráfagas de 10 ms de Windows.
        out_idx, blocksize, latency = idx, max(blocksize, ASIO_MIN_BLOCK), 0.0
    elif wasapi is not None:
        # Entrada y salida del mismo hostapi (PortAudio no los mezcla). El default de
        # PortAudio es MME, que con este bloque y latencia solo produce ruido.
        if device is None:
            idx = wasapi["default_input_device"]
        elif device[1] != wasapi["name"]:
            raise LookupError(device[0])  # guardado por MME/DirectSound: elegir de nuevo
        out_idx = wasapi["default_output_device"]
        # auto_convert: en modo compartido la tasa de entrada y salida pueden no coincidir.
        # PortAudio pide a WASAPI bloque + latencia sugerida (pa_win_wasapi.c,
        # CreateAudioClient) y Windows lo sube a su mínimo: periodo del motor (10 ms) en
        # compartido, el del dispositivo en exclusivo. Latencia 0 = solo el bloque. Con
        # "low" y bloque 0 eran ~20 ms por lado (50 ms medidos contra 45 con bloque 128).
        shared = sd.WasapiSettings(auto_convert=True)
        # Primero la entrada en exclusivo (sin el motor de Windows de ese lado: menos
        # latencia; nadie más usa la interfaz como entrada). La salida siempre compartida:
        # sigue a la de Windows y suena junto con la canción. Si la interfaz no acepta la
        # tasa de la salida en exclusivo (o Windows no lo permite), todo compartido.
        extras = [(sd.WasapiSettings(exclusive=True), shared), shared]
        latency = 0.0
    info = sd.query_devices(idx, "input")
    out_info = sd.query_devices(out_idx, "output")
    # Todos los canales del dispositivo: abrir solo uno deja que PipeWire haga downmix
    n_in = min(info["max_input_channels"], MAX_INPUT_CHANNELS)
    n_out = min(2, out_info["max_output_channels"])
    check_route(chans, stereo, n_in)
    core.reset()
    core.set_route(chans, stereo)
    # Windows: la tasa del mezclador (la de la salida por defecto). En ASIO el "default" de
    # PortAudio es el primero que el driver acepta (44.1 kHz), y abrir así le cambiaría la
    # tasa a la interfaz por debajo de Windows (que la usa a 48 kHz)
    rate = (sd.query_devices(wasapi["default_output_device"], "output") if wasapi is not None
            else info)["default_samplerate"]
    name = info["name"]
    for i, extra in enumerate(extras):
        try:
            stream = sd.Stream(
                device=(idx, out_idx), samplerate=rate, blocksize=blocksize,
                latency=latency, channels=(n_in, n_out), dtype="float32",
                extra_settings=extra, callback=core.callback, finished_callback=finished)
            stream.start()
        except sd.PortAudioError:
            if i == len(extras) - 1:
                raise
            continue
        if len(extras) > 1 and i == 0:
            name += " [exclusivo]"
        break
    lin, lout = stream.latency
    return (stream, n_in, float(stream.samplerate), (lin * 1000.0, lout * 1000.0), name,
            watched)


def _com():
    """(ole32, guid(texto), method(obj, n, *argtypes)) para Core Audio por ctypes."""
    import ctypes
    from ctypes import POINTER, byref, c_void_p, c_wchar_p

    ole = ctypes.windll.ole32

    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort),
                    ("d", ctypes.c_ubyte * 8)]

    def guid(s):
        g = GUID()
        ole.CLSIDFromString(c_wchar_p(s), byref(g))
        return g

    def method(obj, n, *args):  # n-ésima entrada de la vtable del objeto COM
        addr = ctypes.cast(obj, POINTER(POINTER(c_void_p)))[0][n]
        return ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, *args)(addr)

    # COINIT_MULTITHREADED; repetido devuelve S_FALSE, y en el hilo GUI (ya STA) un error
    # que no importa: las llamadas funcionan igual
    ole.CoInitializeEx(None, 0)
    return ole, guid, method


def _default_render_device(ole, guid, method):
    """IMMDevice (c_void_p) de la salida por defecto, o None. Liberar con method(dev, 2)."""
    from ctypes import POINTER, byref, c_int, c_void_p
    enum, dev = c_void_p(), c_void_p()
    ole.CoCreateInstance(byref(guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")), None, 0x17,
                         byref(guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")), byref(enum))
    if not enum:
        return None
    try:
        # IMMDeviceEnumerator::GetDefaultAudioEndpoint(eRender, eConsole)
        method(enum, 4, c_int, c_int, POINTER(c_void_p))(enum, 0, 0, byref(dev))
        return dev
    except OSError:
        return None  # sin salida (todo desconectado)
    finally:
        method(enum, 2)(enum)


def _default_output_id() -> str | None:
    """Id del dispositivo de salida por defecto de Windows (Core Audio por ctypes, sin
    dependencias). PortAudio solo lo lee al inicializarse; esto sí ve el cambio en vivo.
    Llamar desde un solo hilo (inicializa COM en él)."""
    from ctypes import POINTER, byref, c_wchar_p
    ole, guid, method = _com()
    dev, pid = _default_render_device(ole, guid, method), c_wchar_p()
    if not dev:
        return None
    try:
        method(dev, 5, POINTER(c_wchar_p))(dev, byref(pid))  # IMMDevice::GetId
        value = pid.value
        ole.CoTaskMemFree(pid)
        return value
    except OSError:
        return None
    finally:
        method(dev, 2)(dev)  # Release


class _OutputWatcher:
    """Avisa (`on_change()`) cuando cambia la salida por defecto. Sondea cada `interval` s.

    En Windows el stream del monitor queda atado a la salida con que se abrió; la canción la
    sigue sola (asignador de MME), así que el monitor se reabre al cambiar."""

    def __init__(self, on_change, get_id=_default_output_id, interval=1.0):
        self._on_change, self._get_id, self._interval = on_change, get_id, interval
        threading.Thread(target=self._run, daemon=True, name="PlayIt-salida").start()

    def _run(self):
        last = self._get_id()
        while True:
            time.sleep(self._interval)
            try:
                now = self._get_id()
            except Exception:
                continue
            if now is not None and now != last:
                last = now
                self._on_change()


def _worker_main(conn, ctrl, buf):
    """Proceso de la entrada: atiende start/stop/quit por `conn` y avisa "lost" si el stream
    muere solo (USB desconectado). Termina si la app muere (EOF en el Pipe)."""
    core = MonitorCore(ctrl, buf)
    send_lock = threading.Lock()  # finished_callback llega desde el hilo de PortAudio
    # close() también lo llama el hilo de _SourceWatcher
    state_lock = threading.RLock()
    state = {"stream": None, "stopping": False, "watch": None, "args": None, "out": None}

    def send(*msg):
        with send_lock:
            try:
                conn.send(msg)
            except (OSError, EOFError):
                pass

    def stats():
        return int(core.ctrl[_XRUNS]), float(core.ctrl[_CB_MAX]), bool(core.ctrl[_RT] > 0)

    def finished():
        if not state["stopping"]:
            send("lost", *stats())

    def close():
        with state_lock:
            watch, state["watch"] = state["watch"], None
            if watch is not None:
                watch.stop()
            stream, state["stream"] = state["stream"], None
            if stream is None:
                return
            state["stopping"] = True
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

    def source_gone(watch):
        with state_lock:
            if state["watch"] is not watch:
                return  # aviso de un stream que ya se cerró
            core.ctrl[_NROUTE] = 0  # silencio ya, antes de que suene el mic de la laptop
            close()
        send("lost", *stats())

    def output_changed():
        """Windows: reabre el monitor en la nueva salida (ASIO no sigue a Windows)."""
        with state_lock:
            args = state["args"]
            if state["stream"] is None or (args[0] is not None and args[0][1] == ASIO):
                return
            close()
            state["stopping"] = False
            _reinit_portaudio()
            try:
                state["stream"] = _open_stream(core, *args, finished)[0]
                return
            except Exception:
                pass
        send("lost", *stats())

    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):
            break
        cmd = msg[0]
        if cmd == "start":
            close()
            state["stopping"] = False
            if sys.platform == "win32":
                _reinit_portaudio()  # para tomar la salida elegida ahora en Windows
                if state["out"] is None:
                    try:
                        state["out"] = _OutputWatcher(output_changed)
                    except Exception:  # sin Core Audio: el monitor no sigue la salida
                        state["out"] = False
            try:
                stream, n_in, sr, lat_ms, name, watched = _open_stream(core, *msg[1:], finished)
            except LookupError as e:
                send("error", "lookup", str(e.args[0]))
            except ValueError as e:
                send("error", "route", str(e))
            except Exception as e:
                send("error", "portaudio", str(e))
            else:
                with state_lock:
                    state["stream"] = stream
                    state["args"] = msg[1:]
                    if watched:
                        try:
                            state["watch"] = _SourceWatcher(watched, source_gone)
                        except OSError:  # sin pactl: sin vigilancia
                            pass
                send("started", n_in, sr, lat_ms, name)
        elif cmd == "stop":
            close()
            send("stopped", *stats())
        elif cmd == "quit":
            close()
            break


class InputMonitor:
    """Proxy, en el proceso de la app, del stream dúplex entrada → salida por defecto del SO.

    El proceso se lanza en el primer `start()` (~0.3 s: Python + numpy + sounddevice) y queda
    vivo hasta `shutdown()`. `gain`, `muted` y `set_route` aplican en vivo (memoria compartida).

    `on_stopped()` se llama desde un hilo lector si el stream muere solo (USB desconectado) o
    el proceso muere; nunca tras `stop()`. Con Qt hay que pasarlo al hilo GUI (una señal)."""

    START_TIMEOUT_S = 10.0  # el primer arranque incluye lanzar el proceso
    STOP_TIMEOUT_S = 3.0

    def __init__(self, on_stopped=None):
        self.on_stopped = on_stopped
        self._ctx = mp.get_context("spawn")  # fork desde un proceso Qt con hilos no es seguro
        self._ctrl = self._ctx.RawArray("d", CTRL_SIZE)
        self._buf = self._ctx.RawArray("f", BUF_SIZE)
        self._core = MonitorCore(self._ctrl, self._buf)
        self._core.ctrl[_GAIN] = DEFAULT_GAIN
        self._conn = None
        self._worker = None
        self._replies: queue.Queue = queue.Queue()
        self._running = False
        self._last_tap_pos = -1.0
        self.channels = 0
        self.samplerate = 0.0
        self._latency = (0.0, 0.0)  # entrada, salida (ms)

    # ── Controles en vivo ────────────────────────────────────────────────
    @property
    def gain(self) -> float:
        return float(self._core.ctrl[_GAIN])

    @gain.setter
    def gain(self, value: float):
        self._core.ctrl[_GAIN] = float(value)

    @property
    def muted(self) -> bool:
        return bool(self._core.ctrl[_MUTED])

    @muted.setter
    def muted(self, value: bool):
        self._core.ctrl[_MUTED] = float(bool(value))

    @property
    def route(self) -> tuple[tuple[int, ...], bool]:
        c = self._core.ctrl
        n = int(c[_NROUTE])
        return tuple(int(x) for x in c[_ROUTE:_ROUTE + n]), bool(c[_STEREO])

    def set_route(self, chans, stereo: bool) -> None:
        """Cambia los canales sin reabrir el stream."""
        check_route(chans, stereo, self.channels)
        self._core.set_route(chans, stereo)

    # ── Lectura ──────────────────────────────────────────────────────────
    @property
    def running(self) -> bool:
        return self._running

    @property
    def latency_ms(self) -> float:
        """Latencia entrada + salida que reporta PortAudio (no incluye conversores ni USB)."""
        return sum(self.latency_split)

    @property
    def latency_split(self) -> tuple[float, float]:
        """(entrada, salida) en ms, para ver qué lado pesa."""
        return self._latency if self._running else (0.0, 0.0)

    def read_levels(self) -> np.ndarray:
        """Pico absoluto por canal de entrada (antes de la ganancia) desde la última lectura.
        Para el medidor del diálogo: ≥ ~0.99 significa que la interfaz satura (clip)."""
        lv = self._core.levels[:self.channels]
        levels = lv.copy()
        lv[:] = 0.0
        return levels

    def read_tap(self, n: int) -> np.ndarray:
        """Los últimos `n` samples (mono, ya con ganancia y mute) que mandó a la salida, en
        orden. Para el visualizador: se suma a lo que ve el analizador, nunca a lo que suena."""
        return self._core.read_tap(n)

    def advancing(self) -> bool:
        """¿El callback corrió desde la última llamada? Para el vigía de la app: un stream que
        se queda sin datos (fuente de PipeWire desaparecida con dont-reconnect) no siempre
        termina, así que `on_stopped` no llega."""
        pos = float(self._core.ctrl[_TAP_POS])
        moved = pos != self._last_tap_pos
        self._last_tap_pos = pos
        return moved

    # ── Ciclo de vida ────────────────────────────────────────────────────
    def start(self, device: tuple[str, str] | None, chans, stereo: bool = False,
              blocksize: int = DEFAULT_BLOCKSIZE, latency: float = DEFAULT_LATENCY_S) -> None:
        """`device` es `(nombre, hostapi)` o None (entrada por defecto del SO); el proceso lo
        busca en su propia lista. Lanza `LookupError(nombre)` si no está conectado,
        `ValueError` con un ruteo imposible y `sd.PortAudioError` si no abre."""
        self.stop()
        self._ensure_worker()
        reply = self._request(
            ("start", device, tuple(int(c) for c in chans), bool(stereo), int(blocksize),
             float(latency)), self.START_TIMEOUT_S)
        if reply[0] == "started":
            _, self.channels, self.samplerate, self._latency, name = reply
            self._last_tap_pos = -1.0
            self._running = True
            logger.info("Entrada externa: %s, canales %s%s, bloque %d, latencia %.1f ms "
                        "(entrada %.1f + salida %.1f)",
                        name, [c + 1 for c in chans], " estéreo" if stereo else "",
                        blocksize, self.latency_ms, *self._latency)
            return
        if reply[0] == "error":
            _, kind, text = reply
            raise {"lookup": LookupError, "route": ValueError}.get(kind, sd.PortAudioError)(text)
        raise sd.PortAudioError("el proceso de la entrada externa no respondió")

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        reply = self._request(("stop",), self.STOP_TIMEOUT_S)
        if reply[0] == "stopped":
            _, xruns, cb_max, rt = reply
            logger.info("Entrada externa detenida: %d xruns, callback máx %.2f ms, "
                        "tiempo real: %s", xruns, cb_max, "sí" if rt else "no")

    def shutdown(self) -> None:
        """Cierra el stream y el proceso (closeEvent)."""
        self.stop()
        conn, worker = self._conn, self._worker
        self._conn = self._worker = None
        if conn is None:
            return
        try:
            conn.send(("quit",))
        except (OSError, EOFError):
            pass
        worker.join(1.0)
        if hasattr(worker, "terminate") and worker.is_alive():
            worker.terminate()
        conn.close()

    def _launch(self):
        """Lanza el proceso de la entrada. Devuelve (conn, worker con join/is_alive)."""
        parent_conn, child_conn = self._ctx.Pipe()
        proc = self._ctx.Process(target=_worker_main, args=(child_conn, self._ctrl, self._buf),
                                 name="PlayIt-entrada", daemon=True)
        proc.start()
        child_conn.close()
        return parent_conn, proc

    def _ensure_worker(self):
        if self._conn is not None and self._worker.is_alive():
            return
        old = self._worker
        if old is not None and hasattr(old, "terminate") and old.is_alive():
            old.terminate()  # quedó colgado tras un pedido que expiró
        self._conn, self._worker = self._launch()
        threading.Thread(target=self._read_loop, args=(self._conn,), daemon=True,
                         name="PlayIt-entrada-lector").start()

    def _read_loop(self, conn):
        while True:
            try:
                msg = conn.recv()
            except (EOFError, OSError):
                msg = ("dead",)
            if msg[0] == "lost" and len(msg) == 4:
                logger.info("Entrada externa perdida: %d xruns, callback máx %.2f ms, "
                            "tiempo real: %s", msg[1], msg[2], "sí" if msg[3] else "no")
            if msg[0] in ("lost", "dead"):
                if self._running:
                    self._running = False
                    if self.on_stopped:
                        self.on_stopped()
                if msg[0] == "dead":
                    if conn is self._conn:  # el de un proceso viejo no es respuesta de nadie
                        self._replies.put(msg)
                    return
            else:
                self._replies.put(msg)

    def _request(self, msg, timeout: float):
        if self._conn is None:
            return ("dead",)
        while not self._replies.empty():  # respuestas viejas de un pedido que expiró
            self._replies.get_nowait()
        try:
            self._conn.send(msg)
            reply = self._replies.get(timeout=timeout)
        except (OSError, EOFError, queue.Empty):
            reply = ("dead",)
        if reply[0] == "dead":
            self._conn = None  # el próximo start lanza otro proceso
        return reply
