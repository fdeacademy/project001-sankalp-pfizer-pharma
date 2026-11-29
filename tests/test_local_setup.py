from pathlib import Path

import pytest

from local_setup import setup_local_env


@pytest.fixture(autouse=True)
def clear_provider_environment(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


@pytest.fixture
def env_example(tmp_path: Path) -> Path:
    example = tmp_path / ".env.example"
    example.write_text(
        "OPENROUTER_API_KEY=\n"
        "OPENROUTER_MODEL=openai/gpt-4o-mini\n"
        "OPENAI_API_KEY=\n"
        "OPENAI_MODEL=gpt-4o-mini\n",
        encoding="utf-8",
    )
    return example


def test_first_run_copies_example_and_saves_hidden_provider_key(
    tmp_path: Path, env_example: Path, monkeypatch, capsys
):
    env_file = tmp_path / ".env"
    monkeypatch.setattr("builtins.input", lambda _prompt: "1")
    monkeypatch.setattr("getpass.getpass", lambda _prompt: "test-secret-key")

    setup_local_env(env_file, env_example, interactive=True)

    contents = env_file.read_text(encoding="utf-8")
    assert "OPENROUTER_API_KEY='test-secret-key'" in contents
    assert "OPENROUTER_MODEL=openai/gpt-4o-mini" in contents
    assert "test-secret-key" not in capsys.readouterr().out


def test_existing_provider_key_skips_prompt(
    tmp_path: Path, env_example: Path, monkeypatch
):
    env_file = tmp_path / ".env"
    env_file.write_text("OPENAI_API_KEY=already-configured\n", encoding="utf-8")
    monkeypatch.setattr(
        "builtins.input",
        lambda _prompt: pytest.fail("Existing keys must skip the prompt."),
    )

    setup_local_env(env_file, env_example, interactive=True)

    assert env_file.read_text(encoding="utf-8") == "OPENAI_API_KEY=already-configured\n"


def test_process_provider_key_skips_prompt_and_is_not_written_to_file(
    tmp_path: Path, env_example: Path, monkeypatch
):
    env_file = tmp_path / ".env"
    monkeypatch.setenv("OPENROUTER_API_KEY", "environment-key")
    monkeypatch.setattr(
        "builtins.input",
        lambda _prompt: pytest.fail("Existing keys must skip the prompt."),
    )

    setup_local_env(env_file, env_example, interactive=True)

    assert "environment-key" not in env_file.read_text(encoding="utf-8")


def test_empty_key_prompt_can_be_skipped(
    tmp_path: Path, env_example: Path, monkeypatch
):
    env_file = tmp_path / ".env"
    monkeypatch.setattr("builtins.input", lambda _prompt: "")

    setup_local_env(env_file, env_example, interactive=True)

    assert env_file.read_text(encoding="utf-8") == env_example.read_text(encoding="utf-8")


def test_noninteractive_run_creates_env_without_prompt(
    tmp_path: Path, env_example: Path, monkeypatch, capsys
):
    env_file = tmp_path / ".env"
    monkeypatch.setattr(
        "builtins.input",
        lambda _prompt: pytest.fail("Non-interactive runs must not prompt."),
    )

    setup_local_env(env_file, env_example, interactive=False)

    assert env_file.exists()
    assert "optional guide will be unavailable" in capsys.readouterr().out
