"""SQLAlchemy ORM models package for LabLedger."""

from __future__ import annotations

import importlib
import pkgutil


def import_models() -> None:
    """Import every model submodule so Base.metadata registers all tables."""
    for module_info in pkgutil.iter_modules(__path__):
        if module_info.name.startswith("_"):
            continue
        importlib.import_module(f"{__name__}.{module_info.name}")
