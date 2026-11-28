"""Entrada externa en el reproductor: encendido (menú / Alt+5 / diálogo), config en vivo,
errores y desconexión. InputMonitor real con sd.Stream falso; settings en memoria."""
import numpy as np
import pytest

import audio_input
import audio_player
import dialogs


from test_audio_input import FakeStream, fake_query, launch_in_thread

DEVICES = [{"index": 0, "name": "AudioBox", "label": "AudioBox [ALSA]", "hostapi": "ALSA",
            "channels": 4}]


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
    # sin pactl real ni `pactl subscribe` de la máquina en los tests
    monkeypatch.setattr(audio_input, "system_input_only", lambda: False)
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


def test_dialog_pipewire_sources(env, qtbot, monkeypatch):
    """Linux + PipeWire: la entrada del sistema más cada fuente, con nombre y canales reales;
    elegir una guarda node.name + etiqueta, y una elegida pero desconectada se conserva."""
    player, saved = env
    sources = [{"index": None, "name": "alsa_input.usb-UMC", "label": "UMC404HD 192k",
                "hostapi": "PipeWire", "channels": 4}]
    monkeypatch.setattr(dialogs, "list_input_devices", lambda: sources)
    monkeypatch.setattr(dialogs, "system_input_only", lambda: True)
    monkeypatch.setattr(dialogs, "system_input_info", lambda: ("Laptop mic", 2))
    dlg = dialogs.ExternalInputDialog(player)
    qtbot.addWidget(dlg)
    assert dlg.device_combo.count() == 2
    assert "Laptop mic" in dlg.device_combo.itemText(0)
    assert len(dlg.meters) == 2
    dlg.device_combo.setCurrentIndex(1)
    cfg = saved["external_input"]
    assert (cfg["device"], cfg["hostapi"], cfg["label"]) == (
        "alsa_input.usb-UMC", "PipeWire", "UMC404HD 192k")
    assert len(dlg.meters) == 4 and dlg.channel_combo.count() == 8  # 4 mono + 2 pares x2
    dlg.reject()

    monkeypatch.setattr(dialogs, "list_input_devices", lambda: [])  # USB desconectado
    dlg = dialogs.ExternalInputDialog(player)
    qtbot.addWidget(dlg)
    assert dlg.device_combo.count() == 2
    assert "UMC404HD 192k" in dlg.device_combo.currentText()
    assert saved["external_input"]["device"] == "alsa_input.usb-UMC"  # no se pierde
    dlg.reject()


def test_watchdog_reports_stalled_input(env):
    player, saved = env
    player.set_input_enabled(True)
    for _ in range(1 + player.INPUT_STALL_LIMIT):  # el callback no corre nunca
        player._check_input_alive()
    assert not player.input_monitor.running and not player.input_action.isChecked()
    assert not player._input_watchdog.isActive()


def test_input_dial_active_only_while_monitoring(env):
    player, _ = env
    assert player.input_dial.is_inactive()
    player.set_input_enabled(True)
    assert not player.input_dial.is_inactive()
    player.set_input_enabled(False)
    assert player.input_dial.is_inactive()


def test_input_dial_double_click_toggles_without_moving(env, qtbot):
    from PyQt6.QtCore import QPoint, Qt
    player, saved = env
    dial = player.input_dial
    player.apply_input_config(gain=0.5)
    edge = QPoint(dial.width() // 2, 4)  # arriba del anillo: un clic ahí movería el valor
    qtbot.mouseDClick(dial, Qt.MouseButton.LeftButton, pos=edge)  # apagada: la enciende
    assert player.input_monitor.running and not dial.is_inactive()
    qtbot.mousePress(dial, Qt.MouseButton.LeftButton, pos=edge)  # 1er clic: mueve
    qtbot.mouseRelease(dial, Qt.MouseButton.LeftButton, pos=edge)
    assert dial.value() != 50  # el clic suelto sí mueve la perilla
    qtbot.mouseDClick(dial, Qt.MouseButton.LeftButton, pos=edge)  # 2º: apaga y deshace
    assert not player.input_monitor.running and dial.is_inactive()
    assert dial.value() == 50 and saved["external_input"]["gain"] == pytest.approx(0.5)


def test_inactive_dial_ignores_wheel(env, qtbot):
    from PyQt6.QtCore import QPoint, QPointF, Qt
    from PyQt6.QtGui import QWheelEvent
    from PyQt6.QtWidgets import QApplication
    player, _ = env
    dial = player.input_dial
    before = dial.value()
    ev = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, 120),
                     Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                     Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(dial, ev)
    assert dial.value() == before


def test_input_dial_and_dialog_share_the_gain(env, qtbot):
    player, saved = env
    player.input_dial.setValue(137)  # el dial de la ventana principal
    assert saved["external_input"]["gain"] == pytest.approx(1.37)
    player.set_input_enabled(True)
    player.input_dial.setValue(80)
    assert player.input_monitor.gain == pytest.approx(0.8)  # en vivo
    dlg = dialogs.ExternalInputDialog(player)
    qtbot.addWidget(dlg)
    assert dlg.gain_slider.value() == 80
    dlg.gain_slider.setValue(120)  # desde el diálogo: el dial lo refleja
    assert player.input_dial.value() == 120
    dlg.reject()
