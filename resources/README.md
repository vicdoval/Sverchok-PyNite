# Steel section snapshot

Factual dimensions and section properties from **ArcelorMittal Orange Book**:

- IPE: https://orangebook.arcelormittal.com/node/6
- HEA and HEB: https://orangebook.arcelormittal.com/node/16

The JSON retains the source units, source designations, retrieval date and SHA-256
of each retrieved source page. It includes the 18 ordinary IPE sizes 80–600 and
24 sizes 100–1000 for each of HEA and HEB. Lighter/heavier variants and other
families are intentionally outside this snapshot.

The published table (including its official Excel export) rounds dimensions,
area, inertia, torsion and mass independently. We retain those values at their
published precision. The drawing is an approximation using nominal dimensions
and polygonal root fillets; the solver uses the tabulated A/I/J directly.
Manufacturing tolerances and design-code resistance checks are not part of this
dataset. Selecting a profile does not select or verify a steel grade.

## Units and axes

`A_cm2` converts to m² using 1e-4; all `*_cm4` values convert to m⁴ using 1e-8;
nominal dimensions in mm convert to m using 1e-3.

Table `Iy_strong_cm4` maps to the member's **local Iz**, and table
`Iz_weak_cm4` maps to **local Iy**, since section depth is along local y and
flange width along local z. `J_cm4` is the published Saint-Venant torsion constant,
not the polar second moment. Table mass per metre is reference metadata;
structural mass and self weight are calculated using the selected material's
mass density times tabulated area.

The source uses `HE 200 A` / `HE 200 B`; the UI uses `HEA 200` / `HEB 200`.
Both forms are accepted by the catalogue lookup.

## Updating

Run `python scripts/import_steel_catalogue.py` from a developer checkout. It needs
only the Python standard library. Review source-layout/count changes, the JSON
diff, and the independently integrated geometry and analytical bending tests.
This command is not executed by the addon or CI: both use the checked-in snapshot
and work offline.
