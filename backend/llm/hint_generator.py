import asyncio
import logging

from config import GEMINI_TIMEOUT_SECS
from llm.word_generator import GEMINI_MODEL

logger = logging.getLogger(__name__)

HINT_PROMPT = """Generate a hint for the word "{word}" in a spell bee game.
Create a sentence that uses the word but replace the word with a blank (___).
The sentence should make the word guessable from context.

Example for "necessary":
"It was ___ to study hard before the big exam."

Return ONLY the sentence with the blank. Nothing else. No quotes."""

_FALLBACK = "the word has {n} letters and starts with {c}."


class HintGenerator:
    def __init__(self, gemini_client):
        self._gemini = gemini_client

    async def generate(self, word: str) -> str:
        # Wrap in a Task + shield so that wait_for returns immediately on timeout
        # without waiting for the Gemini SDK's internal retry loop to acknowledge
        # cancellation (the SDK can suppress CancelledError during 429 backoff).
        task = asyncio.create_task(
            self._gemini.aio.models.generate_content(
                model=GEMINI_MODEL,
                contents=HINT_PROMPT.format(word=word),
            )
        )
        try:
            response = await asyncio.wait_for(asyncio.shield(task), timeout=GEMINI_TIMEOUT_SECS)
            return f"Here's a hint: {response.text.strip()}"
        except Exception:
            task.cancel()
            return f"Here's a hint: {_FALLBACK.format(n=len(word), c=word[0].upper())}"
