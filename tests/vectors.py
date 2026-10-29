#!/usr/bin/env python3
"""Regenerates tests/vectors_tests.nv from the zstd command-line tool.

The inputs are built here from a fixed seed; each is compressed by the
reference tool with the options named in its row, and the suite carries
the compressed bytes as hex together with the length and XXH64 of the
input (the hash is computed by the independent implementation below, not
by the package).  Needs `zstd` on PATH.

    python3 tests/vectors.py > tests/vectors_tests.nv
"""
import random, subprocess, sys, tempfile, os

M = (1 << 64) - 1
P1, P2, P3, P4, P5 = (11400714785074694791, 14029467366897019727,
                      1609587929392839161, 9650029242287828579,
                      2870177450012600261)

def rotl(x, r):
    return ((x << r) | (x >> (64 - r))) & M

def rnd(a, i):
    return (rotl((a + i * P2) & M, 31) * P1) & M

def mrg(a, v):
    return (((a ^ rnd(0, v)) * P1) + P4) & M

def xxh64(b, seed=0):
    n = len(b); i = 0
    if n >= 32:
        v = [(seed + P1 + P2) & M, (seed + P2) & M, seed, (seed - P1) & M]
        while i + 32 <= n:
            for k in range(4):
                v[k] = rnd(v[k], int.from_bytes(b[i + 8 * k:i + 8 * k + 8], 'little'))
            i += 32
        h = (rotl(v[0], 1) + rotl(v[1], 7) + rotl(v[2], 12) + rotl(v[3], 18)) & M
        for k in range(4):
            h = mrg(h, v[k])
    else:
        h = (seed + P5) & M
    h = (h + n) & M
    while i + 8 <= n:
        h ^= rnd(0, int.from_bytes(b[i:i + 8], 'little'))
        h = (rotl(h, 27) * P1 + P4) & M
        i += 8
    if i + 4 <= n:
        h ^= (int.from_bytes(b[i:i + 4], 'little') * P1) & M
        h = (rotl(h, 23) * P2 + P3) & M
        i += 4
    while i < n:
        h ^= (b[i] * P5) & M
        h = (rotl(h, 11) * P1) & M
        i += 1
    h ^= h >> 33; h = (h * P2) & M; h ^= h >> 29; h = (h * P3) & M; h ^= h >> 32
    return h

def signed(x):
    return x - (1 << 64) if x >= 1 << 63 else x

random.seed(7)
words = ("the quick brown fox jumps over lazy dog sphinx of black quartz judge my vow "
         "pack box with five dozen liquor jugs zstandard compression frame block "
         "literal sequence offset match").split()

def text(n):
    out = []
    while sum(len(w) + 1 for w in out) < n:
        out.append(random.choice(words))
    return " ".join(out)[:n].encode()

def noise(n):
    return bytes(random.getrandbits(8) for _ in range(n))

def skew(n):
    return bytes(random.choice(b'aaaaaaaabbbbccd') for _ in range(n))

def zstd(args, data):
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, 'in'); dst = os.path.join(d, 'out')
        open(src, 'wb').write(data)
        subprocess.run(['zstd', '-q', '-f'] + args + ['-o', dst, src], check=True)
        return open(dst, 'rb').read()

def stream(args, data):
    return subprocess.run(['zstd', '-q', '-c'] + args, input=data,
                          capture_output=True, check=True).stdout

hello = b'hello, hello, hello, hello hello hello world'
t3 = text(3000)
t8 = text(8000)
sk = skew(6000)
nz = noise(1500)
runs = b'a' * 5000 + b'b' * 7000
mix = text(1500) + noise(200) + text(1500) + b'x' * 600 + text(2500)
zeros = bytes(200000)
file_small = text(200)
file_mid = text(12000)

cases = [
    # name, plain, compressed
    ('hello-l3-checksum', hello, stream(['-3'], hello)),
    ('hello-l3-no-checksum', hello, stream(['-3', '--no-check'], hello)),
    ('text3k-l1', t3, stream(['-1'], t3)),
    ('text3k-l3', t3, stream(['-3'], t3)),
    ('text3k-l19', t3, stream(['-19'], t3)),
    ('text8k-blocks-of-1k', t8, stream(['-3', '--zstd=wlog=10'], t8)),
    ('text8k-blocks-of-4k', t8, stream(['-9', '--zstd=wlog=12'], t8)),
    ('skewed-l3', sk, stream(['-3'], sk)),
    ('skewed-blocks-of-1k', sk, stream(['-5', '--zstd=wlog=10'], sk)),
    ('noise-l3', nz, stream(['-3'], nz)),
    ('runs-l3', runs, stream(['-3'], runs)),
    ('mixed-l5', mix, stream(['-5'], mix)),
    ('mixed-l19-blocks-of-2k', mix, stream(['-19', '--zstd=wlog=11'], mix)),
    ('zeros-l19', zeros, stream(['-19'], zeros)),
    ('file-size-1-byte-field', file_small, zstd(['-3'], file_small)),
    ('file-size-2-byte-field', file_mid, zstd(['-3'], file_mid)),
    ('window-16mib', t3, stream(['-3', '--zstd=wlog=24'], t3)),
    ('window-128mib', t3, stream(['-3', '--zstd=wlog=27'], t3)),
]

