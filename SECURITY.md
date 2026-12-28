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
- **Zero third-party dependencies:** Uses only Python's standard library and local `arcpy`. Never calls `GetCount` or `SearchCursor` on remote web layers, enterprise geodatabases (including local layers joined to enterprise tables), or unknown sources, and skips cursor scans whenever `GetCount` fails. Metadata-only calls (`ListFields` on visible top-level `FeatureServer` layers and `Describe` on enterprise geodatabase layers already loaded in the user's map) may contact those configured services or databases.
- **Best-effort redaction:** With `HIDE_SENSITIVE_FIELDS = True` (default), fields matching sensitive contact/PII/credential names are excluded from `stats` and `cats`, and replaced with `<hidden>` (without being requested by `SearchCursor`) in small-table previews. Before writing the file, `_scrub_text()` replaces the user's home directory with `%USERPROFILE%`, redacts URL query parameters whose names end in `token`, `key`, `sig`, `signature`, `secret`, or `password`, redacts enterprise connection parameters (`SERVER=`, `INSTANCE=`, `USER=`, `PASSWORD=`, `ENCRYPTED_PASSWORD=`, `DB_CONNECTION_PROPERTIES=`) in `,`/`;`-joined connection strings (plus quoted or unquoted `PASSWORD`/`ENCRYPTED_PASSWORD` anywhere), and replaces `.sde` filenames with `<database>.sde`.

> **Note on sharing reports:** Generated `arcgis_pro_state_report_v*.txt` files are **not anonymous or automatically safe to share**. They include file paths, layer and field names, summary statistics, and small table previews, and sensitive values can still appear in definition queries, renderer class values, label expressions, layout text, file names, and neutrally named columns such as `Name`. Always review a report before sharing it publicly or pasting it into external tools.

## Reporting a Vulnerability

If you discover a security or data-safety issue (such as unintended project/geodatabase mutation, unsafe path handling, or credential leakage):

1. **Do not** open a public GitHub issue with sensitive details.
2. Use GitHub's **Private vulnerability reporting** (*Security → Advisories → Report a vulnerability*) on this repository.
3. Include your ArcGIS Pro version, Python version, steps to reproduce, and the expected vs. actual behavior.

You can expect an initial response within 7 days.
