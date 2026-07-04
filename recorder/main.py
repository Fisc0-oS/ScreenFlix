"""ScreenFlix recorder — PyQt6 GUI: Record / Upload / Library tabs."""
import sys
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import platform_utils
from .config import config
from .recorder import RecordSettings, Recorder
from .uploader import UploadError, Uploader

APP_NAME = "ScreenFlix Recorder"
HOTKEY_LABEL = "Cmd+R" if platform_utils.current_os() == "macos" else "Ctrl+R"


def _format_elapsed(seconds: float) -> str:
    total = int(seconds)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


class StopWorker(QThread):
    finished_stop = pyqtSignal(str)

    def __init__(self, recorder: Recorder, output_path: str):
        super().__init__()
        self.recorder = recorder
        self.output_path = output_path

    def run(self) -> None:
        self.recorder.stop()
        self.finished_stop.emit(self.output_path)


class UploadWorker(QThread):
    progress = pyqtSignal(int, int, float)
    finished_upload = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, uploader: Uploader, file_path: str, title: str, description: str, tags: str):
        super().__init__()
        self.uploader = uploader
        self.file_path = file_path
        self.title = title
        self.description = description
        self.tags = tags
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        try:
            video_id = self.uploader.upload(
                self.file_path,
                self.title,
                self.description,
                self.tags,
                progress_cb=lambda i, total, mbps: self.progress.emit(i, total, mbps),
                cancel_check=lambda: self._cancelled,
            )
            self.finished_upload.emit(video_id)
        except UploadError as exc:
            self.failed.emit(str(exc))
        except OSError as exc:
            self.failed.emit(f"File error: {exc}")


class RecordTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.recorder: Recorder | None = None
        self._stop_worker: StopWorker | None = None
        self.last_output_path: str | None = None

        layout = QVBoxLayout(self)

        self.status_label = QLabel()
        layout.addWidget(self.status_label)

        form = QHBoxLayout()
        self.encoder_combo = QComboBox()
        self.encoder_combo.addItems(
            ["libx265", "hevc_nvenc", "hevc_qsv", "hevc_vaapi", "hevc_amf", "hevc_videotoolbox"]
        )
        form.addWidget(QLabel("Encoder:"))
        form.addWidget(self.encoder_combo)

        self.resolution_combo = QComboBox()
        self.resolution_combo.addItems(["Source", "4K", "2K", "1080p"])
        form.addWidget(QLabel("Resolution:"))
        form.addWidget(self.resolution_combo)

        self.fps_spin = QSpinBox()
        self.fps_spin.setRange(1, 144)
        self.fps_spin.setValue(config.get("fps"))
        form.addWidget(QLabel("FPS:"))
        form.addWidget(self.fps_spin)
        layout.addLayout(form)

        self.capture_backend_combo = QComboBox()
        self.capture_backend_combo.addItem("gdigrab (recommended)", "gdigrab")
        self.capture_backend_combo.addItem("ddagrab (Desktop Duplication - needs a recent GPU driver)", "ddagrab")
        saved_backend_idx = self.capture_backend_combo.findData(config.get("windows_capture_backend"))
        if saved_backend_idx >= 0:
            self.capture_backend_combo.setCurrentIndex(saved_backend_idx)
        self.capture_backend_combo.currentIndexChanged.connect(
            lambda: config.set("windows_capture_backend", self.capture_backend_combo.currentData())
        )
        if platform_utils.current_os() == "windows":
            capture_row = QHBoxLayout()
            capture_row.addWidget(QLabel("Windows capture:"))
            capture_row.addWidget(self.capture_backend_combo)
            layout.addLayout(capture_row)

        live_row = QHBoxLayout()
        self.go_live_check = QCheckBox("Go Live")
        self.stream_key_input = QLineEdit()
        self.stream_key_input.setPlaceholderText("stream key")
        self.stream_key_input.setEnabled(False)
        self.go_live_check.toggled.connect(self.stream_key_input.setEnabled)
        live_row.addWidget(self.go_live_check)
        live_row.addWidget(self.stream_key_input)
        layout.addLayout(live_row)

        self.timer_label = QLabel("00:00:00")
        self.timer_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = self.timer_label.font()
        font.setPointSize(28)
        self.timer_label.setFont(font)
        layout.addWidget(self.timer_label)

        self.record_button = QPushButton("● Record")
        self.record_button.setMinimumHeight(56)
        self.record_button.clicked.connect(self.toggle_recording)
        layout.addWidget(self.record_button)

        layout.addWidget(QLabel(f"Global hotkey: {HOTKEY_LABEL}"))
        layout.addStretch()

        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.timeout.connect(self._tick)
        self._elapsed_timer.setInterval(500)

        self._init_encoder()
        self._warn_if_wayland()

    def _init_encoder(self) -> None:
        ffmpeg_bin = platform_utils.find_ffmpeg() or "ffmpeg"
        picked = config.get("encoder") or platform_utils.pick_hevc_encoder(ffmpeg_bin)
        idx = self.encoder_combo.findText(picked)
        if idx >= 0:
            self.encoder_combo.setCurrentIndex(idx)
        self.status_label.setText(f"Encoder: {picked}  ({ffmpeg_bin or 'ffmpeg not found on PATH'})")

    def _warn_if_wayland(self) -> None:
        if platform_utils.is_wayland():
            self.status_label.setText(
                self.status_label.text()
                + "  —  Wayland session detected: X11 screen capture is not supported here. "
                "Please use an X11 session or wf-recorder."
            )

    def _tick(self) -> None:
        if not self.recorder:
            return
        if self.recorder.is_recording:
            self.timer_label.setText(_format_elapsed(self.recorder.elapsed_seconds))
        else:
            # ffmpeg exited on its own (bad device, encoder failure, etc.)
            # while we still thought we were recording - don't leave the
            # button stuck on "Stop" for a dead process.
            self._elapsed_timer.stop()
            self.record_button.setEnabled(True)
            self.record_button.setText("● Record")
            self.timer_label.setText("00:00:00")
            returncode = self.recorder.returncode
            self.recorder.close()
            self.recorder = None
            QMessageBox.critical(
                self, APP_NAME, f"Recording stopped unexpectedly (ffmpeg exit code {returncode}). "
                "Check your capture device/encoder settings."
            )

    def toggle_recording(self) -> None:
        if self.recorder and self.recorder.is_recording:
            self._stop_recording()
        else:
            self._start_recording()

    def _start_recording(self) -> None:
        if platform_utils.is_wayland():
            QMessageBox.warning(
                self, APP_NAME, "Wayland session detected — X11 screen capture isn't supported. "
                "Log into an X11 session, or use wf-recorder instead."
            )
            return

        output_dir = Path(config.get("output_dir"))
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = str(output_dir / f"recording_{datetime.now().strftime('%Y%m%d_%H%M%S')}.mp4")

        rtmp_url = ""
        if self.go_live_check.isChecked():
            key = self.stream_key_input.text().strip()
            if not key:
                QMessageBox.warning(self, APP_NAME, "Enter a stream key to go live.")
                return
            server_host = config.get("server_url").split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0]
            rtmp_url = (
                f"rtmp://{server_host}:1935/live/{key}"
                f"?user={config.get('rtmp_user', '')}&pass={config.get('rtmp_pass', '')}"
            )

        settings = RecordSettings(
            output_path=output_path,
            encoder=self.encoder_combo.currentText(),
            resolution_preset=self.resolution_combo.currentText(),
            fps=self.fps_spin.value(),
            capture_cursor=True,
            audio_enabled=True,
            go_live=self.go_live_check.isChecked(),
            rtmp_url=rtmp_url,
            display=platform_utils.default_x11_display(),
            windows_capture_backend=self.capture_backend_combo.currentData(),
        )
        self.recorder = Recorder(settings, ffmpeg_bin=platform_utils.find_ffmpeg() or "ffmpeg")
        self.recorder.start()
        self.last_output_path = output_path
        self.record_button.setText("■ Stop")
        self._elapsed_timer.start()

    def _stop_recording(self) -> None:
        if not self.recorder:
            return
        self.record_button.setEnabled(False)
        self.record_button.setText("Stopping…")
        self._elapsed_timer.stop()
        self._stop_worker = StopWorker(self.recorder, self.last_output_path or "")
        self._stop_worker.finished_stop.connect(self._on_stopped)
        self._stop_worker.start()

    def _on_stopped(self, output_path: str) -> None:
        self.record_button.setEnabled(True)
        self.record_button.setText("● Record")
        self.timer_label.setText("00:00:00")
        main_window = self.window()
        if isinstance(main_window, MainWindow):
            main_window.upload_tab.refresh_recordings()
            if config.get("auto_upload") and output_path:
                main_window.tabs.setCurrentWidget(main_window.upload_tab)
                main_window.upload_tab.start_upload_for(output_path)


class UploadTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._worker: UploadWorker | None = None

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Recordings"))

        self.list_widget = QListWidget()
        layout.addWidget(self.list_widget)

        self.title_input = QLineEdit()
        self.title_input.setPlaceholderText("Title")
        layout.addWidget(self.title_input)

        self.description_input = QTextEdit()
        self.description_input.setPlaceholderText("Description")
        self.description_input.setMaximumHeight(60)
        layout.addWidget(self.description_input)

        self.tags_input = QLineEdit()
        self.tags_input.setPlaceholderText("Tags (comma-separated)")
        layout.addWidget(self.tags_input)

        options_row = QHBoxLayout()
        self.auto_upload_check = QCheckBox("Auto-upload after recording")
        self.auto_upload_check.setChecked(config.get("auto_upload"))
        self.auto_upload_check.toggled.connect(lambda v: config.set("auto_upload", v))
        self.delete_after_check = QCheckBox("Delete local file after upload")
        self.delete_after_check.setChecked(config.get("delete_after_upload"))
        self.delete_after_check.toggled.connect(lambda v: config.set("delete_after_upload", v))
        options_row.addWidget(self.auto_upload_check)
        options_row.addWidget(self.delete_after_check)
        layout.addLayout(options_row)

        self.progress_bar = QProgressBar()
        self.progress_label = QLabel("")
        layout.addWidget(self.progress_bar)
        layout.addWidget(self.progress_label)

        self.upload_button = QPushButton("Upload Selected")
        self.upload_button.clicked.connect(self._upload_selected)
        layout.addWidget(self.upload_button)

        self.list_widget.itemSelectionChanged.connect(self._prefill_title)
        self.refresh_recordings()

    def refresh_recordings(self) -> None:
        self.list_widget.clear()
        output_dir = Path(config.get("output_dir"))
        if not output_dir.exists():
            return
        for f in sorted(output_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True):
            self.list_widget.addItem(str(f))

    def _prefill_title(self) -> None:
        item = self.list_widget.currentItem()
        if item and not self.title_input.text():
            self.title_input.setText(Path(item.text()).stem)

    def start_upload_for(self, file_path: str) -> None:
        for i in range(self.list_widget.count()):
            if self.list_widget.item(i).text() == file_path:
                self.list_widget.setCurrentRow(i)
                break
        if not self.title_input.text():
            self.title_input.setText(Path(file_path).stem)
        self._upload_selected()

    def _upload_selected(self) -> None:
        item = self.list_widget.currentItem()
        if not item:
            QMessageBox.information(self, APP_NAME, "Select a recording to upload.")
            return
        file_path = item.text()
        title = self.title_input.text().strip() or Path(file_path).stem
        description = self.description_input.toPlainText().strip()
        tags = self.tags_input.text().strip()

        uploader = Uploader(config.get("server_url"), config.get("admin_username"), config.get("admin_password"))
        self._worker = UploadWorker(uploader, file_path, title, description, tags)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_upload.connect(lambda vid: self._on_finished(vid, file_path))
        self._worker.failed.connect(self._on_failed)
        self.upload_button.setEnabled(False)
        self._worker.start()

    def _on_progress(self, chunk_index: int, total_chunks: int, mb_per_sec: float) -> None:
        pct = int(chunk_index / total_chunks * 100) if total_chunks else 0
        self.progress_bar.setValue(pct)
        self.progress_label.setText(f"Chunk {chunk_index}/{total_chunks} — {mb_per_sec:.1f} MB/s")

    def _on_finished(self, video_id: str, file_path: str) -> None:
        self.upload_button.setEnabled(True)
        self.progress_label.setText(f"Uploaded — video id {video_id}")
        if config.get("delete_after_upload"):
            Path(file_path).unlink(missing_ok=True)
            self.refresh_recordings()

    def _on_failed(self, message: str) -> None:
        self.upload_button.setEnabled(True)
        QMessageBox.critical(self, APP_NAME, f"Upload failed: {message}")


class LibraryTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Open the ScreenFlix web library in your browser."))
        button = QPushButton("Open Library")
        button.clicked.connect(lambda: webbrowser.open(config.get("server_url")))
        layout.addWidget(button)
        layout.addStretch()


class _HotkeyBridge(QObject):
    triggered = pyqtSignal()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(480, 640)

        self.tabs = QTabWidget()
        self.record_tab = RecordTab()
        self.upload_tab = UploadTab()
        self.library_tab = LibraryTab()
        self.tabs.addTab(self.record_tab, "Record")
        self.tabs.addTab(self.upload_tab, "Upload")
        self.tabs.addTab(self.library_tab, "Library")
        self.setCentralWidget(self.tabs)

        self._hotkey_thread: threading.Thread | None = None
        self._register_global_hotkey()

    def _register_global_hotkey(self) -> None:
        try:
            from pynput import keyboard
        except ImportError:
            return
        if platform_utils.is_wayland():
            return  # pynput's global grab needs X11

        combo = "<cmd>+r" if platform_utils.current_os() == "macos" else "<ctrl>+r"

        # pynput's listener callback fires on its own thread; a direct call
        # into toggle_recording() from there would mutate Qt widgets off the
        # GUI thread. Route it through a signal instead - Qt auto-queues
        # cross-thread signal emissions onto the receiver's thread.
        bridge = _HotkeyBridge()
        bridge.triggered.connect(self.record_tab.toggle_recording)
        self._hotkey_bridge = bridge

        def _run_listener():
            try:
                with keyboard.GlobalHotKeys({combo: bridge.triggered.emit}):
                    while True:
                        time.sleep(3600)
            except Exception:
                pass  # e.g. no X11 access available; app still works via the in-window button

        self._hotkey_thread = threading.Thread(target=_run_listener, daemon=True)
        self._hotkey_thread.start()

    def closeEvent(self, event) -> None:
        config.save()
        if self.record_tab.recorder and self.record_tab.recorder.is_recording:
            self.record_tab.recorder.stop()
        super().closeEvent(event)


def main() -> None:
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
