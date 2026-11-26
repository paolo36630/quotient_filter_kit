"""Core implementation of the quotient filter.

A quotient filter splits each key's hash into a *quotient* (the high bits,
used as a slot index) and a *remainder* (the low bits, stored in the slot).
Collisions are resolved with linear probing, and runs of occupied slots are
kept in sorted order by remainder so that lookups can stop early.

Design decisions worth stating up front:

* The filter stores full remainders, not just a bit, so membership queries
  compare the actual fingerprint.  This keeps false positives bounded by the
  remainder width rather than by the table size alone.
* Insertion into an already-occupied slot shifts the remainder into the next
  free slot, preserving the sorted order of the run.  That makes lookups
  O(run length) instead of O(table size).
* ``load_factor`` is exposed because callers frequently want to size a filter
  from an expected cardinality.  The filter never resizes implicitly; the
  caller decides when to grow, which keeps the data structure predictable.
"""

from __future__ import annotations

import hashlib
from typing import Iterable, Iterator, Optional

__all__ = ["QuotientFilter"]

# Sentinel used to mark an empty slot.  Remainders are stored as Python ints
# in the range [0, 2**remainder_bits), so a negative value is unambiguous.
_EMPTY = -1


def _hash_to_int(key: bytes, salt: bytes) -> int:
    """Return a stable integer hash for *key*.

    ``hashlib`` is used instead of the built-in ``hash`` because the built-in
    is salted per process and would make membership queries non-deterministic
    across runs.  A stable hash is a hard requirement for a persisted or
    replicated filter.
    """
    digest = hashlib.blake2b(key, digest_size=8, person=salt).digest()
    return int.from_bytes(digest, "big")


