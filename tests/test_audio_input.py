"""audio_input: ruteo de canales, mezcla y ciclo de vida del monitor, sin hardware
(sd.Stream y sd.query_devices falsos)."""
import numpy as np
import pytest

import audio_input
from audio_input import InputMonitor, channel_options, mix_input


def test_channel_options():
    assert channel_options(1) == [((0,), False)]
    assert channel_options(2) == [((0,), False), ((1,), False),
                                  ((0, 1), True), ((0, 1), False)]
    opts = channel_options(4)
    assert len(opts) == 8
    assert ((2, 3), True) in opts and ((2, 3), False) in opts
    assert ((1, 2), True) not in opts  # solo pares 1+2, 3+4
    assert len(channel_options(3)) == 5  # el canal impar suelto solo va en mono


def _indata():
    # 4 canales con valores distintos para saber de dónde vino cada muestra
    return np.tile(np.array([0.1, 0.2, 0.3, 0.4], dtype=np.float32), (8, 1))


def test_mix_mono_one_channel_centered():
    out = np.zeros((8, 2), dtype=np.float32)
    mix_input(_indata(), (1,), False, 1.0, out)
    assert np.allclose(out, 0.2)


def test_mix_sum_not_average():
    out = np.zeros((8, 2), dtype=np.float32)
    mix_input(_indata(), (0, 1), False, 1.0, out)
    assert np.allclose(out, 0.3)  # 0.1 + 0.2, a los dos lados


def test_mix_stereo_pair():
    out = np.zeros((8, 2), dtype=np.float32)
    mix_input(_indata(), (2, 3), True, 0.5, out)
    assert np.allclose(out[:, 0], 0.15) and np.allclose(out[:, 1], 0.2)


def test_mix_stereo_to_mono_output_averages():
    out = np.zeros((8, 1), dtype=np.float32)
    mix_input(_indata(), (2, 3), True, 1.0, out)
    assert np.allclose(out, 0.35)


def test_mix_clips():
    out = np.zeros((8, 2), dtype=np.float32)
    loud = np.full((8, 4), 0.9, dtype=np.float32)
    mix_input(loud, (0, 1, 2), False, 2.0, out)
    assert out.max() == 1.0
    mix_input(-loud, (0, 1, 2), False, 2.0, out)
    assert out.min() == -1.0


# ── MonitorCore: el callback, en este proceso ─────────────────────────

def _block(core, indata, n_out=2):
    out = np.zeros((len(indata), n_out), dtype=np.float32)
    core.callback(indata, out, len(indata), None, None)
    return out


def test_core_gain_mute_route_levels():
    core = audio_input.MonitorCore()
    core.ctrl[audio_input._GAIN] = 0.5
    core.set_route((0,), False)
    ind = np.zeros((16, 4), dtype=np.float32)
    ind[:, 0], ind[:, 2] = 0.4, -0.8
    assert np.allclose(_block(core, ind), 0.2)

    core.ctrl[audio_input._MUTED] = 1.0
    assert not _block(core, ind).any()
    core.ctrl[audio_input._MUTED] = 0.0

    core.set_route((2,), False)
    assert np.allclose(_block(core, ind), -0.4)
    # pico antes de la ganancia, también con mute
    assert core.levels[0] == pytest.approx(0.4) and core.levels[2] == pytest.approx(0.8)


def test_core_half_written_route_is_silent():
    core = audio_input.MonitorCore()
    core.ctrl[audio_input._GAIN] = 1.0
    core.ctrl[audio_input._NROUTE] = 0  # set_route a medio escribir
    assert not _block(core, np.ones((8, 2), dtype=np.float32)).any()


