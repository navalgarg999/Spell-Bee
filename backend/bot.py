"""
Pipecat voice pipeline for Spell Bee.

Pipeline:
    DailyTransport.input()          — WebRTC audio in, Silero VAD
        → DeepgramSTTService        — Audio → TranscriptionFrame / InterimTranscriptionFrame
        → SpellingBotProcessor      — Custom FrameProcessor: game logic, Groq calls
        → DeepgramTTSService        — TextFrame → AudioRawFrame
    DailyTransport.output()         — WebRTC audio out

Turn-taking:
    Silero VAD (stop_secs=2.0) emits UserStartedSpeakingFrame / UserStoppedSpeakingFrame.
    SpellingBotProcessor bridges the VAD→TranscriptionFrame race with _user_turn_ended flag.

Interruptions:
    PipelineParams(allow_interruptions=True) — when user speaks while bot is talking,
    the pipeline emits StartInterruptionFrame upstream, cancels TTS, and
    SpellingBotProcessor resets state cleanly.
"""
import argparse
import asyncio
import logging

import aiohttp
from google import genai as google_genai
from groq import AsyncGroq
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.services.deepgram.stt import DeepgramSTTService
from pipecat.services.deepgram.tts import DeepgramTTSService
from pipecat.transports.daily.transport import DailyParams, DailyTransport

import config
from game_state import GameState, GameStateEnum
from llm.debrief_generator import DebriefGenerator
from llm.difficulty_adapter import DifficultyAdapter
from llm.hint_generator import HintGenerator
from llm.word_generator import FALLBACK_WORDS
from processors.game_orchestrator import SpellingBotProcessor
from processors.intent_detector import IntentDetector
from processors.phonetic_normalizer import PhoneticNormalizer
from processors.response_generator import ResponseGenerator
from processors.spelling_validator import SpellingValidator

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class LLMServices:
    def __init__(self):
        groq = AsyncGroq(api_key=config.GROQ_API_KEY)
        gemini = google_genai.Client(api_key=config.GEMINI_API_KEY)
        self.intent_detector = IntentDetector(groq)
        self.phonetic_normalizer = PhoneticNormalizer(groq)
        self.response_generator = ResponseGenerator(groq)
        self.spelling_validator = SpellingValidator()
        self.hint_generator = HintGenerator(gemini)
        self.difficulty_adapter = DifficultyAdapter(gemini)
        self.debrief_generator = DebriefGenerator(gemini)


class WebSocketBroadcaster:
    """POSTs game state updates to server.py so it can push them over WebSocket."""

    def __init__(self, session_id: str, server_port: int):
        self._url = f"http://127.0.0.1:{server_port}/internal/state/{session_id}"
        self._command_url = f"http://127.0.0.1:{server_port}/internal/command/{session_id}"
        self._timeout = aiohttp.ClientTimeout(total=2)
        self._session: aiohttp.ClientSession | None = None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=self._timeout)
        return self._session

    async def broadcast(self, data: dict):
        try:
            session = await self._get_session()
            await session.post(self._url, json=data)
        except Exception as e:
            logger.warning(f"State broadcast failed: {e}")

    async def poll_command(self) -> dict | None:
        """Non-blocking check for a pending frontend command. Returns the command dict or None."""
        try:
            session = await self._get_session()
            async with session.get(self._command_url) as resp:
                data = await resp.json()
                return data.get("command")
        except Exception as e:
            logger.warning(f"Command poll failed: {e}")
            return None

    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()


async def run_bot(room_url: str, session_id: str, difficulty: str, server_port: int):
    llm = LLMServices()

    # Use hardcoded word list — no Gemini needed for this
    word_list = FALLBACK_WORDS.get(difficulty, FALLBACK_WORDS["medium"]).copy()
    word_list = word_list[:config.WORDS_PER_GAME]

    game_state = GameState(
        word_list=word_list,
        difficulty=difficulty,
        total_words=len(word_list),
        state=GameStateEnum.IDLE,
    )

    ws_broadcaster = WebSocketBroadcaster(session_id, server_port)

    # ── Pipecat pipeline ──────────────────────────────────────────────────────

    transport = DailyTransport(
        room_url,
        None,
        "Spell Bee Bot",
        DailyParams(
            audio_out_enabled=True,
            audio_in_enabled=True,
            vad_analyzer=SileroVADAnalyzer(
                params=VADParams(
                    stop_secs=config.VAD_STOP_SECS,
                    # Give extra time between letters
                )
            ),
        ),
    )

    stt = DeepgramSTTService(
        api_key=config.DEEPGRAM_API_KEY,
        # Nova-2 is best for letter-by-letter spelling
        model="nova-2",
    )

    spelling_processor = SpellingBotProcessor(game_state, ws_broadcaster, llm)

    tts = DeepgramTTSService(
        api_key=config.DEEPGRAM_API_KEY,
        settings=DeepgramTTSService.Settings(voice="aura-asteria-en"),
    )

    pipeline = Pipeline([
        transport.input(),       # Audio in + VAD → UserStarted/StoppedSpeakingFrame
        stt,                     # Audio → TranscriptionFrame
        spelling_processor,      # Game logic FrameProcessor (custom)
        tts,                     # TextFrame → Audio
        transport.output(),      # Audio out via Daily WebRTC
    ])

    # allow_interruptions=True: if user speaks while bot talks,
    # pipeline fires StartInterruptionFrame upstream and cancels TTS
    task = PipelineTask(
        pipeline,
        params=PipelineParams(allow_interruptions=True),
    )

    # ── Daily event handlers ──────────────────────────────────────────────────

    @transport.event_handler("on_first_participant_joined")
    async def on_first_participant_joined(_transport, participant):
        logger.info(f"Participant joined: {participant['id']}")
        await spelling_processor.start_game()

    @transport.event_handler("on_participant_left")
    async def on_participant_left(_transport, participant, reason):
        logger.info(f"Participant left: {participant['id']}")
        await task.cancel()

    runner = PipelineRunner()
    try:
        await runner.run(task)
    finally:
        await ws_broadcaster.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--room-url", required=True)
    parser.add_argument("--session-id", required=True)
    parser.add_argument("--difficulty", default="medium")
    parser.add_argument("--server-port", type=int, default=8000)
    args = parser.parse_args()

    asyncio.run(run_bot(
        args.room_url, args.session_id,
        args.difficulty, args.server_port,
    ))
