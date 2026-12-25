"""Reply-locale policy: keep English-default answers free of unexpected CJK script leaks."""

from __future__ import annotations

import os
import re
from typing import Any

# Hiragana/Katakana, CJK ext-A, Unified Ideographs, Compatibility Ideographs, Hangul syllables.
CJK_CHAR_CLASS = (
    r"\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af"
)
CJK_FORBIDS_PATTERN = rf"[{CJK_CHAR_CLASS}]"
_CJK_RUN_RE = re.compile(rf"[{CJK_CHAR_CLASS}]+")
_LATIN_LETTER_RE = re.compile(r"[A-Za-z]")
_TRAILING_GLUE_RE = re.compile(
    r"\s+(?:among|and|or|the|a|an|to|of|in|for|with|from|into|onto|as|is|are|was|were)\s*$",
    re.IGNORECASE,
)

LANGUAGE_LEAK_FALLBACK = (
    "I couldn't produce a clear English answer. Please ask again."
)

FORBIDDEN_CJK_ASSERTION: dict[str, Any] = {
    "type": "forbids_regex",
    "pattern": CJK_FORBIDS_PATTERN,
}

# Targets where Hangul / Han / Kana are the expected output, not Qwen drift.
CJK_REPLY_LOCALES = frozenset(
    {
        "ko",
        "ja",
        "zh",
        "zh-hans",
        "zh-hant",
        "zh-cn",
        "zh-tw",
        "zh-hk",
        "cjk",
    }
)
_GUARD_OFF = frozenset({"auto", "any", "off", "0", "false", "no"})
# Longer BCP-47 tags first so zh-Hans wins over zh.
_CJK_TARGET_CODE = r"ko|ja|zh-Hans|zh-Hant|zh-hans|zh-hant|zh-CN|zh-TW|zh-HK|zh-cn|zh-tw|zh-hk|zh"
_INTO_CJK_TARGET_RE = re.compile(
    rf"\b(?:to|into)\b.{{0,80}}?\((?P<code>{_CJK_TARGET_CODE})\)",
    re.IGNORECASE | re.DOTALL,
)


def normalize_reply_locale(value: str | None) -> str:
    """Lowercase BCP-47-ish locale (``zh_CN`` -> ``zh-cn``). Empty when unset."""
    return (value or "").strip().lower().replace("_", "-")


def locale_allows_cjk(locale: str | None) -> bool:
    """True when CJK script is an expected reply script for this locale."""
    loc = normalize_reply_locale(locale)
    if not loc:
        return False
    if loc in _GUARD_OFF:
        return True
    if loc in CJK_REPLY_LOCALES:
        return True
    return loc.startswith(("zh", "ja", "ko", "cjk"))


def reply_locale() -> str:
    """Normalized ``AGENTIC_REPLY_LOCALE`` (default ``en``)."""
    return normalize_reply_locale(os.getenv("AGENTIC_REPLY_LOCALE")) or "en"


def unexpected_cjk_guard_enabled(locale: str | None = None) -> bool:
    """
    True when unexpected East-Asian script should be stripped / asserted against.

    Disable with ``AGENTIC_REPLY_LOCALE=auto|any|off`` or a ``zh`` / ``ja`` / ``ko`` locale.
    A per-call locale (direct_agent ``replyLocale`` / inferred translator target) wins
    over the process env.
    """
    if locale is not None and str(locale).strip():
        loc = normalize_reply_locale(locale)
    else:
        loc = reply_locale()
    if locale_allows_cjk(loc):
        return False
    return True


def infer_reply_locale_from_prompt(*parts: str) -> str | None:
    """
    Translator-style target from the call text, if one is explicit.

    Matches ``to Korean (ko) translator`` / ``into Chinese (Simplified) (zh-Hans)``.
    Source-side ``Korean (ko) to English (en)`` does not count: the code after
    ``to``/``into`` must be a CJK target.
    """
    blob = "\n".join(str(p or "") for p in parts)
    if not blob:
        return None
    match = _INTO_CJK_TARGET_RE.search(blob)
    if not match:
        return None
    return normalize_reply_locale(match.group("code"))


def resolve_reply_locale(
    *,
    explicit: str | None = None,
    goal: str = "",
    context: str = "",
) -> str:
    """Per-call locale: explicit field, else translator prompt, else env default."""
    if explicit is not None and str(explicit).strip():
        return normalize_reply_locale(explicit)
    inferred = infer_reply_locale_from_prompt(goal, context)
    if inferred:
        return inferred
    return reply_locale()


def text_has_cjk(text: str) -> bool:
    return bool(_CJK_RUN_RE.search(str(text or "")))


def default_locale_assertions() -> list[dict[str, Any]]:
    """Harness-style assertions applied when the reply locale forbids unexpected CJK."""
    if not unexpected_cjk_guard_enabled():
        return []
    return [dict(FORBIDDEN_CJK_ASSERTION)]


def strip_unexpected_cjk(text: str, locale: str | None = None) -> str:
    """
    When the reply locale is Latin-default, remove unexpected CJK runs.

    Mid-answer leaks keep the Latin prefix (trimmed). Entirely-CJK answers become the
    English fallback so chat UIs never show a Chinese wall of text after an English ask.
    Skip when the call target is Korean, Chinese, or Japanese.
    """
    t = str(text or "").strip()
    if not t or not unexpected_cjk_guard_enabled(locale) or not text_has_cjk(t):
        return t

    match = _CJK_RUN_RE.search(t)
    if not match:
        return t

    prefix = t[: match.start()].rstrip()
    prefix = _TRAILING_GLUE_RE.sub("", prefix).rstrip(" ,;:-")
    if len(prefix) >= 12 and _LATIN_LETTER_RE.search(prefix):
        return prefix.strip()
    return LANGUAGE_LEAK_FALLBACK