def test_core_tap_keeps_last_samples_in_order_and_wraps():
    core = audio_input.MonitorCore()
    core.ctrl[audio_input._GAIN] = 1.0
    core.set_route((0,), False)
    total = 0
    for _ in range(70):  # 70 * 128 > TAP_SIZE: da la vuelta al anillo
        ind = np.zeros((128, 2), dtype=np.float32)
        ind[:, 0] = (np.arange(128) + total) / 100000.0
        _block(core, ind)
        total += 128
    expected = (np.arange(total - 300, total) / 100000.0).astype(np.float32)
    assert np.allclose(core.read_tap(300), expected)
    core.ctrl[audio_input._MUTED] = 1.0
    _block(core, np.ones((128, 2), dtype=np.float32))
    assert not core.read_tap(128).any()  # muteada no se ve en el visualizador


# ── InputMonitor ↔ _worker_main: el "proceso" corre en un hilo, con sd falso ──

class FakeStream:
    instances = []

    def __init__(self, **kw):
        self.kw = kw
        self.active = False
        self.closed = False
        self.latency = (0.005, 0.006)
        self.samplerate = kw["samplerate"]
        FakeStream.instances.append(self)

    def start(self):
        self.active = True

    def stop(self):
        self.active = False
        self.kw["finished_callback"]()  # PortAudio también lo llama al parar a mano

    def close(self):
        self.closed = True

    def die(self):
        """USB desconectado: PortAudio termina el stream por su cuenta."""
        self.active = False
        self.kw["finished_callback"]()

    def block(self, indata):
        out = np.zeros((len(indata), self.kw["channels"][1]), dtype=np.float32)
        self.kw["callback"](indata, out, len(indata), None, None)
        return out


def launch_in_thread(self):
    """Reemplazo de InputMonitor._launch para tests: mismo protocolo, sin proceso."""
    import multiprocessing as mp
    import threading
    parent, child = mp.Pipe()
    t = threading.Thread(target=audio_input._worker_main, args=(child, self._ctrl, self._buf),
                         daemon=True)
    t.start()
    return parent, t


DEVS = [{"name": "AudioBox", "hostapi": 0, "max_input_channels": 64,
         "max_output_channels": 2, "default_samplerate": 44100.0}]


def fake_query(device=None, kind=None):
    if device is None and kind is None:
        return DEVS
    return DEVS[0]


@pytest.fixture
def fake_sd(monkeypatch):
    FakeStream.instances = []
    monkeypatch.setattr(audio_input.sd, "Stream", FakeStream)
    monkeypatch.setattr(audio_input.sd, "query_devices", fake_query)
    monkeypatch.setattr(audio_input.sd, "query_hostapis", lambda: [{"name": "ALSA"}])
    monkeypatch.setattr(audio_input, "_reinit_portaudio", lambda: None)
    monkeypatch.setattr(InputMonitor, "_launch", launch_in_thread)
    # sin pactl real ni `pactl subscribe` de la máquina en los tests
    monkeypatch.setattr(audio_input, "system_input_only", lambda: False)
    return FakeStream


@pytest.fixture
def monitor(fake_sd):
    calls = []
    m = InputMonitor(on_stopped=lambda: calls.append(1))
    m.lost_calls = calls
    yield m
    m.shutdown()


def test_monitor_opens_all_channels_capped(monitor, fake_sd):
    monitor.start(None, (0,))
    s = fake_sd.instances[-1]
    # un dispositivo virtual que dice 64 canales se abre con el tope, nunca con 1
    assert s.kw["channels"] == (audio_input.MAX_INPUT_CHANNELS, 2)
    assert s.kw["blocksize"] == audio_input.DEFAULT_BLOCKSIZE
    assert s.kw["latency"] == audio_input.DEFAULT_LATENCY_S
    assert monitor.running and monitor.latency_ms == pytest.approx(11.0)
    assert monitor.channels == audio_input.MAX_INPUT_CHANNELS
    assert monitor.samplerate == 44100.0


