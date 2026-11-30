# Changelog

Every published version, newest first.  This file is on the publish
allow-list, so it travels with the package: it is the only thing a
consumer deciding whether to upgrade can read.

## 0.1.2 — 2026-11-30

- A match in a compressed block may reach into a raw block or a
  run-length block before it.  The decoder wrote the bytes of such a
  block into its window without advancing the window's write position
  or its count of produced bytes, so the next compressed block either
  failed with `offset-too-large` or copied from the wrong place.
  `zstd` 1.5.7 writes this shape for incompressible data followed by data
  that repeats it; an archive of random bytes and text, compressed at
  level 3, was refused part-way through.  The suite holds a 22-byte
  and a 37-byte frame of the shape, cut down from the reference tool's
  output.

## 0.1.1 — 2026-11-03

This release requires novo 0.23.0 or later.

## 0.1.0 — 2026-10-29

The first implementation of the interface published as 0.0.1 to 0.0.4.
Every function has a body, the package is `experimental`, and
`novo test` measures every line under `src/` as covered, apart from six
lines excused in place with their reasons.

- The decoder reads what the reference tool writes.  `tests/vectors.py`
  makes 18 frames with `zstd` 1.5 across levels 1 to 19, window logs 10
  to 27, streamed and file input, with and without a checksum, and the
  suite decodes each whole and in chunks of 1, 7 and 1000 bytes.  The
  hash of each input is computed by an XXH64 written separately in the
  script.  Two dictionary rows use a dictionary the reference tool
  trained.
- The encoder writes frames the reference decoder reads.
  `tests/encoder.py` decodes the 16 pinned frames with `zstd -d`
  (with `-D` for the dictionary rows) and compares them with their
  inputs before it writes the table.  The encoder writes raw literals
  and the predefined sequence tables, so a text frame comes out at about
  two thirds of the size the reference tool gives at level 3.
- `tests/hostile.py` builds 47 frames that are wrong in one named way,
  each with the fault kind the decoder must answer, and the suite feeds
  every prefix and every single-byte change of a good frame.
- The window is allocated as the frame produces content.  A frame that
  declares a 128 MiB window costs 4 KiB until it writes more.

Changes to the interface, all of them additions or narrowings:

- `ZstFaultKind` has a new variant, `ZstBadBitstream(section: Str)`,
  for a backward stream whose closing bit is missing or whose bits are
  not all used.
- `zstdseq.execute` and `zstdseq.emit_literals` take the window as
  `var w`, and `ZstWindow.data` is a `var` field: the ring is written in
  place and the window answered is the one to use next.  The window
  `zstdseq.window` makes starts at 4 KiB and grows to `size`, and a
  `size` under 1 KiB is raised to it instead of being refused.
- `ZstDecoder` and `ZstEncoder` carry the fields the machines need
  between calls (`pending`, the entropy state, `history`, `hash`).
  Code that builds either by writing the struct literal must add them.
- `zstdfse.table_for` answers `None` for the run-length mode as well as
  the FSE-compressed one, because both tables are in the bytes.
- `zstdfse.build` accepts any accuracy log from 0 up to the stream's
  maximum, not only 5 and up, and refuses counts whose walk does not
  close.
- New functions: `zstdfse.read_bounded` and `zstdfse.build_bounded`
  (the table description and table build with the bounds the caller
  names, used for the Huffman weights), `zstdfse.count_field`,
  `zstdlit.raw_header`, and the module `zstdrev` for backward streams.
- `zstdframe.header_length` answers 6 to 18, not 5 to 18: a header has
  at least a descriptor and one more byte.
- The dependency is `bitstream-nv ^0.1.0`.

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
