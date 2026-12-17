#!/usr/bin/env python3
"""Chatterbox speech server for AO: POST /v1/audio/speech returns audio/wav.

Same contract as the Kokoro speech server, so AO's tts_runtime needs no change:
  GET  /health            status as JSON
  POST /v1/audio/speech   JSON {"text" or "input", "voice", "speed"} -> WAV, mono, 16 bit
  POST /v1/unload         free the model and its VRAM (AO calls this when it needs the GPU)

AO sends one sentence per request and joins the WAV files, so every reply has the same
format and ends with a short pause.

Environment:
  CHATTERBOX_DEVICE         cuda (default) or cpu
  CHATTERBOX_VOICE_DIR      folder with reference clips named <voice>.wav
  CHATTERBOX_DEFAULT_VOICE  clip name used when the requested voice has no clip (default: default)
  CHATTERBOX_EXAGGERATION   0.25 to 2.0, default 0.5 (higher is livelier)
  CHATTERBOX_CFG_WEIGHT     0.0 to 1.0, default 0.35 (lower is slower and more relaxed)
  CHATTERBOX_TEMPERATURE    0.05 to 2.0, default 0.8
  CHATTERBOX_PAUSE_MS       silence added after each sentence, default 300
  CHATTERBOX_MIN_S_PER_CHAR default 0.045. A take with fewer seconds per character than this
                            may have dropped a word: it is tried again and the longest take
                            is kept. 0 turns this off.
  AGENTIC_SPEECH_TOKEN      optional bearer token
"""
from __future__ import annotations

import argparse
import gc
import io
import json
import os
import re
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

MAX_CHARS = 800
MAX_ATTEMPTS = 3
_VOICE_NAME_RE = re.compile(r"[^a-z0-9_-]")


def env_float(name: str, default: float, low: float, high: float) -> float:
    try:
        value = float(os.environ.get(name, "") or default)
    except ValueError:
        value = default
    return max(low, min(high, value))


def resolve_voice(voice: Any, voice_dir: Path | None, default_voice: str) -> Path | None:
    """Reference clip for a voice name, or None for the model's built-in voice.

    Unknown names fall back to the default clip, so a Kokoro voice name sent by an
    older setting does not break a request.
    """
    if voice_dir is None or not voice_dir.is_dir():
        return None
    for name in (str(voice or ""), default_voice):
        key = _VOICE_NAME_RE.sub("", name.strip().lower())
        if key:
            clip = voice_dir / f"{key}.wav"
            if clip.is_file():
                return clip
    return None


def trim_silence(samples: Any, rate: int, *, threshold: float = 0.01, keep_ms: int = 40) -> Any:
    """Cut silence from both ends, keeping keep_ms so words are not clipped."""
    import numpy as np

    pcm = np.asarray(samples, dtype=np.float32).reshape(-1)
    loud = np.flatnonzero(np.abs(pcm) > threshold)
    if loud.size == 0:
        return pcm[:0]
    keep = int(rate * keep_ms / 1000)
    return pcm[max(0, int(loud[0]) - keep): min(pcm.size, int(loud[-1]) + keep + 1)]


def plausible(seconds: float, chars: int) -> bool:
    """False when the audio is far too short or too long for the text (a bad take)."""
    if chars < 12:
        return seconds > 0.15
    return 0.03 * chars <= seconds <= 0.2 * chars + 1.0


def to_wav_bytes(samples: Any, rate: int) -> bytes:
    import numpy as np

    pcm = np.clip(np.asarray(samples, dtype=np.float32).reshape(-1), -1.0, 1.0)
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((pcm * 32767.0).astype(np.int16).tobytes())
    return out.getvalue()


