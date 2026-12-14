"""Accent- and case-folding helpers for text search, kept dependency-light
(``re`` + ``unicodedata``) so any module can reuse them."""

import re
import unicodedata

_ACCENT_MAP = {
    "a": "[aàáâãäåæ]",
    "e": "[eèéêë]",
    "i": "[iìíîï]",
    "o": "[oòóôõöø]",
    "u": "[uùúûü]",
    "c": "[cç]",
    "n": "[nñ]",
    "y": "[yýÿ]",
    "s": "[sß]",
}


def strip_accents(s: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn"
    ).lower()


def accent_regex(word: str) -> str:
    """Convert a word to a regex pattern that matches accented variants.

    E.g. "referentiel" -> "r[eèéêë]f[eèéêë]r[eèéêë][nñ]t[iìíîï][eèéêë]l"
    Works on both SQLite and PostgreSQL with __iregex.
    """
    return "".join(_ACCENT_MAP.get(c, re.escape(c)) for c in strip_accents(word))
