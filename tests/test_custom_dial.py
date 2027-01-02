"""Doble clic en la perilla: avisa, pero no mueve el valor.

Los eventos se envían uno por uno: QTest.mouseDClick omite el último
"soltar", que es justo donde QDial movía el valor.
"""
import pytest
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication

from ui_components import CustomDial

LEFT, NONE = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
PRESS, RELEASE = QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease
DOUBLE, MOVE = QEvent.Type.MouseButtonDblClick, QEvent.Type.MouseMove


@pytest.fixture
def dial(app):
    d = CustomDial()
    d.setRange(0, 200)
    d.setValue(50)
    d.resize(100, 100)
    yield d
    d.deleteLater()


def send(d, *kinds, pos=(85, 30)):
    for kind in kinds:
        QApplication.sendEvent(d, QMouseEvent(
            kind, QPointF(*pos), d.mapToGlobal(QPointF(*pos)),
            NONE if kind == MOVE else LEFT, NONE if kind == RELEASE else LEFT,
            Qt.KeyboardModifier.NoModifier))


def test_double_click_keeps_value(dial):
    fired = []
    dial.doubleClicked.connect(lambda: fired.append(1))
    send(dial, PRESS, RELEASE, DOUBLE, RELEASE)
    assert fired == [1]
    assert dial.value() == 50 and not dial.isSliderDown()


def test_moving_during_double_click_keeps_value(dial):
    send(dial, PRESS, RELEASE, DOUBLE)
    send(dial, MOVE, RELEASE, pos=(20, 30))
    assert dial.value() == 50


@pytest.mark.parametrize("inactive", [True, False])
def test_double_click_that_toggles_keeps_value(dial, inactive):
    dial.set_inactive(inactive)
    dial.doubleClicked.connect(lambda: dial.set_inactive(not dial.is_inactive()))
    send(dial, PRESS, RELEASE, DOUBLE, RELEASE)
    assert dial.is_inactive() is not inactive
    assert dial.value() == 50


def test_inactive_ignores_single_click(dial):
    dial.set_inactive(True)
    send(dial, PRESS, RELEASE)
    assert dial.value() == 50


def test_inactive_during_drag_releases_slider(dial):
    send(dial, PRESS)
    dial.set_inactive(True)
    send(dial, RELEASE)
    assert not dial.isSliderDown()


def test_drag_and_click_still_move(dial):
    send(dial, PRESS, RELEASE, DOUBLE, RELEASE)
    send(dial, PRESS, RELEASE)
    clicked = dial.value()
    assert clicked != 50
    send(dial, PRESS)
    send(dial, MOVE, RELEASE, pos=(20, 30))
    assert dial.value() not in (50, clicked)
