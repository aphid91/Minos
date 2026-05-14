# Polyomino Game & Research Engine — Specification

The guiding principle throughout: **simple as possible, but no simpler**. Every
"open question" lands as a `# TODO` tag with a sensible default.
Any decision that doesn't affect the architectural skeleton is a default.

---

## 0. Glossary

| Term | Meaning |
|---|---|
| **Mino** | A polyomino piece: shape + transform + species + hue + id. As today. |
| **Species** | A Mino's "kind." Determines color, shape, and how it participates in research-board adjacency constraints. Finite set (probably <32). For tetrominos: `{O, I, S, L, Z, T, J}`. |
| **Entity** | A group of one or more Minos with a fixed configuration. The unit of selection, movement, placement, and game logic. Has a type (belt/splitter/bridge/assembler/drill/lab/pylon), a subtype (mk1, mk2, …), and stats (speed, productivity). |
| **Footprint** | The union of grid cells occupied by all Minos in an entity. Used for collision and entity-entity adjacency. |
| **Cargo** | One of 8 types: `{red, orange, yellow, green, sky_blue, blue, purple, electron}`. Carried by logistics entities, consumed by assemblers. |
| **Recipe** | A specification for an entity: cost (cargo bundle), entity-type, Mino configuration, speed, productivity, plus type-specific extras (belt/splitter I/O squares, etc). Produced by completing a research challenge (or one of the 7 starting recipes). |
| **Challenge** | An adjacency-constraint puzzle on the research board. Solving one mints an upgraded recipe. |
| **Research point** | A token, spent to generate a challenge. Earned by accumulating lab output. |
| **Defunct** | State of an entity whose recipe was deleted. Renders gray, doesn't tick, can be manually deleted. |
| **Tick** | One unit of global simulation time. All entities update in a single two-phase pass per tick. |

## 1. Invariants

These hold across both engines and all subsystems.

1. **Engine isolation**: `engine/` has zero graphics or UI dependencies. The new entity/cargo/recipe code lives in `engine/` and stays importable standalone.
2. **IDs are permanent and direct SSBO indices**. Carries over from current Mino system. Entity IDs are a parallel namespace (separate `IdProvider`, separate SSBO if needed).
3. **Mino IDs survive promotion to Entities**. A single-Mino entity wraps its Mino without changing the Mino's id.
4. **Adjacency graph is symmetric**. The Mino graph remains as today. An entity-level graph is *derived* from the Mino graph + entity membership (not stored independently — see §3.1).
5. **Tick model is deterministic**. Same initial state + same input sequence → identical state every tick. Ambiguity (multi-output splitters, multi-lab adjacency) resolved by `update_count % option_count`.
6. **Two-phase tick**: every entity computes its *intent* against the start-of-tick state, then all intents apply. No within-tick cascades.
7. **At most one update per entity per tick**. Speed counter accumulates but excess is discarded.
8. **Off-board cells silently ignored** (carries over from current engine). Entity footprints may hang off the edge.
9. **Cargo is single-unit**. An entity's cargo slot is `Optional[CargoType]`. No counts, no queues.
10. **`MINO_STRUCT` convention extends to `ENTITY_STRUCT`**. Any site that bakes in per-entity GPU layout gets the sentinel.

## 2. Subsystems

```
engine/              [Shared core — no graphics, no UI]
    transform.py        (unchanged)
    mino.py             (unchanged + species enum populated)
    board.py            MinoBoard (unchanged, used by both engines)
    selection_board.py  (unchanged)
    entity.py           NEW: Entity class
    entity_board.py     NEW: EntityBoard wraps MinoBoard, tracks entity membership
    cargo.py            NEW: CargoType enum, cargo helpers
    recipe.py           NEW: Recipe dataclass + recipe registry
    species.py          NEW: Species enum + species→(shape, color) table
    tick.py             NEW: Two-phase tick driver, generic over entity behaviors

game/                [Game-engine-specific logic, no graphics]
    behaviors/
        belt.py
        splitter.py
        bridge.py
        drill.py
        assembler.py
        lab.py
        pylon.py
    ore_patch.py        Ore patch overlay on the board
    inventory.py        Player inventory of placeable recipes
    research_state.py   Per-recipe research point pool, active challenges

research/            [Research-engine-specific logic, no graphics]
    challenge.py        Challenge spec: {species: {required_species: count, …}}
    constraint.py       Adjacency-demand evaluation, per-mino "needs N more X" calc
    generator.py        Challenge generator (heightens parent challenge)
    minter.py           Validation + recipe minting from a solved challenge
    schedule.py         Speed/productivity schedule lookup (A3 from clarifications)

render/              [Existing renderer + new overlays]
    ...                 (existing files)
    overlays/
        cargo.py        Draws cargo indicators on entities
        radius.py       Draws pylon radius disks
        demand.py       Draws per-Mino "needs N more X" circles (research board only)
        defunct.py      Gray tint for defunct entities

ui/                  [Existing ui/viewport + new panels]
    inventory_window.py    NEW
    recipe_window.py       NEW
    research_window.py     NEW (mode switcher: game board ↔ research board)
```

`engine/` is shared. `game/` and `research/` both import from `engine/`. They do not import from each other (the orchestrator routes between them).

## 3. Data Model

### 3.1 Entity

