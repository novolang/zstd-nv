#!/usr/bin/env python3
"""Regenerates tests/hostile_tests.nv: frames built by hand to be wrong in
one named way, each with the fault kind the decoder must answer.

The frames are assembled here from the field definitions of RFC 8878
(the builders below), not taken from an encoder, so each one is wrong
exactly where its row says and nowhere else.

    python3 tests/hostile.py > tests/hostile_tests.nv
"""
import struct, sys

MAGIC = bytes.fromhex('28b52ffd')

def le(v, n):
    return v.to_bytes(n, 'little')

def bh(last, kind, size):
    return le(last | (kind << 1) | (size << 3), 3)

def fh(window=0x00, single=False, fcs=None, ck=False, dict_id=None, reserved=False):
    desc = 0
    fields = b''
    if single:
        desc |= 0x20
    else:
        fields += bytes([window])
    if dict_id is not None:
        if dict_id < 256:
            desc |= 1; fields += le(dict_id, 1)
        elif dict_id < 65536:
            desc |= 2; fields += le(dict_id, 2)
        else:
            desc |= 3; fields += le(dict_id, 4)
    if fcs is not None:
        if single and fcs < 256:
            fields += le(fcs, 1)
        elif fcs < 65792 and fcs >= 256:
            desc |= 1 << 6; fields += le(fcs - 256, 2)
        elif fcs < 2 ** 32:
            desc |= 2 << 6; fields += le(fcs, 4)
        else:
            desc |= 3 << 6; fields += le(fcs, 8)
    if ck:
        desc |= 4
    if reserved:
        desc |= 8
    return MAGIC + bytes([desc]) + fields

def raw(last, data):
    return bh(last, 0, len(data)) + data

def rle(last, byte, n):
    return bh(last, 1, n) + bytes([byte])

def comp(last, body):
    return bh(last, 2, len(body)) + body

def lit_raw(data):
    n = len(data)
    if n < 32:
        return bytes([n << 3]) + data
    return le((n << 4) | 4, 2) + data

def lit_rle(byte, n):
    return bytes([(n << 3) | 1, byte])

def lit_comp(kind, regen, payload, streams=1):
    # kind 2 compressed, 3 treeless; three-byte header, 10-bit sizes
    sf = 0 if streams == 1 else 1
    return le(kind | (sf << 2) | (regen << 4) | (len(payload) << 14), 3) + payload

def seq(count_bytes, modes, stream=b''):
    return count_bytes + bytes([modes]) + stream

ONE_LIT = lit_raw(b'x')            # one literal, 'x'

cases = []
def case(name, frame, kind, mode=''):
    cases.append((name, frame, kind, mode))

good = fh(ck=False) + raw(1, b'abc')