def test_monitor_controls_travel_through_shared_memory(monitor, fake_sd):
    monitor.start(None, (0,))
    s = fake_sd.instances[-1]
    ind = np.zeros((16, 8), dtype=np.float32)
    ind[:, 0], ind[:, 2] = 0.4, -0.8
    monitor.gain = 0.5
    assert np.allclose(s.block(ind), 0.2)
    monitor.muted = True
    assert not s.block(ind).any()
    monitor.muted = False
    monitor.set_route((2,), False)  # sin reabrir el stream
    assert len(fake_sd.instances) == 1 and monitor.route == ((2,), False)
    assert np.allclose(s.block(ind), -0.4)
    levels = monitor.read_levels()
    assert levels[0] == pytest.approx(0.4) and levels[2] == pytest.approx(0.8)
    assert not monitor.read_levels().any()  # leer resetea
    assert len(monitor.read_tap(16)) == 16


def test_monitor_errors(monitor, fake_sd):
    with pytest.raises(ValueError):
        monitor.start(None, (8,))
    with pytest.raises(ValueError):
        monitor.start(None, (0,), stereo=True)
    with pytest.raises(LookupError) as e:
        monitor.start(("UMC404HD", "ALSA"), (0,))
    assert e.value.args[0] == "UMC404HD"
    assert not fake_sd.instances and not monitor.running
    monitor.start(("AudioBox", "ALSA"), (0,))  # por nombre + hostapi
    assert fake_sd.instances[-1].kw["device"] == (0, None)
    with pytest.raises(ValueError):
        monitor.set_route((0, 1, 2), True)


def test_stop_and_restart_close_streams_without_reporting(monitor, fake_sd):
    monitor.start(None, (0,))
    monitor.start(None, (1,))
    first, second = fake_sd.instances
    assert first.closed and not second.closed
    monitor.stop()
    assert second.closed and not monitor.running and not monitor.lost_calls
    monitor.stop()  # idempotente


def test_device_lost_reports_once(monitor, fake_sd):
    import time
    monitor.start(None, (0,))
    fake_sd.instances[-1].die()
    for _ in range(200):
        if monitor.lost_calls:
            break
        time.sleep(0.01)
    assert monitor.lost_calls == [1] and not monitor.running
    monitor.start(None, (0,))  # el proceso sigue vivo: se puede volver a arrancar
    assert monitor.running and fake_sd.instances[0].closed


# ── Proceso real ───────────────────────────────────────────────────────

def test_real_worker_process_starts_answers_and_quits():
    """Spawn de verdad: el hijo importa audio_input, inicializa su PortAudio y contesta."""
    m = InputMonitor()
    with pytest.raises(LookupError):
        m.start(("PlayIt-no-existe", "ALSA"), (0,))
    proc = m._worker
    assert proc.is_alive()
    m.shutdown()
    proc.join(2)
    assert not proc.is_alive()


def test_main_is_light_for_the_worker_process():
    """El hijo reimporta main.py como __mp_main__: no debe arrastrar Qt ni la app."""
    import subprocess
    import sys
    from pathlib import Path
    root = Path(__file__).parent.parent
    code = ("import runpy, sys; runpy.run_path('main.py', run_name='__mp_main__'); "
            "print(any(m.startswith('PyQt6') for m in sys.modules), 'audio_player' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True,
                         text=True, timeout=30).stdout.split()
    assert out == ["False", "False"]


def test_find_device(monkeypatch):
    devs = [{"name": "HDMI", "hostapi": 0, "max_input_channels": 0, "default_samplerate": 1},
            {"name": "AudioBox", "hostapi": 0, "max_input_channels": 4,
             "default_samplerate": 44100.0},
            {"name": "AudioBox", "hostapi": 1, "max_input_channels": 2,
             "default_samplerate": 48000.0}]
    monkeypatch.setattr(audio_input, "system_input_only", lambda: False)
    monkeypatch.setattr(audio_input.sd, "query_devices", lambda: devs)
    monkeypatch.setattr(audio_input.sd, "query_hostapis",
                        lambda: [{"name": "ALSA"}, {"name": "WASAPI"}])
    assert [d["index"] for d in audio_input.list_input_devices()] == [1, 2]
    assert audio_input.find_device("AudioBox", "WASAPI") == 2
    assert audio_input.find_device("AudioBox", "MME") is None


