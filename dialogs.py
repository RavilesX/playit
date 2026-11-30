# PlayIt - Reproductor de audio de escritorio con separación de pistas
# Copyright (C) 2025-2026  Ricardo Aviles Sanders
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

from PyQt6.QtCore import Qt, pyqtSignal, QUrl, QPoint, QDir, QTimer
from PyQt6.QtGui import QDesktopServices, QImage, QPixmap, QPainter, QPen, QColor
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QTextEdit, QLabel, QPushButton, QLineEdit, QHBoxLayout,
    QFileDialog, QMessageBox, QCheckBox, QTableWidget, QTableWidgetItem,
    QAbstractItemView, QMenu, QWidget, QCompleter, QListWidget, QListWidgetItem,
    QComboBox, QSlider, QProgressBar, QGridLayout,
)
import numpy as np
import sounddevice as sd

from audio_input import (BLOCKSIZE_CHOICES, MAX_INPUT_CHANNELS, channel_options,
                         list_input_devices, system_input_info, system_input_only)
from demucs_worker import AUDIO_INPUT_EXTS, AUDIO_INPUT_FILTER
from i18n import N_, tr
from resources import resource_path, bg_image, styled_message_box, style_url
from ui_components import DialogTitleBar  # StyledButtons: solo lo usaba DownloadDialog (yt-dlp deshabilitado)
from version import __version__
import html
import logging
import os
import string
from pathlib import Path

logger = logging.getLogger(__name__)


def checkbox_css(text_css: str = "color: #cfcfe0; font-size: 12px;") -> str:
    """Mismos assets de checkbox que el resto de la app (incluyen la palomita);
    el indicador default pierde la marca sobre el tema oscuro."""
    unchecked = style_url('images/split_dialog/checkbox_unchecked.png')
    checked = style_url('images/split_dialog/checkbox_checked.png')
    hover = style_url('images/split_dialog/checkbox_hover01.png')
    hover_checked = style_url('images/split_dialog/checkbox_hover02.png')
    return f"""
        QCheckBox {{ {text_css} spacing: 8px; }}
        QCheckBox::indicator {{ width: 18px; height: 18px; image: url({unchecked}); }}
        QCheckBox::indicator:checked {{ image: url({checked}); }}
        QCheckBox::indicator:unchecked:hover {{ image: url({hover}); }}
        QCheckBox::indicator:checked:hover {{ image: url({hover_checked}); }}
    """


class BaseDialog(QDialog):
    def __init__(self, parent=None, title: str = "", size: tuple[int, int] = (400, 300)):
        super().__init__(parent)
        self.parent_window = parent
        # Conservar Qt.Dialog: solo FramelessWindowHint lo convertía en widget
        # hijo, encerrado en los márgenes de la ventana principal.
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle(title)
        self.setFixedSize(*size)
        self._setup_ui()
        self._center()

    def _setup_ui(self):
        self._create_title_bar()
        self.main_layout = QVBoxLayout()
        self.main_layout.addWidget(self.title_bar)
        self.setLayout(self.main_layout)

    def _create_title_bar(self):
        self.title_bar = DialogTitleBar(self)
        self.title_bar.title.setText(self.windowTitle())

    def _center(self):
        if not self.parent_window:
            return

        # Coordenadas globales: el diálogo es ventana propia, no hijo.
        parent_geo = self.parent_window.window().frameGeometry()
        self.move(parent_geo.center() - self.rect().center())


class AboutDialog(BaseDialog):
    LEGAL = N_("ESTE SOFTWARE SE PROPORCIONA 'TAL CUAL', SIN GARANTÍAS DE NINGÚN TIPO, YA SEAN EXPRESAS O IMPLÍCITAS, INCLUYENDO, PERO NO LIMITADO A, GARANTÍAS DE COMERCIABILIDAD, IDONEIDAD PARA UN PROPÓSITO PARTICULAR Y NO INFRACCIÓN. EN NINGÚN CASO, LOS AUTORES O COLABORADORES SERÁN RESPONSABLES DE DAÑOS DIRECTOS, INDIRECTOS, INCIDENTALES, ESPECIALES, EJEMPLARES O CONSECUENTES (INCLUYENDO, PERO NO LIMITADO A, LA ADQUISICIÓN DE BIENES O SERVICIOS SUSTITUTOS; LA PÉRDIDA DE USO, DATOS O BENEFICIOS; O LA INTERRUPCIÓN DEL NEGOCIO) DE CUALQUIER MANERA CAUSADOS Y BAJO CUALQUIER TEORÍA DE RESPONSABILIDAD, YA SEA POR CONTRATO, RESPONSABILIDAD ESTRICTA O AGRAVIO (INCLUYENDO NEGLIGENCIA O DE OTRA MANERA) QUE SURJA DE CUALQUIER FORMA DEL USO DE ESTE SOFTWARE, INCLUSO SI SE HA AVISADO DE LA POSIBILIDAD DE TALES DAÑOS. Mire la Licencia pública general GNU para obtener más detalles.Debería haber recibido una copia de la Licencia Pública General GNU junto con este programa. En caso contrario, consulte: https://www.gnu.org/licenses/.")
    # (ver locales: aviso de garantía de la GPL)
    PAYPAL_URL = "https://www.paypal.com/donate/?business=TULUZ868SK2BG&no_recurring=0&item_name=Desarrollo+apps+sin+fines+de+lucro%2C+no+necesitas+donar+para+usarlas%2C+pero+me+ayuda+y+me+inspira+a+seguir+creando+soluciones.&currency_code=USD"

    def __init__(self, parent=None):
        super().__init__(parent, tr("Sobre Playit"), (450, 550))
        self._setup_content()

    def _setup_content(self):
        text_edit = self._create_text_display()

        paypal_btn = self._create_paypal_button()

        # Layout
        self.main_layout.addWidget(text_edit)
        self.main_layout.addWidget(
            QLabel(tr("Se aceptan donaciones")),
            alignment=Qt.AlignmentFlag.AlignCenter
        )
        self.main_layout.addWidget(paypal_btn, alignment=Qt.AlignmentFlag.AlignCenter)

    def _create_text_display(self) -> QTextEdit:
        version_path = resource_path('images/main_window/main_icon.png')
        about_text = self._get_about_text(version_path)

        text_edit = QTextEdit()
        text_edit.setReadOnly(True)
        text_edit.setHtml(about_text)
        text_edit.setStyleSheet("""
            QTextEdit {
                color: #fc5490;
                background-color: qlineargradient(
                    spread:pad, x1:0, y1:0, x2:1, y2:0,
                    stop:0 rgba(0,0,0,0.7), stop:1 rgba(0,0,0,0.1)
                );
                border: 0px;
                padding-top: 2px;
                font-size: 16px;
            }
        """)
        return text_edit

    def _create_paypal_button(self) -> QPushButton:
        btn = QPushButton()
        btn.setFixedSize(70, 70)
        btn.setObjectName("aceptar_btn")
        bg_image(btn, "images/main_window/paypal.png")
        btn.clicked.connect(self._open_paypal_donation)
        return btn

    def _open_paypal_donation(self):
        url = QUrl(self.PAYPAL_URL)
        if url.isValid():
            QDesktopServices.openUrl(url)
        else:
            logger.warning("Invalid PayPal URL!")

    def _get_about_text(self, version_path: str) -> str:
        return f"""
        <style>
        li{{color:#b23c56;}}
        sub{{color:#c5c6c8;font-family: Arial, Helvetica, sans-serif;}}
        </style>
        <center><img src="{version_path}" width="100" height="100"></center>
        <center><sub>{tr('Versión')} {__version__}</sub></center>
        <p>{tr('Reproductor de Audio con separación de pistas.')}</p>
        <sub>{tr(self.LEGAL)}</sub>
        <p>{tr('Desarrollado por')}: RavilesX</p><p>Email: ravilesx@gmail.com</p>
        """


class SearchDialog(BaseDialog):
    search_requested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent, tr("Buscar en Playlist"), (300, 150))
        self._setup_search_ui()

    def _setup_search_ui(self):
        self.search_text = QLineEdit()
        self.search_text.setPlaceholderText(tr("Introduce texto a buscar..."))
        # Enter siempre dispara la búsqueda, sin depender del botón default
        self.search_text.returnPressed.connect(self._accept_search)

        # Buttons
        btn_layout = self._create_button_layout()

        # Layout
        self.main_layout.addWidget(self.search_text)
        self.main_layout.addLayout(btn_layout)

    def showEvent(self, event):
        super().showEvent(event)
        self.search_text.setFocus()
        self.search_text.selectAll()

    def _create_button_layout(self) -> QHBoxLayout:
        btn_layout = QHBoxLayout()

        self.accept_btn = self._create_action_button(
            "aceptar_btn", "images/split_dialog/aceptar_btn.png",
            self._accept_search
        )
        # Sin default/autoDefault: evita que Enter dispare doble
        # (returnPressed + click del botón default) o caiga en cancelar
        self.accept_btn.setDefault(False)
        self.accept_btn.setAutoDefault(False)

        self.cancel_btn = self._create_action_button(
            "cancelar_btn", "images/split_dialog/cancelar_btn.png",
            self.reject
        )
        self.cancel_btn.setAutoDefault(False)

        btn_layout.addWidget(self.cancel_btn)
        btn_layout.addWidget(self.accept_btn)
        return btn_layout

    def _create_action_button(self, obj_name: str, image_path: str, callback) -> QPushButton:
        btn = QPushButton()
        btn.setObjectName(obj_name)
        btn.setFixedSize(70, 70)
        bg_image(btn, image_path)
        btn.clicked.connect(callback)
        return btn

    def _accept_search(self):
        # No cierra el diálogo: cada Enter avanza a la siguiente coincidencia
        text = self.search_text.text().strip()
        if text:
            self.search_requested.emit(text)