case('a reserved bit in the frame descriptor', fh(reserved=True) + raw(1, b''), 'reserved-bit-set')
case('a magic number that is neither Zstandard nor skippable', b'abcd' + bytes(8), 'bad-magic')
case('a raw block larger than the 1 KiB window', fh() + bh(1, 0, 2000), 'block-too-large')
case('a block of the reserved type', fh() + bh(1, 3, 0), 'reserved-block-type')
case('a checksum that does not match', fh(ck=True) + raw(1, b'abc') + bytes(4), 'checksum-mismatch')
case('a declared content size that the blocks do not make', fh(single=True, fcs=5) + raw(1, b'abc'), 'content-size-mismatch')
case('a declared content size in the two-byte field that the blocks do not make', fh(fcs=300) + raw(1, b'abc'), 'content-size-mismatch')
case('output past the bound the caller set', fh() + rle(1, 97, 10), 'bad-parameter', 'limit5')
case('a byte after the only frame, with the strict decoder', good + b'x', 'trailing-bytes', 'strict')
case('a frame after the only frame, with the strict decoder', good + good, 'trailing-bytes', 'strict')
case('a dictionary the frame names and the caller lacks', fh(dict_id=7) + comp(1, ONE_LIT + b'\x00'), 'dictionary-missing')
case('a dictionary identifier of two bytes the caller lacks', fh(dict_id=300) + comp(1, ONE_LIT + b'\x00'), 'dictionary-missing')
case('a dictionary identifier of four bytes the caller lacks', fh(dict_id=70000) + comp(1, ONE_LIT + b'\x00'), 'dictionary-missing')
case('a compressed block with no sequences and a stray byte', fh() + comp(1, ONE_LIT + b'\x00\x00'), 'bad-bitstream')
case('a sequence count and nothing after it', fh() + comp(1, ONE_LIT + b'\x01'), 'bad-bitstream')
case('a run-length table with no symbol byte', fh() + comp(1, ONE_LIT + b'\x01\x04'), 'bad-bitstream')
case('an FSE-compressed table that is not there', fh() + comp(1, ONE_LIT + b'\x01\x08'), 'bad-bitstream')
case('sequences with no bit stream', fh() + comp(1, ONE_LIT + b'\x01\x00'), 'bad-bitstream')
case('sequences whose stream is one closing bit', fh() + comp(1, ONE_LIT + b'\x01\x00\x01'), 'bad-bitstream')
case('a stream whose last byte is zero', fh() + comp(1, ONE_LIT + b'\x01\x00\x00'), 'bad-bitstream')
case('a reserved bit in the sequence modes', fh() + comp(1, ONE_LIT + b'\x01\x01\x01'), 'reserved-bit-set')
case('repeat tables with nothing to repeat', fh() + comp(1, ONE_LIT + b'\x01\xfc\x01'), 'no-previous-fse-table')
case('treeless literals with no tree', fh() + comp(1, lit_comp(3, 4, b'\x01\x01\x01\x01\x01\x01\x01\x01\x01\x01') + b'\x00'), 'no-previous-huffman-table')
case('literals that run past the block', fh() + comp(1, bytes([20 << 3]) + b'abc'), 'bad-literals-header')
case('run-length literals with no byte', fh() + comp(1, bytes([(5 << 3) | 1])), 'bad-literals-header')
case('compressed literals longer than the block', fh() + comp(1, le(2 | (0 << 2) | (4 << 4) | (900 << 14), 3) + b'\x81'), 'bad-literals-header')
case('a literals header that claims 262143 literals', fh() + comp(1, le(2 | (3 << 2) | (262143 << 4), 5)[:5] + b''), 'bad-literals-header')
case('raw literals of more than 128 KiB', fh() + comp(1, le((1048575 << 4) | 12, 3) + b''), 'bad-literals-header')
case('a Huffman description of zero bytes', fh() + comp(1, lit_comp(2, 4, b'\x00\x00\x00')), 'bad-huffman-table')
case('a weight over eleven', fh() + comp(1, lit_comp(2, 2, b'\x81\xf1\x00\x00')), 'bad-huffman-table')
case('weights that all say the symbol is absent', fh() + comp(1, lit_comp(2, 2, b'\x80\x00\x00\x00')), 'bad-huffman-table')
case('weights whose remainder is not a power of two', fh() + comp(1, lit_comp(2, 2, b'\x81\x31\x00\x00')), 'bad-huffman-table')
case('a four-bit weight list that runs past the block', fh() + comp(1, lit_comp(2, 2, b'\xff')), 'bad-huffman-table')
case('an FSE weight stream with a bad accuracy log', fh() + comp(1, lit_comp(2, 2, b'\x02\xff\xff\x00\x00')), 'accuracy-log-too-large')
case('an FSE weight stream that stops short', fh() + comp(1, lit_comp(2, 2, b'\x01\x20\x00\x00')), 'truncated-frame')
case('a one-stream literals section with no closing bit', fh() + comp(1, lit_comp(2, 2, b'\x81\x11\x00')), 'bad-bitstream')
case('a four-stream section too short for its jump table', fh() + comp(1, lit_comp(2, 8, b'\x81\x11\x01\x00', 4)), 'bad-literals-header')
case('a four-stream section whose jump table overruns', fh() + comp(1, lit_comp(2, 8, b'\x81\x11' + le(9, 2) + le(9, 2) + le(9, 2) + b'\x03', 4)), 'bad-literals-header')
case('a one-stream section whose bits are not all used', fh() + comp(1, lit_comp(2, 1, b'\x81\x11\x0f')), 'bad-bitstream')

case('a Huffman weight stream whose closing byte is zero', fh() + comp(1, lit_comp(2, 2, b'\x03\xf0\x03\x00\x00\x00')), 'bad-bitstream')
case('a Huffman weight stream that never uses a bit', fh() + comp(1, lit_comp(2, 2, b'\x05\xf0\x03\x00\x00\x01\x00\x00')), 'bad-huffman-table')
case('an offset table naming a code outside the alphabet', fh() + comp(1, ONE_LIT + b'\x01\x10\x28\x00\x00\x01'), 'bad-bitstream')
case('a frame header cut after its descriptor', MAGIC + bytes([3, 0]), 'truncated-frame', 'finish')

