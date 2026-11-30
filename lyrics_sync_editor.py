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

"""Editor de sincronización de lyrics basado en forma de onda.

Abre una ventana aparte que dibuja la onda de la voz (vocals.mp3) y los
bloques de cada línea del archivo .lrc. El usuario arrastra el inicio de
cada línea sobre la onda para corregir la sincronización línea por línea,
sin afectar las partes ya correctas (a diferencia del offset global).

Diseño modular:
  - load_vocals()      : genera los peaks de la onda (función pura).
  - MiniVocalsPlayer   : reproduce solo la voz desde una posición dada.
  - WaveformWidget     : dibuja la onda + bloques y maneja arrastre/scroll.
  - LyricsSyncDialog   : compone todo con el estilo de la app (BaseDialog).
"""

from __future__ import annotations

import re
import threading
import unicodedata
from dataclasses import dataclass

import numpy as np
import sounddevice as sd
import soundfile as sf
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor, QFont, QFontMetrics, QKeySequence, QPainter, QPen, QShortcut,
    QTextCharFormat, QTextCursor, QTextOption,
)
from PyQt6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QDialogButtonBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollBar,
    QTextEdit,
    QWidget,
)

from audio_input import follow_default_output
from dialogs import BaseDialog
from i18n import N_, tr
from resources import (
    FONT_EDITOR,
    FONT_SYMBOLS,
    load_font_family,
    style_url,
    styled_message_box,
)
from ui_components import SizeGrip

# Sin límite superior de tamaño (permite maximizar / agrandar libremente).
_QWIDGETSIZE_MAX = 16777215

# ──────────────────────────────────────────────────────────────────────
# Constantes de configuración
# ──────────────────────────────────────────────────────────────────────
PEAKS_PER_SECOND = 200      # resolución de los peaks precalculados
DEFAULT_PX_PER_SEC = 150    # escala horizontal fija (zoom queda como variable)
EDGE_GRAB_PX = 6            # margen en px para "agarrar" el inicio de una línea
MIN_GAP = 0.05             # separación mínima en segundos entre líneas
UNDO_MAX = 100             # tope de snapshots del historial de deshacer
WHEEL_SCROLL_SECONDS = 0.6  # cuánto desplaza la rueda del mouse por muesca
TOOLBAR_BTN_H = 28          # alto común de los botones de las barras del editor
LYRIC_EDIT_FONT_PX = 18     # tamaño del texto en los diálogos de agregar/editar

# Regex del timestamp LRC: [mm:ss.xx]
_LRC_TS = re.compile(r'\[(\d+):(\d+\.\d+)\]')
# Etiquetas HTML (p.ej. <center>) presentes en el .lrc; se ocultan al mostrar
# el texto sobre la onda, pero se conservan en el archivo al guardar.
_HTML_TAG = re.compile(r'<[^>]+>')

# Colores opcionales para distinguir cantantes (canciones a varias voces).
# La etiqueta es un <font color> HTML: la ventana principal la pinta sola al
# hacer setHtml, y en el editor se oculta con strip_tags y se detecta con
# extract_color. None = color por defecto de cada vista.
LYRIC_COLORS = {
    "azul": "#3AABEF",
    "blanco": "#F6F5F4",
    # Rojo (apagado): marca líneas que disparan el auto-unmute de voz igual
    # que una línea en blanco, aunque tengan texto. Ver _current_lyric_is_blank.
    "rojo": "#B23A36",
}
# Color que actúa como "línea en blanco" para el auto-unmute aunque tenga texto.
AUTO_UNMUTE_COLOR = "rojo"
# Texto de ayuda (tooltip) de cada botón de color.
LYRIC_COLOR_TIPS = {
    "azul": N_("Azul: segundo cantante"),
    "blanco": N_("Blanco: ambos cantantes"),
    "rojo": N_("Rojo: deja oír esa parte de la voz con el auto-unmute"),
}
_FONT_COLOR = re.compile(r'<font\s+color="([^"]+)"', re.IGNORECASE)
# Color por defecto de la letra (el rosa de la app) para pintar los renglones
# sin color propio dentro del editor de texto.
DEFAULT_LYRIC_HEX = "#F88FFF"


# ──────────────────────────────────────────────────────────────────────
# Modelo de datos
# ──────────────────────────────────────────────────────────────────────
@dataclass
class VocalsAudio:
    """Audio de la voz ya cargado y resumido en peaks para dibujar."""

    samples: np.ndarray     # mono, float32
    sr: int                 # sample rate
    duration: float         # segundos
    peaks: np.ndarray       # shape (n, 2): [min, max] por ventana
    peaks_per_second: float


@dataclass
class LyricLine:
    """Una línea de la letra: solo inicio (LRC puro) + texto."""

    start: float
    text: str


# ──────────────────────────────────────────────────────────────────────
# Carga de audio / generación de peaks (funciones puras)
# ──────────────────────────────────────────────────────────────────────
def load_vocals(path) -> VocalsAudio:
    """Carga vocals.mp3 a mono y precalcula peaks min/max por ventana.

    Resumir a ~PEAKS_PER_SECOND valores por segundo mantiene el repintado
    barato aun en canciones largas.
    """
    data, sr = sf.read(str(path), dtype='float32', always_2d=True)
    mono = data.mean(axis=1) if data.shape[1] > 1 else data[:, 0]

    win = max(1, int(sr / PEAKS_PER_SECOND))
    n = len(mono) // win
    if n == 0:
        peaks = np.zeros((1, 2), dtype=np.float32)
    else:
        block = mono[:n * win].reshape(n, win)
        peaks = np.empty((n, 2), dtype=np.float32)
        peaks[:, 0] = block.min(axis=1)
        peaks[:, 1] = block.max(axis=1)

    return VocalsAudio(
        samples=mono,
        sr=sr,
        duration=len(mono) / sr if sr else 0.0,
        peaks=peaks,
        # Resolución REAL: int(sr/200) redondea, así que sr/win != 200 exacto.
        # Usar el nominal causaba drift acumulado entre onda y audio.
        peaks_per_second=sr / win,
    )


def parse_lrc(path) -> list[LyricLine]:
    """Lee un .lrc y devuelve las líneas con timestamp (ordenadas).

    Las líneas sin timestamp se anexan al bloque actual (texto multilínea),
    igual que hace el parser principal de la app.
    """
    lines: list[LyricLine] = []
    current_start: float | None = None
    current_text: list[str] = []

    with open(path, 'r', encoding='utf-8') as f:
        for raw in f:
            line = raw.rstrip('\n')
            m = _LRC_TS.match(line)
            if m:
                if current_start is not None and current_text:
                    lines.append(LyricLine(current_start, '\n'.join(current_text)))
                current_start = int(m.group(1)) * 60 + float(m.group(2))
                current_text = [line[m.end():]]
            elif current_start is not None and line.strip():
                current_text.append(line)

    if current_start is not None and current_text:
        lines.append(LyricLine(current_start, '\n'.join(current_text)))

    lines.sort(key=lambda ln: ln.start)
    return lines


def strip_tags(text: str) -> str:
    """Quita etiquetas HTML (<center>…) para mostrar texto limpio al usuario."""
    return _HTML_TAG.sub('', text)


def wrap_lyric(text: str, color: str | None = None) -> str:
    """Envuelve el texto del usuario con las etiquetas que espera el .lrc.

    color: None usa el color por defecto; "azul"/"blanco" añaden una etiqueta
    <font> invisible para el usuario que pinta la línea en ambas vistas.
    """
    if color in LYRIC_COLORS:
        text = f'<font color="{LYRIC_COLORS[color]}">{text}</font>'
    return f'<center>{text}</center>'


def _hex_to_color_name(hexv: str) -> str | None:
    """Nombre en LYRIC_COLORS para un hex, o None si no coincide."""
    hexv = hexv.lower()
    for name, value in LYRIC_COLORS.items():
        if value.lower() == hexv:
            return name
    return None


def extract_color(text: str) -> str | None:
    """Devuelve el nombre del color de la línea, o None si usa el de por defecto.

    Con colores por renglón devuelve el del primer renglón coloreado (se usa
    como tinte del bloque en la onda y para detectar el rojo de auto-unmute).
    """
    m = _FONT_COLOR.search(text)
    return _hex_to_color_name(m.group(1)) if m else None


def split_rows(text: str) -> list[tuple[str, str | None]]:
    """Descompone el texto de una línea en [(renglón limpio, color)].

    Soporta ambos formatos: el clásico (una sola etiqueta <font> que envuelve
    toda la línea → todos los renglones heredan ese color) y el formato por
    renglón (cada renglón con su propia etiqueta <font>).
    """
    inner = text.strip()
    m = re.fullmatch(r'<center>(.*)</center>', inner, re.S)
    if m:
        inner = m.group(1)
    line_color = None
    m = re.fullmatch(r'<font\s+color="([^"]+)">(.*)</font>',
                     inner.strip(), re.S | re.IGNORECASE)
    if m:
        line_color = _hex_to_color_name(m.group(1))
        inner = m.group(2)
    return [(strip_tags(row), extract_color(row) or line_color)
            for row in inner.split('\n')]


