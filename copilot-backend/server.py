"""HTTP side of the copilot backend.

    python server.py          (serves on http://localhost:8080)

GET  /get-token        -> {"token": ...}   (the React app's REACT_APP_AUTH_URL contract)
POST /copilot/start    {"meetingId": ...}  starts one bot process for that room
POST /copilot/stop     {"meetingId": ...}
GET  /copilot/status

Each bot runs as its own process, so one room's SDK connection and audio
work can't stall another's.
"""

import os
import re
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import config
from auth import create_token

HERE = Path(__file__).resolve().parent
MEETING_ID = re.compile(r"^\w{4}-\w{4}-\w{4}$")

bots: dict[str, subprocess.Popen] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    for proc in bots.values():
        if proc.poll() is None:
            proc.terminate()


app = FastAPI(title="Underwriter Copilot", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Org-Id", "ngrok-skip-browser-warning"],
)


class MeetingRequest(BaseModel):
    meetingId: str


def _check(meeting_id: str) -> str:
    if not MEETING_ID.match(meeting_id):
        raise HTTPException(400, "invalid meetingId")
    return meeting_id


@app.get("/get-token")
def get_token():
    try:
        return {"token": create_token()}
    except RuntimeError as e:
        raise HTTPException(500, str(e))


@app.post("/copilot/start")
def start_copilot(req: MeetingRequest):
    meeting_id = _check(req.meetingId)
    proc = bots.get(meeting_id)
    if proc and proc.poll() is None:
        return {"status": "already_running", "meetingId": meeting_id}
    bots[meeting_id] = subprocess.Popen(
        [sys.executable, str(HERE / "bot.py"), "--meeting-id", meeting_id],
        cwd=HERE,
    )
    return {"status": "started", "meetingId": meeting_id}


@app.post("/copilot/stop")
def stop_copilot(req: MeetingRequest):
    proc = bots.pop(_check(req.meetingId), None)
    if proc and proc.poll() is None:
        proc.terminate()
        return {"status": "stopping"}
    return {"status": "not_running"}


@app.get("/copilot/status")
def status():
    for mid in [m for m, p in bots.items() if p.poll() is not None]:
        bots.pop(mid)
    return {"running": sorted(bots)}


if __name__ == "__main__":
    import uvicorn

    # Local default: localhost:8080. A hosting platform sets HOST/PORT for you.
    uvicorn.run(app, host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8080")))
