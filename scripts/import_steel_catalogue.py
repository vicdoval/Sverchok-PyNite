"""Rebuild the factual section-property snapshot from ArcelorMittal Orange Book.

Developer tool only: the addon and its tests never access the network.
Only ordinary IPE, HEA and HEB designations are imported, excluding lighter/heavier
variants. Published units and source hashes are retained for auditability.
"""
from datetime import date
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.request import urlopen

SOURCES = {'IPE': 'https://orangebook.arcelormittal.com/node/6',
           'HE': 'https://orangebook.arcelormittal.com/node/16'}
COLUMNS = {'mass_kg_m': 2, 'h_mm': 3, 'b_mm': 4, 'tw_mm': 5, 'tf_mm': 6,
           'r_mm': 7, 'Iy_strong_cm4': 16, 'Iz_weak_cm4': 17,
           'Wel_strong_cm3': 20, 'Wel_weak_cm3': 21, 'J_cm4': 27, 'A_cm2': 28}


class Rows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self.row, self.cell = [], [], None

    def handle_starttag(self, tag, attrs):
        if tag == 'tr':
            self.row = []
        elif tag == 'td':
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag == 'td' and self.cell is not None:
            self.row.append(' '.join(''.join(self.cell).split()))
            self.cell = None
        elif tag == 'tr' and self.row:
            self.rows.append(self.row)


def build():
    sources, profiles = {}, []
    for key, url in SOURCES.items():
        raw = urlopen(url, timeout=30).read()
        parser = Rows()
        parser.feed(raw.decode('utf-8'))
        sources[key] = {'url': url, 'sha256': sha256(raw).hexdigest()}
        for row in parser.rows:
            match = re.fullmatch(r'IPE (\d+)', row[0]) if key == 'IPE' else re.fullmatch(r'HE (\d+) ([AB])', row[0])
            if not match:
                continue
            if len(row) != 29:
                raise ValueError(f'Unexpected source layout: {row[0]}, {len(row)} cells')
            family = 'IPE' if key == 'IPE' else 'HE' + match[2]
            item = {'name': f'{family} {match[1]}', 'family': family,
                    'source_designation': row[0], 'source_key': key}
            for name, column in COLUMNS.items():
                item[name] = float(row[column].replace(',', ''))
            profiles.append(item)
    profiles.sort(key=lambda p: (['IPE', 'HEA', 'HEB'].index(p['family']), float(p['name'].split()[1])))
    counts = {family: sum(p['family'] == family for p in profiles) for family in ['IPE', 'HEA', 'HEB']}
    if counts != {'IPE': 18, 'HEA': 24, 'HEB': 24}:
        raise ValueError(f'Source range changed: review before accepting {counts}')
    return {'schema': 1, 'publisher': 'ArcelorMittal Orange Book',
            'retrieved_on': date.today().isoformat(), 'sources': sources,
            'precision': 'Published table values; no extra significant digits inferred.',
            'axis_mapping': 'Table Iy (strong) -> local Iz; table Iz (weak) -> local Iy. Depth follows local y.',
            'profiles': profiles}


if __name__ == '__main__':
    data = build()
    destination = Path(__file__).resolve().parents[1] / 'resources' / 'steel_sections.json'
    destination.parent.mkdir(exist_ok=True)
    destination.write_text(json.dumps(data, indent=2) + '\n')
    print(f'{len(data["profiles"])} profiles -> {destination}')
    for name in ['IPE 200', 'HEA 200', 'HEB 200']:
        print(next(p for p in data['profiles'] if p['name'] == name))
