"""Spy Hunter movies (MOVIES/*.PSS): read and make them.

A PSS is an MPEG-2 program stream, laid out like Sony's PS2 movie tools write it:
* packs of 16384 bytes: a 14-byte pack header (SCR, mux rate) and four PES packets of
  4096, 4096, 4096 and 4082 bytes (PES length 4090/4090/4090/4076); the first pack also
  holds the system header; the file ends with 00 00 01 B9.
* every PES header area is 10 bytes (PTS + DTS, PTS + 5 stuffing bytes, or 10 stuffing).
* video: stream E0, MPEG-2 640x480 at 30 fps (frame rate code 5, aspect 4:3), GOPs of
  I/P/B pictures; a PES where a picture starts carries that picture's PTS (and DTS for
  I and P pictures): DTS = base + 3000 * decode index, PTS = base + 3000 * (display
  index + 1), base 2919.
* audio: private stream 1 (BD), each payload starting FF A0 00 00; the first holds the
  header 'SShd' u32 24, u32 type (1 = 16-bit PCM), u32 rate (48000), u32 channels (2),
  u32 interleave (512), u32 -1, u32 -1, then 'SSbd' u32 body size. The body is little-
  endian 16-bit PCM in blocks of 512 bytes: left, right, left, right ... Each audio PES
  carries the PTS of its first byte.

Making one: ffmpeg (imageio-ffmpeg's, or one on PATH / in the settings) encodes the
picture to an MPEG-2 elementary stream and the sound to raw PCM; mux() lays them out.
"""
import os
import shutil
import struct
import subprocess
import tempfile

PACK = 16384
PES_LENS = (4090, 4090, 4090, 4076)          # the four PES packets of a pack
HDR_AREA = 10                                # every PES header area
FRAME = 3000                                 # 90 kHz ticks per frame at 30 fps
BASE = 2919                                  # first DTS, as Sony's tools write it
AUDIO_RATE, AUDIO_CH, AUDIO_BLOCK = 48000, 2, 512
WIDTH, HEIGHT = 640, 480


# ---------------------------------------------------------------- reading
def packets(d):
    """[(stream id, payload bytes, pts)] of the PES packets (audio payloads without
    their FF A0 00 00)."""
    out, p = [], 0
    while p + 4 <= len(d):
        if d[p:p + 3] != b'\0\0\1':
            p += 1
            continue
        sid = d[p + 3]
        if sid == 0xba:
            p += 14 + (d[p + 13] & 7)
            continue
        if sid == 0xb9:
            break
        ln = struct.unpack_from('>H', d, p + 4)[0]
        if sid in (0xe0, 0xbd):
            hl = d[p + 8]
            pts = None
            if d[p + 7] & 0x80:
                b = d[p + 9:p + 14]
                pts = ((b[0] >> 1) & 7) << 30 | b[1] << 22 | (b[2] >> 1) << 15 | b[3] << 7 | b[4] >> 1
            q = p + 9 + hl
            pay = d[q:p + 6 + ln]
            if sid == 0xbd:
                pay = pay[4:]
            out.append((sid, pay, pts))
        p += 6 + ln
    return out


def info(d):
    """Size, picture size, frame count, duration and audio format of a movie."""
    pk = packets(d)
    v = b''.join(p for s, p, t in pk if s == 0xe0)
    a = b''.join(p for s, p, t in pk if s == 0xbd)
    r = {'bytes': len(d), 'video_bytes': len(v), 'audio_bytes': len(a)}
    i = v.find(b'\0\0\1\xb3')
    if i >= 0:
        s = v[i + 4:i + 12]
        r['width'] = (s[0] << 4) | (s[1] >> 4)
        r['height'] = ((s[1] & 15) << 8) | s[2]
        r['rate_code'] = s[3] & 15
        r['bitrate'] = ((s[4] << 10) | (s[5] << 2) | (s[6] >> 6)) * 400
    r['frames'] = v.count(b'\0\0\1\x00')
    fps = {1: 23.976, 2: 24, 3: 25, 4: 29.97, 5: 30, 6: 50, 7: 59.94, 8: 60}.get(r.get('rate_code'), 30)
    r['seconds'] = round(r['frames'] / fps, 2)
    if a[:4] == b'SShd':
        typ, rate, ch, inter = struct.unpack_from('<4I', a, 8)
        r['audio'] = {'type': 'pcm16' if typ == 1 else f'type {typ}', 'rate': rate, 'channels': ch, 'interleave': inter}
    return r