```python
@dataclass
class Entity:
    id: int                       # ENTITY_STRUCT — from EntityIdProvider
    type: EntityType              # belt | splitter | bridge | assembler | drill | lab | pylon
    recipe: Recipe                # the recipe this entity was placed from
    minos: list[Mino]             # the Minos this entity owns
    transform: Transform          # entity-level transform; minos store local offsets from this
    speed: float                  # from recipe; copy for fast access
    productivity: float           # from recipe; copy for fast access
    cargo: Optional[CargoType]    # logistics + drill + pylon use this; None means empty
    update_counter: float         # accumulates each tick; fires when >= 1/speed
    update_count: int             # monotonic count of completed updates (for tiebreaks)
    defunct: bool                 # True if recipe was deleted
    # Type-specific state (only the field for its type is meaningful):
    state: EntityState            # union: AssemblerState | LabState | … | None
```

**Footprint** is *not* stored. It's computed on demand as `union(mino.cells for mino in minos)`. If profiling demands it, cache and invalidate on transform change. `# TODO: cache footprint if hot.`

**Entity transform vs. Mino transforms**: per your confirmation in clarification 1, entities are collections of Minos that transform in lockstep. Storage choice: Minos keep their own transforms; the entity's `transform` is a *bookkeeping reference point* (typically the placement origin) used for rotation anchoring and for storing belt I/O offsets. When an entity moves/rotates, we apply the delta to every constituent Mino's transform — the existing SelectionBoard machinery already does this. A cached union-of-cells footprint sits on the entity for fast neighbor queries.

**Entity-level adjacency**: two entities are adjacent iff any cell in one footprint shares an edge with any cell in the other footprint. Computed by querying the Mino adjacency graph: entity A is adjacent to entity B iff any Mino in A is graph-adjacent to any Mino in B. Cached on the EntityBoard, invalidated on add/remove/move.

### 3.2 EntityBoard

Wraps a `MinoBoard`. Maintains:
- `entities: dict[int, Entity]` — id → entity
- `_mino_to_entity: dict[int, int]` — mino id → entity id (every placed Mino belongs to exactly one entity, possibly a single-Mino entity)
- `_entity_graph: dict[int, set[int]]` — derived from Mino graph + membership. Symmetric.
- `_entity_grid_dirty: bool` — for renderer overlays

Operations: `add(entity)`, `remove(entity_id)`, `move(entity_id, dx, dy)`, `rotate(entity_id, anchor, direction)`, `neighbors(entity_id) -> set[int]`, `entities_in_radius(cell, radius) -> set[int]`.

Collision: an entity can be placed iff every cell in its footprint that lies on the board is empty. Off-board cells silently ignored, as today.

### 3.3 CargoType

```python
class CargoType(IntEnum):
    RED = 0
    ORANGE = 1
    YELLOW = 2
    GREEN = 3
    SKY_BLUE = 4
    BLUE = 5
    PURPLE = 6
    ELECTRON = 7
```

Ore colors map 1:1 to tetromino species colors (7 species × 7 ore colors). Electron is colorless. `# TODO: pentomino mode would need 18 ore colors; the enum is currently sized for tetrominos.`

### 3.4 Recipe

```python
@dataclass(frozen=True)
class Recipe:
    id: int
    name: str                        # editable by player
    entity_type: EntityType
    tier: int                        # 0 for starting recipes, increases by 1 per upgrade
    parent_id: Optional[int]         # recipe this one was researched from
    # Entity shape:
    minos: tuple[MinoTemplate, ...]  # species + local transform for each Mino
    # Cost:
    cost: dict[CargoType, int]       # one ore per footprint cell (by species color) + one electron per Mino
    # Stats:
    speed: float
    productivity: float
    # Type-specific extras:
    extras: RecipeExtras             # belt/splitter I/O offsets, bridge endpoint offsets, etc.
    # Research progress:
    research_threshold: int          # units needed for next research point at this recipe's current tier
    research_progress: int           # current count toward threshold
    research_points: int             # accumulated, available to spend on challenges
```

`MinoTemplate = (species, local_transform)`. A Recipe is the "blueprint"; placing an entity instantiates fresh `Mino` objects from these templates.

`research_threshold` follows infinite-research escalation. Starting threshold and growth function: `# TODO: tune. Default: threshold = 10 * (tier + 1), growth ×1.5 per point earned within a recipe.`

### 3.5 Species

```python
@dataclass(frozen=True)
class Species:
    id: int          # 0..N-1
    name: str        # "L", "T", "I", …
    shape: ndarray   # Nx2 local cells
    color: CargoType # which ore color this species costs
```

Registry of 7 species for tetromino mode. Loaded once at startup.

### 3.6 OrePatch

A separate grid layer over the board. `MinoBoard._ore: dict[(x,y), CargoType]` (sparse — most cells have no ore). A drill placed on cells with ore can extract; the patch is *infinite* for now. `# TODO: finite ore deposits.`

### 3.7 Player State

```python
@dataclass
class PlayerState:
    inventory: Counter[int]                # recipe_id → count of placeable copies
    recipes_by_type: dict[EntityType, list[int]]  # ≤3 per type, configurable
    active_challenges: dict[int, ChallengeInstance]  # recipe_id → in-progress challenge
```

## 4. Tick Model

One tick = one `EntityBoard.tick()` call. Two phases.

