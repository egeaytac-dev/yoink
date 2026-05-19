"""Simple ffmpeg helper: detect ffmpeg, build remux/transcode commands.

Utilities here try to avoid running ffmpeg at import time and instead build
commands that can be executed by a caller. When ffmpeg is not present the
builders still return sensible commands that may fail at runtime. This module
also offers a best-effort automatic installer for Windows: it will download a
static ffmpeg build into `vendor/ffmpeg` under the project root when missing.
"""
import shutil
import subprocess
import platform
import tempfile
import zipfile
import os
from pathlib import Path
from typing import List, Dict, Optional, Callable, Any
import re

try:
    import requests
except Exception:
    requests = None


PROJECT_ROOT = Path(__file__).resolve().parents[2]
VENDOR_FFMPEG_DIR = PROJECT_ROOT / 'vendor' / 'ffmpeg'


def _download_and_extract_zip(url: str, target_dir: Path) -> Optional[Path]:
    """Download a zip from `url` and extract into `target_dir`. Returns path to ffmpeg binary if found."""
    target_dir.mkdir(parents=True, exist_ok=True)
    tmp_zip = target_dir / 'ffmpeg_download.zip'
    try:
        if requests is None:
            # fallback to builtin urllib
            import urllib.request
            with urllib.request.urlopen(url, timeout=30) as resp, open(tmp_zip, 'wb') as f:
                f.write(resp.read())
        else:
            with requests.get(url, stream=True, timeout=30) as r:
                if r.status_code != 200:
                    return None
                with open(tmp_zip, 'wb') as f:
                    for chunk in r.iter_content(chunk_size=8192):
                        if chunk:
                            f.write(chunk)

        # extract
        with zipfile.ZipFile(tmp_zip, 'r') as z:
            z.extractall(target_dir)

        # find ffmpeg(.exe) in extracted tree
        exe_name = 'ffmpeg.exe' if platform.system() == 'Windows' else 'ffmpeg'
        for p in target_dir.rglob(exe_name):
            # copy to vendor/bin
            bin_dir = target_dir / 'bin'
            bin_dir.mkdir(parents=True, exist_ok=True)
            dest = bin_dir / exe_name
            try:
                # try copy
                shutil.copy2(p, dest)
                dest.chmod(0o755)
                return dest
            except Exception:
                try:
                    # last resort: move
                    shutil.move(str(p), str(dest))
                    dest.chmod(0o755)
                    return dest
                except Exception:
                    continue
        return None
    finally:
        try:
            if tmp_zip.exists():
                tmp_zip.unlink()
        except Exception:
            pass


def find_ffmpeg() -> Optional[str]:
    """Return path to ffmpeg executable or None.

    Search order: vendor/ffmpeg/bin/ffmpeg(.exe) under project, then PATH. If
    not found and running on Windows, attempt to download a static build into
    vendor/ffmpeg and return the path if successful.
    """
    # check vendor location first
    exe_name = 'ffmpeg.exe' if platform.system() == 'Windows' else 'ffmpeg'
    vendor_bin = VENDOR_FFMPEG_DIR / 'bin' / exe_name
    if vendor_bin.exists():
        return str(vendor_bin)

    # then system PATH
    sys_path = shutil.which('ffmpeg')
    if sys_path:
        return sys_path

    # Attempt automatic install on Windows (best-effort)
    if platform.system() == 'Windows':
        # Known stable build provider (gyan.dev) essentials build
        candidates = [
            'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip',
            'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-full.zip',
        ]
        for url in candidates:
            try:
                found = _download_and_extract_zip(url, VENDOR_FFMPEG_DIR)
                if found:
                    return str(found)
            except Exception:
                continue

    return None


def _run_cmd(cmd: List[str]):
    return subprocess.run(cmd, check=True)


def _parse_time_to_seconds(t: str) -> float:
    # parse formats like HH:MM:SS.some or H:MM:SS
    parts = t.split(':')
    if len(parts) == 3:
        h, m, s = parts
        return int(h) * 3600 + int(m) * 60 + float(s)
    if len(parts) == 2:
        m, s = parts
        return int(m) * 60 + float(s)
    try:
        return float(t)
    except Exception:
        return 0.0


