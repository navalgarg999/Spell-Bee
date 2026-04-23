import json
import logging
from typing import List

logger = logging.getLogger(__name__)

GEMINI_MODEL = "gemini-2.0-flash"

WORD_PROMPT = """Generate exactly 10 spelling bee words for difficulty level: {difficulty}.

Difficulty guide:
- easy: common words, straightforward spelling (e.g. "friend", "castle")
- medium: tricky patterns, silent letters (e.g. "necessary", "pharaoh")
- hard: uncommon, complex etymology (e.g. "conscientious", "bureaucracy")

Rules:
- No proper nouns
- No hyphenated words
- No words with numbers or special characters
- No duplicates
- Return ONLY a JSON array of strings. No explanation, no markdown, no backticks.

Example output: ["necessary", "rhythm", "pharaoh", "accommodate", "liaison"]"""

FALLBACK_WORDS = {
    "easy":   ["friend", "castle", "garden", "simple", "bridge",
               "candle", "pillow", "window", "butter", "gentle"],
    "medium": ["necessary", "rhythm", "pharaoh", "accommodate", "liaison",
               "occurrence", "separate", "conscience", "privilege", "february"],
    "hard":   ["conscientious", "bureaucracy", "supercilious", "idiosyncrasy",
               "mnemonic", "chrysanthemum", "soliloquy", "onomatopoeia",
               "perspicacious", "surreptitious"],
}


class WordGenerator:
    def __init__(self, gemini_client):
        self._gemini = gemini_client

    async def generate(self, difficulty: str = "medium") -> List[str]:
        try:
            response = await self._gemini.aio.models.generate_content(
                model=GEMINI_MODEL,
                contents=WORD_PROMPT.format(difficulty=difficulty),
            )
            text = response.text.strip()
            text = text.replace("```json", "").replace("```", "").strip()
            words = json.loads(text)

            if not isinstance(words, list):
                raise ValueError("Not a list")
            words = [w for w in words if isinstance(w, str) and w.isalpha()]
            words = list(dict.fromkeys(words))

            if len(words) < 5:
                raise ValueError(f"Only got {len(words)} valid words")

            return words[:10]

        except Exception as e:
            logger.warning(f"Word generation failed: {e}. Using fallback.")
            return FALLBACK_WORDS.get(difficulty, FALLBACK_WORDS["medium"]).copy()
