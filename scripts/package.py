"""Create an installable addon zip with a valid Python package directory."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

root = Path(__file__).resolve().parents[1]
destination = root / 'dist' / 'sverchok_structures_v0_1_0.zip'
destination.parent.mkdir(exist_ok=True)
with ZipFile(destination, 'w', ZIP_DEFLATED) as archive:
    for name in ['__init__.py', 'LICENSE', 'README.md', 'requirements.txt']:
        archive.write(root / name, 'sverchok_structures/' + name)
    for directory in ['core', 'nodes', 'examples']:
        for path in sorted((root / directory).rglob('*.py')):
            archive.write(path, 'sverchok_structures/' + str(path.relative_to(root)))
print(destination)
