import json
import logging
from typing import List

from llm.word_generator import FALLBACK_WORDS, GEMINI_MODEL

logger = logging.getLogger(__name__)

ADAPT_PROMPT = """A spell bee player just completed 3 words. Adjust the remaining words.

Performance:
- Got correct: {correct}
- Got wrong: {wrong}
- Pattern observed: {pattern}

Current difficulty: {difficulty}
Words remaining needed: {count}

If struggling (>1 wrong): generate slightly easier words.
If excelling (all correct): generate slightly harder words.
Return ONLY a JSON array of {count} words. No explanation."""


class DifficultyAdapter:
    def __init__(self, gemini_client):
        self._gemini = gemini_client

    def _analyze_pattern(self, wrong_words: List[str]) -> str:
        if not wrong_words:
            return "performing well"
        patterns = []
        double_letters = [w for w in wrong_words if any(w[i] == w[i+1] for i in range(len(w)-1))]
        if double_letters:
            patterns.append("struggles with double letters")
        silent = [w for w in wrong_words if w in ["knight", "debt", "subtle", "gnome"]]
        if silent:
            patterns.append("struggles with silent letters")
        return ", ".join(patterns) if patterns else "general difficulty"

    async def get_adapted_words(self, game_state, count: int) -> List[str]:
        try:
            pattern = self._analyze_pattern(game_state.wrong_words[-3:])
            response = await self._gemini.aio.models.generate_content(
                model=GEMINI_MODEL,
                contents=ADAPT_PROMPT.format(
                    correct=game_state.correct_words[-3:],
                    wrong=game_state.wrong_words[-3:],
                    pattern=pattern,
                    difficulty=game_state.difficulty,
                    count=count,
                ),
            )
            text = response.text.strip().replace("```json", "").replace("```", "").strip()
            words = json.loads(text)
            return [w for w in words if isinstance(w, str) and w.isalpha()][:count]
        except Exception as e:
            logger.warning(f"Difficulty adaptation failed: {e}")
            return FALLBACK_WORDS.get(game_state.difficulty, FALLBACK_WORDS["medium"])[:count]
