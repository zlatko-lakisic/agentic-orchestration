from orchestration import media_render as mr


def test_default_loudness(monkeypatch):
    monkeypatch.delenv("AGENTIC_MEDIA_RENDER_LOUDNESS", raising=False)
    assert mr._narration_audio_filter() == "loudnorm=I=-16:TP=-1.5:LRA=11,apad"


def test_loudness_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("AGENTIC_MEDIA_RENDER_LOUDNESS", "off")
    assert mr._narration_audio_filter() == "apad"
