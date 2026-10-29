#!/usr/bin/env python3
"""Regenerates tests/zstdenc_tests.nv from tests/zstdenc_tests.nv.tmpl.

Runs the encoder over the named cases (through a throwaway test that
writes each frame as hex), decodes every frame with the reference `zstd`
against the input rebuilt here, and writes the pinned table into the
suite. A case the reference refuses stops the script.

    python3 tests/encoder.py          # from the package root
"""
import os, re, subprocess, sys, tempfile

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tmpl = open(os.path.join(root, 'tests/zstdenc_tests.nv.tmpl')).read()

WORDS = ["the", "quick", "brown", "fox", "jumps", "over", "lazy", "dog",
         "sphinx", "of", "black", "quartz", "judge", "my", "vow", "pack"]

def nxt(x):
    return (x * 1103515245 + 12345) & 0x7FFFFFFF

def text(n, seed):
    parts, x, total = [], seed, 0
    while total < n:
        x = nxt(x)
        w = WORDS[(x >> 16) & 15]
        parts.append(w)
        total += len(w) + 1
    return " ".join(parts).encode()[:n]

def noise(n, seed):
    out, x = bytearray(), seed
    for _ in range(n):
        x = nxt(x)
        out.append((x >> 16) & 255)
    return bytes(out)

JSON = ('{"id": 1001, "name": "user7", "email": "user7@example.org", "active": true, '
        '"score": 4242, "tags": ["alpha", "beta", "gamma"]}').encode()

inputs = {
    'empty': b'', 'one-byte': b'a', 'run': b'a' * 5000, 'noise': noise(1500, 5),
    'text-100': text(100, 3), 'json': JSON, 'long-run': b'b' * 70000,
    'text-3000': text(3000, 1), 'text-1': text(3000, 1), 'text-19': text(3000, 1),
    'text-22': text(3000, 1), 'text-6000-blocks-of-1k': text(6000, 2),
    'text-checksum': text(3000, 1), 'text-100-checksum-and-size': text(100, 3),
    'json-trained-dictionary': JSON, 'text-context-dictionary': text(900, 11),
}
names = list(inputs)
trained_hex = re.search(r'fn dictionary\(\) -> Bytes\n    hex\("([0-9a-f]*)"\)',
                        open(os.path.join(root, 'tests/vectors_tests.nv')).read()).group(1)

body = tmpl.replace('@@TRAINED@@', trained_hex)
body = body.replace('@@NAMES@@', ', '.join('"%s"' % n for n in names))

work = tempfile.mkdtemp()
dump = body.split('fn decoded(')[0].replace('@@PINNED@@', '') + '''

@test
fn test_dump() [io, fs]
    for name in names()
        match encode(name)
            Ok(z)  =>
                let _w = fs.write("%s/" + name + ".hex", bytes.to_hex(z))
            Err(e) => println("ERR " + e.message())
    test.assert(true)
''' % work
scratch = os.path.join(root, 'tests/scratch_tests.nv')
open(scratch, 'w').write(dump)
try:
    r = subprocess.run(['novo', 'test', 'tests/scratch_tests.nv'], cwd=root,
                       capture_output=True, text=True)
finally:
    os.remove(scratch)
if 'passed' not in r.stdout or ' 0 failed' not in r.stdout:
    sys.exit(r.stdout + r.stderr)

dictfile = os.path.join(work, 'trained.dict')
open(dictfile, 'wb').write(bytes.fromhex(trained_hex))
rawdict = os.path.join(work, 'context.dict')
open(rawdict, 'wb').write(text(1500, 9))
rows = []
for n in names:
    z = bytes.fromhex(open(os.path.join(work, n + '.hex')).read())
    args = ['zstd', '-d', '-q', '-c']
    if n == 'json-trained-dictionary':
        args += ['-D', dictfile]
    if n == 'text-context-dictionary':
        args += ['-D', rawdict]
    got = subprocess.run(args, input=z, capture_output=True)
    if got.returncode != 0 or got.stdout != inputs[n]:
        sys.exit('reference tool rejected or changed %s: %s' % (n, got.stderr.decode()))
    rows.append('    if name == "%s"\n        return "%s"' % (n, z.hex()))
    print('%-30s %6d -> %6d bytes, accepted by zstd' % (n, len(inputs[n]), len(z)), file=sys.stderr)

out = body.replace('@@PINNED@@', '\n'.join(rows))
open(os.path.join(root, 'tests/zstdenc_tests.nv'), 'w').write(out)