# Dictionaries trained by the reference tool from JSON-like samples.
def sample(i):
    r = random.Random(i)
    return ('{"id": %d, "name": "user%d", "email": "user%d@example.org", "active": %s, '
            '"score": %d, "tags": ["alpha", "beta", "gamma"]}' %
            (i, r.randrange(1000), r.randrange(1000), r.choice(['true', 'false']),
             r.randrange(100000))).encode()

with tempfile.TemporaryDirectory() as d:
    names = []
    for i in range(300):
        p = os.path.join(d, 's%03d' % i)
        open(p, 'wb').write(sample(i))
        names.append(p)
    dpath = os.path.join(d, 'dict')
    subprocess.run(['zstd', '-q', '--train', '--maxdict=1500', '--dictID=4242',
                    '-o', dpath] + names, check=True, capture_output=True)
    dictionary = open(dpath, 'rb').read()
doc = sample(1001)
raw_dict = text(4000)
dict_cases = [
    ('json-with-dictionary', doc, stream(['-3', '-D', '/dev/stdin'], b'') if False else None),
]

def with_dict(dbytes, data, args):
    with tempfile.TemporaryDirectory() as d:
        dp = os.path.join(d, 'dict'); open(dp, 'wb').write(dbytes)
        src = os.path.join(d, 'in'); open(src, 'wb').write(data)
        out = os.path.join(d, 'out')
        subprocess.run(['zstd', '-q', '-f', '-D', dp] + args + ['-o', out, src], check=True)
        return open(out, 'rb').read()

doc_z = with_dict(dictionary, doc, ['-3'])
doc_z19 = with_dict(dictionary, doc, ['-19'])
raw_z = with_dict(raw_dict, t3[:900], ['-3'])

def hexs(b):
    return b.hex()

def hx(name, plain, z):
    return ('    Vector { name: "%s", plain: %d, hash: %d, hex: "%s" }' %
            (name, len(plain), signed(xxh64(plain)), hexs(z)))

out = []
out.append('''// vectors_tests.nv — the decoder against frames the reference tool wrote.
//
// The corpus is what `zstd` 1.5 produces for a fixed set of inputs at
// several levels, window logs and input modes; `tests/vectors.py`
// regenerates this file. Each row carries the compressed frame as hex and
// the length and XXH64 of the input it came from, the hash computed by an
// implementation independent of this package. The rows cover, between
// them, raw, run-length and compressed blocks; every literals mode;
// predefined, run-length, FSE-compressed and repeated sequence tables;
// frames with and without a checksum and a content size; and a window
// from 1 KiB to 128 MiB.
//
// What the suite asserts is the correctness condition of the package: this
// decoder reads what the reference encoder wrote, byte for byte.

use std.test
use zstddec
use zstddict
use zstdxxh
use zstderror

struct Vector
    name: Str
    plain: Int
    hash: Int
    hex: Str

fn hex(s: Str) -> Bytes
    bytes.from_hex(s) ?? bytes.zeros(0)

fn corpus() -> [Vector]
    [''')
out.append(',\n'.join(hx(n, p, z) for n, p, z in cases if not n.startswith('window-')))
out.append('    ]\n')
out.append('''
// The frame that asks for a 16 MiB window, and the one for 128 MiB.
fn window_16() -> Bytes
    hex("%s")

fn wide_window() -> Bytes
    hex("%s")

fn dictionary() -> Bytes
    hex("%s")

fn raw_dictionary() -> Bytes
    hex("%s")

fn json_document() -> Bytes
    hex("%s")

fn json_frame() -> Bytes
    hex("%s")

fn json_frame_level_19() -> Bytes
    hex("%s")

fn raw_dictionary_prefix() -> Bytes
    hex("%s")

fn raw_dictionary_frame() -> Bytes
    hex("%s")
''' % (hexs([z for n, p, z in cases if n == 'window-16mib'][0]), hexs([z for n, p, z in cases if n == 'window-128mib'][0]), hexs(dictionary), hexs(raw_dict),
       hexs(doc), hexs(doc_z), hexs(doc_z19), hexs(t3[:900]), hexs(raw_z)))
