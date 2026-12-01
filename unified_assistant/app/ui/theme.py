"""Centralized light-theme design system (QSS) for the Unified Assistant PySide6 UI."""

COLORS = {
    "bg_app": "#ffffff",
    "bg_sidebar": "#f6f7f9",
    "bg_card": "#ffffff",
    "bg_subtle": "#f9fafb",
    "border": "#e5e7eb",
    "border_strong": "#d1d5db",
    "text_primary": "#111827",
    "text_secondary": "#4b5563",
    "text_muted": "#6b7280",
    "accent": "#4f46e5",
    "accent_hover": "#4338ca",
    "accent_soft": "#eef2ff",
    "success_bg": "#ecfdf5",
    "success_fg": "#047857",
    "info_bg": "#eff6ff",
    "info_fg": "#1d4ed8",
    "warn_bg": "#fffbeb",
    "warn_fg": "#b45309",
    "danger_bg": "#fef2f2",
    "danger_fg": "#b91c1c",
    "muted_bg": "#f3f4f6",
    "muted_fg": "#4b5563",
}

APP_STYLESHEET = f"""
QMainWindow, QWidget {{
    background-color: {COLORS['bg_app']};
    color: {COLORS['text_primary']};
    font-family: "Segoe UI", "Inter", Arial, sans-serif;
    font-size: 13px;
}}

QFrame#Sidebar {{
    background-color: {COLORS['bg_sidebar']};
    border-right: 1px solid {COLORS['border']};
}}

QFrame#Card {{
    background-color: {COLORS['bg_card']};
    border: 1px solid {COLORS['border']};
    border-radius: 10px;
}}

QFrame#SubtleCard {{
    background-color: {COLORS['bg_subtle']};
    border: 1px solid {COLORS['border']};
    border-radius: 10px;
}}

QFrame#InputBarContainer {{
    background-color: {COLORS['bg_card']};
    border: 1px solid {COLORS['border_strong']};
    border-radius: 12px;
}}

QLabel#AppTitle {{
    font-size: 16px;
    font-weight: 700;
    color: {COLORS['text_primary']};
}}

QLabel#PageTitle {{
    font-size: 18px;
    font-weight: 700;
    color: {COLORS['text_primary']};
}}

QLabel#PageSubtitle {{
    font-size: 12px;
    color: {COLORS['text_muted']};
}}

QLabel#SectionHeader {{
    font-size: 11px;
    font-weight: 700;
    color: {COLORS['text_muted']};
    letter-spacing: 0.5px;
}}

QPushButton {{
    background-color: {COLORS['bg_card']};
    color: {COLORS['text_primary']};
    border: 1px solid {COLORS['border_strong']};
    border-radius: 8px;
    padding: 6px 12px;
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: {COLORS['muted_bg']};
}}

QPushButton:disabled {{
    color: {COLORS['text_muted']};
    background-color: {COLORS['bg_subtle']};
    border-color: {COLORS['border']};
}}

QPushButton#PrimaryButton {{
    background-color: {COLORS['accent']};
    color: #ffffff;
    border: 1px solid {COLORS['accent']};
    font-weight: 600;
}}

QPushButton#PrimaryButton:hover {{
    background-color: {COLORS['accent_hover']};
}}

QPushButton#PrimaryButton:disabled {{
    background-color: #a5b4fc;
    border-color: #a5b4fc;
    color: #ffffff;
}}

QPushButton#DangerButton {{
    background-color: {COLORS['danger_bg']};
    color: {COLORS['danger_fg']};
    border: 1px solid #fecaca;
    font-weight: 600;
}}

QPushButton#DangerButton:hover {{
    background-color: #fee2e2;
}}

QPushButton#NavButton {{
    background-color: transparent;
    border: none;
    border-radius: 8px;
    padding: 8px 12px;
    text-align: left;
    font-weight: 600;
    color: {COLORS['text_secondary']};
}}

QPushButton#NavButton:hover {{
    background-color: #e5e7eb;
    color: {COLORS['text_primary']};
}}

QPushButton#NavButton[active="true"] {{
    background-color: {COLORS['accent_soft']};
    color: {COLORS['accent']};
}}

QLineEdit#ChatInput {{
    background-color: transparent;
    border: none;
    padding: 6px 4px;
    font-size: 13px;
    color: {COLORS['text_primary']};
}}

QScrollArea {{
    border: none;
    background-color: transparent;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background: #d1d5db;
    border-radius: 4px;
    min-height: 24px;
}}

QScrollBar::handle:vertical:hover {{
    background: #9ca3af;
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
"""


def status_badge_style(status_text: str) -> str:
    """Return inline QSS for a compact status pill."""
    s = (status_text or "").strip().lower()
    if s in {"connected", "indexed", "completed", "done", "approved", "paid", "on track"}:
        bg, fg = COLORS["success_bg"], COLORS["success_fg"]
    elif s in {"configured", "in progress", "ready_for_setup"}:
        bg, fg = COLORS["info_bg"], COLORS["info_fg"]
    elif s in {"pending"}:
        bg, fg = COLORS["warn_bg"], COLORS["warn_fg"]
    elif s in {"at risk", "delayed", "overdue", "unpaid", "error"}:
        bg, fg = COLORS["danger_bg"], COLORS["danger_fg"]
    else:
        bg, fg = COLORS["muted_bg"], COLORS["muted_fg"]
    return (
        f"background-color: {bg}; color: {fg}; border-radius: 6px; "
        "padding: 2px 8px; font-size: 11px; font-weight: 600;"
    )