**Phase 1 — Intent**: for each entity (iteration order: ascending entity id, for determinism):
1. Increment `update_counter` by `speed`.
2. If `update_counter < 1.0`, skip.
3. Set `update_counter -= 1.0`, clamp to `[0.0, 1.0)` (excess discarded — clarification B).
4. If `defunct`, skip.
5. If entity requires pylon power (assembler/drill/lab) and its footprint doesn't overlap any pylon's radius disk, skip.
6. Otherwise, call the type's `compute_intent(entity, board)` → returns an `Intent` object describing reads/writes.

**Phase 2 — Apply**: collect all intents, resolve conflicts deterministically, apply. Conflicts (two entities trying to pull the same cargo from one source, two entities trying to deposit into one belt) resolved by `(target.update_count % bidder_count)` — same rule as splitter outputs and lab choice.

Intent objects are small dataclasses per behavior (`PullCargoIntent`, `PushCargoIntent`, `ProduceIntent`, `ActivateLabIntent`, `ConsumeOreIntent`). The apply phase is a switch on intent type with a global write-ordering rule: produces and ore-extractions apply first (they create new cargo), then logistics moves, then assembler consumes, then lab activations. `# TODO: revisit order if it causes weird behavior; document any change here.`

Once Phase 2 finishes, increment each entity's `update_count` (only for entities that fired).

## 5. Entity Behaviors

Each behavior implements:
```python
def compute_intent(entity, board) -> Optional[Intent]: ...
def apply(intent, entity, board) -> None: ...
```

### 5.1 Belt

Recipe extras: `input_offset`, `output_offset` (cells adjacent to footprint, rotated with entity).

Intent:
- If `cargo is None`: pull from entity at `input_offset` if it has cargo. `PullCargoIntent(source=entity_at_input, target=self)`.
- Else: push cargo to entity at `output_offset` if it can accept. `PushCargoIntent(source=self, target=entity_at_output)`.

"Can accept" means: target is a logistics entity with `cargo is None`, OR target is an assembler whose recipe still needs that cargo, OR target is a lab/drill/pylon — wait, no — only logistics entities (belt/splitter/bridge) and assemblers accept cargo *via push*. Drills produce cargo from ore; pylons produce electrons; labs don't accept cargo directly. So push-acceptors are `{belt, splitter, bridge, assembler}`.

Belt productivity does nothing yet — clarification 2. `# TODO: define belt productivity semantics.`

### 5.2 Splitter

Recipe extras: `input_offset`, `output_offsets: tuple[Offset, ...]` (≥2, in order picked by player).

Intent:
- If `cargo is None`: pull from `input_offset` (like belt).
- Else: pick output index `update_count % len(output_offsets)`. Push to that entity if it can accept; otherwise do nothing this tick. (We do *not* fall through to the next output — this preserves the round-robin discipline.)

Splitter productivity = number of outputs, baked into the recipe at minting time.

### 5.3 Bridge

Bridge is the only entity allowed to have a disconnected Mino configuration (two adjacency components).

Recipe extras: `input_offset`, `output_offset`. Plus the configuration itself encodes the endpoints' relative positions.

Intent: identical to belt (pull when empty, push when full). The "gap" between endpoints is purely visual/topological — cargo teleports endpoint-to-endpoint.

Bridge productivity = maximum endpoint gap distance, set by schedule (clarification A3, since the challenge layout depends on it).

### 5.4 Drill

Placed on ore patches. Recipe extras: none.

Intent:
- If `cargo is None` and any footprint cell has ore: extract one unit. `ConsumeOreIntent(cell, ore_type)`. Drill's cargo becomes that ore type.
- Else: do nothing.

Drill productivity governs how many units of ore are consumed from the deposit per unit produced. With infinite ore, this is just bookkeeping. `# TODO: when finite ore lands, productivity = deposit-units-consumed per output-unit.`

If a drill's footprint covers cells with multiple ore colors, pick by `update_count % len(distinct_ore_colors_under_footprint)` over the sorted list of colors present.

### 5.5 Assembler

Recipe extras: target `Recipe` to produce (settable by player after placement).

State: `remaining_cost: dict[CargoType, int]`, initialized to the target recipe's cost.

Intent:
- Inspect each adjacent entity that has cargo. Determine which ones have cargo the assembler still needs (`remaining_cost[their_cargo] > 0`).
- Build a `ConsumeCargoIntent` listing the (adjacent_entity_id, cargo_type) pairs to consume this tick. The assembler will not consume cargo it doesn't need (clarification: "Assemblers never consume more resources than they need").
- If, *after* this consumption, `remaining_cost` is all zero: also emit a `ProduceIntent`. The product:
  - Check adjacent idle labs whose selected recipe matches this assembler's recipe.
  - If any exist, pick by `update_count % count` → emit `ActivateLabIntent(target)`. Output is consumed.
  - Otherwise: output goes to player inventory.
  - Reset `remaining_cost` to recipe's cost.

Assembler productivity divides the cost: at productivity P, the assembler's `remaining_cost` is `recipe.cost / P` (rounded up per cargo type). `# TODO: rounding policy — currently ceil. Revisit when productivity formulas land.`

Conflict resolution in Phase 2: if two assemblers try to consume the same cargo unit from one source, the source's `update_count % bidder_count` picks which assembler wins.

### 5.6 Lab

Recipe extras: target `Recipe` to research (settable by player).

State: `idle: bool` (True at start).

Intent:
- If idle: emit no intent. (Activation comes from an adjacent assembler in Phase 2.)
- If active: emit `ProduceResearchIntent(target_recipe)`. Apply: increment that recipe's `research_progress`; if it crosses `research_threshold`, award a research point and update the threshold.

