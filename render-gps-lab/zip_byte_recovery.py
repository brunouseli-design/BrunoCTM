"""Reconstruct exact ZIP bytes from an available ZIP and a lossless patch.

No input is modified. SHA-256 covers both input and exact output container.
"""
import argparse
import hashlib
import json
import struct
import zipfile
from pathlib import Path


def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def data_offset(stream, info):
    stream.seek(info.header_offset)
    header = stream.read(30)
    if header[:4] != b'PK\x03\x04':
        raise ValueError('Invalid ZIP local header')
    name_len, extra_len = struct.unpack_from('<HH', header, 26)
    return info.header_offset + 30 + name_len + extra_len


def build(source, target, patch):
    source, target, patch = map(Path, (source, target, patch))
    if patch.exists() or patch.resolve() in (source.resolve(), target.resolve()):
        raise ValueError('Patch must be a fresh path')
    ops, literals, copied = [], 0, 0
    manifest = {'schema': 'EXACT_ZIP_BYTE_RECOVERY_V1', 'source_sha256': sha(source),
                'target_sha256': sha(target), 'target_bytes': target.stat().st_size}
    with zipfile.ZipFile(source) as zs, zipfile.ZipFile(target) as zt, source.open('rb') as fs, target.open('rb') as ft, zipfile.ZipFile(patch, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as out:
        members = {i.filename: i for i in zs.infolist()}
        with out.open('literal.bin', 'w', force_zip64=True) as literal:
            def put(data):
                nonlocal literals
                if data:
                    ops.append(['literal', literals, len(data)])
                    literal.write(data)
                    literals += len(data)
            cursor = 0
            for info in sorted(zt.infolist(), key=lambda i: i.header_offset):
                offset = data_offset(ft, info)
                ft.seek(cursor)
                put(ft.read(offset - cursor))
                ft.seek(offset)
                payload = ft.read(info.compress_size)
                other = members.get(info.filename)
                matched = False
                if other and other.CRC == info.CRC and other.compress_size == info.compress_size:
                    other_offset = data_offset(fs, other)
                    fs.seek(other_offset)
                    matched = fs.read(other.compress_size) == payload
                if matched and payload:
                    ops.append(['copy', other_offset, len(payload)])
                    copied += len(payload)
                else:
                    put(payload)
                cursor = offset + info.compress_size
            ft.seek(cursor)
            put(ft.read())
        manifest.update(ops=ops, literal_bytes=literals, copied_bytes=copied)
        out.writestr('manifest.json', json.dumps(manifest, separators=(',', ':')))
    return {k: v for k, v in manifest.items() if k != 'ops'} | {'patch_bytes': patch.stat().st_size, 'patch_sha256': sha(patch)}


def verify(source, patch, output=None):
    source, patch = map(Path, (source, patch))
    if output and (Path(output).exists() or Path(output).resolve() in (source.resolve(), patch.resolve())):
        raise ValueError('Output must be a fresh path')
    with zipfile.ZipFile(patch) as z:
        manifest = json.loads(z.read('manifest.json'))
        if manifest['schema'] != 'EXACT_ZIP_BYTE_RECOVERY_V1' or sha(source) != manifest['source_sha256']:
            raise ValueError('Source SHA mismatch')
        literal = z.read('literal.bin')
        digest, size = hashlib.sha256(), 0
        dest = Path(output).open('xb') if output else None
        try:
            with source.open('rb') as f:
                for kind, offset, length in manifest['ops']:
                    if kind == 'literal':
                        data = literal[offset:offset+length]
                    elif kind == 'copy':
                        f.seek(offset)
                        data = f.read(length)
                    else:
                        raise ValueError('Unknown patch operation')
                    if len(data) != length:
                        raise ValueError('Truncated patch')
                    digest.update(data)
                    size += len(data)
                    if dest:
                        dest.write(data)
        finally:
            if dest:
                dest.close()
        if size != manifest['target_bytes'] or digest.hexdigest() != manifest['target_sha256']:
            raise ValueError('Recovered target SHA mismatch; never use partial output')
    return {'verified': True, 'target_bytes': size, 'target_sha256': digest.hexdigest(), 'output_written': bool(output)}


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('action', choices=['build', 'verify'])
    p.add_argument('source')
    p.add_argument('second')
    p.add_argument('patch', nargs='?')
    p.add_argument('--output')
    a = p.parse_args()
    result = build(a.source, a.second, a.patch) if a.action == 'build' else verify(a.source, a.second, a.output)
    print(json.dumps(result, sort_keys=True))
