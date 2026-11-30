"""
demo_engine.py - reads the owner's words with simple word rules. NOT an AI.

Why it exists: someone trying GetLekka without a GEMINI_API_KEY should still be
able to record an entry, answer a question, ask for dues and undo. This reader
returns the same JSON shape the AI returns, so extraction.interpret() checks it
exactly like an AI answer.

It is deliberately limited, and cautious:
  - amounts must be written in digits (650 or ೬೫೦), never in words
  - when it is not sure, it says "unknown" (the bot asks), leaves the amount or
    name empty (the bot says it did not understand), or says "unclear"
It is for trying the app, and says nothing about how accurate the AI is.
"""
from __future__ import annotations

import re
import unicodedata

_KANNADA_DIGITS = str.maketrans("೦೧೨೩೪೫೬೭೮೯", "0123456789")
_INVISIBLE = dict.fromkeys(map(ord, "​‌‍﻿"))
_EDGE_PUNCTUATION = "\"'“”‘’()[]{}:-–—!?."

# An English word must match exactly. A Kannada "stem" matches the start of a
# word, because Kannada adds endings to words.
SALE_WORDS, SALE_STEMS = {"sale", "sales"}, ("ಮಾರಾಟ", "ಸೇಲ್")
CASH_WORDS, CASH_STEMS = {"cash"}, ("ಕ್ಯಾಶ್", "ನಗದು")
CREDIT_WORDS = {"ಸಾಲ", "ಸಾಲದ", "ಸಾಲಕ್ಕೆ", "ಸಾಲಾಗಿ", "ಉದ್ರಿ", "ಬಾಕಿ",
                "credit", "saala", "sala", "udhaar", "udhar", "udri", "baaki", "baki"}
PAYMENT_WORDS = {"ಕೊಟ್ರು", "ಕೊಟ್ಟರು", "ಕೊಟ್ಟಿದ್ರು", "ಕೊಟ್ಟಿದ್ದಾರೆ", "ಕೊಟ್ಟು", "ಬಂತು", "ಜಮಾ", "ಪಾವತಿ",
                 "paid", "pays", "payment", "returned", "repaid", "jama", "kotru", "kottru",
                 "phonepe", "gpay"}
PAYMENT_STEMS = ("ವಾಪಸ್", "ವಾಪಾಸ್", "ಕಟ್ಟಿ")
PHONE_PAY = (("ಫೋನ್", "ಪೇ"), ("phone", "pe"), ("phone", "pay"), ("google", "pay"))

# "He will pay ..." : only a part like this carries a due date.
PROMISE_WORDS = {"will", "due", "kodtare", "kodtane", "kodthare"}
PROMISE_STEMS = ("ಕೊಡ್ತ", "ಕೊಡುತ್ತ")
DUE_WORDS = {"today": "today", "tomorrow": "tomorrow",
             **{day: day for day in ("monday", "tuesday", "wednesday", "thursday",
                                     "friday", "saturday", "sunday")}}
DUE_STEMS = (("ಇವತ್ತ", "today"), ("ನಾಡಿದ್ದು", "day_after_tomorrow"), ("ನಾಳೆ", "tomorrow"),
             ("ಸೋಮವಾರ", "monday"), ("ಮಂಗಳವಾರ", "tuesday"), ("ಬುಧವಾರ", "wednesday"),
             ("ಗುರುವಾರ", "thursday"), ("ಶುಕ್ರವಾರ", "friday"), ("ಶನಿವಾರ", "saturday"),
             ("ಭಾನುವಾರ", "sunday"))
IN_N_DAYS = re.compile(r"(\d+)\s*(?:ದಿನ\S*|days?\b)")

# "Suresh ge", "Ramesh ಇಂದ": the name is what comes before these.
NAME_MARKERS = {"ಗೆ", "ಅವರಿಗೆ", "ನಿಂದ", "ಇಂದ", "ge", "inda", "ko", "ne", "se"}
# Words that are never part of a customer's name
FILLER_WORDS = NAME_MARKERS | {
    "ಅವರು", "ಅವರ", "ರೂ", "ಮಾಡಿದ್ರು", "ಮಾಡಿದರು", "ಫೋನ್", "ಪೇ", "from", "to", "for", "of", "rs", "rupees",
    "rupee", "phone", "pe", "pay", "google", "₹", "add", "write", "record", "new", "amount", "back",
    "gave", "give", "owes", "owe", "must", "should", "is", "was", "has", "a", "an", "the", "i", "he",
    "she", "they", "please", "sir", "goods", "worth"}
