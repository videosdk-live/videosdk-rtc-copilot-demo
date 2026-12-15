"""The conversation as an ordered list of speaker turns.

Segments arrive from two STT streams with different delays, so arrival
order is not speaking order. Every segment carries its wall-clock start
time, and turns are kept sorted by that. Consecutive segments from the same
speaker are merged into one turn unless the other person spoke in between.
"""

import bisect
import itertools
from dataclasses import dataclass, field
from typing import Optional

import config


@dataclass
class Turn:
    id: int
    participant_id: str
    role: str
    name: str
    text: str
    start: float
    end: float
    complete: bool = False

    def as_payload(self) -> dict:
        return {
            "id": self.id,
            "role": self.role,
            "name": self.name,
            "text": self.text,
            "start": round(self.start, 3),
            "complete": self.complete,
        }


@dataclass
class Conversation:
    turns: list[Turn] = field(default_factory=list)
    version: int = 0
    _ids: itertools.count = field(default_factory=lambda: itertools.count(1))

    def add_segment(self, participant_id: str, role: str, name: str,
                    text: str, start: float, end: float) -> Turn:
        last = self._last_turn_of(participant_id)
        if last is not None and self._can_merge(last, start):
            last.text = f"{last.text} {text}".strip()
            last.end = max(last.end, end)
            last.complete = False
            turn = last
        else:
            turn = Turn(next(self._ids), participant_id, role, name, text, start, end)
            idx = bisect.bisect_right([t.start for t in self.turns], start)
            self.turns.insert(idx, turn)
        self.version += 1
        return turn

    def complete_open_turn(self, participant_id: str) -> Optional[Turn]:
        last = self._last_turn_of(participant_id)
        if last is None or last.complete:
            return None
        last.complete = True
        self.version += 1
        return last

    def recent(self, n: int) -> list[Turn]:
        return self.turns[-n:]

    # ---------- helpers ----------

    def _last_turn_of(self, participant_id: str) -> Optional[Turn]:
        for t in reversed(self.turns):
            if t.participant_id == participant_id:
                return t
        return None

    def _can_merge(self, turn: Turn, seg_start: float) -> bool:
        if seg_start - turn.end > config.TURN_MERGE_GAP_S:
            return False
        # don't merge across someone else's turn
        return not any(
            t is not turn and t.participant_id != turn.participant_id
            and turn.start < t.start < seg_start
            for t in self.turns[-6:]
        )