class UpdateDialog(BaseDialog):
    def __init__(self, parent=None, message: str = "", show_cancel: bool = False):
        super().__init__(parent, tr("Buscar actualizaciones"), (320, 180))
        self._setup_update_ui(message, show_cancel)

    def _setup_update_ui(self, message: str, show_cancel: bool):
        self.message_label = QLabel(message)
        self.message_label.setWordWrap(True)
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setStyleSheet("color: white; font-weight: bold;")

        btn_layout = QHBoxLayout()

        self.accept_btn = self._create_action_button(
            "aceptar_btn", "images/split_dialog/aceptar_btn.png", self.accept
        )
        self.accept_btn.setAutoDefault(False)

        if show_cancel:
            self.cancel_btn = self._create_action_button(
                "cancelar_btn", "images/split_dialog/cancelar_btn.png", self.reject
            )
            self.cancel_btn.setAutoDefault(False)
            btn_layout.addWidget(self.cancel_btn)

        btn_layout.addWidget(self.accept_btn)

        self.main_layout.addWidget(self.message_label)
        self.main_layout.addLayout(btn_layout)

    def _create_action_button(self, obj_name: str, image_path: str, callback) -> QPushButton:
        btn = QPushButton()
        btn.setObjectName(obj_name)
        btn.setFixedSize(70, 70)
        bg_image(btn, image_path)
        btn.clicked.connect(callback)
        return btn


class QueueDialog(BaseDialog):
    def __init__(self, audio_player, parent=None):
        super().__init__(parent, tr("Canciones en Cola"), (400, 550))
        self._setup_queue_display(audio_player)

    def _setup_queue_display(self, audio_player):
        self.demucs = audio_player.demucs

        header = QLabel(tr('Artista - Canción'))
        header.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.setStyleSheet("color: #3AABEF; font-size: 24px; font-weight: bold;")

        # Lista (no texto) para poder actuar sobre un trabajo con clic derecho.
        self.queue_list = QListWidget()
        self.queue_list.setObjectName("queue_text")
        self.queue_list.setStyleSheet("""
            #queue_text {
                color: #b23c56;
                background-color: qlineargradient(
                    spread:pad, x1:0, y1:0, x2:1, y2:0,
                    stop:0 rgba(0,0,0,0.5), stop:1 rgba(0,0,0,0.1)
                );
                border: 0px;
                padding-top: 2px;
                font-size: 16px;
            }
            #queue_text::item:selected { background: rgba(126,84,175,120); color: white; }
        """)
        self.queue_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.queue_list.customContextMenuRequested.connect(self._show_item_menu)
        self._reload_items()

        self.main_layout.addWidget(header)
        self.main_layout.addWidget(self.queue_list)

    def _reload_items(self):
        self.queue_list.clear()
        for job in self.demucs.queue:
            item = QListWidgetItem(f"{job['artist']} - {job['song']}")
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.queue_list.addItem(item)

    def _show_item_menu(self, pos):
        row = self.queue_list.indexAt(pos).row()
        if row == -1:
            return
        menu = QMenu(self.queue_list)
        remove_action = menu.addAction(tr("Eliminar de la cola"))
        front_action = menu.addAction(tr("Mover al principio"))
        front_action.setEnabled(row > 0)
        action = menu.exec(self.queue_list.mapToGlobal(pos))
        # El trabajo pudo empezar mientras el menú estaba abierto (sale de la
        # cola con pop(0) y corre la fila): fuera de rango = ya no se toca.
        if action is None or row >= len(self.demucs.queue):
            return
        if action == remove_action:
            self.demucs.remove(row)
        elif action == front_action:
            self.demucs.move_to_front(row)
        self._reload_items()


# Columnas y rol de datos de la tabla de PlaybackQueueDialog, a nivel de
# módulo para que _QueueTable pueda usarlos sin acoplarse a esa clase (que
# se define más abajo en este archivo). PlaybackQueueDialog los expone
# también como atributos de clase (mismos valores) por compatibilidad.
_QUEUE_SONG_ROLE = Qt.ItemDataRole.UserRole
_QUEUE_COL_SONG, _QUEUE_COL_DURATION, _QUEUE_COL_TAGS = range(3)


class _QueueTable(QTableWidget):
    """Grid de la cola: Supr quita la fila seleccionada; arrastrar una fila
    la reordena.

    Reordenamiento 100% manual (mousePress/Move/Release), sin el Drag & Drop
    nativo de Qt (QDrag/dropEvent): QAbstractItemView, del lado donde arranca
    el arrastre, hace su propia limpieza posterior al soltar cuando la
    acción resuelta es Move — asume que dropMimeData() ya movió los datos y
    borra la fila de origen por su cuenta. Como _move_row ya reubica la fila
    a mano, esa limpieza automática de Qt caía sobre el índice viejo (ya
    movido) y terminaba borrando la fila. Desactivar el DnD nativo por
    completo es la única forma de que ese ciclo de limpieza no se dispare.
    """

    DRAG_THRESHOLD = 4  # px; evita que un clic con la mano temblando cuente como arrastre

    INDICATOR_COLOR = QColor("#B98CFF")

    def __init__(self, on_change, parent=None):
        super().__init__(0, 3, parent)
        self._on_change = on_change
        self.setDragDropMode(QAbstractItemView.DragDropMode.NoDragDrop)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._press_row = -1
        self._press_pos = None
        self._dragging = False
        self._indicator_y = None

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Delete and self.currentRow() != -1:
            self.removeRow(self.currentRow())
            self._on_change()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_row = self.rowAt(event.position().toPoint().y())
            self._press_pos = event.position().toPoint()
            self._dragging = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._press_row == -1 or not (event.buttons() & Qt.MouseButton.LeftButton):
            super().mouseMoveEvent(event)
            return
        pos = event.position().toPoint()
        if not self._dragging:
            if (pos - self._press_pos).manhattanLength() < self.DRAG_THRESHOLD:
                return
            self._dragging = True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        # No se delega a super(): el comportamiento por defecto arrastraría
        # la selección detrás del cursor en vez de mantener resaltada la
        # fila que se está moviendo.
        self._set_indicator_y(self._raw_drop_row(pos))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self.unsetCursor()
            self._set_indicator_y(None)
            src_row = self._press_row
            raw_target = self._raw_drop_row(event.position().toPoint())
            # raw_target es "insertar antes de esta fila" en la indexación
            # ACTUAL (previa a mover nada); si cae después del origen, hay
            # que restarle 1 porque quitar la fila de origen recorre todo
            # lo que está detrás un lugar.
            target_row = raw_target - 1 if raw_target > src_row else raw_target
            if 0 <= target_row < self.rowCount() and target_row != src_row:
                self._move_row(src_row, target_row)
                self._on_change()
            self._press_row = -1
            self._dragging = False
            return
        self._press_row = -1
        self._dragging = False
        super().mouseReleaseEvent(event)

    def _raw_drop_row(self, pos: QPoint) -> int:
        """Fila (0..rowCount, ambos inclusive) antes de la cual caería el
        drop en la posición actual del mouse, en la indexación sin mover
        nada todavía. rowCount() significa "después de la última fila"."""
        row = self.rowAt(pos.y())
        if row == -1:
            return self.rowCount()
        rect = self.visualRect(self.model().index(row, 0))
        return row + 1 if pos.y() > rect.center().y() else row

    def _set_indicator_y(self, raw_target: int | None):
        """Guarda la coordenada Y de la línea de destino (o None para
        ocultarla) y repinta solo si cambió, para no repintar en cada pixel
        de movimiento del mouse."""
        y = None
        if raw_target is not None:
            if raw_target >= self.rowCount():
                if self.rowCount() == 0:
                    y = 0
                else:
                    y = self.visualRect(self.model().index(self.rowCount() - 1, 0)).bottom()
            else:
                y = self.visualRect(self.model().index(raw_target, 0)).top()
        if y != self._indicator_y:
            self._indicator_y = y
            self.viewport().update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._indicator_y is None:
            return
        painter = QPainter(self.viewport())
        painter.setPen(QPen(self.INDICATOR_COLOR, 2))
        painter.drawLine(0, self._indicator_y, self.viewport().width(), self._indicator_y)
        painter.end()

    def _move_row(self, src: int, dst: int):
        # Columnas con QTableWidgetItem (Canción, Duración): take/setItem es
        # la forma soportada por Qt de transplantarlas, sin riesgo.
        row_items = {
            c: self.takeItem(src, c)
            for c in range(self.columnCount()) if c != _QUEUE_COL_TAGS
        }
        # La celda de Tags usa cellWidget (_TagsCell), no QTableWidgetItem:
        # NO se debe reutilizar ese widget "movido a mano". QAbstractItemView
        # guarda internamente su propio mapa índice→widget aparte del árbol
        # padre/hijo normal; con setParent(None) + removeRow() ese mapa
        # interno igual intenta destruir el widget mientras Python todavía
        # lo referencia para reinsertarlo — use-after-free, y de ahí el
        # segfault. Más simple y seguro: guardar solo el song dict y
        # reconstruir un _TagsCell nuevo en el destino (misma operación que
        # ya hace _reload_items() al abrir el diálogo).
        # OJO: el song hay que leerlo de row_items (ya sacado con takeItem
        # arriba), no con self.item(src, ...) — ese ítem ya no está en la
        # celda a esta altura y devolvería None (bug real: dejaba sin tags
        # cell a toda fila que pasara por un arrastre).
        song_item = row_items.get(_QUEUE_COL_SONG)
        song = song_item.data(_QUEUE_SONG_ROLE).song if song_item else None

        self.removeRow(src)
        self.insertRow(dst)
        for c, item in row_items.items():
            if item is not None:
                self.setItem(dst, c, item)
        if song is not None:
            self.setCellWidget(dst, _QUEUE_COL_TAGS, _TagsCell(song))
        self.selectRow(dst)