FILLER_STEMS = ("ರೂಪಾಯಿ", "ಇವತ್ತ", "ಬರೆ", "ಕೊಟ್ಟ", "ಕೊಡಬೇಕ", "ಕೊಡ್ಬೇಕ")
# "Lakshmi bought rice 380": we cannot tell the name from the goods, so we give no name.
TOOK_WORDS = {"took", "bought", "rice", "sugar", "oil", "ಅಕ್ಕಿ", "ಸಕ್ಕರೆ", "ಎಣ್ಣೆ", "ಬೇಳೆ"}
TOOK_STEMS = ("ತಗೊಂಡ", "ತೆಗೆದುಕೊಂಡ")
# "Suresh took 500": with nothing between this verb and the amount, the name is clear.
TOOK_BEFORE_AMOUNT = {"took", "bought"}
MAX_NAME_WORDS = 2
# "500 credit to Suresh": these words point at a name, but only for this kind of entry.
NAME_AFTER_AMOUNT = {"to": "credit", "for": "credit", "from": "payment"}
MINUS_AMOUNT = re.compile(r"(?<!\S)[-−](?=(?:₹|rs\.?)?\d)", re.IGNORECASE)
# Money that SHOULD move, or that the shop itself gave, is not a payment received.
NOT_RECEIVED_WORDS, NOT_RECEIVED_STEMS = {"must", "should", "gave", "ಕೊಟ್ಟೆ"}, ("ಕೊಡಬೇಕ", "ಕೊಡ್ಬೇಕ")

AMOUNT_TOKEN = re.compile(r"(?:₹|rs\.?)?(\d+(?:\.\d+)?)(?:/-|ರೂ\S*|rs)?", re.IGNORECASE)
# A number followed by one of these is a quantity or a time, not an amount;
# "5 thousand" is not 5.
NOT_RUPEES_WORDS = {"kg", "g", "litre", "liter", "k", "thousand", "hundred", "lakh", "crore"}
NOT_RUPEES_STEMS = ("ಕೆಜಿ", "ಲೀಟರ್", "ಡಜನ್", "ಗಂಟೆ", "ಸಾವಿರ", "ನೂರ", "ಕೋಟಿ")
NUMBER_WORD_PARTS = ("ನೂರ", "ಸಾವಿರ", "ಐವತ್ತ", "thousand", "hundred")

NOT_A_NAME_IN_QUESTION = {"ಬಾಕಿ", "ಇದೆ", "ಅವರ", "ಅವರದು", "ಅವರು", "ಕೊಡಬೇಕು", "ಸಾಲ", "ಹೇಳು", "how", "much",
                          "does", "do", "is", "owe", "owes", "balance", "of", "the", "what", "me", "his", "her"}
NOT_A_NAME_IN_DIFFERENT = {"ಇದು", "ಅದು", "ಆ", "ಈ", "ಅವರು", "this", "that", "is", "a", "an",
                           "another", "different", "person", "one"}
UNDO_WORDS = {"ತೆಗೆ", "ತೆಗೆದು", "ರದ್ದು", "ಕ್ಯಾನ್ಸಲ್", "undo", "cancel", "delete"}
UNDO_STEMS = ("ತೆಗೆದುಬಿಡ", "ತೆಗೆದುಹಾಕ")
MAX_UNDO_WORDS = 6


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text).translate(_INVISIBLE).translate(_KANNADA_DIGITS)
    return re.sub(r"(?<=\d),(?=\d)", "", text)          # "1,50,000" -> "150000"


def _words(text: str) -> list[str]:
    stripped = (word.strip(_EDGE_PUNCTUATION) for word in text.split())
    return [word for word in stripped if word]


def _matches(word: str, exact: set[str], stems: tuple[str, ...] = ()) -> bool:
    return word.lower() in exact or word.startswith(stems)


def _any(words: list[str], exact: set[str], stems: tuple[str, ...] = ()) -> bool:
    return any(_matches(word, exact, stems) for word in words)


