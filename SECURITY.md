# Security Policy

## Supported Versions

Security fixes are applied to the latest minor release on `main`:

| Version | Supported |
| :--- | :--- |
| `0.7.x` | Yes |
| `< 0.7.0` | No (please upgrade to the latest release) |

## Security Model

**ArcGIS Pro State Reporter** is designed to be:
- **Strictly read-only** with respect to `.aprx` projects, geodatabases, selections, and layouts (it only writes its own plain-text report file beside the active `.aprx`).
- **Offline & zero-dependency** (uses only Python's standard library and local `arcpy`; makes no external network calls beyond read-only metadata `ListFields` on visible `FeatureServer` layers already loaded in the user's map).

> **Note on sharing reports:** Generated `arcgis_pro_state_report_v*.txt` files include local file paths, layer names, field names, summary statistics, and small standalone table previews. Review generated reports before posting them publicly if your project contains sensitive or proprietary data.

## Reporting a Vulnerability

If you discover a security or data-safety issue (such as unintended project/geodatabase mutation, unsafe path handling, or credential leakage):

1. **Do not** open a public GitHub issue with sensitive details.
2. Use GitHub's **Private vulnerability reporting** (*Security → Advisories → Report a vulnerability*) on this repository.
3. Include your ArcGIS Pro version, Python version, steps to reproduce, and the expected vs. actual behavior.

You can expect an initial response within 7 days.
