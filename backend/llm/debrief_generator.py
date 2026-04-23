import asyncio
import logging

from config import GEMINI_TIMEOUT_SECS
from llm.word_generator import GEMINI_MODEL

logger = logging.getLogger(__name__)

DEBRIEF_PROMPT = """Generate a short spoken debrief for a spell bee session. 3-4 sentences max.
Be warm, specific, encouraging. This will be read aloud.

Stats:
- Score: {score}/{total}
- Correct words: {correct}
- Missed words: {wrong}
- Difficulty: {difficulty}

If perfect score: make it celebratory.
If struggling: be extra encouraging, highlight what they did well.
Mention 1-2 specific words they got right or wrong by name.
End with encouragement to practice."""


class DebriefGenerator:
    def __init__(self, gemini_client):
        self._gemini = gemini_client

    async def generate(self, game_state) -> str:
        task = asyncio.create_task(
            self._gemini.aio.models.generate_content(
                model=GEMINI_MODEL,
                contents=DEBRIEF_PROMPT.format(
                    score=game_state.score,
                    total=game_state.total_words,
                    correct=game_state.correct_words,
                    wrong=game_state.wrong_words,
                    difficulty=game_state.difficulty,
                ),
            )
        )
        try:
            response = await asyncio.wait_for(asyncio.shield(task), timeout=GEMINI_TIMEOUT_SECS)
            return response.text.strip()
        except Exception:
            task.cancel()
            pct = (game_state.score / max(game_state.total_words, 1)) * 100
            return (
                f"Great session! You scored {game_state.score} out of "
                f"{game_state.total_words}, that's {pct:.0f}%. Keep practicing!"
            )