def test_linux_sound_server_hides_direct_devices(monkeypatch):
    monkeypatch.setattr(audio_input.sys, "platform", "linux")
    monkeypatch.setattr(audio_input.sd, "query_devices", lambda: [
        {"name": "AudioBox 44 VSL: USB Audio (hw:2,0)", "max_input_channels": 4},
        {"name": "pipewire", "max_input_channels": 64}])
    assert audio_input.system_input_only()
    monkeypatch.setattr(audio_input, "_pactl_sources", lambda: (
        "mic", [("mic", "Laptop", 2), ("alsa_input.usb-UMC", "UMC404HD 192k", 4)]))
    # en vez de los hw:X,Y de PortAudio, las fuentes de PipeWire
    assert audio_input.list_input_devices() == [
        {"index": None, "name": "mic", "label": "Laptop", "hostapi": "PipeWire", "channels": 2},
        {"index": None, "name": "alsa_input.usb-UMC", "label": "UMC404HD 192k",
         "hostapi": "PipeWire", "channels": 4}]
    monkeypatch.setattr(audio_input.sys, "platform", "win32")
    assert not audio_input.system_input_only()


def test_system_input_info_parses_pactl(monkeypatch):
    import json
    import subprocess
    sources = [
        {"name": "laptop_mic", "description": "Mic", "channel_map": "front-left,front-right"},
        {"name": "alsa_input.usb-AudioBox", "description": None, "properties":
         {"device.description": "AudioBox 44 VSL"},
         "channel_map": "front-left,front-right,rear-left,rear-right"},
        {"name": "alsa_output.usb-AudioBox.monitor", "description": "Monitor",
         "channel_map": "front-left,front-right"}]

    def run(cmd, **kw):
        out = "alsa_input.usb-AudioBox\n" if "get-default-source" in cmd else json.dumps(sources)
        return subprocess.CompletedProcess(cmd, 0, stdout=out)

    monkeypatch.setattr(audio_input.sys, "platform", "linux")
    monkeypatch.setattr(audio_input.shutil, "which", lambda _: "/usr/bin/pactl")
    monkeypatch.setattr(audio_input.subprocess, "run", run)
    assert audio_input.system_input_info() == ("AudioBox 44 VSL", 4)
    _, names = audio_input._pactl_sources()
    assert [n for n, _, _ in names] == ["laptop_mic", "alsa_input.usb-AudioBox"]  # sin monitores
    monkeypatch.setattr(audio_input.shutil, "which", lambda _: None)
    assert audio_input.system_input_info() is None


def test_reinit_only_when_open_fails(monitor, fake_sd, monkeypatch):
    reinits = []
    monkeypatch.setattr(audio_input, "_reinit_portaudio", lambda: reinits.append(1))
    monitor.start(None, (0,))
    assert not reinits  # camino rápido: sin releer dispositivos (~200 ms)
    with pytest.raises(LookupError):
        monitor.start(("UMC404HD", "ALSA"), (0,))
    assert reinits == [1]  # no estaba: se relee una vez por si se acaba de conectar
    with pytest.raises(ValueError):
        monitor.start(None, (9,))
    assert reinits == [1]  # un ruteo imposible no se arregla releyendo


def test_pipewire_source_targets_capture_only_in_worker(monitor, fake_sd, monkeypatch):
    """Una fuente de PipeWire se abre por "default" con PIPEWIRE_NODE;
    una que no existe falla en vez de caer callada en la entrada por defecto."""
    import os
    monkeypatch.delenv("PIPEWIRE_NODE", raising=False)
    monkeypatch.delenv("PIPEWIRE_ALSA", raising=False)
    monkeypatch.setattr(audio_input, "_pactl_sources",
                        lambda: ("mic", [("mic", "Laptop", 2), ("umc", "UMC404HD", 4)]))
    monkeypatch.setattr(audio_input, "_SourceWatcher", lambda name, on_gone: None)
    monitor.start(("umc", "PipeWire"), (0,))
    assert fake_sd.instances[-1].kw["device"] == (None, None)
    assert os.environ["PIPEWIRE_NODE"] == "umc"
    with pytest.raises(LookupError):
        monitor.start(("umc-desconectada", "PipeWire"), (0,))
    monitor.start(None, (0,))  # entrada del sistema: suelta la fuente fijada
    assert "PIPEWIRE_NODE" not in os.environ


