"""
SpellingBotProcessor — Pipecat FrameProcessor that owns the voice pipeline.

Responsibilities (this file only):
  - Receive frames from Pipecat (VAD, STT, interruptions, bot-speaking)
  - Manage turn state: when has the user finished speaking?
  - Filter out Deepgram echo from the bot's own TTS
  - Transition GameState between READING_WORD ↔ WAITING_FOR_SPELL
  - Delegate to TurnHandlersMixin once a complete user turn is ready

For the game logic (what happens when a word is spelled, skipped, etc.)
see processors/turn_handlers.py.

Turn-taking model:
  VAD detects speech end → UserStoppedSpeakingFrame
  DeepgramSTT flushes   → TranscriptionFrame  (may arrive before or after Stop)
  _user_turn_ended flag bridges the race: whichever arrives second triggers
  _process_turn().

Interruption model (allow_interruptions=True on PipelineTask):
  User speaks while bot talks → pipeline emits StartInterruptionFrame upstream
  TTS is cancelled automatically; we reset state for a fresh user turn.
"""
import asyncio
import logging

from pipecat.frames.frames import (
    BotStoppedSpeakingFrame,
    InterimTranscriptionFrame,
    StartInterruptionFrame,
    TextFrame,
    TranscriptionFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameProcessor, FrameDirection

from config import SILENCE_TIMEOUT_SECS
from game_state import GameState, GameStateEnum
from processors.intent_detector import Intent
from processors.turn_handlers import TurnHandlersMixin

logger = logging.getLogger(__name__)


class SpellingBotProcessor(TurnHandlersMixin, FrameProcessor):
    """
    Pipeline position: DeepgramSTT → [this] → DeepgramTTS

    Receives frames from upstream (STT / VAD) and downstream (TTS / transport).
    Emits TextFrame downstream to TTS when the bot should speak.
    All game logic (intent dispatch, scoring) lives in TurnHandlersMixin.
    """

    def __init__(self, game_state: GameState, ws_broadcaster, llm_services):
        super().__init__()
        self._gs = game_state
        self._ws = ws_broadcaster
        self._llm = llm_services

        # Transcript accumulator — holds letters across multiple VAD segments
        self._transcript_buffer = ""

        # Timers
        self._silence_task: asyncio.Task | None = None
        self._command_poll_task: asyncio.Task | None = None

        # VAD/STT race-condition bridge:
        # Stop frame fires before final TranscriptionFrame.
        # Whichever arrives second triggers _process_turn().
        self._user_turn_ended = False

        # True while the bot is producing TTS audio
        self._bot_speaking = False

        # Monotonic timestamp of the last time bot stopped speaking.
        # Used to discard Deepgram echo that arrives with latency.
        self._bot_stopped_at: float = 0.0

        # True when a VAD-started event fired while bot was speaking
        # (i.e. the "user speech" was actually the bot's own TTS audio).
        # Cleared on the first genuine user speech after bot finishes.
        self._vad_from_bot_audio = False

    # ── Pipecat frame dispatch ────────────────────────────────────────────────

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)

        # Pipecat 0.0.101+ uses VADUserStarted/StoppedSpeakingFrame.
        # Accept both variants for backward compatibility.
        if isinstance(frame, (UserStartedSpeakingFrame, VADUserStartedSpeakingFrame)):
            await self._on_user_started()
            await self.push_frame(frame, direction)

        elif isinstance(frame, InterimTranscriptionFrame):
            # Forward to UI for live transcript display — don't process
            await self._ws.broadcast({"transcript": frame.text, "is_final": False})

        elif isinstance(frame, TranscriptionFrame):
            await self._on_transcription(frame)

        elif isinstance(frame, (UserStoppedSpeakingFrame, VADUserStoppedSpeakingFrame)):
            await self._on_user_stopped()
            await self.push_frame(frame, direction)

        elif isinstance(frame, StartInterruptionFrame):
            await self._on_interruption()
            await self.push_frame(frame, direction)

        elif isinstance(frame, BotStoppedSpeakingFrame):
            await self._on_bot_stopped_speaking()
            await self.push_frame(frame, direction)

        else:
            await self.push_frame(frame, direction)

    # ── VAD handlers ─────────────────────────────────────────────────────────

    async def _on_user_started(self):
        if self._bot_speaking:
            # VAD is picking up the bot's own TTS output — mark and ignore
            self._vad_from_bot_audio = True
            return
        if self._vad_from_bot_audio:
            # First real user speech after bot finished — discard any echo
            # transcript that may have accumulated, then clear the flag.
            # (Only clear once so mid-spelling pauses don't wipe partial input.)
            self._vad_from_bot_audio = False
            self._transcript_buffer = ""
        self._user_turn_ended = False
        self._cancel_silence_timer()
        self._cancel_command_poll()

    async def _on_user_stopped(self):
        if self._gs.state != GameStateEnum.WAITING_FOR_SPELL:
            return
        if self._vad_from_bot_audio:
            # Stop event paired with a VAD trigger from bot audio — discard
            self._vad_from_bot_audio = False
            self._transcript_buffer = ""
            return
        if self._transcript_buffer.strip():
            await self._process_turn()
        else:
            # Transcript hasn't arrived yet — set flag and wait
            self._user_turn_ended = True

    # ── STT handler ───────────────────────────────────────────────────────────

    # Deepgram echo from bot TTS can arrive up to this many seconds after
    # the bot stops speaking.  Transcriptions in this window are discarded.
    _ECHO_COOLDOWN_SECS = 1.5

    async def _on_transcription(self, frame: TranscriptionFrame):
        if self._gs.state != GameStateEnum.WAITING_FOR_SPELL:
            return

        elapsed = asyncio.get_event_loop().time() - self._bot_stopped_at
        if elapsed < self._ECHO_COOLDOWN_SECS:
            logger.debug(
                f"Discarding echo transcript ({elapsed:.2f}s after bot stopped): {frame.text!r}"
            )
            return

        self._transcript_buffer += (" " if self._transcript_buffer else "") + frame.text
        await self._ws.broadcast({
            "transcript": self._transcript_buffer.strip(),
            "is_final": True,
        })

        if self._user_turn_ended:
            # VAD stop already fired — transcript just caught up
            self._user_turn_ended = False
            await self._process_turn()

    # ── Turn processing ───────────────────────────────────────────────────────

    async def _process_turn(self):
        """Classify the completed user turn and dispatch to the right handler."""
        transcript = self._transcript_buffer.strip()
        self._transcript_buffer = ""
        self._user_turn_ended = False

        if not transcript:
            return

        self._cancel_silence_timer()

        try:
            # Fast path: check for a trailing command keyword before calling Groq
            intent = self._trailing_command(transcript)
            if intent is None:
                intent = await self._llm.intent_detector.classify(transcript)
            logger.info(f"Intent={intent.value} transcript={transcript!r}")

            handlers = {
                Intent.SPELLING:       self._handle_spelling,
                Intent.REPEAT_REQUEST: self._handle_repeat,
                Intent.HINT_REQUEST:   self._handle_hint,
                Intent.SKIP_REQUEST:   self._handle_skip,
                Intent.QUIT:           self._handle_quit,
            }
            await handlers.get(intent, self._handle_unclear)(transcript)

        except Exception:
            logger.exception("Turn processing failed — recovering")
            await self._speak("Sorry, I had a problem with that. Try again.")

    # ── Interruption handler ──────────────────────────────────────────────────

    async def _on_interruption(self):
        """
        User spoke while bot was talking.  Pipeline already cancelled TTS.
        Reset all state so the next UserStopped is treated as a fresh turn.
        """
        logger.info(f"Interruption in state={self._gs.state.value}")
        self._transcript_buffer = ""
        self._user_turn_ended = False
        self._bot_speaking = False
        self._vad_from_bot_audio = False
        self._cancel_silence_timer()
        self._cancel_command_poll()

        if self._gs.state == GameStateEnum.READING_WORD:
            self._gs.state = GameStateEnum.WAITING_FOR_SPELL
            await self._ws.broadcast(self._gs.safe_frontend_data())

    # ── Bot speaking state ────────────────────────────────────────────────────

    async def _on_bot_stopped_speaking(self):
        self._bot_speaking = False
        self._bot_stopped_at = asyncio.get_event_loop().time()
        # Keep _vad_from_bot_audio=True: the tail of the bot's audio may still
        # trigger VAD for a second or two.  Cleared in _on_user_started() when
        # the user genuinely speaks.
        self._vad_from_bot_audio = True
        self._transcript_buffer = ""
        self._user_turn_ended = False

        if self._gs.state == GameStateEnum.READING_WORD:
            self._gs.state = GameStateEnum.WAITING_FOR_SPELL
            await self._ws.broadcast(self._gs.safe_frontend_data())
            self._start_silence_timer()
            self._start_command_poll()

    async def _speak(self, text: str):
        """Push a TextFrame to TTS and mark bot as speaking."""
        self._bot_speaking = True
        self._gs.state = GameStateEnum.READING_WORD
        self._gs.last_result = None
        await self._ws.broadcast(self._gs.safe_frontend_data())
        await self.push_frame(TextFrame(text))

    # ── Silence timer ─────────────────────────────────────────────────────────

    def _start_silence_timer(self):
        self._cancel_silence_timer()
        self._silence_task = asyncio.create_task(self._silence_check())

    def _cancel_silence_timer(self):
        if self._silence_task and not self._silence_task.done():
            self._silence_task.cancel()
        self._silence_task = None

    async def _silence_check(self):
        await asyncio.sleep(SILENCE_TIMEOUT_SECS)
        if self._gs.state == GameStateEnum.WAITING_FOR_SPELL:
            await self._speak("Still there? Take your time — spell the word or say repeat.")
            self._start_silence_timer()

    # ── Retry command poll ────────────────────────────────────────────────────
    # Polls the server every 0.5s for a "retry" button press from the frontend.

    def _start_command_poll(self):
        self._cancel_command_poll()
        self._command_poll_task = asyncio.create_task(self._poll_commands())

    def _cancel_command_poll(self):
        if self._command_poll_task and not self._command_poll_task.done():
            self._command_poll_task.cancel()
        self._command_poll_task = None

    async def _poll_commands(self):
        while self._gs.state == GameStateEnum.WAITING_FOR_SPELL:
            await asyncio.sleep(0.5)
            cmd = await self._ws.poll_command()
            if cmd and cmd.get("action") == "retry":
                logger.info("Retry command received")
                self._cancel_silence_timer()
                await self._handle_retry()
                return

    # ── Game start ────────────────────────────────────────────────────────────

    async def start_game(self):
        self._gs.state = GameStateEnum.READING_WORD
        await self._ws.broadcast(self._gs.safe_frontend_data())
        intro = (
            f"Welcome to Spell Bee! {self._gs.total_words} words on "
            f"{self._gs.difficulty} difficulty. {self._word_intro()}"
        )
        await self._speak(intro)
