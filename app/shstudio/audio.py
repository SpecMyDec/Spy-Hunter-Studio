"""DATA/AUDIO.MPK: every sound in the game.

MPK layout:
    'MPAK', u16 0, u16 1, u32 count, u32 names_size
    count x (u32 offset, u32 size, u32 name_offset)   name_offset is from 0x10
    names (0-terminated), then the files back to back (no padding)
Files:
    sfx/*.vag   Sony VAGp: 0x30-byte header (big-endian size @0x0c, rate @0x10,
                name @0x20), then PS-ADPCM (16-byte blocks of 28 samples). Mono.
    mc3/*.mc3   Paradigm MPC3 3-bit ADPCM: 'MPC3', u32 0x00011400 (BE), u32 channels,
                u32 rate, u32 sub-blocks per channel, u32 sub-blocks per block,
                u32 stream size, then the stream (see native/shaudio.c). 48 kHz,
                mono (voice) or stereo (music).
    .#libasps2.irx.*  copies of the sound driver (not sounds).
"""
import ctypes
import sys
import os
import struct

import numpy as np

from . import vag

HEADER = 0x10


# ------------------------------------------------------------ archive
class Entry:
    __slots__ = ('index', 'name', 'off', 'size')

    def __init__(self, index, name, off, size):
        self.index, self.name, self.off, self.size = index, name, off, size


def parse(d):
    if d[:4] != b'MPAK':
        raise ValueError('not an MPAK archive')
    n, nsz = struct.unpack_from('<II', d, 8)
    out = []
    for i in range(n):
        off, size, no = struct.unpack_from('<III', d, HEADER + 12 * i)
        s = HEADER + no
        e = d.index(b'\0', s)
        out.append(Entry(i, d[s:e].decode('latin1'), off, size))
    return out


def build(d, replace):
    """Rebuild the archive with {index: bytes} replaced (same names and order)."""
    ents = parse(d)
    data_start = ents[0].off
    head = bytearray(d[:data_start])
    body = []
    off = data_start
    for e in ents:
        b = replace.get(e.index)
        if b is None:
            b = d[e.off:e.off + e.size]
        struct.pack_into('<II', head, HEADER + 12 * e.index, off, len(b))
        body.append(b)
        off += len(b)
    return bytes(head) + b''.join(body)


# ------------------------------------------------------------ organisation
SFX_GROUPS = {
    'WEAP': 'Weapons', 'EXPLO': 'Explosions', 'ENG': 'Engines', 'AI': 'Enemy & traffic vehicles',
    'SMACK': 'Impacts', 'SKID': 'Skids & tyres', 'SUR': 'Surfaces', 'AMB': 'Ambience', 'HUD': 'HUD',
    'NPC': 'People', 'SPY': 'Spy car', 'TRAN': 'Transform (car / boat / bike)', 'FE': 'Menus',
}


def category(name):
    """-> (section, group, label) for the UI tree."""
    if name.startswith('.#'):
        return 'Other', 'Sound driver', name.lstrip('.#')
    folder, _, fn = name.partition('/')
    stem = fn.rsplit('.', 1)[0]
    if folder == 'mc3':
        if ' - ' in stem and not stem.lower().startswith('spyhunter'):
            g, _, rest = stem.partition(' - ')
            return 'Voice', g.strip(), rest.strip()
        return 'Music', 'Music', stem
    if folder == 'sfx':
        if '/' in fn:
            sub, _, f2 = fn.partition('/')
            return 'Sound effects', sub.capitalize(), f2.rsplit('.', 1)[0]
        parts = stem.split('_')
        if parts[0] in ('FX', 'FE') and len(parts) > 1:
            key = parts[1] if parts[0] == 'FX' else 'FE'
            return 'Sound effects', SFX_GROUPS.get(key, key.title()), stem
        return 'Sound effects', 'Other', stem
    return 'Other', folder, stem


# ------------------------------------------------------------ native codec
_lib = None


def _lib_name():
    if sys.platform.startswith('win'):
        return 'shaudio.dll'
    return 'libshaudio.dylib' if sys.platform == 'darwin' else 'libshaudio.so'