class QuotientFilter:
    """A quotient filter over byte-string keys.

    Parameters
    ----------
    capacity:
        Number of slots in the filter.  Must be a power of two so the quotient
        can be extracted with a mask instead of a division.
    remainder_bits:
        Number of low bits of each hash stored in a slot.  Must be at least 1
        and at most 62.  Larger values reduce false positives at the cost of
        memory.
    salt:
        Optional per-filter salt mixed into the hash.  Two filters with
        different salts will not agree on membership, which is useful when
        isolating independent datasets.
    """

    __slots__ = ("_capacity", "_remainder_bits", "_mask", "_slots", "_salt", "_size")

    def __init__(self, capacity: int, remainder_bits: int = 8, salt: bytes = b"") -> None:
        if capacity <= 0:
            raise ValueError("capacity must be positive")
        if capacity & (capacity - 1) != 0:
            raise ValueError("capacity must be a power of two")
        if remainder_bits < 1 or remainder_bits > 62:
            raise ValueError("remainder_bits must be in [1, 62]")
        self._capacity = capacity
        self._remainder_bits = remainder_bits
        self._mask = (1 << remainder_bits) - 1
        self._slots: list[int] = [_EMPTY] * capacity
        self._salt = salt
        self._size = 0

    # -- introspection ---------------------------------------------------

    @property
    def capacity(self) -> int:
        """Number of slots available before the filter is full."""
        return self._capacity

    @property
    def remainder_bits(self) -> int:
        """Width of the fingerprint stored in each slot."""
        return self._remainder_bits

    @property
    def size(self) -> int:
        """Number of distinct keys currently stored."""
        return self._size

    @property
    def load_factor(self) -> float:
        """Fraction of slots that are occupied, in ``[0.0, 1.0]``."""
        return self._size / self._capacity

    def __len__(self) -> int:
        return self._size

    def __contains__(self, key: bytes) -> bool:
        return self.contains(key)

    def __iter__(self) -> Iterator[bytes]:
        # We cannot reconstruct original keys from fingerprints, so iteration
        # is not supported.  Raising here is better than yielding hashes that
        # callers might mistake for keys.
        raise TypeError("QuotientFilter does not store keys and cannot be iterated")

    # -- hashing helpers -------------------------------------------------

    def _split(self, key: bytes) -> tuple[int, int]:
        """Return ``(quotient, remainder)`` for *key*."""
        h = _hash_to_int(key, self._salt)
        quotient = (h >> self._remainder_bits) & (self._capacity - 1)
        remainder = h & self._mask
        return quotient, remainder

    def _probe(self, quotient: int, remainder: int) -> Optional[int]:
        """Return the slot index holding ``(quotient, remainder)`` or None.

        The scan walks forward from *quotient* until it finds the fingerprint
        or hits an empty slot.  Because runs are kept sorted by remainder, an
        empty slot terminates the search for that quotient bucket.
        """
        idx = quotient
        for _ in range(self._capacity):
            slot = self._slots[idx]
            if slot == _EMPTY:
                return None
            if slot == remainder:
                return idx
            idx = (idx + 1) & (self._capacity - 1)
        return None

    # -- public API ------------------------------------------------------

    def add(self, key: bytes) -> bool:
        """Insert *key* and return ``True`` if it was newly added.

        Returns ``False`` when the key is already present.  Raises
        :class:`OverflowError` when the filter is full; callers should grow
        the filter rather than evicting entries, because eviction would make
        membership answers depend on insertion order.
        """
        if not isinstance(key, (bytes, bytearray, memoryview)):
            raise TypeError("key must be bytes-like")
        key = bytes(key)
        quotient, remainder = self._split(key)
        if self._probe(quotient, remainder) is not None:
            return False
        if self._size >= self._capacity:
            raise OverflowError("quotient filter is full")
        self._insert_at(quotient, remainder)
        self._size += 1
        return True

    def _insert_at(self, quotient: int, remainder: int) -> None:
        """Insert ``(quotient, remainder)`` into the slot array.

        The insertion shifts any remainder that belongs after the new one one
        slot to the right, preserving sorted order within the run.
        """
        idx = quotient
        current = remainder
        for _ in range(self._capacity):
            slot = self._slots[idx]
            if slot == _EMPTY:
                self._slots[idx] = current
                return
            if slot > current:
                # Swap so the smaller remainder stays behind and the larger
                # one continues moving forward.
                self._slots[idx], current = current, slot
            elif slot == current:
                # Duplicate fingerprint in the same bucket: the caller already
                # checked membership, so this can only happen on a hash
                # collision.  Keep the existing entry and stop.
                return
            idx = (idx + 1) & (self._capacity - 1)
        raise OverflowError("quotient filter is full")

    def contains(self, key: bytes) -> bool:
        """Return ``True`` if *key* is probably in the filter.

        A ``True`` result may be a false positive; a ``False`` result is
        always correct.  The probability of a false positive grows with the
        load factor, so callers that care about precision should keep the
        filter below roughly 0.75 occupancy.
        """
        if not isinstance(key, (bytes, bytearray, memoryview)):
            raise TypeError("key must be bytes-like")
        key = bytes(key)
        quotient, remainder = self._split(key)
        return self._probe(quotient, remainder) is not None

    def update(self, keys: Iterable[bytes]) -> int:
        """Add every key in *keys* and return the number of new entries."""
        added = 0
        for key in keys:
            if self.add(key):
                added += 1
        return added

    def clear(self) -> None:
        """Remove every entry, leaving the filter empty and reusable."""
        for i in range(self._capacity):
            self._slots[i] = _EMPTY
        self._size = 0

    def false_positive_rate(self) -> float:
        """Estimate the current false-positive probability.

        The estimate is ``load_factor ** (remainder_bits + 1)``.  It is a
        heuristic, not a guarantee, but it tracks the observed behaviour well
        enough to guide sizing decisions.
        """
        return self.load_factor ** (self._remainder_bits + 1)

    def __repr__(self) -> str:
        return (
            f"QuotientFilter(capacity={self._capacity}, "
            f"remainder_bits={self._remainder_bits}, size={self._size})"
        )
