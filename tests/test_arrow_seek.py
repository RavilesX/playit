"""Las flechas saltan 5 s tenga el foco quien lo tenga."""
from PyQt6.QtCore import Qt


def test_arrows_seek_with_any_focus(player, qtbot, monkeypatch):
    seeks = []
    monkeypatch.setattr(player, "seek_to", seeks.append)
    player.show()
    player.activateWindow()
    qtbot.waitUntil(player.isActiveWindow)
    player.progress_song.setEnabled(True)
    player.progress_song.setRange(0, 60000)
    player.progress_song.setValue(20000)

    player.tabs.setCurrentWidget(player.lyrics_container)
    for widget in (player.playlist_widget, player.lyrics_current,
                   player.progress_song, player.repeat_btn):
        widget.setFocus()
        seeks.clear()
        qtbot.keyClick(widget, Qt.Key.Key_Right)
        qtbot.keyClick(widget, Qt.Key.Key_Left)
        assert seeks == [25000, 15000], widget

    player.progress_song.setEnabled(False)
    seeks.clear()
    qtbot.keyClick(player.playlist_widget, Qt.Key.Key_Right)
    assert seeks == []
