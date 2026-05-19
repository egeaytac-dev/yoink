"""
Minimal yt-dlp wrapper for metadata extraction and download.
"""

import os
from typing import Optional
import logging
import traceback
import shutil
from pathlib import Path
from contextlib import contextmanager

try:
    import yt_dlp
except Exception:
    yt_dlp = None

try:
    from backend.format_selector import make_format_selector
except Exception:
    # format_selector may not be importable at runtime if package layout differs
    make_format_selector = None

try:
    from backend.ffmpeg_worker import find_ffmpeg
except Exception:
    find_ffmpeg = None

logger = logging.getLogger(__name__)


class YTDLPWrapper:
    def __init__(self, ffmpeg_location=None):
        self.ffmpeg_location = ffmpeg_location or os.environ.get('FFMPEG_PATH')

    def ensure_available(self):
        if yt_dlp is None:
            raise RuntimeError('yt-dlp is not installed. Install via `pip install yt-dlp`')

    def _detect_js_runtime(self) -> Optional[str]:
        """Return name of a JS runtime available on PATH (deno/node) or None."""
        try:
            if shutil.which('deno'):
                return 'deno'
            if shutil.which('node'):
                return 'node'
        except Exception:
            pass
        return None

    def _vendor_js_dirs(self):
        """Return list of vendor bin dirs to prepend to PATH if present."""
        project_root = Path(__file__).resolve().parents[2]
        dirs = []
        # common vendor layout: vendor/deno/bin or vendor/node/bin or vendor/bin
        cand = project_root / 'vendor' / 'deno' / 'bin'
        if cand.exists():
            dirs.append(str(cand))
        cand = project_root / 'vendor' / 'node' / 'bin'
        if cand.exists():
            dirs.append(str(cand))
        cand = project_root / 'vendor' / 'bin'
        if cand.exists():
            dirs.append(str(cand))
        # include ffmpeg vendor too so subprocesses find it
        cand = project_root / 'vendor' / 'ffmpeg' / 'bin'
        if cand.exists():
            dirs.append(str(cand))
        return dirs

    def get_js_runtime_path(self) -> Optional[str]:
        """Return absolute path to a JS runtime executable (deno/node) if available.

        Checks system PATH first, then common `vendor/` locations under the project.
        """
        project_root = Path(__file__).resolve().parents[2]

        # On Windows we prefer an embedded vendor runtime so the packaged
        # application always uses the bundled binary. Fall back to system PATH
        # if no vendor runtime is present.
        if os.name == 'nt':
            deno = project_root / 'vendor' / 'deno' / 'bin' / 'deno.exe'
            node = project_root / 'vendor' / 'node' / 'bin' / 'node.exe'
            for cand in (deno, node):
                try:
                    if cand.exists() and cand.is_file():
                        return str(cand)
                except Exception:
                    pass

        # system PATH fallback (or primary on non-Windows platforms)
        for name in ('deno', 'node'):
            p = shutil.which(name)
            if p:
                return p

        # fallback to vendor/bin generic location
        cand_dir = project_root / 'vendor' / 'bin'
        if cand_dir.exists():
            for nm in ('deno', 'deno.exe', 'node', 'node.exe'):
                p = cand_dir / nm
                try:
                    if p.exists() and p.is_file():
                        return str(p)
                except Exception:
                    pass

        return None

    @contextmanager
    def _with_vendor_path(self):
        """Context manager that prepends vendor bin dirs to PATH for the duration.

        This ensures yt-dlp subprocesses discover vendored runtimes (deno/node)
        or a vendored ffmpeg when running inside the packaged app.
        """
        orig = os.environ.get('PATH', '')
        vendor_dirs = [d for d in self._vendor_js_dirs() if d]
        if not vendor_dirs:
            yield
            return
        try:
            os.environ['PATH'] = os.pathsep.join(vendor_dirs + [orig])
            yield
        finally:
            os.environ['PATH'] = orig

    def extract_info(self, url):
        """Return sanitized info dict (download=False)."""
        self.ensure_available()
        # warn if no JS runtime is available (some extractors require it)
        try:
            if self.get_js_runtime_path() is None:
                logging.getLogger(__name__).warning('No JavaScript runtime (deno/node) found on PATH or vendor. Some extractors may fail.')
        except Exception:
            pass
        ydl_opts = {'quiet': True, 'no_warnings': True, 'ffmpeg_location': self.ffmpeg_location}
        with self._with_vendor_path():
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
                return ydl.sanitize_info(info)

    def select_best_for_height(self, info, max_height):
        """Return a format dict best matching max_height (prefers video-only then merge)."""
        formats = info.get('formats') or []
        # prefer video-only formats first
        video_formats = [f for f in formats if f.get('vcodec') != 'none']
        video_formats_sorted = sorted(video_formats, key=lambda x: (x.get('height') or 0), reverse=True)
        for f in video_formats_sorted:
            h = f.get('height') or 0
            if h <= max_height:
                return f
        return video_formats_sorted[0] if video_formats_sorted else None

    def download(self, url, format_selector, outtmpl, progress_hook=None):
        self.ensure_available()
        # Allow passing a numeric resolution (e.g. 720) or a string like '720'.
        fs = format_selector
        if isinstance(format_selector, (int,)):
            if make_format_selector:
                fs = make_format_selector(format_selector)
        elif isinstance(format_selector, str) and format_selector.isdigit():
            if make_format_selector:
                fs = make_format_selector(int(format_selector))
        # Only set the 'format' option when a format selector/value is provided.
        # Passing None should allow yt-dlp to pick sensible defaults.
        ydl_opts = {
            'outtmpl': outtmpl,
            'ffmpeg_location': self.ffmpeg_location,
            'noplaylist': True,
        }
        if fs is not None:
            ydl_opts['format'] = fs

        # Ensure ffmpeg location is fresh (may be installed on-demand)
        try:
            if not ydl_opts.get('ffmpeg_location') and find_ffmpeg:
                ydl_opts['ffmpeg_location'] = find_ffmpeg()
        except Exception:
            pass

        # wrap the user's progress hook to normalize events
        def _wrap_hook(d):
            try:
                st = d.get('status')
            except Exception:
                st = None

            if progress_hook:
                try:
                    if st == 'downloading':
                        total = d.get('total_bytes') or d.get('total_bytes_estimate') or 0
                        downloaded = d.get('downloaded_bytes') or 0
                        speed = d.get('speed') or d.get('download_speed') or None
                        eta = d.get('eta') if isinstance(d.get('eta'), (int, float)) else None
                        perc = int(downloaded * 100 / total) if total else None
                        progress_hook({'stage': 'downloading', 'progress': perc, 'downloaded_bytes': downloaded, 'total_bytes': total, 'speed': speed, 'eta': eta, 'raw': d})
                    elif st == 'finished':
                        progress_hook({'stage': 'download_finished', 'filename': d.get('filename'), 'raw': d, 'progress': 100})
                    else:
                        progress_hook({'stage': st or 'info', 'raw': d})
                except Exception:
                    logger.exception('Error in progress hook wrapper')

        class _YTDLPLogger:
            def __init__(self, hook=None):
                self._hook = hook

            def debug(self, msg):
                self._process(msg)

            def info(self, msg):
                self._process(msg)

            def warning(self, msg):
                self._process(msg)

            def error(self, msg):
                self._process(msg)

            def _process(self, msg):
                if not self._hook:
                    return
                text = str(msg)
                try:
                    if 'Merging formats into' in text or '[Merger] Merging formats' in text:
                        self._hook({'stage': 'merging', 'message': text})
                    elif text.strip().startswith('Deleting original file') or 'Deleting original file' in text:
                        self._hook({'stage': 'merger_cleanup', 'message': text})
                    elif 'Post-processing' in text or '[PostProcessor]' in text:
                        self._hook({'stage': 'postprocessing', 'message': text})
                    else:
                        # don't spam generic info messages; only forward if they contain useful keywords
                        if 'has already been downloaded' in text or 'Skipping download' in text:
                            self._hook({'stage': 'info', 'message': text})
                except Exception:
                    pass

        if progress_hook:
            ydl_opts['progress_hooks'] = [_wrap_hook]
            # also provide a logger to catch merging/postprocessing informational messages
            ydl_opts['logger'] = _YTDLPLogger(progress_hook)

        # Inform caller that fetch/download is starting
        if progress_hook:
            try:
                progress_hook({'stage': 'fetching', 'message': 'starting extraction'})
            except Exception:
                pass

        # warn about missing JS runtime via progress hook as well
        try:
            if progress_hook and self.get_js_runtime_path() is None:
                progress_hook({'stage': 'warning', 'message': 'No JavaScript runtime (deno/node) found. Some extractors may fail; install deno or node for best results.'})
        except Exception:
            pass

        try:
            with self._with_vendor_path():
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    res = ydl.download([url])
                # inform caller that process completed (including postprocessing)
                if progress_hook:
                    try:
                        progress_hook({'stage': 'complete', 'message': 'download and postprocessing complete', 'progress': 100})
                    except Exception:
                        pass
                return res
        except Exception as e:
            # Log full traceback for diagnostics and re-raise
            logger.warning('yt-dlp download error: %s', e)
            logger.debug(traceback.format_exc())
            raise
