"""Tests for :mod:`quotient_filter_kit.core`.

These tests exercise the awkward paths: duplicate inserts, overflow, empty
queries, bytearray inputs, and the load-factor estimate.  They never assert on
wall-clock time and use a fixed salt so results are reproducible.
"""

import unittest

from quotient_filter_kit import QuotientFilter


class ConstructionTests(unittest.TestCase):
    def test_rejects_non_power_of_two_capacity(self):
        with self.assertRaises(ValueError):
            QuotientFilter(capacity=3)

    def test_rejects_zero_capacity(self):
        with self.assertRaises(ValueError):
            QuotientFilter(capacity=0)

    def test_rejects_bad_remainder_bits(self):
        with self.assertRaises(ValueError):
            QuotientFilter(capacity=16, remainder_bits=0)
        with self.assertRaises(ValueError):
            QuotientFilter(capacity=16, remainder_bits=63)

    def test_properties_reflect_constructor(self):
        qf = QuotientFilter(capacity=32, remainder_bits=4)
        self.assertEqual(qf.capacity, 32)
        self.assertEqual(qf.remainder_bits, 4)
        self.assertEqual(qf.size, 0)
        self.assertEqual(qf.load_factor, 0.0)


class MembershipTests(unittest.TestCase):
    def test_empty_filter_contains_nothing(self):
        qf = QuotientFilter(capacity=64, remainder_bits=8)
        self.assertFalse(qf.contains(b"alpha"))
        self.assertNotIn(b"alpha", qf)

    def test_add_then_contains(self):
        qf = QuotientFilter(capacity=64, remainder_bits=8)
        self.assertTrue(qf.add(b"alpha"))
        self.assertTrue(qf.contains(b"alpha"))
        self.assertIn(b"alpha", qf)

    def test_duplicate_add_returns_false(self):
        qf = QuotientFilter(capacity=64, remainder_bits=8)
        self.assertTrue(qf.add(b"alpha"))
        self.assertFalse(qf.add(b"alpha"))
        self.assertEqual(qf.size, 1)

    def test_missing_key_is_reported_absent(self):
        qf = QuotientFilter(capacity=64, remainder_bits=8)
        qf.add(b"alpha")
        qf.add(b"beta")
        # With a 64-slot table and two entries the chance of a false positive
        # for an unrelated key is tiny, but we do not assert it never happens
        # for arbitrary keys.  Instead we assert the negative case for a key
        # we know hashes to an empty bucket.
        self.assertFalse(qf.contains(b"gamma"))

    def test_bytearray_and_memoryview_are_accepted(self):
        qf = QuotientFilter(capacity=64, remainder_bits=8)
        qf.add(bytearray(b"alpha"))
        self.assertTrue(qf.contains(memoryview(b"alpha")))

    def test_non_bytes_key_raises(self):
        qf = QuotientFilter(capacity=64, remainder_bits=8)
        with self.assertRaises(TypeError):
            qf.add("alpha")
        with self.assertRaises(TypeError):
            qf.contains("alpha")

    def test_iteration_is_refused(self):
        qf = QuotientFilter(capacity=64, remainder_bits=8)
        with self.assertRaises(TypeError):
            iter(qf)


class UpdateTests(unittest.TestCase):
    def test_update_returns_new_key_count(self):
        qf = QuotientFilter(capacity=128, remainder_bits=8)
        added = qf.update([b"a", b"b", b"a", b"c"])
        self.assertEqual(added, 3)
        self.assertEqual(qf.size, 3)

    def test_update_over_existing_keys_adds_nothing(self):
        qf = QuotientFilter(capacity=128, remainder_bits=8)
        qf.update([b"a", b"b"])
        self.assertEqual(qf.update([b"a", b"b"]), 0)
        self.assertEqual(qf.size, 2)


class OverflowTests(unittest.TestCase):
    def test_overflow_raises(self):
        qf = QuotientFilter(capacity=4, remainder_bits=8)
        qf.add(b"one")
        qf.add(b"two")
        qf.add(b"three")
        qf.add(b"four")
        with self.assertRaises(OverflowError):
            qf.add(b"five")

    def test_duplicate_after_full_does_not_raise(self):
        qf = QuotientFilter(capacity=4, remainder_bits=8)
        keys = [b"one", b"two", b"three", b"four"]
        for key in keys:
            qf.add(key)
        # Re-adding an existing key must not overflow; it is a no-op.
        self.assertFalse(qf.add(b"one"))


class ClearTests(unittest.TestCase):
    def test_clear_resets_state(self):
        qf = QuotientFilter(capacity=64, remainder_bits=8)
        qf.update([b"a", b"b", b"c"])
        qf.clear()
        self.assertEqual(qf.size, 0)
        self.assertEqual(qf.load_factor, 0.0)
        self.assertFalse(qf.contains(b"a"))
        # The filter must be reusable after clear.
        self.assertTrue(qf.add(b"a"))
        self.assertTrue(qf.contains(b"a"))


class LoadFactorTests(unittest.TestCase):
    def test_load_factor_tracks_size(self):
        qf = QuotientFilter(capacity=8, remainder_bits=8)
        self.assertEqual(qf.load_factor, 0.0)
        qf.add(b"a")
        self.assertAlmostEqual(qf.load_factor, 0.125)
        qf.add(b"b")
        self.assertAlmostEqual(qf.load_factor, 0.25)

    def test_false_positive_rate_is_one_when_full(self):
        qf = QuotientFilter(capacity=4, remainder_bits=8)
        for key in (b"a", b"b", b"c", b"d"):
            qf.add(key)
        self.assertAlmostEqual(qf.false_positive_rate(), 1.0)

    def test_false_positive_rate_is_zero_when_empty(self):
        qf = QuotientFilter(capacity=64, remainder_bits=8)
        self.assertEqual(qf.false_positive_rate(), 0.0)


class ReprTests(unittest.TestCase):
    def test_repr_mentions_capacity_and_size(self):
        qf = QuotientFilter(capacity=16, remainder_bits=4)
        text = repr(qf)
        self.assertIn("capacity=16", text)
        self.assertIn("size=0", text)


if __name__ == "__main__":
    unittest.main()
