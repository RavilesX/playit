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


class FakeStream:
    instances = []

    def __init__(self, **kw):
        self.kw = kw
        self.callback = kw["callback"]
        self.finished_callback = kw["finished_callback"]
        self.active = False
        self.closed = False
        self.latency = (0.005, 0.006)
        FakeStream.instances.append(self)

    def start(self):
        self.active = True

    def stop(self):
        self.active = False
        self.finished_callback()  # PortAudio también lo llama al parar a mano

    def close(self):
        self.closed = True

    def die(self):
        """USB desconectado: PortAudio termina el stream por su cuenta."""
        self.active = False
        self.finished_callback()

    def block(self, indata):
        out = np.zeros((len(indata), self.kw["channels"][1]), dtype=np.float32)
        self.callback(indata, out, len(indata), None, None)
        return out


@pytest.fixture
def fake_sd(monkeypatch):
    FakeStream.instances = []
    monkeypatch.setattr(audio_input.sd, "Stream", FakeStream)

    def query(device=None, kind=None):
        if kind == "input":
            return {"name": "AudioBox", "max_input_channels": 64, "default_samplerate": 44100.0}
        return {"name": "out", "max_output_channels": 2}

    monkeypatch.setattr(audio_input.sd, "query_devices", query)
    return FakeStream


def test_monitor_opens_all_channels_capped(fake_sd):
    m = InputMonitor()
    m.start(None, (0,))
    s = fake_sd.instances[-1]
    # un dispositivo virtual que dice 64 canales se abre con el tope, nunca con 1
    assert s.kw["channels"] == (audio_input.MAX_INPUT_CHANNELS, 2)
    assert s.kw["blocksize"] == audio_input.DEFAULT_BLOCKSIZE
    assert s.kw["latency"] == audio_input.DEFAULT_LATENCY_S
    assert m.running and m.latency_ms == pytest.approx(11.0)


def test_monitor_gain_mute_route_levels(fake_sd):
    m = InputMonitor()
    m.start(None, (0,))
    s = fake_sd.instances[-1]
    ind = np.zeros((16, 8), dtype=np.float32)
    ind[:, 0], ind[:, 2] = 0.4, -0.8

    m.gain = 0.5
    assert np.allclose(s.block(ind), 0.2)

    m.muted = True
    assert not s.block(ind).any()
    m.muted = False

    m.set_route((2,), False)  # sin reabrir el stream
    assert len(fake_sd.instances) == 1
    assert np.allclose(s.block(ind), -0.4)

    levels = m.read_levels()  # pico antes de la ganancia, también con mute
    assert levels[0] == pytest.approx(0.4) and levels[2] == pytest.approx(0.8)
    assert not m.read_levels().any()  # leer resetea


def test_monitor_rejects_bad_route(fake_sd):
    m = InputMonitor()
    with pytest.raises(ValueError):
        m.start(None, (8,))
    with pytest.raises(ValueError):
        m.start(None, (0,), stereo=True)
    assert not fake_sd.instances
    m.start(None, (0,))
    with pytest.raises(ValueError):
        m.set_route((0, 1, 2), True)


def test_stop_closes_and_does_not_report(fake_sd):
    calls = []
    m = InputMonitor(on_stopped=lambda: calls.append(1))
    m.start(None, (0,))
    s = fake_sd.instances[-1]
    m.stop()
    assert s.closed and not m.running and not calls
    m.stop()  # idempotente


def test_restart_closes_previous(fake_sd):
    m = InputMonitor()
    m.start(None, (0,))
    m.start(None, (1,))
    assert fake_sd.instances[0].closed and not fake_sd.instances[1].closed


def test_device_lost_reports_then_stop_closes(fake_sd):
    calls = []
    m = InputMonitor(on_stopped=lambda: calls.append(1))
    m.start(None, (0,))
    s = fake_sd.instances[-1]
    s.die()
    assert calls == [1] and not m.running
    m.stop()  # lo que haría el hilo GUI al recibir el aviso
    assert s.closed and len(calls) == 1


def test_find_device(monkeypatch):
    devs = [{"name": "HDMI", "hostapi": 0, "max_input_channels": 0, "default_samplerate": 1},
            {"name": "AudioBox", "hostapi": 0, "max_input_channels": 4,
             "default_samplerate": 44100.0},
            {"name": "AudioBox", "hostapi": 1, "max_input_channels": 2,
             "default_samplerate": 48000.0}]
    monkeypatch.setattr(audio_input.sd, "query_devices", lambda: devs)
    monkeypatch.setattr(audio_input.sd, "query_hostapis",
                        lambda: [{"name": "ALSA"}, {"name": "WASAPI"}])
    assert [d["index"] for d in audio_input.list_input_devices()] == [1, 2]
    assert audio_input.find_device("AudioBox", "WASAPI") == 2
    assert audio_input.find_device("AudioBox", "MME") is None
