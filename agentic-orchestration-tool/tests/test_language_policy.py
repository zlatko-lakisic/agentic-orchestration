from orchestration.language_policy import (
    LANGUAGE_LEAK_FALLBACK,
    CJK_FORBIDS_PATTERN,
    default_locale_assertions,
    infer_reply_locale_from_prompt,
    resolve_reply_locale,
    strip_unexpected_cjk,
    text_has_cjk,
    unexpected_cjk_guard_enabled,
)
from orchestration.text_normalize import sanitize_user_facing_prose

HANGUL = "보스니아 요리는 터키, 그리스 및 기타 지중해 요리와 비슷합니다."
HAN_HANS = "波斯尼亚的菜肴与土耳其、希腊和其他地中海美食相似。"
HAN_HANT = "波士尼亞的菜餚與土耳其、希臘和其他地中海美食相似。"
KANA = "ボスニア料理はトルコやギリシャなどの地中海料理に似ています。"

AOQ_KO_PROMPT = (
    "AO Quill task: refusal-repro:para-ko\n\n"
    "You are a professional English (en) to Korean (ko) (ko) translator. Your goal is to "
    "accurately convey the meaning and nuances of the original English text while adhering "
    "to Korean (ko) grammar, vocabulary, and cultural sensitivities.\n"
    "Produce only the Korean (ko) translation, without any additional explanations or "
    "commentary. Please translate the following English text into Korean (ko) (ko):\n"
)
AOQ_ZH_HANS_PROMPT = (
    "You are a professional English (en) to Chinese (Simplified) (zh-Hans) (zh-hans) "
    "translator. Please translate the following English text into Chinese (Simplified) "
    "(zh-Hans) (zh-hans):\n"
)
AOQ_ZH_HANT_PROMPT = (
    "You are a professional English (en) to Chinese (Traditional) (zh-Hant) translator. "
    "Please translate the following English text into Chinese (Traditional) (zh-Hant):\n"
)


def test_strip_unexpected_cjk_keeps_latin_prefix() -> None:
    raw = (
        "I do not have information on whether your lights are currently on based on "
        "the functions provided. However, no such direct query function is listed here "
        "among服务能力不足，当前API函数列表中没有提供查询灯状态的功能。"
    )
    out = strip_unexpected_cjk(raw)
    assert "服务" not in out
    assert "lights are currently on" in out
    assert "listed here" in out


def test_strip_unexpected_cjk_full_chinese_falls_back() -> None:
    raw = "我不能确定你的灯是否打开了，因为根据给定的信息和功能，我没有办法检查它们的状态。"
    assert text_has_cjk(raw)
    assert strip_unexpected_cjk(raw) == LANGUAGE_LEAK_FALLBACK


def test_sanitize_user_facing_prose_strips_cjk_leak() -> None:
    raw = (
        "No light status tool is available among"
        "服务能力不足，当前API函数列表中没有提供查询灯状态的功能。"
    )
    out = sanitize_user_facing_prose(raw)
    assert "服务" not in out
    assert "No light status tool is available" in out


def test_harness_forbids_cjk_assertion(monkeypatch) -> None:
    import re

    monkeypatch.delenv("AGENTIC_REPLY_LOCALE", raising=False)
    asserts = default_locale_assertions()
    assert asserts and asserts[0]["pattern"] == CJK_FORBIDS_PATTERN
    pattern = asserts[0]["pattern"]
    assert not re.search(pattern, "clean English only")
    assert re.search(pattern, "bad 服务能力不足 leak")


def test_locale_auto_disables_guard(monkeypatch) -> None:
    monkeypatch.setenv("AGENTIC_REPLY_LOCALE", "auto")
    chinese = "服务能力不足"
    assert strip_unexpected_cjk(chinese) == chinese
    assert default_locale_assertions() == []


def test_cjk_target_keeps_hangul_and_han(monkeypatch) -> None:
    monkeypatch.delenv("AGENTIC_REPLY_LOCALE", raising=False)
    assert strip_unexpected_cjk(HANGUL, locale="ko") == HANGUL
    assert strip_unexpected_cjk(HAN_HANS, locale="zh-Hans") == HAN_HANS
    assert strip_unexpected_cjk(HAN_HANT, locale="zh-Hant") == HAN_HANT
    assert strip_unexpected_cjk(KANA, locale="ja") == KANA
    assert sanitize_user_facing_prose(HANGUL, locale="ko") == HANGUL
    assert sanitize_user_facing_prose(HAN_HANS, locale="zh-Hans") == HAN_HANS
    assert unexpected_cjk_guard_enabled("ko") is False
    assert unexpected_cjk_guard_enabled("zh-hant") is False


def test_english_and_other_targets_still_strip_cjk(monkeypatch) -> None:
    monkeypatch.delenv("AGENTIC_REPLY_LOCALE", raising=False)
    assert strip_unexpected_cjk(HANGUL, locale="en") == LANGUAGE_LEAK_FALLBACK
    assert strip_unexpected_cjk(HAN_HANS, locale="de") == LANGUAGE_LEAK_FALLBACK
    assert strip_unexpected_cjk(HAN_HANS, locale="tr") == LANGUAGE_LEAK_FALLBACK
    assert strip_unexpected_cjk(HANGUL) == LANGUAGE_LEAK_FALLBACK
    leak = "No light status tool is available among服务能力不足。"
    out = strip_unexpected_cjk(leak, locale="en")
    assert "服务" not in out
    assert "No light status tool is available" in out
    assert sanitize_user_facing_prose(HANGUL) == LANGUAGE_LEAK_FALLBACK


def test_infer_translator_target_from_aoq_prompt() -> None:
    assert infer_reply_locale_from_prompt(AOQ_KO_PROMPT) == "ko"
    assert infer_reply_locale_from_prompt(AOQ_ZH_HANS_PROMPT) == "zh-hans"
    assert infer_reply_locale_from_prompt(AOQ_ZH_HANT_PROMPT) == "zh-hant"
    assert infer_reply_locale_from_prompt(
        "You are a professional English (en) to Japanese (ja) translator."
    ) == "ja"
    ko_to_en = (
        "You are a professional Korean (ko) to English (en) translator. "
        "Please translate the following Korean text into English (en):"
    )
    assert infer_reply_locale_from_prompt(ko_to_en) is None
    assert infer_reply_locale_from_prompt("How is the weather in Seoul, Korea?") is None


def test_resolve_reply_locale_prefers_explicit_then_prompt(monkeypatch) -> None:
    monkeypatch.delenv("AGENTIC_REPLY_LOCALE", raising=False)
    assert resolve_reply_locale(explicit="zh-Hant", goal=AOQ_KO_PROMPT) == "zh-hant"
    assert resolve_reply_locale(goal=AOQ_KO_PROMPT) == "ko"
    assert resolve_reply_locale(goal="Hello?") == "en"
    monkeypatch.setenv("AGENTIC_REPLY_LOCALE", "auto")
    assert resolve_reply_locale(goal="Hello?") == "auto"
