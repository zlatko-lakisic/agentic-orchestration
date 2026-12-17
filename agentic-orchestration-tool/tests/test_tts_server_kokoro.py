import importlib.util
from pathlib import Path


def _load():
    path = Path(__file__).resolve().parents[1] / "speech" / "tts_server_kokoro.py"
    spec = importlib.util.spec_from_file_location("tts_server_kokoro", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_voice_table_matches_the_installed_model():
    mod = _load()
    assert mod.VOICE_ALIASES["af_bella"] == 1
    assert mod.VOICE_ALIASES["af_sarah"] == 3
    assert max(mod.VOICE_ALIASES.values()) == 10
