"""First-run setup for optional local model-provider credentials."""

import getpass
import os
import shutil
import sys
from pathlib import Path

from dotenv import dotenv_values, set_key


PROVIDER_KEYS = ("OPENROUTER_API_KEY", "OPENAI_API_KEY")


def setup_local_env(
    env_path: Path,
    example_path: Path,
    *,
    interactive: bool | None = None,
) -> None:
    """Create the local env file and prompt once per launch until a key is set."""
    env_path = env_path.resolve()
    example_path = example_path.resolve()
    if not env_path.exists():
        shutil.copyfile(example_path, env_path)
        print(f"Created {env_path.name} from {example_path.name}.")

    configured = dotenv_values(env_path)
    if any(os.environ.get(name) or configured.get(name) for name in PROVIDER_KEYS):
        return

    if interactive is None:
        interactive = sys.stdin.isatty()
    if not interactive:
        print(
            "No model API key is configured. The claims and reports still work; "
            "the optional guide will be unavailable."
        )
        return

    print("The API key is optional and is only used by the synthetic guide.")
    while True:
        provider = input(
            "Choose a provider: [1] OpenRouter, [2] OpenAI, [Enter] skip: "
        ).strip()
        if not provider:
            print("Skipping API-key setup. The claims and reports work without it.")
            return
        if provider == "1":
            key_name = "OPENROUTER_API_KEY"
        elif provider == "2":
            key_name = "OPENAI_API_KEY"
        else:
            print("Enter 1, 2, or press Enter to skip.")
            continue

        api_key = getpass.getpass(f"Enter {key_name} (input hidden): ").strip()
        if not api_key:
            print("No key entered. Skipping API-key setup.")
            return

        saved, _, _ = set_key(
            str(env_path), key_name, api_key, quote_mode="always"
        )
        if not saved:
            raise OSError(f"Could not save {key_name} to {env_path.name}.")
        os.environ[key_name] = api_key
        print(f"Saved {key_name} to {env_path.name}; the value was not displayed.")
        return
