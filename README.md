# MIDAS GTS NX & FEA NX Agent Skill

A unified AI agent **skill** and pure-Python toolset for building, editing, solving, and post-processing **MIDAS GTS NX** (`.gts`) and **MIDAS FEA NX** (`.fea`) 2D and 3D finite element models.

Everything runs **100% locally on your Windows machine** alongside your MIDAS GTS NX / FEA NX installation — no external servers, no cloud dependencies, and no extra client configuration required.

---

## Product Compatibility

| Capability | MIDAS GTS NX (`.gts`) | MIDAS FEA NX (`.fea`) |
|---|---|---|
| Direct `.gts`/`.fea`/`.mec` authoring & inspection (`scripts/filetools/`, `gtstable.py`, `fea_nx.py`) | Yes | Yes |
| Binary table patching (`scripts/gts_patch.py`, `scripts/gtstable.py`) | Yes | Yes |
| Headless `MecSolver.exe` execution (`run_tool.py`, `scripts/fea_nx.py`) | Yes | Yes |
| Binary `.nfxp` result extraction (`midas_nfxp.py`, `nfxp.py`, `nfxp_big.py`) | Yes | Yes |
| PID-targeted window automation (`scripts/gui_tools.py`: open, save, perform, screenshot, Output pane) | Yes (`NXGTmain.exe`) | Yes (`FEAmain.exe`) |
| Live in-app WebView2 API bridge (`scripts/relay.py`, `scripts/nx.py`) | Yes (v380 builds with `SmartTools`) | No (FEA NX has no `SmartTools`) |

---

## Repository Layout

```text
gts-nx-skill/
├── SKILL.md                  # Unified agent skill instructions (workflows, rules, recipes)
├── requirements.txt          # Minimal Python dependencies (numpy, Pillow)
├── LICENSE                   # MIT License
├── SECURITY.md               # Local-only security model & safe usage practices
├── references/
│   ├── api-notes.md          # API channel protocol, collections, record schemas, binary tables
│   ├── bridge-route.md       # Live GTS NX API bridge guide, window helpers & script recipes
│   ├── file-route.md         # 18 direct file/solver tools & canonical .gts / .mec rules
│   └── fea-nx.md             # MIDAS FEA NX extension (.fea format, FEAmain.exe, FEA NX MecSolver)
└── scripts/
    ├── nx.py, relay.py, nx_bridge.js, install_bridge.py   # Live GTS NX API bridge (optional)
    ├── bridge_tools.py, gui_tools.py, gts_patch.py        # Pure-Python bridge, window & .gts patch helpers
    ├── fea_nx.py                                          # MIDAS FEA NX CLI & Python helper
    ├── gtstable.py, gts_dump_rows.py                      # Binary .gts/.fea table editor & inspector
    ├── nfxp.py, nfxp_big.py, nfxp_mm.py, extract_results.py  # Binary .nfxp result readers
    ├── backup_model.py, check_mesh.py, clear_model.py, ...   # Generic model helpers
    ├── mxt_import_test/      # Isolated GTS NX process & window helpers
    └── filetools/            # 18-tool .gts/.mec/.nfxp engine + template_base.gts
```

---

## Installation

### 1. Prerequisites
- **Windows** with **Python 3.10+**
- **MIDAS GTS NX** and/or **MIDAS FEA NX** installed locally
- Install Python dependencies:
  ```powershell
  pip install -r requirements.txt
  ```

### 2. Install as an Agent Skill

Clone the repository into your agent's skills directory (folder name `gts-nx`):

- **`.claude/skills`:**
  ```powershell
  git clone https://github.com/rohith2midas/gts-nx-skill.git "$env:USERPROFILE\.claude\skills\gts-nx"
  ```
- **`.agents/skills`:**
  ```powershell
  git clone https://github.com/rohith2midas/gts-nx-skill.git "$env:USERPROFILE\.agents\skills\gts-nx"
  ```

---

## Quick Start

