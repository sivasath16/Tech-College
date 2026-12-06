from typing import Any

from pydantic import BaseModel, model_validator

NO_STRIP = {"password"}  # a password is used exactly as typed


def _clean(value: Any, key: str | None = None) -> Any:
    if isinstance(value, str):
        if "\x00" in value:
            raise ValueError("Text must not contain NUL characters")
        return value if key in NO_STRIP else value.strip()
    if isinstance(value, list):
        return [_clean(v) for v in value]
    if isinstance(value, dict):
        return {k: _clean(v, k) for k, v in value.items()}
    return value


class InputModel(BaseModel):
    """Base for request bodies: trims surrounding whitespace and rejects NUL characters before validation, so
    a blank-looking value cannot satisfy a minimum length and PostgreSQL never sees an unstorable string."""

    @model_validator(mode="before")
    @classmethod
    def _clean_strings(cls, data: Any) -> Any:
        return _clean(data) if isinstance(data, dict) else data
