"""
replies.py - everything GetLekka SAYS to the owner, in Kannada.   (Chunk 9)

All the wording lives in this one file on purpose: you can read and fix every
sentence here without touching any logic. pipeline.py decides WHAT to say;
this file decides HOW it is said.

!! FOR REVIEW: this Kannada was written as natural shopkeeper talk, but a native
speaker (you) must read every sentence and change anything that sounds wrong,
too formal, or unclear. Words to check first:
    ಸಾಲ  = credit (goods taken, pay later)       ಪಾವತಿ = payment (money paid back)
    ಬಾಕಿ = balance still owed                    ನಗದು ಮಾರಾಟ = cash sale

What the pieces are:
    Button   one tap-able choice under a message (WhatsApp allows at most 3,
             and each title at most 20 characters)
    Reply    the text to send, plus its buttons (if any)

Button ids tell pipeline.py what a tap means:
    "undo:<batch id>"                cancel that voice note
    "q:<question id>:<option no.>"   an answer to a pending question
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date

BUTTON_TITLE_MAX = 20     # WhatsApp's limit for a reply button's title
BUTTONS_MAX = 3           # WhatsApp's limit for reply buttons under one message
BODY_WITH_BUTTONS_MAX = 1024   # WhatsApp's limit for the text above buttons
LIST_LIMIT = 20           # longest list of customers we print in one message


# ---------------------------------------------------------------------------
# Building blocks
# ---------------------------------------------------------------------------

def _shorten(text: str, limit: int) -> str:
    """
    Cut `text` to at most `limit` characters without breaking a Kannada letter.
    A Kannada letter is a base character plus signs that attach to it; cutting
    between them leaves a different, wrong letter. So we step back to a safe place.
    """
    if len(text) <= limit:
        return text
    cut = limit - 1                       # room for the "…"
    while cut > 0 and (
        unicodedata.category(text[cut]) in ("Mn", "Mc")   # next char is a sign for the one before
        or text[cut - 1] == "್"                      # last kept char is a dangling virama
        or text[cut] in "\u200c\u200d"
    ):
        cut -= 1
    return text[:cut] + "…"


# `english` is the same message in English, for the web page's English view.
# It is never sent to WhatsApp and does not affect equality.

@dataclass(frozen=True)
class Button:
    id: str
    title: str
    english: str = field(default="", compare=False)


@dataclass(frozen=True)
class Reply:
    text: str
    buttons: tuple[Button, ...] = ()
    english: str = field(default="", compare=False)


def button(button_id: str, title: str, english: str = "") -> Button:
    """A button whose title is guaranteed to fit WhatsApp's limit."""
    return Button(button_id, _shorten(title, BUTTON_TITLE_MAX), english)


def rupees(amount: int) -> str:
    """₹1,50,000: Indian digit grouping (last three digits, then pairs)."""
    digits = str(abs(amount))
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        pairs = []
        while len(head) > 2:
            pairs.insert(0, head[-2:])
            head = head[:-2]
        digits = ",".join([head, *pairs, tail])
    return f"{'-' if amount < 0 else ''}₹{digits}"


_MONTHS = ["ಜನವರಿ", "ಫೆಬ್ರವರಿ", "ಮಾರ್ಚ್", "ಏಪ್ರಿಲ್", "ಮೇ", "ಜೂನ್",
           "ಜುಲೈ", "ಆಗಸ್ಟ್", "ಸೆಪ್ಟೆಂಬರ್", "ಅಕ್ಟೋಬರ್", "ನವೆಂಬರ್", "ಡಿಸೆಂಬರ್"]


def kannada_date(iso_date: str) -> str:
    """'2026-11-27' -> '27 ನವೆಂಬರ್'"""
    day = date.fromisoformat(iso_date)
    return f"{day.day} {_MONTHS[day.month - 1]}"


KIND_WORD = {"credit": "ಸಾಲ", "payment": "ಪಾವತಿ"}


def owed(amount: int) -> str:
    """A balance in words: ₹450, or (if we owe THEM) '₹100 ವಾಪಸ್ ಕೊಡಬೇಕು'."""
    return rupees(amount) if amount >= 0 else f"{rupees(-amount)} ವಾಪಸ್ ಕೊಡಬೇಕು"


def describe_entry(kind: str, customer: str | None, amount: int) -> str:
    """'ಸುರೇಶ್ — ₹650 ಸಾಲ'  or  'ನಗದು ಮಾರಾಟ — ₹1,500'"""
    if kind == "sale":
        return f"ನಗದು ಮಾರಾಟ — {rupees(amount)}"
    return f"{customer} — {rupees(amount)} {KIND_WORD[kind]}"