def _is_question(words: list[str]) -> str | None:
    """"dues", "balance" or None."""
    lower = {word.lower() for word in words}
    if _any(words, {"ಪಟ್ಟಿ", "dues"}, ("ಯಾರ್ಯಾರ",)) or ("who" in lower and lower & {"owes", "owe"}):
        return "dues"
    if _any(words, {"balance"}, ("ಎಷ್ಟ",)) or {"how", "much"} <= lower:
        return "balance"
    return None


def _is_negative(words: list[str]) -> bool:
    """'did not pay' must never be recorded as a payment."""
    return any(word.endswith(("ಇಲ್ಲ", "ಲಿಲ್ಲ")) or word.lower() in {"not", "no", "didn't", "ಬೇಡ"}
               for word in words)


def _name_from(words: list[str], not_names: set[str], stems: tuple[str, ...]) -> str | None:
    """What is left after removing the words that cannot be a name, if it is short enough."""
    left = []
    for word in words:
        if _matches(word, not_names, stems):
            continue
        if word.lower().endswith("'s"):
            word = word[:-2]
        if word.endswith("್ಗೆ"):                         # "ಸುರೇಶ್ಗೆ" -> "ಸುರೇಶ್"
            word = word[:-2]
        left.append(word)
    return " ".join(left) if 1 <= len(left) <= MAX_NAME_WORDS else None


def _entry_name(words: list[str]) -> str | None:
    marker = next((i for i, word in enumerate(words) if word.lower() in NAME_MARKERS), None)
    if marker:                       # "ಸುರೇಶ್ ಗೆ ಅಕ್ಕಿ 380": stop at "ಗೆ"
        words = words[:marker]
    if words and words[-1].lower() in TOOK_BEFORE_AMOUNT:
        words = words[:-1]
    if _any(words, TOOK_WORDS, TOOK_STEMS):
        return None
    not_names = (FILLER_WORDS | CREDIT_WORDS | PAYMENT_WORDS | SALE_WORDS | CASH_WORDS
                 | PROMISE_WORDS | set(DUE_WORDS))
    stems = (FILLER_STEMS + PAYMENT_STEMS + SALE_STEMS + CASH_STEMS + PROMISE_STEMS
             + tuple(stem for stem, _ in DUE_STEMS))
    return _name_from(words, not_names, stems)


def _name_after(before: list[str], after: list[str]) -> str | None:
    """
    The name in "500 credit Suresh" or "200 payment from Ramesh". Used only when
    nothing before the amount could be a name. Cautious on purpose: the name must
    be the last one or two words, start with a capital letter, and follow either
    a credit word or a pointing word that fits the kind of entry. Every other
    word must be one we know.
    """
    known = FILLER_WORDS | CREDIT_WORDS | PAYMENT_WORDS | {"on"}
    if not all(word.lower() in known for word in before):
        return None
    start = len(after)
    while start and after[start - 1][0].isupper() and not _matches(after[start - 1], known | TOOK_WORDS | set(DUE_WORDS)):
        start -= 1
    lead, name = after[:start], after[start:]
    if not lead or not 1 <= len(name) <= MAX_NAME_WORDS or not all(word.lower() in known for word in lead):
        return None
    kind = _entry_kind(before + lead, None)
    pointer = lead[-1].lower()
    fits = (pointer in CREDIT_WORDS and kind == "credit") or NAME_AFTER_AMOUNT.get(pointer) == kind
    return " ".join(name) if fits else None


def _entry_kind(words: list[str], name: str | None, promised: bool = False) -> str:
    """`promised` is True for "will pay ...": nothing has been received yet."""
    if _any(words, SALE_WORDS, SALE_STEMS):
        return "sale"
    lower = " ".join(word.lower() for word in words)
    credit = _any(words, CREDIT_WORDS)
    payment = _any(words, PAYMENT_WORDS, PAYMENT_STEMS) or any(f"{a} {b}" in lower for a, b in PHONE_PAY)
    if credit and payment:          # "ಸಾಲ ವಾಪಸ್ ಕೊಟ್ರು": we do not guess
        return "unknown"
    if payment and (promised or _any(words, NOT_RECEIVED_WORDS, NOT_RECEIVED_STEMS)):
        return "unknown"
    if credit:
        return "credit"
    if payment:
        return "payment"
    if name is None and _any(words, CASH_WORDS, CASH_STEMS):
        return "sale"
    return "unknown"


