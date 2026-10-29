# zstd-nv

Zstandard is a lossless compression format, specified in
[RFC 8878](https://www.rfc-editor.org/rfc/rfc8878). It compresses about as small
as gzip's best settings while decompressing several times faster. This package
reads and writes it in novo-lang, and performs no input or output itself.

## What Zstandard is

A Zstandard **file** is one or more *frames*, back to back (RFC 8878
section 3.1). Two kinds may be interleaved: Zstandard frames, and *skippable
frames* that a decoder is required to pass over. A long `.zst` usually has a
skippable seek table in front of it.

A **frame** has a magic number, a header, a sequence of blocks, and an optional
four-byte content checksum. The header's *window descriptor* says how much
history the decoder must keep in order to resolve the frame's back-references.

A **block** is stored, run-length encoded, or compressed. A compressed block has
two parts.

- **The literals section** holds the bytes that are not copied from earlier in
  the output. It comes in four modes: raw, a single repeated byte, Huffman-coded
  with a tree the block carries, or Huffman-coded with the previous block's
  tree.
- **The sequences section** holds triples of (literal length, match length,
  offset). Each says "emit this many literals, then copy this many bytes from
  this far back". The three streams are encoded with *finite state entropy*
  (FSE), a table-driven arithmetic-like coder whose tables are described by
  normalised symbol counts.

An offset value of 1, 2 or 3 does not mean a distance: it selects one of the
three most recently used offsets. That is the *repeated offset* rule, and it is
where a lot of Zstandard's ratio comes from.

| Value | Size |
| --- | --- |
| Smallest window the format permits | 1 KiB |
| Window a decoder is expected to support | 8 MiB (RFC 8878 section 3.1.1.1.2) |
| Largest window the format can ask for | 3.75 GiB |
| Largest block | 128 KiB |
| Content checksum | 4 bytes, the low half of an XXH64 |

## Install

```
novo pkg add zstd-nv
```

## Example

```novo
use std.bytes
use zstdenc
use zstddec

fn main() [io]
    let text = bytes.from_str("hello, hello, hello, hello hello hello world")
    match zstdenc.compress(text, zstdenc.balanced())
        Err(f) => println(f.message())
        Ok(frame) =>
            println("${bytes.len(frame)} bytes")
            // : 33 bytes
            match zstddec.decompress(frame)
                Err(f) => println(f.message())
                Ok(back) => println(bytes.to_str(back))
                // : hello, hello, hello, hello hello hello world
```

Build and test with:

```
novo pkg build                  # type- and effect-check the package
novo test                       # the suites under tests/
bash tests/coverage.sh          # line coverage of src/
```

## What the package contains

| Module | Contents |
| --- | --- |
| `zstddec` | The decoder: `feed` and `finish`, the two limits, dictionaries, the one-shot `decompress`, `read_all` over a stream you supply, and the frame accessors. |
| `zstdenc` | The encoder: the level, `push` and `close`, the one-shot `compress`, `compress_bound`, and skippable frames. |
| `zstdframe` | The frame and block headers as values: the magic numbers, the descriptor bits, the window formula, the three block kinds. |
| `zstdlit` | The literals section: its header, the four modes, the Huffman weight encoding and the tree built from it. |
| `zstdfse` | The FSE tables: the three streams, the four table modes, the predefined distributions, the table description reader and the table builder. |
| `zstdseq` | The sequences: the code-to-baseline tables, the repeated-offset history, the window, and executing a sequence against it. |
| `zstddict` | Dictionaries: the container format, the raw-content form, and the identifier. |
| `zstdxxh` | XXH64, which the content checksum uses. |
| `zstdrev` | Reading a bit stream backward, which the Huffman literals and the sequences need. |
| `zstderror` | `ZstFault` with the position it happened at, and the two questions `is_incomplete` and `is_corrupt`. |

No function in this package opens a file, reads a clock or waits for anything.
The one function that meets a stream charges its caller rather than declaring an
effect of its own:

```novo ignore
pub fn read_all<S: Read[e]>(src: S) -> Result<Bytes, ZstFault> [e]
```

A file charges `[io]`; an in-memory buffer charges nothing.

## How to choose an entry point

**You have a whole `.zst` in memory: `zstddec.decompress`.** It buffers, so its
`Ok` means the content checksum verified.

**The bytes arrive in pieces: `zstddec.decoder`, `feed` and `finish`.**

```novo ignore
var d = zstddec.decoder()
let (d2, out) = zstddec.feed(d, chunk)      // as many times as you like
let tail = zstddec.finish(d2)!              // once, at end of stream
```

A chunk may split anything, and the decoder carries what it could not finish
into the next call. `feed` answers a new decoder rather than modifying one.

**You want to know what a file will cost before decoding it:
`zstddec.frame_header_of` and `zstdframe.window_size_of`.** Both read the header
alone.

**You are producing a `.zst`: `zstdenc`.** `compress` for a whole buffer;
`encoder`, `push` and `close` to stream. Read "What the encoder does" first.

## The rules a user needs

1. **`feed` returns no `Result`, and the failure is sticky.** A corrupt block at
   byte 40000 should not throw away the 39999 bytes before it, so the output
   comes back, the decoder is left failed, and `zstddec.error` is what asks why.
   The failure sticks because a compressed block inherits its entropy tables
   from the block before it, so a decoder that lost one block has lost the
   tables every later block might reference.
2. **Bytes a `feed` returned are not yet known to be correct.** The content
   checksum is in the trailer, so a streaming decoder cannot verify as it goes.
   A checksum that does not match is recorded when the trailer arrives, and
   only a decoder that `zstddec.error` and `zstddec.finish` both pass has
   produced the content the encoder wrote. A caller who cannot tolerate that
   uses `zstddec.decompress`, which buffers.
3. **You decide the window size, not the file.** A frame header can ask for up
   to 3.75 GiB, and there is no decoding with less history than it asks for.
   `zstddec.decoder()` starts at 8 MiB, the size RFC 8878 section 3.1.1.1.2 says
   a decoder should support. A frame that asks for more is
   `ZstWindowTooLarge(wanted, allowed)`, carrying both numbers, so a caller can
   raise the limit deliberately and retry. `zstddec.with_window_limit` raises
   it. The window is allocated as the frame produces content.
4. **The output limit is a second, separate bound.** A frame can decompress to
   far more than it declares. `zstddec.with_limit` sets that bound, and it is
   unbounded by default.
5. **`ZstWindowTooLarge` is not corruption.** `zstderror.is_corrupt` answers
   false for it: a frame that wants 16 MiB from a caller who allowed 8 is a
   perfectly good frame meeting a perfectly good policy.
6. **A decoder must read every frame in the file, including skippable ones.** A
   reader that stopped after the first, or refused the second magic number,
   would refuse files the format calls valid. `zstddec.frames_done` counts what
   has finished, and `zstddec.last_skippable` keeps the most recent skippable
   frame's tag and content rather than discarding it. That is what makes the
   seek-table convention usable: the frame that makes a 40 GiB archive randomly
   addressable is a skippable frame with tag 14.
7. **`zstddec.with_strict` is off by default**, so trailing bytes after the last
   frame are accepted. Turning it on accepts one Zstandard frame, optionally
   after skippable frames, and makes every byte after it `ZstTrailingBytes`.
8. **A dictionary is supplied by the caller.** A frame names the identifier of
   the dictionary it was compressed with, and the decoder does not look one up.
   `zstddec.with_dictionary` takes it before the first `feed`. A frame whose
   blocks are all raw or run-length decodes without it; the first compressed
   block of a frame that names a dictionary the caller did not supply is
   `ZstDictionaryMissing`.
9. **Every public type and variant in this package starts `Zst`.** Type and
   variant names are unique across a whole program, dependencies included, so
   two packages that both declared `Frame` could not be used together. `Frame`,
   `Block`, `Window`, `Sequence` and `Error` are all names another package will
   want, so this one takes none of them.

Every fault carries a `ZstWhere`: which frame, which block, and the byte offset.
The fault kinds are `ZstBadMagic`, `ZstReservedBitSet`, `ZstWindowTooLarge`,
`ZstContentSizeMismatch`, `ZstReservedBlockType`, `ZstBlockTooLarge`,
`ZstBadLiteralsHeader`, `ZstBadHuffmanTable`, `ZstNoPreviousHuffmanTable`,
`ZstAccuracyLogTooLarge`, `ZstBadNormalizedCounts`, `ZstNoPreviousFseTable`,
`ZstOffsetTooLarge`, `ZstZeroOffset`, `ZstLiteralsNotConsumed`,
`ZstChecksumMismatch`, `ZstDictionaryMissing`, `ZstBadDictionary`,
`ZstTruncatedFrame`, `ZstTrailingBytes`, `ZstSourceFailed`, `ZstBadParameter`,
`ZstUnsupported` and `ZstBadBitstream`.

## What the encoder does

Any frame the reference decoder reads is a correct frame. Whether it is a small
one depends on the match finder and the entropy coding, which the reference
encoder spends tens of thousands of lines on. This encoder is deliberately
simple, and the table says where.

| | |
| --- | --- |
| Threads | One. Nothing in this package starts a task. |
| Match finder | A greedy hash chain over four-byte hashes. It takes the longest match among the first few candidates and does not search for repeated offsets. |
| Block splitting | Fixed-size blocks, set with `with_block_size`. No content-aware splitting. |
| Block types | A block whose bytes are all equal is written as a run. A block that does not shrink is written raw. |
| Entropy coding | Literals are stored raw. Sequences use the three predefined distributions of RFC 8878 section 3.1.1.3.2.2. No Huffman table or FSE table is written. |
| Window | 512 KiB at level 1, up to 8 MiB at level 22, never above 8 MiB, so every conforming decoder can read what this writes. |
| Dictionary | The dictionary's content is history the matches may reach. Its tables are not used. |

`ZstLevel` runs from 1 to 22 because that is what every caller and every wire
format expects. It changes the window size, the hash table size and how many
candidates a match search walks. It does not switch match finders, because there
is only one. On word text of 3000 bytes the frame is about 1.5 times the size the
reference tool gives at the same level: 1209 bytes against 790 at level 3, and
980 against 677 at level 19.

## What is specification and what is this package's choice

**RFC 8878, and binding on this package:** every magic number, the frame
header's bit layout and field-size rules, the window formula, the block header,
the four literals modes, the Huffman weight encoding, the FSE table description
and the state-spreading rule, the literal-length and match-length code tables,
the repeated-offset rule, the dictionary container, and the content checksum.
Each is checked against the section named in its documentation comment.

**This package's own choices:** the 8 MiB default window limit and the unbounded
default output limit; `zstddec.with_strict` being off by default; `ZstLevel`
refusing 0 where the reference *tool* treats `-0` as "the default"; the
encoder's mapping from level to parameters; and keeping only the most recent
skippable frame.

## What is not included

- **A build for a microcontroller with no heap allocator.** A Zstandard window
  is 1 KiB at the format's minimum and 8 MiB at the size a decoder is expected
  to manage, and the literals buffer is another 128 KiB per block. That is not a
  small device's memory.
- **A cyclic redundancy check.** Zstandard specifies XXH64, and a CRC is a
  different family chosen for different reasons.
- **More than one remembered skippable frame.**
- **A lazy or optimal-parsing match finder, or Huffman-coded literals in the
  encoder.** See "What the encoder does".

## Related packages

- bitstream-nv supplies the forward, low-bit-first reader that
  `zstdfse.read_table_description` uses. It is the only dependency.
- [xxhash-nv](https://novo-lang.org/packages/xxhash-nv) publishes XXH32 and
  XXH64. `zstdxxh` here is a private XXH64 that can be replaced by that
  dependency.
- [lz4-nv](https://novo-lang.org/packages/lz4-nv) is the fast compressor on the
  registry that builds for a microcontroller.
- [flate-nv](https://novo-lang.org/packages/flate-nv) is DEFLATE, gzip and zlib.

## Tests

The reference implementation is [zstd](https://github.com/facebook/zstd), with
RFC 8878 as its format specification. These suites check the package against it.

| Suite | What it asserts |
| --- | --- |
| `vectors_tests.nv` | Frames the reference tool wrote decode to their input, whole and in chunks of 1, 7 and 1000 bytes. The input's length and XXH64 come from an independent implementation. |
| `zstdenc_tests.nv` | Frames this encoder wrote are accepted by `zstd -d` and decode to their input, and the encoder still writes those bytes. Round trips cover sizes, levels, block sizes and chunking. |
| `hostile_tests.nv` | Frames built to be wrong in one way each get the named fault, and no prefix or single-byte change of a good frame stops the decoder. |
| `units_tests.nv`, `zstdframe_tests.nv`, `zstdentropy_tests.nv`, `zstddec_tests.nv` | The code tables, header formats, fault names and decoder contract, with values read off RFC 8878. |

`tests/vectors.py`, `tests/encoder.py` and `tests/hostile.py` regenerate three of
the suites and need `zstd` on the path. `tests/coverage.sh` measures line
coverage of `src/`.

## Licence

Apache-2.0. See `LICENSE`.
