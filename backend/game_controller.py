import logging
from typing import Tuple

from game_state import GameState, GameStateEnum
from processors.intent_detector import Intent
from processors.spelling_validator import SpellingValidator

logger = logging.getLogger(__name__)


class GameController:
    """Stateless turn processor — takes a transcript, returns (response_text, state_dict)."""

    def __init__(self, game_state: GameState, llm_services):
        self._gs = game_state
        self._llm = llm_services

    def current_word_intro(self) -> str:
        word = self._gs.current_word
        n = self._gs.current_index + 1
        return f"Word {n}: {word}. I'll say it again — {word}. Now spell it."

    async def process_transcript(self, transcript: str) -> Tuple[str, dict]:
        intent = await self._llm.intent_detector.classify(transcript)
        logger.info(f"Intent={intent.value} | transcript={transcript!r}")

        if intent == Intent.SPELLING:
            response = await self._handle_spelling(transcript)
        elif intent == Intent.REPEAT_REQUEST:
            response = self.current_word_intro()
        elif intent == Intent.HINT_REQUEST:
            response = await self._llm.hint_generator.generate(self._gs.current_word)
        elif intent == Intent.SKIP_REQUEST:
            self._gs.wrong_words.append(self._gs.current_word)
            self._gs.last_result = False
            self._gs.advance()
            if self._gs.is_game_over:
                response = await self._llm.debrief_generator.generate(self._gs)
                self._gs.state = GameStateEnum.GAME_OVER
            else:
                response = "Skipped! " + self.current_word_intro()
        elif intent == Intent.QUIT:
            self._gs.state = GameStateEnum.GAME_OVER
            response = await self._llm.debrief_generator.generate(self._gs)
        else:
            response = "I didn't catch that. Spell the word, or say repeat, hint, or skip."

        return response, self._gs.safe_frontend_data()

    async def _handle_spelling(self, transcript: str) -> str:
        normalized = await self._llm.phonetic_normalizer.normalize(transcript)
        correct_word = self._gs.current_word
        is_correct = SpellingValidator.validate(normalized, correct_word)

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

        self._gs.advance()

        if self._gs.is_game_over:
            self._gs.state = GameStateEnum.GAME_OVER
            debrief = await self._llm.debrief_generator.generate(self._gs)
            response += " " + debrief
        else:
            response += " " + self.current_word_intro()

        return response
