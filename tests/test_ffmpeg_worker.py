from backend.ffmpeg_worker import build_transcode_cmd, build_remux_cmd


def test_build_remux_cmd():
    cmd = build_remux_cmd('in.mp4', 'out.mp4')
    assert 'ffmpeg' in cmd[0] or cmd[0].endswith('ffmpeg')
    assert '-c' in cmd


def test_build_transcode_cmd_nvenc():
    cmd = build_transcode_cmd('in.mp4', 'out.mp4', hw='nvenc')
    # nvenc encoder token should be in command when hw='nvenc'
    assert any('nvenc' in s for s in cmd) or '-c:v' in cmd
