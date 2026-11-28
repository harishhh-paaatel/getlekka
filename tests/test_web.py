"""
Tests for app/web.py: the web page and its API. The demo reader stands in for the
AI, speech-to-text is faked, and nothing goes to the internet.
Run with:   pytest -v
"""
import os
import threading
import time

os.environ["SIMULATE"] = "true"

import pytest
from fastapi.testclient import TestClient

from app import db, ledger, main, pipeline, replies, speech, web

ME = "a" * 32
OTHER = "b" * 32
WAV = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 24


@pytest.fixture(autouse=True)
def demo_setup(tmp_path, monkeypatch):
    """A fresh database, and no key: the situation of someone trying the app for the first time."""
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("AUDIO_DIR", str(tmp_path / "audio"))
    monkeypatch.setenv("EXTRACTION_ENGINE", "auto")
    monkeypatch.setenv("SPEECH_ENGINE", "hosted")
    monkeypatch.setenv("SPEECH_LANGUAGE", "kn")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    db.init_db()


@pytest.fixture
def client():
    with TestClient(main.app) as test_client:
        yield test_client


def say(client, text, session=ME):
    response = client.post("/api/message", json={"session_id": session, "text": text})
    assert response.status_code == 200, response.text
    return response.json()


def tap(client, button, session=ME):
    return client.post("/api/button", json={"session_id": session, "button_id": button["id"]}).json()


def book(client, session=ME):
    return client.get("/api/book", params={"session_id": session}).json()


def record(client, data=WAV, session=ME):
    return client.post("/api/voice", params={"session_id": session}, content=data,
                       headers={"Content-Type": "audio/wav"})


# ---------- the page ----------

def test_the_front_page_is_the_app(client):
    response = client.get("/")
    assert response.status_code == 200 and "GetLekka" in response.text
    assert response.headers["content-type"].startswith("text/html")


@pytest.mark.parametrize("name", ["app.js", "style.css"])
def test_the_page_files_are_served(client, name):
    assert client.get(f"/static/{name}").status_code == 200


def test_the_page_never_inserts_text_as_html():
    script = (web.STATIC_DIR / "app.js").read_text(encoding="utf-8")
    assert "innerHTML" not in script


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


# ---------- setup ----------

def test_without_a_key_it_is_demo_mode_and_voice_says_why(client):
    status = client.get("/api/status").json()
    assert status["reader"] == "demo" and status["typing_ready"] is True
    assert status["voice_ready"] is False
    assert status["voice_notice"] == "GEMINI_API_KEY is not set. Voice needs a key. Typing works in demo mode."
    assert status["samples"] == list(web.SAMPLES)


