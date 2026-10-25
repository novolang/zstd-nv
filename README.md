# zstd-nv

Zstandard is a lossless compression format, specified in
[RFC 8878](https://www.rfc-editor.org/rfc/rfc8878). It compresses about as small
as gzip's best settings while decompressing several times faster. This package
reads and writes it in novo-lang, and performs no input or output itself.

**Status: NOT IMPLEMENTED — interface only.** Every function is declared with
its full signature, but every body is a `todo()` that panics when called. The
package is published so its design can be reviewed and depended on before it is
implemented. Version 0.1.0 will be the first working release.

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
use zstddec

fn main() [io]
    match zstddec.decompress(bytes.from_hex("28b52ffd200001 0000") ?? bytes.zeros(0))
        Err(f) => println(f.message())
        Ok(b)  => println("${bytes.len(b)} byte(s)")
                  // : 0 byte(s)
```

Build and test with:

```
novo pkg build                  # type- and effect-check the package
novo test --isolate tests/zstddec_tests.nv
```

Today `novo test` fails on purpose: every assertion reaches
`not implemented: zstd-nv.<module>.<fn>`.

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
   Only a successful `finish` says the content was what the encoder wrote. A
   caller who cannot tolerate that uses `zstddec.decompress`, which buffers.
3. **You decide the window size, not the file.** A frame header can ask for up
   to 3.75 GiB, and there is no decoding with less history than it asks for.
   `zstddec.decoder()` starts at 8 MiB, the size RFC 8878 section 3.1.1.1.2 says
   a decoder should support. A frame that asks for more is
   `ZstWindowTooLarge(wanted, allowed)`, carrying both numbers, so a caller can
   raise the limit deliberately and retry. `zstddec.with_window_limit` raises
   it.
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
   frame are accepted. Turning it on makes them `ZstTrailingBytes`.
8. **Every public type and variant in this package starts `Zst`.** Type and
   variant names are unique across a whole program, dependencies included, so
   two packages that both declared `Frame` could not be used together. `Frame`,
   `Block`, `Window`, `Sequence` and `Error` are all names another package will
   want, so this one takes none of them. It is also why the faults are
   `ZstTruncatedFrame` and `ZstChecksumMismatch` rather than the short nouns.

Every fault carries a `ZstWhere`: which frame, which block, and the byte offset.
The fault kinds are `ZstBadMagic`, `ZstReservedBitSet`, `ZstWindowTooLarge`,
`ZstContentSizeMismatch`, `ZstReservedBlockType`, `ZstBlockTooLarge`,
`ZstBadLiteralsHeader`, `ZstBadHuffmanTable`, `ZstNoPreviousHuffmanTable`,
`ZstAccuracyLogTooLarge`, `ZstBadNormalizedCounts`, `ZstNoPreviousFseTable`,
`ZstOffsetTooLarge`, `ZstZeroOffset`, `ZstLiteralsNotConsumed`,
`ZstChecksumMismatch`, `ZstDictionaryMissing`, `ZstBadDictionary`,
`ZstTruncatedFrame`, `ZstTrailingBytes`, `ZstSourceFailed`, `ZstBadParameter`
and `ZstUnsupported`.

## What the encoder does

The decoder has an oracle: RFC 8878 says what a frame means, and the reference
implementation's corpus says whether this one agrees. An encoder has no such
target. Any frame the reference decoder reads is a *correct* frame; whether it
is a *good* one is a question about ratio, which the reference encoder answers
with about forty thousand lines this package does not reproduce.

The promise is therefore bounded, and the bounds are in the signatures.

| | |
| --- | --- |
| Threads | one. Nothing in this package spawns anything. |
| Match finder | one greedy hash chain: hash three bytes, walk, take the first match long enough. Not lazy, not optimal-parsing, and no repeated-offset search. |
| Block splitting | fixed-size blocks, set with `with_block_size`. No content-aware splitting. |
| Entropy coding | Huffman literals and FSE sequences, using the predefined distributions unless the block's own statistics clearly beat them. |
| Window | never above 8 MiB, even at level 22, so every conforming decoder can read what this writes. |

`ZstLevel` runs from 1 to 22 because that is what every caller and every wire
format expects. It changes the window size, the hash table size and how far
along a chain the matcher walks. It does not switch match finders, because there
is only one. A caller asking for level 19 gets a valid frame that is measurably
larger than the reference encoder's level 19.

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

- **A backward bit reader in the public interface.** The three sequence streams
  and the Huffman-coded literals are read backward, from the last byte of their
  section down past a sentinel one-bit. The bit-reader package this one depends
  on reads forward, low bits first, which is exactly what RFC 8878
  section 4.1.1's table description needs, and `zstdfse.read_table_description`
  takes and answers its reader. The backward reads stay below this package's
  public surface: `zstdseq.decode_sequences` takes bytes and answers sequences,
  and `zstdlit.decode` takes bytes and answers literals. No second bit reader is
  declared here. When the dependency grows a backward order and a constructor
  that starts at the end of a byte range, those two functions gain a
  reader-in-reader-out form beside the whole-section one, and nothing about this
  package's shape changes.
- **A build for a microcontroller with no heap allocator.** A Zstandard window
  is 1 KiB at the format's minimum and 8 MiB at the size a decoder is expected
  to manage, and the literals buffer is another 128 KiB per block. That is not a
  small device's memory.
- **A cyclic redundancy check.** Zstandard specifies XXH64, and a CRC is a
  different family chosen for different reasons.
- **More than one remembered skippable frame.**
- **A lazy or optimal-parsing match finder.** See "What the encoder does".

## Related packages

- bitstream-nv supplies the forward, low-bit-first reader that
  `zstdfse.read_table_description` uses. It is the only dependency.
- [xxhash-nv](https://novo-lang.org/packages/xxhash-nv) publishes XXH32 and
  XXH64. `zstdxxh` here is a private XXH64 written because no such package
  existed when this one was designed, and it can be replaced by that dependency.
- [lz4-nv](https://novo-lang.org/packages/lz4-nv) is the fast compressor on the
  registry that does build for a microcontroller, and it makes that claim for a
  bootloader.
- [flate-nv](https://novo-lang.org/packages/flate-nv) is DEFLATE, gzip and zlib.

## The reference implementation

[zstd](https://github.com/facebook/zstd), with RFC 8878 as its format
specification. The reference decode corpus is the oracle: when the bodies land,
every frame in it is decoded and its decoded size and checksum compared, as a
generated run beside the three suites in `tests/`.

## Implementation status

Every function is a `todo()`. Every type is declared.

| Module | Implemented |
| --- | --- |
| `zstddec` — `ZstDecoder`, `ZstSkippable` and their twenty functions | no |
| `zstdenc` — `ZstLevel`, `ZstEncoder` and their nineteen functions | no |
| `zstdframe` — `ZstFrameKind`, `ZstFrameHeader`, `ZstBlockKind`, `ZstBlockHeader` and their eighteen functions | no |
| `zstdlit` — `ZstLiteralsKind`, `ZstLiteralsHeader`, `ZstHufWeights`, `ZstHufRead`, `ZstHufTable`, `ZstLiterals` and their thirteen functions | no |
| `zstdfse` — `ZstSeqStream`, `ZstFseMode`, `ZstSeqModes`, `ZstFseTable`, `ZstFseRead`, `ZstFseStep`, `ZstSeqTables`, `ZstSeqCount` and their eighteen functions | no |
| `zstdseq` — `ZstSequence`, `ZstOffsetHistory`, `ZstOffsetResolved`, `ZstWindow`, `ZstExecuted`, `ZstSequences` and their seventeen functions | no |
| `zstddict` — `ZstDict` and its six functions | no |
| `zstdxxh` — `ZstXxh64` and its seven functions | no |
| `zstderror` — `ZstWhere`, `ZstFaultKind`, `ZstFault` and their six functions | no |

## Licence

Apache-2.0. See `LICENSE`.