# ---------------------------------------------------------------------------
# Fixed sentences
# ---------------------------------------------------------------------------

HELP_EXAMPLES = (
    "ಹೀಗೆ ಹೇಳಿ:\n"
    "• “ಸುರೇಶ್ ಗೆ 650 ಸಾಲ”\n"
    "• “ರಮೇಶ್ 200 ಕೊಟ್ರು”\n"
    "• “ಸುರೇಶ್ ಎಷ್ಟು ಬಾಕಿ ಇದೆ”\n"
    "• “ಯಾರ್ಯಾರು ಎಷ್ಟೆಷ್ಟು ಬಾಕಿ ಕೊಡಬೇಕು”"
)
UNCLEAR = f"ಕ್ಷಮಿಸಿ, ಅರ್ಥವಾಗಲಿಲ್ಲ 🙏\n{HELP_EXAMPLES}"
HEARD_NOTHING = "ಏನೂ ಕೇಳಿಸಲಿಲ್ಲ 🙏 ಮತ್ತೊಮ್ಮೆ ಹೇಳಿ."
TECH_PROBLEM = "ಕ್ಷಮಿಸಿ, ಏನೋ ತೊಂದರೆ ಆಯಿತು. ಸ್ವಲ್ಪ ಸಮಯದ ನಂತರ ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ."
UNSUPPORTED = "ಈಗ ನನಗೆ ವಾಯ್ಸ್ ಮೆಸೇಜ್ ಮತ್ತು ಟೆಕ್ಸ್ಟ್ ಮಾತ್ರ ಅರ್ಥವಾಗುತ್ತದೆ."
ALREADY_ANSWERED = "ಈ ಪ್ರಶ್ನೆಗೆ ಈಗಾಗಲೇ ಉತ್ತರ ಕೊಟ್ಟಿದ್ದೀರಿ, ಅಥವಾ ಅದು ರದ್ದಾಗಿದೆ."
NOT_WRITTEN = "ಸರಿ, ಬರೆದಿಲ್ಲ."
LEFT_AS_IS = "ಸರಿ, ಹಾಗೆಯೇ ಇರಲಿ."
NOTHING_TO_UNDO = "ರದ್ದು ಮಾಡಲು ಏನೂ ಇಲ್ಲ."
WAITING_NOTE_CANCELLED = "↩️ ನಿಮ್ಮ ಉತ್ತರಕ್ಕೆ ಕಾಯುತ್ತಿದ್ದ ಬರಹವನ್ನು ರದ್ದು ಮಾಡಿದ್ದೇನೆ. ಅದರಿಂದ ಏನೂ ಬರೆದಿರಲಿಲ್ಲ."
NO_DUES = "ಯಾರಿಗೂ ಬಾಕಿ ಇಲ್ಲ 🎉"
NO_RECENT_ENTRY = "ಬೇರೆ ಹೆಸರಿಗೆ ಬದಲಿಸಲು ಇತ್ತೀಚಿನ ಬರಹ ಸಿಗಲಿಲ್ಲ."
NOTE_WAS_CANCELLED = "ಆ ಬರಹ ರದ್ದಾಗಿದೆ, ಆದ್ದರಿಂದ ಇದನ್ನು ಬರೆಯಲಿಲ್ಲ."
NAME_TAKEN_BY_SAME = "ಇದೇ ಹೆಸರು ಈಗಾಗಲೇ ಇದೆ. ಬೇರೆ ಹೆಸರು ಹೇಳಿ, ಉದಾ: “ಹಾಲು ಸುರೇಶ್”."
SAVED_HEADER = "✅ ಬರೆದುಕೊಂಡಿದ್ದೇನೆ"
UNDONE_HEADER = "↩️ ರದ್ದು ಮಾಡಿದ್ದೇನೆ:"
DUES_HEADER = "📒 ಬಾಕಿ ಪಟ್ಟಿ"
PRESS_BELOW = "ಕೆಳಗೆ ಒತ್ತಿ 👇"

UNDO_BUTTON = "↩️ ರದ್ದು ಮಾಡಿ"
NEW_CUSTOMER_BUTTON = "ಹೊಸ ಗ್ರಾಹಕ"
YES_BUTTON = "ಹೌದು, ಬರೆಯಿರಿ"
NO_BUTTON = "ಬೇಡ"