def test_advancing_detects_stalled_callback(monitor, fake_sd):
    monitor.start(None, (0,))
    s = fake_sd.instances[-1]
    assert monitor.advancing()  # primera lectura tras arrancar
    assert not monitor.advancing()  # sin callbacks: quieto
    s.block(np.zeros((128, 8), dtype=np.float32))
    assert monitor.advancing()


class FakePactl:
    """`pactl subscribe` falso: entrega las líneas dadas y termina."""

    def __init__(self, lines):
        self.stdout = iter(lines)
        self.terminated = False

    def terminate(self):
        self.terminated = True


def _watch(monkeypatch, lines, present):
    import threading
    monkeypatch.setattr(audio_input, "_pactl_sources",
                        lambda: ("x", [(n, n, 2) for n in present]))
    gone = threading.Event()
    w = audio_input._SourceWatcher("umc", lambda watcher: gone.set(),
                                   popen=lambda *a, **k: FakePactl(lines))
    return w, gone


def test_source_watcher_fires_only_when_its_source_goes(monkeypatch):
    w, gone = _watch(monkeypatch, ["Event 'remove' on source #12\n"], present=["umc", "mic"])
    assert not gone.wait(0.3)  # se quitó otra fuente: la nuestra sigue
    w, gone = _watch(monkeypatch, ["Event 'new' on source #13\n",
                                   "Event 'remove' on source #12\n"], present=["mic"])
    assert gone.wait(2)
    w, gone = _watch(monkeypatch, [], present=[])
    w.stop()
    assert w._proc.terminated and not gone.wait(0.2)


def test_source_watcher_reads_pactl_in_english(monkeypatch):
    """pactl traduce los eventos al idioma del sistema: sin LC_ALL=C, en una máquina en
    español nunca aparecía "'remove' on source" y la desconexión pasaba de largo."""
    calls = []
    monkeypatch.setattr(audio_input, "_pactl_sources", lambda: ("x", []))
    audio_input._SourceWatcher("umc", lambda w: None,
                               popen=lambda *a, **k: calls.append(k) or FakePactl([]))
    assert calls[0]["env"]["LC_ALL"] == "C"


def test_worker_silences_and_reports_when_source_goes(monitor, fake_sd, monkeypatch):
    """Fuente desconectada: el proceso calla la salida al instante, cierra y avisa."""
    import time
    watchers = []

    class W:
        def __init__(self, name, on_gone):
            self.on_gone = on_gone
            self.stopped = False
            watchers.append(self)

        def stop(self):
            self.stopped = True

    monkeypatch.setattr(audio_input, "_SourceWatcher", W)
    monkeypatch.setattr(audio_input, "_pactl_sources", lambda: ("mic", [("umc", "UMC", 4)]))
    monitor.start(("umc", "PipeWire"), (0,))
    watchers[0].on_gone(watchers[0])
    for _ in range(200):
        if monitor.lost_calls:
            break
        time.sleep(0.01)
    assert monitor.lost_calls == [1] and not monitor.running
    assert fake_sd.instances[-1].closed and watchers[0].stopped
    assert monitor.route == ((), False)  # NROUTE = 0: el callback calla


def test_callback_asks_realtime_once_per_stream(monkeypatch):
    calls = []
    monkeypatch.setattr(audio_input, "_make_thread_realtime", lambda: calls.append(1) or False)
    core = audio_input.MonitorCore()
    core.set_route((0,), False)
    for _ in range(3):
        _block(core, np.zeros((8, 2), dtype=np.float32))
    assert calls == [1] and core.ctrl[audio_input._RT] == -1  # sin permiso: normal, sin reintentar
    core.reset()  # stream nuevo = hilo nuevo: se vuelve a pedir
    _block(core, np.zeros((8, 2), dtype=np.float32))
    assert calls == [1, 1]


