import os
from dotenv import load_dotenv

load_dotenv()

DAILY_API_KEY = os.getenv("DAILY_API_KEY", "")
DEEPGRAM_API_KEY = os.getenv("DEEPGRAM_API_KEY", "")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")

DEFAULT_DIFFICULTY = os.getenv("DEFAULT_DIFFICULTY", "medium")
WORDS_PER_GAME = int(os.getenv("WORDS_PER_GAME", "10"))
VAD_STOP_SECS = float(os.getenv("VAD_STOP_SECS", "3.5"))
GROQ_TIMEOUT_SECS = float(os.getenv("GROQ_TIMEOUT_SECS", "3.0"))
GEMINI_TIMEOUT_SECS = float(os.getenv("GEMINI_TIMEOUT_SECS", "5.0"))
PORT = int(os.getenv("PORT", "8000"))

SILENCE_TIMEOUT_SECS = 30
DIFFICULTY_ADAPT_EVERY = 3
