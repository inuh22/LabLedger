"""Safe streaming URL-encoded form parser (zero python-multipart dependency)."""

from __future__ import annotations

from urllib.parse import parse_qs

from fastapi import HTTPException, Request

MAX_FORM_BYTES = 64 * 1024


class FormData:
    """Multi-value form container mirroring common mapping accessors."""

    def __init__(self, mapping: dict[str, list[str]]) -> None:
        self._data = mapping

    def get(self, key: str, default: str = "") -> str:
        """Return the first value for `key`, or `default` if absent."""
        values = self._data.get(key)
        if not values:
            return default
        return values[0]

    def get_stripped(self, key: str, default: str = "") -> str:
        """Return the first value stripped of leading/trailing whitespace."""
        return self.get(key, default).strip()

    def get_optional(self, key: str) -> str | None:
        """Return a stripped value or None when empty."""
        val = self.get_stripped(key)
        return val if val else None

    def get_int(self, key: str) -> int | None:
        """Parse an optional integer field; returns None when blank."""
        val = self.get_stripped(key)
        if not val:
            return None
        try:
            return int(val)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid integer for '{key}'.") from exc

    def get_bool(self, key: str) -> bool:
        """Parse a checkbox / boolean form field."""
        val = self.get_stripped(key).lower()
        return val in {"1", "true", "yes", "on"}

    def get_int_list(self, key: str) -> list[int]:
        """Parse repeated integer values (e.g. multi-select checkboxes)."""
        raw_values = self._data.get(key, [])
        result: list[int] = []
        for item in raw_values:
            cleaned = item.strip()
            if not cleaned:
                continue
            try:
                result.append(int(cleaned))
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=f"Invalid integer in '{key}'.") from exc
        return result


async def parse_form_data(request: Request, *, max_bytes: int = MAX_FORM_BYTES) -> FormData:
    """Stream and parse a bounded UTF-8 `application/x-www-form-urlencoded` request body."""
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(status_code=413, detail="Form payload too large.")
        chunks.append(chunk)
    raw = b"".join(chunks)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="Invalid UTF-8 form body.") from exc
    parsed = parse_qs(text, keep_blank_values=True)
    return FormData(parsed)
