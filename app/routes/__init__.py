import importlib
import pkgutil
from collections.abc import Iterable

from fastapi import APIRouter


def discover_routers(package_name: str, package_path: Iterable[str]) -> list[APIRouter]:
    """Import every module in a route package and collect its `router` attribute."""
    routers: list[APIRouter] = []
    for module_info in sorted(
        pkgutil.iter_modules(package_path), key=lambda m: m.name
    ):
        if module_info.name.startswith("_"):
            continue
        module = importlib.import_module(f"{package_name}.{module_info.name}")
        router = getattr(module, "router", None)
        if isinstance(router, APIRouter):
            routers.append(router)
    return routers
