#!/usr/bin/env python3
"""Make one WAV file per lexicon name, so a person can judge every name by ear.

Run it on the GPU workstation, next to the speech server:

  python name_sheet.py --lexicon pron_base.json --url http://localhost:8093 --out name-sheet

For each lexicon entry it saves two files:
  NNN-<name>-a-respelled.wav    the respelling the videos use now
  NNN-<name>-b-as-written.wav   the name as it is written
It also writes index.txt, which lists the exact text sent for each file.

Only the Python standard library is used.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

_EXTRA_FOLD = {"đ": "dj", "Đ": "Dj"}


def slug(word: str) -> str:
    """File-name-safe form of a name: Stara Ćuprija becomes stara-cuprija."""
    text = "".join(_EXTRA_FOLD.get(ch, ch) for ch in word)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "name"


def respelling(entry: dict) -> str:
    """The text the videos send to Chatterbox for this entry."""
    return str(entry.get("say_like_chatterbox") or entry.get("say_like") or "").strip()


def plan(entries: list[dict], only: set[str], carrier: str) -> list[tuple[str, str, str]]:
    """List of (file name, word, text to speak)."""
    jobs: list[tuple[str, str, str]] = []
    number = 0
    for entry in entries:
        word = str(entry.get("word") or "").strip()
        if not word or (only and word.lower() not in only):
            continue
        number += 1
        base = f"{number:03d}-{slug(word)}"
        spoken = respelling(entry)
        if spoken:
            jobs.append((f"{base}-a-respelled.wav", word, carrier.replace("{name}", spoken)))
        jobs.append((f"{base}-b-as-written.wav", word, carrier.replace("{name}", word)))
    return jobs


def fetch(url: str, text: str, voice: str, token: str, timeout: float) -> bytes:
    body = json.dumps({"text": text, "voice": voice}).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url.rstrip("/") + "/v1/audio/speech", data=body, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="One WAV per lexicon name", allow_abbrev=False)
    parser.add_argument("--lexicon", required=True, help="path to pron_base.json")
    parser.add_argument("--url", default="http://localhost:8093", help="speech server address")
    parser.add_argument("--out", default="name-sheet", help="folder for the WAV files")
    parser.add_argument("--voice", default="default")
    parser.add_argument("--carrier", default="This is {name}.", help="sentence around the name")
    parser.add_argument("--only", default="", help="comma separated names, for example Konjic,Neretva")
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args(argv)

    if "{name}" not in args.carrier:
        print("error: --carrier must contain {name}", file=sys.stderr)
        return 2
    data = json.loads(Path(args.lexicon).read_text(encoding="utf-8"))
    only = {w.strip().lower() for w in args.only.split(",") if w.strip()}
    jobs = plan(list(data.get("entries") or []), only, args.carrier)
    if not jobs:
        print("error: no lexicon entries matched", file=sys.stderr)
        return 2
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    token = (os.environ.get("AGENTIC_SPEECH_TOKEN") or "").strip()
    lines: list[str] = []
    failed = 0
    for name, word, text in jobs:
        try:
            (out / name).write_bytes(fetch(args.url, text, args.voice, token, args.timeout))
            lines.append(f"{name}\t{word}\t{text}")
        except (urllib.error.URLError, OSError) as exc:
            failed += 1
            lines.append(f"{name}\t{word}\tFAILED: {exc}")
        print(lines[-1])
    (out / "index.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"done: {len(jobs) - failed} files saved, {failed} failed, list in {out / 'index.txt'}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
