# Spell Bee

A voice-powered spelling game built with [Pipecat](https://github.com/pipecat-ai/pipecat). A bot reads words aloud over WebRTC, the player spells them back letter-by-letter, and the bot responds with live feedback, hints, and a final debrief.

## Architecture

```
Browser (Daily WebRTC)
    ↕  audio
backend/bot.py              ← Pipecat pipeline (per session subprocess)
    DailyTransport           WebRTC audio in/out
    DeepgramSTT              Speech-to-text (Nova-2)
    SpellingBotProcessor     Game logic, Groq + Gemini LLM calls
    DeepgramTTS              Text-to-speech (Aura Asteria)
    ↕  HTTP (internal)
backend/server.py           ← FastAPI server
    POST /start-session      Creates Daily room, spawns bot subprocess
    WS   /game-state/{id}    Streams game state to browser
    POST /session/{id}/command  Frontend → bot commands (retry, etc.)
frontend/                   ← Static HTML/CSS/JS served by FastAPI
```

Each game session is an isolated subprocess running `bot.py` with its own Pipecat pipeline.

## Prerequisites

| Requirement | Notes |
|---|---|
| Python 3.11+ | 3.12 or 3.13 recommended |
| [Daily](https://dashboard.daily.co) account | Free tier works; needed for WebRTC rooms |
| [Deepgram](https://console.deepgram.com) API key | STT (Nova-2) + TTS (Aura) |
| [Groq](https://console.groq.com) API key | Intent detection, phonetic normalization, response generation |
| [Google Gemini](https://aistudio.google.com) API key | Hint generation, difficulty adaptation, debrief |

## Setup

### 1. Clone and enter the repo

```bash
git clone <repo-url>
cd "Spell Bee"
```

### 2. Create a virtual environment

```bash
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
```

### 3. Install dependencies

```bash
pip install -r backend/requirements.txt
```

`pipecat-ai[daily,deepgram,silero]` pulls in the Daily WebRTC transport, Deepgram STT/TTS, and the Silero VAD model. The first run will download the Silero ONNX model (~few MB).

### 4. Configure environment variables

```bash
cp backend/.env.example backend/.env
```

Open `backend/.env` and fill in your keys:

```env
# Required
DAILY_API_KEY=your_daily_api_key
DEEPGRAM_API_KEY=your_deepgram_api_key
GROQ_API_KEY=your_groq_api_key
GEMINI_API_KEY=your_gemini_api_key

# Optional — defaults shown
DEFAULT_DIFFICULTY=medium   # easy | medium | hard
WORDS_PER_GAME=10
VAD_STOP_SECS=2.0           # seconds of silence before bot processes speech
GROQ_TIMEOUT_SECS=3.0
GEMINI_TIMEOUT_SECS=5.0
PORT=8000
```

### 5. Run the server

```bash
cd backend
python server.py
```

Open [http://localhost:8000](http://localhost:8000) in your browser. The frontend is served from `frontend/` automatically.

## How to play

1. Select a difficulty (Easy / Medium / Hard) and click **Start Game**.
2. Allow microphone access when the browser prompts.
3. Wait for the bot to read a word aloud.
4. Spell the word letter-by-letter (e.g. "C … A … T").
5. At any point you can say:
   - **"repeat"** — hear the word again
   - **"hint"** — get a definition or usage hint
   - **"skip"** — skip to the next word
6. After all words, you receive a spoken debrief with your score and a summary card.

## Project structure

```
Spell Bee/
├── backend/
│   ├── server.py                  FastAPI HTTP + WebSocket server
│   ├── bot.py                     Pipecat pipeline entrypoint (spawned per session)
│   ├── game_state.py              GameState dataclass and state machine enum
│   ├── game_controller.py         Turn logic helpers
│   ├── config.py                  Env var loading
│   ├── requirements.txt
│   ├── .env.example
│   ├── llm/
│   │   ├── word_generator.py      Fallback word lists by difficulty
│   │   ├── hint_generator.py      Gemini-powered hints
│   │   ├── difficulty_adapter.py  Adjusts difficulty mid-game (Gemini)
│   │   └── debrief_generator.py   End-of-game summary (Gemini)
│   └── processors/
│       ├── game_orchestrator.py   SpellingBotProcessor — main FrameProcessor
│       ├── intent_detector.py     Classifies user speech intent (Groq)
│       ├── phonetic_normalizer.py Normalises letter-by-letter spellings (Groq)
│       ├── spelling_validator.py  Checks spelled word against target
│       ├── response_generator.py  Generates bot responses (Groq)
│       └── turn_handlers.py       Per-turn state transition helpers
└── frontend/
    ├── index.html
    ├── style.css
    └── app.js                     Daily WebRTC client + WebSocket game state
```

## Configuration reference

| Variable | Default | Description |
|---|---|---|
| `DAILY_API_KEY` | — | Daily.co API key for creating WebRTC rooms |
| `DEEPGRAM_API_KEY` | — | Deepgram key for STT (Nova-2) and TTS (Aura Asteria) |
| `GROQ_API_KEY` | — | Groq key for fast intent/phonetic/response inference |
| `GEMINI_API_KEY` | — | Google Gemini key for hints, difficulty, and debrief |
| `DEFAULT_DIFFICULTY` | `medium` | Fallback difficulty when none is chosen |
| `WORDS_PER_GAME` | `10` | Number of words per session |
| `VAD_STOP_SECS` | `2.0` | Silence (seconds) that triggers end-of-utterance |
| `GROQ_TIMEOUT_SECS` | `3.0` | Groq request timeout |
| `GEMINI_TIMEOUT_SECS` | `5.0` | Gemini request timeout |
| `PORT` | `8000` | Port for the FastAPI server |

## Session limits

The server allows a maximum of **3 concurrent sessions per IP address**. Each Daily room expires after 30 minutes.

## Troubleshooting

**Microphone not working** — ensure the browser has microphone permission and you are accessing the app over `localhost` (or HTTPS; browsers block mic access on plain HTTP for non-localhost origins).

**`Failed to create room`** — verify `DAILY_API_KEY` is set and valid. Check your Daily dashboard for quota limits.

**Bot never speaks** — confirm `DEEPGRAM_API_KEY` is correct and that your Deepgram account has TTS (Aura) enabled.

**Silero model download fails** — `pipecat-ai[silero]` downloads the VAD model on first use. Ensure you have internet access and write permission to the pipecat cache directory (`~/.cache/pipecat` or similar).

**`Too many active sessions` (HTTP 429)** — you have 3 open tabs/sessions from the same IP. Close old tabs or wait for them to expire.
