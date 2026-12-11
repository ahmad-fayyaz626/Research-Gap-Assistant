"""The v1 alias table and its load-time guard (final plan §7.2, decision C).

An entry maps alias canonical keys to one canonical key within one dimension. Entries are added
only with a rationale and a labeled pair in `engine3-normalization-labels-v1` (or a later
labels dataset). The guard runs when this module is imported, so an invalid table cannot load.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Iterable

from ..acquisition.repository import stable_key
from .normalizer import DIMENSIONS, canonical_key, number_tokens

ALIAS_TABLE_REVISION = "alias-table-v1"


class AliasTableError(ValueError):
    """An alias entry that would merge labels unsafely or ambiguously."""


@dataclass(frozen=True)
class AliasEntry:
    entry_id: str
    dimension: str
    canonical: str
    aliases: tuple[str, ...]
    rationale: str = ""


ALIAS_TABLE_V1: tuple[AliasEntry, ...] = (
    AliasEntry(
        entry_id="condition-raspberry-pi-4",
        dimension="condition",
        canonical="raspberry pi 4",
        aliases=("raspberry pi 4 b", "raspberry pi 4 model b", "rpi 4"),
        rationale=("The Raspberry Pi 4 was only released as Model B, so 'Raspberry Pi 4', 'Raspberry Pi 4B', "
                   "'Raspberry Pi 4 Model B' and 'RPi 4' name one board (RC-02 acceptance pair; labeled pairs "
                   "p19-p21 of engine3-normalization-labels-v1)."),
    ),
)


class AliasTable:
    """A validated alias table. `lookup` only answers for aliases; a canonical maps to itself."""

    def __init__(self, entries: tuple[AliasEntry, ...]):
        self.entries = entries
        self._aliases: dict[tuple[str, str], AliasEntry] = {}
        self._canonicals: dict[str, set[str]] = {dimension: set() for dimension in DIMENSIONS}
        for entry in entries:
            self._canonicals[entry.dimension].add(entry.canonical)
            for alias in entry.aliases:
                self._aliases[(entry.dimension, alias)] = entry
        self.digest = stable_key(ALIAS_TABLE_REVISION, json.dumps(
            [asdict(entry) for entry in entries], ensure_ascii=False, sort_keys=True))

    def lookup(self, dimension: str, key: str) -> AliasEntry | None:
        return self._aliases.get((dimension, key))

    def canonicals(self, dimension: str) -> frozenset[str]:
        return frozenset(self._canonicals.get(dimension, ()))


def load_alias_table(entries: Iterable[AliasEntry]) -> AliasTable:
    """Validate entries and build the table. Raises `AliasTableError` on the first violation.

    Rejected: a duplicate entry ID; an unknown dimension; an empty canonical or alias; a canonical
    or alias that is not already a canonical key (it could never match); an alias equal to its
    canonical; the numeric guard (the alias's number tokens differ from the canonical's, so
    ResNet-50 can never alias ResNet-101); an alias claimed twice in one dimension; and a chain,
    where an alias of one entry is the canonical of another in the same dimension.

    There is no numeric override in v1: an alias that changes a number is always rejected.
    """
    entries = tuple(entries)
    seen_ids, claimed, canonicals = set(), {}, {}
    for entry in entries:
        name = entry.entry_id
        if not name or not name.strip():
            raise AliasTableError("an alias entry requires an entry_id")
        if name in seen_ids:
            raise AliasTableError(f"duplicate alias entry: {name}")
        seen_ids.add(name)
        if entry.dimension not in DIMENSIONS:
            raise AliasTableError(f"{name}: unknown dimension {entry.dimension!r}")
        if not entry.canonical or not canonical_key(entry.canonical):
            raise AliasTableError(f"{name}: empty canonical")
        if canonical_key(entry.canonical) != entry.canonical:
            raise AliasTableError(f"{name}: canonical {entry.canonical!r} is not a canonical key")
        if not entry.aliases:
            raise AliasTableError(f"{name}: an entry requires at least one alias")
        for alias in entry.aliases:
            if not alias or canonical_key(alias) != alias:
                raise AliasTableError(f"{name}: alias {alias!r} is not a canonical key")
            if alias == entry.canonical:
                raise AliasTableError(f"{name}: alias {alias!r} equals its canonical")
            if number_tokens(alias) != number_tokens(entry.canonical):
                raise AliasTableError(
                    f"{name}: numeric guard: number tokens of {alias!r} "
                    f"{sorted(number_tokens(alias).elements())} != {sorted(number_tokens(entry.canonical).elements())}")
            owner = claimed.get((entry.dimension, alias))
            if owner is not None:
                raise AliasTableError(f"{name}: alias {alias!r} is already claimed by {owner} in {entry.dimension}")
            claimed[(entry.dimension, alias)] = name
        canonicals.setdefault(entry.dimension, set()).add(entry.canonical)
    for (dimension, alias), name in claimed.items():
        if alias in canonicals.get(dimension, ()):
            raise AliasTableError(f"{name}: alias {alias!r} is a canonical in {dimension} (alias chain)")
    return AliasTable(entries)


ALIAS_TABLE = load_alias_table(ALIAS_TABLE_V1)
ALIAS_TABLE_DIGEST = ALIAS_TABLE.digest
