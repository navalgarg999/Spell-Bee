from config import GROQ_TIMEOUT_SECS


RESPONSE_PROMPT = """You are a friendly, encouraging spell bee bot. Generate a short spoken response (max 2 sentences).

Context:
- Word: {word}
- User spelled: {user_attempt}
- Correct: {is_correct}
- Current score: {score}/{word_number}

If correct: celebrate briefly, maybe note something interesting about the word.
If incorrect:
  - Say the correct spelling clearly (spell it out letter by letter)
  - Generate a clever mnemonic to remember it
  - Example mnemonic for "necessary": "one Collar, two Socks — 1 C and 2 S's"

Keep it conversational, warm, under 30 words total. This will be spoken aloud."""


class ResponseGenerator:
    def __init__(self, groq_client):
        self._groq = groq_client

    async def generate(self, word: str, user_attempt: str, is_correct: bool, score: int, word_number: int) -> str:
        try:
            response = await self._groq.chat.completions.create(
                model="llama-3.1-8b-instant",
                messages=[{"role": "user", "content": RESPONSE_PROMPT.format(
                    word=word,
                    user_attempt=user_attempt,
                    is_correct=is_correct,
                    score=score,
                    word_number=word_number,
                )}],
                max_tokens=80,
                timeout=4.0,
            )
            return response.choices[0].message.content.strip()
        except Exception:
            if is_correct:
                return f"Correct! Well done. Your score is {score}."
            else:
                return f"Not quite. The correct spelling is {' '.join(word.upper())}. Let's keep going."