class Engine:
    """Holds the model. All calls into the model are in load() and synthesize()."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.model: Any = None
        self.device = (os.environ.get("CHATTERBOX_DEVICE") or "cuda").strip()

    def load(self) -> None:
        if self.model is not None:
            return
        from chatterbox.tts import ChatterboxTTS

        t0 = time.time()
        self.model = ChatterboxTTS.from_pretrained(device=self.device)
        print(f"[tts] chatterbox loaded on {self.device} in {time.time() - t0:.1f}s", file=sys.stderr)

    def synthesize(self, text: str, voice_path: Path | None) -> tuple[Any, int]:
        """One take: (mono float samples, sample rate)."""
        self.load()
        kwargs: dict[str, Any] = {
            "exaggeration": env_float("CHATTERBOX_EXAGGERATION", 0.5, 0.25, 2.0),
            "cfg_weight": env_float("CHATTERBOX_CFG_WEIGHT", 0.35, 0.0, 1.0),
            "temperature": env_float("CHATTERBOX_TEMPERATURE", 0.8, 0.05, 2.0),
        }
        if voice_path is not None:
            kwargs["audio_prompt_path"] = str(voice_path)
        wav = self.model.generate(text, **kwargs)
        if hasattr(wav, "detach"):
            wav = wav.detach().cpu().numpy()
        return wav, int(self.model.sr)

    def unload(self) -> bool:
        with self.lock:
            had = self.model is not None
            self.model = None
            gc.collect()
            try:
                import torch

                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:  # noqa: BLE001 - freeing memory is best effort
                pass
            return had

    def speak(self, text: str, voice_path: Path | None) -> bytes:
        """WAV for one sentence: trimmed, checked, with a pause at the end.

        A take that is faster than CHATTERBOX_MIN_S_PER_CHAR may have dropped a word,
        so it is tried again and the longest usable take is kept.
        """
        import numpy as np

        pause_ms = env_float("CHATTERBOX_PAUSE_MS", 300.0, 0.0, 2000.0)
        min_s_per_char = env_float("CHATTERBOX_MIN_S_PER_CHAR", 0.045, 0.0, 0.2)
        chars = len(text)
        with self.lock:
            last = "no attempt"
            best: tuple[float, Any, int] | None = None  # longest usable take so far
            takes = 0
            for attempt in range(1, MAX_ATTEMPTS + 1):
                takes = attempt
                samples, rate = self.synthesize(text, voice_path)
                pcm = trim_silence(samples, rate)
                seconds = pcm.size / float(rate)
                if not plausible(seconds, chars):
                    last = f"{seconds:.2f}s of audio for {chars} characters"
                    print(f"[tts] take {attempt} rejected: {last}", file=sys.stderr)
                    continue
                if best is None or seconds > best[0]:
                    best = (seconds, pcm, rate)
                if chars < 12 or seconds >= min_s_per_char * chars:
                    break
                print(
                    f"[tts] take {attempt} is fast: {seconds:.2f}s of audio for {chars} characters",
                    file=sys.stderr,
                )
            if best is None:
                raise RuntimeError(f"no usable take after {MAX_ATTEMPTS} attempts ({last})")
            seconds, pcm, rate = best
            print(
                f"[tts] audio_s={seconds:.2f} chars={chars} "
                f"chars_per_s={chars / max(seconds, 0.01):.1f} takes={takes}",
                file=sys.stderr,
            )
            pause = np.zeros(int(rate * pause_ms / 1000.0), dtype=np.float32)
            return to_wav_bytes(np.concatenate([pcm, pause]), rate)


class TtsHandler(BaseHTTPRequestHandler):
    engine = Engine()
    voice_dir: Path | None = None
    default_voice = "default"
    auth_token: str | None = None

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("%s - - [%s] %s\n" % (self.address_string(), self.log_date_time_string(), fmt % args))

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _unauthorized(self) -> bool:
        if not self.auth_token:
            return False
        if self.headers.get("Authorization", "").strip() != f"Bearer {self.auth_token}":
            self.send_error(401, "Unauthorized")
            return True
        return False

    def do_GET(self) -> None:  # noqa: N802
        if self.path in ("/", "/health"):
            self._json(
                200,
                {
                    "ok": True,
                    "engine": "chatterbox",
                    "backend": {"name": "chatterbox"},
                    "loaded": self.engine.model is not None,
                    "default_voice": self.default_voice,
                },
            )
            return
        self.send_error(404, "Not found")

    def do_POST(self) -> None:  # noqa: N802
        if self.path not in ("/v1/audio/speech", "/v1/unload"):
            self.send_error(404, "Not found")
            return
        if self._unauthorized():
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length) if length else b""
        if self.path == "/v1/unload":
            self._json(200, {"ok": True, "unloaded": self.engine.unload()})
            return
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self.send_error(400, "invalid json")
            return
        text = str(payload.get("text") or payload.get("input") or "").strip()[:MAX_CHARS]
        if not text:
            self.send_error(400, "missing text")
            return
        clip = resolve_voice(payload.get("voice"), self.voice_dir, self.default_voice)
        t0 = time.time()
        try:
            data = self.engine.speak(text, clip)
        except Exception as exc:  # noqa: BLE001
            print(f"[tts] generate failed: {exc}", file=sys.stderr)
            self.send_error(500, "tts failed")
            return
        print(
            f"[tts] chars={len(text)} voice={clip.stem if clip else 'built-in'} "
            f"ms={(time.time() - t0) * 1000:.0f} bytes={len(data)}",
            file=sys.stderr,
        )
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main() -> int:
    parser = argparse.ArgumentParser(description="Chatterbox speech server for AO", allow_abbrev=False)
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=8093)
    parser.add_argument("--voice-dir", default=os.environ.get("CHATTERBOX_VOICE_DIR", ""))
    parser.add_argument("--preload", action="store_true", help="load the model at start, not on first request")
    args = parser.parse_args()

    TtsHandler.voice_dir = Path(args.voice_dir) if args.voice_dir else None
    TtsHandler.default_voice = (os.environ.get("CHATTERBOX_DEFAULT_VOICE") or "default").strip() or "default"
    TtsHandler.auth_token = (os.environ.get("AGENTIC_SPEECH_TOKEN") or "").strip() or None
    if args.preload:
        TtsHandler.engine.load()
    server = ThreadingHTTPServer((args.host, args.port), TtsHandler)
    print(f"Chatterbox speech server on port {args.port}, voices from {TtsHandler.voice_dir}", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
