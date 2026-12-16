# MIDAS GTS NX & FEA NX Agent Skill & Local MCP Server (`gts-nx`)

A unified AI agent **skill** and **local 40-tool MCP server** for building, editing, solving, and post-processing **MIDAS GTS NX** (`.gts`) and **MIDAS FEA NX** (`.fea`) 2D and 3D finite element models.

Everything runs **100% locally on your Windows machine** alongside your MIDAS GTS NX / FEA NX installation — models can be created or edited directly as native binary `.gts`/`.fea` projects and Nastran `.mec` decks, manipulated live inside an open GTS NX window (API bridge + window automation for both `NXGTmain.exe` and `FEAmain.exe`), patched at the binary table level, solved headlessly with `MecSolver.exe`, and post-processed from binary `.nfxp` result files.

---

## Capabilities

- **End-to-end 2D & 3D modelling:** Generate native `.gts` (FileVersion 370) projects and `.mec` solver decks with soil stratigraphy, structural beams/trusses/plates, 2D/3D geogrids, interfaces, split boundary sets, prescribed displacements, gravity/nodal loads, and multi-stage construction sequences.
- **Live GTS NX integration:** Connect to an open GTS NX window through its embedded NX GeoTech WebView2 API bridge to read/write model collections, plus PID-targeted window automation (`Save`, `Save As`, `Open`, `Analysis > Perform`, screenshots, and Output pane logs).
- **Binary `.gts` patching & inspection:** Insert or update records not exposed on the live API channel (such as `_GFORC` nodal forces and `_ECRD._BETAANGLE` beam roll angles), or edit any binary table cleanly via `gtstable.py`.
- **Headless solving & `.nfxp` post-processing:** Run `MecSolver.exe` (GTS NX or FEA NX) directly from Python/CLI/MCP, monitor live convergence and bisections, and extract nodal/element results from `.nfxp` files (including multi-GB memory-mapped reading).
- **MIDAS FEA NX extension:** Native `.fea` project inspection (`scripts/fea_nx.py`, `fea_inspect_model`), binary table editing (`gtstable.py`), `FEAmain.exe` window automation (`gui_tools.py`), headless FEA NX `MecSolver.exe` (`fea_run_solver`), and `.nfxp` extraction (see `references/fea-nx.md`).

---

## How the Local MCP Server Works

The included MCP server (`mcp_server/gts_nx_mcp.py`) is **strictly local** (uses MCP **`stdio`** transport — no cloud server and no open network ports):

1. Your AI client (Claude Desktop, Claude Code, Antigravity, or Codex) spawns `python mcp_server/gts_nx_mcp.py` as a local background process on your PC and communicates over `stdin`/`stdout`.
2. **Direct file & solver tools** read/write `.gts`, `.mec`, and `.nfxp` files directly on your local disk and invoke your local `MecSolver.exe`.
3. **Window tools (`gui_*`)** send native Windows messages (`SendMessageW`/`PostMessageW`/`PrintWindow`) to a specific local `NXGTmain.exe` process ID (no mouse hijacking).
4. **Live API tools (`bridge_*`)** talk to a local loopback relay (`127.0.0.1:10124`, protected by a random per-machine token in `scripts/token.txt`), which bridges to GTS NX's embedded WebView2 page (**Tools > NX GeoTech > 2D**).
5. **Documentation tools (`guide`, `guide_search`)** serve `SKILL.md` and `references/` live from your local clone.

Every user runs the server on their own Windows machine where MIDAS GTS NX is installed.

---

## Repository Layout

```text
gts-nx-skill/
├── SKILL.md                  # Unified agent skill instructions (workflows, rules, recipes)
├── requirements.txt          # Python dependencies
├── references/
│   ├── api-notes.md          # API channel protocol, collections, record schemas, .gts binary tables
│   ├── bridge-route.md       # Live API bridge guide, window helpers & script recipes
│   ├── file-route.md         # 18 file/solver tools & canonical .gts / .mec modelling rules
│   └── fea-nx.md             # MIDAS FEA NX extension (.fea format, FEAmain.exe, FEA NX MecSolver)
├── scripts/
│   ├── nx.py, relay.py, nx_bridge.js, install_bridge.py   # Live GTS NX API bridge
│   ├── fea_nx.py                                          # MIDAS FEA NX CLI & Python helper
│   ├── gtstable.py, gts_dump_rows.py                      # Binary .gts/.fea table editor & inspector
│   ├── nfxp.py, nfxp_big.py, nfxp_mm.py, extract_results.py  # Binary .nfxp result readers
│   ├── backup_model.py, check_mesh.py, clear_model.py, ...   # Generic model helpers
│   ├── mxt_import_test/      # Isolated GTS NX process & window helpers
│   └── filetools/            # 18-tool .gts/.mec/.nfxp engine + template_base.gts
└── mcp_server/
    ├── gts_nx_mcp.py         # Unified 40-tool local stdio MCP server
    ├── bridge_tools.py       # Live bridge Python helper module
    ├── gui_tools.py          # PID-targeted GTS NX / FEA NX window automation
    ├── gts_patch.py          # Binary .gts patcher (_GFORC nodal forces & beam roll angle)
    ├── test_connection.py    # End-to-end stdio smoke test
    └── README.md             # Full 40-tool table & client registration details
```

---

## Installation

### 1. Prerequisites
- **Windows** with **Python 3.10+**
- **MIDAS GTS NX** installed locally (for `MecSolver.exe` solving and/or live window automation)
- Install Python dependencies:
  ```powershell
  pip install -r requirements.txt
  ```

