"""Modern left sidebar with navigation, source status cards, and preserved actions."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.ui.theme import COLORS, status_badge_style


class SidebarWidget(QFrame):
    """Left navigation and connected-sources sidebar."""

    nav_changed = Signal(str)
    refresh_clicked = Signal()
    add_folder_clicked = Signal()
    scan_excel_clicked = Signal()
    connect_gmail_clicked = Signal()
    disconnect_gmail_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setMinimumWidth(260)
        self.setMaximumWidth(320)

        self._source_widgets: dict[str, tuple[QLabel, QLabel]] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # App Logo + Title
        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        logo = QLabel("UA")
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setFixedSize(32, 32)
        logo.setStyleSheet(
            f"background-color: {COLORS['accent']}; color: #ffffff; "
            "border-radius: 8px; font-weight: 700; font-size: 13px;"
        )
        brand_row.addWidget(logo)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        title = QLabel("Unified Assistant")
        title.setObjectName("AppTitle")
        self.backend_badge = QLabel("Backend: Checking...")
        self.backend_badge.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 11px;")
        title_col.addWidget(title)
        title_col.addWidget(self.backend_badge)
        brand_row.addLayout(title_col, stretch=1)
        root.addLayout(brand_row)

        # Navigation
        self._nav_assistant = QPushButton("  Assistant")
        self._nav_assistant.setObjectName("NavButton")
        self._nav_assistant.clicked.connect(lambda: self._select_nav("assistant"))

        self._nav_settings = QPushButton("  Settings")
        self._nav_settings.setObjectName("NavButton")
        self._nav_settings.clicked.connect(lambda: self._select_nav("settings"))

        root.addWidget(self._nav_assistant)
        root.addWidget(self._nav_settings)
        self.set_active_nav("assistant")

        # Connected Sources Header
        sources_hdr = QLabel("CONNECTED SOURCES")
        sources_hdr.setObjectName("SectionHeader")
        root.addWidget(sources_hdr)

        # Scrollable Source Cards
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll_body = QWidget()
        scroll_body.setStyleSheet("background-color: transparent;")
        self._sources_layout = QVBoxLayout(scroll_body)
        self._sources_layout.setContentsMargins(0, 0, 0, 0)
        self._sources_layout.setSpacing(8)
        self._sources_layout.addStretch(1)
        scroll.setWidget(scroll_body)
        root.addWidget(scroll, stretch=1)

        # Preserved Actions
        actions_hdr = QLabel("ACTIONS")
        actions_hdr.setObjectName("SectionHeader")
        root.addWidget(actions_hdr)

        for label, sig in [
            ("Refresh Status", self.refresh_clicked),
            ("Add Excel Folder", self.add_folder_clicked),
            ("Scan Excel Files", self.scan_excel_clicked),
            ("Connect Gmail", self.connect_gmail_clicked),
            ("Disconnect Gmail", self.disconnect_gmail_clicked),
        ]:
            btn = QPushButton(label)
            btn.clicked.connect(sig.emit)
            root.addWidget(btn)

    def _select_nav(self, page: str) -> None:
        self.set_active_nav(page)
        self.nav_changed.emit(page)

    def set_active_nav(self, page: str) -> None:
        """Highlight the active navigation button."""
        for key, btn in (("assistant", self._nav_assistant), ("settings", self._nav_settings)):
            btn.setProperty("active", key == page)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def update_sources(self, data: dict[str, Any]) -> None:
        """Render live status cards from GET /status."""
        ro = "Read-Only" if data.get("read_only_mode") else "Unknown"
        self.backend_badge.setText(f"Online · {ro}")
        self.backend_badge.setStyleSheet(f"color: {COLORS['success_fg']}; font-size: 11px; font-weight: 600;")

        # Clear existing cards (keep trailing stretch)
        while self._sources_layout.count() > 1:
            item = self._sources_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for src in data.get("sources", []):
            name = str(src.get("name", ""))
            status = str(src.get("status", ""))
            detail = str(src.get("detail", ""))

            card = QFrame()
            card.setObjectName("Card")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(10, 8, 10, 8)
            card_layout.setSpacing(4)

            top_row = QHBoxLayout()
            name_lbl = QLabel(f"<b>{name}</b>")
            badge_lbl = QLabel(status.replace("_", " ").title())
            badge_lbl.setStyleSheet(status_badge_style(status))
            top_row.addWidget(name_lbl, stretch=1)
            top_row.addWidget(badge_lbl)
            card_layout.addLayout(top_row)

            detail_lbl = QLabel(detail)
            detail_lbl.setWordWrap(True)
            detail_lbl.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 11px;")
            card_layout.addWidget(detail_lbl)

            self._sources_layout.insertWidget(self._sources_layout.count() - 1, card)

    def set_offline(self, error: str) -> None:
        """Display offline state when backend cannot be reached."""
        self.backend_badge.setText("Offline")
        self.backend_badge.setStyleSheet(f"color: {COLORS['danger_fg']}; font-size: 11px; font-weight: 600;")
        while self._sources_layout.count() > 1:
            item = self._sources_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        err_lbl = QLabel(f"Could not reach backend:\n{error}")
        err_lbl.setWordWrap(True)
        err_lbl.setStyleSheet(f"color: {COLORS['danger_fg']}; font-size: 12px;")
        self._sources_layout.insertWidget(0, err_lbl)