Lab productivity: how many adjacent assembler completions are required to activate the lab once. Default productivity 1.0 = one activation per completion. `# TODO: tune.`

### 5.7 Pylon

Recipe extras: none.

State: none.

Intent:
- If `cargo is None`: emit `ProduceIntent(CargoType.ELECTRON)`. The pylon's own cargo slot becomes ELECTRON. Belts/splitters/bridges/assemblers pull from it like from a drill (clarification 17).
- Else: do nothing.

Pylon's **radius effect** is independent of its cargo state. The radius is always active and is determined by productivity (= Euclidean disk from footprint centroid, radius = productivity × base_radius). `# TODO: base_radius constant — default 3.0 cells.`

Pylon power gating: assemblers, drills, and labs check at the start of their intent computation whether their footprint intersects any pylon's radius disk. If not, skip. Computed by: for each footprint cell, distance from cell-center to pylon-centroid ≤ radius.

## 6. Research Engine

### 6.1 Mode switch

The orchestrator has a `mode: Literal['game', 'research']`. The render target, board, and active UI panels switch based on mode. Game state is preserved when switching to research and vice versa. Only one research challenge is "active" at a time on the research board; the rest are stored in `PlayerState.active_challenges` and can be swapped in without spending points.

### 6.2 Challenge

```python
@dataclass
class Challenge:
    constraints: dict[SpeciesId, dict[SpeciesId, int]]
    # Bridges only:
    white_line_cells: Optional[tuple[Cell, ...]]
    # Parent linkage:
    parent_recipe_id: int
    # Cached, computed once:
    palette_species: frozenset[SpeciesId]  # union of keys and values in constraints
```

### 6.3 Constraint evaluation

For each Mino on the research board, count its actual species-neighbors and compare to its species' demand.

```python
def demand_status(mino, board) -> dict[SpeciesId, int]:
    """For mino's species, returns {species: remaining_need} for each demand."""
    demands = challenge.constraints.get(mino.species, {})
    actual = Counter(n.species for n in board.neighbors(mino.id))
    return {s: max(0, need - actual[s]) for s, need in demands.items()}
```

A Mino is **satisfied** if all values in its demand_status are 0. The challenge is **solvable** if every placed Mino is satisfied AND every species listed in `constraints` (keys + values) has at least one placed instance — clarification C confirmed the palette is the union, and validation requires that union to be non-empty.

For bridges: additionally, the placed Minos must form exactly two connected components (in the entity-adjacency sense over the placed Minos), one adjacent to the top of the white line, one adjacent to the bottom.

### 6.4 Per-Mino demand indicators

For each placed Mino on the research board, render small colored circles next to it for each unmet demand. Circle color = demanded species' color, inscribed number = remaining count. Drawn by `render/overlays/demand.py`. Game board does *not* render these — research board only.

This is the minimum viable indicator UI for hand-validating the constraint system, per your guidance.

### 6.5 Solving and minting

The player clicks a "complete" button. The minter:
1. Validates: all placed Minos satisfied, every constraint species represented, bridge two-component rule if bridge.
2. If invalid: highlight unsatisfied Minos and refuse.
3. If valid:
   - Compute new recipe: footprint = union of placed Mino cells; cost = (one ore per footprint cell, colored by Mino species) + (one electron per Mino); minos = the placed configuration; tier = parent.tier + 1; speed/productivity from `research/schedule.py` (clarification A3).
   - For belt/splitter recipes: enter post-validation "pick I/O" mode; player clicks cells adjacent to footprint to set input and output offsets.
   - For bridge: I/O offsets derived from white-line position (input adjacent to bottom endpoint, output adjacent to top — or player-picked, `# TODO: decide`).
   - Add the recipe to player's `recipes_by_type[entity_type]`. If this exceeds the per-type limit (default 3), prompt to delete one. Deleted recipe's placed entities become defunct; inventory copies removed.
4. Clear the research board, close the challenge.

### 6.6 Challenge generation

The generator takes a parent recipe and produces a "heightened" challenge.

Default heightening rules (`# TODO: tune all of these`):
- Add +1 to one random constraint value.
- 25% chance: add a new species to the constraint dict with a small demand.
- For bridges: white-line length = parent white-line length + 1.
- Tier 0 starting challenges are degenerate: a single species, no demands (any single-Mino placement satisfies). This guarantees the 7 starting recipes can be minted by the same code path that mints upgrades, even though in practice they're generated at game start without player input.

### 6.7 Schedule

```python
# research/schedule.py
def stats_for_tier(entity_type: EntityType, tier: int) -> tuple[float, float]:
    """Returns (speed, productivity) for a recipe at this tier of this entity type."""
    # Default schedule per clarification A: starting speed 0.25, +0.5 per tier (capped at 1.0
    # until sub-ticks land), starting productivity 1.0, +0.5 per tier.
    speed = min(1.0, 0.25 + 0.5 * tier)
    productivity = 1.0 + 0.5 * tier
    return speed, productivity
```

Per-entity-type overrides land as a `# TODO`. The function signature is the swap-in point for formula-based stats (A3): later, this can read the candidate solution's Mino count/species mix and compute stats, while still acting as a "schedule" for bridges (which must know productivity before challenge generation).

## 7. Rendering

