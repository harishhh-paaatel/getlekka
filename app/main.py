"""
main.py - the web server that Meta talks to.

GetLekka: a shop owner's credit book on WhatsApp. This file is only the DOOR:
it receives what Meta sends, hands it to pipeline.py (the brain), and sends back
the replies. It contains no business rules. It also serves the web page
(web.py), a second door to the same brain.

Two WhatsApp doors (endpoints), both at /webhook:
  GET  /webhook  -> Meta checks "is this URL really yours?" (one-time setup)
  POST /webhook  -> Meta delivers every new WhatsApp message here

Run it with:  uvicorn app.main:app --reload --port 8000
"""
import json
import sys
import traceback
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, Query, Request
from fastapi.responses import PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from app import audio_store, config, db, ledger, pipeline, replies, web, whatsapp

# We print Kannada. A Windows console or a redirected log may use an encoding
# that cannot hold it, and a failed print must never stop a message.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()  # make sure the database table exists when the server starts
    yield


app = FastAPI(title="GetLekka", lifespan=lifespan)
app.include_router(web.router)
app.mount("/static", StaticFiles(directory=web.STATIC_DIR), name="static")


# ---------- Door 1: Meta's one-time verification ----------
@app.get("/webhook")
def verify_webhook(
    mode: str | None = Query(None, alias="hub.mode"),
    token: str | None = Query(None, alias="hub.verify_token"),
    challenge: str | None = Query(None, alias="hub.challenge"),
):
    """
    Meta sends: ?hub.mode=subscribe&hub.verify_token=YOUR_WORD&hub.challenge=12345
    If the word matches our VERIFY_TOKEN, we send back the challenge number.
    That proves to Meta that this server belongs to us.
    """
    if mode == "subscribe" and config.VERIFY_TOKEN and token == config.VERIFY_TOKEN:
        print("[webhook] verified by Meta")
        return PlainTextResponse(challenge)
    return Response(status_code=403)  # wrong word -> refuse


# ---------- Door 2: every incoming message ----------
@app.post("/webhook")
async def receive_webhook(request: Request, background: BackgroundTasks):
    """
    Meta's JSON is deeply nested: entry -> changes -> value -> messages.
    We pull out each message and handle it in the BACKGROUND,
    so we can answer Meta with "200 OK" immediately.
    (If we are slow, Meta thinks we failed and sends the message again.)

    Who may call this: in real mode only Meta (the signature is checked); in
    practice mode nobody, unless ALLOW_SIM_WEBHOOK=true.
    """
    body = await request.body()
    if config.SIMULATE:
        allowed = config.ALLOW_SIM_WEBHOOK
    else:
        allowed = whatsapp.signature_is_valid(body, request.headers.get("x-hub-signature-256"))
    if not allowed:
        return Response(status_code=403)
    try:
        data = json.loads(body)
    except ValueError:
        return Response(status_code=400)

    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            # Note: Meta also sends "statuses" (delivered / read ticks).
            # Those have no "messages" key, so this loop simply skips them.
            for message in value.get("messages", []):
                background.add_task(handle_message, message)

    return {"status": "ok"}


def handle_message(message: dict) -> None:
    """
    One message from the owner: a text, a voice note, or a button tap.
    Skip duplicates, work out the replies (pipeline.py), send them.
    """
    wa_msg_id = message["id"]
    phone = message["from"]
    msg_type = message.get("type")
    body = message.get("text", {}).get("body") if msg_type == "text" else None

    print(f"[in] {phone} ({msg_type}): {body}")

    # Skip duplicates (Meta retries)
    if not db.save_incoming(wa_msg_id, phone, msg_type, body):
        print(f"[skip] duplicate message {wa_msg_id}")
        return

    shop_id = ledger.get_or_create_shop(phone)   # the owner's phone number IS the shop
    message_id = db.get_message_id(wa_msg_id)

    try:
        out = _work_out_replies(shop_id, message, msg_type, body, wa_msg_id, message_id)
    except Exception:  # noqa: BLE001 - last safety net: the owner must always get an answer
        # (This runs in the background; an uncaught error would be invisible and silent.)
        traceback.print_exc()
        out = [replies.Reply(replies.TECH_PROBLEM)]

    for reply in out:
        _deliver(phone, reply)


def _work_out_replies(shop_id, message, msg_type, body, wa_msg_id, message_id) -> list[replies.Reply]:
    """Pick the right pipeline function for this kind of message."""
    if msg_type == "text":
        return pipeline.handle_text(shop_id, body or "", message_id=message_id)

    if msg_type == "audio":
        try:
            data, mime_type = whatsapp.download_media(message.get("audio", {}).get("id", ""))
            path = audio_store.save_audio(wa_msg_id, data, mime_type)
        except Exception as err:  # noqa: BLE001 - no network, refused, disk full, ...
            print(f"[voice] not received: {err}")
            return pipeline.voice_not_received(shop_id, str(err), message_id=message_id)
        return pipeline.handle_voice(shop_id, path, message_id=message_id)

    if msg_type == "interactive":       # the owner tapped a button
        tapped = message.get("interactive", {}).get("button_reply")
        if tapped:
            return pipeline.handle_button(shop_id, tapped.get("id", ""))

    return [replies.Reply(replies.UNSUPPORTED)]


def _deliver(phone: str, reply: replies.Reply) -> None:
    """Send one reply (with its buttons, if any) and save it in the database."""
    buttons = [{"id": b.id, "title": b.title} for b in reply.buttons]
    text = reply.text

    if buttons and len(text) > replies.BODY_WITH_BUTTONS_MAX:
        # WhatsApp allows only 1024 characters above buttons. Send the long text
        # as an ordinary message, then the buttons under a short line.
        _send(phone, text)
        text = replies.PRESS_BELOW

    _send(phone, text, buttons)


def _send(phone: str, text: str, buttons: list[dict] | None = None) -> None:
    """
    Send one message and record it. The entry is already saved by now, so a send
    that fails is recorded as "failed" and the next reply is still tried.
    """
    try:
        out_id = (whatsapp.send_buttons(phone, text, buttons) if buttons
                  else whatsapp.send_text(phone, text))
    except Exception:  # noqa: BLE001 - no network, timeout, unexpected answer from Meta
        traceback.print_exc()
        out_id = None
    kind = "failed" if out_id is None else "interactive" if buttons else "text"
    db.save_outgoing(out_id, phone, kind, text, buttons)
    print(f"[{'send failed' if out_id is None else 'out'}] {phone}: {text}")