# What to tell the owner about each warning an entry can carry
WARNING_TEXT = {
    "large_amount": "ಇದು ದೊಡ್ಡ ಮೊತ್ತ.",
    "due_not_understood": "ಕೊಡುವ ದಿನ ಅರ್ಥವಾಗಲಿಲ್ಲ (ದಿನಾಂಕ ಇಲ್ಲದೆ ಬರೆಯುತ್ತೇನೆ).",
    "sale_has_customer": "ನಗದು ಮಾರಾಟಕ್ಕೆ ಹೆಸರು ಬರೆಯುವುದಿಲ್ಲ.",
    "amount_not_in_text": "ನೀವು ಹೇಳಿದ ಮಾತಿನಲ್ಲಿ ಈ ಮೊತ್ತ ಕಾಣಲಿಲ್ಲ.",
}

# What to tell the owner about a part of the note we could not use
REJECT_TEXT = {
    "bad_amount": "ಮೊತ್ತ ಅರ್ಥವಾಗಲಿಲ್ಲ",
    "missing_customer": "ಹೆಸರು ಅರ್ಥವಾಗಲಿಲ್ಲ",
    "unknown_kind": "ಸಾಲವೋ ಪಾವತಿಯೋ ಗೊತ್ತಾಗಲಿಲ್ಲ",
    "not_an_object": "ಅರ್ಥವಾಗಲಿಲ್ಲ",
}


# ---------------------------------------------------------------------------
# English wording (web page only)
# ---------------------------------------------------------------------------

HELP_EXAMPLES_ENGLISH = (
    "Try saying:\n"
    "• “Suresh 650 credit”\n"
    "• “Ramesh paid 200”\n"
    "• “How much does Suresh owe?”\n"
    "• “Who owes me?”"
)
FIXED_ENGLISH = {
    UNCLEAR: f"Sorry, I did not understand 🙏\n{HELP_EXAMPLES_ENGLISH}",
    HEARD_NOTHING: "I heard nothing 🙏 Please say it again.",
    TECH_PROBLEM: "Sorry, something went wrong. Please try again.",
    UNSUPPORTED: "I only understand voice and text messages.",
    ALREADY_ANSWERED: "That question was already answered or cancelled.",
    NOT_WRITTEN: "OK, I did not write it.",
    LEFT_AS_IS: "OK, I left it as it was.",
    NOTHING_TO_UNDO: "There is nothing to undo.",
    WAITING_NOTE_CANCELLED: "↩️ Cancelled the note that was waiting for your answer. "
                            "Nothing had been written from it.",
    NO_DUES: "Nobody owes anything.",
    NO_RECENT_ENTRY: "I found no recent entry to move to another name.",
    NOTE_WAS_CANCELLED: "That note was cancelled, so I did not write this.",
    NAME_TAKEN_BY_SAME: "That is the same name. Please give a different one, for example “Milk Suresh”.",
}

_ENGLISH_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_WARNING_ENGLISH = {
    "large_amount": "This is a large amount.",
    "due_not_understood": "I did not understand the due day (I will save it without a date).",
    "sale_has_customer": "A cash sale is saved without a name.",
    "amount_not_in_text": "This amount is not in what you said.",
}
_REJECT_ENGLISH = {
    "bad_amount": "amount not understood",
    "missing_customer": "name not understood",
    "unknown_kind": "credit or payment not clear",
    "not_an_object": "not understood",
}


def english_for(reply: Reply) -> str:
    """The English version of any reply ('' if we have none)."""
    return reply.english or FIXED_ENGLISH.get(reply.text, "")


def _in_english(text: str) -> str:
    """'₹650 ಸಾಲ' -> '₹650 credit' (only the words right after an amount)."""
    return re.sub(r"(₹[\d,]+) (ಸಾಲ|ಪಾವತಿ)",
                  lambda m: f"{m[1]} {'credit' if m[2] == KIND_WORD['credit'] else 'payment'}",
                  text.replace("ನಗದು ಮಾರಾಟ", "Cash sale"))


def _owed_english(amount: int) -> str:
    return rupees(amount) if amount >= 0 else f"{rupees(-amount)} (you owe them)"


def _entry_english(kind: str, customer: str | None, amount: int) -> str:
    if kind == "sale":
        return f"Cash sale: {rupees(amount)}"
    return f"{customer}: {rupees(amount)} {kind}"


def _balance_english(name: str, amount: int) -> str:
    if amount > 0:
        return f"{name} owes {rupees(amount)}"
    if amount == 0:
        return f"{name} owes nothing"
    return f"You owe {name} {rupees(-amount)}"


# ---------------------------------------------------------------------------
# Receipts and answers
# ---------------------------------------------------------------------------