out.append('''
@test
fn test_every_reference_frame_decodes_to_the_input_it_came_from() [io]
    for v in corpus()
        test.case("${v.name}")
        match zstddec.decompress(hex(v.hex))
            Ok(b)  =>
                test.assert(bytes.len(b) == v.plain)
                test.assert(zstdxxh.hash(b) == v.hash)
            Err(e) => test.fail(e.message())

@test
fn test_every_reference_frame_decodes_in_chunks_of_any_size() [io]
    for v in corpus()
        test.case("${v.name} in chunks of 1, 7 and 1000 bytes")
        let z = hex(v.hex)
        for step in [1, 7, 1000]
            var d = zstddec.decoder()
            var parts: [Bytes] = []
            var at = 0
            while at < bytes.len(z)
                var hi = at + step
                if hi > bytes.len(z)
                    hi = bytes.len(z)
                let (next, out) = zstddec.feed(d, bytes.slice(z, at, hi))
                d = next
                list.push(parts, bytes.clone(out))
                at = hi
            match zstddec.finish(d)
                Err(e) => test.fail(e.message())
                Ok(_)  =>
                    let joined = bytes.concat(parts)
                    test.assert(bytes.len(joined) == v.plain)
                    test.assert(zstdxxh.hash(joined) == v.hash)

@test
fn test_a_frame_that_asks_for_16_mib_needs_a_raised_limit() [io]
    test.case("the default limit refuses it with both numbers")
    match zstddec.decompress(window_16())
        Ok(_)  => test.fail("decoded past the window limit")
        Err(f) => test.assert(f.kind == ZstWindowTooLarge(16777216, 8388608))

    test.case("a limit of 16 MiB decodes it")
    let d = zstddec.with_window_limit(zstddec.decoder(), 16777216)
    let (next, out) = zstddec.feed(d, window_16())
    test.assert(bytes.len(out) == LEN3K)
    test.assert(zstddec.finish(next) == Ok(bytes.zeros(0)))

@test
fn test_a_frame_that_asks_for_128_mib_is_refused_by_name_and_numbers() [io]
    test.case("the default window limit is 8 MiB")
    match zstddec.decompress(wide_window())
        Ok(_)  => test.fail("decoded past the window limit")
        Err(f) =>
            test.assert(f.kind == ZstWindowTooLarge(134217728, 8388608))
            test.assert(zstderror.is_corrupt(f.kind) == false)

    test.case("a raised limit decodes it, sizing the window to the content")
    let d = zstddec.with_window_limit(zstddec.decoder(), 134217728)
    let (next, out) = zstddec.feed(d, wide_window())
    test.assert(zstddec.error(next) == None)
    test.assert(bytes.len(out) == LEN3K)
    test.assert(zstddec.finish(next) == Ok(bytes.zeros(0)))

@test
fn test_a_dictionary_trained_by_the_reference_tool_is_read() [io]
    test.case("the container: identifier, tables, offsets and content")
    match zstddict.parse(dictionary())
        Err(e) => test.fail(e.message())
        Ok(d)  =>
            test.assert(d.formatted)
            test.assert(d.id == 4242)
            test.assert(zstddict.id_of(dictionary()) == 4242)
            test.assert(zstddict.content_length(d) > 0)
            test.assert(d.literals != None)
            test.assert(d.sequences != None)

    test.case("a frame compressed against it decodes with it")
    match zstddict.parse(dictionary())
        Err(e) => test.fail(e.message())
        Ok(d)  =>
            let dec = zstddec.with_dictionary(zstddec.decoder(), d)
            match zstddec.decompress(json_frame())
                Ok(_)  => test.fail("decoded without the dictionary")
                Err(f) => test.assert(f.kind == ZstDictionaryMissing(4242))
            let (next, out) = zstddec.feed(dec, json_frame())
            test.assert(out == json_document())
            test.assert(zstddec.finish(next) == Ok(bytes.zeros(0)))
            let (next19, out19) = zstddec.feed(dec, json_frame_level_19())
            test.assert(out19 == json_document())
            test.assert(zstddec.error(next19) == None)

@test
fn test_a_raw_content_dictionary_is_history_only() [io]
    let d = zstddict.raw_content(raw_dictionary())
    test.assert(zstddict.is_formatted(d) == false)
    test.case("the frame names no identifier and decodes with the content as history")
    let dec = zstddec.with_dictionary(zstddec.decoder(), d)
    let (next, out) = zstddec.feed(dec, raw_dictionary_frame())
    test.assert(out == raw_dictionary_prefix())
    test.assert(zstddec.error(next) == None)
    test.case("and the same bytes parse as a raw content dictionary")
    match zstddict.parse(raw_dictionary())
        Err(e) => test.fail(e.message())
        Ok(p)  =>
            test.assert(p.formatted == false)
            test.assert(p.content == raw_dictionary())
''')
sys.stdout.write('\n'.join(out).replace('LEN3K', str(len(t3))))
