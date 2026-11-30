"""
Tests for app/demo_engine.py: the rule-based reader used when there is no key.
"Today" is Friday 20 November 2026.
Run with:   pytest -v
"""
from datetime import date
from pathlib import Path

import pytest

from app import db, evaluate, extraction, ledger, pipeline, replies, web

TODAY = date(2026, 11, 20)
CASES = Path(__file__).resolve().parent.parent / "eval" / "kannada_cases.json"


def read(text):
    return extraction.extract(text, engine="demo", today=TODAY, language="kn")


def entries(text):
    return [(e.kind, e.customer, e.amount) for e in read(text).entries]


@pytest.mark.parametrize("text, expected", [
    ("ಸುರೇಶ್ ಗೆ 650 ಸಾಲ", [("credit", "ಸುರೇಶ್", 650)]),
    ("ಗೀತಾ ಅವರಿಗೆ 450 ರೂಪಾಯಿ ಉದ್ರಿ ಕೊಟ್ಟಿದ್ದೇನೆ", [("credit", "ಗೀತಾ", 450)]),
    ("Suresh ge 650 credit", [("credit", "Suresh", 650)]),
    ("ರಮೇಶ್ 200 ರೂಪಾಯಿ ಕೊಟ್ರು", [("payment", "ರಮೇಶ್", 200)]),
    ("ಸುರೇಶ್ ನಿಂದ 500 ರೂಪಾಯಿ ಬಂತು", [("payment", "ಸುರೇಶ್", 500)]),
    ("ಮಹೇಶ್ ಫೋನ್ ಪೇ ಮಾಡಿದ್ರು 300 ರೂಪಾಯಿ", [("payment", "ಮಹೇಶ್", 300)]),
    ("Ramesh paid 200", [("payment", "Ramesh", 200)]),
    ("ಇವತ್ತು ಕ್ಯಾಶ್ ಸೇಲ್ 1500 ರೂಪಾಯಿ", [("sale", None, 1500)]),
    ("ನಗದು ಮಾರಾಟ 2300", [("sale", None, 2300)]),
    ("ಹಾಲು ಸುರೇಶ್ ಗೆ ೬೫೦ ಸಾಲ", [("credit", "ಹಾಲು ಸುರೇಶ್", 650)]),
    ("Suresh 1,500 credit", [("credit", "Suresh", 1500)]),
    ("ಸುರೇಶ್ ಗೆ 650 ಸಾಲ, ಕುಮಾರ್ 300 ವಾಪಸ್ ಕೊಟ್ರು",
     [("credit", "ಸುರೇಶ್", 650), ("payment", "ಕುಮಾರ್", 300)]),
])
def test_entries(text, expected):
    result = read(text)
    assert result.intent == "entries" and not result.needs_attention
    assert entries(text) == expected


@pytest.mark.parametrize("text, customer", [
    ("ಸುರೇಶ್ ಗೆ ಅಕ್ಕಿ 380 ಸಾಲ", "ಸುರೇಶ್"),
    ("Suresh credit of 500", "Suresh"),
    ("Suresh paid back 500", "Suresh"),
])
def test_extra_words_do_not_become_part_of_the_name(text, customer):
    ((_, name, _),) = entries(text)
    assert name == customer


@pytest.mark.parametrize("text", [
    "add 500 credit",                       # "add" is not a customer
    "ರಾಜು ಅಕ್ಕಿ 380 ಸಾಲ",                     # name and goods cannot be told apart
])
def test_a_missing_name_is_not_invented(text):
    result = read(text)
    assert result.entries == () and [r.reason for r in result.rejected] == ["missing_customer"]


@pytest.mark.parametrize("text", [
    "ರಮೇಶ್ ನಾಳೆ 200 ವಾಪಸ್ ಕೊಡ್ತಾರೆ",          # will return it tomorrow
    "ಸುರೇಶ್ 500 ವಾಪಸ್ ಕೊಡಬೇಕು",               # still has to return it
    "ಸುರೇಶ್ ಗೆ 500 ವಾಪಸ್ ಕೊಟ್ಟೆ",              # the shop gave it back
    "Suresh should have paid 500",
    "Suresh owes 500",
])
def test_money_not_yet_received_is_never_recorded_as_a_payment(text):
    result = read(text)
    assert all(entry.kind != "payment" for entry in result.entries)
    assert result.needs_attention


