"""Decides when to ask Gemini for a suggestion, asks it, and hands the result on.

Token budget is kept small on purpose:
- only the last LLM_CONTEXT_TURNS turns go in verbatim, each clipped;
- older context survives as a short list of topic keys already covered;
- output is one compact JSON object, enforced by a response schema and capped
  at LLM_MAX_TOKENS (on Gemini 3 that cap includes thinking tokens, so thinking
  stays at "minimal");
- a call happens only after the student finishes a turn, the line has been
  quiet for SUGGEST_DEBOUNCE_S, at most once per SUGGEST_MIN_INTERVAL_S,
  and only if the conversation changed since the last call.

Sampling parameters (temperature, top_p, top_k) are not sent: Gemini 3
ignores them and newer models reject them.
"""

import asyncio
import json
import re
import logging
import time
from typing import Awaitable, Callable

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

import config
from conversation import Conversation

log = logging.getLogger("copilot.llm")

TOPIC_KEYS = (
    "course", "university", "admission", "cost", "funding_gap", "co_applicant",
    "co_applicant_income", "existing_loans", "collateral", "academics",
    "career_plan", "documents",
)

SYSTEM_PROMPT = f"""You are a silent live copilot for an education-loan underwriter on a video call with a student applicant (sometimes also the co-applicant, e.g. a parent). Only the underwriter sees you.
Each time the applicant finishes speaking you get: what is known so far, topics still open, your own recent suggestions, and the latest transcript (U = underwriter, S = student, C = co-applicant). Speech is Hinglish (Hindi/English mixed); the transcript can contain speech-recognition errors.

Your job is to help the underwriter run a complete, natural interview:
- Read the latest answer. Note what it tells you and anything vague, inconsistent or risky.
- Pick the single best next thing to say. Usually: a follow-up if the answer was vague, incomplete or inconsistent; otherwise the next open topic in a natural order (course & university, admission, total cost & funding gap, co-applicant & income, existing loans/EMIs, collateral, academics & test scores, career plan & repayment, documents).
- Offer up to 2 alternatives that take a different direction (e.g. a deeper probe vs. moving to another topic).
- Never suggest a question that was already answered or that is in your recent suggestions; rephrase or move on instead.
- Watch affordability: compare the loan needed (cost minus own funds) with the co-applicant's income, existing EMIs and collateral, and flag a mismatch.
- If an answer looks garbled (likely a recognition error), suggest at most one short clarification; if it is still unclear, move on and add a flag to verify it later.

Reply with ONLY one compact JSON object:
{{"next":"<what the underwriter should say next, max 25 words, English or Hinglish in Latin script>",
"alternatives":["<0-2 other options, max 20 words each>"],
"insight":"<what the latest answer tells the underwriter, max 18 words>",
"flags":["<0-3 short risk flags or inconsistencies>"],
"facts":[{{"topic":"<topic key>","value":"<fact stated in the call, max 8 words>"}}],
"covered":["<topic keys answered so far>"]}}

"facts" lists only facts that are new or changed in the latest transcript. Topic keys: {", ".join(TOPIC_KEYS)}.
Never invent facts; stay neutral and respectful."""

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "next": {"type": "string"},
        "alternatives": {"type": "array", "items": {"type": "string"}, "maxItems": 2},
        "insight": {"type": "string"},
        "flags": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
        "facts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string", "enum": list(TOPIC_KEYS)},
                    "value": {"type": "string"},
                },
                "required": ["topic", "value"],
            },
        },
        "covered": {"type": "array", "items": {"type": "string", "enum": list(TOPIC_KEYS)}},
    },
    "required": ["next", "alternatives", "insight", "flags", "facts", "covered"],
}

ROLE_TAG = {config.ROLE_UNDERWRITER: "U", config.ROLE_STUDENT: "S", config.ROLE_COAPPLICANT: "C"}


