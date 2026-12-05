# quotient_filter_kit

A quotient filter that stores fingerprints of byte-string keys and answers
membership queries against the current load factor.

```python
from quotient_filter_kit import QuotientFilter

qf = QuotientFilter(capacity=1024, remainder_bits=10)
qf.add(b"user:42")
assert qf.contains(b"user:42")
assert not qf.contains(b"user:43")
print(qf.size, qf.load_factor)
```

The exported name is `QuotientFilter`. Its constructor takes `capacity` (a
power of two), `remainder_bits` (1 to 62), and an optional `salt`. The methods
are `add`, `contains`, `update`, `clear`, `false_positive_rate`, plus the
`capacity`, `remainder_bits`, `size`, and `load_factor` properties.

## Why this exists

A Bloom filter answers membership queries with a bit array, but it cannot tell
you how full it is in a way that maps cleanly onto false-positive probability,
and it cannot report a stable size. A quotient filter stores one fingerprint
per slot, so `size` is exact, `load_factor` is exact, and the false-positive
estimate follows directly from occupancy. The trade-off is that a quotient
filter is more expensive to insert into: collisions shift remainders along a
run, so insertion is O(run length) rather than O(1). For read-heavy workloads
where you want an honest occupancy signal, that is the right trade.

## The edge you will hit

The filter does not resize itself. When it is full, `add` raises
`OverflowError` rather than evicting or growing, because eviction would make
membership answers depend on insertion order. Size the filter from your
expected cardinality and keep the load factor below about 0.75; the
`false_positive_rate` method uses `load_factor ** (remainder_bits + 1)` as a
heuristic for that decision.

Two filters with different `salt` values will not agree on membership. That is
intentional, but it means a filter cannot be shared across processes unless the
salt is shared too.

## Performance

The window keeps a bounded buffer, so `push` is constant time and memory does not
grow with the length of the stream. `peak` and `trough` are linear in the window
size, which is the trade that keeps `push` cheap.