def _build_native(src_dir):
    """Linux / macOS: compile native/shaudio.c with the system C compiler into a per-user
    cache (once). Returns the library path or None."""
    import shutil
    import subprocess
    src = os.path.join(src_dir, 'shaudio.c')
    cc = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')
    if not (cc and os.path.isfile(src)):
        return None
    cache = os.path.join(os.environ.get('XDG_CACHE_HOME') or os.path.expanduser('~/.cache'), 'spy-hunter-studio')
    os.makedirs(cache, exist_ok=True)
    out = os.path.join(cache, _lib_name())
    if os.path.isfile(out) and os.path.getmtime(out) >= os.path.getmtime(src):
        return out
    flags = ['-dynamiclib'] if sys.platform == 'darwin' else ['-shared', '-fPIC']
    r = subprocess.run([cc, '-O2', *flags, '-I', src_dir, src, '-o', out], capture_output=True, text=True)
    return out if r.returncode == 0 and os.path.isfile(out) else None


def _native():
    global _lib
    if _lib is None:
        here = os.path.dirname(os.path.abspath(__file__))
        dirs = [os.path.join(here, '..', 'native'), os.path.join(here, 'native')]
        meipass = getattr(sys, '_MEIPASS', None)          # the frozen program's bundle
        if meipass:
            dirs = [os.path.join(meipass, 'native'), meipass] + dirs
        if getattr(sys, 'frozen', False):
            dirs.append(os.path.join(os.path.dirname(sys.executable), 'native'))
        cands = [os.path.join(d, _lib_name()) for d in dirs]
        path = next((p for p in cands if os.path.isfile(p)), None)
        if path is None and not sys.platform.startswith('win'):
            path = next((b for b in (_build_native(d) for d in dirs if os.path.isdir(d)) if b), None)
        if path is None:
            raise FileNotFoundError(
                f'{_lib_name()} is missing (MC3 audio codec). On Linux/macOS install a C compiler '
                '(e.g. gcc) and it is built automatically, or run app/native/build.sh. '
                f'Looked in: {", ".join(os.path.normpath(d) for d in dirs)}')
        _lib = ctypes.CDLL(os.path.abspath(path))
        _lib.mc3_decode.argtypes = [ctypes.c_char_p, ctypes.c_int64, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
        _lib.mc3_encode.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    return _lib


# ------------------------------------------------------------ formats
def info(b):
    """-> dict(kind, channels, rate, samples)"""
    if b[:4] == b'VAGp':
        size, rate = struct.unpack_from('>II', b, 0x0c)
        return {'kind': 'vag', 'channels': 1, 'rate': rate, 'samples': size // 16 * 28}
    if b[:4] == b'MPC3':
        ch, rate, nsub, inter, ssz = struct.unpack_from('<IIIII', b, 8)
        return {'kind': 'mc3', 'channels': ch, 'rate': rate, 'samples': nsub * 10}
    return {'kind': 'other', 'channels': 0, 'rate': 0, 'samples': 0}


def decode(b):
    """-> (int16 array [n, ch], rate)"""
    if b[:4] == b'VAGp':
        size, rate = struct.unpack_from('>II', b, 0x0c)
        s = vag.decode(b, 0x30, size, stop_at_end=True)
        return np.asarray(s, np.int16).reshape(-1, 1), rate
    if b[:4] == b'MPC3':
        ch, rate, nsub, inter, ssz = struct.unpack_from('<IIIII', b, 8)
        out = np.zeros(nsub * 10 * ch, np.int16)
        stream = b[0x1c:0x1c + ssz]
        r = _native().mc3_decode(stream, len(stream), nsub, inter, ch, out.ctypes.data)
        if r:
            raise ValueError('MC3 stream is shorter than its header says')
        return out.reshape(-1, ch), rate
    raise ValueError('not a sound file')


def encode_like(orig, pcm, rate):
    """Encode int16 pcm [n, ch] (any rate) in the same format, rate and channel
    count as the original file bytes."""
    inf = info(orig)
    pcm = conform(pcm, rate, inf['rate'], inf['channels'])
    if inf['kind'] == 'vag':
        # Every shipped VAG: loop-start (6) on the first block, loop (2) on the rest,
        # loop-end (3) on the last sound block, then a silent end block (1) and a
        # 0x07 trailer that the header size leaves out. Whether a sound repeats is
        # up to the game, so the replacement keeps exactly this shape.
        s = pcm[:, 0].tolist()
        if len(s) < 2 * vag.SAMPLES_PER_BLOCK:
            s += [0] * (2 * vag.SAMPLES_PER_BLOCK - len(s))
        data = bytearray(vag.encode(s))
        nb = len(data) // 16
        for i in range(nb):
            data[i * 16 + 1] = 6 if i == 0 else (3 if i == nb - 1 else 2)
        data += bytes.fromhex('0c01' + '00' * 14)
        h = bytearray(orig[:0x30])
        struct.pack_into('>I', h, 0x0c, len(data))
        return bytes(h) + bytes(data) + bytes.fromhex('0007' + '77' * 14)
    if inf['kind'] == 'mc3':
        ch = inf['channels']
        n = -(-len(pcm) // 10) * 10
        x = np.zeros((n, ch), np.int16)
        x[:len(pcm)] = pcm
        x = np.ascontiguousarray(x)
        nsub = n // 10
        out = np.zeros(4 + nsub * 4 * ch, np.uint8)
        _native().mc3_encode(x.ctypes.data, n, ch, out.ctypes.data)
        h = bytearray(orig[:0x1c])
        struct.pack_into('<IIIII', h, 8, ch, inf['rate'], nsub, nsub, len(out))
        return bytes(h) + out.tobytes()
    raise ValueError('cannot encode this file type')


def conform(pcm, rate, want_rate, want_ch):
    """Resample (linear, with a box low-pass when shrinking) and match channels."""
    x = np.asarray(pcm, np.float64)
    if x.ndim == 1:
        x = x[:, None]
    if want_ch == 1 and x.shape[1] > 1:
        x = x.mean(1, keepdims=True)
    elif want_ch == 2 and x.shape[1] == 1:
        x = np.repeat(x, 2, 1)
    if rate != want_rate and len(x) > 1:
        if want_rate < rate:
            k = int(round(rate / want_rate))
            if k > 1:
                ker = np.ones(k) / k
                x = np.stack([np.convolve(x[:, c], ker, 'same') for c in range(x.shape[1])], 1)
        n = max(1, int(round(len(x) * want_rate / rate)))
        t = np.linspace(0, len(x) - 1, n)
        x = np.stack([np.interp(t, np.arange(len(x)), x[:, c]) for c in range(x.shape[1])], 1)
    return np.clip(np.round(x), -32768, 32767).astype(np.int16)


# ------------------------------------------------------------ WAV
def to_wav(pcm, rate):
    pcm = np.ascontiguousarray(pcm, '<i2')
    ch = pcm.shape[1] if pcm.ndim > 1 else 1
    data = pcm.tobytes()
    return (b'RIFF' + struct.pack('<I', 36 + len(data)) + b'WAVEfmt ' +
            struct.pack('<IHHIIHH', 16, 1, ch, rate, rate * ch * 2, ch * 2, 16) +
            b'data' + struct.pack('<I', len(data)) + data)


def from_wav(b):
    """-> (int16 [n, ch], rate). Accepts 8/16/24/32-bit PCM and 32-bit float."""
    if b[:4] != b'RIFF' or b[8:12] != b'WAVE':
        raise ValueError('not a WAV file')
    pos, fmt, data = 12, None, None
    while pos + 8 <= len(b):
        cid, sz = b[pos:pos + 4], struct.unpack_from('<I', b, pos + 4)[0]
        body = b[pos + 8:pos + 8 + sz]
        if cid == b'fmt ':
            fmt = struct.unpack_from('<HHIIHH', body, 0)
            if fmt[0] == 0xFFFE and len(body) >= 26:      # WAVE_FORMAT_EXTENSIBLE: real tag in the GUID
                fmt = (struct.unpack_from('<H', body, 24)[0],) + fmt[1:]
        elif cid == b'data':
            data = body
        pos += 8 + sz + (sz & 1)
    if fmt is None or data is None:
        raise ValueError('WAV file has no fmt/data chunk')
    tag, ch, rate, _, _, bits = fmt
    if tag == 3 and bits == 32:
        x = np.frombuffer(data[:len(data) // 4 * 4], '<f4').astype(np.float64) * 32767
    elif tag == 1 and bits == 16:
        x = np.frombuffer(data[:len(data) // 2 * 2], '<i2').astype(np.float64)
    elif tag == 1 and bits == 8:
        x = (np.frombuffer(data, 'u1').astype(np.float64) - 128) * 256
    elif tag == 1 and bits == 24:
        a = np.frombuffer(data[:len(data) // 3 * 3], 'u1').reshape(-1, 3).astype(np.int32)
        v = a[:, 0] | (a[:, 1] << 8) | (a[:, 2] << 16)
        v = np.where(v & 0x800000, v - 0x1000000, v)
        x = v.astype(np.float64) / 256
    elif tag == 1 and bits == 32:
        x = np.frombuffer(data[:len(data) // 4 * 4], '<i4').astype(np.float64) / 65536
    else:
        raise ValueError(f'unsupported WAV format (tag {tag}, {bits}-bit); save as 16-bit PCM')
    x = x[:len(x) // ch * ch].reshape(-1, ch)
    return np.clip(np.round(x), -32768, 32767).astype(np.int16), rate
