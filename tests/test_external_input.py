"""Entrada externa en el reproductor: encendido (menú / Alt+5 / diálogo), config en vivo,
errores y desconexión. InputMonitor real con sd.Stream falso; settings en memoria."""
import numpy as np
import pytest

import audio_input
import audio_player
import dialogs


from test_audio_input import FakeStream, fake_query, launch_in_thread

DEVICES = [{"index": 0, "name": "AudioBox", "hostapi": "ALSA", "channels": 4,
            "samplerate": 44100.0}]


@pytest.fixture
def env(player, monkeypatch):
    saved = {}
    FakeStream.instances = []
    monkeypatch.setattr(audio_player, "save_setting", lambda k, v: saved.update({k: v}))
    monkeypatch.setattr(audio_player, "load_settings", lambda: dict(saved))
    monkeypatch.setattr(audio_player, "styled_message_box",
                        lambda *a, **k: saved.setdefault("_msgs", []).append(a[2]))
    monkeypatch.setattr(audio_input.sd, "Stream", FakeStream)
    monkeypatch.setattr(audio_input.sd, "query_devices", fake_query)
    monkeypatch.setattr(audio_input.sd, "query_hostapis", lambda: [{"name": "ALSA"}])
    monkeypatch.setattr(audio_input, "_reinit_portaudio", lambda: None)
    monkeypatch.setattr(audio_input.InputMonitor, "_launch", launch_in_thread)
    monkeypatch.setattr(dialogs, "list_input_devices", lambda: DEVICES)
    monkeypatch.setattr(dialogs, "system_input_only", lambda: False)
    monkeypatch.setattr(dialogs, "system_input_info", lambda: None)
    monkeypatch.setattr(player, "input_cfg", dict(player.INPUT_DEFAULTS))
    yield player, saved
    player.set_input_enabled(False)
    player.input_monitor.shutdown()  # el próximo test lanza su propio "proceso"


def test_toggle_on_off_syncs_menu_and_warns_once(env):
    player, saved = env
    player.set_input_enabled(True)
    assert player.input_monitor.running and player.input_action.isChecked()
    assert player._input_viz_timer.isActive()
    assert len(saved["_msgs"]) == 1 and saved["input_feedback_warned"]
    player.set_input_enabled(False)
    player.set_input_enabled(True)
    assert len(saved["_msgs"]) == 1  # el aviso de acople sale una sola vez
    player.set_input_enabled(False)
    assert not player.input_monitor.running and not player.input_action.isChecked()
    assert not player._input_viz_timer.isActive()


def test_config_applies_live_and_persists(env):
    player, saved = env
    player.set_input_enabled(True)
    player.apply_input_config(gain=1.5)
    assert player.input_monitor.gain == 1.5 and len(FakeStream.instances) == 1
    player.apply_input_config(channels=[2, 3], stereo=True)
    assert player.input_monitor.route == ((2, 3), True)
    assert len(FakeStream.instances) == 1  # ruteo sin reabrir
    player.apply_input_config(blocksize=256)
    assert len(FakeStream.instances) == 2
    assert FakeStream.instances[-1].kw["blocksize"] == 256
    assert saved["external_input"]["channels"] == [2, 3]


def test_saved_device_missing_reports_and_stays_off(env):
    player, saved = env
    player.input_cfg.update(device="UMC404HD", hostapi="ALSA")
    player.set_input_enabled(True)
    assert not player.input_monitor.running and not player.input_action.isChecked()
    assert "UMC404HD" in saved["_msgs"][-1]


def test_saved_device_found_by_name(env):
    player, _ = env
    player.input_cfg.update(device="AudioBox", hostapi="ALSA")
    player.set_input_enabled(True)
    assert FakeStream.instances[-1].kw["device"] == (0, None)


def test_device_lost_turns_off(env, qtbot):
    player, _ = env
    player.set_input_enabled(True)
    FakeStream.instances[-1].die()  # PortAudio: el USB se desconectó
    qtbot.waitUntil(lambda: not player.input_action.isChecked())
    assert not player._input_viz_timer.isActive()


def test_input_feeds_visualizer_without_song(env, monkeypatch):
    player, _ = env
    fed = []
    monkeypatch.setattr(player.analyzer, "process", lambda chunk: fed.append(len(chunk)))
    player.set_input_enabled(True)
    player._feed_input_visualizer()
    assert fed == [int(44100 * 0.033)]


def test_dialog_lists_routes_and_drives_player(env, qtbot):
    player, saved = env
    player.input_cfg.update(device="AudioBox", hostapi="ALSA")
    dlg = dialogs.ExternalInputDialog(player)
    qtbot.addWidget(dlg)
    assert dlg.device_combo.currentIndex() == 1
    labels = [dlg.channel_combo.itemText(i) for i in range(dlg.channel_combo.count())]
    assert labels[0] == "Entrada 1 (mono)" and "Entradas 3+4 (estéreo)" in labels
    assert len(dlg.meters) == 4

    dlg.channel_combo.setCurrentIndex(labels.index("Entradas 1+2 (mono, suma)"))
    assert saved["external_input"]["channels"] == [0, 1]
    assert saved["external_input"]["stereo"] is False

    dlg.listen_chk.click()
    assert player.input_monitor.running
    levels = np.array([0.5, 1.0, 0.0, 0.0], dtype=np.float32)
    player.input_monitor._core.levels[:4] = levels
    dlg._tick()
    assert dlg.meters[1].property("clip") and not dlg.meters[0].property("clip")
    player.set_input_enabled(False)  # Alt+5 con el diálogo abierto
    dlg._tick()
    assert not dlg.listen_chk.isChecked()
    dlg.reject()


def test_route_labels():
    assert dialogs.input_route_label((0,), False) == "Entrada 1 (mono)"
    assert dialogs.input_route_label((2, 3), True) == "Entradas 3+4 (estéreo)"
    assert dialogs.input_route_label((0, 1), False) == "Entradas 1+2 (mono, suma)"


def test_dialog_system_input_mode(env, qtbot, monkeypatch):
    """Linux + PipeWire: una sola opción con el nombre y los canales reales, y lo guardado
    de antes (hw:X,Y) se migra a la entrada del sistema."""
    player, saved = env
    monkeypatch.setattr(dialogs, "list_input_devices", lambda: [])
    monkeypatch.setattr(dialogs, "system_input_only", lambda: True)
    monkeypatch.setattr(dialogs, "system_input_info", lambda: ("AudioBox 44 VSL", 4))
    player.input_cfg.update(device="AudioBox 44 VSL: USB Audio (hw:2,0)", hostapi="ALSA")
    dlg = dialogs.ExternalInputDialog(player)
    qtbot.addWidget(dlg)
    assert dlg.device_combo.count() == 1
    assert "AudioBox 44 VSL" in dlg.device_combo.itemText(0)
    assert saved["external_input"]["device"] is None
    assert len(dlg.meters) == 4 and dlg.channel_combo.count() == 8  # 4 mono + 2 pares x2
    dlg.reject()
