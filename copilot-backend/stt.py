"""One streaming Sarvam AI speech-to-text connection per speaker.

Each participant's audio goes to its own STT stream, so every transcript is
attributed to exactly one speaker without diarization.

Protocol: Sarvam realtime streaming, wss://api.sarvam.ai/speech-to-text-realtime/ws
  client -> {"event": "audio_input", "audio": <base64 16 kHz mono PCM s16le>}
            {"event": "ping"} keepalive, {"event": "end"} to close
  server -> vad.speech_start / transcript.partial / transcript.final / vad.speech_end,
            session.begin, session.end, pong, error  (event name under "event")

Sarvam ends an utterance after silence_duration_ms of quiet and sends one
transcript.final for it. With return_timestamps=true the final carries
start_s / end_s, seconds since the stream started. Those are converted to
wall-clock time on this machine (one shared clock for both speakers), which
is what lets the conversation be ordered correctly across two streams.
"""

import asyncio
import base64
import bisect
import json
import logging
import time
from typing import Callable, Optional
from urllib.parse import urlencode

import websockets

import config

log = logging.getLogger("copilot.stt")

SARVAM_URL = "wss://api.sarvam.ai/speech-to-text-realtime/ws"
CHUNK_BYTES = 3200          # 100 ms of 16 kHz mono s16le, the size Sarvam recommends
PING_EVERY_S = 20.0         # Sarvam closes a stream after 60 s without audio
CHECKPOINT_EVERY_S = 0.5


# at most this much audio is held while the STT connection opens (10 s)
BACKLOG_MAX_BYTES = 10 * 2 * 16000


