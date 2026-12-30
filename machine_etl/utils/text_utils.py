"""Text normalization helpers for column and machine names."""

from __future__ import annotations

import re


def normalize_column_name(value: object) -> str:
    """Normalize a CSV header for case/whitespace-insensitive lookup."""
    return re.sub(r"[\s\-_]+", "", str(value)).lower()


def normalize_machine_key(name: str) -> str:
    """
    Build a canonical machine key for grouping and rule matching.

    Ignores spaces, underscores, hyphens, and case.
    Examples: ``PRESS1``, ``PRESS_1``, ``Press-1`` → ``press1``.
    """
    return re.sub(r"[\s\-_]+", "", name.strip()).lower()


def normalize_machine_name(
    name: str,
    *,
    normalize_whitespace: bool = True,
) -> str:
    """Apply display normalization to a resolved machine name."""
    result = name.strip()
    if normalize_whitespace:
        result = re.sub(r"\s+", " ", result)
    return result
