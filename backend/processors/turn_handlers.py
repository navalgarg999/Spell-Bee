"""
TurnHandlersMixin — game logic that runs after intent is detected.

Each _handle_* method corresponds to one intent.  They read/write GameState
and call self._speak() (defined in SpellingBotProcessor) to reply.
"""
import asyncio
import logging

from config import DIFFICULTY_ADAPT_EVERY
from game_state import GameStateEnum
from processors.intent_detector import Intent

logger = logging.getLogger(__name__)


class TurnHandlersMixin:
    """
    Mixed into SpellingBotProcessor.
    Assumes self._gs (GameState), self._ws (broadcaster), self._llm (LLMServices),
    and self._speak() are available from the host class.
    """

    # ── Routing ───────────────────────────────────────────────────────────────

    _TRAILING_COMMAND_MAP = {
        "repeat": Intent.REPEAT_REQUEST,
        "again":  Intent.REPEAT_REQUEST,
        "hint":   Intent.HINT_REQUEST,
        "help":   Intent.HINT_REQUEST,
        "skip":   Intent.SKIP_REQUEST,
        "pass":   Intent.SKIP_REQUEST,
        "quit":   Intent.QUIT,
    }

    def _trailing_command(self, transcript: str) -> "Intent | None":
        """
        Check the last 1-2 words for a command keyword before calling Groq.
        Handles "e n d. Skip." — Groq would mis-classify as SPELLING.
        """
        words = transcript.lower().replace(".", "").replace(",", "").split()
        for word in reversed(words[-2:]):
            intent = self._TRAILING_COMMAND_MAP.get(word)
            if intent is not None:
                return intent
        return None

    # ── Intent handlers ───────────────────────────────────────────────────────

    async def _handle_spelling(self, transcript: str):
        normalized = await self._llm.phonetic_normalizer.normalize(transcript)

        if not normalized:
            await self._speak(
                "Please spell the word letter by letter. For example, say C A S T L E."
            )
            return

        correct_word = self._gs.current_word
        is_correct = self._llm.spelling_validator.validate(normalized, correct_word)

        self._gs.last_result = is_correct
        if is_correct:
            self._gs.score += 1
            self._gs.correct_words.append(correct_word)
        else:
            self._gs.wrong_words.append(correct_word)

        response = await self._llm.response_generator.generate(
            word=correct_word,
            user_attempt=normalized,
            is_correct=is_correct,
            score=self._gs.score,
            word_number=self._gs.current_index + 1,
        )

        if (self._gs.current_index + 1) % DIFFICULTY_ADAPT_EVERY == 0:
            asyncio.create_task(self._adapt_difficulty())

        self._gs.advance()

        if self._gs.is_game_over:
            await self._handle_game_over(prefix=response)
        else:
            await self._ws.broadcast(self._gs.safe_frontend_data())
            await self._speak(f"{response} {self._word_intro()}")

    async def _handle_repeat(self, _transcript: str):
        word = self._gs.current_word
        await self._speak(f"Here's the word again. {word}. {word}. Now spell it.")

    async def _handle_hint(self, _transcript: str):
        hint = await self._llm.hint_generator.generate(self._gs.current_word)
        await self._speak(hint)

    async def _handle_skip(self, _transcript: str):
        self._gs.wrong_words.append(self._gs.current_word)
        self._gs.last_result = False
        self._gs.advance()
        if self._gs.is_game_over:
            await self._handle_game_over(prefix="Skipped.")
        else:
            await self._ws.broadcast(self._gs.safe_frontend_data())
            await self._speak(f"Skipped. {self._word_intro()}")

    async def _handle_quit(self, _transcript: str):
        await self._handle_game_over(prefix="Okay, ending the game.")

    async def _handle_retry(self):
        if self._gs.current_index == 0:
            await self._speak("There's no previous word to retry yet.")
            return
        self._gs.current_index -= 1
        prev_word = self._gs.current_word
        if prev_word in self._gs.correct_words:
            self._gs.correct_words.remove(prev_word)
            self._gs.score -= 1
        elif prev_word in self._gs.wrong_words:
            self._gs.wrong_words.remove(prev_word)
        self._gs.last_result = None
        await self._ws.broadcast(self._gs.safe_frontend_data())
        await self._speak(f"No problem. Let's try that again. {self._word_intro()}")

    async def _handle_unclear(self, _transcript: str):
        await self._speak(
            "I didn't catch that. Spell the word, or say repeat, hint, or skip."
        )

    async def _handle_game_over(self, prefix: str = ""):
        self._gs.state = GameStateEnum.GAME_OVER
        await self._ws.broadcast(self._gs.safe_frontend_data())
        debrief = await self._llm.debrief_generator.generate(self._gs)
        await self._speak(f"{prefix} {debrief}".strip())

    # ── Word helpers ──────────────────────────────────────────────────────────

    def _word_intro(self) -> str:
        word = self._gs.current_word
        n = self._gs.current_index + 1
        return f"Word {n}: {word}. Again — {word}. Now spell it."

    async def _adapt_difficulty(self):
        try:
            remaining = len(self._gs.word_list) - self._gs.current_index
            if remaining <= 0:
                return
            new_words = await self._llm.difficulty_adapter.get_adapted_words(
                self._gs, remaining
            )
            if new_words:
                used = {w.lower() for w in self._gs.word_list[:self._gs.current_index]}
                new_words = list(dict.fromkeys(
                    w for w in new_words if w.lower() not in used
                ))
                if new_words:
                    self._gs.word_list[self._gs.current_index:] = new_words
        except Exception as e:
            logger.warning(f"Difficulty adaptation failed: {e}")