def join_rows(rows: list[tuple[str, str | None]]) -> str:
    """Inverso de split_rows: rearma el texto de la línea para el .lrc.

    Si todos los renglones comparten color, produce el formato clásico
    (etiqueta única) — así los .lrc existentes no cambian de forma salvo que
    de verdad haya colores mezclados.
    """
    colors = {c for _, c in rows}
    if len(colors) == 1:
        return wrap_lyric('\n'.join(t for t, _ in rows), next(iter(colors)))
    parts = [
        f'<font color="{LYRIC_COLORS[c]}">{t}</font>' if c in LYRIC_COLORS else t
        for t, c in rows
    ]
    return '<center>' + '\n'.join(parts) + '</center>'


def sentence_case(text: str) -> str:
    """Formatea cada renglón con la primera letra en mayúscula y el resto en
    minúsculas.

    Se aplica al confirmar cualquier edición de texto en el editor (agregar,
    editar, unir, separar). La mayúscula va en la primera letra real, así que
    un renglón que empieza con signos («¿», comillas) también queda bien.
    """
    rows = []
    for row in text.split('\n'):
        low = row.lower()
        for i, ch in enumerate(low):
            if ch.isalpha():
                rows.append(low[:i] + ch.upper() + low[i + 1:])
                break
        else:
            rows.append(low)      # sin letras (vacío, solo signos)
    return '\n'.join(rows)


def _color_btn_css(hexv: str, active: bool) -> str:
    """Estilo de un botón-muestra de color en el editor de texto."""
    border = "#F88FFF" if active else "#555569"
    return (
        f"QPushButton {{ background:{hexv};"
        f" border:2px solid {border}; border-radius:4px; }}"
    )


def fold_text(text: str) -> str:
    """Normaliza para búsqueda: minúsculas y sin tildes.

    Descompone en NFD y descarta las marcas combinantes, así "canción"
    y "cancion" se vuelven equivalentes.
    """
    decomposed = unicodedata.normalize('NFD', text)
    no_marks = ''.join(c for c in decomposed if unicodedata.category(c) != 'Mn')
    return no_marks.lower()


def seconds_to_lrc_ts(seconds: float) -> str:
    """Convierte segundos a [mm:ss.cc] usando centisegundos enteros.

    Mismo criterio que adjust_lyrics_timing en audio_player: aritmética
    entera para evitar errores de redondeo de float.
    """
    total_cs = max(0, round(seconds * 100))
    m, rem = divmod(total_cs, 6000)
    s, c = divmod(rem, 100)
    return f"{m:02d}:{s:02d}.{c:02d}"


def write_lrc(path, lines: list[LyricLine]) -> None:
    """Reescribe el .lrc con las líneas (ordenadas por inicio)."""
    ordered = sorted(lines, key=lambda ln: ln.start)
    with open(path, 'w', encoding='utf-8') as f:
        for line in ordered:
            parts = line.text.split('\n')
            f.write(f"[{seconds_to_lrc_ts(line.start)}]{parts[0]}\n")
            for extra in parts[1:]:
                f.write(f"{extra}\n")


# ──────────────────────────────────────────────────────────────────────
# Mini reproductor (solo voz)
# ──────────────────────────────────────────────────────────────────────
class MiniVocalsPlayer:
    """Reproduce únicamente la voz desde una posición, en su propio hilo.

    Sigue el mismo patrón que el reproductor principal (OutputStream +
    hilo escritor) pero en mono y sin mezcla de stems.
    """

    def __init__(self, audio: VocalsAudio):
        self.audio = audio
        self._stream: sd.OutputStream | None = None
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._pos_frame = 0
        self.playing = False

    @property
    def position(self) -> float:
        return self._pos_frame / self.audio.sr if self.audio.sr else 0.0

    def play(self, start_seconds: float) -> None:
        self.stop()
        self._pos_frame = int(max(0.0, start_seconds) * self.audio.sr)
        self._cancel = threading.Event()
        self._stream = sd.OutputStream(
            samplerate=self.audio.sr, channels=1, dtype='float32',
            device=follow_default_output(),
        )
        self._stream.start()
        self.playing = True
        self._thread = threading.Thread(target=self._writer, daemon=True)
        self._thread.start()

    def _writer(self) -> None:
        stream = self._stream
        if stream is None:
            return
        chunk = 1024
        samples = self.audio.samples
        total = len(samples)
        while self._pos_frame < total:
            if self._cancel.is_set():
                break
            end = min(self._pos_frame + chunk, total)
            block = samples[self._pos_frame:end].reshape(-1, 1)
            try:
                stream.write(block)
            except Exception:
                break
            self._pos_frame = end
        self.playing = False

    def stop(self) -> None:
        self._cancel.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        self.playing = False


