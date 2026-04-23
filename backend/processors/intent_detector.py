from enum import Enum

from config import GROQ_TIMEOUT_SECS


class Intent(str, Enum):
    SPELLING = "SPELLING"
    REPEAT_REQUEST = "REPEAT_REQUEST"
    HINT_REQUEST = "HINT_REQUEST"
    SKIP_REQUEST = "SKIP_REQUEST"
    QUIT = "QUIT"
    OTHER = "OTHER"


INTENT_PROMPT = """You are classifying a user's utterance in a spell bee game.
Categories:
- SPELLING: user is spelling a word letter by letter
- REPEAT_REQUEST: user wants to hear the word again
- HINT_REQUEST: user wants a hint
- SKIP_REQUEST: user wants to skip this word
- QUIT: user wants to end the game
- OTHER: unclear

Rules:
- If you see individual letters or letter sounds, classify as SPELLING
- "can you repeat", "say that again", "what was it" → REPEAT_REQUEST
- "hint", "help", "give me a clue" → HINT_REQUEST
- "skip", "next", "pass" → SKIP_REQUEST
- "quit", "stop", "end", "exit" → QUIT

Respond with ONLY the category name. Nothing else.

Utterance: {transcript}"""


class IntentDetector:
    def __init__(self, groq_client):
        self._client = groq_client

    async def classify(self, transcript: str) -> Intent:
        try:
            response = await self._client.chat.completions.create(
                model="llama-3.1-8b-instant",
                messages=[{"role": "user", "content": INTENT_PROMPT.format(transcript=transcript)}],
                max_tokens=10,
                timeout=GROQ_TIMEOUT_SECS,
            )
            raw = response.choices[0].message.content.strip().upper()
            return Intent[raw]
        except Exception:
            return self._regex_fallback(transcript)

    def _regex_fallback(self, transcript: str) -> Intent:
        t = transcript.lower()
        if any(w in t for w in ["repeat", "again", "what was", "say it"]):
            return Intent.REPEAT_REQUEST
        if any(w in t for w in ["hint", "help", "clue"]):
            return Intent.HINT_REQUEST
        if any(w in t for w in ["skip", "next", "pass"]):
            return Intent.SKIP_REQUEST
        if any(w in t for w in ["quit", "stop", "end"]):
            return Intent.QUIT
        return Intent.SPELLING