Engine changes are minimal:
- The existing fullscreen-quad shader continues to color cells by Mino. Entities have no rendering of their own — they're visualized via their Minos.
- New overlays (separate render passes, all single-draw-call where possible):
  - **Cargo**: a small colored dot at the centroid of each cargo-carrying entity. Cargo type → ore color.
  - **Pylon radius**: a translucent disk centered on each pylon's centroid, radius = `productivity × base_radius`.
  - **Defunct tint**: a gray multiplicative tint over defunct entities (clarification: gray, no X/skull).
  - **Demand indicators**: research board only. Colored circles with inscribed numbers next to each Mino with unmet demands.
  - **White line** (research board, bridge challenges): white-tinted cells, non-selectable.

Implementation: each overlay is a separate fragment shader pass that reads the entity SSBO (or a small per-overlay buffer). The cargo and defunct overlays can share a pass since both are per-entity scalar fields. Pylon radii probably want their own pass (instanced disks). Demand indicators want their own pass (text rendering — or, MVP, just colored squares; `# TODO: text rendering`).

## 8. UI

Two new windows (using the `viewport.py` pattern):

- **Inventory window**: shows `PlayerState.inventory`. Click a recipe to enter placement mode. Placement mode adds a ghost entity at the cursor; left-click places, right-click cancels.
- **Recipe window**: lists all recipes per type. Each row shows name, tier, speed, productivity, research progress bar, research points, "spend point to generate challenge" button, "delete recipe" button. Selecting a recipe shows full details and (for placed assemblers/labs) the option to assign it to a selected entity.

Plus a mode-switch button in the top bar: `[Game Board] [Research Board (recipe_name)]`.

## 9. Starting State

On new game:
1. Generate 7 starting recipes — one per entity type — each assigned a random tetromino species. Cost = `{species_color: 4, electron: 1}`, speed 0.25, productivity 1.0, tier 0. Bridge starting recipe = two identical Minos randomly rotated and offset such that one is adjacent to the top of a central square and the other to the bottom; cost `{species_color: 8, electron: 2}`.
2. Give the player some starting inventory. Default: 5 of each recipe. `# TODO: tune.`
3. Generate an ore patch layout. Default: one patch per ore color, randomly placed, ~5 cells each. `# TODO: real patch generation.`
4. Start in game mode.

## 10. Implementation Order

Each step is independently testable and produces a runnable artifact. No step depends on a later step's behavior.

**Step 1 — Entity refactor (no new behavior).**
Introduce `Entity`, `EntityBoard`. Promote every existing Mino to a single-Mino entity. Selection/move/rotate/delete now operate on entities (multi-Mino selection becomes a set of single-Mino entities). All current tests still pass; UI behavior identical.

*Acceptance*: place 10 minos manually, drag-select 5, rotate them, move them, delete them. All current functionality works through the new entity layer.

**Step 2 — Species & registry.**
Populate `species.py` with the 7 tetrominos. Every Mino has a non-None species. Hue computed from species color, not random. Engine-level test: create one Mino of each species, verify shape and color.

*Acceptance*: 7 single-species Minos visible on the board, each correct shape and color.

**Step 3 — Recipe & inventory plumbing.**
Implement `Recipe`, `PlayerState`, `inventory_window.py`, `recipe_window.py`. Hardcode the 7 starting recipes. Player can click an inventory item to enter placement mode and place a ghost. No cost-checking yet; placement always succeeds.

*Acceptance*: place a recipe from inventory, see the entity on the board, see inventory count decrement.

**Step 4 — Tick driver.**
Implement `tick.py` with two-phase update. No behaviors yet — just the scaffolding. Add a tick counter to the UI and a "step tick" button.

*Acceptance*: clicking "step tick" advances entity `update_counter`s correctly; firing happens at the right cadence per speed.

**Step 5 — Cargo + belts.**
Implement `CargoType`, belt behavior, push-acceptor rule. Hack: a debug UI button to "spawn cargo on selected belt." Place a chain of belts, spawn cargo, watch it move.

*Acceptance*: chain of 5 belts, cargo enters one end, exits the other after the expected number of ticks.

**Step 6 — Splitters & bridges.**
Splitter round-robin; bridge teleport endpoint-to-endpoint. Test with hand-built layouts.

*Acceptance*: splitter alternates between outputs; bridge moves cargo across a gap.

**Step 7 — Ore patches & drills.**
Add `_ore` overlay to MinoBoard. Drill behavior. Hand-place ore in the UI for now.

*Acceptance*: place ore, place drill on ore, drill accumulates cargo, belt pulls from drill, cargo flows.

**Step 8 — Pylons & power gating.**
Pylon produces electrons. Radius computation + gating for assemblers/drills/labs. Render radius disks.

*Acceptance*: drill outside pylon radius doesn't tick; inside, it does. Pylon produces electrons that belts can move.

*Note (from Step 6)*: Use the single-selection extra view pattern (same approach as port overlay) for pylon radius rendering: show the radius disk only when exactly one pylon is selected. Pass radius/centroid data as shader uniforms, same as port visualization. Extending these single-selection extra visuals (ports, pylon radius) to multiple selections is deferred to a future step.

**Step 9 — Assemblers.**
Assembler consumes adjacent cargo, completes recipe, deposits to inventory. Recipe assignment UI on selected assembler.

*Acceptance*: build a full chain — drills feeding belts feeding assembler — and produce a belt mk0 into inventory.