def test_with_a_key_it_is_ai_mode(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    status = client.get("/api/status").json()
    assert status["reader"] == "hosted" and status["typing_ready"] and status["voice_ready"]


def test_hosted_without_a_key_says_key_not_set(client, monkeypatch):
    monkeypatch.setenv("EXTRACTION_ENGINE", "hosted")
    result = say(client, "ಸುರೇಶ್ ಗೆ 650 ಸಾಲ")
    assert result["replies"] == [] and result["notice"].startswith("GEMINI_API_KEY is not set.")


# ---------- chatting ----------

def test_a_credit_is_saved_and_shown_with_english(client):
    (reply,) = say(client, "ಸುರೇಶ್ ಗೆ 650 ಸಾಲ")["replies"]
    assert reply["text"].startswith(replies.SAVED_HEADER)
    assert "ಸುರೇಶ್: ₹650 credit" in reply["english"]
    assert reply["buttons"][0]["english"] == "Undo"
    shown = book(client)
    assert shown["dues"] == [{"name": "ಸುರೇಶ್", "amount": 650}] and shown["total"] == 650
    assert shown["entries"][0]["status"] == "active"


def test_undo_keeps_the_entry_but_marks_it_undone(client):
    (reply,) = say(client, "ಸುರೇಶ್ ಗೆ 650 ಸಾಲ")["replies"]
    tap(client, reply["buttons"][0])
    shown = book(client)
    assert shown["dues"] == [] and [e["status"] for e in shown["entries"]] == ["undone"]


def test_which_suresh_is_asked_and_answered(client):
    say(client, "Suresh milk 450 credit, Suresh tailor 300 credit")   # one note: no question yet
    (question,) = say(client, "Suresh 100 credit")["replies"]
    assert [b["title"] for b in question["buttons"]][-1] == replies.NEW_CUSTOMER_BUTTON
    tap(client, question["buttons"][0])
    assert {d["name"]: d["amount"] for d in book(client)["dues"]} == {"Suresh milk": 450, "Suresh tailor": 400}


def test_every_reply_has_an_english_hint(client):
    for sample in web.SAMPLES:
        for reply in say(client, sample["text"])["replies"]:
            assert reply["english"], reply["text"]


def test_visitors_have_separate_books(client):
    say(client, "ಸುರೇಶ್ ಗೆ 650 ಸಾಲ")
    assert book(client, OTHER) == {"dues": [], "total": 0, "entries": []}


def test_one_visitor_cannot_undo_anothers_note(client):
    (reply,) = say(client, "ಸುರೇಶ್ ಗೆ 650 ಸಾಲ")["replies"]
    tap(client, reply["buttons"][0], OTHER)
    assert book(client)["total"] == 650


def test_a_crash_still_gets_an_answer(client, monkeypatch):
    def explode(shop_id, text):
        raise RuntimeError("bug!")
    monkeypatch.setattr(pipeline, "handle_text", explode)
    assert say(client, "x")["replies"][0]["text"] == replies.TECH_PROBLEM


@pytest.mark.parametrize("session", ["", "short", "A" * 32, "../" + "a" * 29, "a" * 33])
def test_only_our_session_ids_are_accepted(client, session):
    assert client.post("/api/message", json={"session_id": session, "text": "x"}).status_code == 422
    assert client.get("/api/book", params={"session_id": session}).status_code == 422
    assert record(client, session=session).status_code == 422


@pytest.mark.parametrize("text", ["", "x" * 5001])
def test_empty_and_huge_messages_are_refused(client, text):
    assert client.post("/api/message", json={"session_id": ME, "text": text}).status_code == 422


# ---------- voice ----------

@pytest.fixture
def voice_ready(monkeypatch):
    """Pretend speech-to-text is set up, and heard one sentence."""
    monkeypatch.setattr(speech, "not_ready_reason", lambda: None)
    monkeypatch.setattr(speech, "transcribe", lambda path, language=None, engine=None: speech.Transcript(
        text="ಸುರೇಶ್ ಗೆ 650 ಸಾಲ", engine="fake-stt", language="kn", elapsed_seconds=0.1))


def test_voice_without_a_key_saves_nothing(client, tmp_path):
    response = record(client)
    assert response.json()["notice"].startswith("GEMINI_API_KEY is not set.")
    assert not (tmp_path / "audio").exists()


def test_a_recording_is_kept_heard_and_saved(client, voice_ready, tmp_path):
    result = record(client).json()
    assert result["transcript"] == "ಸುರೇಶ್ ಗೆ 650 ಸಾಲ"
    assert result["replies"][0]["text"].startswith(replies.SAVED_HEADER)
    assert book(client)["total"] == 650
    (saved,) = (tmp_path / "audio").iterdir()
    assert saved.suffix == ".wav" and saved.read_bytes() == WAV


def test_only_wav_recordings_are_accepted(client, voice_ready):
    assert record(client, b"not a wav file").status_code == 415


def test_a_too_long_recording_is_refused(client, voice_ready, monkeypatch):
    monkeypatch.setattr(web, "MAX_WAV_BYTES", 10)
    assert record(client).status_code == 413


# ---------- one thing at a time per shop ----------

def test_messages_for_one_shop_are_handled_one_at_a_time(monkeypatch):
    running, most = [], []

    def slow(*args, **kwargs):
        running.append(1)
        most.append(len(running))
        time.sleep(0.05)
        running.pop()
        return []

    monkeypatch.setattr(pipeline, "_handle_utterance", slow)
    shop = ledger.get_or_create_shop("919876543210")
    threads = [threading.Thread(target=pipeline.handle_text, args=(shop, "x")) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert max(most) == 1 and len(most) == 4