def _ffprobe_get_duration(input_path: str) -> Optional[float]:
    """Try to read media duration using ffprobe (if available)."""
    ffmpeg_path = find_ffmpeg()
    ffprobe_path = None
    if ffmpeg_path:
        candidate = Path(ffmpeg_path).with_name('ffprobe')
        if platform.system() == 'Windows':
            candidate = candidate.with_suffix('.exe')
        if candidate.exists():
            ffprobe_path = str(candidate)
    if ffprobe_path is None:
        ffprobe_path = shutil.which('ffprobe')
    if not ffprobe_path:
        return None
    try:
        p = subprocess.run([ffprobe_path, '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=noprint_wrappers=1:nokey=1', str(input_path)],
                           capture_output=True, text=True, check=True, timeout=10)
        out = p.stdout.strip()
        if out:
            return float(out)
    except Exception:
        return None
    return None


def _run_ffmpeg_with_progress(cmd: List[str], input_path: Optional[str] = None, progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None, stage: str = 'processing'):
    """Run ffmpeg command streaming stderr and call `progress_cb` with progress updates.

    progress_cb receives dicts like: {'stage': stage, 'progress': int_or_none, 'message': text, 'raw': raw_line}
    """
    duration = None
    if input_path:
        try:
            duration = _ffprobe_get_duration(input_path)
        except Exception:
            duration = None

    # spawn process and stream stderr
    # Use explicit UTF-8 decoding with replacement for undecodable bytes to
    # avoid UnicodeDecodeError on Windows when ffmpeg emits bytes outside
    # the system encoding.
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='replace')
    if not p.stderr:
        # fallback to simple run
        res = p.wait()
        if res != 0:
            raise subprocess.CalledProcessError(res, cmd)
        return subprocess.CompletedProcess(cmd, res)

    dur_found = duration is not None
    try:
        for raw_line in p.stderr:
            line = raw_line.strip()
            if not line:
                continue

            # try to extract Duration line if we don't have it yet
            if (not dur_found) and 'Duration:' in line:
                m = re.search(r'Duration:\s*(\d+:\d+:\d+(?:\.\d+)?)', line)
                if m:
                    try:
                        duration = _parse_time_to_seconds(m.group(1))
                        dur_found = True
                    except Exception:
                        pass

            # extract current time
            mtime = re.search(r'time=(\d+:\d+:\d+(?:\.\d+)?)', line)
            pct = None
            if mtime:
                try:
                    tsec = _parse_time_to_seconds(mtime.group(1))
                    if duration and duration > 0:
                        pct = int(min(100, (tsec / duration) * 100))
                except Exception:
                    pct = None

            # emit progress callback
            if progress_cb:
                try:
                    progress_cb({'stage': stage, 'progress': pct, 'message': line, 'raw': raw_line})
                except Exception:
                    pass

        rc = p.wait()
        if rc != 0:
            raise subprocess.CalledProcessError(rc, cmd)
        return subprocess.CompletedProcess(cmd, rc)
    finally:
        try:
            if p.stderr:
                p.stderr.close()
        except Exception:
            pass


def build_remux_cmd(input_path: str, output_path: str) -> List[str]:
    ffmpeg = find_ffmpeg() or 'ffmpeg'
    return [ffmpeg, '-y', '-i', str(input_path), '-c', 'copy', str(output_path)]


def remux_copy(input_path: str, output_path: str, run: bool = True, progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None):
    cmd = build_remux_cmd(input_path, output_path)
    if run:
        return _run_ffmpeg_with_progress(cmd, input_path=input_path, progress_cb=progress_cb, stage='remuxing')
    return cmd


def get_ffmpeg_encoders(ffmpeg_cmd: str = None) -> List[str]:
    ffmpeg = ffmpeg_cmd or find_ffmpeg() or 'ffmpeg'
    try:
        p = subprocess.run([ffmpeg, '-hide_banner', '-encoders'], capture_output=True, text=True, check=True)
        out = p.stdout
        encoders = []
        for line in out.splitlines():
            parts = line.strip().split()
            if parts and parts[0] and parts[0][0].isalpha():
                # lines with encoders usually start with flags then encoder name
                # safe-parse: find token like 'h264_nvenc'
                for tok in parts:
                    if '_' in tok or tok.startswith('h264') or tok.startswith('hevc'):
                        encoders.append(tok)
        return sorted(set(encoders))
    except Exception:
        return []


