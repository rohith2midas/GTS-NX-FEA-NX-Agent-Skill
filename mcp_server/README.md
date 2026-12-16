# gts-nx Local MCP Server

A **100% local (`stdio`)** MCP server exposing all 40 MIDAS GTS NX & FEA NX tools and documentation behind one connection for any MCP-capable client.

```powershell
python gts_nx_mcp.py            # serve locally over stdio (spawned by your MCP client)
python gts_nx_mcp.py --list     # print all 40 tools
python test_connection.py       # end-to-end stdio smoke test in a temp folder
```

Requirements: Windows, Python 3.10+ with `mcp`, `numpy`, and `Pillow` (`pip install -r ../requirements.txt`), plus MIDAS GTS NX for window automation or solving. The server runs as a local child process on your machine and reads `SKILL.md` and `references/` live from this folder.

## Tools (40)

| Group | Tools | What they do |
|---|---|---|
| Knowledge (2) | `guide`, `guide_search` | Read and search `SKILL.md` and `references/` (workflows, record formats, `.gts`/`.fea` binary layouts, rules) |
| Live API bridge (10) | `bridge_status`, `bridge_start`, `bridge_stop`, `bridge_install`, `bridge_get`, `bridge_add`, `bridge_set`, `bridge_delete`, `bridge_op`, `bridge_backup` | Read and write the active model in a running GTS NX via the local loopback relay (`127.0.0.1:10124`) and NX GeoTech page |
| GTS NX / FEA NX windows (7) | `gui_windows`, `gui_screenshot`, `gui_output`, `gui_save`, `gui_save_as`, `gui_open`, `gui_perform` | Inspect, save, open, and run a model in a GTS NX (`NXGTmain.exe`) or FEA NX (`FEAmain.exe`) window chosen by PID (native Windows messages; no mouse/keyboard) |
| Binary `.gts` patch (1) | `gts_add_nodal_forces` | Insert `_GFORC` nodal force records and upright beam roll angle (`_ECRD._BETAANGLE = 0`) into a saved `.gts` |
| MIDAS FEA NX extension (2) | `fea_inspect_model`, `fea_run_solver` | Inspect native binary `.fea` projects (nodes, elements, materials, properties, analysis cases) and run FEA NX 64-bit `MecSolver.exe` headlessly |
| Direct `.gts`/`.mec`/`.nfxp` & solver (18) | `create_3d_gts_model`, `create_2d_slope_model`, `inspect_gts_model`, `export_gts_to_mec`, `export_gts_file`, `export_gts_neutral_file`, `inspect_mec_model`, `modify_mec_model`, `find_nodes_by_coordinates`, `run_mec_solver`, `check_solver_status`, `inspect_nfxp_file`, `extract_nfxp_results`, `extract_nfxp_element_results`, `generate_2d_contour_image`, `list_workspace_models`, `evaluate_pile_load_test`, `evaluate_geogrid_cylinder_test` | Write `.mec` and `.gts` directly, solve headlessly with `MecSolver.exe`, and extract `.nfxp` results |

## Known Behaviour
- A model built by `create_3d_gts_model` with all default arguments solves headless from its `.mec`, but GTS NX GUI may refuse it (*"There is no time step data at analysis control"*); `gui_perform` reports any `[Error]` lines from the Output pane.
- Save unsaved work before calling `gui_open` / `gui_perform` on a window.
- `bridge_start` spawns a detached `relay.py` process on `127.0.0.1:10124` that stays running after the MCP server exits unless `bridge_stop` is called.

## Registering with an MCP Client

Replace `<PATH_TO_SKILL>` with the absolute path to your cloned `gts-nx-skill` folder (e.g. `C:/Users/<you>/.claude/skills/gts-nx`).

### Claude Code (user scope)
```powershell
claude mcp add --scope user gts-nx -- python "<PATH_TO_SKILL>\mcp_server\gts_nx_mcp.py"
```

### Claude Desktop / Antigravity
Add inside `"mcpServers"` in `claude_desktop_config.json` (note: Microsoft Store installs of Claude Desktop store their config under `%LOCALAPPDATA%\Claude-Data\<package>\claude_desktop_config.json`) or `~/.gemini/config/mcp_config.json`:
```json
"gts-nx": {
  "command": "python",
  "args": ["<PATH_TO_SKILL>/mcp_server/gts_nx_mcp.py"]
}
```

### Codex (`~/.codex/config.toml`)
```toml
[mcp_servers.gts-nx]
command = "python"
args = ["<PATH_TO_SKILL>/mcp_server/gts_nx_mcp.py"]
```
