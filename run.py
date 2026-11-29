"""Set up local environment variables, then start the development server."""

from pathlib import Path

from local_setup import setup_local_env


ROOT = Path(__file__).resolve().parent


def main() -> None:
    setup_local_env(ROOT / ".env", ROOT / ".env.example")

    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
