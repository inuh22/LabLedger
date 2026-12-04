"""Standalone SQLAlchemy database seeder discovery and runner (zero folderol dependency)."""

from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.database.session import get_session_factory

SeederFn = Callable[[Session], None]


def _import_models_if_present() -> None:
    """Auto-import ORM models when `app/models/` exists without failing on model-less projects."""
    try:
        from app.models import import_models
    except ModuleNotFoundError as exc:
        if exc.name not in ("app.models", "app"):
            raise
        return
    import_models()


def discover_seeders(only: str | None = None) -> list[tuple[str, SeederFn]]:
    """Discover non-private modules in `app/database/seeders/` exposing `seed(db)`."""
    wanted = only.strip().lower() if only else None
    found: list[tuple[str, SeederFn]] = []

    for module_info in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):
        name = module_info.name
        if name.startswith("_"):
            continue
        if wanted is not None:
            short = name[:-7] if name.endswith("_seeder") else name
            if wanted not in (name.lower(), short.lower()):
                continue
        module = importlib.import_module(f"{__name__}.{name}")
        seed_fn = getattr(module, "seed", None)
        if callable(seed_fn):
            found.append((name, seed_fn))

    return found


def run_seeders(only: str | None = None) -> list[str]:
    """Run all discovered seeders (or a single named seeder) inside a SQLAlchemy session."""
    _import_models_if_present()
    seeders = discover_seeders(only=only)
    if not seeders:
        if only:
            raise LookupError(f"No seeder matched {only!r} in app/database/seeders/.")
        return []

    executed: list[str] = []
    session_factory = get_session_factory()
    for name, seed_fn in seeders:
        with session_factory() as db:
            try:
                seed_fn(db)
            except Exception:
                db.rollback()
                raise
        executed.append(name)
        print(f"[seeded] {name}")

    return executed