### 2. Install as an Agent Skill

Clone the repo into your agent's skills directory (folder name `gts-nx`):

- **Claude Code:**
  ```powershell
  git clone https://github.com/rohith2midas/gts-nx-skill.git "$env:USERPROFILE\.claude\skills\gts-nx"
  ```
- **Antigravity / Codex (`.agents` skills):**
  ```powershell
  git clone https://github.com/rohith2midas/gts-nx-skill.git "$env:USERPROFILE\.agents\skills\gts-nx"
  ```

### 3. Register the Local MCP Server (Optional — for Claude Desktop, Antigravity, Codex, or Claude Code)

Replace `<PATH_TO_REPO>` with your local clone path (e.g. `C:/Users/<you>/.claude/skills/gts-nx`):

- **Claude Code:**
  ```powershell
  claude mcp add --scope user gts-nx -- python "<PATH_TO_REPO>\mcp_server\gts_nx_mcp.py"
  ```
- **Claude Desktop / Antigravity (`claude_desktop_config.json` / `mcp_config.json`):**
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

### Without MCP and Without the API Bridge (Standalone CLI & Python)

You do **not** need to register an MCP server, run `relay.py`, or modify your GTS NX `SmartTools` folder. Clone the repository, install `requirements.txt`, and use the tools directly from PowerShell, Python, or any shell-capable AI agent (by pointing it to `SKILL.md`):

1. **Create, inspect, convert, solve headlessly, and read `.nfxp` results via CLI:**
   ```powershell
   python scripts\filetools\run_tool.py list
   python scripts\filetools\run_tool.py help create_3d_gts_model
   python scripts\filetools\run_tool.py create_3d_gts_model --json args.json
   python scripts\filetools\run_tool.py inspect_gts_model gts_path=C:\path\to\model.gts
   python scripts\filetools\run_tool.py run_mec_solver mec_path=C:\path\to\model.mec wait=true
   python scripts\filetools\run_tool.py inspect_nfxp_file nfxp_path=C:\path\to\model.nfxp
   ```
2. **Edit binary `.gts` tables or patch nodal forces directly in Python:**
   - `scripts/gtstable.py` and `scripts/gts_dump_rows.py` — inspect and edit any `.gts` table while leaving untouched blocks byte-identical.
   - `mcp_server/gts_patch.py` (`add_nodal_forces(...)`) — insert `_GFORC` nodal loads and beam roll angles into a `.gts` file.
3. **Open a `.gts` model in GTS NX and run it visibly (still no MCP and no API bridge):**
   - `mcp_server/gui_tools.py` works against any standard MIDAS GTS NX installation using native Windows messages (`Win(pid)`):
     ```python
     import sys
     sys.path.insert(0, r"<PATH_TO_REPO>\mcp_server")
     import gui_tools

     print(gui_tools.processes())            # find running NXGTmain.exe PID
     win = gui_tools.Win(pid)
     win.open(r"C:\path\to\model.gts")       # open model in GTS NX
     win.perform()                           # run Analysis > Perform visibly
     win.screenshot(r"C:\path\view.png")     # capture window
     print(win.output_tail(30))              # read Output pane messages
     ```
   - Or launch a fresh GTS NX window showing a model directly:
     ```powershell
     python scripts\mxt_import_test\open_model.py C:\path\to\model.gts
     ```

### MIDAS FEA NX Extension (CLI & Python)
```powershell
python scripts\fea_nx.py status
python scripts\fea_nx.py inspect C:\path\to\model.fea
python scripts\fea_nx.py solve C:\path\to\model.mec --threads 1
```
All `.nfxp` readers (`run_tool.py inspect_nfxp_file`, `extract_nfxp_results`, `midas_nfxp.NfxpFile`), `.mec` inspectors, `gtstable.py`, and `gui_tools.Win(pid)` (targeting `FEAmain.exe`) work directly with FEA NX — see `references/fea-nx.md`.

### Optional: Live GTS NX API Bridge (Read/Write Active Model Tab)
1. Start the local loopback relay (generates a per-machine `scripts/token.txt` on first run):
   ```powershell
   python -u scripts\relay.py
   ```
2. Install the bridge script into your GTS NX `SmartTools` folder once per install (keeps `composer.html.before-bridge`; `uninstall` reverts it):
   ```powershell
   python scripts\install_bridge.py install "<GTS NX install folder>"
   ```
3. In GTS NX, open **Tools > NX GeoTech > 2D** and leave it on its first page.
4. Verify the connection:
   ```powershell
   python -c "import sys; sys.path.insert(0,'scripts'); import nx; print(nx.op(nx.UNIT, None), len(nx.db_get('MSET')))"
   ```

### Verify the Local MCP Server
```powershell
python mcp_server\gts_nx_mcp.py --list
python mcp_server\test_connection.py
```

---

## Security, Engineering Disclaimer & License

- **Security:** See [SECURITY.md](SECURITY.md) for the local-only security model, safe usage practices (`token.txt`, backups, `SmartTools` uninstall, UDSM DLL trust), and private vulnerability reporting.
- **Engineering Disclaimer:** This is an unofficial, community-maintained toolset and is not affiliated with or endorsed by MIDAS Information Technology Co., Ltd. Always verify generated `.gts`/`.mec` models, equilibrium checks, and solver logs before using results for engineering design.
- **License:** Released under the [MIT License](LICENSE).

