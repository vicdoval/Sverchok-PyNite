"""Create an installable addon zip with a valid Python package directory."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import ast

root = Path(__file__).resolve().parents[1]
module = ast.parse((root / '__init__.py').read_text())
info = next(ast.literal_eval(n.value) for n in module.body if isinstance(n, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == 'bl_info' for t in n.targets))
version = '_'.join(map(str, info['version']))
destination = root / 'dist' / f'sverchok_structures_v{version}.zip'
destination.parent.mkdir(exist_ok=True)
with ZipFile(destination, 'w', ZIP_DEFLATED) as archive:
    for name in ['__init__.py', 'LICENSE', 'README.md', 'requirements.txt']:
        archive.write(root / name, 'sverchok_structures/' + name)
    for directory in ['core', 'nodes', 'examples']:
        for path in sorted((root / directory).rglob('*.py')):
            archive.write(path, 'sverchok_structures/' + str(path.relative_to(root)))
    for path in sorted((root / 'resources').iterdir()):
        if path.is_file():
            archive.write(path, 'sverchok_structures/' + str(path.relative_to(root)))
print(destination)