**Step 10 — Labs & research progress.**
Lab idle/active state, activation by adjacent assembler completion. Research progress accrual + research point award. UI shows progress bars and point counts.

*Acceptance*: production chain feeds assembler which feeds adjacent lab, research points accrue.

**Step 11 — Research engine: board, constraints, demand indicators.**
Mode switch. Research board with palette of species (filtered by active challenge's constraint species union). Per-Mino demand indicators rendered. Hand-built test challenges.

*Acceptance*: place Minos on research board, see demand circles update, hand-validate that demands are correctly tracked.

**Step 12 — Challenge generation + recipe minting.**
Generator produces a challenge from a parent recipe; minter validates and produces an upgraded recipe. Post-validation I/O picking for belt/splitter. Bridge white-line rendering and two-component validation.

*Acceptance*: spend a research point, get a challenge, solve it, mint an upgraded belt recipe, place it from inventory, verify it ticks at the new speed.

**Step 13 — Defunct handling + recipe limits.**
Per-type recipe limit (default 3). On exceed, prompt deletion. Deleted recipe's placed entities → defunct (gray tint, don't tick). Inventory copies removed.

*Acceptance*: mint a 4th belt recipe, delete one, see existing placed belts of the deleted recipe go gray and stop ticking.

After Step 13 the system is feature-complete for the MVP. Subsequent work is tuning, polish, and resolving the `# TODO` list.

## 11. Open Questions Tracked as `# TODO`

Listed for visibility. Each has a sensible default already in the spec; these are revisit points.

1. Belt productivity semantics (currently no-op).
2. Footprint caching on Entity (currently recomputed).
3. Finite ore deposits + drill productivity meaning.
4. Pentomino mode (CargoType enum sizing, species count).
5. Tick apply-phase ordering (currently: produce/extract → logistics → assembler consume → lab activate).
6. Lab productivity tuning (currently 1.0 = one completion per activation).
7. Assembler productivity rounding policy (currently ceil).
8. Pylon base_radius constant (currently 3.0 cells).
9. Research threshold formula and growth (currently `10 * (tier+1)`, ×1.5 growth).
10. Per-entity-type stat schedule overrides.
11. Challenge generator heightening rules.
12. Bridge recipe I/O offset choice (player-pick vs. derived).
13. Starting inventory counts.
14. Ore patch generation.
15. Text rendering for demand indicator numbers.

---

## 12. Notes for Implementation

- The current engine's separation of concerns (`engine/` zero-graphics, dirty flags, MINO_STRUCT sentinel) extends directly. Add `ENTITY_STRUCT` as a parallel sentinel.
- Entity IDs use a new `EntityIdProvider` singleton in `engine/entity.py`, independent of the Mino `IdProvider`. Both cap at their own MAX.
- The two-phase tick is the heart of correctness. Write its tests first (per Step 4). Behaviors are easy once the framework is sound.
- The research engine is *almost* the current engine plus the constraint overlay. Don't fork it — share `MinoBoard` and `SelectionBoard`, just swap in a different orchestrator and palette.
- Determinism: a fixed RNG seed produces a fixed game. Random calls (starting recipe species, bridge starting orientation, ore patch placement, challenge generation) all draw from a single seeded RNG owned by the orchestrator. Tick logic itself uses no randomness — all ambiguity is `update_count % n`.

# Prompt: 
This spec was generated from a large prompt. I include it here for posterity. The spec above is considered the ground truth, but this prompt may provide some insight into my intent: Consider this NOTES.md document. It represents the current state of a Polyomino engine. This engine will be the foundation of a game which I want to specify. There are many unknowns yet, but it is time to organize thoughts and start thinking about implementation.

The game shares many features with factorio. There will be:
1. Entities. An entity is a group of one or more Minos with a fixed configuration. Except in rare circumstances, all entities will consist of a connected (connected as in, the adjacency graph is connected) configuration of Minos. The union of cells occupied by all the Minos in an entity will be called a "Footprint". Entities will be selectable, movable, placeable, etc. Just as Minos currently are. Selecting, moving, placing, deleting, etc. of an entity will move/place/delete all Minos in the entity. Individual Minos as they are now will no longer exist. They will be promoted to entities with a single Mino. The player will have an inventory of Entities they can place on the game board. Deleting an entity adds it back to the inventory. Entities will have types. The main types will be: belt, splitter, bridge, Assembler, Drill, Lab, Pylon. There will be subtypes of each entity type (assembler mk1, assembler mk2, etc). Each entity will have two (maybe more later) "stats", nominally referred to as "speed" and "productivity". Speed governs the frequency with which this entity updates: how fast does the belt/splitter/bridge move its cargo, how fast does the assembler craft its recipe, how fast does the Drill produce more ore, how fast does the lab process research, how fast does the pylon produce more electrons. Productivity varies a bit by type: Belts/Splitters/Bridges it determines how many "OPEN QUESTION"/"OPEN QUESTION"/"OPEN QUESTION" (respectively) the entity can support. For Assemblers/drills/Labs, productivity determines how many input units of ore/"Ore still in the deposit"/"Finished products" are required for one unit of output to each of Assemblers/drills/Labs respectively. Productivity for pylons determines the radius of their effect.

