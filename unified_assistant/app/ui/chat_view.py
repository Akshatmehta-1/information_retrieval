"""Modern main assistant workspace with structured result cards, citations, and voice bar."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.ui.theme import COLORS, status_badge_style

_STATUS_KEYS = {"status", "payment status", "severity", "state"}


class ChatViewWidget(QWidget):
    """Main conversational workspace with structured result cards and bottom input bar."""

    send_requested = Signal(str)
    mic_clicked = Signal()
    stop_speech_clicked = Signal()
    mute_toggled = Signal(bool)
    replay_clicked = Signal()

    def __init__(self, voice_enabled: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._voice_enabled = voice_enabled
        self._empty_state: QFrame | None = None
        self._loading_card: QFrame | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Header
        header_col = QVBoxLayout()
        header_col.setSpacing(2)
        title = QLabel("Unified Assistant")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Search across your connected information")
        subtitle.setObjectName("PageSubtitle")
        header_col.addWidget(title)
        header_col.addWidget(subtitle)
        root.addLayout(header_col)

        # Scrollable conversation area
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._messages_container = QWidget()
        self._messages_layout = QVBoxLayout(self._messages_container)
        self._messages_layout.setContentsMargins(0, 0, 6, 0)
        self._messages_layout.setSpacing(12)
        self._messages_layout.addStretch(1)
        self._scroll.setWidget(self._messages_container)
        root.addWidget(self._scroll, stretch=1)

        self._show_empty_state()

        # Voice status banner
        self.voice_status = QLabel("")
        self.voice_status.setVisible(False)
        root.addWidget(self.voice_status)

        # Bottom input bar
        input_box = QFrame()
        input_box.setObjectName("InputBarContainer")
        input_row = QHBoxLayout(input_box)
        input_row.setContentsMargins(12, 8, 10, 8)
        input_row.setSpacing(8)

        self.query_input = QLineEdit()
        self.query_input.setObjectName("ChatInput")
        self.query_input.setPlaceholderText("Ask a question across Gmail, Excel, or WhatsApp...")
        self.query_input.returnPressed.connect(self._emit_send)
        input_row.addWidget(self.query_input, stretch=1)

        self.mic_btn = QPushButton("Mic")
        self.mic_btn.setEnabled(self._voice_enabled)
        self.mic_btn.setToolTip("Push-to-talk: click to start recording, click again to stop.")
        self.mic_btn.clicked.connect(self.mic_clicked.emit)
        input_row.addWidget(self.mic_btn)

        self.stop_speech_btn = QPushButton("Stop")
        self.stop_speech_btn.setEnabled(self._voice_enabled)
        self.stop_speech_btn.clicked.connect(self.stop_speech_clicked.emit)
        input_row.addWidget(self.stop_speech_btn)

        self.mute_btn = QPushButton("Mute")
        self.mute_btn.setCheckable(True)
        self.mute_btn.setEnabled(self._voice_enabled)
        self.mute_btn.toggled.connect(self.mute_toggled.emit)
        input_row.addWidget(self.mute_btn)

        self.replay_btn = QPushButton("Replay")
        self.replay_btn.setEnabled(self._voice_enabled)
        self.replay_btn.clicked.connect(self.replay_clicked.emit)
        input_row.addWidget(self.replay_btn)

        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("PrimaryButton")
        self.send_btn.clicked.connect(self._emit_send)
        input_row.addWidget(self.send_btn)

        root.addWidget(input_box)

    def _emit_send(self) -> None:
        text = self.query_input.text().strip()
        if not text or not self.send_btn.isEnabled():
            return
        self.query_input.clear()
        self.send_requested.emit(text)

    def _show_empty_state(self) -> None:
        card = QFrame()
        card.setObjectName("SubtleCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(6)
        hdr = QLabel("<b>Ready when you are</b>")
        hdr.setStyleSheet(f"color: {COLORS['text_primary']}; font-size: 14px;")
        body = QLabel(
            "Connect Gmail or add an Excel folder from the sidebar, then ask a question below "
            "(for example: <i>\"What is the status of the Tracker project in Excel?\"</i>)."
        )
        body.setWordWrap(True)
        body.setStyleSheet(f"color: {COLORS['text_secondary']};")
        layout.addWidget(hdr)
        layout.addWidget(body)
        self._empty_state = card
        self._insert_widget(card)

    def _clear_empty_state(self) -> None:
        if self._empty_state is not None:
            self._empty_state.deleteLater()
            self._empty_state = None

    def _insert_widget(self, widget: QWidget) -> None:
        idx = max(0, self._messages_layout.count() - 1)
        self._messages_layout.insertWidget(idx, widget)
        QTimer.singleShot(30, self._scroll_to_bottom)

    def _scroll_to_bottom(self) -> None:
        bar = self._scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def set_loading(self, loading: bool) -> None:
        """Toggle loading state and Send button availability."""
        self.send_btn.setEnabled(not loading)
        if loading and self._loading_card is None:
            card = QFrame()
            card.setObjectName("SubtleCard")
            lay = QHBoxLayout(card)
            lay.setContentsMargins(14, 10, 14, 10)
            lbl = QLabel("Searching your connected sources...")
            lbl.setStyleSheet(f"color: {COLORS['text_muted']}; font-style: italic;")
            lay.addWidget(lbl)
            self._loading_card = card
            self._insert_widget(card)
        elif not loading and self._loading_card is not None:
            self._loading_card.deleteLater()
            self._loading_card = None

    def add_user_message(self, text: str) -> None:
        self._clear_empty_state()
        card = QFrame()
        card.setStyleSheet(
            f"background-color: {COLORS['accent_soft']}; border: 1px solid #c7d2fe; border-radius: 10px;"
        )
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(2)
        who = QLabel("You")
        who.setStyleSheet(f"color: {COLORS['accent']}; font-weight: 700; font-size: 11px;")
        msg = QLabel(text)
        msg.setWordWrap(True)
        msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(who)
        lay.addWidget(msg)
        self._insert_widget(card)

    def add_system_message(self, text: str, is_error: bool = False) -> None:
        self._clear_empty_state()
        card = QFrame()
        bg = COLORS["danger_bg"] if is_error else COLORS["bg_subtle"]
        fg = COLORS["danger_fg"] if is_error else COLORS["text_secondary"]
        border = "#fecaca" if is_error else COLORS["border"]
        card.setStyleSheet(f"background-color: {bg}; border: 1px solid {border}; border-radius: 8px;")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 8, 12, 8)
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        lbl.setStyleSheet(f"color: {fg}; font-size: 12px;")
        lay.addWidget(lbl)
        self._insert_widget(card)

    def add_assistant_response(self, data: dict[str, Any]) -> None:
        """Render a structured assistant card with result sub-cards and organized citations."""
        self._clear_empty_state()
        answer = str(data.get("answer", "")).strip()
        sources = data.get("sources", []) or []
        unavailable = data.get("unavailable_sources", []) or []

        outer = QFrame()
        outer.setObjectName("SubtleCard")
        lay = QVBoxLayout(outer)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hdr = QLabel("Assistant")
        hdr.setStyleSheet(f"color: {COLORS['success_fg']}; font-weight: 700; font-size: 12px;")
        lay.addWidget(hdr)

        # Parse structured '• ...' blocks into clean result cards
        intro_lines, blocks = self._split_answer_blocks(answer)
        if intro_lines:
            intro = QLabel("\n".join(intro_lines))
            intro.setWordWrap(True)
            intro.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lay.addWidget(intro)

        for title_line, kv_pairs, extra_lines in blocks:
            lay.addWidget(self._build_result_card(title_line, kv_pairs, extra_lines))

        if sources:
            lay.addWidget(self._build_sources_section(sources))

        if unavailable:
            unavail_lbl = QLabel("Unavailable / pending: " + ", ".join(str(u) for u in unavailable))
            unavail_lbl.setWordWrap(True)
            unavail_lbl.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 11px;")
            lay.addWidget(unavail_lbl)

        self._insert_widget(outer)

    @staticmethod
    def _split_answer_blocks(answer: str) -> tuple[list[str], list[tuple[str, list[tuple[str, str]], list[str]]]]:
        intro: list[str] = []
        blocks: list[tuple[str, list[tuple[str, str]], list[str]]] = []
        current_title: str | None = None
        current_kv: list[tuple[str, str]] = []
        current_extra: list[str] = []

        for raw in answer.splitlines():
            stripped = raw.strip()
            if not stripped:
                continue
            if stripped.startswith("• "):
                if current_title is not None:
                    blocks.append((current_title, current_kv, current_extra))
                current_title = stripped[2:].strip()
                current_kv = []
                current_extra = []
            elif current_title is not None and raw.startswith("    - ") and ":" in stripped:
                k, v = stripped[2:].split(":", 1)
                current_kv.append((k.strip(), v.strip()))
            elif current_title is not None:
                current_extra.append(stripped)
            else:
                intro.append(stripped)

        if current_title is not None:
            blocks.append((current_title, current_kv, current_extra))
        return intro, blocks

    @staticmethod
    def _build_result_card(
        title_line: str,
        kv_pairs: list[tuple[str, str]],
        extra_lines: list[str],
    ) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)

        title_lbl = QLabel(f"<b>{title_line}</b>")
        title_lbl.setWordWrap(True)
        title_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(title_lbl)

        if kv_pairs:
            grid = QGridLayout()
            grid.setHorizontalSpacing(14)
            grid.setVerticalSpacing(4)
            for row_idx, (k, v) in enumerate(kv_pairs):
                k_lbl = QLabel(f"{k}:")
                k_lbl.setStyleSheet(f"color: {COLORS['text_muted']}; font-weight: 600;")
                k_lbl.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
                grid.addWidget(k_lbl, row_idx, 0)

                v_lbl = QLabel(v)
                v_lbl.setWordWrap(True)
                v_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                if k.lower() in _STATUS_KEYS:
                    v_lbl.setStyleSheet(status_badge_style(v))
                    v_lbl.setSizePolicy(v_lbl.sizePolicy().horizontalPolicy(), v_lbl.sizePolicy().verticalPolicy())
                grid.addWidget(v_lbl, row_idx, 1)
            grid.setColumnStretch(1, 1)
            lay.addLayout(grid)

        for line in extra_lines:
            lbl = QLabel(line)
            lbl.setWordWrap(True)
            lbl.setStyleSheet(f"color: {COLORS['text_secondary']};")
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lay.addWidget(lbl)

        return card

    @staticmethod
    def _build_sources_section(sources: list[dict[str, Any]]) -> QFrame:
        box = QFrame()
        box.setStyleSheet(
            f"background-color: {COLORS['bg_card']}; border: 1px solid {COLORS['border']}; border-radius: 8px;"
        )
        lay = QVBoxLayout(box)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(4)

        hdr = QLabel("<b>Sources</b>")
        hdr.setStyleSheet(f"color: {COLORS['accent']}; font-size: 11px;")
        lay.addWidget(hdr)

        excel_groups: dict[str, list[str]] = {}
        other_lines: list[str] = []
        for s in sources:
            src_type = str(s.get("source", "")).upper()
            loc = str(s.get("location", ""))
            if src_type == "EXCEL" and " | " in loc:
                parts = [p.strip() for p in loc.split("|")]
                if len(parts) >= 3:
                    key = f"{parts[0]} › {parts[1]}"
                    excel_groups.setdefault(key, []).append(parts[2])
                    continue
            ts = str(s.get("timestamp", ""))[:10]
            when = f" ({ts})" if ts else ""
            other_lines.append(f"[{src_type}] {loc}{when}")

        for key, rows in excel_groups.items():
            lbl = QLabel(f"• [EXCEL] {key} › {', '.join(rows)}")
            lbl.setWordWrap(True)
            lbl.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12px;")
            lay.addWidget(lbl)
        for line in other_lines:
            lbl = QLabel(f"• {line}")
            lbl.setWordWrap(True)
            lbl.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12px;")
            lay.addWidget(lbl)

        return box
