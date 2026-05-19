from backend.format_selector import make_format_selector


def test_select_combined():
    # combined format available under target
    formats = [
        {'format_id': '137', 'vcodec': 'avc1', 'acodec': 'none', 'height': 1080, 'ext': 'mp4', 'protocol': 'https'},
        {'format_id': '248', 'vcodec': 'vp9', 'acodec': 'none', 'height': 1080, 'ext': 'webm', 'protocol': 'https'},
        {'format_id': '22', 'vcodec': 'avc1', 'acodec': 'mp4a', 'height': 720, 'ext': 'mp4', 'protocol': 'https'},
        {'format_id': '140', 'vcodec': 'none', 'acodec': 'mp4a', 'abr': 128, 'ext': 'm4a', 'protocol': 'https'},
    ]
    ctx = {'formats': formats}
    sel = make_format_selector(720)
    gen = sel(ctx)
    out = next(gen)
    assert out == '22' or (isinstance(out, dict) and out.get('ext') == 'mp4')


def test_select_video_audio_merge():
    formats = [
        {'format_id': '137', 'vcodec': 'avc1', 'acodec': 'none', 'height': 1080, 'ext': 'mp4', 'protocol': 'https'},
        {'format_id': '299', 'vcodec': 'av1', 'acodec': 'none', 'height': 2160, 'ext': 'mp4', 'protocol': 'https'},
        {'format_id': '251', 'vcodec': 'none', 'acodec': 'opus', 'abr': 160, 'ext': 'webm', 'protocol': 'https'},
    ]
    ctx = {'formats': formats}
    sel = make_format_selector(1080)
    out = next(sel(ctx))
    # Should prefer a combined best under 1080; none exists, so expects merging 137+251
    assert isinstance(out, dict) and '137' in out['format_id']
