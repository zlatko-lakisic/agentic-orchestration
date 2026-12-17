import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def _load():
    path = Path(__file__).resolve().parents[1] / "speech" / "name_sheet.py"
    spec = importlib.util.spec_from_file_location("name_sheet", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ENTRIES = [
    {"word": "Konjic", "phonemes": "x", "say_like": "Konyits"},
    {"word": "Stara Ćuprija", "phonemes": "x", "say_like": "Stahrah Choopreeyah", "say_like_chatterbox": "Stara Chew-pree-ya"},
    {"word": "Međugorje", "phonemes": "x", "say_like": ""},
]


def test_plan_lists_two_files_per_name():
    mod = _load()
    jobs = mod.plan(ENTRIES, set(), "This is {name}.")
    assert [j[0] for j in jobs] == [
        "001-konjic-a-respelled.wav",
        "001-konjic-b-as-written.wav",
        "002-stara-cuprija-a-respelled.wav",
        "002-stara-cuprija-b-as-written.wav",
        "003-medjugorje-b-as-written.wav",
    ]
    assert jobs[0][2] == "This is Konyits."
    assert jobs[2][2] == "This is Stara Chew-pree-ya."
    assert [j[0] for j in mod.plan(ENTRIES, {"konjic"}, "{name}")] == [
        "001-konjic-a-respelled.wav",
        "001-konjic-b-as-written.wav",
    ]


def test_main_saves_files_and_index(tmp_path):
    mod = _load()
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, body))
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", "4")
            self.end_headers()
            self.wfile.write(b"RIFF")

    server = ThreadingHTTPServer(("localhost", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    lexicon = tmp_path / "pron_base.json"
    lexicon.write_text(json.dumps({"entries": ENTRIES}), encoding="utf-8")
    out = tmp_path / "sheet"
    try:
        code = mod.main(
            ["--lexicon", str(lexicon), "--url", f"http://localhost:{server.server_address[1]}", "--out", str(out)]
        )
    finally:
        server.shutdown()
        server.server_close()
    assert code == 0
    assert len(list(out.glob("*.wav"))) == 5
    assert seen[0] == ("/v1/audio/speech", {"text": "This is Konyits.", "voice": "default"})
    index = (out / "index.txt").read_text(encoding="utf-8")
    assert "002-stara-cuprija-b-as-written.wav\tStara Ćuprija\tThis is Stara Ćuprija." in index
