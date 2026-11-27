"""Entrada de audio externa (mic / guitarra por interfaz) para tocar encima de la canción.

Sin Qt. La entrada corre en su **propio** stream dúplex con callback (entrada → salida del SO),
separado de la reproducción de stems (`AudioPlayer._stream_writer`); el SO suma los dos en la
salida. Así la latencia es la del callback (bloque de 128, ~12 ms ida y vuelta medidos en Linux
con PipeWire) y la entrada sigue sonando con la canción en pausa o entre temas. Medición y
decisiones en PLAN_ENTRADA_EXTERNA.md.

Regla del callback: solo numpy (indexar, sumar, multiplicar, clip). Nada de logs, Qt ni locks:
corre en el hilo de PortAudio con ~3 ms de plazo.
"""
import logging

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


def list_input_devices() -> list[dict]:
    """Dispositivos con entrada, como `{index, name, hostapi, channels, samplerate}`."""
    apis = sd.query_hostapis()
    out = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0:
            out.append({
                "index": i,
                "name": d["name"],
                "hostapi": apis[d["hostapi"]]["name"],
                "channels": min(d["max_input_channels"], MAX_INPUT_CHANNELS),
                "samplerate": d["default_samplerate"],
            })
    return out


def find_device(name: str, hostapi: str) -> int | None:
    """Índice actual de un dispositivo guardado. Se persiste nombre + hostapi y no el índice,
    porque los índices cambian al conectar o desconectar USB."""
    for d in list_input_devices():
        if d["name"] == name and d["hostapi"] == hostapi:
            return d["index"]
    return None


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


class InputMonitor:
    """Stream dúplex entrada → salida por defecto del SO.

    `gain`, `muted` y el ruteo (`set_route`) se pueden cambiar con el stream corriendo: el
    callback los lee en cada bloque (asignar un atributo es atómico con el GIL).

    `on_stopped()` se llama desde el hilo de PortAudio si el stream muere solo (USB
    desconectado, error del driver), nunca tras `stop()`. Quien use Qt tiene que pasarlo al
    hilo GUI (`QTimer.singleShot(0, …)` o una señal)."""

    def __init__(self, on_stopped=None):
        self.on_stopped = on_stopped
        self.gain = DEFAULT_GAIN
        self.muted = False
        self._route: tuple[tuple[int, ...], bool] = ((0,), False)
        self._stream = None
        self._stopping = False
        self._levels = np.zeros(0, dtype=np.float32)
        self.channels = 0

    @property
    def running(self) -> bool:
        return self._stream is not None and self._stream.active

    @property
    def latency_ms(self) -> float:
        """Latencia entrada + salida que reporta PortAudio (no incluye conversores ni USB)."""
        if self._stream is None:
            return 0.0
        lin, lout = self._stream.latency
        return (lin + lout) * 1000.0

    def start(self, device: int | None, chans: tuple[int, ...], stereo: bool = False,
              blocksize: int = DEFAULT_BLOCKSIZE, latency: float = DEFAULT_LATENCY_S,
              output: int | None = None) -> None:
        """Abre el dispositivo con **todos** sus canales y elige en numpy: abrir solo uno deja
        que PipeWire haga downmix de todas las entradas. Lanza `ValueError` con un ruteo
        imposible y `sd.PortAudioError` si el dispositivo no abre."""
        self.stop()
        info = sd.query_devices(device, "input")
        out_info = sd.query_devices(output, "output")
        n_in = min(info["max_input_channels"], MAX_INPUT_CHANNELS)
        n_out = min(2, out_info["max_output_channels"])
        self._check_route(chans, stereo, n_in)

        self._route = (tuple(chans), stereo)
        self._levels = np.zeros(n_in, dtype=np.float32)
        self.channels = n_in
        self._stopping = False
        stream = sd.Stream(
            device=(device, output), samplerate=info["default_samplerate"],
            blocksize=blocksize, latency=latency, channels=(n_in, n_out),
            dtype="float32", callback=self._callback, finished_callback=self._finished)
        stream.start()
        self._stream = stream
        logger.info("Entrada externa: %s, canales %s%s, bloque %d, latencia %.1f ms",
                    info["name"], [c + 1 for c in chans], " estéreo" if stereo else "",
                    blocksize, self.latency_ms)

    def stop(self) -> None:
        stream, self._stream = self._stream, None
        if stream is None:
            return
        self._stopping = True
        try:
            stream.stop()
            stream.close()
        except Exception as e:
            logger.warning("Error cerrando la entrada externa: %s", e)

    def set_route(self, chans: tuple[int, ...], stereo: bool) -> None:
        """Cambia los canales sin reabrir el stream."""
        self._check_route(chans, stereo, self.channels)
        self._route = (tuple(chans), stereo)

    def read_levels(self) -> np.ndarray:
        """Pico absoluto por canal de entrada (antes de la ganancia) desde la última lectura.
        Para el medidor del diálogo: ≥ ~0.99 significa que la interfaz satura (clip)."""
        # ponytail: lectura sin lock; una carrera con el callback solo afecta un cuadro del medidor
        levels = self._levels.copy()
        self._levels[:] = 0.0
        return levels

    @staticmethod
    def _check_route(chans, stereo, n_in):
        if not chans or min(chans) < 0 or max(chans) >= n_in:
            raise ValueError(f"canales {chans} fuera de rango (el dispositivo tiene {n_in})")
        if stereo and len(chans) != 2:
            raise ValueError("estéreo necesita exactamente 2 canales")

    def _callback(self, indata, outdata, frames, time_info, status):
        np.maximum(self._levels, np.abs(indata).max(axis=0), out=self._levels)
        if self.muted:
            outdata.fill(0.0)
            return
        chans, stereo = self._route
        mix_input(indata, chans, stereo, self.gain, outdata)

    def _finished(self):
        # El stream muerto se deja en _stream: cerrarlo desde este hilo puede trabar a
        # PortAudio. Lo cierra el stop() que haga quien reciba on_stopped.
        if not self._stopping and self.on_stopped:
            self.on_stopped()
