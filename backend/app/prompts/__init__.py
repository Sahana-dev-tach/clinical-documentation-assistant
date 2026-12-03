"""Prompt templates, kept as plain text files next to this module."""

from functools import cache
from pathlib import Path

PROMPTS_DIR = Path(__file__).parent


@cache
def load_prompt(name: str) -> str:
    """Return the text of ``<name>.txt`` from this folder."""
    return (PROMPTS_DIR / f"{name}.txt").read_text(encoding="utf-8").strip()
