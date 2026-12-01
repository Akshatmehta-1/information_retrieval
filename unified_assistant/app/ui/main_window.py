"""PySide6 desktop main window for the Unified Information Retrieval Assistant."""

from __future__ import annotations

import html
import re
from typing import TYPE_CHECKING, Any

import httpx
from PySide6.QtCore import Qt, QThread, Signal

if TYPE_CHECKING:
    from app.voice.voice_controller import VoiceController
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)


class ApiWorker(QThread):
    """Background worker for non-blocking HTTP calls to the local FastAPI backend."""

    finished_ok = Signal(dict)
    failed = Signal(str)

    def __init__(self, method: str, url: str, json_body: dict[str, Any] | None = None, timeout: float = 15.0) -> None:
        super().__init__()
        self._method = method
        self._url = url
        self._json_body = json_body
        self._timeout = timeout

    def run(self) -> None:
        try:
            with httpx.Client(timeout=self._timeout) as client:
                if self._method == "GET":
                    resp = client.get(self._url)
                else:
                    resp = client.post(self._url, json=self._json_body)
                if resp.is_error:
                    try:
                        detail = resp.json().get("detail") or resp.text
                    except Exception:
                        detail = resp.text
                    self.failed.emit(f"HTTP {resp.status_code}: {detail}")
                    return
                self.finished_ok.emit(resp.json())
        except Exception as exc:
            self.failed.emit(str(exc))


class TranscribeWorker(QThread):
    """Background worker for local faster-whisper transcription."""

    transcribed = Signal(str, bool)
    failed = Signal(str)

    def __init__(self, controller: VoiceController) -> None:
        super().__init__()
        self._controller = controller

    def run(self) -> None:
        try:
            result = self._controller.stop_and_transcribe()
            self.transcribed.emit(result.text, result.low_confidence)
        except Exception as exc:
            self.failed.emit(str(exc))


