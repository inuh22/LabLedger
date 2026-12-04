"""Standalone CLI entrypoint: `python -m app.database.seeders [--only NAME]`."""

from __future__ import annotations

import argparse
import sys

from app.database.seeders import run_seeders


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.database.seeders",
        description="Run SQLAlchemy database seeders in app/database/seeders/.",
    )
    parser.add_argument(
        "--only",
        default=None,
        help="Run a single seeder by name (e.g. 'user' or 'user_seeder').",
    )
    args = parser.parse_args(argv)

    try:
        executed = run_seeders(only=args.only)
    except LookupError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if not executed:
        print("No seeders found in app/database/seeders/.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
