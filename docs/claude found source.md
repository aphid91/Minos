Help me find this stuff:
I want to modify the base recipes (speed, productivity, output squares, bridge offsets).
I want to modify the speed and productivity schedules from upgrades
I want to modify the challenge generation logic and difficulty schedule.
I want to modify the cargo visualization
I want to modify the output square visualization

Here's where to find everything:

1. Base Recipes (speed, productivity, output squares, bridge offsets)
recipe.py:148-253 — create_starting_recipes() builds all 7 tier-0 recipes. Key subsections:

Lines 174-207: Belt recipe (I/O offsets)
Lines 209-220: Splitter recipe (1 input, 2 output offsets)
Lines 175-193: Bridge recipe (two minos, gap offsets)
Lines 222-238: Drill, Pylon recipes
Each recipe sets speed, productivity, and extras (BeltExtras, SplitterExtras, BridgeExtras) with input/output offsets in local coordinates.

2. Speed & Productivity Schedules from Upgrades
schedule.py:16-26 — stats_for_tier(entity_type, tier) computes upgraded stats:

speed = min(1.0, 0.25 + 0.5 * tier)
productivity = 1.0 + 0.5 * tier
3. Challenge Generation & Difficulty Schedule
generator.py:27-134 — generate_challenge() and helpers:

Lines 27-55: Main dispatcher — routes to initial or heightened generation
Lines 58-81: _generate_initial_challenge() — tier-0 constraint creation, bridge white-line cells
Lines 84-134: _heighten_challenge() — tier 1+ difficulty ramp: random edge increment, 25% chance to add a new species, bridge white-line extension
4. Cargo Visualization
Two locations:

Shader: camera.frag:110-123 — cargo dot rendering. Inner 40% of cell (d.x < 0.2 && d.y < 0.2), white for electron, HSV-colored for other types. The cargo_hue struct member is at line ~22.
CPU data: board.py:69-72 — _mino_data[mino_id, 1] (MINO_STRUCT) writes cargo_hue = -1.0 (no cargo sentinel) on mino placement.
5. Output Square / Port Visualization
Two locations:

CPU computation: manager.py:743-778 — _compute_port_cells() resolves I/O offsets to world positions for the selected entity. Belt (lines 764-766), splitter (lines 767-770), bridge (lines 771-773), drill/pylon (lines 774-776).
Shader rendering: camera.frag:175-191 — port overlay: diamond shapes (d.x + d.y < 0.35), cyan for input (type 0.0), orange for output (type 1.0). Controlled by port_count and ports[8] uniforms; only active for single-entity selection.