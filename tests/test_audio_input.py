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
    assert audio_input.list_input_devices() == []
    monkeypatch.setattr(audio_input.sys, "platform", "win32")
    assert not audio_input.system_input_only()


def test_system_input_info_parses_pactl(monkeypatch):
    import json
    import subprocess
    sources = [
        {"name": "laptop_mic", "description": "Mic", "channel_map": "front-left,front-right"},
        {"name": "alsa_input.usb-AudioBox", "description": None, "properties":
         {"device.description": "AudioBox 44 VSL"},
         "channel_map": "front-left,front-right,rear-left,rear-right"}]

    def run(cmd, **kw):
        out = "alsa_input.usb-AudioBox\n" if "get-default-source" in cmd else json.dumps(sources)
        return subprocess.CompletedProcess(cmd, 0, stdout=out)

    monkeypatch.setattr(audio_input.sys, "platform", "linux")
    monkeypatch.setattr(audio_input.shutil, "which", lambda _: "/usr/bin/pactl")
    monkeypatch.setattr(audio_input.subprocess, "run", run)
    assert audio_input.system_input_info() == ("AudioBox 44 VSL", 4)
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