class MainWindow(QMainWindow):
    """Main Windows desktop interface with chat, source status sidebar, voice controls, and settings."""

    def __init__(
        self,
        api_base_url: str,
        app_name: str = "Unified Information Retrieval Assistant",
        voice_controller: VoiceController | None = None,
    ) -> None:
        super().__init__()
        self._api_base_url = api_base_url.rstrip("/")
        self._voice = voice_controller
        self._workers: list[QThread] = []

        self.setWindowTitle(app_name)
        self.resize(1080, 700)

        self._build_ui()
        self.refresh_status()

    def _build_ui(self) -> None:
        tabs = QTabWidget()
        tabs.addTab(self._build_chat_tab(), "Assistant")
        tabs.addTab(self._build_settings_tab(), "Settings")
        self.setCentralWidget(tabs)

    def _build_chat_tab(self) -> QWidget:
        container = QWidget()
        root_layout = QHBoxLayout(container)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left sidebar: source connection & scan status
        sidebar = QFrame()
        sidebar.setFrameShape(QFrame.Shape.StyledPanel)
        sidebar.setMinimumWidth(260)
        sidebar.setMaximumWidth(340)
        sidebar_layout = QVBoxLayout(sidebar)

        sidebar_title = QLabel("<b>Sources &amp; Status</b>")
        sidebar_layout.addWidget(sidebar_title)

        self._backend_badge = QLabel("Backend: Checking...")
        self._backend_badge.setWordWrap(True)
        sidebar_layout.addWidget(self._backend_badge)

        self._sources_box = QTextBrowser()
        self._sources_box.setReadOnly(True)
        sidebar_layout.addWidget(self._sources_box, stretch=1)

        refresh_btn = QPushButton("Refresh Status")
        refresh_btn.clicked.connect(self.refresh_status)
        sidebar_layout.addWidget(refresh_btn)

        add_folder_btn = QPushButton("Add Excel Folder")
        add_folder_btn.clicked.connect(self._add_excel_folder)
        sidebar_layout.addWidget(add_folder_btn)

        scan_excel_btn = QPushButton("Scan Excel Files")
        scan_excel_btn.clicked.connect(self._scan_excel_files)
        sidebar_layout.addWidget(scan_excel_btn)

        connect_gmail_btn = QPushButton("Connect Gmail")
        connect_gmail_btn.clicked.connect(self._connect_gmail)
        sidebar_layout.addWidget(connect_gmail_btn)

        disconnect_gmail_btn = QPushButton("Disconnect Gmail")
        disconnect_gmail_btn.clicked.connect(self._disconnect_gmail)
        sidebar_layout.addWidget(disconnect_gmail_btn)

        # Right pane: chat history + input bar
        chat_pane = QWidget()
        chat_layout = QVBoxLayout(chat_pane)

        header = QLabel("<b>Ask a question across Gmail, Local Excel, and WhatsApp Business</b>")
        chat_layout.addWidget(header)

        self._chat_history = QTextBrowser()
        self._chat_history.setOpenExternalLinks(True)
        self._chat_history.setHtml(
            "<p style='color:#555;'>Welcome! Type a question below to test the local backend connection.</p>"
        )
        chat_layout.addWidget(self._chat_history, stretch=1)

        self._voice_status = QLabel("")
        self._voice_status.setStyleSheet("color: #b00020; font-weight: bold;")
        self._voice_status.setVisible(False)
        chat_layout.addWidget(self._voice_status)

        self._loading_row = QWidget()
        loading_layout = QHBoxLayout(self._loading_row)
        loading_layout.setContentsMargins(0, 2, 0, 2)
        self._loading_label = QLabel("Searching your connected sources...")
        self._loading_label.setStyleSheet("color: #1a73e8; font-style: italic;")
        self._loading_bar = QProgressBar()
        self._loading_bar.setRange(0, 0)
        self._loading_bar.setMaximumHeight(12)
        loading_layout.addWidget(self._loading_label)
        loading_layout.addWidget(self._loading_bar, stretch=1)
        self._loading_row.setVisible(False)
        chat_layout.addWidget(self._loading_row)

        input_row = QHBoxLayout()
        self._query_input = QLineEdit()
        self._query_input.setPlaceholderText("e.g., What has Rahul shared about the Tracker project?")
        self._query_input.returnPressed.connect(self._send_query)
        input_row.addWidget(self._query_input, stretch=1)

        self._mic_btn = QPushButton("Mic")
        self._mic_btn.setEnabled(self._voice is not None)
        self._mic_btn.setToolTip("Push-to-talk: click to start recording, click again to stop.")
        self._mic_btn.clicked.connect(self._toggle_recording)
        input_row.addWidget(self._mic_btn)

        self._stop_speech_btn = QPushButton("Stop")
        self._stop_speech_btn.setEnabled(self._voice is not None)
        self._stop_speech_btn.clicked.connect(self._stop_speech)
        input_row.addWidget(self._stop_speech_btn)

        self._mute_btn = QPushButton("Mute")
        self._mute_btn.setCheckable(True)
        self._mute_btn.setEnabled(self._voice is not None)
        self._mute_btn.toggled.connect(self._toggle_mute)
        input_row.addWidget(self._mute_btn)

        self._replay_btn = QPushButton("Replay")
        self._replay_btn.setEnabled(self._voice is not None)
        self._replay_btn.clicked.connect(self._replay_speech)
        input_row.addWidget(self._replay_btn)

        self._send_btn = QPushButton("Send")
        self._send_btn.clicked.connect(self._send_query)
        input_row.addWidget(self._send_btn)

        chat_layout.addLayout(input_row)

        splitter.addWidget(sidebar)
        splitter.addWidget(chat_pane)
        splitter.setStretchFactor(1, 3)

        root_layout.addWidget(splitter)
        return container

    def _build_settings_tab(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        layout.addWidget(QLabel("<h3>Application Settings &amp; Safety</h3>"))
        layout.addWidget(QLabel("Access Mode: <b>Read-Only (Enforced)</b>"))
        layout.addWidget(QLabel("Search Mode: <b>Keyword &amp; Structured SQL/FTS5 (No Vector DB)</b>"))
        layout.addWidget(QLabel(f"Local Backend URL: <code>{html.escape(self._api_base_url)}</code>"))
        layout.addWidget(
            QLabel(
                "Credentials (Gemini API key, Gmail OAuth client_secret.json, WhatsApp Business) "
                "can be configured in .env."
            )
        )
        clear_btn = QPushButton("Clear Local Indexed Data")
        clear_btn.clicked.connect(self._clear_local_data)
        layout.addWidget(clear_btn)
        return panel

    def refresh_status(self) -> None:
        """Fetch /health and /status from the local FastAPI backend."""
        worker = ApiWorker("GET", f"{self._api_base_url}/status")
        worker.finished_ok.connect(self._on_status_loaded)
        worker.failed.connect(self._on_status_error)
        self._track_worker(worker)
        worker.start()

    def _on_status_loaded(self, data: dict[str, Any]) -> None:
        ro = "Read-Only" if data.get("read_only_mode") else "Unknown"
        self._backend_badge.setText(f"Backend: Online ({ro})")

        items = data.get("sources", [])
        lines = []
        for item in items:
            name = html.escape(str(item.get("name", "")))
            status = html.escape(str(item.get("status", "")))
            detail = html.escape(str(item.get("detail", "")))
            lines.append(f"<p><b>{name}</b> [{status}]<br><span style='color:#555;'>{detail}</span></p>")
        self._sources_box.setHtml("".join(lines))

    def _on_status_error(self, error: str) -> None:
        self._backend_badge.setText("Backend: Offline")
        self._sources_box.setHtml(f"<p style='color:#b00020;'>Could not reach backend: {html.escape(error)}</p>")

    def _send_query(self) -> None:
        query = self._query_input.text().strip()
        if not query:
            return

        self._query_input.clear()
        self._send_btn.setEnabled(False)
        self._loading_row.setVisible(True)
        self._append_message("You", query, "#0b57d0")

        worker = ApiWorker("POST", f"{self._api_base_url}/chat", {"query": query}, timeout=180.0)
        worker.finished_ok.connect(self._on_chat_reply)
        worker.failed.connect(self._on_chat_error)
        self._track_worker(worker)
        worker.start()

    @staticmethod
    def _render_inline_markdown(escaped_text: str) -> str:
        """Convert **bold** markers into <b>bold</b> on already-escaped HTML."""
        return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped_text)

    def _format_answer_html(self, answer: str) -> str:
        """Convert plain/markdown grounded answer into clean, scannable HTML."""
        html_lines: list[str] = []
        for raw_line in answer.splitlines():
            stripped = raw_line.strip()
            if not stripped:
                html_lines.append("<div style='height:4px;'></div>")
                continue
            if stripped.startswith(("# ", "## ", "### ", "#### ")):
                heading_text = stripped.lstrip("#").strip()
                rendered = self._render_inline_markdown(html.escape(heading_text))
                html_lines.append(
                    f"<div style='margin-top:8px;font-weight:bold;font-size:13px;color:#202124;'>{rendered}</div>"
                )
            elif stripped.startswith("- ") and not raw_line.startswith("    - "):
                bullet_text = stripped[2:].strip()
                rendered = self._render_inline_markdown(html.escape(bullet_text))
                html_lines.append(
                    f"<div style='margin-left:12px;margin-top:2px;color:#202124;'>• {rendered}</div>"
                )
            elif stripped.startswith("• "):
                rendered = self._render_inline_markdown(html.escape(stripped))
                html_lines.append(
                    f"<div style='margin-top:6px;font-weight:bold;color:#202124;'>{rendered}</div>"
                )
            elif raw_line.startswith("    - ") and ":" in stripped:
                key_part, val_part = stripped[2:].split(":", 1)
                val_clean = val_part.strip()
                val_esc = html.escape(val_clean)
                lower_val = val_clean.lower()
                if lower_val in {"at risk", "delayed", "overdue", "unpaid"}:
                    val_esc = f"<span style='color:#c5221f;font-weight:bold;'>{val_esc}</span>"
                elif lower_val in {"in progress", "pending"}:
                    val_esc = f"<span style='color:#1a73e8;font-weight:bold;'>{val_esc}</span>"
                elif lower_val in {"completed", "done", "approved", "paid", "on track"}:
                    val_esc = f"<span style='color:#1e8e3e;font-weight:bold;'>{val_esc}</span>"
                elif lower_val in {"not started"}:
                    val_esc = f"<span style='color:#5f6368;font-weight:bold;'>{val_esc}</span>"
                html_lines.append(
                    f"<div style='margin-left:16px;color:#3c4043;'><b>{html.escape(key_part.strip())}:</b> {val_esc}</div>"
                )
            else:
                rendered = self._render_inline_markdown(html.escape(stripped))
                html_lines.append(f"<div style='color:#202124;'>{rendered}</div>")
        return "".join(html_lines)

    def _format_sources_footer(self, sources: list[dict[str, Any]]) -> str:
        """Render compact, grouped source citations without long timestamps."""
        if not sources:
            return ""
        excel_groups: dict[str, list[str]] = {}
        other_items: list[str] = []
        for s in sources:
            src_type = str(s.get("source", "")).upper()
            loc = str(s.get("location", ""))
            if src_type == "EXCEL" and " | " in loc:
                parts = [p.strip() for p in loc.split("|")]
                if len(parts) >= 3:
                    group_key = f"{parts[0]} › {parts[1]}"
                    excel_groups.setdefault(group_key, []).append(parts[2])
                    continue
            ts = str(s.get("timestamp", ""))[:10]
            when = f" ({html.escape(ts)})" if ts else ""
            other_items.append(f"[{html.escape(src_type)}] {html.escape(loc)}{when}")

        chips = [
            f"[EXCEL] {html.escape(k)} › {', '.join(html.escape(r) for r in rows)}"
            for k, rows in excel_groups.items()
        ] + other_items
        return (
            "<div style='margin-top:8px;padding-top:6px;border-top:1px solid #e0e0e0;"
            "color:#1a73e8;font-size:12px;'><b>Sources:</b><br>• "
            + "<br>• ".join(chips)
            + "</div>"
        )

    @staticmethod
    def _clean_cell_value(raw: Any) -> str:
        text = str(raw).strip()
        if text.endswith(" 00:00:00"):
            text = text[:-9]
        return text

    def _format_excel_tables_html(self, sources: list[dict[str, Any]]) -> str:
        """Render dynamic HTML tables grouped by 'file › sheet' from retrieved structured_data."""
        groups: dict[str, list[tuple[str, dict[str, Any]]]] = {}
        for s in sources:
            if str(s.get("source", "")).lower() != "excel":
                continue
            row_data = s.get("structured_data")
            if not isinstance(row_data, dict) or not row_data:
                continue
            loc = str(s.get("location", ""))
            parts = [p.strip() for p in loc.split("|")]
            group_key = f"{parts[0]} › {parts[1]}" if len(parts) >= 2 else (loc or "Excel")
            row_label = parts[2] if len(parts) >= 3 else ""
            groups.setdefault(group_key, []).append((row_label, row_data))

        if not groups:
            return ""

        tables_html: list[str] = []
        for group_key, rows in groups.items():
            columns: list[str] = []
            for _, rdata in rows:
                for col in rdata.keys():
                    if col not in columns:
                        columns.append(col)

            th_cells = "".join(
                f"<th style='border:1px solid #dadce0;padding:5px 8px;background:#eef2ff;"
                f"color:#1f2937;text-align:left;font-size:12px;'>{html.escape(c)}</th>"
                for c in ["Row", *columns]
            )
            tr_rows: list[str] = []
            for idx, (row_label, rdata) in enumerate(rows):
                bg = "#ffffff" if idx % 2 == 0 else "#f8f9fa"
                cells = [
                    f"<td style='border:1px solid #dadce0;padding:4px 8px;color:#5f6368;font-size:12px;'>{html.escape(row_label)}</td>"
                ]
                for col in columns:
                    val = self._clean_cell_value(rdata.get(col, ""))
                    cells.append(
                        f"<td style='border:1px solid #dadce0;padding:4px 8px;color:#202124;font-size:12px;'>{html.escape(val)}</td>"
                    )
                tr_rows.append(f"<tr style='background:{bg};'>{''.join(cells)}</tr>")

            tables_html.append(
                f"<div style='margin-top:8px;font-weight:bold;color:#1f2937;font-size:12px;'>{html.escape(group_key)}</div>"
                f"<table style='border-collapse:collapse;width:100%;margin-top:4px;margin-bottom:6px;'>"
                f"<thead><tr>{th_cells}</tr></thead>"
                f"<tbody>{''.join(tr_rows)}</tbody></table>"
            )
        return "".join(tables_html)

    def _on_chat_reply(self, data: dict[str, Any]) -> None:
        self._send_btn.setEnabled(True)
        self._loading_row.setVisible(False)
        answer = str(data.get("answer", ""))
        sources = data.get("sources", [])
        unavailable = data.get("unavailable_sources", [])

        tables_html = self._format_excel_tables_html(sources)
        if tables_html and answer.startswith("Here is what I found for "):
            files = sorted({p.split("|")[0].strip() for s in sources if (p := str(s.get("location", "")))})
            sheets = {
                f"{parts[0].strip()} › {parts[1].strip()}"
                for s in sources
                if len(parts := str(s.get("location", "")).split("|")) >= 2
            }
            file_list = html.escape(", ".join(files)) if files else "your files"
            body_html = (
                f"<div style='color:#202124;'>Found <b>{len(sources)}</b> matching record(s) "
                f"across <b>{max(1, len(sheets))}</b> sheet(s) in <b>{file_list}</b>:</div>{tables_html}"
            )
        else:
            body_html = self._format_answer_html(answer) + tables_html
        sources_html = self._format_sources_footer(sources)
        unavail_html = ""
        if unavailable:
            joined = ", ".join(html.escape(str(s)) for s in unavailable)
            unavail_html = (
                f"<div style='margin-top:4px;color:#5f6368;font-size:11px;'>"
                f"Unavailable/pending: {joined}</div>"
            )

        card_html = (
            "<div style='background-color:#f8f9fa;border:1px solid #dadce0;"
            "border-radius:8px;padding:10px;margin:6px 0;'>"
            "<div style='color:#1e8e3e;font-weight:bold;margin-bottom:4px;'>Assistant:</div>"
            f"{body_html}{sources_html}{unavail_html}</div>"
        )
        self._chat_history.append(card_html)
        if self._voice is not None:
            self._voice.speak_answer(answer)

    def _on_chat_error(self, error: str) -> None:
        self._send_btn.setEnabled(True)
        self._loading_row.setVisible(False)
        self._append_message("Error", f"Backend request failed: {error}", "#b00020")

    def _append_message(self, sender: str, text: str, color: str, is_html_suffix: bool = False) -> None:
        if is_html_suffix and "<br><span" in text:
            body, suffix = text.split("<br><span", 1)
            safe_body = html.escape(body).replace("\n", "<br>") + "<br><span" + suffix
        else:
            safe_body = html.escape(text).replace("\n", "<br>")
        self._chat_history.append(f"<p><b style='color:{color};'>{html.escape(sender)}:</b><br>{safe_body}</p>")

    def _track_worker(self, worker: QThread) -> None:
        self._workers.append(worker)
        worker.finished.connect(lambda: self._cleanup_worker(worker))

    def _cleanup_worker(self, worker: QThread) -> None:
        if worker in self._workers:
            self._workers.remove(worker)
        worker.deleteLater()

    def _toggle_recording(self) -> None:
        if self._voice is None:
            return
        if not self._voice.recorder.is_recording:
            try:
                self._voice.start_listening()
            except Exception as exc:
                QMessageBox.warning(self, "Microphone Error", str(exc))
                return
            self._mic_btn.setText("Stop Rec")
            self._voice_status.setText("● Recording... Click 'Stop Rec' when done.")
            self._voice_status.setStyleSheet("color: #b00020; font-weight: bold;")
            self._voice_status.setVisible(True)
        else:
            self._mic_btn.setEnabled(False)
            self._mic_btn.setText("Transcribing...")
            self._voice_status.setText("Transcribing locally with faster-whisper...")
            self._voice_status.setStyleSheet("color: #1a73e8; font-weight: bold;")
            worker = TranscribeWorker(self._voice)
            worker.transcribed.connect(self._on_transcribed)
            worker.failed.connect(self._on_transcribe_failed)
            self._track_worker(worker)
            worker.start()

    def _on_transcribed(self, text: str, low_confidence: bool) -> None:
        self._mic_btn.setEnabled(True)
        self._mic_btn.setText("Mic")
        if not text:
            self._voice_status.setText("No clear speech detected. Please try again or type your question.")
            self._voice_status.setStyleSheet("color: #b00020;")
            return
        self._query_input.setText(text)
        self._query_input.setFocus()
        if low_confidence:
            self._voice_status.setText("Low confidence transcript — please verify names/numbers and press Send.")
            self._voice_status.setStyleSheet("color: #b06000;")
        else:
            self._voice_status.setText("Transcript ready — review/edit if needed, then press Send.")
            self._voice_status.setStyleSheet("color: #1e8e3e;")

    def _on_transcribe_failed(self, error: str) -> None:
        self._mic_btn.setEnabled(True)
        self._mic_btn.setText("Mic")
        self._voice_status.setVisible(False)
        QMessageBox.warning(self, "Voice Transcription Error", error)

    def _stop_speech(self) -> None:
        if self._voice is not None:
            self._voice.stop_speaking()

    def _toggle_mute(self, checked: bool) -> None:
        if self._voice is not None:
            self._voice.set_muted(checked)
            self._mute_btn.setText("Unmute" if checked else "Mute")

    def _replay_speech(self) -> None:
        if self._voice is not None:
            self._voice.replay_answer()

    def _connect_gmail(self) -> None:
        worker = ApiWorker("POST", f"{self._api_base_url}/gmail/connect", {}, timeout=120.0)
        worker.finished_ok.connect(lambda _d: (self.refresh_status(), self._append_message("System", "Gmail connected (read-only).", "#1e8e3e")))
        worker.failed.connect(lambda err: QMessageBox.warning(self, "Gmail Connect", err))
        self._track_worker(worker)
        worker.start()

    def _disconnect_gmail(self) -> None:
        worker = ApiWorker("POST", f"{self._api_base_url}/gmail/disconnect", {})
        worker.finished_ok.connect(lambda _d: (self.refresh_status(), self._append_message("System", "Gmail disconnected.", "#5f6368")))
        worker.failed.connect(lambda err: QMessageBox.warning(self, "Gmail Disconnect", err))
        self._track_worker(worker)
        worker.start()

    def _clear_local_data(self) -> None:
        reply = QMessageBox.question(
            self,
            "Clear Local Data",
            "Delete all locally indexed emails, Excel rows, and search history? Original files and emails are untouched.",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        worker = ApiWorker("POST", f"{self._api_base_url}/privacy/clear-data", {})
        worker.finished_ok.connect(lambda _d: (self.refresh_status(), self._append_message("System", "Local indexed data cleared.", "#5f6368")))
        worker.failed.connect(lambda err: QMessageBox.warning(self, "Clear Data Error", err))
        self._track_worker(worker)
        worker.start()

    def _add_excel_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Approved Folder for Excel Files")
        if not folder:
            return
        worker = ApiWorker("POST", f"{self._api_base_url}/excel/folders", {"folder_path": folder})
        worker.finished_ok.connect(lambda _data: self._scan_excel_files())
        worker.failed.connect(lambda err: QMessageBox.warning(self, "Folder Rejected", err))
        self._track_worker(worker)
        worker.start()

    def _scan_excel_files(self) -> None:
        worker = ApiWorker("POST", f"{self._api_base_url}/excel/scan", {})
        worker.finished_ok.connect(self._on_excel_scanned)
        worker.failed.connect(lambda err: QMessageBox.warning(self, "Excel Scan Error", err))
        self._track_worker(worker)
        worker.start()

    def _on_excel_scanned(self, data: dict[str, Any]) -> None:
        self.refresh_status()
        self._append_message(
            "System",
            (
                f"Excel scan complete: {data.get('scanned_files', 0)} file(s) scanned, "
                f"{data.get('skipped_unchanged', 0)} unchanged, "
                f"{data.get('indexed_rows', 0)} row(s) indexed."
            ),
            "#5f6368",
        )
