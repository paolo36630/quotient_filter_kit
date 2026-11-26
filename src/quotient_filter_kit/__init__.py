"""Quotient filter kit: a compact approximate membership structure.

This package exposes :class:`QuotientFilter`, a quotient filter that stores
fingerprints of hashed keys in a single flat array.  Queries are answered
against the current load factor, so a filter that has grown dense reports
more false positives rather than silently corrupting its own state.
"""

from .core import QuotientFilter

__all__ = ["QuotientFilter"]