def receipt(saved: list[dict], batch_id: int, extra_lines: list[str] | None = None,
            extra_english: list[str] | None = None) -> Reply:
    """
    "I wrote it down" with one line per saved entry and an Undo button.

    Each item of `saved`: {"kind", "customer", "amount", "due_date", "before", "after"}
    (before / after = the customer's balance around that entry; None for a cash sale).
    """
    lines, english = [SAVED_HEADER], ["✅ Saved"]
    for item in saved:
        line = f"• {describe_entry(item['kind'], item['customer'], item['amount'])}"
        hint = f"• {_entry_english(item['kind'], item['customer'], item['amount'])}"
        if item["before"] is not None:
            line += f" (ಬಾಕಿ {owed(item['before'])} → {owed(item['after'])})"
            hint += f" (balance {_owed_english(item['before'])} → {_owed_english(item['after'])})"
        if item.get("due_date"):
            line += f", ಕೊಡುವ ದಿನ: {kannada_date(item['due_date'])}"
            due = date.fromisoformat(item["due_date"])
            hint += f", due {due.day} {_ENGLISH_MONTHS[due.month - 1]}"
        lines.append(line)
        english.append(hint)
    lines.extend(extra_lines or [])
    english.extend(extra_english or [])
    return Reply("\n".join(lines), (button(f"undo:{batch_id}", UNDO_BUTTON, "Undo"),), "\n".join(english))


def undone(entries: list[dict]) -> Reply:
    """What was cancelled. `entries` come from ledger.undo_* ({"kind", "amount", "customer"})."""
    if not entries:
        return Reply(NOTHING_TO_UNDO)
    lines = [UNDONE_HEADER]
    lines += [f"• {describe_entry(e['kind'], e['customer'], e['amount'])}" for e in entries]
    english = ["↩️ Undone:"] +[f"• {_entry_english(e['kind'], e['customer'], e['amount'])}" for e in entries]
    return Reply("\n".join(lines), english="\n".join(english))


def balance(name: str, amount: int) -> str:
    if amount > 0:
        return f"{name}: ಬಾಕಿ {rupees(amount)}"
    if amount == 0:
        return f"{name}: ಬಾಕಿ ಇಲ್ಲ"
    return f"{name}: ನೀವು {rupees(-amount)} ವಾಪಸ್ ಕೊಡಬೇಕು"


def balances(items: list[tuple[str, int]]) -> Reply:
    """Several customers' balances, one per line (used when a name matches more than one person)."""
    return Reply("\n".join(balance(name, amount) for name, amount in items),
                 english="\n".join(_balance_english(name, amount) for name, amount in items))


def no_such_customer(name: str) -> Reply:
    return Reply(f"“{name}” ಎಂಬ ಗ್ರಾಹಕರು ನನ್ನ ಪಟ್ಟಿಯಲ್ಲಿ ಇಲ್ಲ.",
                 english=f"There is no customer called “{name}” in the book.")


def dues(items: list[tuple[str, int]]) -> Reply:
    """The 'who owes me' list, biggest first, with a total."""
    if not items:
        return Reply(NO_DUES)
    rows = [f"{number}. {name} — {rupees(amount)}"
            for number, (name, amount) in enumerate(items[:LIST_LIMIT], start=1)]
    lines, english = [DUES_HEADER, *rows], ["📒 Who owes you", *rows]
    if len(items) > LIST_LIMIT:
        lines.append(f"… ಮತ್ತು ಇನ್ನೂ {len(items) - LIST_LIMIT} ಜನ")
        english.append(f"… and {len(items) - LIST_LIMIT} more")
    total = rupees(sum(amount for _, amount in items))
    lines.append(f"ಒಟ್ಟು ಬಾಕಿ: {total} ({len(items)} ಜನ)")
    english.append(f"Total owed: {total} ({len(items)} {'person' if len(items) == 1 else 'people'})")
    return Reply("\n".join(lines), english="\n".join(english))


def not_understood(rejected: list[tuple[object, str]]) -> str:
    """
    The parts of a note we could not use. `rejected` is a list of
    (what the AI returned, reason code). Shown so the owner can say them again.
    """
    lines = ["ಈ ಭಾಗ ಅರ್ಥವಾಗಲಿಲ್ಲ, ಮತ್ತೊಮ್ಮೆ ಹೇಳಿ:"]
    for raw, reason in rejected:
        lines.append(f"• {_rejected_part(raw)} ({REJECT_TEXT.get(reason, REJECT_TEXT['not_an_object'])})")
    return "\n".join(lines)


