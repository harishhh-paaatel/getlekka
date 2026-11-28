"""
web.py - the web page: try GetLekka in a browser, no WhatsApp needed.

It is a second door next to the WhatsApp webhook (main.py) and calls the same
pipeline.py, so what you see on the page is what a shop owner would get.

Each browser makes up a random session id and keeps it. That id is its shop
("web:<id>"), so visitors never see each other's books.

    GET  /             the page (files in web_static/)
    GET  /health       is the server up?
    GET  /api/status   which reader is active, is voice available, sample sentences
    POST /api/message  a typed message            -> replies
    POST /api/button   a tapped reply button      -> replies
    POST /api/voice    a recording (WAV bytes)    -> what was heard + replies
    GET  /api/book     who owes what, and recent entries
"""
from __future__ import annotations

import traceback
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app import audio_store, extraction, ledger, pipeline, replies, speech

STATIC_DIR = Path(__file__).parent / "web_static"
SESSION_PATTERN = r"^[0-9a-f]{32}$"
MAX_AUDIO_SECONDS = 60
# The page sends 16 kHz, 16-bit, one-channel WAV: 32,000 bytes a second plus a header.
MAX_WAV_BYTES = 32_000 * MAX_AUDIO_SECONDS + 1024
RECENT_ENTRIES = 20

# Sentences offered as one-tap examples, meant to be tried from top to bottom.
SAMPLES = (
    {"text": "ಸುರೇಶ್ ಗೆ 650 ಸಾಲ, ಶುಕ್ರವಾರ ಕೊಡ್ತಾರೆ", "meaning": "Suresh took ₹650 on credit, will pay Friday"},
    {"text": "ರಮೇಶ್ ಗೆ 400 ಸಾಲ, ಸುರೇಶ್ 200 ಕೊಟ್ರು", "meaning": "Two entries: credit to Ramesh, Suresh paid ₹200"},
    {"text": "ಸುರೇಶ 100 ಸಾಲ", "meaning": "A slightly different spelling: it asks which Suresh"},
    {"text": "ಮಹೇಶ್ 500", "meaning": "No credit or payment word: it asks"},
    {"text": "ಗೀತಾ ಗೆ 150000 ಸಾಲ", "meaning": "A very large amount: it asks you to confirm"},
    {"text": "ಸುರೇಶ್ ಎಷ್ಟು ಬಾಕಿ ಇದೆ", "meaning": "How much does Suresh owe?"},
    {"text": "ಯಾರ್ಯಾರು ಎಷ್ಟೆಷ್ಟು ಬಾಕಿ ಕೊಡಬೇಕು", "meaning": "Who owes me, and how much?"},
    {"text": "ಕೊನೇದು ತೆಗೆದುಬಿಡು", "meaning": "Undo the last one"},
)

router = APIRouter()


class TextMessage(BaseModel):
    session_id: str = Field(pattern=SESSION_PATTERN)
    text: str = Field(min_length=1, max_length=extraction.MAX_TRANSCRIPT_CHARS)


class ButtonPress(BaseModel):
    session_id: str = Field(pattern=SESSION_PATTERN)
    button_id: str = Field(min_length=1, max_length=64)


def _shop(session_id: str) -> int:
    return ledger.get_or_create_shop(f"web:{session_id}")


def _reply_json(reply: replies.Reply) -> dict:
    return {
        "text": reply.text,
        "english": replies.english_for(reply),
        "buttons": [{"id": b.id, "title": b.title, "english": b.english} for b in reply.buttons],
    }


def _answer(work) -> dict:
    """Run the pipeline. Whatever happens, the visitor gets a reply."""
    try:
        out = work()
    except Exception:  # noqa: BLE001 - last safety net, as in main.py
        traceback.print_exc()
        out = [replies.Reply(replies.TECH_PROBLEM)]
    return {"replies": [_reply_json(reply) for reply in out]}


def _notice(text: str) -> dict:
    return {"replies": [], "notice": text}


def _typing_notice() -> str | None:
    reason = extraction.not_ready_reason()
    if reason is None:
        return None
    return f"{reason} Add it to the .env file, or set EXTRACTION_ENGINE=auto to use demo mode."


def _voice_notice() -> str | None:
    reason = speech.not_ready_reason()
    if reason is None:
        return _typing_notice()
    advice = "Voice needs a key." if "GEMINI_API_KEY" in reason else "Voice is unavailable."
    demo = " Typing works in demo mode." if extraction.engine_name() == "demo" else ""
    return f"{reason} {advice}{demo}"


# ---------- the page ----------

@router.get("/", include_in_schema=False)
def page():
    return FileResponse(STATIC_DIR / "index.html")


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/api/status")
def status():
    typing, voice = _typing_notice(), _voice_notice()
    return {
        "reader": extraction.engine_name(),
        "typing_ready": typing is None,
        "typing_notice": typing,
        "voice_ready": voice is None,
        "voice_notice": voice,
        "samples": list(SAMPLES),
    }


# ---------- what the visitor does ----------

@router.post("/api/message")
def message(body: TextMessage):
    if notice := _typing_notice():
        return _notice(notice)
    shop_id = _shop(body.session_id)
    return _answer(lambda: pipeline.handle_text(shop_id, body.text))


@router.post("/api/button")
def button(body: ButtonPress):
    shop_id = _shop(body.session_id)
    return _answer(lambda: pipeline.handle_button(shop_id, body.button_id))


@router.post("/api/voice")
async def voice(request: Request, session_id: str = Query(pattern=SESSION_PATTERN)):
    if notice := _voice_notice():
        return _notice(notice)

    data = bytearray()
    async for chunk in request.stream():      # stop reading as soon as it is too big
        data.extend(chunk)
        if len(data) > MAX_WAV_BYTES:
            raise HTTPException(413, f"A voice note can be at most {MAX_AUDIO_SECONDS} seconds")
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise HTTPException(415, "Send the recording as a WAV file")
    # Speech and AI calls are slow: keep them off the server's main loop.
    return await run_in_threadpool(_handle_recording, session_id, bytes(data))


def _handle_recording(session_id: str, data: bytes) -> dict:
    shop_id = _shop(session_id)
    before = ledger.newest_batch(shop_id)

    def work():
        path = audio_store.save_audio(f"web_{uuid.uuid4().hex}", data, "audio/wav")
        return pipeline.handle_voice(shop_id, path)

    result = _answer(work)
    after = ledger.newest_batch(shop_id)
    if after and after != before and after["transcript"]:
        result["transcript"] = after["transcript"]
    return result


@router.get("/api/book")
def book(session_id: str = Query(pattern=SESSION_PATTERN)):
    shop_id = _shop(session_id)
    dues = ledger.get_all_dues(shop_id)
    return {
        "dues": [{"name": name, "amount": amount} for name, amount in dues],
        "total": sum(amount for _, amount in dues),
        "entries": ledger.list_recent_entries(shop_id, RECENT_ENTRIES),
    }