class SarvamStream:
    def __init__(
        self,
        label: str,
        on_segment: Callable[[str, float, float], None],
        on_utterance_end: Callable[[], None],
        on_speech: Callable[[], None],
    ):
        """
        on_segment(text, start_wall, end_wall): a finalized utterance.
        on_utterance_end(): the speaker has stopped talking.
        on_speech(): the speaker is talking right now (VAD / partial transcript).
        """
        self.label = label
        self._on_segment = on_segment
        self._on_utterance_end = on_utterance_end
        self._on_speech = on_speech

        self._ws = None
        self._closing = False
        self._runner: Optional[asyncio.Task] = None
        self._buffer = bytearray()
        self._buffer_wall: Optional[float] = None
        # audio that arrives while connecting is held here and sent once connected,
        # so the first words after someone unmutes are not lost
        self._backlog: list[tuple[bytes, float]] = []
        self._backlog_bytes = 0
        self._replaying = False

        # audio clock: seconds of audio sent on the current connection
        self._sent_s = 0.0
        self._checkpoints_off: list[float] = []
        self._checkpoints_wall: list[float] = []
        # fallback when a final has no timestamps: when VAD heard each utterance begin
        self._speech_start_wall: dict[int, float] = {}

    # ---------- lifecycle ----------

    def start(self):
        self._runner = asyncio.create_task(self._run(), name=f"stt-{self.label}")

    async def close(self):
        self._closing = True
        ws = self._ws
        if ws is not None:
            try:
                await self._flush_buffer(ws)
                await ws.send(json.dumps({"event": "end"}))  # server finalizes, then closes
            except Exception:
                pass
        if self._runner:
            try:
                await asyncio.wait_for(self._runner, timeout=5)
            except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
                self._runner.cancel()

    async def _run(self):
        params = {
            "language_code": config.STT_LANGUAGE,
            "model": config.STT_MODEL,
            "mode": config.STT_MODE,
            "stream_type": config.STT_STREAM_TYPE,
            "endpointing": "vad",
            "silence_duration_ms": config.STT_SILENCE_MS,
            "encoding": "linear16",
            "sample_rate": config.STT_SAMPLE_RATE,
            "return_timestamps": "true",
        }
        url = f"{SARVAM_URL}?{urlencode(params)}"
        headers = {"api-subscription-key": config.SARVAM_API_KEY}

        backoff = 1.0
        while not self._closing:
            try:
                async with websockets.connect(url, additional_headers=headers, max_size=None) as ws:
                    self._ws = ws
                    self._reset_clock()
                    backoff = 1.0
                    log.info("[%s] STT connected", self.label)
                    await self._replay_backlog(ws)
                    pinger = asyncio.create_task(self._ping(ws))
                    try:
                        async for raw in ws:
                            self._handle(raw)
                    finally:
                        pinger.cancel()
            except asyncio.CancelledError:
                break
            except websockets.InvalidStatus as e:
                log.error("[%s] Sarvam refused the connection (HTTP %s); check SARVAM_API_KEY",
                          self.label, e.response.status_code)
            except Exception as e:
                log.warning("[%s] STT connection error: %s", self.label, e)
            finally:
                self._ws = None
            if not self._closing:
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 15)
        log.info("[%s] STT closed", self.label)

    async def _ping(self, ws):
        while True:
            await asyncio.sleep(PING_EVERY_S)
            try:
                await ws.send(json.dumps({"event": "ping"}))
            except Exception:
                return

    # ---------- audio in ----------

    async def send(self, pcm16_mono: bytes, arrival_wall: float):
        """Queue 16 kHz mono PCM; sent in ~100 ms chunks. arrival_wall = when it reached the bot."""
        if not pcm16_mono:
            return
        ws = self._ws
        if ws is None or self._replaying:
            self._hold(pcm16_mono, arrival_wall)
            return
        await self._append(ws, pcm16_mono, arrival_wall)

    def _hold(self, pcm16_mono: bytes, arrival_wall: float):
        if self._closing:
            return
        self._backlog.append((pcm16_mono, arrival_wall))
        self._backlog_bytes += len(pcm16_mono)
        while self._backlog_bytes > BACKLOG_MAX_BYTES:
            dropped, _ = self._backlog.pop(0)
            self._backlog_bytes -= len(dropped)

    async def _replay_backlog(self, ws):
        self._replaying = True
        try:
            while self._backlog:
                pcm, wall = self._backlog.pop(0)
                self._backlog_bytes -= len(pcm)
                await self._append(ws, pcm, wall)
        finally:
            self._replaying = False

    async def _append(self, ws, pcm16_mono: bytes, arrival_wall: float):
        if self._buffer_wall is None:
            self._buffer_wall = arrival_wall
        self._buffer += pcm16_mono
        if len(self._buffer) >= CHUNK_BYTES:
            await self._flush_buffer(ws)

    async def _flush_buffer(self, ws):
        if not self._buffer:
            return
        chunk, wall = bytes(self._buffer), self._buffer_wall or time.time()
        self._buffer.clear()
        self._buffer_wall = None
        if not self._checkpoints_off or self._sent_s - self._checkpoints_off[-1] >= CHECKPOINT_EVERY_S:
            self._checkpoints_off.append(self._sent_s)
            self._checkpoints_wall.append(wall)
        try:
            await ws.send(json.dumps({"event": "audio_input",
                                      "audio": base64.b64encode(chunk).decode("ascii")}))
        except Exception:
            return
        self._sent_s += len(chunk) / 2 / config.STT_SAMPLE_RATE

    def _reset_clock(self):
        self._sent_s = 0.0
        self._checkpoints_off.clear()
        self._checkpoints_wall.clear()
        self._speech_start_wall.clear()
        self._buffer.clear()
        self._buffer_wall = None

    def _to_wall(self, offset_s: float) -> float:
        """Map an audio offset on this stream to wall-clock time via the nearest earlier checkpoint."""
        if not self._checkpoints_off:
            return time.time()
        i = max(bisect.bisect_right(self._checkpoints_off, offset_s) - 1, 0)
        return self._checkpoints_wall[i] + (offset_s - self._checkpoints_off[i])

    # ---------- results out ----------

    def _handle(self, raw):
        if isinstance(raw, bytes):
            return
        try:
            msg = json.loads(raw)
        except ValueError:
            return
        event = msg.get("event")

        if event == "vad.speech_start":
            self._speech_start_wall[msg.get("utterance_idx", -1)] = time.time()
            self._on_speech()
        elif event == "transcript.partial":
            self._on_speech()
        elif event == "transcript.final":
            text = (msg.get("text") or "").strip()
            idx = msg.get("utterance_idx", -1)
            heard_at = self._speech_start_wall.pop(idx, None)
            if text:
                start_s, end_s = _seconds(msg.get("start_s")), _seconds(msg.get("end_s"))
                if start_s is not None and end_s is not None:
                    start, end = self._to_wall(start_s), self._to_wall(end_s)
                else:
                    end = time.time()
                    start = heard_at if heard_at is not None else end
                self._on_segment(text, start, end)
            # Sarvam sends one final per utterance, after the speaker went quiet
            self._on_utterance_end()
        elif event == "error":
            level = logging.ERROR if msg.get("is_fatal") else logging.WARNING
            log.log(level, "[%s] Sarvam error %s: %s", self.label, msg.get("code"), msg.get("message"))
        elif event == "session.end":
            log.info("[%s] Sarvam session ended (%s s of audio billed)",
                     self.label, msg.get("audio_duration_s"))


def _seconds(value) -> Optional[float]:
    """Sarvam's schema types timestamps as float-in-string; accept either."""
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None
