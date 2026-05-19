"""
Minimal PySide6 UI: URL input, fetch metadata, show thumbnail, resolution select, download button.
"""
import os
import threading
from pathlib import Path

try:
    from PySide6 import QtWidgets, QtCore, QtGui
except Exception:
    QtWidgets = None

try:
    import requests
except Exception:
    requests = None

from backend.ytdlp_wrapper import YTDLPWrapper
from backend.tasks import WorkerQueue
from backend.ffmpeg_worker import find_ffmpeg
from backend.format_selector import list_available_qualities
import subprocess

# sensible default download dir
try:
    DOWNLOAD_DIR = Path.home() / 'Downloads'
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
except Exception:
    DOWNLOAD_DIR = Path.cwd() / 'downloads'
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

if QtWidgets is not None:
    class MainWindow(QtWidgets.QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle('Yoink')
            self.resize(820, 430)

            central = QtWidgets.QWidget()
            self.setCentralWidget(central)
            main_layout = QtWidgets.QVBoxLayout(central)
            main_layout.setContentsMargins(12, 12, 12, 12)
            main_layout.setSpacing(10)

            # Header: URL + Fetch
            header = QtWidgets.QFrame()
            header.setObjectName('header')
            h_layout = QtWidgets.QHBoxLayout(header)
            h_layout.setContentsMargins(0, 0, 0, 0)
            self.url_input = QtWidgets.QLineEdit()
            self.url_input.setPlaceholderText('Paste YouTube / TikTok / Instagram link here')
            self.url_input.setMinimumHeight(34)
            h_layout.addWidget(self.url_input)
            self.fetch_btn = QtWidgets.QPushButton('Fetch Info')
            try:
                ic = QtGui.QIcon(str(Path(__file__).resolve().parent / 'icons' / 'fetch.svg'))
                self.fetch_btn.setIcon(ic)
            except Exception:
                pass
            self.fetch_btn.setMinimumHeight(34)
            h_layout.addWidget(self.fetch_btn)
            main_layout.addWidget(header)

            # Main content: meta card + controls card
            content_row = QtWidgets.QHBoxLayout()
            content_row.setSpacing(12)

            # Meta card (left)
            meta_card = QtWidgets.QFrame()
            meta_card.setObjectName('meta_card')
            meta_card.setMinimumWidth(320)
            meta_layout = QtWidgets.QVBoxLayout(meta_card)
            meta_layout.setContentsMargins(12, 12, 12, 12)
            meta_layout.setSpacing(8)

            self.thumb_label = QtWidgets.QLabel()
            self.thumb_label.setObjectName('thumbnail')
            self.thumb_label.setFixedSize(320, 180)
            meta_layout.addWidget(self.thumb_label, alignment=QtCore.Qt.AlignCenter)

            self.title_label = QtWidgets.QLabel('Title: -')
            self.title_label.setObjectName('title')
            self.title_label.setWordWrap(True)
            meta_layout.addWidget(self.title_label)

            self.uploader_label = QtWidgets.QLabel('Uploader: -')
            self.uploader_label.setObjectName('subtitle')
            meta_layout.addWidget(self.uploader_label)

            content_row.addWidget(meta_card, stretch=2)

            # Controls card (right)
            controls_card = QtWidgets.QFrame()
            controls_card.setObjectName('controls_card')
            controls_layout = QtWidgets.QVBoxLayout(controls_card)
            controls_layout.setContentsMargins(12, 12, 12, 12)
            controls_layout.setSpacing(10)

            form = QtWidgets.QGridLayout()
            form.setHorizontalSpacing(8)
            form.setVerticalSpacing(8)

            form.addWidget(QtWidgets.QLabel('Type'), 0, 0)
            self.content_type_combo = QtWidgets.QComboBox()
            self.content_type_combo.addItems(['video', 'audio'])
            form.addWidget(self.content_type_combo, 0, 1)

            form.addWidget(QtWidgets.QLabel('Format'), 1, 0)
            self.format_combo = QtWidgets.QComboBox()
            form.addWidget(self.format_combo, 1, 1)

            form.addWidget(QtWidgets.QLabel('Quality'), 2, 0)
            self.quality_combo = QtWidgets.QComboBox()
            self.quality_combo.setEnabled(False)
            form.addWidget(self.quality_combo, 2, 1)

            controls_layout.addLayout(form)

            # big primary download button
            self.download_btn = QtWidgets.QPushButton('\u2193  Download · Convert')
            self.download_btn.setObjectName('primary')
            self.download_btn.setMinimumHeight(48)
            try:
                icd = QtGui.QIcon(str(Path(__file__).resolve().parent / 'icons' / 'download.svg'))
                self.download_btn.setIcon(icd)
            except Exception:
                pass
            controls_layout.addWidget(self.download_btn)

            # progress + details
            self.progress = QtWidgets.QProgressBar()
            self.progress.setObjectName('progressBar')
            self.progress.setRange(0, 100)
            controls_layout.addWidget(self.progress)

            self.details_label = QtWidgets.QLabel('')
            self.details_label.setObjectName('details')
            controls_layout.addWidget(self.details_label)

            # Save folder row
            folder_row = QtWidgets.QHBoxLayout()
            folder_row.setSpacing(6)
            folder_row.addWidget(QtWidgets.QLabel('Save To:'))
            self.folder_label = QtWidgets.QLabel(str(DOWNLOAD_DIR))
            self.folder_label.setObjectName('folderpath')
            self.choose_btn = QtWidgets.QPushButton('Choose')
            try:
                icf = QtGui.QIcon(str(Path(__file__).resolve().parent / 'icons' / 'folder.svg'))
                self.choose_btn.setIcon(icf)
            except Exception:
                pass
            self.open_folder_btn = QtWidgets.QPushButton('Open')
            folder_row.addWidget(self.folder_label)
            folder_row.addWidget(self.choose_btn)
            folder_row.addWidget(self.open_folder_btn)
            controls_layout.addLayout(folder_row)

            content_row.addWidget(controls_card, stretch=1)

            main_layout.addLayout(content_row)

            self.status_label = QtWidgets.QLabel('Ready')
            self.status_label.setObjectName('status')
            main_layout.addWidget(self.status_label)

            # Connections
            self.fetch_btn.clicked.connect(self.on_fetch)
            self.download_btn.clicked.connect(self.on_download)
            self.choose_btn.clicked.connect(self.choose_folder)
            self.open_folder_btn.clicked.connect(self.open_folder)
            self.content_type_combo.currentTextChanged.connect(self._on_content_type_changed)
            self.format_combo.currentTextChanged.connect(self._on_format_changed)

            # initialize format list
            try:
                QtCore.QMetaObject.invokeMethod(self, '_apply_formats', QtCore.Qt.QueuedConnection)
            except Exception:
                pass

            # Backend
            self.ytd = YTDLPWrapper(ffmpeg_location=find_ffmpeg())
            self.worker = WorkerQueue(max_workers=2, ffmpeg_location=find_ffmpeg())
            self.current_info = None
            self.download_dir = DOWNLOAD_DIR
            # in-memory thumbnail cache (url -> QPixmap)
            try:
                self._pix_cache = {}
            except Exception:
                self._pix_cache = {}
            

        def on_fetch(self):
            url = self.url_input.text().strip()
            if not url:
                QtWidgets.QMessageBox.warning(self, 'Error', 'Please enter a URL')
                return
            self.fetch_btn.setEnabled(False)
            threading.Thread(target=self._fetch_thread, args=(url,), daemon=True).start()

        def _fetch_thread(self, url):
            try:
                info = self.ytd.extract_info(url)
                self.current_info = info
                title = info.get('title', '-')
                uploader = info.get('uploader', '-')
                thumb = info.get('thumbnail')
                # prepare available quality options for UI
                try:
                    qualities = list_available_qualities(info)
                except Exception:
                    qualities = []
                self.pending_qualities = qualities
                try:
                    from backend.format_selector import list_available_audio_qualities
                    audio_qualities = list_available_audio_qualities(info)
                except Exception:
                    audio_qualities = []
                self.pending_audio_qualities = audio_qualities
                QtCore.QMetaObject.invokeMethod(self, '_update_meta', QtCore.Qt.QueuedConnection,
                                                QtCore.Q_ARG(str, title), QtCore.Q_ARG(str, uploader), QtCore.Q_ARG(str, thumb or ''))
                QtCore.QMetaObject.invokeMethod(self, '_apply_qualities', QtCore.Qt.QueuedConnection)
            except Exception as e:
                QtCore.QMetaObject.invokeMethod(self, '_show_error', QtCore.Qt.QueuedConnection,
                                                QtCore.Q_ARG(str, str(e)))

        @QtCore.Slot(str, str, str)
        def _update_meta(self, title, uploader, thumb_url):
            self.title_label.setText(f'Title: {title}')
            try:
                self.title_label.setToolTip(title)
            except Exception:
                pass
            self.uploader_label.setText(f'Uploader: {uploader}')
            try:
                self.uploader_label.setToolTip(uploader)
            except Exception:
                pass
            if thumb_url:
                # try cache first
                try:
                    pix = self._pix_cache.get(thumb_url)
                except Exception:
                    pix = None
                if pix is not None:
                    try:
                        self.thumb_label.setPixmap(pix)
                    except Exception:
                        pass
                elif requests is not None:
                    # fetch in background to avoid blocking UI thread
                    def _fetch_and_cache(url):
                        try:
                            resp = requests.get(url, timeout=10)
                            img = QtGui.QImage.fromData(resp.content)
                            pix2 = QtGui.QPixmap.fromImage(img).scaled(self.thumb_label.size(), QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
                            try:
                                self._pix_cache[url] = pix2
                            except Exception:
                                pass
                            QtCore.QMetaObject.invokeMethod(self, '_set_thumbnail', QtCore.Qt.QueuedConnection, QtCore.Q_ARG(str, url))
                        except Exception:
                            QtCore.QMetaObject.invokeMethod(self, '_set_thumbnail_failed', QtCore.Qt.QueuedConnection)
                    threading.Thread(target=_fetch_and_cache, args=(thumb_url,), daemon=True).start()
                else:
                    try:
                        self.thumb_label.setText('requests missing; cannot show thumbnail')
                    except Exception:
                        pass
            elif thumb_url:
                self.thumb_label.setText('requests missing; cannot show thumbnail')
            self.fetch_btn.setEnabled(True)

        @QtCore.Slot(str)
        def _set_thumbnail(self, url: str):
            try:
                pix = self._pix_cache.get(url)
                if pix:
                    self.thumb_label.setPixmap(pix)
            except Exception:
                pass

        @QtCore.Slot()
        def _set_thumbnail_failed(self):
            try:
                self.thumb_label.setText('Thumb failed to load')
            except Exception:
                pass

        @QtCore.Slot()
        def _apply_qualities(self):
            # populate quality combo from pending_qualities
            try:
                out_type = self.content_type_combo.currentText() if hasattr(self, 'content_type_combo') else 'video'
                if out_type == 'audio':
                    qualities = getattr(self, 'pending_audio_qualities', []) or []
                else:
                    qualities = getattr(self, 'pending_qualities', []) or []
                self.quality_combo.clear()
                for q in qualities:
                    label = q.get('label')
                    self.quality_combo.addItem(label, q)
                if qualities:
                    self.quality_combo.setEnabled(True)
                    # update label text depending on output type
                    if out_type == 'audio':
                        self.quality_label.setText('Audio Quality')
                    else:
                        self.quality_label.setText('Quality')
                    self.status_label.setText('Quality options loaded')
                else:
                    self.quality_combo.setEnabled(False)
                    self.status_label.setText('No quality options available')
            except Exception:
                pass

        def _on_output_type_changed(self, txt: str):
            # when user switches output type, refresh the quality list
            try:
                QtCore.QMetaObject.invokeMethod(self, '_apply_qualities', QtCore.Qt.QueuedConnection)
            except Exception:
                pass

        def _on_content_type_changed(self, txt: str):
            try:
                QtCore.QMetaObject.invokeMethod(self, '_apply_formats', QtCore.Qt.QueuedConnection)
                QtCore.QMetaObject.invokeMethod(self, '_apply_qualities', QtCore.Qt.QueuedConnection)
            except Exception:
                pass

        def _on_format_changed(self, txt: str):
            # format selection changed; could update UI if needed
            pass

        @QtCore.Slot()
        def _apply_formats(self):
            # populate available container formats based on content type
            try:
                video_formats = [
                    ('mp4', 'MP4'),
                    ('mkv', 'MKV'),
                    ('mov', 'MOV'),
                    ('webm', 'WEBM'),
                ]
                audio_formats = [
                    ('mp3', 'MP3'),
                    ('wav', 'WAV'),
                    ('m4a', 'M4A'),
                    ('aac', 'AAC'),
                    ('opus', 'OPUS'),
                    ('flac', 'FLAC'),
                ]
                ctype = self.content_type_combo.currentText() if hasattr(self, 'content_type_combo') else 'video'
                self.format_combo.clear()
                if ctype == 'audio':
                    for ext, label in audio_formats:
                        self.format_combo.addItem(label, ext)
                else:
                    for ext, label in video_formats:
                        self.format_combo.addItem(label, ext)
            except Exception:
                pass

        @QtCore.Slot(str)
        def _set_details(self, s: str):
            try:
                if not s:
                    self.details_label.setText('')
                    try:
                        self.details_label.setToolTip('')
                    except Exception:
                        pass
                    return
                # Elide text to avoid expanding the window when long
                avail = self.details_label.width()
                if not avail or avail < 20:
                    avail = max(300, self.width() - 200)
                fm = self.details_label.fontMetrics()
                elided = fm.elidedText(s, QtCore.Qt.ElideRight, int(avail))
                self.details_label.setText(elided)
                try:
                    self.details_label.setToolTip(s)
                except Exception:
                    pass
            except Exception:
                pass

        def _format_bytes(self, b):
            try:
                if b is None:
                    return ''
                n = float(b)
            except Exception:
                return ''
            # show in MB or GB for readability
            mb = 1024.0 * 1024.0
            gb = mb * 1024.0
            if n >= gb:
                return f"{n / gb:.2f} GB"
            if n >= mb:
                return f"{n / mb:.2f} MB"
            kb = 1024.0
            if n >= kb:
                return f"{n / kb:.2f} KB"
            return f"{int(n)} B"

        def _format_speed(self, bps):
            try:
                if not bps:
                    return ''
                n = float(bps)
            except Exception:
                return ''
            mb = 1024.0 * 1024.0
            kb = 1024.0
            if n >= mb:
                return f"{n / mb:.2f} MB/s"
            if n >= kb:
                return f"{n / kb:.2f} KB/s"
            return f"{int(n)} B/s"

        @QtCore.Slot(str)
        def _show_complete(self, path):
            self.download_btn.setEnabled(True)
            # Ensure progress bar shows fully completed
            try:
                self._set_progress(100)
            except Exception:
                try:
                    self.progress.setValue(100)
                except Exception:
                    pass
            self.status_label.setText('Done')
            try:
                QtWidgets.QMessageBox.information(self, 'Download complete', f'Download and processing finished:\n{path}')
            except Exception:
                pass

        @QtCore.Slot(str)
        def _show_error(self, msg):
            QtWidgets.QMessageBox.critical(self, 'Error', msg)
            self.fetch_btn.setEnabled(True)

        def on_download(self):
            if not self.current_info:
                QtWidgets.QMessageBox.warning(self, 'Error', 'Please fetch info first')
                return

            url = self.url_input.text().strip()
            quality = self.quality_combo.currentData()
            if not quality:
                QtWidgets.QMessageBox.warning(self, 'Error', 'Please select a quality option')
                return

            format_spec = quality.get('format')
            suffix = quality.get('label')
            content_type = self.content_type_combo.currentText()
            # normalize container value (prefer userData, fallback to display text)
            cdata = self.format_combo.currentData()
            if cdata is None:
                container = str(self.format_combo.currentText()).lower()
            else:
                container = str(cdata).lower()
            container = container.lstrip('.') if container else ''
            audio_bitrate = quality.get('bitrate') if content_type == 'audio' else None
            # choose extension for existence check
            ext = container or (quality.get('ext') or 'mp4')

            # Check for existing file and ask overwrite confirmation
            title = self.current_info.get('title') or 'untitled'
            def _sanitize_filename(n: str):
                return ''.join(c for c in n if c not in '\\/:*?"<>|').strip()
            fname = f"{_sanitize_filename(title)} - {suffix}.{ext}"
            fpath = Path(self.download_dir) / fname
            if fpath.exists():
                ans = QtWidgets.QMessageBox.question(self, 'Overwrite?', f"File '{fname}' already exists. Overwrite?", QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
                if ans != QtWidgets.QMessageBox.Yes:
                    return

            self.download_btn.setEnabled(False)

            # Submit to worker queue with concrete format spec and suffix
            future = self.worker.submit_download(url, format_spec, str(self.download_dir), content_type, container, suffix, progress_cb=self._progress_hook, audio_bitrate=audio_bitrate)

            # Attach a callback to re-enable UI when done
            def _done(fut):
                try:
                    res = fut.result()
                    if isinstance(res, dict):
                        if res.get('status') == 'error':
                            err = res.get('error') or 'Unknown error'
                            QtCore.QMetaObject.invokeMethod(self, '_show_error', QtCore.Qt.QueuedConnection, QtCore.Q_ARG(str, err))
                        elif res.get('status') == 'ok':
                            path = res.get('path') or ''
                            QtCore.QMetaObject.invokeMethod(self, '_show_complete', QtCore.Qt.QueuedConnection, QtCore.Q_ARG(str, path))
                        else:
                            QtCore.QMetaObject.invokeMethod(self, '_set_progress', QtCore.Qt.QueuedConnection, QtCore.Q_ARG(int, 100))
                    else:
                        QtCore.QMetaObject.invokeMethod(self, '_set_progress', QtCore.Qt.QueuedConnection, QtCore.Q_ARG(int, 100))
                except Exception as e:
                    QtCore.QMetaObject.invokeMethod(self, '_show_error', QtCore.Qt.QueuedConnection, QtCore.Q_ARG(str, str(e)))
                finally:
                    QtCore.QMetaObject.invokeMethod(self, '_download_done', QtCore.Qt.QueuedConnection)

            future.add_done_callback(lambda f: threading.Thread(target=_done, args=(f,), daemon=True).start())

        def _download_thread(self, url, fmt, outtmpl, out_type):
            # Deprecated: downloads now go through WorkerQueue
            pass

        def _progress_hook(self, d: dict):
            # This hook is called from the worker thread; marshal updates to the GUI thread
            try:
                stage = d.get('stage') or d.get('status') or 'info'
                prog = d.get('progress')
                msg = d.get('message') or d.get('filename') or ''
                # extract download-specific details
                downloaded_bytes = d.get('downloaded_bytes') if isinstance(d.get('downloaded_bytes'), (int, float)) else None
                total_bytes = d.get('total_bytes') if isinstance(d.get('total_bytes'), (int, float)) else None
                speed = d.get('speed') if isinstance(d.get('speed'), (int, float)) else None
                # Map stages to user-friendly text
                if stage == 'fetching':
                    text = 'Fetching metadata...'
                    pct = 0
                elif stage == 'downloading':
                    text = 'Downloading...'
                    pct = prog if isinstance(prog, int) else 0
                elif stage == 'download_finished':
                    text = 'Download complete, post-processing...'
                    pct = 90
                elif stage == 'remuxing':
                    text = 'Remuxing to MP4...'
                    pct = 92
                elif stage == 'transcoding':
                    text = 'Transcoding to MP4...'
                    pct = 50 if prog is None else prog
                elif stage == 'extracting':
                    text = 'Extracting audio...'
                    pct = prog if isinstance(prog, int) else 60
                elif stage == 'starting':
                    text = 'Starting...'
                    pct = 0
                else:
                    text = str(stage)
                    pct = prog if isinstance(prog, int) else 0

                # Build details text for download stage
                details = ''
                if stage == 'downloading':
                    sp = self._format_speed(speed)
                    left = self._format_bytes(downloaded_bytes)
                    right = self._format_bytes(total_bytes)
                    if left and right:
                        details = f"İndirme hızı: {sp} — {left} / {right}"
                    elif left:
                        details = f"İndirme hızı: {sp} — {left}"
                    else:
                        details = f"İndirme hızı: {sp}" if sp else ''

                # Update GUI on main thread
                QtCore.QMetaObject.invokeMethod(self, '_set_status', QtCore.Qt.QueuedConnection, QtCore.Q_ARG(str, text + (' ' + msg if msg else '')))
                QtCore.QMetaObject.invokeMethod(self, '_set_progress', QtCore.Qt.QueuedConnection, QtCore.Q_ARG(int, pct))
                QtCore.QMetaObject.invokeMethod(self, '_set_details', QtCore.Qt.QueuedConnection, QtCore.Q_ARG(str, details))
            except Exception:
                pass

        def choose_folder(self):
            d = QtWidgets.QFileDialog.getExistingDirectory(self, 'Choose download folder', str(self.download_dir))
            if d:
                self.download_dir = Path(d)
                self.folder_label.setText(str(self.download_dir))
                try:
                    self.folder_label.setToolTip(str(self.download_dir))
                except Exception:
                    pass

        def open_folder(self):
            import subprocess
            try:
                subprocess.Popen(['explorer', str(self.download_dir)])
            except Exception:
                QtWidgets.QMessageBox.warning(self, 'Error', 'Could not open folder')

        @QtCore.Slot(int)
        def _set_progress(self, v):
            self.progress.setValue(v)

        @QtCore.Slot(str)
        def _set_status(self, s):
            try:
                if not s:
                    self.status_label.setText('')
                    try:
                        self.status_label.setToolTip('')
                    except Exception:
                        pass
                    return
                fm = self.status_label.fontMetrics()
                avail = self.status_label.width()
                if not avail or avail < 20:
                    avail = max(200, self.width() - 200)
                elided = fm.elidedText(s, QtCore.Qt.ElideRight, int(avail))
                self.status_label.setText(elided)
                try:
                    self.status_label.setToolTip(s)
                except Exception:
                    pass
            except Exception:
                try:
                    self.status_label.setText(s)
                except Exception:
                    pass

        @QtCore.Slot()
        def _download_done(self):
            self.download_btn.setEnabled(True)
            self.status_label.setText('Ready')
            try:
                self._set_progress(0)
            except Exception:
                try:
                    self.progress.setValue(0)
                except Exception:
                    pass
            try:
                self._set_details('')
            except Exception:
                pass

else:
    # Provide a fallback stub so importing this module doesn't fail in headless/test envs
    class MainWindow:
        def __init__(self):
            raise RuntimeError('PySide6 not installed; UI not available')