def detect_hw_accels() -> Dict[str, bool]:
    """Return dict with common hwaccel availability flags."""
    enc = get_ffmpeg_encoders()
    return {
        'nvenc': any('nvenc' in e for e in enc),
        'qsv': any('qsv' in e for e in enc),
        'vaapi': any('vaapi' in e for e in enc) or any('vaapi' in e for e in enc),
        'amf': any('amf' in e for e in enc) or any('h264_amf' in e for e in enc),
    }


def build_transcode_cmd(input_path: str, output_path: str, codec: str = 'libx264', preset: str = 'fast', crf: int = 23, hw: str = None) -> List[str]:
    ffmpeg = find_ffmpeg() or 'ffmpeg'
    cmd = [ffmpeg, '-y', '-i', str(input_path)]
    if hw:
        # simple mapping: prefer encoder name if present
        if hw == 'nvenc':
            # choose encoder based on requested codec
            c = (codec or '').lower()
            if '264' in c or 'x264' in c or 'h264' in c:
                enc = 'h264_nvenc'
            elif 'hevc' in c or 'h265' in c or 'h.265' in c:
                enc = 'hevc_nvenc'
            else:
                enc = 'h264_nvenc'
            cmd += ['-c:v', enc]
        elif hw == 'qsv':
            enc = 'h264_qsv'
            cmd += ['-c:v', enc]
        elif hw == 'vaapi':
            # vaapi requires additional device flags on Linux; keep simple
            cmd += ['-c:v', 'h264_vaapi']
        else:
            cmd += ['-c:v', codec]
    else:
        cmd += ['-c:v', codec]

    cmd += ['-preset', preset, '-crf', str(crf), '-c:a', 'aac', '-b:a', '192k', str(output_path)]
    return cmd


def transcode_to_mp4(input_path: str, output_path: str, codec: str = 'libx264', preset: str = 'fast', crf: int = 23, hwaccel: str = None, run: bool = True, progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None):
    cmd = build_transcode_cmd(input_path, output_path, codec=codec, preset=preset, crf=crf, hw=hwaccel)
    if run:
        return _run_ffmpeg_with_progress(cmd, input_path=input_path, progress_cb=progress_cb, stage='transcoding')
    return cmd


def extract_audio(input_path: str, output_path: str, container: str = 'mp3', bitrate: Optional[str] = None, run: bool = True, progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None):
    """Extract/transcode audio to the requested container/codec.

    Supports common targets: mp3, m4a/aac, opus, wav, flac. If an unknown
    container is requested, falls back to AAC in an appropriate container.
    """
    ffmpeg = find_ffmpeg() or 'ffmpeg'
    c = (container or 'mp3').lower().lstrip('.')
    cmd = [ffmpeg, '-y', '-i', str(input_path), '-vn']

    if c in ('mp3', 'mpga'):
        br = bitrate or '192k'
        cmd += ['-c:a', 'libmp3lame', '-b:a', br, str(output_path)]
    elif c in ('m4a', 'aac'):
        br = bitrate or '192k'
        cmd += ['-c:a', 'aac', '-b:a', br, str(output_path)]
    elif c in ('opus', 'ogg'):
        br = bitrate or '128k'
        cmd += ['-c:a', 'libopus', '-b:a', br, str(output_path)]
    elif c in ('wav', 'wave'):
        # WAV: uncompressed PCM
        cmd += ['-c:a', 'pcm_s16le', str(output_path)]
    elif c in ('flac',):
        cmd += ['-c:a', 'flac', str(output_path)]
    else:
        # fallback to AAC
        br = bitrate or '192k'
        cmd += ['-c:a', 'aac', '-b:a', br, str(output_path)]

    if run:
        return _run_ffmpeg_with_progress(cmd, input_path=input_path, progress_cb=progress_cb, stage='extracting')
    return cmd


def extract_audio_to_mp3(input_path: str, output_path: str, bitrate: str = '192k', run: bool = True, progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None):
    return extract_audio(input_path, output_path, container='mp3', bitrate=bitrate, run=run, progress_cb=progress_cb)