# frames that are cut short at every length
case('a frame header that stops after the magic', MAGIC, 'truncated-frame', 'finish')
case('a block header that stops after one byte', fh() + b'\x01', 'truncated-frame', 'finish')
case('a raw block whose body stops short', fh() + bh(1, 0, 10) + b'abc', 'truncated-frame', 'finish')
case('a checksum that stops after two bytes', fh(ck=True) + raw(1, b'abc') + b'\x00\x00', 'truncated-frame', 'finish')
case('a skippable frame that stops inside its content', bytes.fromhex('5042a184') + le(0, 0) + bytes.fromhex('') , 'truncated-frame', 'finish') if False else None

def hx(b):
    return b.hex()

out = []
out.append('''// hostile_tests.nv — the decoder against frames that are wrong on purpose.
//
// `tests/hostile.py` regenerates this file. Every row is a frame built
// from the field definitions of RFC 8878, wrong in the one way its name
// says, with the fault kind the decoder must answer. The rows are not an
// encoder's output, so each is wrong exactly there and nowhere else.
// A decoder is also fed damage it did not expect: every prefix of a good
// frame and every single-byte change of one, and the only thing asked of
// those is that it answers a result and never stops.

use std.test
use zstddec
use zstdenc
use zstderror

struct Hostile
    name: Str
    hex: Str
    kind: Str
    mode: Str

fn hex(s: Str) -> Bytes
    bytes.from_hex(s) ?? bytes.zeros(0)

fn corpus() -> [Hostile]
    [''')
rows = []
for c in cases:
    if c is None: continue
    n, f, k, m = c
    rows.append('    Hostile { name: "%s", hex: "%s", kind: "%s", mode: "%s" }' % (n, hx(f), k, m))
out.append(',\n'.join(rows))
out.append('    ]\n')
out.append('''
fn decoder_for(mode: Str) -> ZstDecoder
    var d = zstddec.decoder()
    if mode == "strict"
        d = zstddec.with_strict(d)
    if mode == "limit5"
        d = zstddec.with_limit(d, 5)
    d

// What the decoder answers for a row: the fault of the feed, or of the
// finish when the feed found nothing wrong.
fn verdict(h: Hostile) -> Str
    let (next, _out) = zstddec.feed(decoder_for(h.mode), hex(h.hex))
    match zstddec.error(next)
        Some(f) => zstderror.kind_name(f.kind)
        None    =>
            match zstddec.finish(next)
                Err(f) => zstderror.kind_name(f.kind)
                Ok(_)  => "decoded"

@test
fn test_every_hostile_frame_is_refused_with_the_kind_its_row_names() [io]
    for h in corpus()
        test.case("${h.name}")
        test.assert(verdict(h) == h.kind)

@test
fn test_every_hostile_frame_stays_failed_and_says_where() [io]
    for h in corpus()
        test.case("${h.name}")
        let (next, _out) = zstddec.feed(decoder_for(h.mode), hex(h.hex))
        if let Some(f) = zstddec.error(next)
            test.assert(f.at.offset >= -1)
            let (again, out) = zstddec.feed(next, hex("00000000"))
            test.assert(bytes.len(out) == 0)
            test.assert(zstddec.error(again) == Some(f))
            test.assert(zstddec.is_done(again) == false)
            test.assert(zstddec.finish(again) == Err(f))

fn survives(z: Bytes) -> Bool
    let (next, _out) = zstddec.feed(zstddec.decoder(), z)
    match zstddec.finish(next)
        Ok(_)  => true
        Err(_) => true

fn sample() -> Bytes
    match zstdenc.compress(bytes.from_str("one fish, two fish, red fish, blue fish; one fish, two fish, red fish, blue fish"), zstdenc.balanced())
        Ok(z)  => z
        Err(_) => bytes.zeros(0)

@test
fn test_every_prefix_of_a_good_frame_is_incomplete_and_never_corrupt() [io]
    let z = sample()
    test.assert(bytes.len(z) > 20)
    for n in 0..(bytes.len(z) - 1)
        let (next, _out) = zstddec.feed(zstddec.decoder(), bytes.slice(z, 0, n))
        test.assert(zstddec.error(next) == None)
        match zstddec.finish(next)
            Ok(_)  => test.assert(n == 0)
            Err(f) => test.assert(zstderror.is_incomplete(f.kind))

@test
fn test_every_single_byte_change_of_a_good_frame_gets_an_answer() [io]
    let z = sample()
    for i in 0..bytes.len(z)
        for delta in [1, 128, 255]
            var changed = bytes.clone(z)
            bytes.set_u8(changed, i, ((bytes.byte_at(z, i) ?? 0) + delta) & 255)
            test.assert(survives(changed))
''')
sys.stdout.write('\n'.join(out))