class _SongRef:
    """Envoltorio opaco para guardar el dict de la canción en un
    QTableWidgetItem: setData()/data() con Qt.UserRole hacen una copia de
    tipos "convertibles" para QVariant (dict, list, tuple...), así que la
    canción recuperada dejaba de ser el mismo objeto que self.playlist/
    self.play_queue y las comparaciones por identidad (`is`) del resto de la
    app fallaban en silencio. Un objeto sin conversión registrada no se
    copia: PyQt guarda el puntero al objeto Python tal cual."""
    __slots__ = ("song",)

    def __init__(self, song: dict):
        self.song = song


class _TagLineEdit(QLineEdit):
    """QLineEdit que avisa cuando pierde el foco (clic afuera / Tab) vía una
    señal propia, separada de Enter (returnPressed). editingFinished mezcla
    ambos casos en una sola señal y no alcanza para distinguir "confirmar"
    de "cancelar": un chip nuevo debe descartarse en el primer caso y
    agregarse en el segundo."""

    focus_lost = pyqtSignal()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        # El dropdown del QCompleter no cuenta como "clic afuera".
        if event.reason() != Qt.FocusReason.PopupFocusReason:
            self.focus_lost.emit()

    def keyPressEvent(self, event):
        super().keyPressEvent(event)
        # QLineEdit ignora Enter tras emitir returnPressed para que lo tome el
        # botón default del diálogo; acá Enter solo confirma la tag (si no,
        # disparaba "⇩" y abría el diálogo de guardar playlist).
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()


class _TagChip(QWidget):
    """Un tag individual dentro de la celda: doble clic lo edita sin tocar
    los demás (a diferencia de un solo QLineEdit por celda, que editaba el
    texto crudo completo de golpe). Vacío al confirmar = eliminarlo."""

    changed = pyqtSignal(str)
    removed = pyqtSignal()

    QSS = """
        QLabel#tag_label {
            background: rgba(126,84,175,60);
            border: 2px solid #B98CFF;
            border-radius: 6px;
            color: white;
            padding: 2px 8px;
        }
        QLineEdit#tag_edit {
            border: 2px solid #B98CFF;
            border-radius: 6px;
            background: rgba(0,0,0,0.4);
            color: white;
            padding: 1px 6px;
        }
    """

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.setStyleSheet(self.QSS)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # Fuente de verdad de "¿estoy editando?": no self.edit.isVisible(),
        # que depende de que toda la cadena de widgets padre (celda de
        # tabla incluida) ya esté "shown" — justo después de un rebuild()
        # eso no está garantizado todavía.
        self._editing = False

        self.label = QLabel(text)
        self.label.setObjectName("tag_label")
        self.edit = _TagLineEdit(text)
        self.edit.setObjectName("tag_edit")
        self.edit.setFixedWidth(90)
        self.edit.hide()
        self.edit.returnPressed.connect(self._commit)
        self.edit.focus_lost.connect(self._commit)

        layout.addWidget(self.label)
        layout.addWidget(self.edit)

    def mouseDoubleClickEvent(self, event):
        self.label.hide()
        self.edit.setText(self.label.text())
        self.edit.show()
        self.edit.setFocus()
        self.edit.selectAll()
        self._editing = True

    def _commit(self):
        if not self._editing:
            # Ya se confirmó: al esconderlo, focus_lost se dispara también
            # (perder el foco un widget oculto) y volvería a llamar esto.
            return
        self._editing = False
        text = self.edit.text().strip()
        self.edit.hide()
        self.label.show()
        if not text:
            self.removed.emit()
        elif text != self.label.text():
            self.label.setText(text)
            self.changed.emit(text)