@pytest.mark.parametrize("text, due", [
    ("ಸುರೇಶ್ ಗೆ 650 ಸಾಲ, ಶುಕ್ರವಾರ ಕೊಡ್ತಾರೆ", "2026-11-27"),
    ("ರಮೇಶ್ ಗೆ 400 ಸಾಲ, ನಾಳೆ ಕೊಡ್ತಾನೆ", "2026-11-21"),
    ("ಮಹೇಶ್ ಗೆ 300 ಸಾಲ, ಇವತ್ತೇ ಸಂಜೆ ಕೊಡ್ತಾರೆ", "2026-11-20"),
    ("Suresh 300 credit, will pay in 5 days", "2026-11-25"),
])
def test_due_days(text, due):
    (entry,) = read(text).entries
    assert entry.due_date == due


def test_a_due_day_we_do_not_know_is_flagged():
    (entry,) = read("ಶಂಕರ್ ಗೆ 500 ಸಾಲ, ಐದು ದಿನದಲ್ಲಿ ಕೊಡ್ತಾರೆ").entries
    assert entry.due_date is None and extraction.WARN_DUE_NOT_UNDERSTOOD in entry.warnings


@pytest.mark.parametrize("text, customer", [
    ("ಸುರೇಶ್ ಎಷ್ಟು ಬಾಕಿ ಇದೆ", "ಸುರೇಶ್"),
    ("ರಮೇಶ್ ಬಾಕಿ ಎಷ್ಟು", "ರಮೇಶ್"),
    ("how much does Suresh owe", "Suresh"),
])
def test_balance(text, customer):
    result = read(text)
    assert (result.intent, result.customer) == ("balance", customer)


@pytest.mark.parametrize("text, intent", [
    ("ಯಾರ್ಯಾರು ಎಷ್ಟೆಷ್ಟು ಬಾಕಿ ಕೊಡಬೇಕು", "dues"),
    ("ಎಲ್ಲರ ಬಾಕಿ ಪಟ್ಟಿ ಹೇಳು", "dues"),
    ("who owes me", "dues"),
    ("ಕೊನೇದು ತೆಗೆದುಬಿಡು", "undo"),
    ("ಅದು ತಪ್ಪಾಗಿದೆ, ಕ್ಯಾನ್ಸಲ್ ಮಾಡು", "undo"),
    ("undo", "undo"),
    ("ಇದು ಬೇರೆ ಸುರೇಶ್", "different_person"),
    ("ಆ ಸುರೇಶ್ ಬೇರೆಯವರು", "different_person"),
    ("ನಾಳೆ ಮಳೆ ಬರಬಹುದು", "unclear"),
    ("hello", "unclear"),
])
def test_commands(text, intent):
    assert read(text).intent == intent


@pytest.mark.parametrize("text, expected", [
    ("500 credit Suresh", ("credit", "Suresh", 500)),
    ("Rs 500 credit to Suresh", ("credit", "Suresh", 500)),
    ("Add 500 credit for Suresh Kumar", ("credit", "Suresh Kumar", 500)),
    ("200 payment from Ramesh", ("payment", "Ramesh", 200)),
    ("Suresh took 500 on credit", ("credit", "Suresh", 500)),
    ("I gave Suresh goods worth 500 on credit", ("credit", "Suresh", 500)),
    ("Suresh ko 500 udhaar", ("credit", "Suresh", 500)),
    ("Suresh - 500 credit", ("credit", "Suresh", 500)),            # a dash used as a separator
])
def test_other_ways_of_saying_it(text, expected):
    result = read(text)
    assert not result.needs_attention
    assert entries(text) == [expected]


@pytest.mark.parametrize("text", [
    "500 credit for rice",                      # goods, not a person
    "500 credit for milk",                      # not written as a name
    "500 credit yesterday",
    "I paid 200 to Suresh",                     # the shop paid: not money received
    "200 credit from Ramesh",                   # which way did the money go?
    "500 credit given by Ramesh to Suresh",     # two people
    "Lakshmi bought rice 380 credit",
    "Suresh -500 credit",                       # a minus amount is never turned into a plus
])
def test_other_ways_of_saying_it_that_are_not_clear(text):
    assert read(text).entries == ()


@pytest.mark.parametrize("language", ["en", "hi"])
def test_every_language_the_settings_offer_can_be_read(monkeypatch, language):
    monkeypatch.setenv("SPEECH_LANGUAGE", language)
    result = extraction.extract("Suresh 500 credit", engine="demo", today=TODAY)
    assert [(e.customer, e.amount) for e in result.entries] == [("Suresh", 500)]


