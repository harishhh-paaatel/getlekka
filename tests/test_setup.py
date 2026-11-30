"""
Tests for how the app starts: with no .env file and no keys, and with the
settings Docker passes in. Each start runs in its own Python process, because
settings are read once, when the app is imported.
Run with:   pytest -v
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import db

PROJECT = Path(__file__).resolve().parent.parent
TOKENS = ("WHATSAPP_TOKEN", "PHONE_NUMBER_ID", "VERIFY_TOKEN", "APP_SECRET")


def start(code: str, **settings) -> subprocess.CompletedProcess:
    """
    Run `code` in a fresh Python. Settings not given are set to "" (which counts
    as "not set"), so a developer's own .env file cannot change the result.
    """
    env = {**os.environ, **dict.fromkeys((*TOKENS, "SIMULATE", "DB_PATH", "GEMINI_API_KEY"), "")}
    env.update(settings)
    return subprocess.run([sys.executable, "-c", code], cwd=PROJECT, env=env,
                          capture_output=True, text=True, timeout=60)


def test_the_app_starts_with_no_settings_in_practice_mode():
    result = start("from app import main, config; print(config.SIMULATE)")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "True"


def test_real_mode_still_needs_the_whatsapp_tokens():
    result = start("import app.config", SIMULATE="false")
    assert result.returncode != 0
    assert all(name in result.stderr for name in TOKENS)


def test_real_mode_starts_with_the_tokens():
    result = start("from app import config; print(config.SIMULATE)",
                   SIMULATE="false", **dict.fromkeys(TOKENS, "x"))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"


@pytest.mark.parametrize("setting, expected", [("", "dukaandost.db"), ("data/book.db", "data/book.db")])
def test_the_database_location_is_a_setting(setting, expected):
    result = start("from app import db; print(db.DB_PATH)", DB_PATH=setting)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == expected


@pytest.mark.parametrize("name", ["SPEECH_LANGUAGE", "SPEECH_HOSTED_MODEL", "EXTRACTION_HOSTED_MODEL"])
def test_docker_passes_on_the_settings_a_user_may_need_to_change(name):
    compose = (PROJECT / "docker-compose.yml").read_text(encoding="utf-8")
    assert f"{name}: ${{{name}:-" in compose


def test_every_package_the_image_installs_has_a_fixed_version():
    lines = (PROJECT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    packages = [line for line in lines if line.strip() and not line.startswith("#")]
    assert packages and all("==" in line for line in packages)


def test_the_database_folder_is_created(tmp_path, monkeypatch):
    path = tmp_path / "new" / "folder" / "book.db"
    monkeypatch.setattr(db, "DB_PATH", str(path))
    db.init_db()
    assert path.is_file()