# ──────────────────────────────────────────────────────────────────────
# Widget de forma de onda
# ──────────────────────────────────────────────────────────────────────
class WaveformWidget(QWidget):
    """Dibuja la onda de la voz + bloques de líneas y maneja interacción.

    Mapeo tiempo↔pixel (estilo Subtitle Edit, simplificado a px/seg):
        x = (t - start_pos) * px_per_sec
        t = start_pos + x / px_per_sec
    """

    line_selected = pyqtSignal(int)          # índice de línea seleccionada
    line_changed = pyqtSignal(int)           # índice cuyo inicio se editó
    drag_started = pyqtSignal()              # se agarró un borde (pre-arrastre)
    edit_text_requested = pyqtSignal(int)    # doble-click sobre un bloque
    seek_requested = pyqtSignal(float)       # click pide reposicionar cursor
    view_changed = pyqtSignal()              # cambió start_pos (sincroniza scrollbar)
    selection_changed = pyqtSignal()         # cambió el conjunto de seleccionados

    # Colores (estilo de la captura de Subtitle Edit)
    _C_BG = QColor(18, 22, 22)
    _C_GRID = QColor(40, 50, 50)
    _C_WAVE = QColor(0xC0, 0x4A, 0xD6)
    _C_BLOCK = QColor(120, 200, 255, 40)
    _C_BLOCK_SEL = QColor(255, 180, 60, 60)
    _C_EDGE = QColor(0xC0, 0x4A, 0xD6)
    _C_CURSOR = QColor(80, 220, 255)
    _C_TEXT = QColor(220, 220, 220)
    # Color por defecto del texto de lyric (igual que la ventana principal).
    _C_LYRIC_DEFAULT = QColor("#F88FFF")

    def __init__(self, audio: VocalsAudio, lines: list[LyricLine], parent=None):
        super().__init__(parent)
        self.audio = audio
        self.lines = lines
        self.px_per_sec = float(DEFAULT_PX_PER_SEC)
        self.start_pos = 0.0
        self.playback_pos = 0.0
        self.selected = -1               # primario (último clicado), -1 = nada
        self.selection: set[int] = set()  # conjunto multi-selección
        self._anchor = -1                # ancla para rango con Shift

        self._drag_index: int | None = None
        self._drag_orig = 0.0
        self._drag_start_x = 0
        # Arrastre grupal (Ctrl + arrastrar un borde): índices que se mueven
        # en bloque y sus tiempos originales, para aplicar el mismo delta.
        self._drag_group: list[int] = []
        self._drag_group_orig: list[float] = []
        # Alcance del arrastre grupal, espejo del checkbox "Desde el cursor":
        # True mueve de la línea agarrada en adelante, False mueve todas.
        self.group_drag_from_line = True

        self.setMinimumHeight(240)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        # Fuentes del dibujo: la letra en la monoespaciada del editor; el
        # encabezado (#índice tiempo) y la rejilla en la de sistema.
        self._head_font = QFont("Sans", 11)
        self._lyric_font = QFont(load_font_family(FONT_EDITOR) or "Sans", 11)
        self._lyric_fm = QFontMetrics(self._lyric_font)

    # ── Mapeo tiempo/pixel ─────────────────────────────────────────────
    def sec_to_x(self, t: float) -> float:
        return (t - self.start_pos) * self.px_per_sec

    def x_to_sec(self, x: float) -> float:
        return self.start_pos + x / self.px_per_sec

    @property
    def visible_seconds(self) -> float:
        w = self.width()
        return w / self.px_per_sec if w > 0 else 0.0

    @property
    def max_start(self) -> float:
        return max(0.0, self.audio.duration - self.visible_seconds)

    def set_start_pos(self, seconds: float, *, emit: bool = True) -> None:
        seconds = min(max(0.0, seconds), self.max_start)
        if seconds != self.start_pos:
            self.start_pos = seconds
            if emit:
                self.view_changed.emit()
            self.update()

    def set_playback_pos(self, seconds: float) -> None:
        self.playback_pos = seconds
        # Auto-scroll: si el cursor sale de la vista, recentra.
        if seconds < self.start_pos or seconds > self.start_pos + self.visible_seconds:
            self.set_start_pos(seconds - self.visible_seconds / 2)
        self.update()

    # ── Dibujo ─────────────────────────────────────────────────────────
    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), self._C_BG)
        self._draw_grid(p)
        self._draw_waveform(p)
        self._draw_blocks(p)
        self._draw_cursor(p)
        p.end()

    def _draw_grid(self, p: QPainter):
        h = self.height()
        p.setPen(QPen(self._C_GRID, 1))
        p.setFont(QFont("Sans", 7))
        first = int(self.start_pos)
        last = int(self.start_pos + self.visible_seconds) + 1
        for sec in range(first, last + 1):
            x = int(self.sec_to_x(sec))
            p.drawLine(x, 0, x, h)
            label = f"{sec // 60:02d}:{sec % 60:02d}"
            p.setPen(QPen(self._C_GRID.lighter(160), 1))
            p.drawText(x + 2, h - 4, label)
            p.setPen(QPen(self._C_GRID, 1))

    def _draw_waveform(self, p: QPainter):
        h = self.height()
        mid = h / 2
        amp = (h / 2) * 0.85
        peaks = self.audio.peaks
        n = len(peaks)
        pps = self.audio.peaks_per_second
        p.setPen(QPen(self._C_WAVE, 1))
        for x in range(self.width()):
            t = self.x_to_sec(x)
            idx = int(t * pps)
            if 0 <= idx < n:
                mn, mx = peaks[idx]
                y1 = mid - mx * amp
                y2 = mid - mn * amp
                p.drawLine(x, int(y1), x, int(y2))

    def _draw_blocks(self, p: QPainter):
        h = self.height()
        fm = self._lyric_fm
        for i, line in enumerate(self.lines):
            x0 = self.sec_to_x(line.start)
            end = self.lines[i + 1].start if i + 1 < len(self.lines) else self.audio.duration
            x1 = self.sec_to_x(end)
            if x1 < 0 or x0 > self.width():
                continue
            # Relleno del bloque
            fill = self._C_BLOCK_SEL if i in self.selection else self._C_BLOCK
            p.fillRect(int(x0), 0, max(1, int(x1 - x0)), h, fill)
            # Borde de inicio (lo que se arrastra)
            p.setPen(QPen(self._C_EDGE, 2))
            p.drawLine(int(x0), 0, int(x0), h)
            # Etiqueta: #índice tiempo + texto. Cada renglón del texto se
            # pinta con SU color (una línea puede mezclarlos); el encabezado
            # va siempre en el color por defecto.
            p.setFont(self._lyric_font)
            head = f"#{i + 1}  {line.start:.3f}"
            avail = max(10, int(x1 - x0) - 8)
            tx = int(x0) + 4
            remaining = avail
            rows = split_rows(line.text)
            for j, (txt, cname) in enumerate(rows):
                seg = txt if j == len(rows) - 1 else txt + ' '
                pen = (QColor(LYRIC_COLORS[cname]) if cname
                       else self._C_LYRIC_DEFAULT)
                elided = fm.elidedText(
                    seg, Qt.TextElideMode.ElideRight, remaining)
                p.setPen(QPen(pen, 1))
                p.drawText(tx, 14, elided)
                if elided != seg:      # se truncó: ya no cabe más texto
                    break
                w_seg = fm.horizontalAdvance(elided)
                tx += w_seg
                remaining -= w_seg
                if remaining <= 10:
                    break
            p.setPen(QPen(self._C_TEXT, 1))
            p.setFont(self._head_font)
            p.drawText(int(x0) + 4, h - 16, head)

    def _draw_cursor(self, p: QPainter):
        x = self.sec_to_x(self.playback_pos)
        if 0 <= x <= self.width():
            p.setPen(QPen(self._C_CURSOR, 1))
            p.drawLine(int(x), 0, int(x), self.height())

    # ── Hit-testing ────────────────────────────────────────────────────
    def _edge_at(self, x: float) -> int | None:
        for i, line in enumerate(self.lines):
            if abs(x - self.sec_to_x(line.start)) <= EDGE_GRAB_PX:
                return i
        return None

    def _block_at(self, x: float) -> int | None:
        for i, line in enumerate(self.lines):
            x0 = self.sec_to_x(line.start)
            end = self.lines[i + 1].start if i + 1 < len(self.lines) else self.audio.duration
            x1 = self.sec_to_x(end)
            if x0 <= x <= x1:
                return i
        return None

    # ── Interacción del mouse ──────────────────────────────────────────
    def mousePressEvent(self, event):
        x = event.position().x()
        mods = event.modifiers()
        edge = self._edge_at(x)
        if edge is not None:
            self.drag_started.emit()
            self._drag_index = edge
            self._drag_orig = self.lines[edge].start
            self._drag_start_x = x
            if mods & Qt.KeyboardModifier.ControlModifier:
                # Ctrl: arrastre grupal. Prevalece sobre alternar la selección
                # (para eso está el cuerpo del bloque, fuera del borde).
                self._start_group_drag(edge)
            else:
                self._apply_click_selection(edge, mods)
            return

        block = self._block_at(x)
        if block is not None:
            self._apply_click_selection(block, mods)
        # Click en cualquier punto reposiciona el cursor de reproducción.
        self.seek_requested.emit(self.x_to_sec(x))

    def mouseMoveEvent(self, event):
        x = event.position().x()
        if self._drag_index is None:
            # Cambia el cursor cerca de un borde arrastrable.
            near = self._edge_at(x) is not None
            self.setCursor(Qt.CursorShape.SizeHorCursor if near
                           else Qt.CursorShape.ArrowCursor)
            return

        if self._drag_group:
            self._move_group((x - self._drag_start_x) / self.px_per_sec)
            return

        i = self._drag_index
        new_start = self._drag_orig + (x - self._drag_start_x) / self.px_per_sec
        # Topes: no cruzar la línea anterior ni la siguiente.
        if i > 0:
            new_start = max(new_start, self.lines[i - 1].start + MIN_GAP)
        if i + 1 < len(self.lines):
            new_start = min(new_start, self.lines[i + 1].start - MIN_GAP)
        new_start = max(0.0, min(new_start, self.audio.duration))
        self.lines[i].start = new_start
        self.update()

    def mouseReleaseEvent(self, _event):
        if self._drag_index is not None:
            self.line_changed.emit(self._drag_index)
            self._drag_index = None
            self._drag_group = []
            self._drag_group_orig = []

    # ── Arrastre grupal (Ctrl) ─────────────────────────────────────────
    def _start_group_drag(self, edge: int) -> None:
        """Prepara el bloque de líneas que se moverán junto con `edge`.

        Con "Desde el cursor" marcado son las de `edge` en adelante; sin
        marcar, todas las de la letra (igual que el offset global).
        """
        first = edge if self.group_drag_from_line else 0
        self._drag_group = list(range(first, len(self.lines)))
        self._drag_group_orig = [self.lines[i].start for i in self._drag_group]

    def _move_group(self, delta: float) -> None:
        """Desplaza todo el grupo el mismo `delta`, ya recortado."""
        delta = self._clamp_group_delta(delta)
        for i, orig in zip(self._drag_group, self._drag_group_orig):
            self.lines[i].start = orig + delta
        self.update()

    def _clamp_group_delta(self, delta: float) -> float:
        """Recorta `delta` para que el grupo no se salga de la pista ni
        invada la línea inmediatamente anterior (la primera que no se mueve).

        El grupo se mueve en bloque, así que basta con revisar sus extremos:
        las separaciones internas no cambian.
        """
        origs = self._drag_group_orig
        if not origs:
            return 0.0
        lo = -origs[0]
        hi = self.audio.duration - origs[-1]
        first = self._drag_group[0]
        if first > 0:
            lo = max(lo, self.lines[first - 1].start + MIN_GAP - origs[0])
        return max(lo, min(hi, delta))

    def mouseDoubleClickEvent(self, event):
        block = self._block_at(event.position().x())
        if block is not None:
            self.select_single(block)
            self.edit_text_requested.emit(block)

    def wheelEvent(self, event):
        # Rueda vertical o lateral (p. ej. la del pulgar del MX Master):
        # la lateral llega solo en x.
        angle = event.angleDelta()
        delta = angle.y() or angle.x()
        if delta:
            step = (delta / 120.0) * WHEEL_SCROLL_SECONDS
            self.set_start_pos(self.start_pos - step)

    # ── Selección ──────────────────────────────────────────────────────
    def _apply_click_selection(self, index: int, mods) -> None:
        """Aplica selección según modificadores: Ctrl alterna, Shift rango."""
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        if shift and self._anchor >= 0:
            lo, hi = sorted((self._anchor, index))
            self.selection = set(range(lo, hi + 1))
            self.selected = index
        elif ctrl:
            if index in self.selection:
                self.selection.discard(index)
            else:
                self.selection.add(index)
            self.selected = index if index in self.selection else -1
            self._anchor = index
        else:
            self.selection = {index}
            self.selected = index
            self._anchor = index
        self.line_selected.emit(self.selected)
        self.selection_changed.emit()
        self.update()

    def select_single(self, index: int) -> None:
        """Selección única programática (agregar línea, buscar, etc.)."""
        self.selection = {index}
        self.selected = index
        self._anchor = index
        self.line_selected.emit(index)
        self.selection_changed.emit()
        self.update()

    def clear_selection(self) -> None:
        self.selection = set()
        self.selected = -1
        self._anchor = -1
        self.selection_changed.emit()
        self.update()


