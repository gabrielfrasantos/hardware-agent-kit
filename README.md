# hardware-agent-kit

[![ci](https://github.com/gabrielfrasantos/hardware-agent-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/gabrielfrasantos/hardware-agent-kit/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/gabrielfrasantos/hardware-agent-kit?sort=semver)](https://github.com/gabrielfrasantos/hardware-agent-kit/releases)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![KiCad 10+](https://img.shields.io/badge/KiCad-10%2B-314cb0)

Vendor-neutral rules, agents and skills for AI coding assistants on KiCad 10 board projects, synced to Claude Code
and GitHub Copilot. Same layout as [embedded-agent-kit](https://github.com/embedded-pro/embedded-agent-kit).

- **Sourced rules.** Each number cites its source (datasheet, app note, standard or fab page, by document ID and
  section), or is marked *derived* with the arithmetic, *rule of thumb* or *house style*.
- **Tested tools.** Python scripts read and write `.kicad_sch` / `.kicad_pcb` and call `kicad-cli`. They run the
  same in an agent session, a terminal and CI.

| Path | Content |
|---|---|
| `rules/shared.md` | Shared AGENTS.md sections. Synced into each board repo between `hw-shared:begin`/`hw-shared:end`. |
| `rules/repo-template.md` | *Domain*, *Build*, *Exceptions* skeleton for a new board repo. |
| `agents/<name>/` | One agent: `body.md` (vendor-neutral) and one `<vendor>.yml` header per vendor. |
| `skills/<name>/` | One skill: `SKILL.md`, plus `scripts/`, `profiles/` or `templates/`. Synced to `.claude/skills/`, which Claude Code and Copilot both read. |
| `bundles.json` | Agent and skill groups a board repo can enable. |
| `action.yml` | `verify` action. Board repos pin it by commit SHA. |
| `templates/agents.yml` | Board-repo workflow that runs `verify`. `sync --ref` writes it, pinned to a release. |
| `templates/githooks/` | Git hooks `sync` writes to `.githooks/`. `pre-commit` runs `pcb_rules.py teardrops` on staged boards (D45). |
| `adapters/<vendor>.py` | `build` writes `dist/<vendor>/`; `sync` copies it into a board repo (`.claude/agents/`, `.github/agents/`). |
| `dist/` | Generated. Do not edit. |
| `scripts/hardware_agent_kit.py` | `build [--check]`, `sync <dir> [--bundles a,b] [--name N] [--ref SHA --tag T]`, `verify <dir>`. |
| `examples/stepper-ble/` | Worked example board. CI syncs the kit into it and runs every gate. |
| `evals/` | Eval harness: runs a board repo's cases with and without the kit. |
| `tests/` | End-to-end tests of `sync`, `scaffold.py` and `verify`. Routed boards saved by KiCad 10 with planted faults (`tests/fixtures/faults/`): every copper check must catch them, and pass the clean twin. |
| `docs/design.md` | Plan and decisions (D1, D2, ...). |

Board repos get plain files, not plugins: a Claude Code plugin enabled in a repository's settings does not install
itself and is not added in cloud sessions. Plain files work everywhere (D38).

## Bundles and skills

| Bundle | Skill | Covers |
|---|---|---|
| `core` | [`hardware-project`](skills/hardware-project/SKILL.md) | Scaffold, requirements traced to firmware, decisions, gates, review/BOM/stock/fab/release exports, JLCPCB assembly cost, visual diffs |
| | [`design-review`](skills/design-review/SKILL.md) | Every scripted check in one findings file, for the `board-reviewer` agent |
| | [`schematic-capture`](skills/schematic-capture/SKILL.md) | Schematic as Python, deterministic build, netlist-against-intent checks |
| | [`pcb-design-rules`](skills/pcb-design-rules/SKILL.md) | Fab rules (JLCPCB, Seeed), teardrops, stack-up, shorts, geometry, copper, silk gates |
| | [`pcb-copper`](skills/pcb-copper/SKILL.md) | Standard net classes sized by current and voltage (IPC-2152 / IPC-2221) |
| | [`pcb-placement`](skills/pcb-placement/SKILL.md) | Board from schematic headless, placement around locked anchors, assembly gate, MCU pin assignment |
| | [`pcb-routing`](skills/pcb-routing/SKILL.md) | Freerouting for the non-critical nets, headless |
| | [`reference-block`](skills/reference-block/SKILL.md) | Copy a vendor's layout block and check it stays intact |
| | [`production-test`](skills/production-test/SKILL.md) | Test access per fixture type (bed of nails, flying probe, programming pads): coverage, size, spacing, clearance |
| `circuits` | [`mcu-circuit-design`](skills/mcu-circuit-design/SKILL.md) | Supplies, decoupling, reset/boot, clocks, debug, GPIO protection, ESD |
| | [`power-circuit-design`](skills/power-circuit-design/SKILL.md) | Input protection, rails, bridges, gate drive, current sense, thermal |
| | [`analog-circuit-design`](skills/analog-circuit-design/SKILL.md) | Op-amps, references, ADC drive, sensor front ends |
| | [`circuit-simulation`](skills/circuit-simulation/SKILL.md) | ngspice + Python suite: stability, corners, transients, report |
| `layout` | [`power-pcb-layout`](skills/power-pcb-layout/SKILL.md) | Hot loops, gate drive, high-current copper, Kelvin sense, isolation |
| | [`rf-layout`](skills/rf-layout/SKILL.md) | 2.4 GHz radios: 50 Ω lines, matching, antennas, certification; GCPW and NFC coil calculators |
| | [`high-speed-digital-layout`](skills/high-speed-digital-layout/SKILL.md) | QSPI, SDRAM, DDR, SD/eMMC, displays, cameras, clocks |
| | [`interface-layout`](skills/interface-layout/SKILL.md) | USB, USB-C/PD, CAN, RS-485, Ethernet, connector ESD, shielding |

`core` also holds the `board-reviewer` agent. Its scripts share `pcb-design-rules/scripts` (D13), so sync `core` with
any other bundle.

## Workflow

```mermaid
flowchart LR
  R[Requirements<br/>hardware-project] --> S[Schematic as code<br/>schematic-capture]
  S --> C[Circuit rules<br/>circuits bundle]
  C --> SIM[Simulation<br/>circuit-simulation]
  SIM --> P[Placement and pins<br/>pcb-placement]
  P --> N[Net classes, fab rules<br/>pcb-copper, pcb-design-rules]
  N --> L[Routing rules<br/>layout bundle]
  L --> AR[Autoroute the rest<br/>pcb-routing]
  AR --> RV[Review<br/>design-review + board-reviewer]
  RV --> F[Fab and assembly files<br/>hardware-project]
  V[Vendor layouts<br/>reference-block] -.-> P
```

Each phase ends at a gate the owner signs off.

## Add a board repo

The kit keeps no list of board repos. Each board repo owns its adoption: its bundles are in its own
`.hardware-agent-kit.json`.

1. Sync the kit, with the commit SHA and tag of the latest kit release:
   ```bash
   python3 <kit>/scripts/hardware_agent_kit.py sync ../my-board --bundles core,circuits,layout --name my-board --ref <sha> --tag <tag>
   ```
   This writes the skills, the agents, `.hardware-agent-kit.json`, `.github/workflows/agents.yml`, `.githooks/`,
   `CLAUDE.md` and, if missing, `AGENTS.md`. Each clone runs `git config core.hooksPath .githooks` once: the
   pre-commit hook turns teardrops on in each staged board (D45).
2. Scaffold the project files. This fills the placeholders in the AGENTS.md repo sections:
   ```bash
   cd ../my-board && python3 .claude/skills/hardware-project/scripts/scaffold.py . --name my-board \
       --title "my-board: what it is" --firmware owner/my-firmware --fab jlcpcb --layers 4
   ```
3. Commit the result. `pip install -r .claude/skills/requirements.txt` installs the Python packages.

Existing board repo on the old plugin: delete `enabledPlugins` and `extraKnownMarketplaces` from
`.claude/settings.json`, delete `.claude/agents/<board>-board-reviewer.md`, then do step 1. Move the board-specific
rules from the old AGENTS.md into *Domain* and *Exceptions*.

Later syncs read the bundles from `.hardware-agent-kit.json`. `sync.yml` finds each repository the sync app can reach
that has that file, and opens one PR per board repo. That PR also rewrites `agents.yml`, pinned to the new release.
Do not edit `agents.yml` in a board repo.

## Worked example

[`examples/stepper-ble`](examples/stepper-ble/README.md): a 24 V stepper driver (DRV8711, eight external FETs) with
Bluetooth LE (STM32WB55CG, PCB antenna) on JLCPCB 4-layer, designed with these skills only. Placed, not routed. CI
syncs the kit into it, rebuilds its schematic and runs every gate with KiCad 10.

## Requirements

| For | Needs |
|---|---|
| The tools | Python 3.10+, `pip install -r requirements.txt` (shapely, numpy, scipy, matplotlib) |
| DRC, ERC, netlists, imports, exports | KiCad **10 or later** (`kicad-cli`). Older files are refused |
| `circuit-simulation` | ngspice |
| `pcb-routing` | Java 25, Freerouting |
| `jlc_stock.py`, `fetch_datasheet.py` | Network access (JLCPCB/LCSC) |
| The test suite | Python only: the tests use synthetic KiCad 10 files |

## How it's checked

- **Sources.** Each skill ends with its references. [`docs/research/best-practices-audit.md`](docs/research/best-practices-audit.md)
  audits the skills against primary sources.
- **Tests.** Each script has self-tests. CI runs them, a lint, `build --check` and a sync-and-verify of a consumer.
- **KiCad in CI.** The `example-board` job installs KiCad 10 with [kicad-bot](https://github.com/embedded-pro/kicad-bot),
  syncs the kit into the example, rebuilds its schematic, checks it is the committed circuit, and runs every gate.
- **Real boards.** The tools were measured on a power supply, a 50 V motor driver and a robot controller. Each skill
  says what was measured and what was not.
- **Evals.** [`evals/`](evals/README.md) scores a board repo's cases with and without the kit, and plants known
  defects to score a review.

## Limits

- KiCad 10+ only. No `pcbnew` (SWIG) code.
- Fab profiles: JLCPCB and Seeed. Assembly rules: JLCPCB. Another fab needs a profile in `pcb-design-rules/profiles/`.
- RF rules: 2.4 GHz only.
- The designer routes the critical nets. `pcb-routing` follows clearance and width, not the house style: expect hand tidying.
- `sync.py` (*Update PCB from Schematic*, headless) refuses to replace a back-side footprint. It leaves outline,
  zones and net classes to other tools.
- Some IPC values come from secondary sources until the standards are checked. Each skill marks them.

## Change a rule, agent or skill

1. Edit `rules/`, `agents/` or `skills/`.
2. Run `python3 scripts/hardware_agent_kit.py build`. Changed `rules/shared.md`: also run
   `python3 scripts/hardware_agent_kit.py sync examples/stepper-ble`.
3. Run the checks in [CONTRIBUTING.md](CONTRIBUTING.md).
4. Write Conventional Commit messages (`feat(pcb-copper): ...`, `fix: ...`, `feat!: ...`). Do not edit `VERSION`.
5. Merge the release PR (see *Release*). `sync.yml` opens one PR per board repo.

## Add a vendor

1. Add `adapters/<vendor>.py` with `build(kit)` and `sync(kit, repo_dir, bundles)`.
2. Add it to `ADAPTERS` in `scripts/hardware_agent_kit.py`.
3. Add `agents/<name>/<vendor>.yml` for each agent.

## Release

`release-please.yml` keeps a release PR open on `main`. It sets `VERSION` and `CHANGELOG.md` from the commit titles.
Before 1.0, `feat!` and `feat` bump the minor version; `fix` bumps the patch. Merge the release PR: release-please
tags the merge commit `v<VERSION>` and publishes the release. With the `FOREST_RELEASER_APP_ID` app configured, the
published release starts `sync.yml` (needs the `SYNC_APP_ID` app); otherwise run `sync.yml` by hand.

## License

[MIT](LICENSE). The skills cite vendor documents and standards without reproducing them. Vendor design files used
with `reference-block` stay in the board repo's gitignored `reference/` folder, under the vendor's licence.
Security issues: [SECURITY.md](SECURITY.md).
