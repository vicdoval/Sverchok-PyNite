"""Offline snapshot of manufacturer section properties, converted to local SI axes."""
from functools import lru_cache
import json
from pathlib import Path
import re

from .model import Section


@lru_cache(maxsize=1)
def catalogue():
    data = json.loads((Path(__file__).resolve().parents[1] / 'resources' / 'steel_sections.json').read_text())
    if data['schema'] != 1:
        raise ValueError('Unsupported steel catalogue schema')
    return data


def profile_names(family=None):
    return tuple(p['name'] for p in catalogue()['profiles'] if family is None or p['family'] == family)


def canonical_name(name):
    text = re.sub(r'[\s_-]+', '', str(name)).upper()
    match = re.fullmatch(r'HE(\d+)([AB])', text)
    if match:
        return f'HE{match[2]} {match[1]}'
    match = re.fullmatch(r'(IPE|HEA|HEB)(\d+)', text)
    return f'{match[1]} {match[2]}' if match else str(name)


def section_from_catalogue(name):
    name = canonical_name(name)
    for row in catalogue()['profiles']:
        if row['name'] == name:
            # Manufacturer y-y is the STRONG axis. In the member's local YZ plane,
            # depth is along y, so local Iz is strong and local Iy is weak.
            return Section(name, row['A_cm2'] * 1e-4, row['Iz_weak_cm4'] * 1e-8,
                           row['Iy_strong_cm4'] * 1e-8, row['J_cm4'] * 1e-8,
                           shape='I', dimensions=tuple(row[k] * .001 for k in
                                                       ('h_mm', 'b_mm', 'tw_mm', 'tf_mm', 'r_mm')),
                           source=catalogue()['sources'][row['source_key']]['url'],
                           reference_mass=row['mass_kg_m'])
    raise ValueError(f'Unknown catalogue profile: {name!r}; use an IPE, HEA or HEB designation')
