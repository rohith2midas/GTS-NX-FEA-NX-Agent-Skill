# GTS NX Skill & MCP Server (`gts-nx`)

An AI agent **skill** and **38-tool MCP server** for building, modifying, solving, and post-processing **MIDAS GTS NX** 2D and 3D geotechnical finite element models from Claude Code, Antigravity, Codex, or Claude Desktop.

It combines two verified routes in one package:

| Route | What it does | Requirements |
|---|---|---|
| **Route A — API Bridge** | Reads and writes the active model inside a running GTS NX window through the embedded NX GeoTech WebView2 channel, plus window-message automation (`gui_tools.py`) | Windows + MIDAS GTS NX (bridge tested on v380 builds) |
| **Route B — Direct File Writing** | Generates native binary `.gts` (FileVersion 370) projects and Nastran `.mec` solver decks directly with no GUI, runs `MecSolver.exe` headlessly, and reads binary `.nfxp` result files | Windows + Python 3.10+ (MIDAS GTS NX solver for solving) |
| **Route A + B Combined** | Build accepted records through the live API, Save As, patch API-refused binary tables (`_GFORC` nodal forces, `_ECRD._BETAANGLE`, `_GPRES`, `_FUNC`), verify the `.mec` deck, and reopen | Both |

---

## Repository Layout

```text
gts-nx-skill/
├── SKILL.md                  # Agent skill entry point (route selection, rules, recipes)
├── requirements.txt          # Python dependencies
├── references/
│   ├── api-notes.md          # Bridge protocol, allowed/refused collections, record schemas, .gts tables
│   ├── bridge-route.md       # Route A detailed guide & script recipes
│   └── file-route.md         # Route B 18 tools & canonical .gts / .mec modeling rules
├── scripts/
│   ├── nx.py, relay.py, nx_bridge.js, install_bridge.py   # Route A API bridge
│   ├── gtstable.py, gts_dump_rows.py                      # Binary .gts table editor & inspector
│   ├── nfxp.py, nfxp_big.py, nfxp_mm.py, extract_results.py  # Binary .nfxp result readers
│   ├── backup_model.py, check_mesh.py, clear_model.py, ...   # Generic bridge helpers
│   ├── mxt_import_test/      # Window-message helpers (open_model, scratch_deck, run_own, etc.)
│   └── filetools/            # Route B 18-tool engine (midas_core, midas_3d_gts, midas_nfxp, run_tool, template_base.gts)
└── mcp_server/
    ├── gts_nx_mcp.py         # Unified 38-tool stdio MCP server
    ├── bridge_tools.py       # Route A reusable Python module
    ├── gui_tools.py          # PID-targeted GTS NX window automation (Save, Open, Perform, Screenshot, Output)
    ├── gts_patch.py          # Binary .gts patcher (nodal forces _GFORC + upright beam roll angle)
    ├── test_connection.py    # End-to-end stdio smoke test
    └── README.md             # MCP tool table & client registration details
```

---

## Installation

### 1. Prerequisites
- **Windows** with **Python 3.10+**
- **MIDAS GTS NX** installed (for `MecSolver.exe` headless solving and/or GUI bridge)
- Install Python dependencies:
  ```powershell
  pip install -r requirements.txt
  ```

### 2. Install as an Agent Skill

Clone the repo directly into your agent's skills directory (folder name `gts-nx`):

- **Claude Code:**
  ```powershell
  git clone https://github.com/rohith2midas/gts-nx-skill.git "$env:USERPROFILE\.claude\skills\gts-nx"
  ```
- **Antigravity / Codex (`.agents` skills):**
  ```powershell
  git clone https://github.com/rohith2midas/gts-nx-skill.git "$env:USERPROFILE\.agents\skills\gts-nx"
  ```

### 3. Register as an MCP Server (Optional — for Claude Desktop, Antigravity, Codex, or Claude Code)

Replace `<PATH_TO_REPO>` with the cloned folder path (e.g. `C:/Users/<you>/.claude/skills/gts-nx`):

- **Claude Code:**
  ```powershell
  claude mcp add --scope user gts-nx -- python "<PATH_TO_REPO>\mcp_server\gts_nx_mcp.py"
  ```
- **Claude Desktop / Antigravity (`mcp_config.json` / `claude_desktop_config.json`):**
  ```json
  {
    "mcpServers": {
      "gts-nx": {
        "command": "python",
        "args": ["<PATH_TO_REPO>/mcp_server/gts_nx_mcp.py"]
      }
    }
  }
  ```
- **Codex (`~/.codex/config.toml`):**
  ```toml
  [mcp_servers.gts-nx]
  command = "python"
  args = ["<PATH_TO_REPO>/mcp_server/gts_nx_mcp.py"]
  ```

---

## Quick Start

### Route B (CLI — no GTS NX window needed)
```powershell
python scripts\filetools\run_tool.py list
python scripts\filetools\run_tool.py help create_3d_gts_model
python scripts\filetools\run_tool.py inspect_gts_model gts_path=C:\path\to\model.gts
python scripts\filetools\run_tool.py run_mec_solver mec_path=C:\path\to\model.mec wait=true
```

### Route A (API Bridge to a running GTS NX window)
1. Start the local relay (creates a per-machine `scripts/token.txt` on first run):
   ```powershell
   python -u scripts\relay.py
   ```
2. Install the bridge script into your GTS NX `SmartTools` folder once per install (creates a backup `composer.html.before-bridge`; `uninstall` reverts it):
   ```powershell
   python scripts\install_bridge.py install "<GTS NX install folder>"
   ```
3. In GTS NX, open **Tools > NX GeoTech > 2D** and leave it on its first page.
4. Verify the connection:
   ```powershell
   python -c "import sys; sys.path.insert(0,'scripts'); import nx; print(nx.op(nx.UNIT, None), len(nx.db_get('MSET')))"
   ```

### Verify the MCP Server
```powershell
python mcp_server\gts_nx_mcp.py --list
python mcp_server\test_connection.py
```

---

## Security & Safety Notes
- `scripts/relay.py` binds to `127.0.0.1:10124` only and generates a local random token in `scripts/token.txt` (git-ignored) so other web pages cannot drive your GTS NX session.
- `mcp_server/gts_nx_mcp.py` runs over local stdio only.
- Always work on copies when testing `.gts` edits or running headless solves; never overwrite a model currently open in GTS NX.
