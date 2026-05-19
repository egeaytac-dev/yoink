"""Background worker queue for download + postprocess tasks."""
import concurrent.futures
import threading
import time
from pathlib import Path
import shutil
import logging

from .ytdlp_wrapper import YTDLPWrapper
from .ffmpeg_worker import build_remux_cmd, remux_copy, build_transcode_cmd, transcode_to_mp4, detect_hw_accels
import traceback

logger = logging.getLogger(__name__)


class WorkerQueue:
    def __init__(self, max_workers: int = 2, ffmpeg_location: str = None):
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=max_workers)
        self.ydl = YTDLPWrapper(ffmpeg_location=ffmpeg_location)

    def submit_download(self, url: str, format_spec, out_dir: str, content_type: str = 'video', container: str = 'mp4', suffix: str = None, progress_cb=None, audio_bitrate: str = None):
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        future = self.executor.submit(self._download_task, url, format_spec, str(out_dir), content_type, container, suffix, progress_cb, audio_bitrate)
        return future

    def _download_task(self, url, format_spec, out_dir, content_type, container, suffix, progress_cb, audio_bitrate=None):
        # Download using yt-dlp (or simulate if unavailable), then post-process with ffmpeg as needed.
        start_time = time.time()
        out_dir_p = Path(out_dir)
        safe_suffix = suffix or 'orig'
        outtmpl = str(out_dir_p / f'%(title)s - {safe_suffix}.%(ext)s')

        try:
            # helper: remove temp variants created during processing
            def _cleanup_temp_variants(path):
                try:
                    ppath = Path(path)
                    for child in ppath.parent.iterdir():
                        if not child.is_file():
                            continue
                        name = child.name
                        if name == ppath.name:
                            continue
                        if '.converted.' in name or '.extracted.' in name:
                            try:
                                child.unlink()
                            except Exception:
                                pass
                except Exception:
                    pass

            # perform download with fallback handling for unsupported format specs
            if progress_cb:
                try:
                    progress_cb({'stage': 'starting', 'message': 'starting download'})
                except Exception:
                    pass

            try:
                self.ydl.download(url, format_spec, outtmpl, progress_hook=progress_cb)
            except Exception as e:
                msg = str(e) or ''
                # Detect common yt-dlp message for unavailable requested format and retry with an
                # extractor-aware fallback that selects an actually available format id.
                if 'Requested format is not available' in msg or 'Requested formats are not available' in msg or 'format is not available' in msg:
                    if progress_cb:
                        try:
                            progress_cb({'stage': 'warning', 'message': 'requested format not available, selecting fallback from extractor info'})
                        except Exception:
                            pass

                    # Try to inspect extractor info and pick an available format id/pair
                    fallback = None
                    try:
                        info = self.ydl.extract_info(url)
                        formats = info.get('formats') or []
                        # map format_id -> format dict for quick lookup
                        id_map = {str(f.get('format_id')): f for f in formats if f.get('format_id') is not None}

                        # Helper selectors
                        combined = [f for f in formats if f.get('vcodec') != 'none' and f.get('acodec') != 'none']
                        video_only = [f for f in formats if f.get('vcodec') != 'none' and (not f.get('acodec') or f.get('acodec') == 'none')]
                        audio_only = [f for f in formats if f.get('acodec') != 'none' and (not f.get('vcodec') or f.get('vcodec') == 'none')]

                        # If original spec explicitly referenced format ids (e.g. "123+456"), prefer any that exist
                        try:
                            orig = format_spec or ''
                            if isinstance(orig, str) and '+' in orig:
                                parts = [p.strip() for p in orig.split('+') if p.strip()]
                                if parts and all(p in id_map for p in parts):
                                    fallback = orig
                        except Exception:
                            fallback = None

                        # If we didn't select a valid explicit id, try best combined format
                        if not fallback:
                            if combined:
                                # prefer by height then tbr
                                combined_sorted = sorted(combined, key=lambda f: ((f.get('height') or 0), (f.get('tbr') or 0)), reverse=True)
                                fallback = combined_sorted[0].get('format_id')

                        # If still nothing, try best video-only + best audio-only
                        if not fallback:
                            if video_only and audio_only:
                                best_v = sorted(video_only, key=lambda f: ((f.get('height') or 0), (f.get('tbr') or 0)), reverse=True)[0]
                                best_a = sorted(audio_only, key=lambda f: ((f.get('abr') or f.get('tbr') or 0)), reverse=True)[0]
                                if best_v and best_a:
                                    fallback = f"{best_v.get('format_id')}+{best_a.get('format_id')}"

                        # Audio-only fallback: pick best audio format id if available
                        if not fallback and content_type == 'audio':
                            if audio_only:
                                best_a = sorted(audio_only, key=lambda f: ((f.get('abr') or f.get('tbr') or 0)), reverse=True)[0]
                                fallback = best_a.get('format_id')

                        # Final generic fallbacks
                        if not fallback:
                            if content_type == 'audio':
                                fallback = 'bestaudio'
                            else:
                                # Let yt-dlp choose sensible defaults (None) or try bestvideo+bestaudio
                                # prefer explicit generic pair because some extractors need it
                                fallback = 'bestvideo+bestaudio'

                        if progress_cb:
                            try:
                                progress_cb({'stage': 'warning', 'message': f'fallback format selected: {fallback}'})
                            except Exception:
                                pass

                        # Attempt download with chosen fallback
                        try:
                            self.ydl.download(url, fallback, outtmpl, progress_hook=progress_cb)
                        except Exception:
                            # re-raise to be handled by outer except
                            raise
                    except Exception:
                        # If anything goes wrong while choosing fallback, fall back to the previous simple strategy
                        try:
                            if content_type == 'audio':
                                fallback = 'bestaudio'
                            else:
                                fallback = None
                            self.ydl.download(url, fallback, outtmpl, progress_hook=progress_cb)
                        except Exception:
                            raise
                else:
                    raise

            # find recently created media file(s)
            allowed_exts = {'.mp4', '.mkv', '.webm', '.m4a', '.mp3', '.mov', '.flv', '.ts', '.aac', '.ogg', '.opus'}
            candidates = []
            for p in out_dir_p.iterdir():
                try:
                    if not p.is_file():
                        continue
                    if p.suffix.lower() in allowed_exts and p.stat().st_mtime >= start_time - 10 and p.stat().st_size > 0:
                        candidates.append(p)
                except Exception:
                    continue

            if not candidates:
                # fallback: pick newest media file in the folder
                all_media = [p for p in out_dir_p.iterdir() if p.is_file() and p.suffix.lower() in allowed_exts and p.stat().st_size > 0]
                if all_media:
                    downloaded = max(all_media, key=lambda p: p.stat().st_mtime)
                else:
                    return {'status': 'ok', 'path': str(out_dir_p), 'message': 'no output file detected'}
            else:
                downloaded = max(candidates, key=lambda p: p.stat().st_mtime)

            # Normalize container and prepare safe target paths
            container = (container or '').lower().lstrip('.')
            if content_type == 'video':
                if not container:
                    container = 'mp4'
                target_ext = '.' + container
                try:
                    same = downloaded.resolve() == downloaded.with_suffix(target_ext).resolve()
                except Exception:
                    same = False
                dest_final = downloaded.with_suffix(target_ext)
                # if dest would overwrite input, write to a temp path then move
                if same:
                    dest_temp = downloaded.parent / (downloaded.stem + f'.converted.{container}')
                else:
                    dest_temp = dest_final

                # try remux first (copy streams into desired container)
                try:
                    if progress_cb:
                        progress_cb({'stage': 'remuxing', 'message': f'remuxing to {container}'})
                    remux_copy(str(downloaded), str(dest_temp), run=True, progress_cb=progress_cb)
                    # if we used a temp path, move to final
                    if dest_temp != dest_final:
                        try:
                            if dest_final.exists():
                                dest_final.unlink()
                        except Exception:
                            pass
                        shutil.move(str(dest_temp), str(dest_final))
                    # remove original downloaded file if different
                    try:
                        if downloaded.exists() and downloaded.resolve() != Path(dest_final).resolve():
                            downloaded.unlink()
                    except Exception:
                        pass
                    # cleanup auxiliary temp variants
                    try:
                        _cleanup_temp_variants(dest_final)
                    except Exception:
                        pass
                    return {'status': 'ok', 'path': str(dest_final)}
                except Exception:
                    # remux failed; transcode into the desired container
                    if progress_cb:
                        progress_cb({'stage': 'transcoding', 'message': f'remux failed, transcoding to {container}'})
                    hw = detect_hw_accels()
                    chosen_hw = None
                    for k in ('nvenc', 'qsv', 'vaapi'):
                        if hw.get(k):
                            chosen_hw = k
                            break
                    try:
                        transcode_to_mp4(str(downloaded), str(dest_temp), hwaccel=chosen_hw, run=True, progress_cb=progress_cb)
                        if dest_temp != dest_final:
                            try:
                                if dest_final.exists():
                                    dest_final.unlink()
                            except Exception:
                                pass
                            shutil.move(str(dest_temp), str(dest_final))
                        # cleanup original
                        try:
                            if downloaded.exists() and downloaded.resolve() != Path(dest_final).resolve():
                                downloaded.unlink()
                        except Exception:
                            pass
                        try:
                            _cleanup_temp_variants(dest_final)
                        except Exception:
                            pass
                        return {'status': 'ok', 'path': str(dest_final)}
                    except Exception as ex:
                        # cleanup temp file if exists
                        try:
                            if dest_temp.exists() and dest_temp != dest_final:
                                dest_temp.unlink()
                        except Exception:
                            pass
                        try:
                            _cleanup_temp_variants(downloaded)
                        except Exception:
                            pass
                        return {'status': 'error', 'error': str(ex), 'traceback': traceback.format_exc()}

            elif content_type == 'audio':
                if not container:
                    container = 'mp3'
                target_ext = '.' + container
                try:
                    same = downloaded.resolve() == downloaded.with_suffix(target_ext).resolve()
                except Exception:
                    same = False
                dest_final = downloaded.with_suffix(target_ext)
                if same:
                    dest_temp = downloaded.parent / (downloaded.stem + f'.extracted.{container}')
                else:
                    dest_temp = dest_final
                try:
                    if progress_cb:
                        progress_cb({'stage': 'extracting', 'message': f'extracting audio to {container}'})
                    from .ffmpeg_worker import extract_audio

                    br = audio_bitrate or None
                    extract_audio(str(downloaded), str(dest_temp), container=container, bitrate=br, run=True, progress_cb=progress_cb)
                    if dest_temp != dest_final:
                        try:
                            if dest_final.exists():
                                dest_final.unlink()
                        except Exception:
                            pass
                        shutil.move(str(dest_temp), str(dest_final))
                    # remove original downloaded file if different
                    try:
                        if downloaded.exists() and downloaded.resolve() != Path(dest_final).resolve():
                            downloaded.unlink()
                    except Exception:
                        pass
                    try:
                        _cleanup_temp_variants(dest_final)
                    except Exception:
                        pass
                    return {'status': 'ok', 'path': str(dest_final)}
                except Exception as ex:
                    try:
                        if dest_temp.exists() and dest_temp != dest_final:
                            dest_temp.unlink()
                    except Exception:
                        pass
                    try:
                        _cleanup_temp_variants(downloaded)
                    except Exception:
                        pass
                    return {'status': 'error', 'error': str(ex), 'traceback': traceback.format_exc()}

            # default: return the downloaded file path
            return {'status': 'ok', 'path': str(downloaded)}

        except Exception as e:
            tb = traceback.format_exc()
            logger.warning('download failed: %s', e)
            logger.debug(tb)
            # Return detailed error to caller/UI so it can show diagnostics
            return {'status': 'error', 'error': str(e), 'traceback': tb, 'hint': 'Check yt-dlp installation and JavaScript runtime (deno) for some extractors.'}
