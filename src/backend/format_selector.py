"""Format selection utilities for yt-dlp embedding.

Provides a callable format selector factory compatible with yt-dlp's
`format` API option. The selector prefers combined formats when available
and otherwise picks the best video-only + best audio-only for the target height.
"""
from typing import Callable

ALLOWED_RESOLUTIONS = [360, 480, 720, 1080, 1440, 2160, 4320]


def normalize_res(value) -> int:
    try:
        v = int(value)
        if v in ALLOWED_RESOLUTIONS:
            return v
    except Exception:
        pass
    # default fallback
    return 720


def make_format_selector(target_height: int) -> Callable:
    """Return a callable selector to be passed as `format` to yt-dlp.

    The returned callable receives a `ctx` dict from yt-dlp and should
    yield a format dict as documented in yt-dlp examples.
    """
    target = normalize_res(target_height)

    def selector(ctx):
        formats = ctx.get('formats') or []
        # formats are usually sorted worst->best; reverse to best->worst
        formats = sorted(formats, key=lambda f: (f.get('height') or 0, f.get('tbr') or 0), reverse=True)

        # Prefer combined formats (video+audio) not larger than target
        for f in formats:
            if f.get('vcodec') != 'none' and f.get('acodec') != 'none':
                h = f.get('height') or 0
                if h <= target:
                    # yield this combined format dict (yt-dlp expects format dicts)
                    yield f
                    return

        # No combined format suitable — pick best video-only + best audio-only
        best_video = None
        for f in formats:
            if f.get('vcodec') != 'none' and f.get('acodec') == 'none':
                h = f.get('height') or 0
                if h <= target:
                    best_video = f
                    break

        # best audio (prefer higher abr)
        best_audio = None
        audio_formats = [f for f in formats if f.get('acodec') != 'none' and f.get('vcodec') == 'none']
        if audio_formats:
            best_audio = max(audio_formats, key=lambda a: a.get('abr') or 0)

        if best_video and best_audio:
            yield {
                'format_id': f"{best_video['format_id']}+{best_audio['format_id']}",
                'ext': best_video.get('ext', 'mp4'),
                'requested_formats': [best_video, best_audio],
                'protocol': f"{best_video.get('protocol','')}+{best_audio.get('protocol','')}"
            }
            return

        # Fallback: pick the best available format not larger than target, otherwise the best overall
        for f in formats:
            h = f.get('height') or 0
            if h <= target:
                yield f
                return
        if formats:
            yield formats[0]
            return
        # No formats available at all
        yield {}

    return selector


def list_available_qualities(info):
    """Return list of available quality choices derived from yt-dlp info dict.

    Each entry is a dict: {
        'label': '1080p60',
        'format': '<format_spec>',
        'height': 1080,
        'fps': 60 or None,
        'ext': 'mp4'
    }
    """
    formats = info.get('formats') or []
    # Gather best audio candidate to merge with video-only formats
    audio_formats = [f for f in formats if f.get('acodec') != 'none' and (f.get('vcodec') == 'none' or f.get('vcodec') == 'none')]
    best_audio = None
    if audio_formats:
        best_audio = max(audio_formats, key=lambda a: a.get('abr') or 0)

    qualities = []
    seen = set()
    for f in formats:
        if f.get('vcodec') == 'none':
            continue
        height = f.get('height') or 0
        fps = int(f.get('fps')) if f.get('fps') else None
        key = (height, fps)
        if key in seen:
            continue
        seen.add(key)

        if f.get('acodec') != 'none':
            fmt_spec = f.get('format_id')
            ext = f.get('ext') or 'mp4'
        else:
            if best_audio:
                fmt_spec = f"{f.get('format_id')}+{best_audio.get('format_id')}"
                ext = f.get('ext') or best_audio.get('ext') or 'mp4'
            else:
                fmt_spec = f.get('format_id')
                ext = f.get('ext') or 'mp4'

        label = f"{height}p" + (f"{fps}fps" if fps else '')
        qualities.append({'label': label, 'format': fmt_spec, 'height': height, 'fps': fps, 'ext': ext})

    # sort by height desc, fps desc
    qualities.sort(key=lambda q: (q['height'] or 0, q['fps'] or 0), reverse=True)
    return qualities


def list_available_audio_qualities(info):
    """Return list of available audio-only quality choices.

    Each entry: {
        'label': '192k',
        'format': '<format_spec>' (format_id or 'bestaudio'),
        'bitrate': '192k',
        'ext': 'm4a' (optional)
    }
    """
    formats = info.get('formats') or []
    audio_only = [f for f in formats if f.get('acodec') != 'none' and (f.get('vcodec') == 'none' or f.get('vcodec') is None)]
    by_abr = {}
    for f in audio_only:
        abr = f.get('abr') or f.get('tbr') or 0
        try:
            abr_int = int(abr)
        except Exception:
            continue
        # choose the best format id for this abr (prefer higher tbr if present)
        cur = by_abr.get(abr_int)
        if cur is None:
            by_abr[abr_int] = f
        else:
            # prefer higher tbr or larger filesize
            if (f.get('tbr') or 0) > (cur.get('tbr') or 0):
                by_abr[abr_int] = f

    qualities = []
    for abr in sorted(by_abr.keys(), reverse=True):
        f = by_abr[abr]
        label = f"{abr}k"
        fmt = f.get('format_id') or 'bestaudio'
        ext = f.get('ext') or ''
        qualities.append({'label': label, 'format': fmt, 'bitrate': f"{abr}k", 'ext': ext})

    # Add sensible fallback options if none were discovered
    if not qualities:
        for b in (320, 256, 192, 128):
            qualities.append({'label': f"{b}k", 'format': 'bestaudio', 'bitrate': f"{b}k", 'ext': ''})
    else:
        # ensure some common targets exist (e.g., 192k) as transcode options
        common = [320, 256, 192, 128]
        present = {int(q['bitrate'].rstrip('k')) for q in qualities if q.get('bitrate')}
        for b in common:
            if b not in present:
                qualities.append({'label': f"{b}k", 'format': 'bestaudio', 'bitrate': f"{b}k", 'ext': ''})

    # sort by bitrate desc
    qualities.sort(key=lambda q: int(q['bitrate'].rstrip('k')) if q.get('bitrate') else 0, reverse=True)
    return qualities