def _rejected_part(raw: object) -> str:
    """The name and amount we did catch from a part we could not use."""
    if not isinstance(raw, dict):
        return "…"
    parts = [str(raw[key]) for key in ("customer", "amount") if raw.get(key) is not None]
    return _shorten(" ".join(parts), 40) if parts else "…"


def not_understood_reply(rejected: list[tuple[object, str]]) -> Reply:
    """not_understood() as a Reply, with its English version."""
    english = ["I did not understand this part, please say it again:"]
    english += [f"• {_rejected_part(raw)} ({_REJECT_ENGLISH.get(reason, 'not understood')})"
                for raw, reason in rejected]
    return Reply(not_understood(rejected), english="\n".join(english))


# ---------------------------------------------------------------------------
# Questions (each carries buttons; ids are "q:<question id>:<option number>")
# ---------------------------------------------------------------------------

def _option_buttons(question_id: int, titles: list[str],
                    english: list[str] | None = None) -> tuple[Button, ...]:
    hints = english or [""] * len(titles)
    return tuple(button(f"q:{question_id}:{number}", title, hint)
                 for number, (title, hint) in enumerate(zip(titles, hints), start=1))


def ask_which_customer(question_id: int, spoken: str, entries_text: str,
                       candidates: list[str], truncated: bool) -> Reply:
    """'Which Suresh?': the existing names as buttons, plus 'new customer'."""
    text = f"“{spoken}” ({entries_text}) — ಯಾರಿಗೆ ಬರೆಯಲಿ? ಕೆಳಗೆ ಒಂದನ್ನು ಒತ್ತಿ."
    english = f"“{spoken}” ({_in_english(entries_text)}): who should I write this under? Tap one."
    if truncated:
        text += "\nಬೇರೆಯವರಾದರೆ ಪೂರ್ಣ ಹೆಸರು ಹೇಳಿ."
        english += " If it is someone else, say the full name."
    buttons = _option_buttons(question_id, [*candidates, NEW_CUSTOMER_BUTTON],
                              [*[""] * len(candidates), "New customer"])
    return Reply(text, buttons, english)


def ask_confirm(question_id: int, entry_text: str, warnings: list[str]) -> Reply:
    """'Is this right?' for an entry that carries a warning (big amount, ...)."""
    reasons = [WARNING_TEXT[w] for w in warnings if w in WARNING_TEXT]
    text = "\n".join([entry_text, *reasons, "ಸರಿಯೇ?"])
    english = "\n".join([_in_english(entry_text),
                         *[_WARNING_ENGLISH[w] for w in warnings if w in _WARNING_ENGLISH], "Is this right?"])
    return Reply(text, _option_buttons(question_id, [YES_BUTTON, NO_BUTTON], ["Yes, save", "No"]), english)


def ask_kind(question_id: int, customer: str, amount: int) -> Reply:
    """'Credit or payment?' when the owner gave a name and an amount but no verb."""
    return Reply(f"{customer} — {rupees(amount)}: ಸಾಲವೋ, ಪಾವತಿಯೋ?",
                 _option_buttons(question_id, [KIND_WORD["credit"], KIND_WORD["payment"]], ["Credit", "Payment"]),
                 f"{customer}, {rupees(amount)}: is it credit or a payment?")


def ask_new_name(question_id: int, old_name: str, entries_text: str) -> Reply:
    """'What should I call this other person?' (the "different Suresh" repair)."""
    text = (f"ಸರಿ, ಇದು ಬೇರೆ “{old_name}” ({entries_text}). ಇವರನ್ನು ಏನೆಂದು ಬರೆಯಲಿ?\n"
            f"“{old_name}” ಜೊತೆಗೆ ಒಂದು ಗುರುತು ಸೇರಿಸಿ ಹೇಳಿ ಅಥವಾ ಬರೆಯಿರಿ, ಉದಾ: “ಹಾಲು {old_name}”.")
    english = (f"OK, this is a different “{old_name}” ({_in_english(entries_text)}). What should I call them?\n"
               f"Type or say “{old_name}” with a word added, for example “Milk {old_name}”.")
    return Reply(text, _option_buttons(question_id, [NO_BUTTON], ["Never mind"]), english)


def moved(old_name: str, new_name: str, saved: list[dict], batch_id: int) -> Reply:
    """After a 'different person' fix: the entries now sit under the new name."""
    return receipt(saved, batch_id,
                   extra_lines=[f"(“{old_name}” ಬದಲು “{new_name}” ಗೆ ಬರೆದಿದ್ದೇನೆ)"],
                   extra_english=[f"(written under “{new_name}” instead of “{old_name}”)"])
