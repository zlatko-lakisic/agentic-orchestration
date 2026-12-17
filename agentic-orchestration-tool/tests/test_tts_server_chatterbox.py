import importlib.util
import io
import json
import threading
import urllib.request
import wave
from http.server import ThreadingHTTPServer
from pathlib import Path

import numpy as np
import pytest


def _load():
    path = Path(__file__).resolve().parents[1] / "speech" / "tts_server_chatterbox.py"
    spec = importlib.util.spec_from_file_location("tts_server_chatterbox", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeModel:
    """Stands in for Chatterbox: 0.3 s silence, a tone of 0.07 s per character, 0.3 s silence."""

    sr = 24000

    def __init__(self):
        self.calls = []

    def generate(self, text, **kwargs):
        self.calls.append((text, kwargs))
        tone = 0.3 * np.sin(np.linspace(0, 2000, int(self.sr * 0.07 * len(text)), dtype=np.float32))
        quiet = np.zeros(int(self.sr * 0.3), dtype=np.float32)
        return np.concatenate([quiet, tone, quiet])[None, :]


def _wav_info(data):
    with wave.open(io.BytesIO(data), "rb") as w:
        return w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes() / w.getframerate()


def test_speak_trims_and_adds_pause(monkeypatch):
    mod = _load()
    monkeypatch.setenv("CHATTERBOX_PAUSE_MS", "300")
    engine = mod.Engine()
    engine.model = FakeModel()
    text = "Konjic hides a nuclear bunker."
    channels, width, rate, seconds = _wav_info(engine.speak(text, None))
    assert (channels, width, rate) == (1, 2, 24000)
    assert seconds == pytest.approx(0.07 * len(text) + 0.08 + 0.3, abs=0.05)
    assert "audio_prompt_path" not in engine.model.calls[0][1]


def test_bad_take_is_refused():
    mod = _load()
    assert mod.plausible(2.0, 30)
    assert not mod.plausible(0.2, 30)
    assert not mod.plausible(20.0, 30)

    class Silent(FakeModel):
        def generate(self, text, **kwargs):
            return np.zeros((1, self.sr), dtype=np.float32)

    engine = mod.Engine()
    engine.model = Silent()
    with pytest.raises(RuntimeError):
        engine.speak("This sentence gets no audio at all.", None)


def test_voice_lookup_falls_back_to_default(tmp_path):
    mod = _load()
    (tmp_path / "default.wav").write_bytes(b"x")
    (tmp_path / "guide.wav").write_bytes(b"x")
    assert mod.resolve_voice("guide", tmp_path, "default").name == "guide.wav"
    assert mod.resolve_voice("af_sarah", tmp_path, "default").name == "default.wav"
    assert mod.resolve_voice("../secret", tmp_path, "missing") is None
    assert mod.resolve_voice("guide", None, "default") is None


def test_http_contract(tmp_path):
    mod = _load()
    mod.TtsHandler.engine = mod.Engine()
    mod.TtsHandler.engine.model = FakeModel()
    mod.TtsHandler.voice_dir = None
    mod.TtsHandler.auth_token = None
    server = ThreadingHTTPServer(("localhost", 0), mod.TtsHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://localhost:{server.server_address[1]}"
    try:
        health = json.load(urllib.request.urlopen(f"{base}/health"))
        assert health["ok"] is True and health["backend"]["name"] == "chatterbox"
        req = urllib.request.Request(
            f"{base}/v1/audio/speech",
            data=json.dumps({"input": "Stone bridge over a green river.", "voice": "af_sarah", "speed": 1.0}).encode(),
            headers={"Content-Type": "application/json"},
        )
        resp = urllib.request.urlopen(req)
        assert resp.headers["Content-Type"] == "audio/wav"
        assert _wav_info(resp.read())[:3] == (1, 2, 24000)
        unload = urllib.request.Request(f"{base}/v1/unload", data=b"", method="POST")
        assert json.load(urllib.request.urlopen(unload)) == {"ok": True, "unloaded": True}
    finally:
        server.shutdown()
        server.server_close()


class _Scripted(FakeModel):
    """Gives takes with a set pace: seconds of tone per character, one value per call."""

    def __init__(self, paces):
        super().__init__()
        self.paces = list(paces)

    def generate(self, text, **kwargs):
        pace = self.paces[min(len(self.calls), len(self.paces) - 1)]
        self.calls.append((text, kwargs))
        tone = 0.3 * np.sin(np.linspace(0, 2000, int(self.sr * pace * len(text)), dtype=np.float32))
        quiet = np.zeros(int(self.sr * 0.3), dtype=np.float32)
        return np.concatenate([quiet, tone, quiet])[None, :]


def test_default_pace_setting_is_relaxed(monkeypatch):
    mod = _load()
    monkeypatch.delenv("CHATTERBOX_CFG_WEIGHT", raising=False)
    engine = mod.Engine()
    engine.model = FakeModel()
    engine.speak("Konjic hides a nuclear bunker.", None)
    assert engine.model.calls[0][1]["cfg_weight"] == pytest.approx(0.35)


def test_fast_take_is_tried_again_and_longest_is_kept(monkeypatch):
    mod = _load()
    monkeypatch.setenv("CHATTERBOX_PAUSE_MS", "0")
    monkeypatch.delenv("CHATTERBOX_MIN_S_PER_CHAR", raising=False)
    text = "Explore the bunker built between nineteen fifty three and nineteen seventy nine."

    engine = mod.Engine()
    engine.model = _Scripted([0.035, 0.07])
    seconds = _wav_info(engine.speak(text, None))[3]
    assert len(engine.model.calls) == 2
    assert seconds == pytest.approx(0.07 * len(text) + 0.08, abs=0.05)

    engine = mod.Engine()
    engine.model = _Scripted([0.035, 0.04, 0.032])
    seconds = _wav_info(engine.speak(text, None))[3]
    assert len(engine.model.calls) == 3
    assert seconds == pytest.approx(0.04 * len(text) + 0.08, abs=0.05)


def test_fast_take_check_can_be_turned_off(monkeypatch):
    mod = _load()
    monkeypatch.setenv("CHATTERBOX_MIN_S_PER_CHAR", "0")
    engine = mod.Engine()
    engine.model = _Scripted([0.035, 0.07])
    engine.speak("Explore the bunker built between nineteen fifty three and nineteen seventy nine.", None)
    assert len(engine.model.calls) == 1
