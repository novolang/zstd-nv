# zstd-nv

**Status: NOT IMPLEMENTED — interface only.**

Every public function below is published with its signature and its
effect row, and every body is `todo()`.  Installing this package works;
calling it panics with `not implemented`.

## What this is

RFC 8878 Zstandard, **decoded without performing anything**.  A frame
arrives as bytes the caller already holds, and this package turns them
into content: the frame header and its descriptor bits, the three block
types, the literals section in all four of its Huffman modes, the FSE
tables built from their normalised counts, the three sequence streams
executed against a window the caller sized, skippable frames passed
over, dictionaries supplied as a value, and the content checksum over
XXH64.

The encoder is here too, and it is scoped honestly rather than
implied — [see below](#what-the-encoder-will-and-will-not-do).

Nine modules.

| surface | module | reach for it when |
| --- | --- | --- |
| the **decoder** | `zstddec` | you have bytes and want content |
| the **encoder** | `zstdenc` | you have content and want a `.zst` |
| the **frame** | `zstdframe` | you are reading a header, a block header, or a skippable frame |
| the **literals** | `zstdlit` | you are looking inside a compressed block's first section |
| the **tables** | `zstdfse` | you are building or reading an FSE table |
| the **sequences** | `zstdseq` | you are executing matches against a window |
| the **dictionary** | `zstddict` | you are loading one, or matching its identifier |
| the **checksum** | `zstdxxh` | you want XXH64 on its own |
| the **faults** | `zstderror` | you are telling somebody why their frame did not decode |

## Adding it, and checking it

```bash
novo pkg add zstd-nv            # into your novo.toml
novo pkg build                  # type- and effect-check the package
novo test --isolate tests/zstddec_tests.nv
```

`novo test` is red today and that is the point of the release: every
assertion fails with `not implemented: zstd-nv.<module>.<fn>`.  They
turn green one at a time as bodies land.

## The one example that will work

```novo
use std.bytes
use zstddec

fn main() [io]
    match zstddec.decompress(bytes.from_hex("28b52ffd200001 0000") ?? bytes.zeros(0))
        Err(f) => println(f.message())
        Ok(b)  => println("${bytes.len(b)} byte(s)")
                  // : 0 byte(s)
```

## The load-bearing interface

`zstddec.feed` and `zstddec.finish` — a decoder the host pumps.

```novo norun:pseudo
var d = zstddec.decoder()
let (d2, out) = zstddec.feed(d, chunk)      // as many times as you like
let tail = zstddec.finish(d2)!              // once, at end of stream
```

A `core` package's budget is no effects at all, so it may not read a
file, a socket or standard input — and a compressed stream is exactly
what a caller wants to stream.  The two are reconciled by a
**feed-and-drain state machine**: the host holds the stream, hands this
package whatever bytes it has, and gets back the content those bytes
produced plus a decoder to hand the next chunk to.  A chunk may split
anything, and the decoder carries what it could not finish into the next
call.

`feed` answers a new decoder rather than mutating one, because
`[mutate]` is a host effect and this package has none.  It returns no
`Result`, because a corrupt block at byte 40,000 should not throw away
the 39,999 bytes before it — the output comes back, the decoder is left
failed, and `zstddec.error` is what asks why.  The failure is sticky: a
compressed block inherits its entropy tables from the block before it,
so a decoder that lost one block has lost the tables every later block
might reference.

**Bytes a `feed` returned are not yet known to be correct.**  The
content checksum is in the trailer, so a streaming decoder cannot verify
as it goes and must not pretend to.  Only a successful `finish` says the
content was what the encoder wrote.  A caller who cannot tolerate that
uses `zstddec.decompress`, which buffers.

`zstddec.read_all` is the same machine with the pump written once:

```novo norun:pseudo
pub fn read_all<S: Read[e]>(src: S) -> Result<Bytes, ZstFault> [e]
```

The bound binds `Read`'s effect parameter and the clause uses it
(SPEC § 5.6), so the row means "whatever the impl behind `S` supplies" —
`[io]` for a file, nothing for an in-memory buffer — and the package
stays `core`.

## The window is the caller's budget

This is the decision this package will not make for you, and it is the
one a reader should understand before the first `feed`.

A Zstandard frame header carries a `Window_Descriptor`, and it can ask
for a window of up to 3.75 GiB.  The decoder needs that much history to
resolve the frame's back-references; there is no decoding with less.  A
decoder that simply obeyed would be a decoder any file could make
exhaust a machine.

So the demand crosses the interface before anything is allocated:

- `zstdframe.window_size_of` and `zstddec.frame_header_of` answer what a
  frame wants, from its header alone.
- `zstddec.decoder()` starts at 8 MiB — the size RFC 8878 § 3.1.1.1.2
  says a decoder should support — and a frame that asks for more is
  `ZstWindowTooLarge` carrying **both** numbers, the demand and the
  budget, so a caller can raise the limit deliberately and retry.
- `zstddec.with_limit` is the separate second bound, on the OUTPUT,
  because a frame can also decompress to far more than it declares.

`ZstWindowTooLarge` is deliberately not "corrupt": `zstderror.is_corrupt`
answers false for it, because a frame that wants 16 MiB from a caller who
budgeted 8 is a perfectly good frame meeting a perfectly good policy.

## A file is a sequence of frames

§ 3.1 defines a Zstandard *file* as one or more frames back to back, of
two kinds that may be interleaved: Zstandard frames, and **skippable
frames** a decoder is required to pass over.  A reader that stopped
after the first, or refused the second magic number, would refuse files
the format calls valid — a long `.zst` usually has a skippable seek
table in front of it.

So this decoder reads all of them, `zstddec.frames_done` counts what has
been finished, and `zstddec.last_skippable` keeps the most recent
skippable frame's tag and content rather than discarding it.  That is
what makes the seek-table convention usable: the frame that makes a
40 GiB archive randomly addressable is a skippable frame with tag 14,
and a decoder that dropped it would make the archive unusable for the
purpose it was built for.

## What the encoder will and will not do

The decoder is a port with an oracle: RFC 8878 says what a frame means
and the reference implementation's decode corpus says whether this one
agrees.  An encoder has no such target — any frame the reference decoder
reads is a *correct* frame, and whether it is a *good* one is a question
about ratio, which the reference encoder answers with about forty
thousand lines this package is not going to reproduce.

So the promise is bounded, and it is bounded in the signature:

| | |
| --- | --- |
| one thread | no `[async]`, no cells; a `core` package could not spawn one |
| one match finder | a greedy hash chain — hash three bytes, walk, take the first long enough match.  Not lazy, not optimal-parsing, no repeat-offset search |
| one block rule | fixed-size blocks (`with_block_size`); no content-aware splitting |
| entropy | Huffman literals and FSE sequences, predefined distributions unless the block's own statistics clearly beat them |
| window | never above 8 MiB, even at level 22, so every conforming decoder can read what this writes |

`ZstLevel` is `1 ..= 22` because that is what every caller and every wire
format expects, and it changes the window log, the hash table size and
how far along a chain the matcher walks — it does **not** switch match
finders, because there is only one.  A caller asking for 19 gets a valid
frame that is measurably larger than the reference encoder's 19.

Shipping it anyway is the right trade because a tool that reads `.zst`
usually has to write one, and a frame that round-trips through the
reference decoder is worth having long before the ratio is competitive.
The grid's row says "decoder first"; this is what second looks like.

## What is the specification, and what is this package's choice

**RFC 8878, and binding**: every magic number, the frame header's bit
layout and field-size rules, the window formula, the block header, the
four literals modes, the Huffman weight encoding, the FSE table
description and the state-spreading rule, the literal-length and
match-length code tables, the repeated-offset rule, the dictionary
container, and the content checksum.  All of it is checked against the
sections named in the doc comments.

**This package's choice**: the 8 MiB default window limit and the
unbounded default output limit; `zstddec.with_strict` being off by
default; `ZstLevel` refusing 0 where the reference *tool* treats `-0` as
"the default"; the encoder's level-to-parameter mapping; and keeping
only the most recent skippable frame.

## What bitstream-nv still owes this package

`bitstream-nv` is a dependency and it is a real one:
`zstdfse.read_table_description` takes and answers its `BitReader`,
because RFC 8878 § 4.1.1's table description — the accuracy log and the
normalised counts that build every FSE table — is read **forward, low
bits first**, which is exactly `BitsLsbFirst`.

What it does not yet cover is the rest of Zstandard's bit reading.  The
three sequence streams and the Huffman-coded literals are read
**backward**, from the last byte of their section down past a sentinel
one-bit, and `BitOrder` has two variants, neither of which is that.  So
those reads stay below this package's public surface —
`zstdseq.decode_sequences` takes bytes and answers sequences,
`zstdlit.decode` takes bytes and answers literals — and **no second bit
reader is declared here**.

The widening that would change it is small and is named rather than
worked around: a third `BitOrder` variant and a constructor that takes a
byte range and starts at its end.  When bitstream-nv has them, the two
functions above gain a reader-in, reader-out form beside the whole-section
one, and nothing about this package's shape changes.

## What this package does not have, on purpose

**No xxhash dependency**, because there is no xxhash package on the
registry — searched before writing one.  `zstdxxh` is XXH64 and nothing
else, prefixed so that lz4-nv's XXH32 and this can coexist in one
program.  Two copies of one algorithm family on one registry is a
duplication with an obvious fix, and this package's lane report asks for
an `xxhash-nv` row on the grid.

**No CRC**, and `crc-nv` is not a substitute: a CRC and a non-cryptographic
hash are different families chosen for different reasons, and Zstandard
specifies XXH64.

**No device claim.**  A Zstandard window is 1 KiB at the format's
minimum and 8 MiB at the size a decoder is expected to manage, and the
literals buffer is another 128 KiB per block.  That is not a
microcontroller's memory budget, so there is no
`tests/embedded_probe.nv` here and the audit's `core-embedded` row
passes by saying the claim was not made.  `lz4-nv` is the compressor on
this grid that makes it, and it makes it for a bootloader.

## Naming

Every public type and every enum variant in this package starts `Zst`,
and every module file starts `zstd`.  That is not decoration: struct and
enum identity is keyed by **name** across a whole assembly, dependencies
included, so two packages that both declare `Frame` cannot be used by one
program.  `Frame`, `Block`, `Window`, `Sequence` and `Error` are all
names some other package will want, so this one takes none of them.

The rule covers variant names too — a variant is constructed by name,
not by the type the expression needs — which is why the fault kinds are
`ZstTruncatedFrame` and `ZstChecksumMismatch` rather than the short
nouns, and why the layer seam is `ZstSourceFailed` rather than
`Transport` or `SourceFailed`, both of which the registry already has.

## The reference implementation

[zstd](https://github.com/facebook/zstd), and RFC 8878 is its format
specification.  The reference decode corpus is the oracle: when the
bodies land, every frame in it is decoded and its decoded size and
checksum compared, as a generated run beside the three suites in
`tests/`.

Apache-2.0.
