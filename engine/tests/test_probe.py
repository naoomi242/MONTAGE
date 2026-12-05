from studio_core.config import get_settings
from studio_core.probe import ProbeError, probe

import pytest


def test_probe_metadata(fixtures_dir, env):
    _root, f = fixtures_dir
    s = get_settings()

    land = probe(f["landscape"], s.ffprobe)
    assert land.kind == "video"
    assert (land.width, land.height) == (1920, 1080)
    assert land.fps == 30.0 and land.fps_fraction == "30/1"
    assert land.video_codec == "h264" and land.has_audio and land.audio_codec == "aac"
    assert 3.9 < land.duration < 4.2

    port = probe(f["portrait"], s.ffprobe)
    assert port.rotation in (90, 270)
    assert (port.display_width, port.display_height) == (1080, 1920)

    hdr = probe(f["hdr"], s.ffprobe)
    assert hdr.video_codec == "hevc" and hdr.is_hdr and hdr.color_transfer == "arib-std-b67"
    assert hdr.pix_fmt == "yuv420p10le" and not hdr.has_audio

    pal = probe(f["pal"], s.ffprobe)
    assert pal.fps == 25.0

    aud = probe(f["audio"], s.ffprobe)
    assert aud.kind == "audio" and aud.audio_sample_rate == 48000 and aud.width is None


def test_probe_corrupt(fixtures_dir, env):
    _root, f = fixtures_dir
    with pytest.raises(ProbeError):
        probe(f["corrupt"], get_settings().ffprobe)