def _due_in(part: str, words: list[str]) -> tuple[str, str]:
    """For a "will pay ..." part: (the due phrase, the part with any day count removed)."""
    if match := IN_N_DAYS.search(part):
        return f"in {match.group(1)} days", part[:match.start()] + " " + part[match.end():]
    for word in words:
        if word.lower() in DUE_WORDS:
            return DUE_WORDS[word.lower()], part
        for stem, phrase in DUE_STEMS:
            if word.startswith(stem):
                return phrase, part
    return part.strip(), part       # not a day we know: the checker will ask the owner


def _amount_in(words: list[str]) -> tuple[str | None, int]:
    """(the amount, where it is) when the part has exactly one clear rupee number."""
    with_digits = [i for i, word in enumerate(words) if any(ch.isdigit() for ch in word)]
    if len(with_digits) != 1:
        return None, len(words)
    position = with_digits[0]
    match = AMOUNT_TOKEN.fullmatch(words[position])
    following = words[position + 1:position + 2]
    if not match or _any(following, NOT_RUPEES_WORDS, NOT_RUPEES_STEMS):
        return None, position
    return match.group(1), position


def _read_entries(text: str) -> list[dict]:
    entries: list[dict] = []
    for part in re.split(r"[,;\n।!?]|\.(?!\d)|\s+ಮತ್ತು\s+|\s+and\s+", text):
        words = _words(part)
        if not words:
            continue
        due = None
        if _any(words, PROMISE_WORDS, PROMISE_STEMS):
            due, part = _due_in(part, words)
            words = _words(part)

        if not any(ch.isdigit() for ch in part):
            if due is not None:
                # "..., ಶುಕ್ರವಾರ ಕೊಡ್ತಾರೆ" belongs to the credit just before it
                if entries and entries[-1]["kind"] == "credit" and entries[-1]["due"] is None:
                    entries[-1]["due"] = due
                continue
            name = _entry_name(words)
            kind = _entry_kind(words, name)
            number_in_words = any(piece in word for word in words for piece in NUMBER_WORD_PARTS)
            names_someone = name is not None or _any(words, TOOK_WORDS, TOOK_STEMS)
            # Something was said about money that we cannot read: report it, never drop it.
            if number_in_words or (kind != "unknown" and names_someone):
                entries.append({"kind": kind, "customer": name, "amount": None, "due": None, "note": None})
            continue

        amount, position = _amount_in(words)
        if MINUS_AMOUNT.search(part):       # never turn "-500" into 500
            amount = None
        name = _entry_name(words[:position]) or _name_after(words[:position], words[position + 1:])
        kind = _entry_kind(words, name, promised=due is not None)
        entries.append({"kind": kind, "customer": None if kind == "sale" else name, "amount": amount,
                        "due": due if kind == "credit" else None, "note": None})
    return entries


def read(text: str) -> dict:
    """Read one transcript. Returns the same shape the AI is asked for."""
    def answer(intent, entries=(), customer=None):
        return {"intent": intent, "entries": list(entries), "customer": customer}

    text = _normalise(text)
    words = _words(text.replace(",", " "))
    if _is_negative(words):
        return answer("unclear")
    question = _is_question(words)
    undo = len(words) <= MAX_UNDO_WORDS and _any(words, UNDO_WORDS, UNDO_STEMS)

    if any(ch.isdigit() for ch in text):
        if question or undo:        # a number inside a question or command: do not record it
            return answer("unclear")
    else:
        if _any(words, {"different"}, ("ಬೇರೆ",)):
            name = _name_from(words, NOT_A_NAME_IN_DIFFERENT, ("ಬೇರೆ",))
            return answer("different_person", customer=name) if name else answer("unclear")
        if question == "dues":
            return answer("dues")
        if undo:
            return answer("undo")
        if question == "balance":
            others = [word for word in words if not _matches(word, NOT_A_NAME_IN_QUESTION, ("ಎಷ್ಟ",))]
            if not others:
                return answer("dues")
            name = _name_from(others, set(), ())
            return answer("balance", customer=name) if name else answer("unclear")

    entries = _read_entries(text)
    return answer("entries", entries) if entries else answer("unclear")
