// ── State ─────────────────────────────────────────────────────────────────────
let selectedDifficulty = "medium";
let sessionId = null;
let ws = null;
let callFrame = null;
let correctWords = [];
let wrongWords = [];

// ── API calls ─────────────────────────────────────────────────────────────────
// All server communication goes through these three functions.

async function apiStartSession(difficulty) {
  const resp = await fetch("/start-session", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ difficulty }),
  });
  if (!resp.ok) throw new Error((await resp.json()).detail || "Server error");
  return resp.json(); // { session_id, room_url, token }
}

function wsConnect(sid) {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/game-state/${sid}`);
  ws.onmessage = evt => {
    const data = JSON.parse(evt.data);
    if (data.ping) return;
    handleServerUpdate(data);
  };
}

async function apiSendCommand(action) {
  if (!sessionId) return;
  await fetch(`/session/${sessionId}/command`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action }),
  });
}

// ── Daily WebRTC ──────────────────────────────────────────────────────────────
// Headless audio-only call — user hears bot, bot hears user via Daily.co.

async function joinDailyRoom(roomUrl, token) {
  if (!window.DailyIframe) {
    await new Promise((res, rej) => {
      const s = document.createElement("script");
      s.src = "https://unpkg.com/@daily-co/daily-js";
      s.onload = res; s.onerror = rej;
      document.head.appendChild(s);
    });
  }

  callFrame = window.DailyIframe.createCallObject();
  callFrame.on("left-meeting", endSession);
  callFrame.on("error", e => console.error("Daily error:", e));

  // Attach the bot's remote audio track so the user can hear it
  callFrame.on("track-started", evt => {
    if (!evt.participant || evt.participant.local) return;
    if (evt.track.kind !== "audio") return;
    const audio = document.createElement("audio");
    audio.autoplay = true;
    audio.srcObject = new MediaStream([evt.track]);
    audio.play().catch(() => {});
    document.body.appendChild(audio);
    evt.track.onended = () => audio.remove();
  });

  await callFrame.join({ url: roomUrl, token, startAudioOff: false, startVideoOff: true });
}

// ── WebSocket message handler ─────────────────────────────────────────────────
// Server sends two kinds of messages:
//   { transcript, is_final }          — live STT text from Deepgram
//   { word_number, total_words, score, state, last_result, ... } — game state

function handleServerUpdate(data) {
  if (data.transcript !== undefined) {
    showTranscript(data.transcript, !data.is_final);
    return;
  }

  const { word_number, total_words, score, state, last_result } = data;

  if (word_number !== undefined) {
    document.getElementById("word-counter").textContent = `Word ${word_number} / ${total_words}`;
    document.getElementById("score-display").textContent = `Score: ${score}`;
  }

  const micIcon = document.getElementById("mic-icon");

  if (state === "reading_word") {
    micIcon.className = "mic-icon bot-speaking";
    setStateLabel("Bot is speaking…");
    hideResult();
    clearTranscript();
    document.getElementById("retry-btn").style.display = "none";

  } else if (state === "waiting_for_spell") {
    micIcon.className = "mic-icon user-speaking";
    setStateLabel("Your turn — spell the word!");
    if (last_result !== null && last_result !== undefined) showResult(last_result);
    if (word_number !== undefined && word_number > 1) {
      document.getElementById("retry-btn").style.display = "block";
    }

  } else if (state === "game_over") {
    micIcon.className = "mic-icon";
    if (data.correct_words) correctWords = data.correct_words;
    if (data.wrong_words)   wrongWords   = data.wrong_words;
    // Delay so debrief TTS has time to finish playing before overlay appears
    setTimeout(() => showGameOver(score, total_words), 4000);
  }
}

// ── Session lifecycle ─────────────────────────────────────────────────────────

async function startGame() {
  const btn = document.getElementById("start-btn");
  const errEl = document.getElementById("start-error");
  btn.disabled = true;
  btn.textContent = "Starting…";
  errEl.style.display = "none";
  correctWords = []; wrongWords = [];

  try {
    const data = await apiStartSession(selectedDifficulty);
    sessionId = data.session_id;

    showPanel("playing");
    setStateLabel("Connecting…");

    await joinDailyRoom(data.room_url, data.token);
    wsConnect(sessionId);
  } catch (e) {
    errEl.textContent = e.message;
    errEl.style.display = "block";
    btn.disabled = false;
    btn.textContent = "Start Game";
  }
}

function endSession() {
  if (ws) { ws.close(); ws = null; }
  if (callFrame) { callFrame.destroy(); callFrame = null; }
  sessionId = null;
}

// ── UI helpers ────────────────────────────────────────────────────────────────

function showPanel(name) {
  document.querySelectorAll("[data-panel]").forEach(el => {
    el.style.display = el.dataset.panel === name ? "block" : "none";
  });
}

function setStateLabel(t) {
  document.getElementById("state-label").textContent = t;
}

function showTranscript(text, interim) {
  const el = document.getElementById("transcript-box");
  el.style.display = "block";
  el.textContent = text;
  el.className = "transcript-box" + (interim ? " interim" : "");
}

function clearTranscript() {
  const el = document.getElementById("transcript-box");
  el.style.display = "none";
  el.textContent = "";
}

function showResult(ok) {
  const el = document.getElementById("result-banner");
  el.style.display = "flex";
  el.className = "result-banner " + (ok ? "correct" : "incorrect");
  el.textContent = ok ? "✓ Correct!" : "✗ Incorrect";
}

function hideResult() {
  document.getElementById("result-banner").style.display = "none";
}

function showGameOver(score, total) {
  document.getElementById("final-score").textContent = score;
  document.getElementById("final-label").textContent = `out of ${total}`;
  const cEl = document.getElementById("correct-words");
  const wEl = document.getElementById("wrong-words");
  cEl.innerHTML = ""; wEl.innerHTML = "";
  correctWords.forEach(w => {
    const chip = document.createElement("span");
    chip.className = "word-chip correct"; chip.textContent = w; cEl.appendChild(chip);
  });
  wrongWords.forEach(w => {
    const chip = document.createElement("span");
    chip.className = "word-chip incorrect"; chip.textContent = w; wEl.appendChild(chip);
  });
  showPanel("gameover");
}

// ── Event listeners ───────────────────────────────────────────────────────────

document.querySelectorAll(".difficulty-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".difficulty-btn").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    selectedDifficulty = btn.dataset.diff;
  });
});

document.getElementById("start-btn").addEventListener("click", startGame);

document.getElementById("retry-btn").addEventListener("click", async () => {
  document.getElementById("retry-btn").style.display = "none";
  try { await apiSendCommand("retry"); } catch (e) { console.error("Retry failed:", e); }
});

document.getElementById("play-again-btn").addEventListener("click", () => {
  endSession();
  showPanel("idle");
  const b = document.getElementById("start-btn");
  b.disabled = false; b.textContent = "Start Game";
});

// ── Init ──────────────────────────────────────────────────────────────────────
showPanel("idle");
