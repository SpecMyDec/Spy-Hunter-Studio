"""Hit points, stored in the game program (SLUS_200.56, USA).

* Vehicles and characters (the Types used by AI blocks in OBJECTS.TXT): a table of
  69 records of 0x90 bytes at 0x340788 (.data). Record +0x20 = name, +0x24 = model,
  +0x28 = model folder, +0x2c = hit points (int). ShBot::Create(BOT_TYPE) copies the
  record and sets the entity's hit points (ShEntity +0x34 initial, +0x38 current).
* Targets: ShTarget::Create sets hit points by the target's Type in TARGET.TXT:
  SMALL 5.0, LARGE 15.0, INDESTRUCTIBLE 1000000.0 - constants in the code
  (lui $at, upper 16 bits of the float).
* Planes / helicopters: the ShPlane constructor sets 20.0 (same kind of constant).
(The HITPOINTS column in DAMAGE.TXT is only a comment the game never reads.)
"""
import struct

BOT_TABLE = 0x340788
BOT_SIZE = 0x90
BOT_COUNT = 69
FIRST_NAMES = ('NPC_Aston', 'NPC_Sports_Car', 'NPC_Suv')     # sanity check for the right program

# (address of the 'lui $at, hi16' instruction, label, original value)
CONSTANTS = [
    (0x1df87c, 'Targets of Type SMALL', 5.0),
    (0x1df894, 'Targets of Type LARGE', 15.0),
    (0x1a1ac8, 'Planes and helicopters', 20.0),
]


def _sections(d):
    shoff = struct.unpack_from('<I', d, 0x20)[0]
    shn = struct.unpack_from('<H', d, 0x30)[0]
    return [struct.unpack_from('<IIIIII', d, shoff + 40 * i) for i in range(shn)]


def v2o(d, v):
    for s in _sections(d):
        if s[3] and s[3] <= v < s[3] + s[5] and s[1] != 8:
            return s[4] + v - s[3]
    raise ValueError(f'address {v:#x} is not in the program')


def _cstr(d, v):
    try:
        o = v2o(d, v)
    except ValueError:
        return ''
    e = d.index(b'\0', o)
    return d[o:e].decode('latin1')


def group(name):
    if name.startswith('NPC_'):
        return 'Traffic and civilians'
    if name.startswith('Weapons_'):
        return 'IES support (weapons van / boat)'
    if name.startswith('Enemy_'):
        return 'Bosses'
    if any(k in name for k in ('Tower', 'Soldier', 'Smoke_Stack', 'Radar', 'Launcher', 'Tank', 'Nostra_Truck')):
        return 'Structures, soldiers and ground targets'
    return 'Enemy vehicles'


def read(d):
    """-> {'vehicles': [{index, name, model, group, hp}], 'constants': [{addr, label, value, orig}]}"""
    names = [_cstr(d, struct.unpack_from('<I', d, v2o(d, BOT_TABLE + k * BOT_SIZE) + 0x20)[0]) for k in range(3)]
    if tuple(names) != FIRST_NAMES:
        raise ValueError('This is not the Spy Hunter (USA) program the hit point table was found in')
    veh = []
    for k in range(BOT_COUNT):
        o = v2o(d, BOT_TABLE + k * BOT_SIZE)
        name = _cstr(d, struct.unpack_from('<I', d, o + 0x20)[0])
        model = _cstr(d, struct.unpack_from('<I', d, o + 0x24)[0])
        hp = struct.unpack_from('<i', d, o + 0x2c)[0]
        veh.append({'index': k, 'name': name, 'model': model, 'group': group(name), 'hp': hp})
    cons = []
    for addr, label, orig in CONSTANTS:
        o = v2o(d, addr)
        w = struct.unpack_from('<I', d, o)[0]
        if (w >> 16) != 0x3c01:      # lui $at, imm
            raise ValueError(f'unexpected code at {addr:#x}')
        val = struct.unpack('<f', struct.pack('<I', (w & 0xffff) << 16))[0]
        cons.append({'addr': addr, 'label': label, 'value': val, 'orig': orig})
    return {'vehicles': veh, 'constants': cons}


def float_hi16(value):
    """Nearest float whose low 16 bits are zero (what a lui can load) -> (hi16, exact value)."""
    bits = struct.unpack('<I', struct.pack('<f', float(value)))[0]
    hi = (bits + 0x8000) >> 16
    return hi, struct.unpack('<f', struct.pack('<I', hi << 16))[0]


def write(d, vehicles=None, constants=None):
    """vehicles: {index: hp int}; constants: {addr: value}. -> new bytes"""
    read(d)      # validates the program
    b = bytearray(d)
    for k, hp in (vehicles or {}).items():
        k, hp = int(k), int(hp)
        if not 0 <= k < BOT_COUNT:
            raise ValueError('bad vehicle index')
        if not 0 < hp < 1000000:
            raise ValueError('hit points must be between 1 and 999999')
        struct.pack_into('<i', b, v2o(d, BOT_TABLE + k * BOT_SIZE) + 0x2c, hp)
    for addr, val in (constants or {}).items():
        addr = int(addr)
        if addr not in [c[0] for c in CONSTANTS]:
            raise ValueError('unknown constant')
        if not 0 < float(val) < 1e7:
            raise ValueError('hit points must be positive')
        hi, _ = float_hi16(val)
        o = v2o(d, addr)
        w = struct.unpack_from('<I', b, o)[0]
        struct.pack_into('<I', b, o, (w & 0xffff0000) | hi)
    return bytes(b)
