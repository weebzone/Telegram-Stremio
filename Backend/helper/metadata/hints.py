"""Audio-language and streaming-platform hints read from a filename.

They are only used to break ties between same-name candidates (e.g. the
Indian "The Night Manager" vs the British one). A Hindi dub of a foreign
title is common, so a hint never overrides a unique good match.
"""
from __future__ import annotations

import re

#----- ISO 639-1 codes of Indian languages
INDIAN_LANGS = frozenset({"hi", "ta", "te", "ml", "kn", "bn", "mr", "pa", "gu", "or", "as"})
#----- TVDB uses ISO 639-2 codes
INDIAN_LANGS_3 = frozenset({"hin", "tam", "tel", "mal", "kan", "ben", "mar", "pan", "guj", "ori", "asm"})

#----- Spelled-out language words found in release names
LANGUAGE_WORDS = {
    "hindi": "hi", "tamil": "ta", "telugu": "te", "malayalam": "ml", "kannada": "kn",
    "bengali": "bn", "bangla": "bn", "marathi": "mr", "punjabi": "pa", "gujarati": "gu",
    "odia": "or", "oriya": "or", "assamese": "as", "english": "en", "korean": "ko",
    "japanese": "ja", "chinese": "zh", "mandarin": "zh", "cantonese": "zh", "spanish": "es",
    "french": "fr", "german": "de", "italian": "it", "russian": "ru", "urdu": "ur",
    "turkish": "tr", "thai": "th", "arabic": "ar", "portuguese": "pt", "indonesian": "id",
}

#----- Release words that are never part of a title when they trail it ("Jawan Hindi", "Leo Tamil Dubbed")
TITLE_NOISE_WORDS = frozenset(
    {w for w, code in LANGUAGE_WORDS.items() if code in INDIAN_LANGS}
    | {"dubbed", "dub", "dual", "audio", "multi", "org", "hq", "esub", "esubs", "subs", "subbed"}
)
#----- Other language words ("Johnny English") only go when they sit next to a stripped word ("... English Dubbed")
_SOFT_NOISE_WORDS = frozenset(w for w, code in LANGUAGE_WORDS.items() if code not in INDIAN_LANGS)

_ARTICLES = frozenset({"the", "a", "an"})

#----- Indian-only streaming platforms. Short/ambiguous tags only count in upper case.
_INDIAN_PLATFORMS = {
    "zee5": "ZEE5", "hotstar": "HOTSTAR", "jiohotstar": "HOTSTAR", "sonyliv": "SONYLIV",
    "jiocinema": "JIOCINEMA", "sunnxt": "SUNNXT", "hoichoi": "HOICHOI", "voot": "VOOT",
    "altbalaji": "ALTBALAJI", "erosnow": "EROSNOW", "mxplayer": "MX", "etvwin": "ETVWIN",
    "chaupal": "CHAUPAL", "shemaroome": "SHEMAROO", "manoramamax": "MANORAMAMAX",
    "aha": "AHA", "ullu": "ULLU", "addatimes": "ADDATIMES", "klikk": "KLIKK",
}
_INDIAN_PLATFORMS_UPPER = {"HS": "HOTSTAR", "JC": "JIOCINEMA", "MX": "MX", "JHS": "HOTSTAR", "SLIV": "SONYLIV", "ALT": "ALTBALAJI"}
_GLOBAL_PLATFORMS = {
    "netflix": "NF", "amzn": "AMZN", "amazon": "AMZN", "atvp": "ATVP", "dsnp": "DSNP",
    "hmax": "HMAX", "hulu": "HULU", "pcok": "PCOK", "pmtp": "PMTP", "crunchyroll": "CR",
}
_GLOBAL_PLATFORMS_UPPER = {"NF": "NF", "MAX": "HMAX", "CR": "CR"}
INDIAN_PLATFORMS = frozenset(set(_INDIAN_PLATFORMS.values()) | set(_INDIAN_PLATFORMS_UPPER.values()))

_TOKEN_SPLIT_RE = re.compile(r"[^0-9A-Za-z]+")
_EXT_RE = re.compile(r"\.[A-Za-z0-9]{2,4}$")