### Standalone CLI & Python (No API Bridge Required)

Clone the repository, install `requirements.txt`, and use the tools directly from PowerShell, Python, or any shell-capable AI agent (pointed to `SKILL.md`) — no edits to your GTS NX or FEA NX installation folder are needed:

1. **Create, inspect, convert, solve headlessly, and read `.nfxp` results via CLI:**
   ```powershell
   python scripts\filetools\run_tool.py list
   python scripts\filetools\run_tool.py help create_3d_gts_model
   python scripts\filetools\run_tool.py create_3d_gts_model --json args.json
   python scripts\filetools\run_tool.py inspect_gts_model gts_path=C:\path\to\model.gts
   python scripts\filetools\run_tool.py run_mec_solver mec_path=C:\path\to\model.mec wait=true
   python scripts\filetools\run_tool.py inspect_nfxp_file nfxp_path=C:\path\to\model.nfxp
   ```
2. **MIDAS FEA NX CLI & Python (`scripts/fea_nx.py`):**
   ```powershell
   python scripts\fea_nx.py status
   python scripts\fea_nx.py inspect C:\path\to\model.fea
   python scripts\fea_nx.py solve C:\path\to\model.mec --threads 1
   ```
3. **Edit binary `.gts`/`.fea` tables or patch nodal forces directly in Python:**
   - `scripts/gtstable.py` and `scripts/gts_dump_rows.py` — inspect and edit any binary table while leaving untouched blocks byte-identical.
   - `scripts/gts_patch.py` (`add_nodal_forces(...)`) — insert `_GFORC` nodal loads and upright beam roll angles.
4. **Open a model in GTS NX or FEA NX and run it visibly (`scripts/gui_tools.py`):**
   Works against any standard MIDAS GTS NX (`NXGTmain.exe`) or FEA NX (`FEAmain.exe`) installation using native Windows messages:
   ```python
   import sys
   sys.path.insert(0, r"<PATH_TO_REPO>\scripts")
   import gui_tools

   print(gui_tools.processes())            # list running NXGTmain.exe / FEAmain.exe PIDs
   win = gui_tools.Win(pid)
   win.open(r"C:\path\to\model.gts")       # open model in GTS NX / FEA NX
   win.perform()                           # run Analysis > Perform visibly
   win.screenshot(r"C:\path\view.png")     # capture window
   print(win.output_tail(30))              # read Output pane messages
   ```
   Or launch a fresh GTS NX window showing a model directly:
   ```powershell
   python scripts\mxt_import_test\open_model.py C:\path\to\model.gts
   ```

### Optional: Live GTS NX API Bridge (GTS NX v380 Only)

1. Start the local loopback relay (generates a per-machine `scripts/token.txt` on first run):
   ```powershell
   python -u scripts\relay.py
   ```
2. Install the bridge script into your GTS NX `SmartTools` folder once per install (keeps `composer.html.before-bridge`; `uninstall` reverts it):
   ```powershell
   python scripts\install_bridge.py install "<GTS NX install folder>"
   ```
3. In GTS NX, open **Tools > NX GeoTech > 2D** and leave it on its first page.
4. Drive the active model from any Python script:
   ```powershell
   python -c "import sys; sys.path.insert(0,'scripts'); import nx; print(nx.op(nx.UNIT, None), len(nx.db_get('MSET')))"
   ```

---

## Security, Engineering Disclaimer & License

- **Security:** See [SECURITY.md](SECURITY.md) for the local-only security model, safe usage practices (`token.txt`, backups, `SmartTools` uninstall, UDSM DLL trust), and private vulnerability reporting.
- **Engineering Disclaimer:** This is an unofficial, community-maintained toolset and is not affiliated with or endorsed by MIDAS Information Technology Co., Ltd. Always verify generated `.gts`/`.fea`/`.mec` models, equilibrium checks, and solver logs before using results for engineering design.
- **License:** Released under the [MIT License](LICENSE).