def test_a_name_and_an_amount_alone_is_unknown():
    (item,) = read("ಸುರೇಶ್ 500").rejected
    assert item.reason == "unknown_kind"


@pytest.mark.parametrize("text", [
    "ರಮೇಶ್ ಗೆ ನೂರು ರೂಪಾಯಿ ಸಾಲ",              # amount in words
    "ಸುರೇಶ್ ಗೆ 5 ಸಾವಿರ ಸಾಲ",                  # "5 thousand" is not 5
    "Suresh 5k credit",
    "ಸುರೇಶ್ 2 ಕೆಜಿ ಅಕ್ಕಿ ಸಾಲ",                  # a quantity, not rupees
    "Suresh 650 700 credit",                   # which amount?
    "Suresh 10.5 credit",
    "ಲಕ್ಷ್ಮಿ ಅಕ್ಕಿ ತಗೊಂಡ್ರು 380 ರೂಪಾಯಿ ಸಾಲ",      # name and goods cannot be told apart
    "ರಮೇಶ್ 200 ಕೊಡಲಿಲ್ಲ",                       # did NOT pay
    "Ramesh did not pay 200",
    "500 ರದ್ದು ಮಾಡಿ",                           # a number inside a command
    "ಸುರೇಶ್ 500 ಬಾಕಿ ಎಷ್ಟು",                     # a number inside a question
])
def test_when_unsure_nothing_is_recorded(text):
    assert read(text).entries == ()


def test_a_part_it_cannot_read_is_reported_not_dropped():
    result = read("ಸುರೇಶ್ ಗೆ 650 ಸಾಲ, ರಮೇಶ್ ಗೆ ನೂರು ಸಾಲ")
    assert len(result.entries) == 1 and [r.reason for r in result.rejected] == ["bad_amount"]


def test_it_never_silently_misreads_a_test_sentence():
    cases, today = evaluate.load_cases(str(CASES))
    results = evaluate.run_evaluation(cases, stage="text", transcribe_fn=None, today=today,
                                      extract_fn=lambda text, day: extraction.extract(
                                          text, engine="demo", today=day, language="kn"))
    assert [r.case_id for r in results if r.outcome in ("silently_wrong", "failed")] == []


@pytest.mark.parametrize("setting, key, expected", [
    ("auto", "", "demo"), ("auto", "k", "hosted"), ("demo", "k", "demo"), ("hosted", "", "hosted"),
])
def test_auto_uses_the_demo_reader_only_without_a_key(monkeypatch, setting, key, expected):
    monkeypatch.setenv("EXTRACTION_ENGINE", setting)
    monkeypatch.setenv("GEMINI_API_KEY", key)
    assert extraction.engine_name() == expected


@pytest.mark.parametrize("language, suresh, ramesh", [("en", "Suresh", "Ramesh"), ("kn", "ಸುರೇಶ್", "ರಮೇಶ್")])
def test_the_page_examples_all_work_from_top_to_bottom(tmp_path, monkeypatch, language, suresh, ramesh):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("EXTRACTION_ENGINE", "demo")
    db.init_db()
    shop = ledger.get_or_create_shop("919876543210")

    said = [pipeline.handle_text(shop, sample["text"], today=TODAY) for sample in web.SAMPLES[language]]
    first_buttons = [[b.english or b.title for out in replies_ for b in out.buttons] for replies_ in said]

    assert first_buttons[0] == ["Undo"] and first_buttons[1] == ["Undo"]
    assert "due 27 Nov" in said[0][0].english
    assert first_buttons[2] == [suresh, "New customer"]          # which Suresh?
    assert first_buttons[3] == ["Credit", "Payment"]
    assert first_buttons[4] == ["Yes, save", "No"]
    assert said[5][0].english == f"{suresh} owes ₹450"
    assert ramesh in said[6][0].text and suresh in said[6][0].text
    # The questions above were never answered, so "undo" cancels the newest of them,
    assert replies.english_for(said[7][0]).startswith("↩️ Cancelled the note that was waiting")
    # and a visitor who keeps saying it works back to what was actually written.
    undo = web.SAMPLES[language][7]["text"]
    for _ in range(2):
        pipeline.handle_text(shop, undo, today=TODAY)
    assert pipeline.handle_text(shop, undo, today=TODAY)[0].english.startswith("↩️ Undone:")