class _AddTagChip(QWidget):
    """Chip "+ tag" al final de la fila: doble clic abre un campo vacío
    para agregar una tag nueva sin afectar las existentes. Enter o un clic
    afuera confirman lo escrito (vacío = no agrega nada). Al abrir, muestra un
    dropdown con las 4 pistas (las que reconoce _apply_tag_mutes en
    audio_player.py) para elegir con un clic; sin seleccionar nada, el
    usuario puede escribir lo que quiera, tag sugerida o no."""

    # Mismo vocabulario que _TAG_TRACK_ALIASES en audio_player.py — no se
    # importa de ahí para no crear un import circular (audio_player ya
    # importa este módulo).
    TRACK_SUGGESTIONS = [N_("Batería"), N_("Bajo"), N_("Voz"), N_("Otros")]

    added = pyqtSignal(str)

    QSS = """
        QLabel#tag_add_label {
            border: 2px dashed rgba(185,140,255,150);
            border-radius: 6px;
            color: rgba(255,255,255,150);
            padding: 2px 8px;
        }
        QLineEdit#tag_edit {
            border: 2px solid #B98CFF;
            border-radius: 6px;
            background: rgba(0,0,0,0.4);
            color: white;
            padding: 1px 6px;
        }
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(self.QSS)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._editing = False

        self.label = QLabel(tr("+ tag"))
        self.label.setObjectName("tag_add_label")
        self.edit = _TagLineEdit()
        self.edit.setObjectName("tag_edit")
        self.edit.setFixedWidth(90)
        self.edit.setPlaceholderText(tr("nueva tag"))
        self.edit.hide()
        self.edit.returnPressed.connect(self._commit)
        self.edit.focus_lost.connect(self._commit)

        completer = QCompleter([tr(t) for t in self.TRACK_SUGGESTIONS], self.edit)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        # activated (no highlighted): un clic en una opción agrega esa tag
        # de una, no solo la escribe y espera a que el usuario confirme.
        completer.activated.connect(self._pick_suggestion)
        self.edit.setCompleter(completer)
        self._completer = completer

        layout.addWidget(self.label)
        layout.addWidget(self.edit)

    def mouseDoubleClickEvent(self, event):
        self.label.hide()
        self.edit.clear()
        self.edit.show()
        self.edit.setFocus()
        self._editing = True
        self._completer.complete()  # dropdown con las 4 pistas, sin escribir nada

    def _pick_suggestion(self, text: str):
        self.edit.setText(text)
        self._commit()

    def _commit(self):
        if not self._editing:
            return
        self._editing = False
        text = self.edit.text().strip()
        self.edit.hide()
        self.label.show()
        if text:
            self.added.emit(text)


class _TagsCell(QWidget):
    """Fila de chips de una celda de Tags: cada uno se edita o elimina
    independiente de los demás, más un chip "+ tag" para agregar. Guarda
    los cambios directo en song['tags'] (misma coma-separada de siempre)."""

    def __init__(self, song: dict, parent=None):
        super().__init__(parent)
        self.song = song
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(4, 2, 4, 2)
        self._layout.setSpacing(4)
        self._rebuild()

    def _tags(self) -> list[str]:
        raw = self.song.get('tags', '')
        return [t.strip() for t in raw.split(',') if t.strip()]

    def _save(self, tags: list[str]):
        self.song['tags'] = ", ".join(tags)

    def _rebuild(self):
        while self._layout.count():
            child = self._layout.takeAt(0)
            widget = child.widget()
            if widget is not None:
                widget.deleteLater()

        for i, tag in enumerate(self._tags()):
            chip = _TagChip(tag, self)
            chip.changed.connect(lambda new, idx=i: self._on_chip_changed(idx, new))
            chip.removed.connect(lambda idx=i: self._on_chip_removed(idx))
            self._layout.addWidget(chip)

        add_chip = _AddTagChip(self)
        add_chip.added.connect(self._on_tag_added)
        self._layout.addWidget(add_chip)
        self._layout.addStretch()

    def _on_chip_changed(self, idx: int, new_text: str):
        tags = self._tags()
        if idx < len(tags):
            tags[idx] = new_text
            self._save(tags)
        self._rebuild()

    def _on_chip_removed(self, idx: int):
        tags = self._tags()
        if idx < len(tags):
            del tags[idx]
            self._save(tags)
        self._rebuild()

    def _on_tag_added(self, text: str):
        tags = self._tags()
        tags.append(text)
        self._save(tags)
        self._rebuild()


class PlaybackQueueDialog(BaseDialog):
    """Administración de la cola de reproducción ("Agregar a la cola" del
    menú contextual de la playlist): grid con Canción/Duración/Tags,
    reordenable arrastrando filas, quitar canciones sin afectar la playlist.
    Edita audio_player.play_queue (y los "tags" de cada canción) en vivo,
    no hay Aceptar/Cancelar."""

    # Mismos valores que usa _QueueTable._move_row (definidos a nivel de
    # módulo para que ambas clases compartan uno solo sin acoplarse entre sí).
    SONG_ROLE = _QUEUE_SONG_ROLE
    COL_SONG, COL_DURATION, COL_TAGS = _QUEUE_COL_SONG, _QUEUE_COL_DURATION, _QUEUE_COL_TAGS

    TABLE_QSS = """
        QTableWidget#queue_table {
            background: rgba(255,255,255,0.1);
            color: white;
            font-size: 13px;
            gridline-color: rgba(255,255,255,0.15);
            border: 0px;
        }
        QTableWidget#queue_table::item {
            padding: 4px;
            background: rgba(0,0,0,0.35);
        }
        QTableWidget#queue_table::item:selected {
            background: #7E54AF;
            color: white;
        }
        QHeaderView::section {
            background: #3AABEF;
            color: white;
            font-weight: bold;
            border: 0px;
            padding: 4px;
        }
    """

    def __init__(self, audio_player, parent=None):
        self.audio_player = audio_player
        super().__init__(parent, tr("Administración de cola"), (840, 525))
        self._setup_queue_ui()

    def _setup_queue_ui(self):
        hint = QLabel(
            tr("Arrastra una fila para reordenar. Supr o clic derecho para quitar "
               "de la cola. Doble clic en un tag lo edita (vacío al confirmar lo "
               "elimina), o en \"+ tag\" agregas uno nuevo: elige una pista del "
               "desplegable o escribe lo que quieras; Enter confirma, clic afuera "
               "cancela.")
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #cfcfe0; font-size: 12px;")

        toolbar = QHBoxLayout()
        toolbar.addStretch()
        export_btn = QPushButton("⇩")
        export_btn.setObjectName("queue_export_btn")
        export_btn.setFixedSize(28, 28)
        export_btn.setToolTip(
            tr("Crear una playlist (Music List) a partir de las canciones en la cola")
        )
        export_btn.setStyleSheet("""
            QPushButton#queue_export_btn {
                background: rgba(126,84,175,60);
                border: 2px solid #B98CFF;
                border-radius: 6px;
                color: white;
                font-size: 16px;
                font-weight: bold;
            }
            QPushButton#queue_export_btn:hover {
                background: rgba(126,84,175,120);
            }
        """)
        export_btn.clicked.connect(self.audio_player.export_queue_mlst)
        export_btn.setAutoDefault(False)  # Enter en la tabla no debe exportar
        toolbar.addWidget(export_btn)

        self.table = _QueueTable(on_change=self._sync_order)
        self.table.setObjectName("queue_table")
        self.table.setStyleSheet(self.TABLE_QSS)
        self.table.setHorizontalHeaderLabels([tr("Canción"), tr("Duración"), tr("Tags")])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(self.COL_SONG, header.ResizeMode.Stretch)
        header.setSectionResizeMode(self.COL_DURATION, header.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(self.COL_TAGS, header.ResizeMode.Stretch)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_item_menu)
        self._reload_items()

        close_btn = QPushButton()
        close_btn.setObjectName("cancelar_btn")
        close_btn.setFixedSize(70, 70)
        bg_image(close_btn, "images/split_dialog/cancelar_btn.png")
        close_btn.clicked.connect(self.accept)
        # Sin esto es el botón default del diálogo: Enter en el campo de una
        # tag nueva (o al editar una existente) también lo activaba y
        # cerraba todo el diálogo de golpe.
        close_btn.setAutoDefault(False)

        self.main_layout.addWidget(hint)
        self.main_layout.addLayout(toolbar)
        self.main_layout.addWidget(self.table)
        self.main_layout.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignCenter)

    def _reload_items(self):
        self.table.setRowCount(0)
        for song in self.audio_player.play_queue:
            row = self.table.rowCount()
            self.table.insertRow(row)

            song_item = QTableWidgetItem(f"{song['artist']} - {song['song']}")
            song_item.setFlags(song_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            song_item.setData(self.SONG_ROLE, _SongRef(song))
            self.table.setItem(row, self.COL_SONG, song_item)

            duration_item = QTableWidgetItem(str(song.get('duration', '') or ''))
            duration_item.setFlags(duration_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, self.COL_DURATION, duration_item)

            self.table.setCellWidget(row, self.COL_TAGS, _TagsCell(song))

    def _show_item_menu(self, pos):
        row = self.table.rowAt(pos.y())
        if row == -1:
            return
        menu = QMenu(self.table)
        remove_action = menu.addAction("Quitar de la cola")
        action = menu.exec(self.table.mapToGlobal(pos))
        if action == remove_action:
            self.table.removeRow(row)
            self._sync_order()

    def _sync_order(self):
        self.audio_player.play_queue[:] = [
            self.table.item(r, self.COL_SONG).data(self.SONG_ROLE).song
            for r in range(self.table.rowCount())
        ]
        # Quitar una fila acá también saca la canción de la cola: el punto
        # morado del renglón en la playlist principal tiene que apagarse.
        self.audio_player._refresh_queue_indicators()


def format_elapsed(seconds: float) -> str:
    """Duración legible. Las horas solo aparecen cuando las hay: un lote
    largo en CPU se mide en horas, una canción suelta en minutos."""
    hours, rest = divmod(int(round(seconds)), 3600)
    mins, secs = divmod(rest, 60)
    if hours:
        return f"{hours} h {mins} min {secs} s"
    return f"{mins} min {secs} s"


def guess_artist_song(file_path: str) -> tuple[str, str]:
    """Mejor intento de (artista, canción) a partir del nombre del archivo.

    El patrón es "Artista - Canción"; sin guion no hay artista que adivinar,
    así que el nombre completo se toma como canción. Siempre devuelve algo:
    el diálogo del lote lo usa para pre-llenar los campos que el usuario va
    a corregir a mano.
    """
    stem = os.path.splitext(os.path.basename(file_path))[0]
    parts = [string.capwords(p.strip()) for p in stem.split('-')]
    if len(parts) >= 2:
        return parts[0], parts[-1]
    return "", parts[0]


def parse_artist_song(file_path: str) -> tuple[str, str] | None:
    """(artista, canción) solo si el nombre cumple el patrón "Artista - Canción".

    None cuando falta el guion o alguno de los dos lados queda vacío
    ("Artista - .mp3"): el llamador decide si pedirlos a mano (lote) o no
    hacer nada (botón de extraer).
    """
    artist, song = guess_artist_song(file_path)
    return (artist, song) if artist and song else None


class SplitDialog(BaseDialog):
    process_started = pyqtSignal(str, str, str, bool)
    # Lote: lista de dicts {artist, song, file_path} ya resueltos + cronómetro.
    # Señal aparte de process_started para que el destino encole todo de una
    # vez en lugar de recibir N emisiones sueltas.
    batch_started = pyqtSignal(list, bool)
    dialog_closed = pyqtSignal()

    def __init__(self, parent=None):
        # 470 de alto: archivo y carpeta comparten fila; el resto es margen
        # para macOS, cuyos widgets nativos son más altos (el sobrante cae en
        # el stretch de arriba de OK/X, no entre las filas del formulario)
        super().__init__(parent, tr("Dividir Canción"), (360, 470))
        self._setup_split_ui()

    def _setup_split_ui(self):
        self.artist = QLineEdit()
        self.song = QLineEdit()
        self.song.setObjectName("SongText")
        self.file_path = QLineEdit()
        self.file_path.setPlaceholderText(tr("Presiona 'Enter'..."))

        file_btn = self._create_file_button()
        extract_btn = self._create_extract_button()
        btn_layout = self._create_action_buttons()

        # Layout
        # Archivo(s) y carpeta: las dos entradas, lado a lado
        entry_row = QHBoxLayout()
        entry_row.setSpacing(24)
        entry_row.addStretch()
        entry_row.addWidget(file_btn)
        entry_row.addWidget(self._create_folder_button())
        entry_row.addStretch()
        self.main_layout.addLayout(entry_row)
        self.main_layout.addSpacing(20)
        self.main_layout.addWidget(self.file_path)
        self.main_layout.addWidget(extract_btn, alignment=Qt.AlignmentFlag.AlignCenter)
        self.main_layout.addWidget(QLabel(tr("Artista*")))
        self.main_layout.addWidget(self.artist)
        self.main_layout.addWidget(QLabel(tr("Canción*")))
        self.main_layout.addWidget(self.song)
        self.main_layout.addWidget(self._create_timing_checkbox())
        # El alto es fijo: sin esto el sobrante se repartía entre las filas
        # del formulario (Autollenado quedaba lejos de "Artista*")
        self.main_layout.addStretch()

        self.main_layout.addLayout(btn_layout)

        self._setup_validation()

    def _create_timing_checkbox(self) -> QCheckBox:
        """Checkbox para medir cuánto tarda la separación (benchmark de hardware)."""
        self.timing_chk = QCheckBox(tr("Cronometrar proceso"))
        self.timing_chk.setChecked(False)
        self.timing_chk.setToolTip(
            tr("Al terminar la separación muestra el tiempo total que tomó el proceso")
        )
        self.timing_chk.setStyleSheet(checkbox_css())
        return self.timing_chk

    def _create_folder_button(self) -> QPushButton:
        """La otra entrada al lote es el botón de archivo (ver _select_file)."""
        btn = QPushButton()
        btn.setObjectName("file_btn")
        btn.setFixedSize(120, 80)
        bg_image(btn, "images/split_dialog/folder.png")
        btn.setToolTip(tr("Agrega a la cola el audio de una carpeta y sus subcarpetas"))
        btn.clicked.connect(self._select_batch_folder)
        return btn

    def _select_batch_folder(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Seleccionar carpeta con audio"))
        if not folder:
            return
        # Recursivo: las bibliotecas suelen venir en carpetas por álbum.
        paths = sorted(
            (str(f) for f in Path(folder).rglob("*")
             if f.is_file() and f.suffix.lower().lstrip(".") in AUDIO_INPUT_EXTS),
            key=str.lower,
        )
        if not paths:
            styled_message_box(
                self, tr("Sin archivos"),
                tr("La carpeta no contiene archivos de audio compatibles."),
                QMessageBox.Icon.Warning,
            )
            return
        self._start_batch(paths)

    def _start_batch(self, paths: list[str]):
        reply = styled_message_box(
            self,
            tr("Separación por lote"),
            tr("Se agregarán {n} canciones a la cola.\n\n"
               "Dependiendo de su hardware, el proceso puede demorar varias horas. "
               "¿Continuar?").format(n=len(paths)),
            QMessageBox.Icon.Question,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        jobs = self._resolve_batch_names(paths)
        if not jobs or not self._confirm_duplicates(jobs):
            return

        self.batch_started.emit(jobs, self.timing_chk.isChecked())
        self.hide()
        self.dialog_closed.emit()

    def _confirm_duplicates(self, jobs: list[dict]) -> bool:
        """Avisa si dos trabajos del lote resuelven al mismo artista/canción.

        Ambos escribirían la misma carpeta de music_library y el segundo
        pisaría al primero sin decir nada. Pasa fácil al tomar una carpeta
        entera: el mismo tema en dos álbumes.
        """
        seen, dupes = set(), []
        for job in jobs:
            key = (job["artist"].casefold(), job["song"].casefold())
            if key in seen:
                dupes.append(f"{job['artist']} - {job['song']}")
            else:
                seen.add(key)
        if not dupes:
            return True

        listed = "\n".join(f"• {d}" for d in dupes[:10])
        if len(dupes) > 10:
            listed += "\n" + tr("… y {n} más").format(n=len(dupes) - 10)
        reply = styled_message_box(
            self,
            tr("Nombres repetidos"),
            tr("Estas canciones se repiten dentro del lote y la última "
               "sobrescribirá a la anterior:\n\n{listed}\n\n¿Continuar de todos modos?"
               ).format(listed=listed),
            QMessageBox.Icon.Warning,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        return reply == QMessageBox.StandardButton.Yes

    def _resolve_batch_names(self, paths: list[str]) -> list[dict]:
        """Artista/canción de cada archivo, preguntando por los que no calzan.

        Toda la validación ocurre aquí, ANTES de encolar nada: un diálogo en
        medio de la separación dejaría la cola parada esperando al usuario.
        Devuelve [] si se cancela el lote completo.
        """
        pending = [p for p in paths if parse_artist_song(p) is None]
        jobs = []
        asked = 0

        for path in paths:
            names = parse_artist_song(path)
            if names is None:
                asked += 1
                dialog = BatchNameDialog(
                    self.parent_window or self, path, asked, len(pending)
                )
                bg_image(dialog, 'images/split_dialog/split.png')
                result = dialog.exec()
                if result == BatchNameDialog.SKIP:
                    continue
                if result != QDialog.DialogCode.Accepted:
                    return []          # cancelar aquí descarta el lote entero
                names = dialog.get_values()
            jobs.append({"artist": names[0], "song": names[1], "file_path": path})

        return jobs

    def _create_file_button(self) -> QPushButton:
        btn = QPushButton()
        btn.setObjectName("file_btn")
        btn.setFixedSize(80, 80)
        btn.setToolTip(tr("Un archivo llena el formulario; varios arrancan el lote"))
        bg_image(btn, "images/split_dialog/file.png")
        btn.clicked.connect(self._select_file)
        return btn

    def _create_extract_button(self) -> QPushButton:
        btn = QPushButton(tr("Autollenado"))
        btn.setFixedSize(120, 34)
        btn.setObjectName("playlistToolBtn")
        btn.clicked.connect(self._extract_name_from_file)
        return btn

    def _create_action_buttons(self) -> QHBoxLayout:
        layout = QHBoxLayout()

        self.accept_btn = self._create_accept_button()
        cancel_btn = self._create_cancel_button()

        layout.addWidget(cancel_btn)
        layout.addWidget(self.accept_btn)
        return layout

    def _create_accept_button(self) -> QPushButton:
        btn = QPushButton()
        btn.setObjectName("aceptar_btn")
        btn.setFixedSize(70, 70)

        enabled_path = QDir.toNativeSeparators(
            resource_path('images/split_dialog/aceptar_btn.png')
        ).replace('\\', '/')
        disabled_path = QDir.toNativeSeparators(
            resource_path('images/split_dialog/aceptar_btn_disabled.png')
        ).replace('\\', '/')

        btn.setStyleSheet(f"""
            QPushButton#aceptar_btn{{
                image: url({enabled_path});
            }}
            QPushButton#aceptar_btn:disabled{{
                image: url({disabled_path});
            }}
        """)

        btn.clicked.connect(self._validate_and_start)
        return btn

    def _create_cancel_button(self) -> QPushButton:
        btn = QPushButton()
        btn.setObjectName("cancelar_btn")
        btn.setFixedSize(70, 70)
        bg_image(btn, "images/split_dialog/cancelar_btn.png")
        btn.clicked.connect(self.reject)
        return btn

    def _setup_validation(self):
        for field in [self.artist, self.song, self.file_path]:
            field.textChanged.connect(self._update_accept_button_state)
        self._update_accept_button_state()

    def _select_file(self):
        """Un archivo llena el formulario; varios arrancan el lote.

        Un botón aparte para "varios archivos" era redundante: en el diálogo
        de selección múltiple siempre se puede elegir uno solo.
        """
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("Seleccionar archivos de audio"), "",
            AUDIO_INPUT_FILTER.replace("Todos los archivos", tr("Todos los archivos"))
        )
        if not paths:
            return

        # dict.fromkeys: quita repetidos conservando el orden de selección
        paths = list(dict.fromkeys(paths))
        if len(paths) == 1:
            self.file_path.setText(paths[0])
            return
        self._start_batch(paths)

    def _update_accept_button_state(self):
        required_fields = [
            self.artist.text().strip(),
            self.song.text().strip(),
            self.file_path.text().strip()
        ]
        self.accept_btn.setEnabled(all(required_fields))

    def _validate_and_start(self):
        if not Path(self.file_path.text()).exists():
            styled_message_box(
                self, tr("Error"), tr("Archivo inválido"),
                QMessageBox.Icon.Critical
            )
            return

        reply = styled_message_box(
            self,
            tr("Advertencia"),
            tr("Dependiendo de su hardware, el proceso puede demorar varios minutos. ¿Continuar?"),
            QMessageBox.Icon.Question,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )

        if reply == QMessageBox.StandardButton.Yes:
            self._start_process()

    def _start_process(self):
        self.process_started.emit(
            self.artist.text().strip(),
            self.song.text().strip(),
            self.file_path.text(),
            self.timing_chk.isChecked()
        )
        self.hide()
        self.dialog_closed.emit()

    def _extract_name_from_file(self):
        file_path = self.file_path.text()
        if not file_path:
            return

        names = parse_artist_song(file_path)
        if names is None:
            return

        self.artist.setText(names[0])
        self.song.setText(names[1])


class BatchNameDialog(BaseDialog):
    """Pide artista y canción de un archivo del lote que no cumple el patrón.

    Sale antes de encolar nada (ver SplitDialog._resolve_batch_names):
    "Omitir" deja ese archivo fuera del lote y "Cancelar" descarta el lote
    completo.
    """

    # QDialog reserva 0 y 1 para rechazar/aceptar; 2 = omitir este archivo
    SKIP = 2

    def __init__(self, parent=None, file_path: str = "", index: int = 1, total: int = 1):
        super().__init__(parent, tr("Nombrar archivo"), (380, 360))
        self._setup_name_ui(file_path, index, total)

    def _setup_name_ui(self, file_path: str, index: int, total: int):
        counter = QLabel(tr('Archivo {index} de {total} sin "-" en el nombre').format(index=index, total=total))
        counter.setStyleSheet("color: #9a9aad; font-size: 11px;")

        name_label = QLabel(os.path.basename(file_path))
        name_label.setWordWrap(True)
        name_label.setStyleSheet("color: #3AABEF; font-size: 13px;")

        guess_artist, guess_song = guess_artist_song(file_path)
        self.artist = QLineEdit(guess_artist)
        self.song = QLineEdit(guess_song)
        self.song.setObjectName("SongText")

        self.main_layout.addWidget(counter)
        self.main_layout.addWidget(name_label)
        self.main_layout.addWidget(QLabel(tr("Artista*")))
        self.main_layout.addWidget(self.artist)
        self.main_layout.addWidget(QLabel(tr("Canción*")))
        self.main_layout.addWidget(self.song)
        self.main_layout.addStretch()
        self.main_layout.addLayout(self._create_action_buttons())

        self._setup_validation()
        self.artist.setFocus()

    def _create_action_buttons(self) -> QHBoxLayout:
        layout = QHBoxLayout()

        cancel_btn = QPushButton()
        cancel_btn.setObjectName("cancelar_btn")
        cancel_btn.setFixedSize(70, 70)
        cancel_btn.setToolTip(tr("Cancelar el lote completo"))
        bg_image(cancel_btn, "images/split_dialog/cancelar_btn.png")
        cancel_btn.clicked.connect(self.reject)

        skip_btn = QPushButton(tr("Omitir"))
        skip_btn.setObjectName("playlistToolBtn")
        skip_btn.setFixedSize(110, 34)
        skip_btn.setToolTip(tr("No separar este archivo y seguir con el resto del lote"))
        skip_btn.clicked.connect(lambda: self.done(self.SKIP))

        self.accept_btn = QPushButton()
        self.accept_btn.setObjectName("aceptar_btn")
        self.accept_btn.setFixedSize(70, 70)

        enabled_path = QDir.toNativeSeparators(
            resource_path('images/split_dialog/aceptar_btn.png')
        ).replace('\\', '/')
        disabled_path = QDir.toNativeSeparators(
            resource_path('images/split_dialog/aceptar_btn_disabled.png')
        ).replace('\\', '/')
        self.accept_btn.setStyleSheet(f"""
            QPushButton#aceptar_btn{{
                image: url({enabled_path});
            }}
            QPushButton#aceptar_btn:disabled{{
                image: url({disabled_path});
            }}
        """)
        self.accept_btn.clicked.connect(self.accept)

        layout.addWidget(cancel_btn)
        layout.addStretch()
        layout.addWidget(skip_btn, alignment=Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch()
        layout.addWidget(self.accept_btn)
        return layout

    def _setup_validation(self):
        for field in (self.artist, self.song):
            field.textChanged.connect(self._update_accept_button_state)
        self._update_accept_button_state()

    def _update_accept_button_state(self):
        self.accept_btn.setEnabled(
            bool(self.artist.text().strip() and self.song.text().strip())
        )

    def get_values(self) -> tuple[str, str]:
        return self.artist.text().strip(), self.song.text().strip()

class BatchTimingDialog(BaseDialog):
    """Resumen del cronómetro de un lote: tiempo por canción y total.

    Un único diálogo al final, en vez del modal por canción que sale en una
    separación suelta: con 30 archivos serían 30 clics en medio de la noche.
    Los que fallaron aparecen igual (marcados) pero no suman al total.
    """

    def __init__(self, parent=None, rows: list[dict] | None = None):
        super().__init__(parent, tr("Tiempo de separación"), (460, 520))
        self._setup_summary(rows or [])

    def _setup_summary(self, rows: list[dict]):
        view = QTextEdit()
        view.setReadOnly(True)
        view.setObjectName("queue_text")
        view.setHtml(self._build_html(rows))
        view.setStyleSheet("""
            #queue_text {
                color: #cfcfe0;
                background-color: qlineargradient(
                    spread:pad, x1:0, y1:0, x2:1, y2:0,
                    stop:0 rgba(0,0,0,0.5), stop:1 rgba(0,0,0,0.1)
                );
                border: 0px;
                padding-top: 2px;
                font-size: 14px;
            }
        """)
        self.main_layout.addWidget(view)

    def _build_html(self, rows: list[dict]) -> str:
        done = [r for r in rows if not r.get('failed')]
        failed = len(rows) - len(done)
        total = sum(r['elapsed'] for r in done)
        # El dispositivo puede variar entre canciones: en macOS un track
        # puede caer al fallback de CPU y el siguiente volver a MPS.
        devices = sorted({r['device'] for r in done if r.get('device')})

        body = []
        for row in rows:
            name = html.escape(f"{row['artist']} - {row['song']}")
            if row.get('failed'):
                value = f"<span style='color:#ff6b6b;'>{tr('Error')}</span>"
            else:
                value = html.escape(format_elapsed(row['elapsed']))
            body.append(
                f"<tr><td>{name}</td>"
                f"<td align='right' style='color:#F88FFF;'>&nbsp;&nbsp;{value}</td></tr>"
            )

        footer = [f"<b>{tr('Total')}: {html.escape(format_elapsed(total))}</b>"]
        if len(done) > 1:
            footer.append(f"{tr('Promedio por canción')}: "
                          f"{html.escape(format_elapsed(total / len(done)))}")
        if devices:
            footer.append(f"{tr('Procesado con')}: {html.escape(', '.join(devices))}")
        if failed:
            footer.append(
                "<span style='color:#ff6b6b;'>"
                + tr("{n} con error (no suman al total)").format(n=failed) + "</span>")

        return (
            "<h2 style='color:#3AABEF;'><center>"
            + (tr("Lote de {n} canción") if len(rows) == 1
               else tr("Lote de {n} canciones")).format(n=len(rows))
            + "</center></h2>"
            f"<table width='100%' cellspacing='4'>{''.join(body)}</table>"
            f"<hr><center>{'<br>'.join(footer)}</center>"
        )


class CorrectSongDialog(BaseDialog):
    def __init__(self, parent=None, artist: str = "", song: str = ""):
        super().__init__(parent, tr("Corregir Artista/Canción"), (360, 260))
        self._setup_correct_ui(artist, song)

    def _setup_correct_ui(self, artist: str, song: str):
        self.artist = QLineEdit(artist)
        self.song = QLineEdit(song)
        self.song.setObjectName("SongText")

        btn_layout = self._create_action_buttons()

        self.main_layout.addWidget(QLabel(tr("Artista*")))
        self.main_layout.addWidget(self.artist)
        self.main_layout.addWidget(QLabel(tr("Canción*")))
        self.main_layout.addWidget(self.song)
        self.main_layout.addStretch()
        self.main_layout.addLayout(btn_layout)

        self._setup_validation()

    def _create_action_buttons(self) -> QHBoxLayout:
        layout = QHBoxLayout()

        self.accept_btn = self._create_accept_button()
        cancel_btn = self._create_cancel_button()

        layout.addWidget(cancel_btn)
        layout.addWidget(self.accept_btn)
        return layout

    def _create_accept_button(self) -> QPushButton:
        btn = QPushButton()
        btn.setObjectName("aceptar_btn")
        btn.setFixedSize(70, 70)

        enabled_path = QDir.toNativeSeparators(
            resource_path('images/split_dialog/aceptar_btn.png')
        ).replace('\\', '/')
        disabled_path = QDir.toNativeSeparators(
            resource_path('images/split_dialog/aceptar_btn_disabled.png')
        ).replace('\\', '/')

        btn.setStyleSheet(f"""
            QPushButton#aceptar_btn{{
                image: url({enabled_path});
            }}
            QPushButton#aceptar_btn:disabled{{
                image: url({disabled_path});
            }}
        """)

        btn.clicked.connect(self.accept)
        return btn

    def _create_cancel_button(self) -> QPushButton:
        btn = QPushButton()
        btn.setObjectName("cancelar_btn")
        btn.setFixedSize(70, 70)
        bg_image(btn, "images/split_dialog/cancelar_btn.png")
        btn.clicked.connect(self.reject)
        return btn

    def _setup_validation(self):
        for field in (self.artist, self.song):
            field.textChanged.connect(self._update_accept_button_state)
        self._update_accept_button_state()

    def _update_accept_button_state(self):
        self.accept_btn.setEnabled(
            bool(self.artist.text().strip() and self.song.text().strip())
        )

    def get_values(self) -> tuple[str, str]:
        return self.artist.text().strip(), self.song.text().strip()


class SongInfoDialog(BaseDialog):
    """Información de la canción y del archivo de origen que se separó.

    Artista y canción son las claves del propio data.json (las mismas con las
    que se arma la carpeta); el resto sale de su bloque "metadata", que escribe
    DemucsWorker al separar. Las canciones separadas antes de que ese bloque
    existiera no lo tienen: se muestran como "Desconocido".
    """

    UNKNOWN = N_("Desconocido")
    FIELDS = (
        (N_("Álbum"), "album"),
        (N_("Año"), "anio"),
        (N_("Género"), "genero"),
        (N_("Formato"), "formato"),
        ("Kbps", "kbps"),
    )

    def __init__(self, parent=None, artist: str = "", song: str = "",
                 metadata: dict | None = None):
        self._artist = artist
        self._song = song
        self._metadata = metadata or {}
        super().__init__(parent, tr("Información"), (400, 390))
        self._setup_info_ui()

    def _setup_info_ui(self):
        # QLabel y no QTextEdit: son 6 campos fijos que siempre caben, y el
        # QTextEdit dibujaba una barra de desplazamiento inútil al lado.
        info = QLabel(self._build_html())
        info.setTextFormat(Qt.TextFormat.RichText)
        info.setWordWrap(True)
        info.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info.setStyleSheet("""
            QLabel {
                color: #cfcfe0;
                background-color: rgba(0, 0, 0, 0.55);
                border: 0px;
                padding: 8px;
                font-size: 14px;
            }
        """)

        close_btn = QPushButton()
        close_btn.setObjectName("cancelar_btn")
        close_btn.setFixedSize(70, 70)
        bg_image(close_btn, "images/split_dialog/cancelar_btn.png")
        close_btn.clicked.connect(self.accept)

        self.main_layout.addWidget(info)
        self.main_layout.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignCenter)

    def _build_html(self) -> str:
        # Ambas celdas llevan el mismo padding vertical: con padding solo en la
        # etiqueta, su línea base quedaba unos píxeles más abajo que el valor.
        cell = "padding:4px 0;"
        pairs = [
            (tr("Artista"), self._escape(self._artist)),
            (tr("Canción"), self._escape(self._song)),
            *((tr(label), self._value(key)) for label, key in self.FIELDS),
        ]
        rows = "".join(
            f'<tr><td style="color:#F88FFF;{cell}padding-right:12px;">{label}</td>'
            f'<td style="{cell}">{value}</td></tr>'
            for label, value in pairs
        )
        return f'<table cellspacing="0" cellpadding="0">{rows}</table>'

    def _value(self, key: str) -> str:
        return self._escape(self._metadata.get(key, ""))

    def _escape(self, value) -> str:
        """Valor escapado, o "Desconocido" si viene vacío: los tags del archivo
        son texto libre ('AT&T', '<sic>') y el QLabel los renderiza como HTML."""
        text = str(value).strip()
        return html.escape(text) if text else tr(self.UNKNOWN)


# yt-dlp deshabilitado: descargas inconsistentes
# class DownloadDialog(BaseDialog):
#     download_requested = pyqtSignal(str)

#     def __init__(self, parent=None):
#         super().__init__(parent, tr("Descargar MP3 de YouTube"), (400, 200))
#         self._setup_validation()

#     def _setup_ui(self):
#         super()._setup_ui()

#         # Ahora agregar nuestros widgets
#         label = QLabel(tr("Youtube URL:"))
#         label.setAlignment(Qt.AlignmentFlag.AlignCenter)
#         label.setStyleSheet("color: #3AABEF; font-size: 14px; font-weight: bold;")

#         self.url_edit = QLineEdit()
#         self.url_edit.setPlaceholderText("https://www.youtube.com/watch?v=...")
#         self.url_edit.setStyleSheet("""
#             QLineEdit {
#                 background: rgba(0,0,0,0.5);
#                 color: white;
#                 border: 1px solid #404040;
#                 border-radius: 5px;
#                 padding: 5px;
#                 font-size: 12px;
#             }
#         """)