def test_windows_usa_wasapi_y_asignador(monkeypatch):
    devs = [
        {"name": "Asignador de sonido", "hostapi": 0, "max_input_channels": 0,
         "max_output_channels": 2, "default_samplerate": 44100.0},
        {"name": "UMC", "hostapi": 0, "max_input_channels": 4,
         "max_output_channels": 0, "default_samplerate": 44100.0},
        {"name": "UMC", "hostapi": 1, "max_input_channels": 4,
         "max_output_channels": 0, "default_samplerate": 44100.0},
        {"name": "Jack", "hostapi": 1, "max_input_channels": 0,
         "max_output_channels": 2, "default_samplerate": 48000.0},
    ]
    apis = [{"name": "MME", "devices": [1, 0]},
            {"name": "Windows WASAPI", "devices": [2, 3],
             "default_input_device": 2, "default_output_device": 3}]

    def query(device=None, kind=None):
        return devs if device is None else devs[device]

    monkeypatch.setattr(audio_input.sys, "platform", "win32")
    monkeypatch.setattr(audio_input.sd, "query_devices", query)
    monkeypatch.setattr(audio_input.sd, "query_hostapis", lambda: apis)
    monkeypatch.setattr(audio_input.sd, "WasapiSettings", lambda **kw: kw, raising=False)
    monkeypatch.setattr(audio_input.sd, "Stream", FakeStream)

    assert audio_input.follow_default_output() == 0
    assert [d["index"] for d in audio_input.list_input_devices()] == [2]
    core = audio_input.MonitorCore()
    audio_input._try_open(core, None, (0,), False, 128, 0.006, lambda: None)
    kw = FakeStream.instances[-1].kw
    assert kw["device"] == (2, 3) and kw["samplerate"] == 48000.0 and kw["latency"] == 0.0
    assert kw["blocksize"] == 128
    assert kw["extra_settings"][0] == {"exclusive": True}  # entrada exclusiva primero

    # Si la interfaz no acepta exclusivo, todo compartido
    class NoExclusive(FakeStream):
        def __init__(self, **kw):
            if isinstance(kw["extra_settings"], tuple):
                raise audio_input.sd.PortAudioError("exclusivo")
            super().__init__(**kw)
    monkeypatch.setattr(audio_input.sd, "Stream", NoExclusive)
    audio_input._try_open(core, None, (0,), False, 128, 0.006, lambda: None)
    assert FakeStream.instances[-1].kw["extra_settings"] == {"auto_convert": True}
    monkeypatch.setattr(audio_input.sd, "Stream", FakeStream)
    with pytest.raises(LookupError):
        audio_input._try_open(core, ("UMC", "MME"), (0,), False, 128, 0.006, lambda: None)

    # ASIO: entrada y salida del mismo driver, a la tasa de Windows, bloque fijo
    devs.append({"name": "UMC ASIO", "hostapi": 2, "max_input_channels": 4,
                 "max_output_channels": 4, "default_samplerate": 44100.0})
    apis.append({"name": "ASIO", "devices": [4]})
    assert [d["index"] for d in audio_input.list_input_devices()] == [2, 4]
    audio_input._try_open(core, ("UMC ASIO", "ASIO"), (0,), False, 128, 0.006, lambda: None)
    kw = FakeStream.instances[-1].kw
    assert kw["device"] == (4, 4) and kw["samplerate"] == 48000.0 and kw["blocksize"] == 128
    assert kw["latency"] == 0.0
    assert kw["extra_settings"] is None


def test_output_watcher_avisa_solo_al_cambiar():
    import threading
    ids = iter(["a", "a", None, "b", "b", "c"])
    changed = threading.Semaphore(0)
    audio_input._OutputWatcher(changed.release, get_id=lambda: next(ids, "c"), interval=0.001)
    assert changed.acquire(timeout=2) and changed.acquire(timeout=2)
    assert not changed.acquire(timeout=0.05)  # a→b y b→c; None (sin salida) no cuenta
