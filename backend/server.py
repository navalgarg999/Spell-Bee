import asyncio
import logging
import os
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, Optional

import aiohttp
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Spell Bee")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ── Daily room helpers ────────────────────────────────────────────────────────

async def create_daily_room() -> dict:
    now_ts = int(datetime.now(timezone.utc).timestamp())
    async with aiohttp.ClientSession() as http:
        headers = {
            "Authorization": f"Bearer {config.DAILY_API_KEY}",
            "Content-Type": "application/json",
        }
        async with http.post(
            "https://api.daily.co/v1/rooms",
            headers=headers,
            json={"properties": {"exp": now_ts + 1800}},
        ) as resp:
            body = await resp.json()
            if resp.status != 200:
                logger.error(f"Daily room failed {resp.status}: {body}")
                raise HTTPException(500, f"Failed to create room: {body.get('error', resp.status)}")
            room_data = body

        async with http.post(
            "https://api.daily.co/v1/meeting-tokens",
            headers=headers,
            json={"properties": {"room_name": room_data["name"], "exp": now_ts + 1800}},
        ) as resp:
            body = await resp.json()
            if resp.status != 200:
                raise HTTPException(500, "Failed to create Daily token")
            token_data = body

    return {"url": room_data["url"], "token": token_data["token"]}


# ── Session storage ───────────────────────────────────────────────────────────

class SessionData:
    def __init__(self, process, room_url: str):
        self.process = process
        self.room_url = room_url
        self.created_at = datetime.now(timezone.utc)
        self.queue: asyncio.Queue = asyncio.Queue()
        self.command_queue: asyncio.Queue = asyncio.Queue()


active_sessions: Dict[str, SessionData] = {}
ip_session_count: Dict[str, int] = defaultdict(int)


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/")
async def root():
    return RedirectResponse(url="/app/")


class StartSessionRequest(BaseModel):
    difficulty: Optional[str] = "medium"


@app.post("/start-session")
async def start_session(body: StartSessionRequest, request: Request):
    client_host = request.client.host if request.client else "unknown"
    if ip_session_count[client_host] >= 3:
        raise HTTPException(429, "Too many active sessions")

    difficulty = body.difficulty or config.DEFAULT_DIFFICULTY
    if difficulty not in ("easy", "medium", "hard"):
        difficulty = "medium"

    room = await create_daily_room()
    session_id = str(uuid.uuid4())

    proc = await asyncio.create_subprocess_exec(
        "python", "bot.py",
        "--room-url", room["url"],
        "--session-id", session_id,
        "--difficulty", difficulty,
        "--server-port", str(config.PORT),
        cwd=os.path.dirname(os.path.abspath(__file__)),
    )

    active_sessions[session_id] = SessionData(process=proc, room_url=room["url"])
    ip_session_count[client_host] += 1
    asyncio.create_task(_monitor_process(session_id, client_host, proc))

    return {
        "session_id": session_id,
        "room_url": room["url"],
        "token": room["token"],
    }


@app.post("/internal/state/{session_id}")
async def internal_state_update(session_id: str, request: Request):
    """Bot subprocess POSTs game/transcript state here → forwarded over WebSocket."""
    session = active_sessions.get(session_id)
    if not session:
        return {"ok": False}
    data = await request.json()
    await session.queue.put(data)
    return {"ok": True}


@app.websocket("/game-state/{session_id}")
async def game_state_ws(websocket: WebSocket, session_id: str):
    await websocket.accept()
    session = active_sessions.get(session_id)
    if not session:
        await websocket.close(code=4004)
        return
    try:
        while True:
            try:
                data = await asyncio.wait_for(session.queue.get(), timeout=30.0)
                await websocket.send_json(data)
            except asyncio.TimeoutError:
                await websocket.send_json({"ping": True})
    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.warning(f"WS error {session_id}: {e}")
    finally:
        _cleanup_session(session_id)


@app.post("/session/{session_id}/command")
async def send_command(session_id: str, request: Request):
    """Frontend POSTs user commands (e.g. retry) here → forwarded to bot via poll."""
    session = active_sessions.get(session_id)
    if not session:
        raise HTTPException(404, "Session not found")
    data = await request.json()
    await session.command_queue.put(data)
    return {"ok": True}


@app.get("/internal/command/{session_id}")
async def get_command(session_id: str):
    """Bot subprocess polls here to receive pending commands from the frontend."""
    session = active_sessions.get(session_id)
    if not session:
        return {"command": None}
    try:
        cmd = session.command_queue.get_nowait()
        return {"command": cmd}
    except asyncio.QueueEmpty:
        return {"command": None}


@app.get("/health")
async def health():
    return {"status": "ok", "active_sessions": len(active_sessions)}


async def _monitor_process(session_id: str, client_host: str, proc):
    await proc.wait()
    logger.info(f"Bot process ended: {session_id}")
    active_sessions.pop(session_id, None)
    ip_session_count[client_host] = max(0, ip_session_count.get(client_host, 1) - 1)


def _cleanup_session(session_id: str):
    session = active_sessions.pop(session_id, None)
    if session and session.process.returncode is None:
        session.process.terminate()


frontend_path = os.path.join(os.path.dirname(__file__), "..", "frontend")
if os.path.exists(frontend_path):
    app.mount("/app", StaticFiles(directory=frontend_path, html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=config.PORT, reload=False)