# ──────────────────────────────────────────────────────────────────────
# Diálogo principal del editor
# ──────────────────────────────────────────────────────────────────────
# Contenido del modal de ayuda (botón "?"): secciones con (atajo, qué hace).
EDITOR_HELP = (
    (N_("Reproducción"), (
        (N_("Espacio"), N_("Reproducir / pausar")),
        (N_("Clic"), N_("Mover el cursor de reproducción")),
        (N_("Rueda del ratón"), N_("Desplazar la onda")),
    )),
    (N_("Líneas"), (
        ("Ctrl+N", N_("Agregar línea en blanco")),
        ("Ctrl+Shift+N", N_("Agregar línea con texto (o mantener presionado «＋ Línea» 1 s)")),
        (N_("Supr"), N_("Borrar las líneas seleccionadas")),
        ("Ctrl+A", N_("Unir las líneas contiguas seleccionadas")),
        (N_("Doble clic"), N_("Editar el texto y el color de la línea")),
        ("Ctrl+D", N_("Separar la línea en el cursor (dentro del cuadro de edición)")),
        (N_("Arrastrar el borde"), N_("Ajustar el inicio de la línea")),
        (N_("Ctrl+arrastrar el borde"),
         N_("Mover en bloque: esa línea y las siguientes, o todas si «Desde el cursor» está sin marcar")),
        ("« »", N_("Desplazar las líneas el offset indicado")),
    )),
    (N_("Selección"), (
        (N_("Ctrl+clic"), N_("Agregar o quitar la línea de la selección")),
        (N_("Shift+clic"), N_("Seleccionar un rango de líneas")),
        ("Ctrl+Shift+←/→", N_("Extender o reducir la selección línea a línea")),
        (N_("Ctrl+Shift+Inicio/Fin"), N_("Extender la selección hasta la primera / última línea")),
    )),
    (N_("Navegación y búsqueda"), (
        ("Ctrl+F", N_("Ir al buscador")),
        ("Enter", N_("Resultado siguiente")),
        ("Ctrl+←/→", N_("Resultado anterior / siguiente; con el buscador vacío, línea anterior / siguiente")),
        (N_("Ctrl+Inicio"), N_("Ir al inicio de la pista")),
        (N_("Ctrl+Fin"), N_("Ir a la última línea de la letra")),
    )),
    (N_("Historial"), (
        ("Ctrl+Z", N_("Deshacer")),
        ("Ctrl+Shift+Z / Ctrl+Y", N_("Rehacer")),
    )),
)