#         self.buttons = StyledButtons(self)
#         self.buttons.yes_btn.clicked.connect(self._accept)
#         self.buttons.no_btn.clicked.connect(self.reject)

#         self.main_layout.addWidget(label)
#         self.main_layout.addWidget(self.url_edit)
#         self.main_layout.addWidget(self.buttons, alignment=Qt.AlignmentFlag.AlignCenter)

#     def _setup_validation(self):
#         self.url_edit.textChanged.connect(self._validate_url)
#         self._validate_url()  # estado inicial

#     def _validate_url(self):
#         url = self.url_edit.text().strip()
#         valid = (url.startswith('https://www.youtube.com') or
#                  url.startswith('https://youtu.be'))
#         self.buttons.setEnabled(valid)

#     def _accept(self):
#         url = self.url_edit.text().strip()
#         self.download_requested.emit(url)
#         self.accept()


def qr_pixmap(payload: str, size: int = 220) -> QPixmap | None:
    """QR del payload de emparejamiento; None si `qrcode` no está instalado.

    El import es perezoso a propósito: sin la librería el modo remoto sigue
    funcionando con los datos manuales que muestra el diálogo.
    """
    try:
        import qrcode
    except ImportError:
        return None
    try:
        img = qrcode.make(payload).convert("RGB")
    except Exception as e:
        logger.warning("No se pudo generar el QR: %s", e)
        return None
    data = img.tobytes("raw", "RGB")
    qimg = QImage(data, img.width, img.height, img.width * 3,
                  QImage.Format.Format_RGB888)
    return QPixmap.fromImage(qimg).scaled(
        size, size,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.FastTransformation,
    )