class Copilot:
    def __init__(self, conversation: Conversation,
                 publish: Callable[[dict], Awaitable[None]]):
        self.conversation = conversation
        self.publish = publish
        self.client = genai.Client(api_key=config.GEMINI_API_KEY)
        self.generation_config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            max_output_tokens=config.LLM_MAX_TOKENS,
            response_mime_type="application/json",
            response_json_schema=RESPONSE_SCHEMA,
            thinking_config=types.ThinkingConfig(thinking_level=config.GEMINI_THINKING_LEVEL),
        )

        self.covered: set[str] = set()
        self.facts: dict[str, str] = {}          # topic -> what was said, built up over the call
        self.recent_suggestions: list[str] = []  # so the model doesn't repeat itself
        self._count = 0
        self._pending = False
        self._requested_at = 0.0
        self._last_run = 0.0
        self._quiet_after = 0.0
        self._last_version = -1
        self._wake = asyncio.Event()
        self._task = None

    def start(self):
        self._task = asyncio.create_task(self._loop(), name="copilot")

    def stop(self):
        if self._task:
            self._task.cancel()

    # ---------- signals from the conversation ----------

    def on_student_turn_complete(self):
        self._pending = True
        self._requested_at = time.monotonic()
        self._wake.set()

    def on_someone_speaking(self):
        # wait until the line has been quiet for a moment
        self._quiet_after = time.monotonic() + config.SUGGEST_DEBOUNCE_S

    # ---------- scheduling ----------

    async def _loop(self):
        while True:
            await self._wake.wait()
            self._wake.clear()
            while self._pending:
                due = max(self._requested_at + config.SUGGEST_DEBOUNCE_S,
                          self._last_run + config.SUGGEST_MIN_INTERVAL_S,
                          self._quiet_after)
                wait = due - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)
                    continue  # re-check: more speech may have arrived
                self._pending = False
                if self.conversation.version == self._last_version:
                    break
                self._last_run = time.monotonic()
                self._last_version = self.conversation.version
                try:
                    await self._suggest()
                except Exception:
                    log.exception("suggestion failed")

    # ---------- the LLM call ----------

    def _build_prompt(self) -> str:
        lines = []
        for t in self.conversation.recent(config.LLM_CONTEXT_TURNS):
            text = t.text if len(t.text) <= config.LLM_MAX_TURN_CHARS \
                else t.text[: config.LLM_MAX_TURN_CHARS] + "…"
            lines.append(f"{ROLE_TAG.get(t.role, '?')}: {text}")
        known = "\n".join(f"- {k}: {self.facts[k]}" for k in TOPIC_KEYS if k in self.facts) or "- nothing yet"
        still_open = ", ".join(k for k in TOPIC_KEYS if k not in self.covered) or "none"
        suggested = "\n".join(f"- {q}" for q in self.recent_suggestions[-4:]) or "- none yet"
        return (f"Known so far:\n{known}\n\nStill open: {still_open}\n\n"
                f"Your recent suggestions:\n{suggested}\n\n"
                "Transcript (oldest first):\n" + "\n".join(lines))

    async def _stream(self, prompt: str, model: str, on_next):
        """Stream Gemini's JSON reply. Calls on_next(text) as soon as the "next"
        field is complete, before the rest is written. Returns (text, usage, sent)."""
        stream = await self.client.aio.models.generate_content_stream(
            model=model, contents=prompt, config=self.generation_config)
        text, usage, sent = "", None, False
        async for chunk in stream:
            text += chunk.text or ""
            usage = chunk.usage_metadata or usage
            if not sent:
                early = _early_next(text)
                if early:
                    sent = True
                    await on_next(early)
        return text, usage, sent

    async def _race(self, prompt: str, on_next):
        """Ask the main model; if it hasn't produced the next question within
        GEMINI_HEDGE_AFTER_S (or fails), ask the fallback model as well. The
        first model to produce the question wins and the other is cancelled."""
        winner: dict = {"model": None}
        tasks: set[asyncio.Task] = set()
        claimed = asyncio.Event()

        async def run(model: str):
            async def claim(next_q: str):
                if winner["model"] not in (None, model):
                    raise _Lost()
                winner["model"] = model
                claimed.set()
                for t in tasks:
                    if t is not asyncio.current_task():
                        t.cancel()
                await on_next(next_q)
            return model, await self._stream(prompt, model, claim)

        primary = asyncio.create_task(run(config.GEMINI_MODEL))
        tasks.add(primary)
        claim_wait = asyncio.create_task(claimed.wait())
        try:
            await asyncio.wait({primary, claim_wait}, timeout=config.GEMINI_HEDGE_AFTER_S,
                               return_when=asyncio.FIRST_COMPLETED)
            primary_ok = primary.done() and not primary.cancelled() and primary.exception() is None
            fallback = config.GEMINI_FALLBACK_MODEL
            if not claimed.is_set() and not primary_ok and fallback and fallback != config.GEMINI_MODEL:
                why = "failed" if primary.done() else f"slow (>{config.GEMINI_HEDGE_AFTER_S}s)"
                log.info("%s %s; also asking %s", config.GEMINI_MODEL, why, fallback)
                tasks.add(asyncio.create_task(run(fallback)))

            errors, pending = [], set(tasks)
            while pending:
                done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                for t in done:
                    if t.cancelled():
                        continue
                    if t.exception() is None:
                        model, result = t.result()
                        if winner["model"] in (None, model):
                            return model, result
                    elif not isinstance(t.exception(), _Lost):
                        errors.append(t.exception())
            raise errors[0] if errors else RuntimeError("no model answered")
        finally:
            claim_wait.cancel()
            for t in tasks:
                t.cancel()

    async def _suggest(self):
        if not self.conversation.recent(1):
            return
        prompt = self._build_prompt()
        sid = self._count + 1
        first_at = None

        def payload(**extra) -> dict:
            return {
                "type": "suggestion",
                "id": sid,
                "facts": [{"topic": k, "value": self.facts[k]} for k in TOPIC_KEYS if k in self.facts],
                "open": [k for k in TOPIC_KEYS if k not in self.covered],
                "ts": time.time(),
                **extra,
            }

        async def on_next(next_q: str):
            # show the question right away; the rest of the card follows
            nonlocal first_at
            first_at = time.monotonic()
            self._count = sid
            await self.publish(payload(next=next_q, partial=True))

        try:
            model, (text, usage, early_sent) = await self._race(prompt, on_next)
        except genai_errors.ClientError as e:
            if e.code == 429:
                log.warning("Gemini rate limited; skipping this suggestion")
            else:
                log.error("Gemini request error %s: %s", e.code, e.message)
            return
        except genai_errors.ServerError as e:
            log.error("Gemini server error %s: %s", e.code, e.message)
            return

        data = _parse_json(text)
        if not data or not data.get("next"):
            log.warning("unusable LLM output: %r", text[:200])
            return

        self.covered.update(k for k in data.get("covered", []) if k in TOPIC_KEYS)
        for fact in data.get("facts") or []:
            if isinstance(fact, dict) and fact.get("topic") in TOPIC_KEYS and str(fact.get("value", "")).strip():
                self.facts[fact["topic"]] = str(fact["value"]).strip()[:80]
                self.covered.add(fact["topic"])
        self.recent_suggestions.append(str(data["next"]).strip())
        self._count = sid
        done = time.monotonic()
        log.info("suggestion #%d [%s]: question shown %.2fs, full card %.2fs after the student's turn ended "
                 "(in=%s out=%s thinking=%s tokens): %s",
                 sid, model, (first_at or done) - self._requested_at, done - self._requested_at,
                 getattr(usage, "prompt_token_count", None), getattr(usage, "candidates_token_count", None),
                 getattr(usage, "thoughts_token_count", None), data["next"])

        await self.publish(payload(
            next=str(data["next"]).strip(),
            alternatives=_clean_list(data.get("alternatives"), 2),
            insight=str(data.get("insight", "")).strip(),
            flags=_clean_list(data.get("flags"), 3),
        ))


class _Lost(Exception):
    """This model was beaten by the other one; stop it."""


_NEXT_FIELD = re.compile(r'"next"\s*:\s*"((?:[^"\\]|\\.)*)"')


def _early_next(partial_json: str):
    """The finished "next" value from a JSON reply that is still streaming, or None."""
    m = _NEXT_FIELD.search(partial_json)
    if not m:
        return None
    try:
        return json.loads(f'"{m.group(1)}"').strip() or None
    except ValueError:
        return None


def _clean_list(items, limit: int) -> list[str]:
    if not isinstance(items, list):
        return []
    return [str(x).strip() for x in items if str(x).strip()][:limit]


def _parse_json(text: str):
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None