2. Logistics. Belts, splitters, and bridges are Logistics entities. Logistics entities move "Cargo". There are 8 basic types of cargo: 7 colors of ore: Red, orange, yellow, green, sky blue, blue, and purple, plus colorless "electrons". An entity can only carry one kind of cargo at a time. Whether more than one unit of cargo can be moved at a time is an open question. The basic belt is a single Mino (Indeed, all basic entities except bridge are a single mino) and has one input and one output square chosen from among the cells adjacent to its occupied squares. Whenever the belt updates, it tries to move cargo from an Entity occupying the input square to itself, if this belt is currently empty. Or, if it currently has cargo, this belt tries to move its cargo to an entity occupying the output square. The basic splitter has 1 input square and 2 output squares chosen like the belt. Each time the splitter updates, it behaves just like a belt, but toggles between the two output squares. Bridge entities are the only entity type that are permitted to consist of two disconnected adjacency components instead of one. The basic bridge is a pair of identical Minos, which are both adjacent to a single square. The bridge has an input and an output square just like the belt. Whenever a bridge updates, it tries to move a cargo from the entity occupying input square to itself if it is empty, or move from itself to the entity occupying the output square, just like belt. 
 
3. Production. Assemblers, drills, pylons, and labs are production entities. Drills must be placed on ore patches (7 different colors of ore patch). Whenever a drill updates, if it is empty, it removes ore from the deposit underneath its footprint and adds that ore to itself. Otherwise it does nothing. Each Assembler will be assigned a "recipe" which will dictate a cost and a product: "5 red ore, 3 blue ore, 8 electrons -> 'Belt mk2' " for example. Each time an assembler updates, it attempts to 'consume' the appropriate cost resources from adjacent belts, splitters, bridges, pylons, or drills. When a cargo is consumed this way, it disappears and the remaining cost on the assembler ticks down. For example, maybe the assembler is adjacent to two different belt entities, and a drill. The drill has a red ore cargo, the 2 belts each have a blue ore cargo. The assembler updates and consumes all three, reducing its remaining cost to produce a belt mk 2 to "4 red ore, 1 blue ore, 8 electrons". Assemblers never consume more resources than they need for the current recipe. If, on update, the assembler has everything it needs, it is said to "complete a recipe" and it produces the output and resets all the costs. Ouptut of assemblers go directly to the player's inventory, unless an idle lab with matching recipe is adjacent to the assembler. If so, the output is consumed and the lab becomes 'active' instead of idle. Whenever a lab updates, it does nothing if idle, if it is active, it produces a unit of research associated with the recipe that was selected for it and returns to idle. Sticking with our example, say this lab has belt mk2 selected and was activated by the completion of an adjacent assembler (also with recipe belt mk2 selected). It produces one unit of "belt mk2 research" and returns to idle. Whenever a pylon updates, if it is empty, it produces an electron. Electrons can be carried by belts, or they can be directly consumed by an adjacent assembler. Pylons also have a radius. Assemblers, labs, and drills only function when their footprint overlaps with one or more pylon radii.
4. Research. All research has the shape of infinite research in factorio. Any existing recipe may be 'upgraded/researched' by placing labs next to assemblers producing that recipe. Each recipe has a "units required until next upgrade". Each time this research count is reached, the number required for the following upgrade increases. When a research count is reached, the player has an opportunity to create a new recipe and name it. This recipe immediately becomes available for all assemblers that meet the requirements. Assembler requirements are an open question. possible flavors include: the assembler's speed or productivity must exceed some value, or the assembler's footprint must be larger than the footprint of the entity produced by the recipe, or the assembler's entity must include all the species of Mino that are present in the recipe's entity. We will probably want to limit the player to some finite number of recipes per entity type. For example, maybe the limit is 3 and the player has 3 different belt recipes. When they try to create a new belt recipe after completing a research, they will be prompted to delete an old one. All the belts that were produced from that recipe become "defunct" and are instantly deleted from the game board/inventory. (or maybe they just cease to function and can be deleted manually). Each new recipe has its own escalating infinite research. The starting number of units required for the first tier of this research should probably be based on some combination of speed and productivity stats, and or possibly depend on number of cells in the entity footprint, or number of Mino types in recipe entity.
5. New recipes: This is a major departure from factorio. There are no "production chains" where iron ore -> iron plate -> iron gear.. etc. Each recipe is a final good, an entity headed straight to the player's inventory to be placed later, or instantly consumed by an adjacent lab. Cargo/recipe costs are strictly ore + electrons. Instead, by accumulating research in a given recipe, the player will have the opportunity to 'try' and create a new recipe once per infinite research tier. Call a completed research tier a "research point". The player has 0 or more research points for each recipe available to them. The infinite research tiers ensure that each research point for a given recipe is harder to acquire than the last. Each research point can be spent to generate a 'challenge' which the player can attempt. This attempt will take place in a separate instance of the polyomino engine on a separate, smaller gameboard called the "research board". On the research board, the player will select a recipe for which they have one or more research points. Selecting a recipe will consume a point and generate a 'challenge'. The player may complete the challenge, which results in a new, upgraded recipe. Or, if they have more points to spend, the player may choose to abandon the challenge, in which case another point is spent and a new challenge generated. Unfinished challenges can be put on hold, so that the player may switch between active challenges for different recipes without spending points. Only one active challenge per recipe is allowed. If the player gets stuck they must abandon that challenge, spending another of that recipe's research points.
The challenge consists of a subgame played on the research board. An example challenge, assuming we use the standard colors and names for tetrominos is {L: 2S, S: 3L}. This means the player must create a Mino configuration using only L and S Minos (as many as they want, at least one of each). The challenge can be completed by pressing a "complete" button while satisfying the requirements. {L: 2S, T: 3L} means every L must be adjacent to 2 or more T Minos, and every T must be adjacent to 3 or more L Minos. when the player has met these requirements on the research board, they may press complete to validate the solution. Suppose they satisfy these requirements by placing 4 T Minos and 3 L minos. This would create a new recipe with costs == 4*4 purple ore, 3*4 orange ore and (3+4) electrons. Thus the recipe cost is one ore per footprint square (broken down by color of Mino) and one electron per Mino (this may change in the future, but is a reasonable starting place). The new entity created consists of the Minos in the solution. So this new entity will have a footprint and cost determined by the player's solution to the challenge. The speed and productivity stats will be some upgrade from the speed and productivity of the recipe we are upgrading. The challenge will be some heightening of the challenge that produced the recipe we are upgrading. (For example, maybe we are doing research on a belt that was made of 1 L and one T (cost 1 purple ore, 1 orange ore, 2 electrons) , generated from the challenge {L: 1T, T:1L}. Maybe the old recipe had speed 1.0, productivity 1.0, and the new recipe will have speed 1.5, productivity 1.0). In this way, the player starts with simple recipes and tries to satisfy increasingly challenging adjacency constraint networks to upgrade their slow/inefficient entities. Because any recipe can be infinitely researched, they are free to try many different possible upgrades to a given recipe, maybe with different speed/ productivity numbers, different costs and footprints, different Mino varieties, etc. The tech tree is thus procedural, limited in depth by the difficulty of the challenges, limited in breadth by the escalating research costs and the productivity of their infinite research engine.

