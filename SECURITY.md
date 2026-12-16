# Security Policy

## Local-Only Architecture

This repository is designed to run **strictly locally** on the user's Windows machine alongside their licensed MIDAS GTS NX installation:

- **MCP server (`mcp_server/gts_nx_mcp.py`):** Uses local `stdio` transport only. It does not open network ports or transmit telemetry.
- **API bridge relay (`scripts/relay.py`):** Binds strictly to loopback (`127.0.0.1:10124`) and requires a per-machine random secret token generated locally in `scripts/token.txt` (`X-Bridge-Token` header) to prevent arbitrary browser pages from driving GTS NX.
- **Window automation (`mcp_server/gui_tools.py`):** Operates only on `NXGTmain.exe` process IDs explicitly specified by the caller and refuses to overwrite existing files on `Save As`.

## Safe Usage Guidelines

1. **Protect `scripts/token.txt`:** This file is generated at runtime and excluded via `.gitignore`. Never commit, share, or print it.
2. **Do not expose local tools to the public internet:** Neither `relay.py` nor `gts_nx_mcp.py` is designed for public network exposure, as the tools can read/write local model files, run `MecSolver.exe`, and automate local GTS NX windows.
3. **Back up models before live edits:** The in-app API bridge has **no undo**. Always run `scripts/backup_model.py` (or `bridge_backup`) before deleting or remeshing, and test binary `.gts` edits on a copy rather than an active production file.
4. **Reversible install modification:** `scripts/install_bridge.py install` adds one `<script src="nx_bridge.js">` line to `<GTS NX>\SmartTools\composer.html` and saves the untouched original as `composer.html.before-bridge`. Run `python scripts\install_bridge.py uninstall "<GTS NX install folder>"` at any time to restore the original file.
5. **Untrusted UDSM DLLs:** User-Supplied Soil Model (`MATSU`) `.dll` files execute native code when loaded by `MecSolver.exe`. Only point models to trusted DLLs from verified sources.
6. **Engineering verification:** Always inspect generated `.mec` decks, check force/reaction equilibrium (`T3 SPC_FORCE` vs. total weight + applied loads), review solver `.log` files for warnings or bisections, and have a qualified geotechnical engineer verify results before design use.

## Reporting a Vulnerability

If you discover a security vulnerability in these scripts or the MCP server, please report it privately using GitHub Security Advisories:

- https://github.com/rohith2midas/gts-nx-skill/security/advisories/new

Please do not open a public issue for undisclosed security vulnerabilities.