def tokens(text: str) -> list:
    return [t for t in _TOKEN_SPLIT_RE.split(_EXT_RE.sub("", text or "")) if t]


#----- Drop trailing language / dub words from a parsed title ("Jailer Tamil" -> "Jailer").
#----- Never strips the only real word ("The English", "Hindi" stay as they are).
def strip_title_noise(title: str) -> str:
    words = (title or "").split()
    stripped = False
    while len(words) > 1:
        last = re.sub(r"\W", "", words[-1].lower())
        if not (last in TITLE_NOISE_WORDS or (stripped and last in _SOFT_NOISE_WORDS)):
            break
        rest = words[:-1]
        if all(w.lower() in _ARTICLES for w in rest):
            break
        words, stripped = rest, True
    return " ".join(words) if words else (title or "")


#----- Tokens of the name that come after the title (so "Hindi Medium" / "English Vinglish" give no hint)
def _tail_tokens(name: str, title: str) -> list:
    name_tokens = tokens(name)
    title_tokens = [t.lower() for t in tokens(title)]
    lowered = [t.lower() for t in name_tokens]
    n = len(title_tokens)
    if n:
        for i in range(0, max(1, len(lowered) - n + 1)):
            if lowered[i:i + n] == title_tokens:
                return name_tokens[i + n:]
    return name_tokens


def _lang_code(value) -> str | None:
    if value is None:
        return None
    alpha2 = getattr(value, "alpha2", None)
    if alpha2:
        return str(alpha2).lower()
    text = str(value).strip().lower()
    if text in LANGUAGE_WORDS:
        return LANGUAGE_WORDS[text]
    return text if len(text) == 2 and text.isalpha() else None


def _as_list(value) -> list:
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple, set)) else [value]


#----- ISO 639-1 language codes and platform tags found after the title (PTN/GuessIt values merged in)
def detect_hints(name: str, title: str, ptn_language=None, guessit_language=None) -> tuple[list, list]:
    tail = _tail_tokens(name, title)
    languages: list = []

    def add_lang(code):
        if code and code not in languages:
            languages.append(code)

    for value in _as_list(ptn_language) + _as_list(guessit_language):
        add_lang(_lang_code(value))
    for tok in tail:
        add_lang(LANGUAGE_WORDS.get(tok.lower()))
    #----- "Dual/Multi Audio" with fewer than two named languages hides a second (usually English) track
    if len(languages) < 2 and any(tok.lower() in ("dual", "multi") for tok in tail):
        add_lang("mul")

    platforms: list = []
    for tok in tail:
        tag = (
            _INDIAN_PLATFORMS.get(tok.lower())
            or _INDIAN_PLATFORMS_UPPER.get(tok)
            or _GLOBAL_PLATFORMS.get(tok.lower())
            or _GLOBAL_PLATFORMS_UPPER.get(tok)
        )
        if tag and tag not in platforms:
            platforms.append(tag)
    return languages, platforms


#----- Hints dict carried from parse into the resolvers
def build_hints(parsed: dict | None) -> dict:
    parsed = parsed or {}
    languages = [str(l).lower() for l in (parsed.get("languages") or []) if l]
    platforms = [str(p).upper() for p in (parsed.get("platforms") or []) if p]
    indian_platform = any(p in INDIAN_PLATFORMS for p in platforms)
    indian_audio = bool(languages) and all(l in INDIAN_LANGS for l in languages)
    return {
        "languages": languages,
        "platforms": platforms,
        "indian": indian_platform or indian_audio,
    }


def hints_label(hints: dict | None) -> str:
    hints = hints or {}
    names = {v: k.title() for k, v in LANGUAGE_WORDS.items()}
    parts = [names.get(l, l) for l in hints.get("languages") or []] + list(hints.get("platforms") or [])
    return ", ".join(dict.fromkeys(parts))


#----- True/False when the candidate's language/country is known, None when it is not
def is_indian(lang=None, countries=None) -> bool | None:
    lang = str(lang or "").strip().lower()
    codes = {str(c).strip().upper() for c in (countries or []) if c}
    if not lang and not codes:
        return None
    return lang in INDIAN_LANGS or lang in INDIAN_LANGS_3 or "IN" in codes or "IND" in codes
