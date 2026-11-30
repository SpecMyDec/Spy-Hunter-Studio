"""Images packed inside a .blend, read straight from the file (no Blender needed).

A .blend is a header and a chain of blocks. Header: 'BLENDER' then either the classic
form '-v' / '_v' + 3 digits (pointer size '-' = 8 bytes, '_' = 4; 'v' = little endian;
block header = code 4, length 4, old pointer, SDNA index 4, count 4) or Blender 4.x+/5.x's
'17-01v' + 4 digits (block header = code 4, SDNA index 4, old pointer 8, length 8, count
8). A file saved with Compress is zstd (or, before Blender 3.0, gzip) around all of it.

An image datablock ('IM' block: its ID name 'IM<name>' and its file path, e.g.
'//textures/road.png') is followed by its data blocks; a packed image's bytes are one of
them, the file as it was (PNG, JPEG ...), before the next datablock.
"""
import gzip
import os
import re
import struct

SIGS = (b'\x89PNG\r\n\x1a\n', b'\xff\xd8\xff', b'BM', b'GIF8', b'II*\x00', b'MM\x00*')
IMG_EXT = ('.png', '.jpg', '.jpeg', '.tga', '.bmp', '.tif', '.tiff', '.gif', '.dds', '.webp')


def _decompress(d):
    if d[:4] == b'\x28\xb5\x2f\xfd':                     # zstd (Blender 3.0+ Compress)
        try:
            from compression import zstd                 # Python 3.14
        except ImportError:                               # pragma: no cover
            import zstandard
            return zstandard.ZstdDecompressor().decompressobj().decompress(d)
        return zstd.decompress(d)
    if d[:2] == b'\x1f\x8b':                              # gzip (older Blender)
        return gzip.decompress(d)
    return d


def blocks(d):
    """[(code, data offset, length)] of every block."""
    if not d.startswith(b'BLENDER'):
        raise ValueError('not a .blend file')
    out = []
    if d[7:9].isdigit():                                  # BLENDER17-01v0503: large headers
        hsize = int(d[7:9])
        p = hsize
        while p + 32 <= len(d):
            code = d[p:p + 4]
            ln = struct.unpack_from('<q', d, p + 16)[0]
            if ln < 0 or p + 32 + ln > len(d):
                break
            out.append((code, p + 32, ln))
            p += 32 + ln
            if code == b'ENDB':
                break
        return out
    ptr = 8 if d[7:8] == b'-' else 4
    end = '<' if d[8:9] == b'v' else '>'
    hsz = 16 + ptr
    p = 12
    while p + hsz <= len(d):
        code = d[p:p + 4]
        ln = struct.unpack_from(end + 'i', d, p + 4)[0]
        if ln < 0 or p + hsz + ln > len(d):
            break
        out.append((code, p + hsz, ln))
        p += hsz + ln
        if code == b'ENDB':
            break
    return out


def packed_images(path):
    """{name lower: image bytes} for every image packed in the .blend, under its datablock
    name and the file name of its path (either may be what an .mtl names)."""
    with open(path, 'rb') as f:
        d = _decompress(f.read())
    bl = blocks(d)
    out = {}
    for i, (code, off, ln) in enumerate(bl):
        if not code.startswith(b'IM') or code[2:4].strip(b'\0'):
            continue
        body = d[off:off + ln]
        m = re.search(rb'IM([^\x00]{1,255})\x00', body)
        names = []
        if m:
            names.append(m.group(1).decode('utf-8', 'replace'))
        for s in re.findall(rb'([^\x00]{1,1023}?\.(?:png|jpe?g|tga|bmp|tiff?|gif|dds|webp))\x00', body, re.I):
            names.append(s.decode('utf-8', 'replace').replace('\\', '/').split('/')[-1])
        data = None
        for code2, off2, ln2 in bl[i + 1:]:
            if code2 != b'DATA':
                break                                     # the next datablock: not packed
            head = d[off2:off2 + 8]
            if any(head.startswith(s) for s in SIGS):
                data = bytes(d[off2:off2 + ln2])
                break
        if data is None:
            continue
        for n in names:
            k = n.strip().lower()
            if k and k not in out:
                out[k] = data
            base = re.sub(r'\.\d{3}$', '', k)            # 'road.png.001' -> 'road.png'
            if base and base not in out:
                out[base] = data
    return out


def find_blends(obj_path, mtl_text=''):
    """.blend files that may hold the model's images: the one Blender named in the .mtl
    header (beside the .obj or one folder up) first, then others right beside the .obj
    (not a whole parent folder: Downloads or Temp can hold many big ones, autosaves...)."""
    folder = os.path.dirname(os.path.abspath(obj_path))
    seen, out = set(), []
    m = re.search(r"MTL File: '([^']+\.blend)'", mtl_text or '')
    cands = []
    for d in (folder, os.path.dirname(folder)):
        if m:
            cands.append(os.path.join(d, m.group(1)))
    try:
        cands += [os.path.join(folder, f) for f in sorted(os.listdir(folder))
                  if f.lower().endswith('.blend') and os.path.getsize(os.path.join(folder, f)) < 2 << 30]
    except OSError:
        pass
    for c in cands:
        k = os.path.normcase(os.path.abspath(c))
        if k not in seen and os.path.isfile(c):
            seen.add(k)
            out.append(c)
    return out
