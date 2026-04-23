import asyncio
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional


class GameStateEnum(str, Enum):
    IDLE = "idle"
    READING_WORD = "reading_word"
    WAITING_FOR_SPELL = "waiting_for_spell"
    GIVING_HINT = "giving_hint"
    PROCESSING_SPELL = "processing_spell"
    GAME_OVER = "game_over"


@dataclass
class GameState:
    word_list: List[str]
    current_index: int = 0
    difficulty: str = "medium"

    score: int = 0
    total_words: int = 10
    correct_words: List[str] = field(default_factory=list)
    wrong_words: List[str] = field(default_factory=list)
    attempts_per_word: Dict[str, int] = field(default_factory=dict)
    last_result: Optional[bool] = None

    state: GameStateEnum = GameStateEnum.IDLE
    silence_timer: Optional[asyncio.Task] = None

    @property
    def current_word(self) -> str:
        return self.word_list[self.current_index]

    @property
    def is_game_over(self) -> bool:
        return self.current_index >= len(self.word_list)

    @property
    def consecutive_wrong(self) -> int:
        count = 0
        for word in reversed(self.wrong_words):
            if word in self.correct_words:
                break
            count += 1
        return count

    def advance(self):
        self.current_index += 1

    def safe_frontend_data(self) -> dict:
        data = {
            "word_number": min(self.current_index + 1, self.total_words),
            "total_words": self.total_words,
            "score": self.score,
            "state": self.state.value,
            "last_result": self.last_result,
        }
        if self.state == GameStateEnum.GAME_OVER:
            data["correct_words"] = self.correct_words[:]
            data["wrong_words"] = self.wrong_words[:]
        return data