class LyricsSyncDialog(BaseDialog):
    """Ventana del editor de sincronización (mismo estilo que la app)."""

    def __init__(self, parent, vocals_path, lrc_path):
        self._vocals_path = vocals_path
        self._lrc_path = lrc_path
        self.saved = False
        self._search_index = -1  # último registro encontrado por el buscador

        super().__init__(parent, tr("Editor de sincronización"), (1100, 560))

        # BaseDialog fija el tamaño; aquí lo liberamos para poder agrandar
        # manualmente con los SizeGrip (sin maximizar).
        self.setMinimumSize(760, 420)
        self.setMaximumSize(_QWIDGETSIZE_MAX, _QWIDGETSIZE_MAX)

        # Ancho = 90% de la ventana principal, dejando 5% de margen por lado.
        # El alto se mantiene fijo (560).
        if parent is not None:
            main = parent.window()
            geo = main.geometry()
            w = int(geo.width() * 0.90)
            self.resize(w, 560)
            self.move(
                geo.x() + int(geo.width() * 0.05),
                geo.y() + int((geo.height() - 560) / 2),
            )
        else:
            self.resize(1100, 560)

        self.audio = load_vocals(vocals_path)
        self.lines = parse_lrc(lrc_path)
        self.player = MiniVocalsPlayer(self.audio)
        # Estado inicial para detectar cambios sin guardar.
        self._original = self._snapshot()
        # Historial de deshacer/rehacer: copias de self.lines previas a cada
        # mutación; el redo se llena al deshacer y se vacía con cada mutación.
        self._undo_stack: list[list[LyricLine]] = []
        self._redo_stack: list[list[LyricLine]] = []
        # Formato automático del texto (mayúscula inicial por renglón). Activo
        # por defecto; el checkbox de los diálogos de texto lo cambia y el
        # estado se mantiene mientras el editor esté abierto.
        self._auto_format = True

        self._build_content()
        self._wire()
        self._create_grips()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(30)

    # Estilo opaco propio: sin esto el diálogo frameless se transparenta
    # y se funde con la ventana principal del fondo.
    _STYLE = """
        QDialog { background-color: #141420; border: 2px solid #7d73e8; }
        QPushButton {
            background-color: #2a2a3d; color: #e6e6f0;
            border: 1px solid #C04AD6; border-radius: 6px;
            padding: 5px 16px; font-weight: bold;
        }
        QPushButton:hover { background-color: #3a3a55; border: 1px solid #d96ce8; }
        QPushButton:pressed { background-color: #232336; }
        QScrollBar:horizontal { background: #1f1f2e; height: 14px; margin: 0; }
        QScrollBar::handle:horizontal {
            background: #7d73e8; border-radius: 6px; min-width: 30px;
        }
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
        QLabel { color: #cfcfe0; background: transparent; }
        QDoubleSpinBox {
            background: #2a2a3d; color: #e6e6f0;
            border: 1px solid #7d73e8; border-radius: 4px; padding: 2px;
        }
        QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {
            background: #2a2a3d; border: none; width: 16px;
        }
        QDoubleSpinBox::up-arrow {
            width: 0; height: 0;
            border-left: 4px solid transparent;
            border-right: 4px solid transparent;
            border-bottom: 6px solid #C04AD6;
        }
        QDoubleSpinBox::down-arrow {
            width: 0; height: 0;
            border-left: 4px solid transparent;
            border-right: 4px solid transparent;
            border-top: 6px solid #C04AD6;
        }
        QDoubleSpinBox::up-arrow:hover { border-bottom-color: #d96ce8; }
        QDoubleSpinBox::down-arrow:hover { border-top-color: #d96ce8; }
        QCheckBox { color: #cfcfe0; background: transparent; }
    """

    _SEARCH_NORMAL = (
        "QLineEdit { background: #2a2a3d; color: #e6e6f0;"
        " border: 1px solid #7d73e8; border-radius: 4px; padding: 3px; }"
    )
    _SEARCH_RED = (
        "QLineEdit { background: #5a1f25; color: #ffffff;"
        " border: 1px solid #e0455a; border-radius: 4px; padding: 3px; }"
    )

    @staticmethod
    def _symbol_btn_css() -> str:
        """Estilo de los botones de símbolos (|< < > >| « »).

        Fuente decorativa empaquetada; sin el padding: 0 el propio botón se
        come el carácter.
        """
        family = load_font_family(FONT_SYMBOLS)
        font = f" font-family: '{family}';" if family else ""
        return (
            "QPushButton { color: #F88FFF; font-size: 17px; font-weight: bold;"
            f" padding: 0;{font} }}"
            "QPushButton:disabled { color: #6a4a6a; }"
        )

    @staticmethod
    def _checkbox_css() -> str:
        """Estilo de los checkbox del editor.

        Indicador con los assets de checkbox de la app (incluyen la palomita);
        el estilizado custom perdía la marca al activarse.
        """
        unchecked = style_url('images/split_dialog/checkbox_unchecked.png')
        checked = style_url('images/split_dialog/checkbox_checked.png')
        hover = style_url('images/split_dialog/checkbox_hover01.png')
        hover_checked = style_url('images/split_dialog/checkbox_hover02.png')
        return f"""
            QCheckBox {{ color: #cfcfe0; spacing: 8px; background: transparent; }}
            QCheckBox::indicator {{ width: 18px; height: 18px; image: url({unchecked}); }}
            QCheckBox::indicator:checked {{ image: url({checked}); }}
            QCheckBox::indicator:unchecked:hover {{ image: url({hover}); }}
            QCheckBox::indicator:checked:hover {{ image: url({hover_checked}); }}
        """

    @staticmethod
    def _lyric_edit_css() -> str:
        """Estilo de las cajas de texto de agregar/editar línea.

        Misma fuente monoespaciada que la letra dibujada sobre la onda.
        """
        family = load_font_family(FONT_EDITOR)
        font = f" font-family: '{family}';" if family else ""
        return (
            "QPlainTextEdit { background:#2a2a3d;"
            " border:1px solid #7d73e8; border-radius:4px; padding:3px;"
            f" font-size:{LYRIC_EDIT_FONT_PX}px; color:{DEFAULT_LYRIC_HEX};{font} }}"
        )

    # ── Construcción de UI ─────────────────────────────────────────────
    def _build_content(self):
        self.setStyleSheet(self._STYLE)

        self.waveform = WaveformWidget(self.audio, self.lines)
        self.main_layout.addWidget(self.waveform, stretch=1)

        # Nivel 1: scroll horizontal, pegado a la onda.
        scroll_row = QHBoxLayout()
        scroll_row.setContentsMargins(6, 2, 6, 2)
        self.scrollbar = QScrollBar(Qt.Orientation.Horizontal)
        scroll_row.addWidget(self.scrollbar)
        self.main_layout.addLayout(scroll_row)

        # Nivel 2: edición (play/líneas/colores). El offset y el buscador van
        # en una fila aparte para que el editor pueda encogerse sin encimar nada.
        # Espaciado explícito: el default de macOS es notablemente mayor.
        bar = QHBoxLayout()
        bar.setContentsMargins(6, 0, 6, 0)
        bar.setSpacing(6)
        self.play_btn = QPushButton("▶")
        self.play_btn.setFixedSize(44, TOOLBAR_BTN_H)
        bar.addWidget(self.play_btn)
        self.add_btn = QPushButton(tr("＋ Línea"))
        self.add_btn.setToolTip(
            tr("Clic: agrega línea en blanco (Ctrl+N)\n"
               "Mantener presionado 1 s: agrega línea con texto (Ctrl+Shift+N)")
        )
        bar.addWidget(self.add_btn)
        self.del_btn = QPushButton(tr("－ Línea"))
        bar.addWidget(self.del_btn)
        # Unir: solo activo con 2+ líneas contiguas seleccionadas.
        self.merge_btn = QPushButton(tr("⨝ Unir"))
        self.merge_btn.setToolTip(tr("Une las líneas contiguas seleccionadas (Ctrl+A)"))
        self.merge_btn.setEnabled(False)
        bar.addWidget(self.merge_btn)
        # Mismo alto que el resto de la barra (los de color quedan a 22 px).
        for b in (self.add_btn, self.del_btn, self.merge_btn):
            b.setFixedHeight(TOOLBAR_BTN_H)

        # Muestras de color: aplican color (o lo quitan) a TODAS las líneas
        # seleccionadas (multiselección con Ctrl/Shift). Funcionan como toggle:
        # volver a pulsar el color activo regresa al color por defecto (rosa).
        # El rojo va a la derecha; marca líneas que disparan el auto-unmute.
        bar.addSpacing(12)
        bar.addWidget(QLabel(tr("Color:")))
        self.color_btns = []
        for cname in ("azul", "blanco", "rojo"):
            swatch = QPushButton()
            swatch.setFixedSize(22, 22)
            swatch.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            swatch.setStyleSheet(_color_btn_css(LYRIC_COLORS[cname], False))
            swatch.setToolTip(tr(LYRIC_COLOR_TIPS[cname]))
            swatch.clicked.connect(lambda _=False, c=cname: self._apply_color(c))
            bar.addWidget(swatch)
            self.color_btns.append(swatch)

        bar.addStretch(1)
        self.main_layout.addLayout(bar)

        # Nivel 3: offset (con su alcance), buscador y navegación.
        bar2 = QHBoxLayout()
        bar2.setContentsMargins(6, 0, 6, 0)
        bar2.setSpacing(6)

        # Offset global: desplaza TODAS las líneas el valor elegido.
        bar2.addWidget(QLabel(tr("Offset:")))
        self.offset_spin = QDoubleSpinBox()
        self.offset_spin.setRange(0.1, 2.0)
        self.offset_spin.setSingleStep(0.1)
        self.offset_spin.setDecimals(1)
        self.offset_spin.setValue(0.5)
        self.offset_spin.setSuffix(" s")
        # Alto fijo de 28 px para igualar los botones vecinos de la barra.
        self.offset_spin.setFixedSize(70, 28)
        bar2.addWidget(self.offset_spin)
        # Solo el símbolo, compactos: ahorran ancho en la fila
        self.back_btn = QPushButton("«")
        self.back_btn.setToolTip(tr("Mover líneas hacia antes (resta el offset)"))
        self.fwd_btn = QPushButton("»")
        self.fwd_btn.setToolTip(tr("Mover líneas hacia después (suma el offset)"))
        for b in (self.back_btn, self.fwd_btn):
            b.setFixedSize(TOOLBAR_BTN_H, TOOLBAR_BTN_H)
            b.setStyleSheet(self._symbol_btn_css())
        bar2.addWidget(self.back_btn)
        bar2.addWidget(self.fwd_btn)
        # Si está marcado, el offset solo afecta líneas desde el cursor.
        self.from_cursor_chk = QCheckBox(tr("Desde el cursor"))
        self.from_cursor_chk.setToolTip(
            tr("Marcado: « » mueven las líneas desde el cursor, y Ctrl+arrastrar un "
               "borde mueve esa línea y las siguientes.\n"
               "Sin marcar: ambos mueven todas las líneas de la letra.")
        )
        self.from_cursor_chk.setChecked(True)
        self.from_cursor_chk.setStyleSheet(self._checkbox_css())
        bar2.addWidget(self.from_cursor_chk)
        bar2.addStretch(1)

        # Buscador de texto: Enter salta al siguiente registro coincidente,
        # en bucle. Sin coincidencias → fondo rojo.
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText(tr("Buscar"))
        self.search_box.setToolTip(tr("Buscar en la letra (Ctrl+F)"))
        self.search_box.setFixedSize(160, 28)
        self.search_box.setClearButtonEnabled(True)
        self.search_box.setStyleSheet(self._SEARCH_NORMAL)

        # Navegación: inicio / resultado anterior / siguiente / final.
        # Anterior y Siguiente solo se activan cuando hay texto en el buscador.
        self.goto_start_btn = QPushButton("l<")
        self.goto_start_btn.setToolTip(tr("Ir al inicio de la pista (Ctrl+Inicio)"))
        self.search_prev_btn = QPushButton("<")
        self.search_prev_btn.setToolTip(tr("Resultado anterior (Ctrl+←)"))
        self.search_next_btn = QPushButton(">")
        self.search_next_btn.setToolTip(tr("Resultado siguiente (Ctrl+→)"))
        self.goto_end_btn = QPushButton(">l")
        self.goto_end_btn.setToolTip(tr("Ir a la última línea de la letra (Ctrl+Fin)"))
        for b in (self.goto_start_btn, self.search_prev_btn,
                  self.search_next_btn, self.goto_end_btn):
            b.setFixedSize(TOOLBAR_BTN_H, TOOLBAR_BTN_H)
            b.setStyleSheet(self._symbol_btn_css())
        # El buscador va en medio: |< < [Buscar] > >|
        for w in (self.goto_start_btn, self.search_prev_btn, self.search_box,
                  self.search_next_btn, self.goto_end_btn):
            bar2.addWidget(w)
        self.search_prev_btn.setEnabled(False)
        self.search_next_btn.setEnabled(False)

        self.main_layout.addLayout(bar2)

        # Acciones guardar / cancelar
        actions = QHBoxLayout()
        actions.setContentsMargins(6, 4, 6, 6)
        actions.setSpacing(6)
        self.help_btn = QPushButton("?")
        self.help_btn.setToolTip(tr("Atajos y opciones del editor"))
        self.help_btn.setFixedSize(24, 24)
        self.help_btn.setStyleSheet(
            "QPushButton { color: #F88FFF; font-weight: bold; padding: 0;"
            " border: 1px solid #F88FFF; border-radius: 12px; background: transparent; }"
            "QPushButton:hover { color: #1a1a1a; background: #F88FFF; }"
        )
        actions.addWidget(self.help_btn)
        actions.addStretch(1)
        self.save_btn = QPushButton(tr("Guardar"))
        self.cancel_btn = QPushButton(tr("Cancelar"))
        for b in (self.save_btn, self.cancel_btn):
            b.setFixedHeight(TOOLBAR_BTN_H)
        actions.addWidget(self.cancel_btn)
        actions.addWidget(self.save_btn)
        self.main_layout.addLayout(actions)

        # Sin foco de teclado: así la barra espaciadora nunca activa un botón
        # por accidente y siempre llega al keyPressEvent del diálogo.
        for btn in (self.play_btn, self.add_btn, self.del_btn, self.merge_btn,
                    self.back_btn, self.fwd_btn, self.from_cursor_chk,
                    self.goto_start_btn, self.search_prev_btn,
                    self.search_next_btn, self.goto_end_btn,
                    self.help_btn, self.save_btn, self.cancel_btn):
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._refresh_scroll_range()

    def _add_shortcut(self, keys: str, slot) -> None:
        """Crea un QShortcut del diálogo conectado a `slot`.

        Conexión explícita en vez del kwarg `activated=` del constructor
        (funciona, pero los stubs de PyQt6 no lo declaran y el IDE lo marca).
        """
        QShortcut(QKeySequence(keys), self).activated.connect(slot)

    def _wire(self):
        self.play_btn.clicked.connect(self._toggle_play)
        self.help_btn.clicked.connect(self._show_help)
        # Botón "＋ Línea": clic normal agrega línea en blanco; mantenerlo
        # presionado 1 s abre el diálogo de texto. Se usa un temporizador que
        # arranca al presionar; si dispara antes de soltar, abre el diálogo y
        # marca el evento para que el "clicked" posterior no agregue otra línea.
        self._add_hold_timer = QTimer(self)
        self._add_hold_timer.setSingleShot(True)
        self._add_hold_timer.setInterval(1000)
        self._add_hold_timer.timeout.connect(self._on_add_hold)
        self._add_hold_fired = False
        self.add_btn.pressed.connect(self._on_add_pressed)
        self.add_btn.released.connect(self._on_add_released)
        # Atajos: Ctrl+N línea en blanco, Ctrl+Shift+N línea con texto.
        self._add_shortcut("Ctrl+N", self._add_line_blank)
        self._add_shortcut("Ctrl+Shift+N", self._add_line_with_text)
        # Deshacer/rehacer: cada mutación (agregar, borrar, unir, separar,
        # editar, color, offset, arrastre de borde) empuja un snapshot previo.
        self._add_shortcut("Ctrl+Z", self._undo)
        self._add_shortcut("Ctrl+Shift+Z", self._redo)
        self._add_shortcut("Ctrl+Y", self._redo)
        self.waveform.drag_started.connect(self._push_undo)
        self.del_btn.clicked.connect(self._delete_line)
        self.merge_btn.clicked.connect(self._merge_lines)
        # Ctrl+A une las líneas seleccionadas (solo dentro del editor).
        self._add_shortcut("Ctrl+A", self._merge_shortcut)
        self.waveform.selection_changed.connect(self._update_merge_state)
        self.back_btn.clicked.connect(lambda: self._shift_all(-self.offset_spin.value()))
        self.fwd_btn.clicked.connect(lambda: self._shift_all(self.offset_spin.value()))
        # El mismo checkbox define el alcance del arrastre grupal con Ctrl.
        self.from_cursor_chk.toggled.connect(self._sync_group_drag_scope)
        self._sync_group_drag_scope(self.from_cursor_chk.isChecked())
        self.save_btn.clicked.connect(self._save)
        self.cancel_btn.clicked.connect(self.reject)
        self.search_box.returnPressed.connect(self._search_next)
        self.search_box.textChanged.connect(self._on_search_text_changed)
        # Ctrl+F enfoca el buscador (la acción "Buscar canción..." de la
        # ventana principal se deshabilita mientras el editor está abierto
        # para que no se dispare su diálogo).
        self._add_shortcut("Ctrl+F", self._focus_search)
        # Navegación: inicio / anterior / siguiente / final + atajos.
        self.goto_start_btn.clicked.connect(self._goto_start)
        self.search_prev_btn.clicked.connect(self._search_prev)
        self.search_next_btn.clicked.connect(self._search_next)
        self.goto_end_btn.clicked.connect(self._goto_end)
        self._add_shortcut("Ctrl+Home", self._goto_start)
        self._add_shortcut("Ctrl+Left", self._search_prev)
        self._add_shortcut("Ctrl+Right", self._search_next)
        self._add_shortcut("Ctrl+End", self._goto_end)
        self._add_shortcut("Ctrl+Shift+Left", lambda: self._nav_select(-1))
        self._add_shortcut("Ctrl+Shift+Right", lambda: self._nav_select(1))
        self._add_shortcut("Ctrl+Shift+Home", lambda: self._nav_select_edge(0))
        self._add_shortcut(
            "Ctrl+Shift+End", lambda: self._nav_select_edge(len(self.lines) - 1)
        )
        self.scrollbar.valueChanged.connect(self._on_scroll)
        self.waveform.view_changed.connect(self._sync_scroll_from_view)
        self.waveform.seek_requested.connect(self._on_seek)
        self.waveform.edit_text_requested.connect(self._edit_text)

    # ── Scroll horizontal ──────────────────────────────────────────────
    def _refresh_scroll_range(self):
        # Trabaja en centisegundos para precisión entera.
        total = int(self.audio.duration * 100)
        page = int(self.waveform.visible_seconds * 100)
        self.scrollbar.setRange(0, max(0, total - page))
        self.scrollbar.setPageStep(max(1, page))
        self.scrollbar.setSingleStep(50)

    def _on_scroll(self, value: int):
        self.waveform.set_start_pos(value / 100.0, emit=False)

    def _sync_scroll_from_view(self):
        self.scrollbar.blockSignals(True)
        self.scrollbar.setValue(int(self.waveform.start_pos * 100))
        self.scrollbar.blockSignals(False)

    # ── Reproducción ───────────────────────────────────────────────────
    def _toggle_play(self):
        if self.player.playing:
            self.player.stop()
            self.play_btn.setText("▶")
        else:
            self.player.play(self.waveform.playback_pos)
            self.play_btn.setText("❚❚")

    def _on_seek(self, seconds: float):
        self.waveform.playback_pos = seconds
        if self.player.playing:
            self.player.play(seconds)
        self.waveform.update()

    def _tick(self):
        if self.player.playing:
            self.waveform.set_playback_pos(self.player.position)
            self._sync_scroll_from_view()
        elif self.play_btn.text() != "▶":
            # Terminó solo al llegar al final.
            self.play_btn.setText("▶")

    # ── Agregar línea ──────────────────────────────────────────────────
    def _on_add_pressed(self):
        self._add_hold_fired = False
        self._add_hold_timer.start()

    def _on_add_released(self):
        # Si el temporizador ya disparó, el diálogo se abrió por mantener
        # presionado: no hacer nada más al soltar. Si no, fue un clic normal.
        if self._add_hold_timer.isActive():
            self._add_hold_timer.stop()
            if not self._add_hold_fired:
                self._add_line_blank()

    def _on_add_hold(self):
        self._add_hold_fired = True
        self._add_line_with_text()

    def _add_auto_format_chk(self, dlg: QInputDialog) -> QCheckBox:
        """Agrega el checkbox "Formato automático" a un diálogo de texto.

        Refleja y actualiza `self._auto_format`, así que la elección se
        mantiene entre diálogos mientras el editor esté abierto.
        """
        chk = QCheckBox(tr("Formato automático"), dlg)
        chk.setToolTip(
            tr("Al guardar, deja la primera letra de cada renglón en mayúscula\n"
               "y el resto en minúsculas. Desactívalo para conservar nombres\n"
               "propios y siglas tal como los escribiste.")
        )
        chk.setChecked(self._auto_format)
        chk.setStyleSheet(self._checkbox_css())
        chk.toggled.connect(lambda on: setattr(self, '_auto_format', on))
        # Va en el button box (a la izquierda de todo) porque el layout del
        # QInputDialog no admite filas extra sin desarmar su contenido.
        bbox = dlg.findChild(QDialogButtonBox)
        lay = bbox.layout() if bbox is not None else None
        if isinstance(lay, QBoxLayout):
            lay.insertWidget(0, chk)
            lay.insertSpacing(1, 24)
        return chk

    def _format_text(self, text: str) -> str:
        """Aplica el formato de oración salvo que el usuario lo haya desactivado.

        Desactivado sirve para letras con nombres propios o siglas, que el
        formato automático pasaría a minúsculas.
        """
        return sentence_case(text) if self._auto_format else text

    def _insert_line(self, text: str):
        """Inserta una línea con `text` en la posición del cursor y la selecciona."""
        self._push_undo()
        pos = self.waveform.playback_pos
        new_line = LyricLine(pos, wrap_lyric(self._format_text(text)))
        self.lines.append(new_line)
        self.lines.sort(key=lambda ln: ln.start)
        index = next(i for i, ln in enumerate(self.lines) if ln is new_line)
        self.waveform.select_single(index)

    def _add_line_blank(self):
        """Agrega una línea en blanco en el cursor, sin diálogo."""
        self._insert_line("")

    def _add_line_with_text(self):
        """Abre el diálogo de texto y agrega la línea en el cursor."""
        pos = self.waveform.playback_pos
        # Diálogo propio (no el estático) para poder darle la fuente de la
        # letra y el autowrap, igual que el de editar.
        dlg = QInputDialog(self)
        dlg.setOption(QInputDialog.InputDialogOption.UsePlainTextEditForTextInput, True)
        dlg.setWindowTitle(tr("Nueva línea"))
        dlg.setLabelText(tr("Texto (inicio en {pos:.3f}s)").format(pos=pos))
        editor = dlg.findChild(QPlainTextEdit)
        if editor is not None:
            editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
            editor.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
            editor.setMinimumWidth(360)
            editor.setStyleSheet(self._lyric_edit_css())
        self._add_auto_format_chk(dlg)
        if dlg.exec() != QInputDialog.DialogCode.Accepted:
            return
        self._insert_line(dlg.textValue())

    def _delete_line(self):
        """Elimina todas las líneas seleccionadas."""
        sel = sorted(i for i in self.waveform.selection if 0 <= i < len(self.lines))
        if not sel:
            return
        self._push_undo()
        for i in reversed(sel):
            del self.lines[i]
        self.waveform.clear_selection()

    def _can_merge(self) -> bool:
        """True si hay 2+ líneas seleccionadas y son contiguas."""
        sel = sorted(self.waveform.selection)
        return len(sel) >= 2 and sel == list(range(sel[0], sel[-1] + 1))

    def _merge_lines(self):
        """Une líneas contiguas seleccionadas en una sola.

        Conserva el timestamp de la primera; concatena los textos (sin tags,
        unidos por espacio) y vuelve a envolver con las etiquetas del .lrc.
        """
        if not self._can_merge():
            return
        self._push_undo()
        sel = sorted(self.waveform.selection)
        start = self.lines[sel[0]].start
        color = extract_color(self.lines[sel[0]].text)
        textos = [strip_tags(self.lines[i].text).strip() for i in sel]
        merged = ' '.join(t for t in textos if t)
        self.lines[sel[0]] = LyricLine(
            start, wrap_lyric(self._format_text(merged), color))
        for i in reversed(sel[1:]):
            del self.lines[i]
        self.waveform.select_single(sel[0])

    def _merge_shortcut(self):
        """Ctrl+A. Con el foco en un campo de texto (buscador, spinbox)
        delega en el "seleccionar todo" nativo del campo."""
        w = self.focusWidget()
        if isinstance(w, QLineEdit):
            w.selectAll()
            return
        self._merge_lines()

    def _update_merge_state(self):
        self.merge_btn.setEnabled(self._can_merge())

    def _apply_color(self, color: str | None):
        """Asigna (o quita) el color a todas las líneas seleccionadas.

        Toggle: si todas las líneas seleccionadas ya tienen ese color, se
        vuelve al color por defecto (None).
        """
        sel = sorted(i for i in self.waveform.selection if 0 <= i < len(self.lines))
        if not sel:
            return
        self._push_undo()
        if color is not None and all(
            extract_color(self.lines[i].text) == color for i in sel
        ):
            color = None
        for i in sel:
            clean = strip_tags(self.lines[i].text)
            self.lines[i].text = wrap_lyric(clean, color)
        self.waveform.update()

    def _sync_group_drag_scope(self, from_cursor: bool):
        """Propaga el alcance del checkbox al arrastre grupal con Ctrl."""
        self.waveform.group_drag_from_line = from_cursor

    def _shift_all(self, delta: float):
        """Adelanta (+) o retrasa (−) líneas el offset elegido.

        Con "Desde el cursor" marcado, afecta únicamente las líneas
        cuyo inicio es >= la posición del cursor de reproducción.
        """
        self._push_undo()
        dur = self.audio.duration
        threshold = (self.waveform.playback_pos
                     if self.from_cursor_chk.isChecked() else -1.0)
        for line in self.lines:
            if line.start >= threshold:
                line.start = max(0.0, min(dur, line.start + delta))
        self.waveform.update()
        # Sacar el foco del spinbox de offset: si no, la barra espaciadora
        # seguiría editando su valor en vez de reanudar la reproducción.
        self.waveform.setFocus()

    # ── Buscador ───────────────────────────────────────────────────────
    def _focus_search(self):
        """Lleva el foco a la caja de búsqueda y selecciona su texto (Ctrl+F)."""
        self.search_box.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search_box.selectAll()

    def _on_search_text_changed(self, text: str):
        # Texto nuevo: reinicia el ciclo y limpia el estado rojo.
        self._search_index = -1
        self.search_box.setStyleSheet(self._SEARCH_NORMAL)
        # Anterior/Siguiente solo con texto en el buscador.
        has_text = bool(text.strip())
        self.search_prev_btn.setEnabled(has_text)
        self.search_next_btn.setEnabled(has_text)

    def _search_next(self):
        """Salta al siguiente registro que contenga el texto, en bucle.

        Sin coincidencias → caja roja.
        """
        term = fold_text(self.search_box.text().strip())
        n = len(self.lines)
        if not term:
            self._nav_line(1)
            return
        if n == 0:
            self.search_box.setStyleSheet(self._SEARCH_RED)
            return
        for offset in range(1, n + 1):
            i = (self._search_index + offset) % n
            if term in fold_text(strip_tags(self.lines[i].text).replace('\n', ' ')):
                self._search_index = i
                self.search_box.setStyleSheet(self._SEARCH_NORMAL)
                self._goto_line(i)
                return
        self.search_box.setStyleSheet(self._SEARCH_RED)

    def _search_prev(self):
        """Salta al registro coincidente anterior, en bucle. Sin texto: nada."""
        term = fold_text(self.search_box.text().strip())
        n = len(self.lines)
        if not term:
            self._nav_line(-1)
            return
        if n == 0:
            self.search_box.setStyleSheet(self._SEARCH_RED)
            return
        base = self._search_index if self._search_index >= 0 else 0
        for offset in range(1, n + 1):
            i = (base - offset) % n
            if term in fold_text(strip_tags(self.lines[i].text).replace('\n', ' ')):
                self._search_index = i
                self.search_box.setStyleSheet(self._SEARCH_NORMAL)
                self._goto_line(i)
                return
        self.search_box.setStyleSheet(self._SEARCH_RED)

    def _nav_line(self, step: int):
        """Sin texto en buscador: Ctrl+←/→ mueve a la línea anterior/siguiente."""
        n = len(self.lines)
        if n == 0:
            return
        cur = self.waveform.selected
        i = 0 if cur < 0 else (cur + step) % n
        self._goto_line(i)

    def _nav_select(self, step: int):
        """Ctrl+Shift+←/→: extiende/reduce la selección desde el ancla."""
        n = len(self.lines)
        if n == 0:
            return
        wf = self.waveform
        if wf._anchor < 0:
            wf._anchor = wf.selected if wf.selected >= 0 else 0
        cur = wf.selected if wf.selected >= 0 else wf._anchor
        i = max(0, min(n - 1, cur + step))
        self._select_to(i)

    def _nav_select_edge(self, index: int):
        """Ctrl+Shift+Home/End: extiende/reduce la selección hasta el borde."""
        if not self.lines:
            return
        wf = self.waveform
        if wf._anchor < 0:
            wf._anchor = wf.selected if wf.selected >= 0 else 0
        self._select_to(index)

    def _select_to(self, i: int):
        """Fija la selección como rango [ancla, i] y mueve el cursor a `i`."""
        wf = self.waveform
        lo, hi = sorted((wf._anchor, i))
        wf.selection = set(range(lo, hi + 1))
        wf.selected = i
        wf.line_selected.emit(i)
        wf.selection_changed.emit()
        line = self.lines[i]
        wf.playback_pos = line.start
        wf.set_start_pos(line.start - wf.visible_seconds / 2)
        if self.player.playing:
            self.player.play(line.start)
        wf.update()
        wf.setFocus()

    def _goto_start(self):
        """Mueve el cursor de reproducción al inicio de la pista."""
        self._move_cursor_to(0.0)

    def _goto_end(self):
        """Mueve el cursor a la última línea de la letra (o al final si no hay)."""
        if self.lines:
            last = max(range(len(self.lines)), key=lambda i: self.lines[i].start)
            self._goto_line(last)
        else:
            self._move_cursor_to(self.audio.duration)

    def _move_cursor_to(self, pos: float):
        """Coloca el cursor en `pos`, reencuadra la vista y reanuda el seek."""
        pos = max(0.0, min(self.audio.duration, pos))
        self.waveform.playback_pos = pos
        self.waveform.set_start_pos(pos - self.waveform.visible_seconds / 2)
        if self.player.playing:
            self.player.play(pos)
        self.waveform.update()
        # Foco a la waveform: que la barra espaciadora reproduzca de inmediato.
        self.waveform.setFocus()

    def _goto_line(self, index: int):
        """Selecciona la línea, mueve el cursor y centra la vista en ella."""
        line = self.lines[index]
        self.waveform.select_single(index)
        self.waveform.playback_pos = line.start
        self.waveform.set_start_pos(line.start - self.waveform.visible_seconds / 2)
        if self.player.playing:
            self.player.play(line.start)
        self.waveform.update()
        # Foco a la waveform: que la barra espaciadora reproduzca de inmediato.
        self.waveform.setFocus()

    # ── Ayuda ──────────────────────────────────────────────────────────
    @staticmethod
    def _help_html() -> str:
        rows = []
        for section, items in EDITOR_HELP:
            rows.append(
                f'<tr><td colspan="2" style="color:#F88FFF; font-weight:bold;'
                f' padding-top:10px;">{tr(section)}</td></tr>'
            )
            rows += [
                f'<tr><td style="color:#fff; padding-right:14px; white-space:nowrap;">'
                f'{tr(keys)}</td><td style="color:#c8ccd0;">{tr(desc)}</td></tr>'
                for keys, desc in items
            ]
        return f'<table cellspacing="0" cellpadding="3">{"".join(rows)}</table>'

    def _show_help(self):
        """Modal con todos los atajos y gestos del editor (botón "?")."""
        dlg = BaseDialog(self, tr("Atajos y opciones del editor"), (560, 600))
        view = QTextEdit()
        view.setReadOnly(True)
        view.setHtml(self._help_html())
        view.setStyleSheet(
            "QTextEdit { background: rgba(0,0,0,0.8); border: 0; font-size: 13px; }"
        )
        dlg.main_layout.addWidget(view)
        dlg.exec()
        self.waveform.setFocus()

    # ── Teclado ────────────────────────────────────────────────────────
    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            self._toggle_play()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Delete:
            self._delete_line()
            event.accept()
            return
        super().keyPressEvent(event)

    # ── Edición de texto ───────────────────────────────────────────────
    def _edit_text(self, index: int):
        if not (0 <= index < len(self.lines)):
            return
        was_playing = self.player.playing
        if was_playing:
            self.player.stop()
            self.play_btn.setText("▶")
        # Mostrar texto limpio (sin tags); reenvolver con tags al confirmar.
        rows = split_rows(self.lines[index].text)
        clean = '\n'.join(t for t, _ in rows)

        # Diálogo multilínea propio para poder forzar el autowrap: el texto
        # largo se ajusta al ancho de la caja en vez de salirse en una sola
        # línea horizontal.
        dlg = QInputDialog(self)
        dlg.setOption(QInputDialog.InputDialogOption.UsePlainTextEditForTextInput, True)
        dlg.setWindowTitle(tr("Editar texto"))
        dlg.setLabelText(tr("Línea #{n}").format(n=index + 1))
        dlg.setTextValue(clean)
        editor = dlg.findChild(QPlainTextEdit)
        if editor is not None:
            editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
            editor.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
            editor.setMinimumWidth(360)
            editor.setStyleSheet(self._lyric_edit_css())

        bbox = dlg.findChild(QDialogButtonBox)

        # Botones de color (azul/blanco/rojo): colorean EL RENGLÓN donde está
        # el cursor (o los renglones de la selección), como toggle — repetir
        # el color activo regresa al color por defecto. El color se guarda
        # como formato del bloque en el documento y se lee al aceptar; una
        # línea de un solo renglón se comporta igual que antes.
        color_btns: dict[str, QPushButton] = {}
        # Lector del color de un bloque; se asigna adentro del if para que el
        # guardado (y el checker) sepan si la sección de colores se construyó.
        block_color_fn = None
        if bbox is not None and editor is not None:
            doc = editor.document()
            assert doc is not None

            def _apply_block_color(block_number: int, cname: str | None):
                block = doc.findBlockByNumber(block_number)
                if not block.isValid():
                    return
                fmt = QTextCharFormat()
                fmt.setForeground(QColor(
                    LYRIC_COLORS[cname] if cname else DEFAULT_LYRIC_HEX))
                cur = QTextCursor(block)
                cur.movePosition(QTextCursor.MoveOperation.EndOfBlock,
                                 QTextCursor.MoveMode.KeepAnchor)
                cur.mergeCharFormat(fmt)
                # También el formato del bloque: lo que se teclee en un
                # renglón vacío sale ya con su color.
                cur.mergeBlockCharFormat(fmt)

            def _block_color(block) -> str | None:
                cur = QTextCursor(block)
                if block.length() > 1:
                    cur.movePosition(QTextCursor.MoveOperation.NextCharacter,
                                     QTextCursor.MoveMode.KeepAnchor)
                hexv = cur.charFormat().foreground().color().name()
                return _hex_to_color_name(hexv)

            block_color_fn = _block_color

            def _btn_states():
                active = _block_color(editor.textCursor().block())
                for cname, btn in color_btns.items():
                    btn.setStyleSheet(
                        _color_btn_css(LYRIC_COLORS[cname], cname == active)
                    )

            def _toggle(c):
                cur = editor.textCursor()
                first = doc.findBlock(cur.selectionStart()).blockNumber()
                last = doc.findBlock(cur.selectionEnd()).blockNumber()
                nums = range(first, last + 1)
                # Toggle: si todos los renglones ya tienen ese color → default.
                all_c = all(
                    _block_color(doc.findBlockByNumber(b)) == c for b in nums
                )
                for b in nums:
                    _apply_block_color(b, None if all_c else c)
                _btn_states()

            for cname in ("azul", "blanco", "rojo"):
                b = bbox.addButton("", QDialogButtonBox.ButtonRole.ActionRole)
                if b is not None:
                    b.setFixedSize(22, 22)
                    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    b.setToolTip(tr(LYRIC_COLOR_TIPS[cname]))
                    b.clicked.connect(lambda _=False, c=cname: _toggle(c))
                    color_btns[cname] = b

            # Pintar los colores existentes por renglón y reflejar el del
            # cursor en los botones al moverse.
            for i, (_, cname) in enumerate(rows):
                if cname is not None:
                    _apply_block_color(i, cname)
            editor.cursorPositionChanged.connect(_btn_states)
            _btn_states()

        # Botón "Separar línea": parte el texto en el cursor. Lo de antes
        # queda en la línea actual; lo de después forma una línea nueva con
        # timestamp en la posición del cursor de reproducción.
        split = {"do": False, "after": ""}
        if bbox is not None and editor is not None:
            split_btn = bbox.addButton(
                tr("Separar línea"), QDialogButtonBox.ButtonRole.ActionRole,
            )

            def _do_split():
                pos = editor.textCursor().position()
                # La línea nueva hereda el color del renglón donde se corta
                # (los colores por renglón del resto no viajan al split).
                split["color"] = _block_color(editor.textCursor().block())
                full = editor.toPlainText()
                # Trim de espacios sobrantes en ambos lados del corte.
                split["after"] = full[pos:].strip()
                editor.setPlainText(full[:pos].strip())
                split["do"] = True
                dlg.accept()

            if split_btn is not None:
                split_btn.clicked.connect(_do_split)
                split_btn.setToolTip(tr("Separar línea en el cursor (Ctrl+D)"))

            # Atajo Ctrl+D solo dentro de este diálogo: con parent `dlg` y
            # contexto WindowShortcut se destruye al cerrar y no interfiere
            # con el Ctrl+D de la ventana principal (abrir diálogo de split).
            QShortcut(QKeySequence("Ctrl+D"), dlg).activated.connect(_do_split)

        # Cosmética del button box: checkbox de formato, label "Color:" antes de
        # las muestras y un espacio que separe la sección de color de "Separar
        # línea". Se hace al final porque cada addButton re-arma el layout y
        # borraría los insertos.
        self._add_auto_format_chk(dlg)
        if bbox is not None and color_btns:
            lay = bbox.layout()
            # El layout del button box es un QBoxLayout; el isinstance además
            # le da al checker el tipo con insertWidget/insertSpacing.
            if isinstance(lay, QBoxLayout):
                idx = lay.indexOf(color_btns["azul"])
                if idx >= 0:
                    lbl = QLabel(tr("Color:"))
                    lbl.setStyleSheet("color:#cfcfe0; background:transparent;")
                    lay.insertWidget(idx, lbl)
                bidx = lay.indexOf(color_btns["rojo"])
                if bidx >= 0:
                    lay.insertSpacing(bidx + 1, 24)

        if dlg.exec():
            self._push_undo()
            if editor is not None and block_color_fn is not None:
                # Releer texto y color renglón por renglón del documento.
                doc = editor.document()
                assert doc is not None
                new_rows = []
                block = doc.firstBlock()
                while block.isValid():
                    new_rows.append((self._format_text(block.text()),
                                     block_color_fn(block)))
                    block = block.next()
                self.lines[index].text = join_rows(new_rows)
            else:
                self.lines[index].text = wrap_lyric(
                    self._format_text(dlg.textValue()))
            if split["do"]:
                self.lines.append(
                    LyricLine(self.waveform.playback_pos,
                              wrap_lyric(self._format_text(split["after"]),
                                         split.get("color")))
                )
                self.lines.sort(key=lambda ln: ln.start)
            self.waveform.update()

    # ── Deshacer / Rehacer ─────────────────────────────────────────────
    def _copy_lines(self) -> list[LyricLine]:
        return [LyricLine(ln.start, ln.text) for ln in self.lines]

    def _push_undo(self):
        """Guarda una copia de las líneas antes de una mutación.

        Toda mutación nueva invalida el historial de rehacer (igual que en
        cualquier editor: tras deshacer y editar, ya no hay qué rehacer).
        """
        self._undo_stack.append(self._copy_lines())
        if len(self._undo_stack) > UNDO_MAX:
            del self._undo_stack[0]
        self._redo_stack.clear()

    def _restore_from(self, source: list, target: list) -> None:
        """Restaura el último snapshot de `source` distinto al actual,
        empujando el estado vigente a `target` (deshacer↔rehacer).

        Los snapshots iguales al estado actual (p. ej. agarrar un borde sin
        moverlo) se descartan para que cada atajo produzca un cambio
        visible. Restaura in-place: waveform.lines es la misma lista.
        """
        while source:
            snap = source.pop()
            if snap != self.lines:
                target.append(self._copy_lines())
                self.lines[:] = snap
                # Los índices seleccionados pueden ya no existir; limpiar
                # también refresca el estado del botón Unir.
                self.waveform.clear_selection()
                self.waveform.update()
                break

    def _undo(self):
        """Ctrl+Z. Con el foco en un campo de texto (buscador, spinbox)
        delega en el undo nativo del campo."""
        w = self.focusWidget()
        if isinstance(w, QLineEdit):
            w.undo()
            return
        self._restore_from(self._undo_stack, self._redo_stack)

    def _redo(self):
        """Ctrl+Shift+Z / Ctrl+Y. Misma delegación que _undo."""
        w = self.focusWidget()
        if isinstance(w, QLineEdit):
            w.redo()
            return
        self._restore_from(self._redo_stack, self._undo_stack)

    # ── Detección de cambios ───────────────────────────────────────────
    def _snapshot(self):
        return [(round(ln.start, 3), ln.text) for ln in self.lines]

    def _has_changes(self) -> bool:
        return self._snapshot() != self._original

    # ── Guardar ────────────────────────────────────────────────────────
    def _save(self):
        if not self._has_changes():
            # Nada que guardar: cierra sin pedir nada.
            self.accept()
            return
        resp = styled_message_box(
            self, tr("Guardar"), tr("¿Guardar los cambios en las letras?"),
            QMessageBox.Icon.Question,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if resp != QMessageBox.StandardButton.Yes:
            return  # seguir editando
        try:
            write_lrc(self._lrc_path, self.lines)
            self.saved = True
            self.accept()
        except Exception as e:
            styled_message_box(
                self, tr("Error"), tr("No se pudo guardar: {error}").format(error=e),
            )

    # ── Cierre ─────────────────────────────────────────────────────────
    def closeEvent(self, event):
        self._timer.stop()
        self.player.stop()
        super().closeEvent(event)

    def accept(self):
        # accept() no dispara closeEvent: detener aquí el audio y el timer
        # para que la reproducción no siga tras cerrar al guardar.
        self._timer.stop()
        self.player.stop()
        super().accept()

    def reject(self):
        if self._has_changes():
            resp = styled_message_box(
                self, tr("Cancelar"), tr("Hay cambios sin guardar. ¿Descartarlos?"),
                QMessageBox.Icon.Warning,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if resp != QMessageBox.StandardButton.Yes:
                return  # seguir editando
        self._timer.stop()
        self.player.stop()
        super().reject()

    # ── Redimensionado (frameless) ─────────────────────────────────────
    def _create_grips(self):
        positions = ("top", "bottom", "left", "right",
                     "top_left", "top_right", "bottom_left", "bottom_right")
        self._grips = {pos: SizeGrip(self, pos) for pos in positions}
        self._position_grips()

    def _position_grips(self):
        w, h, s = self.width(), self.height(), 8
        coords = {
            "top": ((w - s) // 2, 0),
            "bottom": ((w - s) // 2, h - s),
            "left": (0, (h - s) // 2),
            "right": (w - s, (h - s) // 2),
            "top_left": (0, 0),
            "top_right": (w - s, 0),
            "bottom_left": (0, h - s),
            "bottom_right": (w - s, h - s),
        }
        for pos, grip in self._grips.items():
            grip.move(*coords[pos])
            grip.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'scrollbar'):
            self._refresh_scroll_range()
            self._sync_scroll_from_view()
        if hasattr(self, '_grips'):
            self._position_grips()
