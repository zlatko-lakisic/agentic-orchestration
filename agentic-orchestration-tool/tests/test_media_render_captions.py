from orchestration import media_render as mr

WORDS = [
    {"word": "Welcome", "start": 0.0, "end": 0.4},
    {"word": "to", "start": 0.45, "end": 0.6},
    {"word": "Konjic,", "start": 0.7, "end": 1.3, "line_end": True},
    {"word": "a", "start": 1.5, "end": 1.6},
    {"word": "town.", "start": 1.6, "end": 2.0, "line_end": True},
    {"word": "Next", "start": 4.0, "end": 4.3},
]


def _events(ass):
    return [line for line in ass.splitlines() if line.startswith("Dialogue:")]


def test_new_options_and_hold():
    ass = mr.build_ass_captions(
        {"words": WORDS, "highlight_current_word": True, "max_words_per_line": 5,
         "font_size_px": 81, "margin_h_px": 170, "outline_px": 5},
        width=1080, height=1920,
    )
    assert ",81,&H00FFFFFF" in ass
    assert ",1,5,0,2,170,170,672,1" in ass
    ev = _events(ass)
    assert len(ev) == 6
    assert ev[0].startswith("Dialogue: 0,0:00:00.00,0:00:00.45,")
    assert ev[2].startswith("Dialogue: 0,0:00:00.70,0:00:01.50,")
    assert "town" not in ev[2]
    assert ev[4].startswith("Dialogue: 0,0:00:01.60,0:00:02.60,")


def test_defaults_keep_old_look():
    ass = mr.build_ass_captions({"words": WORDS, "highlight_current_word": True}, width=1080, height=1920)
    assert ",67,&H00FFFFFF" in ass
    assert ",1,3,0,2,40,40,672,1" in ass
