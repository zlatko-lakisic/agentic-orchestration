from orchestration import media_render as mr


def test_zoom_uses_enlarged_input():
    f = mr._zoompan_filter("zoom_in", seconds=3.767, fps=30, width=1080, height=1920)
    assert f.startswith("scale=3240:5760:force_original_aspect_ratio=increase:flags=lanczos,crop=3240:5760,zoompan=")
    assert f.endswith("d=113:s=1080x1920:fps=30")


def test_pan_uses_enlarged_input():
    f = mr._zoompan_filter("pan_right", seconds=2.0, fps=30, width=1080, height=1920)
    assert "crop=3240:5760,zoompan=z='1.1'" in f


def test_no_motion_keeps_plain_scale():
    f = mr._zoompan_filter("none", seconds=3, fps=30, width=1080, height=1920)
    assert f == "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30"