class RemotePairDialog(BaseDialog):
    """Datos para emparejar PlayIt Mobile: QR + host/puerto/token manuales."""

    regenerate_requested = pyqtSignal()

    AVISO = N_(
        "Sólo funciona con el teléfono en la misma red Wi-Fi.\n"
        "Si Windows pregunta por el firewall (puede preguntar dos veces, por "
        "TCP y por UDP), hay que permitir el acceso en redes privadas.\n"
        "El código se conserva entre reinicios para que el teléfono reconecte "
        "solo; viaja sin cifrar por la red local, así que en una red pública "
        "conviene generar uno nuevo al terminar."
    )

    def __init__(self, parent=None, ip: str = "", port: int = 0, token: str = "",
                 name: str = ""):
        # Alto ≤ 600: split.png mide 960x600 y el fondo se repetiría al pasarse
        super().__init__(parent, tr("Modo remoto"), (420, 600))
        # IP del teléfono que se emparejó, "" si el diálogo se cerró a mano
        self.paired_with = ""
        self._setup_pair_ui()
        self.set_pairing(ip, port, token, name)

    def on_paired(self, client_ip: str):
        """Un teléfono terminó de emparejarse: el QR ya no hace falta.

        Corre en el hilo GUI (la señal viene del hilo HTTP por conexión
        encolada). Cerrar dos veces es inofensivo, pero el primero es el que
        cuenta: `accept()` sobre un diálogo ya cerrado no hace nada.
        """
        self.paired_with = client_ip
        self.accept()

    def _setup_pair_ui(self):
        self.qr_label = QLabel()
        self.qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_label.setMinimumHeight(220)
        self.qr_label.setStyleSheet("color: white;")

        self.address_label = self._data_label()
        self.token_label = self._data_label()
        self.token_label.setStyleSheet(
            self.token_label.styleSheet() + " font-family: monospace;"
        )

        aviso = QLabel(tr(self.AVISO))
        aviso.setWordWrap(True)
        aviso.setAlignment(Qt.AlignmentFlag.AlignCenter)
        aviso.setStyleSheet("color: #F88FFF; font-size: 11px;")

        self.regen_btn = QPushButton(tr("Generar nuevo código"))
        self.regen_btn.setObjectName("playlistToolBtn")
        self.regen_btn.setAutoDefault(False)
        self.regen_btn.setToolTip(
            tr("Reinicia el servidor con otro código: desempareja cualquier "
               "teléfono ya conectado")
        )
        self.regen_btn.clicked.connect(self.regenerate_requested)

        close_btn = QPushButton()
        close_btn.setObjectName("aceptar_btn")
        close_btn.setFixedSize(70, 70)
        close_btn.setAutoDefault(False)
        bg_image(close_btn, "images/split_dialog/aceptar_btn.png")
        close_btn.clicked.connect(self.accept)

        self.main_layout.addWidget(self.qr_label)
        self.main_layout.addWidget(self._caption(tr("Dirección")))
        self.main_layout.addWidget(self.address_label)
        self.main_layout.addWidget(self._caption(tr("Código")))
        self.main_layout.addWidget(self.token_label)
        self.main_layout.addWidget(aviso)
        self.main_layout.addStretch()
        self.main_layout.addWidget(self.regen_btn,
                                   alignment=Qt.AlignmentFlag.AlignCenter)
        self.main_layout.addWidget(close_btn,
                                   alignment=Qt.AlignmentFlag.AlignCenter)

    def _caption(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setStyleSheet("color: #e0e0e0; font-size: 11px;")
        return label

    def _data_label(self) -> QLabel:
        label = QLabel()
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # Seleccionable para copiar y teclear en el móvil sin equivocarse
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        label.setStyleSheet("color: white; font-weight: bold; font-size: 14px;")
        return label

    def set_pairing(self, ip: str, port: int, token: str, name: str = ""):
        """Refresca lo mostrado (también tras 'Generar nuevo código')."""
        from remote_server import format_token, pairing_payload

        self.address_label.setText(f"{ip}:{port}")
        self.token_label.setText(format_token(token))
        pixmap = qr_pixmap(pairing_payload(ip, port, token, name))
        if pixmap is None:
            self.qr_label.setText(
                tr("QR no disponible (falta el módulo qrcode).\n"
                   "Emparejá escribiendo la dirección y el código.")
            )
            self.qr_label.setWordWrap(True)
        else:
            self.qr_label.setPixmap(pixmap)


def input_route_label(chans: tuple[int, ...], stereo: bool) -> str:
    """Texto del combo de canales de la entrada externa (canales 0-based → 1-based)."""
    if len(chans) == 1:
        return tr("Entrada {n} (mono)").format(n=chans[0] + 1)
    a, b = chans[0] + 1, chans[1] + 1
    if stereo:
        return tr("Entradas {a}+{b} (estéreo)").format(a=a, b=b)
    return tr("Entradas {a}+{b} (mono, suma)").format(a=a, b=b)


class ExternalInputDialog(BaseDialog):
    """Configura la entrada externa (mic / guitarra) que suena encima de la canción.

    No guarda estado propio: lee y escribe a través del reproductor
    (`input_cfg`, `apply_input_config`, `set_input_enabled`), que es la fuente de
    verdad, igual que con el mute. Los cambios se aplican en vivo."""

    METER_FLOOR_DB = -60.0
    CLIP_LEVEL = 0.99     # pico de entrada a partir del cual la interfaz satura
    CLIP_HOLD_TICKS = 20  # ~1 s en rojo tras un clip
    HINT = N_(
        "Usa audífonos: con bocinas, un micrófono se acopla.\n"
        "Si tu interfaz tiene perilla Mixer o Direct Monitor, llévala hacia la "
        "computadora (USB / Playback / VSL) para oír solo esta mezcla."
    )
    SYSTEM_HINT = N_("«Entrada del sistema» sigue la que elijas en la configuración de "
                     "sonido. Si conectas otra interfaz, pulsa «Actualizar lista».")

    def __init__(self, player):
        super().__init__(player, tr("Entrada externa"), (440, 600))
        self.player = player
        self._clip_hold: list[int] = []
        self._setup_input_ui()
        self._fill_devices()
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._tick()

    # ── UI ───────────────────────────────────────────────────────────────
    def _setup_input_ui(self):
        cfg = self.player.input_cfg
        self.device_combo = QComboBox()
        self.device_combo.currentIndexChanged.connect(self._on_device_changed)
        self.refresh_btn = QPushButton(tr("Actualizar lista"))
        self.refresh_btn.setObjectName("playlistToolBtn")
        self.refresh_btn.setAutoDefault(False)
        self.refresh_btn.clicked.connect(self._refresh)
        dev_row = QHBoxLayout()
        dev_row.addWidget(self.device_combo, 1)
        dev_row.addWidget(self.refresh_btn)

        self.channel_combo = QComboBox()
        self.channel_combo.currentIndexChanged.connect(self._on_channels_changed)

        self.gain_slider = QSlider(Qt.Orientation.Horizontal)
        self.gain_slider.setRange(0, 200)
        self.gain_slider.setValue(round(cfg["gain"] * 100))
        self.gain_label = QLabel()
        self.gain_label.setStyleSheet("color: white;")
        self.gain_slider.valueChanged.connect(self._on_gain_changed)
        gain_row = QHBoxLayout()
        gain_row.addWidget(self.gain_slider, 1)
        gain_row.addWidget(self.gain_label)
        self._update_gain_label()

        self.block_combo = QComboBox()
        for b in BLOCKSIZE_CHOICES:
            self.block_combo.addItem(tr("{n} muestras").format(n=b), b)
        self.block_combo.setCurrentIndex(max(0, self.block_combo.findData(cfg["blocksize"])))
        self.block_combo.setToolTip(tr("Más chico = menos retraso. Si oyes clics, súbelo."))
        self.block_combo.currentIndexChanged.connect(
            lambda _: self.player.apply_input_config(blocksize=self.block_combo.currentData()))

        self.meter_grid = QGridLayout()
        self.meter_grid.setHorizontalSpacing(6)
        self.meters: list[QProgressBar] = []

        self.latency_label = QLabel()
        self.latency_label.setStyleSheet("color: #e0e0e0; font-size: 11px;")
        self.latency_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.listen_chk = QCheckBox(tr("Escuchar entrada (Alt+5)"))
        self.listen_chk.setStyleSheet(checkbox_css("color: white; font-weight: bold;"))
        self.listen_chk.clicked.connect(self.player.set_input_enabled)

        hint = QLabel(tr(self.HINT) + ("\n\n" + tr(self.SYSTEM_HINT)
                                       if system_input_only() else ""))
        hint.setWordWrap(True)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet("color: #F88FFF; font-size: 11px;")

        close_btn = QPushButton()
        close_btn.setObjectName("aceptar_btn")
        close_btn.setFixedSize(70, 70)
        close_btn.setAutoDefault(False)
        bg_image(close_btn, "images/split_dialog/aceptar_btn.png")
        close_btn.clicked.connect(self.accept)

        lay = self.main_layout
        lay.addWidget(self._caption(tr("Dispositivo")))
        lay.addLayout(dev_row)
        lay.addWidget(self._caption(tr("Canales")))
        lay.addWidget(self.channel_combo)
        lay.addWidget(self._caption(tr("Nivel de entrada (rojo = satura: baja la ganancia en la interfaz)")))
        lay.addLayout(self.meter_grid)
        lay.addWidget(self._caption(tr("Volumen en PlayIt")))
        lay.addLayout(gain_row)
        lay.addWidget(self._caption(tr("Tamaño de bloque")))
        lay.addWidget(self.block_combo)
        lay.addWidget(self.latency_label)
        lay.addWidget(self.listen_chk, alignment=Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(hint)
        lay.addStretch()
        lay.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignCenter)

    @staticmethod
    def _caption(text: str) -> QLabel:
        label = QLabel(text)
        label.setStyleSheet("color: #e0e0e0; font-size: 11px;")
        return label

    def _build_meters(self, n: int):
        if len(self.meters) == n:
            return
        for m in self.meters:
            m.deleteLater()
        self.meters = []
        for i in range(n):
            bar = QProgressBar()
            bar.setRange(0, int(-self.METER_FLOOR_DB))
            bar.setTextVisible(False)
            bar.setFixedHeight(10)
            bar.setToolTip(tr("Entrada {n}").format(n=i + 1))
            self.meter_grid.addWidget(QLabel(f"<span style='color:white'>{i + 1}</span>"),
                                      i // 2, (i % 2) * 2)
            self.meter_grid.addWidget(bar, i // 2, (i % 2) * 2 + 1)
            self.meters.append(bar)
        self._clip_hold = [0] * n
        self._paint_meters(np.zeros(n))

    # ── Datos ────────────────────────────────────────────────────────────
    def _fill_devices(self):
        cfg = self.player.input_cfg
        self._system_info = system_input_info()
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        if self._system_info:
            label = tr("Entrada del sistema: {name}").format(name=self._system_info[0])
        else:
            label = tr("Entrada por defecto del sistema")
        self.device_combo.addItem(label, None)
        for d in list_input_devices():
            self.device_combo.addItem(
                f"{d['label']} · {d['channels']} ch",
                (d["name"], d["hostapi"], d["channels"], d["label"]))
        sel = 0
        for i in range(1, self.device_combo.count()):
            name, api = self.device_combo.itemData(i)[:2]
            if (name, api) == (cfg["device"], cfg["hostapi"]):
                sel = i
        if sel == 0 and cfg["device"] is not None:
            # Elegida pero desconectada: se conserva (al reconectarla vuelve a servir)
            label = cfg.get("label") or cfg["device"]
            n = max(2, max(cfg["channels"]) + 1)
            self.device_combo.addItem(tr("{name} (no conectado)").format(name=label),
                                      (cfg["device"], cfg["hostapi"], n, cfg.get("label")))
            sel = self.device_combo.count() - 1
        self.device_combo.setCurrentIndex(sel)
        self.device_combo.blockSignals(False)
        self._fill_channels()

    def _device_channels(self) -> int:
        data = self.device_combo.currentData()
        if data is not None:
            return data[2]
        if self._system_info:
            return self._system_info[1]
        try:
            n = sd.query_devices(None, "input")["max_input_channels"]
        except Exception:
            n = 2
        return max(1, min(n, MAX_INPUT_CHANNELS))

    def _fill_channels(self):
        cfg = self.player.input_cfg
        n = self._device_channels()
        current = (tuple(cfg["channels"]), bool(cfg["stereo"]))
        self.channel_combo.blockSignals(True)
        self.channel_combo.clear()
        sel = 0
        for i, (chans, stereo) in enumerate(channel_options(n)):
            self.channel_combo.addItem(input_route_label(chans, stereo), (chans, stereo))
            if (chans, stereo) == current:
                sel = i
        self.channel_combo.setCurrentIndex(sel)
        self.channel_combo.blockSignals(False)
        self._build_meters(n)
        chans, stereo = self.channel_combo.currentData()
        if (chans, stereo) != current:  # lo guardado no existe en este dispositivo
            self.player.apply_input_config(channels=list(chans), stereo=stereo)

    # ── Eventos ──────────────────────────────────────────────────────────
    def _on_device_changed(self, _):
        data = self.device_combo.currentData()
        name, api, _, label = data if data else (None, None, None, None)
        self.player.apply_input_config(device=name, hostapi=api, label=label)
        self._fill_channels()

    def _on_channels_changed(self, _):
        chans, stereo = self.channel_combo.currentData()
        self.player.apply_input_config(channels=list(chans), stereo=stereo)

    def _on_gain_changed(self, value: int):
        self._update_gain_label()
        self.player.apply_input_config(gain=value / 100.0)

    def _update_gain_label(self):
        self.gain_label.setText(f"{self.gain_slider.value()} %")

    def _refresh(self):
        if self.player.refresh_input_devices():
            self._fill_devices()

    def _tick(self):
        mon = self.player.input_monitor
        running = mon.running
        # Alt+5 también enciende/apaga con el diálogo abierto: reflejarlo
        if self.listen_chk.isChecked() != running:
            self.listen_chk.setChecked(running)
        self.refresh_btn.setEnabled(self.player.can_refresh_input_devices())
        self.refresh_btn.setToolTip(
            "" if self.refresh_btn.isEnabled()
            else tr("Detén la canción para buscar dispositivos nuevos"))
        if running:
            lin, lout = mon.latency_split
            self.latency_label.setText(
                tr("Latencia reportada: {ms} ms (entrada {lin} + salida {lout})").format(
                    ms=f"{mon.latency_ms:.1f}", lin=f"{lin:.1f}", lout=f"{lout:.1f}"))
            # El stream abre hasta MAX_INPUT_CHANNELS; se muestran los del dispositivo
            self._paint_meters(mon.read_levels()[:len(self.meters)])
        else:
            self.latency_label.setText(tr("Entrada apagada"))
            self._paint_meters(np.zeros(len(self.meters)))

    def _paint_meters(self, levels):
        for i, (bar, v) in enumerate(zip(self.meters, levels)):
            db = 20 * np.log10(v) if v > 0 else self.METER_FLOOR_DB
            bar.setValue(int(max(0.0, db - self.METER_FLOOR_DB)))
            if v >= self.CLIP_LEVEL:
                self._clip_hold[i] = self.CLIP_HOLD_TICKS
            clipped = self._clip_hold[i] > 0
            self._clip_hold[i] = max(0, self._clip_hold[i] - 1)
            color = "#ff3b3b" if clipped else "#F88FFF"
            if bar.property("clip") != clipped:
                bar.setProperty("clip", clipped)
                bar.setStyleSheet(
                    f"QProgressBar {{ background: rgba(255,255,255,30); border: 0; }}"
                    f"QProgressBar::chunk {{ background: {color}; }}")

    def done(self, r):
        self._timer.stop()
        super().done(r)
