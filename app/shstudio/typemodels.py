"""Which model draws each object Type (OBJECTS.TXT) in a level.

Targets name their model in DATA/TARGET.TXT ("Model green_bouy.vk"). AI,
Plane and Weapon types are matched to the level's model names by name
(e.g. NPC_Aston -> aston.vk, Hummer_Nostra -> hummer_nostra.vk), with a few
hand-made exceptions. Vehicles also get their "<model>_wheels.vk" when present.
"""
import re

OVERRIDES = {
    'tower_top': ['keywest_tower_top'], 'soldier': ['nostra_soldier'], 'soldier2': ['nostra_soldier'],
    'soldier3': ['nostra_soldier'], 'madbomber': ['mad_bomber'], 'enemy_g6155': ['enforcer', 'g6155'],
    'npc_boat': ['npc_boat'], 'r_mine': ['water_mine', 'road_mine', 'mine'], 'drop_water_mine': ['water_mine'],
    'weapons_van': ['weapons_van', 'weapon_van', 'van'], 'weapons_boat': ['weapons_boat'],
    'switch_blade': ['switchblade', 'switch_blade'], 'water_blade': ['water_blade', 'waterblade'],
    'road_lord': ['road_lord', 'roadlord'], 'attackheli': ['attack_heli', 'heli', 'helicopter'],
    'jumpjet': ['jump_jet', 'jumpjet'], 'npc_18_wheeler': ['18_wheeler'], 'npc_suv': ['suv'],
    'npc_pol_american': ['pol_american', 'police_american', 'police'], 'npc_pol_foreign': ['pol_foreign', 'police_foreign', 'police'],
    'npc_f1_car': ['f1_car', 'f1car'], 'npc_f1_car2': ['f1_car2', 'f1_car'],
    'nostra_truck': ['nostra_convoy_truck', 'nostra_truck'], 'nostra_boat': ['nostra_convoy_boat', 'nostra_chem_boat'],
    'sedan': ['nostra_sedan'], 'npc_minivan': ['mini_van'], 'npc_flatbed_truck': ['flatbed_farm_truck'],
    'npc_pickup_truck': ['spy_truck', 'pickup_truck'], 'npc_spysun_truck': ['spy_truck'], 'npc_ramp_truck': ['ramp_stilts', 'spy_truck'],
    'npc_sailboat': ['sailboat1'], 'mortar_thing': ['amphibious_mortar'], 'mid_tower': ['mideast_tower'],
    'attackheli': ['attack_helicopter', 'defense_helicopter', 'pg_helicopter'],
    'r_barrel': ['barrel', 'nostra_barrel_bomb'], 's_barrel': ['barrel2', 'nostra_barrel_bomb2'],
    'sdark_barrel': ['nostra_barrel_bomb2_dark', 'barrel2'], 'drop_water_mine': ['watermine', 'water_mine'],
    'r_mine': ['weapon_mine_on', 'water_mine'], 'water_blade': ['water_switchblade'],
    'laser_gate': ['castle_lasers', 'gorge_lasers', 'mid_base_laser'], 'laser_beam': ['mid_base_laser', 'mid_base_laser2'],
    'laser_trap': ['mid_tunnel_laser', 'gorge_lasers'],
}


def _key(s):
    return re.sub(r'[^a-z0-9]', '_', s.lower()).strip('_')


def base(n):
    return n.replace(chr(92), '/').split('/')[-1]


def stem(n):
    return _key(base(n)).replace('_vk', '')


def resolve(type_name, kind, model_names, target_models):
    """-> list of model names (body first, then wheels) or []."""
    by_stem = {}
    for n in model_names:
        by_stem.setdefault(stem(n), n)
    out = []
    if kind == 'Target' and type_name in target_models:
        s = stem(target_models[type_name])
        if s in by_stem:
            out = [by_stem[s]]
    if not out:
        k = _key(type_name)
        cands = OVERRIDES.get(k, []) + [k, re.sub(r'^(npc|enemy|target)_', '', k)]
        for c in cands:
            if c in by_stem:
                out = [by_stem[c]]
                break
        if not out:   # fuzzy: a model stem that contains the type key or vice versa
            k2 = re.sub(r'^(npc|enemy|target)_', '', k)
            for s, n in sorted(by_stem.items(), key=lambda kv: len(kv[0])):
                if s.endswith('_ext') or s.endswith('_pieces') or 'wheels' in s:
                    continue
                if k2 and (s == k2 or s.startswith(k2) or k2.startswith(s)) and len(s) > 3:
                    out = [n]
                    break
    if out:
        w = stem(out[0]) + '_wheels'
        if w in by_stem:
            out.append(by_stem[w])
    return out


def target_models(target_txt):
    """TARGET.TXT -> {Name: Model}."""
    res, name = {}, None
    for line in target_txt.splitlines():
        p = line.split(None, 1)
        if len(p) < 2:
            continue
        if p[0] == 'Name':
            name = p[1].strip()
        elif p[0] == 'Model' and name:
            res[name] = p[1].strip()
    return res
