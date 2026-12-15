"""The copilot bot: joins a VideoSDK room silently and assists the underwriter.

    python bot.py --meeting-id abcd-efgh-ijkl

Pipeline per call:
  each participant's audio ─► its own Sarvam STT stream ─► ordered Conversation
  student finishes a turn ─► Gemini (short JSON) ─► PubSub, sent only to the underwriter

The bot joins with mic and camera off and metaData.role = "copilot", which the
React app uses to hide it from the grid. It leaves once the room has had no
humans in it for EMPTY_ROOM_GRACE_S.
"""

import argparse
import asyncio
import contextlib
import logging
import signal
import time

print("Loading VideoSDK, please wait...", flush=True)  # first import can take ~30s on macOS

import av
from videosdk import (
    MeetingConfig,
    MeetingEventHandler,
    Participant,
    ParticipantEventHandler,
    PubSubPublishConfig,
    Stream,
    VideoSDK,
)
from vsaiortc.mediastreams import MediaStreamError

import config
from auth import create_token
from conversation import Conversation
from copilot import Copilot
from stt import SarvamStream

log = logging.getLogger("copilot.bot")


class Speaker:
    """One human in the room: their role, their audio reader and their STT stream."""

    def __init__(self, bot: "CopilotBot", participant: Participant):
        self.bot = bot
        self.id = participant.id
        self.name = participant.display_name or "Unknown"
        meta = participant.meta_data if isinstance(participant.meta_data, dict) else {}
        self.role = str(meta.get("role") or "unknown").lower()
        self.stt: SarvamStream | None = None
        self.reader: asyncio.Task | None = None

    @property
    def label(self) -> str:
        return f"{self.role}:{self.name}"

    async def attach(self, stream: Stream):
        await self.detach()
        self.stt = SarvamStream(
            self.label,
            on_segment=lambda text, s, e: self.bot.on_segment(self, text, s, e),
            on_utterance_end=lambda: self.bot.on_utterance_end(self),
            on_speech=self.bot.on_speech,
        )
        self.stt.start()
        self.reader = asyncio.create_task(self._pump(stream), name=f"audio-{self.label}")
        log.info("listening to %s", self.label)

    async def detach(self):
        if self.reader:
            self.reader.cancel()
            self.reader = None
        if self.stt:
            stt, self.stt = self.stt, None
            await stt.close()

    async def _pump(self, stream: Stream):
        resampler = av.AudioResampler(format="s16", layout="mono", rate=config.STT_SAMPLE_RATE)
        try:
            while True:
                frame = await stream.track.recv()
                arrival = time.time()
                frame.pts = None  # let the resampler ignore RTP timestamp gaps
                for out in resampler.resample(frame):
                    if self.stt:
                        await self.stt.send(out.to_ndarray().tobytes(), arrival)
        except (MediaStreamError, asyncio.CancelledError):
            pass
        except Exception:
            log.exception("audio pump for %s stopped", self.label)


class _ParticipantHandler(ParticipantEventHandler):
    def __init__(self, speaker: Speaker):
        super().__init__()
        self.speaker = speaker

    def on_stream_enabled(self, stream: Stream):
        if stream.kind == "audio":
            asyncio.create_task(self.speaker.attach(stream))

    def on_stream_disabled(self, stream: Stream):
        if stream.kind == "audio":
            asyncio.create_task(self.speaker.detach())


class _MeetingHandler(MeetingEventHandler):
    def __init__(self, bot: "CopilotBot"):
        super().__init__()
        self.bot = bot

    def on_meeting_joined(self, data):
        log.info("joined meeting %s", self.bot.meeting_id)
        self.bot.adopt_existing_participants()

    def on_meeting_left(self, data):
        log.info("left meeting")
        self.bot.left.set()

    def on_error(self, data):
        log.error("meeting error: %s", data)

    def on_participant_joined(self, participant: Participant):
        self.bot.add_participant(participant)

    def on_participant_left(self, participant: Participant):
        self.bot.remove_participant(participant)


