# Sverchok Structures

Structural modelling and linear 3D frame analysis for Blender and Sverchok, using
[PyNite](https://github.com/JWock82/Pynite) as the first calculation engine.

The addon uses the Python package name `sverchok_structures` and the
**Structures** node menu.

## Version 0.2: model, solve, inspect standard steel profiles

The addon provides ten nodes:

| Node | Purpose |
| --- | --- |
| Structural Material | Elastic modulus, Poisson ratio, mass density, yield-strength metadata |
| Structural Section | Offline IPE/HEA/HEB catalogue; manual properties; circular and hollow sections |
| Structural Members | Indexed geometry, section, PyNite or Z-up orientation, rotation, end hinges |
| Structural Supports | Global translation and rotation restraints, by assembled index or position |
| Structural Load | Nodal forces/moments, global uniform member loads, self weight |
| Load Combination | Explicit factors for named load cases |
| Assemble Structure | Validate and assemble an immutable model, with source-to-model node maps |
| Solve Structure | PyNite linear analysis, automatic or manual, with independent solver instances |
| Structural Results | Nodal displacements, rotations, reactions and sampled local member forces |
| Structural Viewer | Original geometry, section meshes, local axes, supports/loads, deformed shapes and diagrams |

**Assemble** and its preview work without PyNite installed. **Solve** owns its
calculation; the model sent to other branches remains unchanged. The viewer can
accept either an assembled Model or a calculated Result. All viewer geometry is
also available through ordinary vertices/edges sockets for other Sverchok nodes.

This milestone covers elastic frame analysis and standard I/H profile selection.
Code resistance checks, buckling checks, connection design, second-order analysis,
modal analysis and optimisation are subsequent milestones. `fy` is metadata in
this release; it does not produce an automatic pass/fail check.

## Installation

Enable Sverchok first. The integration CI targets **Blender 4.5.10 LTS** and
Sverchok commit `5b69166ec2971bde33b489474d6e51ea7bde10c7`. The numerical core is
tested with Python 3.11 and 3.13. Other Blender/Sverchok combinations should be
tested before being treated as supported.

Download the `sverchok-structures-addon` artifact from GitHub Actions, extract the
outer artifact zip and install the inner `sverchok_structures_v0_2_0.zip` using
Blender's **Install from Disk**. Enable **Sverchok Structures**.

For source development, clone the development branch and expose the repository
directory to Blender under the exact package name `sverchok_structures`. A GitHub
download named `sverchok-structures-<branch>` is not itself a valid package name;
`python scripts/package.py` produces the correctly named installable zip.

Install the engine into the Python environment used by Blender, not into an
unrelated system Python:

```bash
"/path/to/blender/4.5/python/bin/python3.11" -m ensurepip
"/path/to/blender/4.5/python/bin/python3.11" -m pip install -r requirements.txt
```

The pinned engine is **PyNiteFEA 3.2.2** (`from Pynite import FEModel3D`). It requires
NumPy >= 2.4 and SciPy, so check the Blender Python version and other addons when
installing. The nodes do not install packages automatically. CI installs its
dependencies in an isolated target directory and uses no PyNite rendering extras.

## Units and conventions

The initial implementation uses one explicit unit system throughout:

| Quantity | Unit |
| --- | --- |
| Coordinates, translations, section dimensions | m |
| Forces, reactions, member axial/shear forces | N |
| Distributed loads | N/m |
| Moments and torsion | N·m |
| Elastic modulus, yield strength | Pa |
| Section area | m² |
| Iy, Iz, J | m⁴ |
| Mass density | kg/m³ |
| Nodal rotations | rad |
| Member cross-section rotation input | degrees |

All input loads and supports use **global axes**. Output member forces use PyNite's
**local axes and signs**: `N, Vy, Vz, T, My, Mz`. `J` is the Saint-Venant torsion
constant, not generally `Iy + Iz` for noncircular sections. Manual section inputs
must use the same local-axis convention as the member orientation.

The gravity load magnitude is a signed multiple of standard gravity: `FZ, -1`
means self weight in global negative Z. The adapter converts mass density into
the weight density expected by PyNite using `g = 9.80665 m/s²`. A nodal `FZ, -1000`
means a force of -1000 N; a uniform member `FZ, -1000` means -1000 N/m.

## Standard steel catalogue

Structural Section's **Steel catalogue** mode contains 66 ordinary profiles:
18 IPE (80–600), 24 HEA (100–1000) and 24 HEB (100–1000). Choose a family/profile,
or connect **Profile Names** with a list such as `HEB 200, IPE 300, HEB 200` for
per-member assignment. `HE 200 B` and `HEB200` are also accepted.

The offline snapshot comes from ArcelorMittal Orange Book; **Source** links to
the manufacturer table. **A, Iy, Iz, J** output converted SI properties.
**Dimensions** outputs `h, b, tw, tf, r` in metres for I/H profiles, `diameter` for
circular solids or `diameter, thickness` for tubes. Published rounded values are
retained; reference mass is metadata and structural mass uses the selected density*A.
See [catalogue provenance and units](resources/README.md).

The manufacturer's strong-axis Iy maps to **local Iz**, and weak-axis Iz to
**local Iy**, since section depth is along local y and flange width along local z.
The solver uses the tabulated A/I/J directly, including the torsion constant;
the drawing uses nominal dimensions and polygonal root fillets.

Members' **Z up** places depth toward projected global Z, then applies Rotation.
For vertical Z members, depth falls back to global X. Horizontal beams then bend
about the expected strong axis under vertical loads. **PyNite default** retains
the original convention and remains the default for compatibility. Display local
axes to inspect either choice.

## Geometry, selections and data shape

Members takes standard Sverchok vertex objects and edge objects. The object counts
must match, or one object is broadcast. Material, section and rotation inputs accept
one value or exactly one per edge. Use separate Members nodes for different groups
and combine their outputs with Sverchok's ordinary List Join node.

Assemble optionally merges coincident nodes, exactly by default, or using the
explicit tolerance in metres. It returns **Node Maps**: for each source MemberSet,
the mapping from local vertex indices to assembled node indices. Support and nodal
load indices refer to the assembled list; position-based selection is useful when
assembling multiple groups. Uniform-load indices refer to assembled member order.

Crossing lines do not create a connection automatically. Subdivide them explicitly
when they should be structurally connected. Ambiguous position selections, invalid
indices, unused vertices, zero-length members, collapsed merges, invalid properties
and unknown load cases are rejected. Assemble reports incomplete models; Solve
checks stability through PyNite.

An existing node located inside a member is rejected until that member is explicitly
split into edges. This prevents PyNite's automatic physical-member subdivision from
introducing a connection that was absent from the assembled graph.

The hinge switches release bending moments about both transverse axes at that end.
They retain torsion. This is a frame-member hinge, not a dedicated axial-only truss
element. The support rotation switches describe nodal restraints, a separate concept.

Loads carry case names. With no Combination nodes, Assemble creates one unit-factor
combination per case. With explicit combinations, only those combinations are
requested. The node does not infer regulatory combinations or partial factors.

## Execution and visualisation

Solve offers an Automatic switch and a Calculate button for manual mode. Cached
results are reused only when all model inputs, sampling and solver options match.
Changed inputs in manual mode clear the result and request a new calculation.
Disabling calculation or a failed calculation also clears its output. Each uncached
solve creates a new PyNite model.

The viewer draws original bars in blue-grey, deformed bars in green, diagrams in
orange, and support/load symbols in purple. Displacement and diagram scales are
display settings and do not modify numerical results. Diagram scaling is metres
per force or moment unit. The original model is drawn as centre lines; enable
**Show section profiles** for wireframe profiles and **Section Vertices/Edges/Faces**
outputs suitable for Viewer Draw or baking. I/H outlines include nominal root
fillets, circular tubes retain their hollow interior, and generated meshes are
closed. Manual A/I/J sections have no implied shape and are reported as missing
geometry instead of receiving an invented profile.

**Show local axes** adds red x, green y and blue z axes at each member midpoint,
with **Local Axes Vertices/Edges** outputs. Section and axis scales affect display
only. Profile meshes show the original model; the deformed centre line remains
separate. Annotation labels and warped profile meshes are subsequent features.

Support symbols show restrained global DOFs: negative-axis ticks for translations,
positive-axis ticks for rotations. Nodal and uniform-load arrows show direction;
their length is symbolic, independent of magnitude. Uniform loads use a midpoint
arrow. Nodal moments currently use the same directional glyph, so inspect the Load
node to distinguish moment from force. Gravity is defined on the Load node and has
no per-member arrow. Automatic GPU drawing runs in the interactive viewport;
background tests exercise the exact geometry outputs instead.

Results are sampled along each member including both ends. Increase Samples when
inspecting diagrams. A sampled maximum is not a guaranteed analytical envelope.

## Example

Open `examples/create_portal.py` in Blender's Text Editor and run it with both addons
enabled. It creates a complete editable node tree for a 6 m × 3 m steel portal,
using HEB 200 columns, an IPE 300 beam, Z-up orientation, fixed bases, two vertical nodal loads, an explicit
service combination, original preview, deformed/moment view and numerical outputs.
Its geometry and target indices are stored in a standard **Text In+** JSON node.
The module's `create_example()` function retains the original circular-tube example.

The Blender CI artifact also includes a ready-made `steel_portal.blend`. Enable the
addons and ensure PyNite is installed before opening it; results regenerate from
the tree. Solver objects are not stored in the blend file. The artifact includes
`steel_profiles.png` and `steel_profiles.blend`, a CPU-rendered comparison of the
actual generated IPE, HEA and HEB meshes.

Existing v0.1 files keep their sockets and links. New section/viewer sockets are
appended when the addon is enabled or a file is loaded; existing orientation and
section modes keep their previous meaning.

## Development and validation

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
.venv/bin/python scripts/package.py
```

Run the integration script using an actual Blender binary:

```bash
SVERCHOK_PATH=/absolute/path/to/sverchok \
STRUCTURES_DEPS=/absolute/path/to/blender-python-dependencies \
blender -b --factory-startup --python-exit-code 1 --python scripts/blender_smoke.py
```

Numerical checks cover analytical cantilever displacement and reactions, uniform
loading and self-weight units, a simply supported beam, rotated unequal section
inertias, oblique member transformations, combinations, input immutability,
invalid models and a fresh-interpreter preview with optional imports blocked.
Profile tests independently integrate drawn area/inertias, check closed outward
meshes and display scaling, compare frames with PyNite over 144 axis/rotation cases,
and verify analytical strong/weak bending and torsion.
Blender checks cover registration, menu membership, real linked-node execution,
numerical outputs, disabled/manual Solve, preview, result geometry, save/reload and
unregister/re-register, catalogue selections, per-edge profiles and v0.1 socket
migration. CI uploads logs, reports, examples, profile render and addon zip.

Code is GPL-3.0-or-later. PyNite is a separate dependency under its own licence.