Belt/splitter recipes require the selection of input/output squares. This should be done on the research board after validation. The player should be able to "customize" any existing recipe. This gives them the option to rename it, and or select new input/output squares for belts/splitters.
Bridge challenges have a wrinkle: There will be one or more squares (how many squares? OPEN QUESTION. It will certainly increase as research depth increases. Maybe just goes up by one compared to the bridge recipe we are upgrading?) in the middle of the research board which are in a vertical line. These will have a white color and null species. In order for a bridge challenge to be completed, there must be exactly two connected components (instead of exactly one), one of which shares/ is adjacent to the top edge of the vertical white line, and the other of which shares/ is adjacent to the bottom of the white line. This white line of squares is a Mino: forbids collisions. But it is not selectable, deletable or movable, and it doesn't exist outside the research board.

--Minos will have species. There will be only a few species (probably less than 32). Example species: I tetromino (sky blue, shape is four squares in a line). A Mino's species is what determines how it interacts with the adjacency challenge system on the research board. Entities on the game board may eventually care about the species counts in their mino constituents, like in the proposed assembler recipe requirements discussed in #4. Or, maybe belts are better at moving cargo when the belt entity has many minos of that type? It's an open question.  Every mino of a given species will have the same color and shape array. 

Assuming we stick with tetrominos as our core Mino size:
There will be 7 starting recipes: belt0, splitter0, bridge0, assembler0, pylon0, drill0, and lab0. With the exception of bridge0, these recipes produce an entity with a single Mino. bridge0 will have a recipe with two identical minos adjacent to a single square. These two minos should be randomly rotated and offset but such that one is adjacent to the top edge of the central square, and the other is adjacent to the bottom edge of the central square. Each recipe will be assigned a random mino from the 7 chiral tetrominos: {O, I, S, L, Z, T, J}. The recipe cost will be equal to {4 COLOR_ore, 1 electron} where COLOR matches the color of the tetromino (standard cost: footprint color ore and mino count electrons). bridge0 should accordingly be {8 ore, 2 electrons}. Speed and productivity should all be 1.0 for these recipes.

Whenever there is ambiguity, like with the two splitter outputs, or if there are two idle labs adjacent to an assembler when it finishes a recipe, it is settled by a simple (entity_update_count % option_count) so that we loop through all the choices. 

The engine we have now, the engine described by NOTES.md, will be bifurcated into a game engine, and a research engine. 
- The game engine will have to support entities rather than minos, as the core object. In practice this probably involves an entity class featuring a set of Minos and a single "footprint Mino" that handles collisions and transforms for the whole entity? Or maybe we can just treat each entity purely as a collection of Minos that are always selected/ deselected in concert? That's simpler... Open question.
- The research engine will need to feature adjacency demand satisfaction logic and rendering (little colored circles with a number. "Needs 2 more blue" would be a little blue circle with a 2 inscribed. Etc.). But aside from bolting on these new features, I think the research engine is nearly complete and needn't change too much.

Note that the choice of 7 ore types is based on an assumption that we are working almost entirely with Tetrominos. We may later want a pentomino version with 18 ore types. I avoid specifying the shape/size of Minos in many places so that we don't build in any unnecessary assumptions about tetrominos into the engines themselves.

We must organize all these requirements and ideas into a more thorough spec, and identify more clearly where all the open questions lie. I expect you have many questions for me to flesh out your understanding. Any issue where we leave an open question should just become a #TODO tag in the codebase with some easily removed, sensible default behavior as a stopgap.
Once we are on the same page, we must split the logic into subsystems, architect their interaction and determine an implementation order with a sequence of clear, testable components. Once our work is done, I will deliver the document to claude code, where the actual codebase will be modified.