import re

# Maps spoken letter names / NATO alphabet to single characters
LETTER_MAP: dict[str, str] = {
    # Common spoken letter names
    "ay": "a", "bee": "b", "see": "c", "dee": "d", "ee": "e",
    "ef": "f", "eff": "f", "gee": "g", "aitch": "h", "haitch": "h",
    "eye": "i", "jay": "j", "kay": "k", "el": "l", "em": "m",
    "en": "n", "oh": "o", "pee": "p", "queue": "q", "ar": "r",
    "es": "s", "tee": "t", "you": "u", "vee": "v",
    "double-u": "w", "double u": "w", "doubleyou": "w",
    "ex": "x", "why": "y", "zee": "z", "zed": "z",
    # NATO phonetic alphabet
    "alpha": "a", "bravo": "b", "charlie": "c", "delta": "d",
    "echo": "e", "foxtrot": "f", "golf": "g", "hotel": "h",
    "india": "i", "juliet": "j", "kilo": "k", "lima": "l",
    "mike": "m", "november": "n", "oscar": "o", "papa": "p",
    "quebec": "q", "romeo": "r", "sierra": "s", "tango": "t",
    "uniform": "u", "victor": "v", "whiskey": "w", "x-ray": "x",
    "xray": "x", "yankee": "y", "zulu": "z",
}

# Words that are modifiers, not letters — skip them
_SKIP_TOKENS = {
    "capital", "uppercase", "upper", "lower", "lowercase",
    "letter", "the", "and", "then", "next", "followed", "by",
}


def normalize_spelling(transcript: str) -> str:
    """
    Pure-Python conversion of a spoken spelling attempt into a word string.

    Handles all common formats:
      - Individual letters:  "F r i e n d"
      - Letter sounds:       "ef ar eye ee en dee"
      - NATO alphabet:       "Foxtrot Romeo India Echo November Delta"
      - Hyphen-separated:    "f-r-i-e-n-d"
      - Dotted:              "F. R. I. E. N. D."
      - Mixed case:          "F R I e n D"
      - Modifiers ignored:   "capital F, lowercase r, ..."

    Returns the extracted word in lowercase, or "" if no letters were found.
    """
    # Normalise separators — replace hyphens, commas, dots between tokens with spaces
    text = transcript.lower()
    text = re.sub(r"[-,]", " ", text)          # commas / hyphens → space
    text = re.sub(r"\.\s", " ", text)           # "F. R." → "F  R "
    text = re.sub(r"\.$", "", text)             # trailing period
    text = re.sub(r"\s+", " ", text).strip()

    tokens = text.split()
    letters: list[str] = []

    for token in tokens:
        token = token.strip(".,!?;:'\"")

        if not token:
            continue

        if token in _SKIP_TOKENS:
            continue

        # Single alphabetic character
        if len(token) == 1 and token.isalpha():
            letters.append(token)
            continue

        # Known letter name / NATO word
        if token in LETTER_MAP:
            letters.append(LETTER_MAP[token])
            continue

        # "double-x" patterns → two of that letter
        m = re.match(r"^double[- ]?([a-z])$", token)
        if m:
            letters.append(m.group(1) * 2)
            continue

    return "".join(letters)


class PhoneticNormalizer:
    """Stateless — no LLM, pure Python extraction."""

    def __init__(self, groq_client=None):
        # groq_client kept for API compatibility but not used
        pass

    async def normalize(self, transcript: str) -> str:
        return normalize_spelling(transcript)