def audio_pcm(d):
    """The movie's sound as interleaved stereo 16-bit samples (bytes), its rate."""
    import numpy as np
    a = b''.join(p for s, p, t in packets(d) if s == 0xbd)
    if a[:4] != b'SShd':
        return b'', AUDIO_RATE
    typ, rate, ch, inter = struct.unpack_from('<4I', a, 8)
    size = struct.unpack_from('<I', a, 36)[0]
    body = a[40:40 + size]
    if typ != 1 or ch != 2:
        return b'', rate
    n = len(body) // (2 * inter) * 2 * inter
    s = np.frombuffer(body[:n], '<i2').reshape(-1, 2, inter // 2)
    return np.stack([s[:, 0, :].ravel(), s[:, 1, :].ravel()], 1).astype('<i2').tobytes(), rate


# ---------------------------------------------------------------- making
def _ts(prefix, t):
    """A 5-byte PTS/DTS field."""
    return bytes([(prefix << 4) | (((t >> 30) & 7) << 1) | 1, (t >> 22) & 0xff, (((t >> 15) & 0x7f) << 1) | 1,
                  (t >> 7) & 0xff, ((t & 0x7f) << 1) | 1])


def _pack_header(scr, mux_rate):
    """MPEG-2 pack header (14 bytes, no stuffing)."""
    b = bytearray(b'\0\0\1\xba')
    b.append(0x40 | (((scr >> 30) & 7) << 3) | 4 | ((scr >> 28) & 3))
    b.append((scr >> 20) & 0xff)
    b.append((((scr >> 15) & 0x1f) << 3) | 4 | ((scr >> 13) & 3))
    b.append((scr >> 5) & 0xff)
    b.append(((scr & 0x1f) << 3) | 4)                # SCR extension 0
    b.append(1)
    b += bytes([(mux_rate >> 14) & 0xff, (mux_rate >> 6) & 0xff, ((mux_rate & 0x3f) << 2) | 3, 0xf8])
    return bytes(b)


def _system_header(mux_rate):
    rb = mux_rate
    return b'\0\0\1\xbb\0\x09' + bytes([0x80 | ((rb >> 15) & 0x7f), (rb >> 7) & 0xff, ((rb & 0x7f) << 1) | 1,
                                        0x00, 0x21, 0x7f, 0xe0, 0xe7, 0x06])


def _pes(sid, payload, pts=None, dts=None, total=4090):
    """A PES packet of PES length `total`: header area always 10 bytes; the payload
    must be exactly total - 13 bytes."""
    if pts is not None and dts is not None:
        flags, area = 0xc0, _ts(3, pts) + _ts(1, dts)
    elif pts is not None:
        flags, area = 0x80, _ts(2, pts) + b'\xff' * 5
    else:
        flags, area = 0x00, b'\xff' * 10
    assert len(payload) == total - 3 - HDR_AREA, (len(payload), total)
    return b'\0\0\1' + bytes([sid]) + struct.pack('>H', total) + bytes([0x83, flags, HDR_AREA]) + area + payload


def _padding(total):
    return b'\0\0\1\xbe' + struct.pack('>H', total) + b'\xff' * total


def pictures(es):
    """[(offset, picture type, temporal reference, GOP number)] of an MPEG-2 video
    elementary stream, in decode order."""
    out, gop, p = [], -1, 0
    while True:
        p = es.find(b'\0\0\1', p)
        if p < 0 or p + 6 > len(es):
            break
        c = es[p + 3]
        if c == 0xb8:
            gop += 1
        elif c == 0x00:
            tr = (es[p + 4] << 2) | (es[p + 5] >> 6)
            pt = (es[p + 5] >> 3) & 7
            out.append((p, pt, tr, max(gop, 0)))
        p += 3
    return out


def picture_times(es):
    """[(offset, pts, dts or None)] per picture: decode order -> display order through the
    temporal reference within each GOP."""
    pics = pictures(es)
    out, gop_first, cur_gop, seen = [], 0, -1, 0
    for i, (off, pt, tr, g) in enumerate(pics):
        if g != cur_gop:
            gop_first, cur_gop = seen, g
        seen += 1
        disp = gop_first + tr
        pts = BASE + FRAME * (disp + 1)
        dts = BASE + FRAME * i
        out.append((off, pts, dts if pt in (1, 2) else None))
    return out


def mux(es, pcm, rate=AUDIO_RATE):
    """PSS bytes from an MPEG-2 video elementary stream (640x480, 30 fps) and stereo
    16-bit PCM (interleaved L R L R, little endian) at `rate` Hz."""
    import numpy as np
    # audio body: 512-byte blocks per channel, the last one padded with silence
    s = np.frombuffer(pcm, '<i2')
    s = s[:len(s) // 2 * 2].reshape(-1, 2)
    per = AUDIO_BLOCK // 2
    n = -(-len(s) // per) * per
    if n > len(s):
        s = np.vstack([s, np.zeros((n - len(s), 2), '<i2')])
    blocks = s.reshape(-1, per, 2).transpose(0, 2, 1)       # [block][channel][samples]
    body = blocks.astype('<i2').tobytes()
    head = b'SShd' + struct.pack('<7I', 24, 1, rate, 2, AUDIO_BLOCK, 0xffffffff, 0xffffffff) + \
        b'SSbd' + struct.pack('<I', len(body))
    audio = head + body
    bytes_per_tick = rate * 4 / 90000.0

    times = picture_times(es)
    starts = [t[0] for t in times]
    vpos = apos = 0
    out = bytearray()
    slots = []          # the PES packets in order: (stream, payload, pts, dts) to place

    # how much of each stream fits a slot depends on the slot's size, so streams are cut
    # while laying out the packs: pick the stream whose next byte is due first
    def v_due(pos):
        # DTS of the picture the byte at pos belongs to (pictures before their start: the first)
        import bisect
        k = max(0, bisect.bisect_right(starts, pos) - 1)
        t = times[k]
        return t[2] if t[2] is not None else t[1] - FRAME
    def a_due(pos):
        return BASE + FRAME + int(max(0, pos - len(head)) / bytes_per_tick)

    total = len(es) + len(audio)
    dur = (len(times) + 1) * FRAME
    # mux rate (units of 50 bytes/s): what the stream needs, with room to spare
    need = int(total / max(1, dur / 90000.0) * 1.15 / 50) + 1
    mux_rate = max(need, 12800)
    ticks_per_pack = PACK / (mux_rate * 50) * 90000
    pack_i = 0
    import bisect
    while vpos < len(es) or apos < len(audio):
        pk = bytearray(_pack_header(int(pack_i * ticks_per_pack), mux_rate))
        for k, ln in enumerate(PES_LENS):
            room = ln - 3 - HDR_AREA
            if pack_i == 0 and k == 0:
                pk += _system_header(mux_rate)
                ln -= 15
                room -= 15
            take_v = vpos < len(es) and (apos >= len(audio) or v_due(vpos) <= a_due(apos) + 9000)
            if take_v:
                chunk = es[vpos:vpos + room]
                # PTS/DTS of the first picture starting in this chunk
                j = bisect.bisect_left(starts, vpos)
                pts = dts = None
                if j < len(starts) and starts[j] < vpos + len(chunk):
                    pts, dts = times[j][1], times[j][2]
                vpos += len(chunk)
                if len(chunk) < room:                       # the last video: pad the slot
                    pk += _pes(0xe0, chunk + b'', pts, dts, total=len(chunk) + 3 + HDR_AREA) if chunk else b''
                    pad = ln - (len(chunk) + 3 + HDR_AREA) - 6 if chunk else ln
                    pk += _padding(pad) if chunk else _padding(ln)
                else:
                    pk += _pes(0xe0, chunk, pts, dts, total=ln)
            elif apos < len(audio):
                chunk = audio[apos:apos + room - 4]
                pts = a_due(apos)
                apos += len(chunk)
                if len(chunk) < room - 4:
                    pay = b'\xff\xa0\0\0' + chunk
                    pk += _pes(0xbd, pay, pts, None, total=len(pay) + 3 + HDR_AREA)
                    pk += _padding(ln - (len(pay) + 3 + HDR_AREA) - 6)
                else:
                    pk += _pes(0xbd, b'\xff\xa0\0\0' + chunk, pts, None, total=ln)
            else:
                pk += _padding(ln)
        assert len(pk) == PACK, len(pk)
        out += pk
        pack_i += 1
    out += b'\0\0\1\xb9'
    return bytes(out)


# ---------------------------------------------------------------- ffmpeg
def find_ffmpeg(setting=None):
    """ffmpeg: the setting, the one on PATH, else the one imageio-ffmpeg brings."""
    if setting and os.path.isfile(setting):
        return setting
    w = shutil.which('ffmpeg')
    if w:
        return w
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:      # noqa: BLE001
        return None


def encode(src, ffmpeg, video_kbps=4500, keep_audio=None, progress=None):
    """Any video file -> PSS bytes: the picture scaled to fit 640x480 (black bars keep
    its shape), 30 fps, MPEG-2; the sound as 48 kHz stereo PCM. keep_audio = (pcm, rate)
    of the old movie to use instead of the file's own sound (or when it has none)."""
    tmp = tempfile.mkdtemp(prefix='shs_pss_')
    try:
        m2v = os.path.join(tmp, 'v.m2v')
        raw = os.path.join(tmp, 'a.raw')
        vf = (f'scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,'
              f'pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p')
        flags = 0x08000000 if os.name == 'nt' else 0               # no console window
        cmd = [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error', '-i', src, '-an', '-vf', vf,
               '-c:v', 'mpeg2video', '-b:v', f'{int(video_kbps)}k', '-maxrate', f'{int(video_kbps * 1.6)}k',
               '-minrate', '0', '-bufsize', '1835008', '-g', '12', '-bf', '2', '-aspect', '4:3',
               '-f', 'mpeg2video', m2v]
        r = subprocess.run(cmd, capture_output=True, text=True, creationflags=flags)
        if r.returncode or not os.path.isfile(m2v):
            raise ValueError('ffmpeg could not read the video: ' + (r.stderr.strip().splitlines() or ['?'])[-1])
        pcm, rate = b'', AUDIO_RATE
        if keep_audio is None:
            r = subprocess.run([ffmpeg, '-y', '-hide_banner', '-loglevel', 'error', '-i', src, '-vn', '-ac', '2',
                                '-ar', str(AUDIO_RATE), '-f', 's16le', '-acodec', 'pcm_s16le', raw],
                               capture_output=True, text=True, creationflags=flags)
            if r.returncode == 0 and os.path.isfile(raw):
                pcm = open(raw, 'rb').read()
        else:
            pcm, rate = keep_audio
        es = open(m2v, 'rb').read()
        if not pcm:                     # silent: as long as the picture
            n = int(len(pictures(es)) / 30 * AUDIO_RATE)
            pcm = bytes(n * 4)
        return mux(es, pcm, rate)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
