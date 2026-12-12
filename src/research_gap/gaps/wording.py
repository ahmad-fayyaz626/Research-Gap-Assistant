"""Reject visible cutoffs without trying to invent missing evidence."""

import re


def incomplete(text: str) -> bool:
    value = text.strip().rstrip('"\u201d\u2019')
    return (not value or value.endswith((",", ":", ";", "-", "\u2014", "...", "\u2026", "/", "("))
            or (value.lower().startswith("whether ") and not value.endswith((".", "?", "!")))
            or (len(value) >= 300 and not value.endswith((".", "?", "!")))
            or value.count("(") != value.count(")")
            or bool(re.search(r"\b(?:whether|although|because|and|but|or|the|with|for|to|of|than|that|using)$",
                              value, re.I)))
