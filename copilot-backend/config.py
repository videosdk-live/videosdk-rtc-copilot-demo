"""All tunables in one place, read from the environment (.env)."""

import os

from dotenv import load_dotenv

load_dotenv()


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


# --- VideoSDK secrets ---
VIDEOSDK_API_KEY = os.getenv("VIDEOSDK_API_KEY", "")
VIDEOSDK_SECRET_KEY = os.getenv("VIDEOSDK_SECRET_KEY", "")
BOT_NAME = os.getenv("BOT_NAME", "Acme Copilot")

# --- Speech-to-text: Sarvam AI realtime streaming, Hinglish (code-mixed Hindi/English) ---
SARVAM_API_KEY = os.getenv("SARVAM_API_KEY", "")
STT_MODEL = os.getenv("STT_MODEL", "saaras:v4")
STT_LANGUAGE = os.getenv("STT_LANGUAGE", "hi-IN")        # or "auto" to detect per utterance
STT_MODE = os.getenv("STT_MODE", "translit")             # translit = Hinglish in Latin script; or codemix / transcribe
STT_STREAM_TYPE = os.getenv("STT_STREAM_TYPE", "balanced")  # fast | balanced
STT_SILENCE_MS = int(os.getenv("STT_SILENCE_MS", "600"))   # quiet time that ends an utterance
STT_SAMPLE_RATE = 16000

# --- LLM: Google Gemini 3.5 Flash-Lite, kept deliberately small ---
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
# If the main model hasn't produced the next question after GEMINI_HEDGE_AFTER_S
# (or fails), the same request goes to this model too; the first answer wins.
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite")
GEMINI_HEDGE_AFTER_S = float(os.getenv("GEMINI_HEDGE_AFTER_S", "1.2"))
GEMINI_THINKING_LEVEL = os.getenv("GEMINI_THINKING_LEVEL", "minimal")   # minimal | low | medium | high
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "600"))            # includes thinking tokens on Gemini 3
LLM_CONTEXT_TURNS = int(os.getenv("LLM_CONTEXT_TURNS", "12"))       # recent turns sent verbatim
LLM_MAX_TURN_CHARS = int(os.getenv("LLM_MAX_TURN_CHARS", "400"))    # long monologues are clipped

# --- When the copilot speaks up ---
COPILOT_SUGGESTIONS = _bool("COPILOT_SUGGESTIONS", True)   # false = live captions only
SUGGEST_DEBOUNCE_S = float(os.getenv("SUGGEST_DEBOUNCE_S", "0"))  # extra wait after the STT end-of-speech (already 600 ms)
SUGGEST_MIN_INTERVAL_S = float(os.getenv("SUGGEST_MIN_INTERVAL_S", "3"))

# --- Conversation assembly ---
TURN_MERGE_GAP_S = float(os.getenv("TURN_MERGE_GAP_S", "1.5"))

# --- PubSub topics (must match the React app) ---
TOPIC_TRANSCRIPT = "COPILOT_TRANSCRIPT"
TOPIC_SUGGESTION = "COPILOT_SUGGESTION"

# --- Roles, carried in each participant's metaData.role ---
ROLE_UNDERWRITER = "underwriter"
ROLE_STUDENT = "student"
ROLE_COAPPLICANT = "coapplicant"   # optional third person, e.g. a parent
ROLE_COPILOT = "copilot"

# --- Bot lifetime ---
EMPTY_ROOM_GRACE_S = float(os.getenv("EMPTY_ROOM_GRACE_S", "30"))

# --- HTTP server ---
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",") if o.strip()]
