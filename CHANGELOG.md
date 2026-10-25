# Changelog

Every published version, newest first.  This file is on the publish
allow-list, so it travels with the package: it is the only thing a
consumer deciding whether to upgrade can read.

## 0.0.3 — 2026-10-25

A file that names a sibling module's type, function or constant has the `use` line for that module (E2033, E2003), and the two illustrations in the README are fenced as illustrations.  No signature changed.

## 0.0.2 — 2026-09-12

### Changed — The README is rewritten in plain technical-writer prose; no signature changed.

## 0.0.1 — 2026-09-11

The **interface**, before anyone implements it.  Every signature, every
type and every effect row is published; every body is `todo()`, and the
release is stamped `NOT IMPLEMENTED — interface only`.  Adding this
package works and calling it panics.

- Nine modules.  `zstddec` is the feed-and-drain decoder, `zstdenc` the
  encoder, `zstdframe` the frame and block headers, `zstdlit` the
  literals section, `zstdfse` the entropy tables, `zstdseq` the
  sequences and the window, `zstddict` the dictionary, `zstdxxh` XXH64,
  and `zstderror` the fault.
- **Decoder first**, which is the row on the grid taken literally: the
  decode path is complete to the section level, and the encoder is
  declared with its scope written into the module header rather than
  implied by its signatures.
- **The window is the caller's budget.**  A frame header can ask for
  3.75 GiB, so the demand crosses the interface before anything is
  allocated: `zstddec.decoder()` starts at the 8 MiB RFC 8878
  § 3.1.1.1.2 says a decoder should support, and a frame that wants more
  is `ZstWindowTooLarge` carrying both numbers rather than a failed
  allocation.  `with_limit` is a separate bound on the output.
- **A file is a sequence of frames**, skippable ones included, and the
  decoder passes over them rather than refusing them —
  `last_skippable` keeps the most recent one's tag and content, because
  the seek table that makes a large archive addressable lives there.
- **A fault names three places**, not one: which frame, which block and
  which byte.  A Zstandard file has all three and a decoder that
  reported only the offset would send a person bisecting an archive by
  hand.
- **XXH64 is a module here, not a dependency**, because no xxhash
  package exists on the registry.  It is prefixed `Zst` so that
  lz4-nv's XXH32 and this one can be in a program together; the lane
  report asks for an `xxhash-nv` row so they can collapse into one.
- **bitstream-nv is taken for the reads it covers and named for the one
  it does not.**  § 4.1.1's FSE table description is a forward,
  low-bits-first stream, so `zstdfse.read_table_description` takes and
  answers a `BitReader`.  The sequence and literal streams are read
  backward and `BitOrder` has no such variant, so those reads stay
  below the public surface and no second bit reader is declared — the
  README says exactly what widening would change it.
- `tests/` holds thirty-three API tests across three files, every one
  red.  The values asserted are read off RFC 8878's own tables and off
  XXH64's published vectors; the reference decode corpus becomes a
  generated run beside them when the bodies land.
