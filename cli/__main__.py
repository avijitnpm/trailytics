"""Allow invoking the Trailytics CLI via `python -m cli`."""

from cli.main import main

if __name__ == "__main__":
    raise SystemExit(main())
