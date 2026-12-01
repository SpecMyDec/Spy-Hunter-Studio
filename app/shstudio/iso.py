"""ISO9660 read + patch-build for PS2 discs.

Spy Hunter opens every file by name through the ISO9660 directory
(sceCdSearchFile, e.g. '\\FR1\\FR1.PCK;1'), so a modded disc can be made by
copying the original image and, for each changed file:
  * writing it over its old sectors when it still fits them, or
  * appending it at the end of the image when it grew,
then fixing that file's directory record (LBA + size, both byte orders) and
the volume size in the primary volume descriptor. Nothing else moves.
The disc also has a UDF bridge; the PS2 (and PCSX2) only read ISO9660.
"""
import os
import shutil
import struct

SEC = 2048


class Entry:
    __slots__ = ('name', 'lba', 'size', 'isdir', 'path', 'rec_pos')

    def __init__(self, name, lba, size, isdir, path, rec_pos):
        self.name, self.lba, self.size, self.isdir = name, lba, size, isdir
        self.path, self.rec_pos = path, rec_pos

    @property
    def sectors(self):
        return (self.size + SEC - 1) // SEC


class Iso:
    def __init__(self, path):
        self.path = path
        self.f = open(path, 'rb')
        pvd = self._read(16 * SEC, SEC)
        if pvd[1:6] != b'CD001':
            raise ValueError('Not an ISO9660 disc image')
        root = pvd[156:156 + 34]
        self.root_lba = struct.unpack_from('<I', root, 2)[0]
        self.root_size = struct.unpack_from('<I', root, 10)[0]
        self.volume_blocks = struct.unpack_from('<I', pvd, 80)[0]
        self.volume_id = pvd[40:72].decode('latin1').strip()
        self.entries = {e.path.upper(): e for e in self._walk(self.root_lba, self.root_size, '')}

    def close(self):
        self.f.close()

    def _read(self, pos, n):
        self.f.seek(pos)
        return self.f.read(n)

    def _walk(self, lba, size, prefix):
        data = self._read(lba * SEC, size)
        i = 0
        while i < len(data):
            ln = data[i]
            if ln == 0:
                i = (i // SEC + 1) * SEC
                continue
            rec = data[i:i + ln]
            elba = struct.unpack_from('<I', rec, 2)[0]
            esize = struct.unpack_from('<I', rec, 10)[0]
            flags, nl = rec[25], rec[32]
            raw = rec[33:33 + nl]
            pos = lba * SEC + i
            i += ln
            if raw in (b'\x00', b'\x01'):
                continue
            name = raw.decode('latin1').split(';')[0]
            e = Entry(name, elba, esize, bool(flags & 2), prefix + name, pos)
            yield e
            if e.isdir:
                yield from self._walk(elba, esize, e.path + '/')

    def files(self):
        return [e for e in self.entries.values() if not e.isdir]

    def get(self, path):
        return self.entries.get(path.replace('\\', '/').upper())

    def read_file(self, path):
        e = self.get(path)
        if e is None or e.isdir:
            raise FileNotFoundError(path)
        return self._read(e.lba * SEC, e.size)


def _dir_records(data):
    recs, i = [], 0
    while i < len(data):
        ln = data[i]
        if ln == 0:
            i = (i // SEC + 1) * SEC
            continue
        recs.append(data[i:i + ln])
        i += ln
    return recs


def _file_record(tmpl, name, lba, size):
    """A directory record like tmpl (same dates, flags and XA bytes) for another file."""
    tnl = tmpl[32]
    sysuse = tmpl[33 + tnl + (1 - tnl % 2):]           # after the name and its pad byte
    nb = name.encode('latin1')
    body = bytearray(tmpl[:33])
    body[2:10] = struct.pack('<I', lba) + struct.pack('>I', lba)
    body[10:18] = struct.pack('<I', size) + struct.pack('>I', size)
    body[32] = len(nb)
    body += nb + (b'\0' if len(nb) % 2 == 0 else b'') + sysuse
    body[0] = len(body)
    return bytes(body)


def _replace_files(f, plan, end_lba, report):
    for e, data in sorted(plan, key=lambda p: p[0].path):
        need = (len(data) + SEC - 1) // SEC
        if need <= e.sectors:
            lba = e.lba
            where = 'in place'
        else:
            lba = end_lba
            end_lba += need
            where = f'moved to sector {lba} (grew {e.sectors} -> {need} sectors)'
        f.seek(lba * SEC)
        f.write(data)
        pad = need * SEC - len(data)
        # clear the rest of the old allocation too, so no stale bytes remain
        if lba == e.lba and e.sectors > need:
            pad += (e.sectors - need) * SEC
        f.write(b'\0' * pad)
        # directory record: LBA at +2 (LE) +6 (BE), size at +10 (LE) +14 (BE)
        f.seek(e.rec_pos + 2)
        f.write(struct.pack('<I', lba) + struct.pack('>I', lba)
                + struct.pack('<I', len(data)) + struct.pack('>I', len(data)))
        report.append(f'{e.path}: {e.size} -> {len(data)} bytes, {where}')
    return end_lba


def build(src_iso, out_iso, replacements, progress=None):
    """Write out_iso = src_iso with files replaced.

    replacements: {iso_path: bytes}. Returns a list of report lines.
    """
    if os.path.abspath(src_iso).lower() == os.path.abspath(out_iso).lower():
        raise ValueError('The output ISO must be a different file from the original')
    iso = Iso(src_iso)
    plan, new, new_dirs = [], {}, {}
    for path, data in replacements.items():
        e = iso.get(path)
        if e is not None and e.isdir:
            iso.close()
            raise FileNotFoundError(f'{path} is a folder on the disc')
        if e is None:
            # a file the disc does not have: added to its folder (a new folder is made in
            # the root when the disc has none of that name)
            folder, _, name = path.replace('\\', '/').rpartition('/')
            d = iso.get(folder) if folder else None
            if folder and d is None and '/' not in folder:
                new_dirs.setdefault(folder.upper(), []).append((name.upper(), data))
                continue
            if d is None or not d.isdir:
                iso.close()
                raise FileNotFoundError(f'{path}: the folder {folder or "(root)"} is not on the disc')
            new.setdefault(folder.upper(), [d, iso._read(d.lba * SEC, d.size), []])[2].append((name.upper(), data))
            continue
        plan.append((e, data))
    blocks = iso.volume_blocks
    iso.close()

    if progress:
        progress('Copying the original disc image...')
    tmp = out_iso + '.part'
    shutil.copyfile(src_iso, tmp)
    report = []
    with open(tmp, 'r+b') as f:
        end_lba = os.path.getsize(src_iso) // SEC
        end_lba = _replace_files(f, plan, end_lba, report)
        # new files last: inserting their records moves the folder's other records, so
        # the folder is re-read after the replaced files' records were updated in place
        for folder, (d, _old, files) in sorted(new.items()):
            f.seek(d.lba * SEC)
            recs = _dir_records(f.read(d.size))
            tmpl = next(r for r in reversed(recs) if r[33:33 + r[32]] not in (b'\x00', b'\x01') and not r[25] & 2)
            for name, data in files:
                need = max(1, (len(data) + SEC - 1) // SEC)
                lba = end_lba
                end_lba += need
                f.seek(lba * SEC)
                f.write(data + b'\0' * (need * SEC - len(data)))
                recs.append(_file_record(tmpl, name + ';1', lba, len(data)))
                report.append(f'{folder}/{name}: added, {len(data)} bytes at sector {lba}')
            # '.' and '..' first, then names in ISO order
            head = recs[:2]
            body = sorted(recs[2:], key=lambda r: r[33:33 + r[32]])
            out = b''.join(head + body)
            room = ((d.size + SEC - 1) // SEC) * SEC
            if len(out) > room:
                raise ValueError(f'No room in the folder {folder} on the disc for the new file')
            f.seek(d.lba * SEC)
            f.write(out + b'\0' * (room - len(out)))
            for pos in (d.lba * SEC, d.rec_pos):          # the folder's own '.' record and its parent's record
                f.seek(pos + 10)
                f.write(struct.pack('<I', len(out)) + struct.pack('>I', len(out)))
        if new_dirs:
            end_lba = _add_folders(f, new_dirs, end_lba, report)
        if end_lba > blocks:
            f.seek(16 * SEC + 80)
            f.write(struct.pack('<I', end_lba) + struct.pack('>I', end_lba))
            f.seek(end_lba * SEC - 1)
            f.write(b'\0')
    os.replace(tmp, out_iso)
    return report


def _put_records(recs, room=None):
    """Directory records packed into sectors (a record never crosses a sector boundary)."""
    out = b''
    for r in recs:
        if len(out) % SEC + len(r) > SEC:
            out += b'\0' * (SEC - len(out) % SEC)
        out += r
    return out


def _add_folders(f, new_dirs, end_lba, report):
    """New folders in the root, each with its files: the folder's own sector(s) ('.', '..'
    and the file records), its record in the root folder, the root's size everywhere it is
    recorded, and both path tables (L and M, and their optional copies) rebuilt."""
    f.seek(16 * SEC)
    pvd = bytearray(f.read(SEC))
    root_lba = struct.unpack_from('<I', pvd, 156 + 2)[0]
    root_size = struct.unpack_from('<I', pvd, 156 + 10)[0]
    f.seek(root_lba * SEC)
    root_recs = _dir_records(f.read(root_size))
    dir_tmpl = next(r for r in root_recs[2:] if r[25] & 2)                # a folder's record
    f.seek(struct.unpack_from('<I', dir_tmpl, 2)[0] * SEC)
    sub = _dir_records(f.read(struct.unpack_from('<I', dir_tmpl, 10)[0]))
    dot_tmpl, dotdot = sub[0], sub[1]
    file_tmpl = next(r for r in sub[2:] if not r[25] & 2)
    for name, files in sorted(new_dirs.items()):
        recs = [_file_record(file_tmpl, fn + ';1', 0, 0) for fn, _d in files]
        dsec = max(1, (len(_put_records([dot_tmpl, dotdot] + recs)) + SEC - 1) // SEC)
        dir_lba = end_lba
        end_lba += dsec
        recs = []
        for fname, data in sorted(files):
            need = max(1, (len(data) + SEC - 1) // SEC)
            f.seek(end_lba * SEC)
            f.write(data + b'\0' * (need * SEC - len(data)))
            recs.append(_file_record(file_tmpl, fname + ';1', end_lba, len(data)))
            report.append(f'{name}/{fname}: added, {len(data)} bytes at sector {end_lba}')
            end_lba += need
        dsize = dsec * SEC
        dot = bytearray(dot_tmpl)
        dot[2:10] = struct.pack('<I', dir_lba) + struct.pack('>I', dir_lba)
        dot[10:18] = struct.pack('<I', dsize) + struct.pack('>I', dsize)
        out = _put_records([bytes(dot), bytes(dotdot)] + sorted(recs, key=lambda r: r[33:33 + r[32]]))
        f.seek(dir_lba * SEC)
        f.write(out + b'\0' * (dsize - len(out)))
        root_recs.append(_file_record(dir_tmpl, name, dir_lba, dsize))
        report.append(f'{name}: new folder at sector {dir_lba}')
    # the root folder: '.' and '..' first, then names in ISO order
    head = root_recs[:2]
    body = sorted(root_recs[2:], key=lambda r: r[33:33 + r[32]])
    out = _put_records(head + body)
    room = ((root_size + SEC - 1) // SEC) * SEC
    if len(out) > room:
        raise ValueError('No room in the root folder of the disc for a new folder')
    f.seek(root_lba * SEC)
    f.write(out + b'\0' * (room - len(out)))
    # the root's size wherever it is recorded: the volume descriptor, the root's '.' and
    # '..', and every folder's '..'
    sizes = struct.pack('<I', len(out)) + struct.pack('>I', len(out))
    dirs = [(r[33:33 + r[32]], struct.unpack_from('<I', r, 2)[0]) for r in body if r[25] & 2]
    f.seek(16 * SEC + 156 + 10)
    f.write(sizes)
    f.seek(root_lba * SEC + 10)
    f.write(sizes)
    f.seek(root_lba * SEC + head[0][0] + 10)
    f.write(sizes)
    for _n, lba in dirs:
        f.seek(lba * SEC)
        first = f.read(1)[0]
        f.seek(lba * SEC + first + 10)
        f.write(sizes)
    # path tables: the root, then its folders by name
    ents = [(b'\x00', root_lba)] + sorted(dirs)

    def table(big):
        t = b''
        for nm, lba in ents:
            t += bytes([len(nm), 0]) + struct.pack('>I' if big else '<I', lba) + struct.pack('>H' if big else '<H', 1) + nm
            if len(nm) % 2:
                t += b'\0'
        return t
    L, M = table(False), table(True)
    if len(L) > SEC:
        raise ValueError('the path table would not fit')
    struct.pack_into('<I', pvd, 132, len(L))
    struct.pack_into('>I', pvd, 136, len(L))
    for off, t, fmt in ((140, L, '<I'), (144, L, '<I'), (148, M, '>I'), (152, M, '>I')):
        lba = struct.unpack_from(fmt, pvd, off)[0]
        if lba:
            f.seek(lba * SEC)
            f.write(t + b'\0' * (SEC - len(t)))
    f.seek(16 * SEC + 132)
    f.write(pvd[132:140])
    return end_lba