class CopilotBot:
    def __init__(self, meeting_id: str, token: str):
        self.meeting_id = meeting_id
        self.token = token
        self.speakers: dict[str, Speaker] = {}
        self.conversation = Conversation()
        self.copilot = Copilot(self.conversation, self._publish_suggestion)
        self.left = asyncio.Event()
        self.meeting = None
        self._empty_timer: asyncio.Task | None = None

    # ---------- room membership ----------

    def add_participant(self, participant: Participant):
        if participant.id in self.speakers or participant.local:
            return
        meta = participant.meta_data if isinstance(participant.meta_data, dict) else {}
        if str(meta.get("role", "")).lower() == config.ROLE_COPILOT:
            return  # another copilot instance; never transcribe it
        speaker = Speaker(self, participant)
        self.speakers[participant.id] = speaker
        participant.add_event_listener(_ParticipantHandler(speaker))
        log.info("participant joined: %s (%s)", speaker.name, speaker.role)
        if speaker.role not in (config.ROLE_UNDERWRITER, config.ROLE_STUDENT, config.ROLE_COAPPLICANT):
            log.warning("%s has no underwriter/student/coapplicant role in metaData", speaker.name)
        if self._empty_timer:
            self._empty_timer.cancel()
            self._empty_timer = None

    def adopt_existing_participants(self):
        for p in list(self.meeting.participants.values()):
            self.add_participant(p)

    def remove_participant(self, participant: Participant):
        speaker = self.speakers.pop(participant.id, None)
        if speaker:
            log.info("participant left: %s", speaker.label)
            asyncio.create_task(speaker.detach())
        if not self.speakers and not self._empty_timer:
            self._empty_timer = asyncio.create_task(self._leave_if_still_empty())

    async def _leave_if_still_empty(self):
        await asyncio.sleep(config.EMPTY_ROOM_GRACE_S)
        if not self.speakers:
            log.info("room empty for %ss, leaving", config.EMPTY_ROOM_GRACE_S)
            self.meeting.leave()

    # ---------- transcript events ----------

    def on_segment(self, speaker: Speaker, text: str, start: float, end: float):
        turn = self.conversation.add_segment(speaker.id, speaker.role, speaker.name, text, start, end)
        log.info("[%s] %s", speaker.label, text)
        self._send_underwriter(config.TOPIC_TRANSCRIPT, "turn", turn.as_payload())
        self.copilot.on_someone_speaking()

    def on_utterance_end(self, speaker: Speaker):
        turn = self.conversation.complete_open_turn(speaker.id)
        if turn is None:
            return
        self._send_underwriter(config.TOPIC_TRANSCRIPT, "turn", turn.as_payload())
        if config.COPILOT_SUGGESTIONS and speaker.role != config.ROLE_UNDERWRITER:
            self.copilot.on_student_turn_complete()

    def on_speech(self):
        self.copilot.on_someone_speaking()

    # ---------- PubSub out (underwriter only) ----------

    def _underwriter_ids(self) -> list[str]:
        return [s.id for s in self.speakers.values() if s.role == config.ROLE_UNDERWRITER]

    def _send_underwriter(self, topic: str, message: str, payload: dict):
        targets = self._underwriter_ids()
        if not targets:
            return  # never fall back to broadcasting: the student must not see this
        asyncio.create_task(self.meeting.pubsub.publish(PubSubPublishConfig(
            topic=topic,
            message=message,
            options={"persist": False, "sendOnly": targets},
            payload=payload,
        )))

    async def _publish_suggestion(self, suggestion: dict):
        self._send_underwriter(config.TOPIC_SUGGESTION, suggestion["next"], suggestion)

    # ---------- run ----------

    async def run(self):
        self.meeting = VideoSDK.init_meeting(**MeetingConfig(
            meeting_id=self.meeting_id,
            name=config.BOT_NAME,
            mic_enabled=False,
            webcam_enabled=False,
            meta_data={"role": config.ROLE_COPILOT},
            token=self.token,
        ))
        self.meeting.add_event_listener(_MeetingHandler(self))
        if config.COPILOT_SUGGESTIONS:
            self.copilot.start()

        await self.meeting.async_join()
        try:
            await self.left.wait()
        finally:
            self.copilot.stop()
            for s in list(self.speakers.values()):
                await s.detach()

    def leave(self):
        if self.meeting:
            self.meeting.leave()
        # don't hang if the room never confirms the leave
        asyncio.get_running_loop().call_later(5, self.left.set)


async def main():
    parser = argparse.ArgumentParser(description="Underwriter copilot bot")
    parser.add_argument("--meeting-id", required=True)
    args = parser.parse_args()

    missing = [k for k in ("VIDEOSDK_API_KEY", "VIDEOSDK_SECRET_KEY", "SARVAM_API_KEY", "GEMINI_API_KEY")
               if not getattr(config, k)]
    if missing:
        raise SystemExit(f"Missing in .env: {', '.join(missing)}")

    bot = CopilotBot(args.meeting_id, create_token())
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, bot.leave)

    runner = asyncio.create_task(bot.run())
    await bot.left.wait()
    with contextlib.suppress(asyncio.TimeoutError):
        await asyncio.wait_for(runner, timeout=5)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    logging.getLogger("videosdk").setLevel(logging.WARNING)
    asyncio.run(main())
