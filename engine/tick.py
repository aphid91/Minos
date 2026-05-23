"""Two-phase tick driver (Section 4 of the game spec).

Drives entity behaviors each tick: Phase 1 computes intents against
start-of-tick state, Phase 2 applies them.  Belt behavior (Step 5)
is the first implemented behavior.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .entity_type import EntityType
from .cargo import CARGO_HUES, CargoType
from .recipe import BeltExtras, SplitterExtras, BridgeExtras, SingleOutputExtras
from .schedule import GLOBAL_STAT_MODS
from .machine_restrictions import (
    is_recipe_legal, is_drill_blocked, is_drill_half_speed,
    is_cargo_blocked, is_transport_half_speed,
)

if TYPE_CHECKING:
    from .entity_board import EntityBoard
    from .entity import Entity


# ── Profiling ────────────────────────────────────────────────────

PROFILING_ENABLED = False

_PROFILE_INTERVAL = 60  # print summary every N ticks

_profile_data = {
    'tick_total': 0.0,
    'entity_sort': 0.0,
    'powered_cells': 0.0,
    'phase1_intent': 0.0,
    'phase2_resolve_apply': 0.0,
    'post_apply': 0.0,
    'tick_count': 0,
    'entity_count': 0,
    'fired_count': 0,
    'intent_count': 0,
}


def _print_tick_profile():
    d = _profile_data
    n = d['tick_count']
    if n == 0:
        return
    print(f"=== TICK PROFILE ({n} ticks) ===")
    print(f"  Total tick:        {d['tick_total']*1000/n:7.2f} ms/tick  ({d['tick_total']*1000:7.1f} ms total)")
    print(f"  Entity sort:       {d['entity_sort']*1000/n:7.2f} ms/tick")
    print(f"  Powered cells:     {d['powered_cells']*1000/n:7.2f} ms/tick")
    print(f"  Phase 1 (intent):  {d['phase1_intent']*1000/n:7.2f} ms/tick")
    print(f"  Phase 2 (apply):   {d['phase2_resolve_apply']*1000/n:7.2f} ms/tick")
    print(f"  Post-apply:        {d['post_apply']*1000/n:7.2f} ms/tick")
    print(f"  Avg entities:      {d['entity_count']//n}")
    print(f"  Avg fired:         {d['fired_count']//n}")
    print(f"  Avg intents:       {d['intent_count']//n}")
    print(f"{'='*40}")
    for k in d:
        d[k] = 0


# ── Intent dataclasses ────────────────────────────────────────────

@dataclass
class PullCargoIntent:
    """Entity wants to pull cargo from a source."""
    puller_id: int    # the empty entity pulling
    source_id: int    # entity being pulled from (has cargo, output points at puller)


@dataclass
class SelfProduceIntent:
    """Drill/pylon produces cargo into its own slot."""
    entity_id: int
    cargo_type: int   # CargoType value


@dataclass
class ConsumeCargoIntent:
    """Assembler consumes cargo from an adjacent entity (cargo is destroyed)."""
    assembler_id: int   # the consuming assembler
    source_id: int      # entity whose cargo will be consumed
    cargo_type: int     # CargoType value being consumed


@dataclass
class ProduceResearchIntent:
    """Active lab produces one unit of research toward its target recipe."""
    lab_id: int
    target_recipe_id: int


# ── Offset rotation (matches Transform._ROT row-vector convention) ──

_ROT_OFFSETS = [
    lambda x, y: (x, y),       # orientation 0: identity
    lambda x, y: (-y, x),      # orientation 1: 90 CCW
    lambda x, y: (-x, -y),     # orientation 2: 180
    lambda x, y: (y, -x),      # orientation 3: 270 CCW
]


def _world_offset(offset, orientation, world_x, world_y):
    """Rotate a local offset by orientation and translate to world coords."""
    rx, ry = _ROT_OFFSETS[orientation](offset[0], offset[1])
    return (world_x + rx, world_y + ry)


# ── Transport entity types (belt/splitter/bridge) ─────────────────

_TRANSPORT_TYPES = frozenset({
    EntityType.BELT,
    EntityType.SPLITTER,
    EntityType.BRIDGE,
})


# ── Pull-source discovery ─────────────────────────────────────────

_PULL_SOURCES = frozenset({
    EntityType.BELT,
    EntityType.SPLITTER,
    EntityType.BRIDGE,
    EntityType.DRILL,
    EntityType.PYLON,
})


def _find_pull_sources(entity, entity_board):
    """Find entities whose output port targets a cell in entity's footprint.

    Returns a list of source entities that have cargo and whose output port
    (rotated to world coords) overlaps the receiver's footprint.
    Splitter sources are only valid if their active output index points at us.

    Uses spatial lookup: for each cell adjacent to the receiver's footprint,
    find the entity there and check if its output port points at us.
    """
    # Compute receiver's footprint cells
    footprint = set()
    for mino in entity.minos:
        for cell in mino.world_cells():
            footprint.add((int(cell[0]), int(cell[1])))

    # Find candidate entities by scanning cells adjacent to our footprint
    sources = []
    seen = set()
    own_id = entity.id

    for fx, fy in footprint:
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = fx + dx, fy + dy
            if (nx, ny) in footprint:
                continue
            adj = entity_board.entity_at(nx, ny)
            if adj is None or adj.id == own_id or adj.id in seen:
                continue
            seen.add(adj.id)

            if adj.entity_type not in _PULL_SOURCES:
                continue
            if adj.cargo is None:
                continue

            extras = adj.extras
            if extras is None:
                continue

            adj_mino = adj.minos[0]
            adj_wx = adj_mino.transform.x
            adj_wy = adj_mino.transform.y
            adj_orient = adj_mino.transform.orientation

            if isinstance(extras, SplitterExtras):
                # Check if any output offset points at our footprint
                for offset in extras.output_offsets:
                    ox, oy = _world_offset(offset, adj_orient, adj_wx, adj_wy)
                    if (ox, oy) in footprint:
                        sources.append(adj)
                        break
            else:
                # BeltExtras, BridgeExtras, SingleOutputExtras all have output_offset
                ox, oy = _world_offset(extras.output_offset, adj_orient, adj_wx, adj_wy)
                if (ox, oy) in footprint:
                    sources.append(adj)

    return sources


# ── Cargo visual sync helper ─────────────────────────────────────

def _sync_cargo_visual(entity, mino_board):
    """Update mino_data cargo_hue for all minos in entity."""
    if entity.cargo is not None:
        hue = CARGO_HUES[entity.cargo]
        cargo_hue = hue if hue is not None else 1.0  # 1.0 = white sentinel for electron
    else:
        cargo_hue = -1.0  # no cargo sentinel
    for mino in entity.minos:
        mino_board._mino_data[mino._id, 1] = cargo_hue
    mino_board._mino_data_dirty = True


# ── Belt behavior ─────────────────────────────────────────────────

def _compute_belt_intent(entity, entity_board):
    """Compute a belt's intent: pull from a valid source when empty."""
    if entity.cargo is not None:
        return None  # Has cargo: hold until someone pulls from us

    sources = _find_pull_sources(entity, entity_board)
    if not sources:
        return None

    if len(sources) == 1:
        source = sources[0]
    else:
        sources.sort(key=lambda e: e.id)
        source = sources[entity.activation_count % len(sources)]

    # Transport color restrictions
    if source.cargo is not None:
        if is_cargo_blocked(entity, source.cargo):
            return None
        if is_transport_half_speed(entity, source.cargo) and entity.local_tick_count % 2 == 0:
            return None

    return PullCargoIntent(puller_id=entity.id, source_id=source.id)


# ── Splitter behavior ────────────────────────────────────────────

def _compute_splitter_intent(entity, entity_board):
    """Compute a splitter's intent: pull from a valid source when empty.

    The splitter's round-robin output discipline is enforced at the source
    side — downstream entities check the splitter's active output index via
    _find_pull_sources before they can pull from it.
    """
    if entity.cargo is not None:
        return None  # Has cargo: hold until downstream pulls from us

    sources = _find_pull_sources(entity, entity_board)
    if not sources:
        return None

    if len(sources) == 1:
        source = sources[0]
    else:
        sources.sort(key=lambda e: e.id)
        source = sources[entity.activation_count % len(sources)]

    # Transport color restrictions
    if source.cargo is not None:
        if is_cargo_blocked(entity, source.cargo):
            return None
        if is_transport_half_speed(entity, source.cargo) and entity.local_tick_count % 2 == 0:
            return None

    return PullCargoIntent(puller_id=entity.id, source_id=source.id)


# ── Bridge behavior ──────────────────────────────────────────────

def _compute_bridge_intent(entity, entity_board):
    """Compute a bridge's intent: pull from a valid source when empty.

    The "teleport" is emergent: the bridge has one cargo slot and its I/O
    offsets span the gap between its two mino components.
    """
    if entity.cargo is not None:
        return None  # Has cargo: hold until downstream pulls from us

    sources = _find_pull_sources(entity, entity_board)
    if not sources:
        return None

    if len(sources) == 1:
        source = sources[0]
    else:
        sources.sort(key=lambda e: e.id)
        source = sources[entity.activation_count % len(sources)]

    # Transport color restrictions
    if source.cargo is not None:
        if is_cargo_blocked(entity, source.cargo):
            return None
        if is_transport_half_speed(entity, source.cargo) and entity.local_tick_count % 2 == 0:
            return None

    return PullCargoIntent(puller_id=entity.id, source_id=source.id)


# ── Drill behavior ──────────────────────────────────────────────

def _compute_drill_intent(entity, entity_board):
    """Compute a drill's intent: produce ore when empty, hold when full.

    If cargo is None and footprint covers ore cells, extract one unit.
    If multiple ore colors under footprint, pick via activation_count % len(distinct).
    Ore is not consumed — patches are infinite per spec.
    Drills never push; downstream entities pull from them.
    """
    if entity.cargo is not None:
        return None  # Hold cargo; downstream pulls from us

    # Collect distinct ore types under footprint
    mino_board = entity_board.mino_board
    ore_types = set()
    for mino in entity.minos:
        for x, y in mino.world_cells():
            ore = mino_board.ore_at(x, y)
            if ore is not None:
                ore_types.add(ore)

    if not ore_types:
        return None

    # Pick ore type deterministically
    sorted_ores = sorted(ore_types)
    chosen = sorted_ores[entity.activation_count % len(sorted_ores)]

    # Drill color restrictions
    if is_drill_blocked(entity, chosen):
        return None
    if is_drill_half_speed(entity, chosen) and entity.local_tick_count % 2 == 0:
        return None

    return SelfProduceIntent(entity_id=entity.id, cargo_type=chosen)


# ── Pylon behavior ──────────────────────────────────────────────

def _compute_pylon_intent(entity, entity_board):
    """Compute a pylon's intent: produce ELECTRON when empty, hold when full.

    Pylons never push; downstream entities pull from them.
    """
    if entity.cargo is not None:
        return None  # Hold cargo; downstream pulls from us
    return SelfProduceIntent(entity_id=entity.id, cargo_type=CargoType.ELECTRON)


# ── Assembler behavior ──────────────────────────────────────────

def _adjacent_entities(entity, entity_board):
    """Return list of distinct adjacent Entity objects via mino adjacency graph."""
    seen = set()
    result = []
    graph = entity_board.mino_board._graph
    m2e = entity_board._mino_to_entity
    entities = entity_board._entities
    own_id = entity.id
    for mino in entity.minos:
        for neighbor_mino_id in graph.get(mino._id, set()):
            eid = m2e.get(neighbor_mino_id)
            if eid is not None and eid != own_id and eid not in seen:
                seen.add(eid)
                adj = entities.get(eid)
                if adj is not None:
                    result.append(adj)
    return result


def _compute_assembler_intent(entity, entity_board):
    """Compute assembler's consume intents: pull matching cargo from neighbors.

    Returns a list of ConsumeCargoIntent (one per adjacent entity whose
    cargo matches a remaining need).  An empty list if no recipe is assigned
    or nothing is needed.
    """
    state = entity.state
    if state is None or state.target_recipe_id is None:
        return []

    if not state.remaining_cost or all(v <= 0 for v in state.remaining_cost.values()):
        return []

    intents = []
    for adj in _adjacent_entities(entity, entity_board):
        if adj.cargo is None:
            continue
        cargo_key = int(adj.cargo)
        if state.remaining_cost.get(cargo_key, 0) > 0:
            intents.append(ConsumeCargoIntent(
                assembler_id=entity.id,
                source_id=adj.id,
                cargo_type=cargo_key,
            ))
    return intents


# ── Lab behavior ───────────────────────────────────────────────

def _compute_lab_intent(entity, entity_board):
    """Compute lab's intent: tick down work_remaining, emit research when done.

    When work_remaining > 0, the lab is working. Each fired tick decrements by 1.
    When it reaches 0, the lab emits ProduceResearchIntent and returns to ready.
    When work_remaining == 0, the lab is ready (waiting for assembler activation).
    """
    state = entity.state
    if state is None or state.target_recipe_id is None:
        return None
    if state.work_remaining <= 0:
        return None  # Ready state: waiting for activation
    # Working: decrement
    state.work_remaining -= 1
    if state.work_remaining <= 0:
        # Work complete: produce research, return to ready
        return ProduceResearchIntent(
            lab_id=entity.id,
            target_recipe_id=state.target_recipe_id,
        )
    return None  # Still working, no output yet


# ── Power gating ────────────────────────────────────────────────

PYLON_BASE_RADIUS = 3.0

_POWER_GATED_TYPES = frozenset({
    EntityType.DRILL,
    EntityType.ASSEMBLER,
    EntityType.LAB,
})


def expand_footprint(footprint, k, w, h):
    """Expand a set of cells by k orthogonal steps within board bounds.

    Returns the expanded set (including original footprint).
    """
    expanded = set(footprint)
    frontier = set(footprint)
    for _ in range(k):
        next_frontier = set()
        for x, y in frontier:
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in expanded:
                    expanded.add((nx, ny))
                    next_frontier.add((nx, ny))
        frontier = next_frontier
        if not frontier:
            break
    return expanded


def _compute_powered_cells(entity_board):
    """Compute the set of cells within any pylon's expanded footprint.

    Each pylon's footprint is expanded by K orthogonal steps where
    K = int(productivity * PYLON_BASE_RADIUS).

    Returns a frozenset of (x, y) tuples.
    """
    powered = set()
    w, h = entity_board.width, entity_board.height

    for entity in entity_board._entities.values():
        if entity.entity_type != EntityType.PYLON:
            continue

        # Collect pylon footprint cells
        footprint = set()
        for mino in entity.minos:
            for x, y in mino.world_cells():
                if 0 <= x < w and 0 <= y < h:
                    footprint.add((int(x), int(y)))

        if not footprint:
            continue

        _prod_mult = GLOBAL_STAT_MODS[entity.entity_type][1] if entity.entity_type is not None else 1.0
        k = int(entity.productivity * _prod_mult * PYLON_BASE_RADIUS)
        powered |= expand_footprint(footprint, k, w, h)

    return frozenset(powered)


def _is_powered(entity, powered_cells):
    """Check if any cell in entity's footprint is within any pylon's radius."""
    for mino in entity.minos:
        for x, y in mino.world_cells():
            if (x, y) in powered_cells:
                return True
    return False


# ── Conflict resolution ──────────────────────────────────────────

def _resolve_conflicts(intents, entity_board):
    """Group intents by contested resource and resolve conflicts.

    Both ConsumeCargoIntents and PullCargoIntents contest the source entity
    (multiple entities pulling from the same source).  They share a single
    conflict domain keyed by source_id.

    For each conflict group with N > 1 bidders, bidders are sorted by
    entity ID (determinism) and the winner is picked via
    source.activation_count % N.

    Returns a list of (entity, intent) tuples — winning intents only.
    """
    from collections import defaultdict

    source_groups = defaultdict(list)  # source_id -> [(entity, intent), ...]
    passthrough = []                   # intents with no conflict (SelfProduceIntent, etc.)

    for entity, intent in intents:
        if isinstance(intent, ConsumeCargoIntent):
            source_groups[intent.source_id].append((entity, intent))
        elif isinstance(intent, PullCargoIntent):
            source_groups[intent.source_id].append((entity, intent))
        else:
            passthrough.append((entity, intent))

    resolved = []

    for source_id, bidders in source_groups.items():
        if len(bidders) == 1:
            resolved.append(bidders[0])
        else:
            bidders.sort(key=lambda pair: pair[0].id)
            source = entity_board._entities.get(source_id)
            if source is not None:
                winner_idx = source.activation_count % len(bidders)
                resolved.append(bidders[winner_idx])

    resolved.extend(passthrough)
    return resolved


# ── Assembler completion helper ───────────────────────────────────

def _assembler_complete(entity, entity_board, produced_recipe_ids,
                        research_recipe_ids, recipes=None):
    """Handle assembler craft completion: activate a ready lab or produce to inventory."""
    recipe_id = entity.state.target_recipe_id
    entity.activation_count += 1

    # Look up the recipe for lab legality checks
    recipe = recipes.get(recipe_id) if recipes else None

    # Check for adjacent ready labs (work_remaining == 0)
    # Labs must also be able to legally research this recipe
    adj_labs = sorted(
        [adj for adj in _adjacent_entities(entity, entity_board)
         if (adj.entity_type == EntityType.LAB
             and adj.state is not None
             and adj.state.work_remaining == 0
             and (recipe is None or is_recipe_legal(adj, recipe)))],
        key=lambda e: e.id,
    )
    if adj_labs:
        # Activate one lab via round-robin; output is consumed
        chosen = adj_labs[entity.activation_count % len(adj_labs)]
        chosen.state.target_recipe_id = recipe_id
        chosen.activation_count += 1
        if entity.state.work_duration > 0:
            chosen.state.work_remaining = entity.state.work_duration
        else:
            # Zero time cost: lab produces research immediately
            research_recipe_ids.append(recipe_id)
    else:
        # No ready lab — output goes to player inventory
        produced_recipe_ids.append(recipe_id)


# ── Tick driver ───────────────────────────────────────────────────

def tick(entity_board: EntityBoard, recipes=None) -> tuple[int, list[int], list[int]]:
    """Execute one tick: two-phase update over all entities.

    Args:
        entity_board: The entity board to tick.
        recipes: Optional dict[int, Recipe] for lab legality checks.
                 When provided, labs are filtered by is_recipe_legal
                 before activation by adjacent assemblers.

    Returns (fired_count, produced_recipe_ids, research_recipe_ids) where:
    - fired_count is the number of entities whose update_counter reached 1.0
    - produced_recipe_ids lists recipe IDs completed by assemblers this tick
    - research_recipe_ids lists recipe IDs that received one unit of research
    Increments entity_board.tick_count by 1.
    """
    if PROFILING_ENABLED:
        _t0 = time.perf_counter()

    # Collect entities sorted by ascending entity ID for determinism.
    entities = sorted(entity_board._entities.values(), key=lambda e: e.id)

    if PROFILING_ENABLED:
        _profile_data['entity_sort'] += time.perf_counter() - _t0

    # Pre-compute powered cells from all pylons
    if PROFILING_ENABLED:
        _t_power = time.perf_counter()
    powered_cells = _compute_powered_cells(entity_board)
    if PROFILING_ENABLED:
        _profile_data['powered_cells'] += time.perf_counter() - _t_power

    # ── Phase 1: Intent ──────────────────────────────────────────
    if PROFILING_ENABLED:
        _t_phase1 = time.perf_counter()

    fired: list[Entity] = []
    intents = []  # list[tuple[Entity, intent]]

    for entity in entities:
        # Step 1: Increment update_counter by speed (with global multiplier)
        _speed_mult = GLOBAL_STAT_MODS[entity.entity_type][0] if entity.entity_type is not None else 1.0
        entity.update_counter += entity.speed * _speed_mult

        # Step 2: If update_counter < 1.0, skip
        if entity.update_counter < 1.0:
            continue

        # Step 3: Consume one update: subtract 1.0, clamp to [0.0, 1.0)
        entity.update_counter -= 1.0
        if entity.update_counter >= 1.0:
            entity.update_counter = 0.0  # discard excess

        # Entity has fired
        fired.append(entity)
        entity.local_tick_count += 1

        # Step 4: If defunct, skip intent computation
        if entity.defunct:
            continue

        # Step 5: Power gating — assembler/drill/lab need pylon coverage
        if entity.entity_type in _POWER_GATED_TYPES:
            if not _is_powered(entity, powered_cells):
                continue

        # Step 6: Compute intent(s)
        for intent in _compute_intent(entity, entity_board):
            intents.append((entity, intent))

    if PROFILING_ENABLED:
        _profile_data['phase1_intent'] += time.perf_counter() - _t_phase1

    # ── Phase 2: Apply (with conflict resolution) ────────────────
    if PROFILING_ENABLED:
        _t_phase2 = time.perf_counter()

    resolved = _resolve_conflicts(intents, entity_board)
    research_recipe_ids: list[int] = []
    for entity, intent in resolved:
        _apply_intent(intent, entity, entity_board, research_recipe_ids)

    if PROFILING_ENABLED:
        _profile_data['phase2_resolve_apply'] += time.perf_counter() - _t_phase2

    # ── Post-apply: assembler working + completion check ─────────
    if PROFILING_ENABLED:
        _t_post = time.perf_counter()

    produced_recipe_ids: list[int] = []
    for entity in fired:
        if (entity.entity_type != EntityType.ASSEMBLER
                or entity.state is None
                or entity.state.target_recipe_id is None):
            continue

        state = entity.state

        # A. If currently working, decrement work_remaining
        if state.work_remaining > 0:
            state.work_remaining -= 1
            if state.work_remaining <= 0:
                # Work complete — fire completion event
                _assembler_complete(entity, entity_board, produced_recipe_ids,
                                    research_recipe_ids, recipes=recipes)

        # B. If not working and all ingredients gathered, start working
        if (state.work_remaining <= 0
                and state.remaining_cost
                and all(v <= 0 for v in state.remaining_cost.values())):
            # Consume ingredients: reset remaining_cost for next batch
            state.remaining_cost = dict(state.cost_template)
            # Start work countdown
            state.work_remaining = state.work_duration
            # If work_duration is 0 (instant), complete immediately
            if state.work_remaining <= 0:
                _assembler_complete(entity, entity_board, produced_recipe_ids,
                                    research_recipe_ids, recipes=recipes)

    if PROFILING_ENABLED:
        _profile_data['post_apply'] += time.perf_counter() - _t_post

    # ── Status sync for fired entities ────────────────────────────
    _sync_status(fired, entity_board)

    # Increment global tick counter
    entity_board.tick_count += 1

    if PROFILING_ENABLED:
        _profile_data['tick_total'] += time.perf_counter() - _t0
        _profile_data['tick_count'] += 1
        _profile_data['entity_count'] += len(entities)
        _profile_data['fired_count'] += len(fired)
        _profile_data['intent_count'] += len(intents)
        if _profile_data['tick_count'] >= _PROFILE_INTERVAL:
            _print_tick_profile()

    return len(fired), produced_recipe_ids, research_recipe_ids


def _compute_intent(entity, entity_board):
    """Dispatch to the entity type's behavior.  Returns a list of intents."""
    if entity.entity_type == EntityType.ASSEMBLER:
        return _compute_assembler_intent(entity, entity_board)
    # Single-intent behaviors: wrap in a list
    intent = None
    if entity.entity_type == EntityType.BELT:
        intent = _compute_belt_intent(entity, entity_board)
    elif entity.entity_type == EntityType.SPLITTER:
        intent = _compute_splitter_intent(entity, entity_board)
    elif entity.entity_type == EntityType.BRIDGE:
        intent = _compute_bridge_intent(entity, entity_board)
    elif entity.entity_type == EntityType.DRILL:
        intent = _compute_drill_intent(entity, entity_board)
    elif entity.entity_type == EntityType.PYLON:
        intent = _compute_pylon_intent(entity, entity_board)
    elif entity.entity_type == EntityType.LAB:
        intent = _compute_lab_intent(entity, entity_board)
    return [intent] if intent is not None else []


def _apply_intent(intent, entity, entity_board, research_recipe_ids=None):
    """Apply a single resolved intent."""
    if isinstance(intent, ProduceResearchIntent):
        if research_recipe_ids is not None:
            research_recipe_ids.append(intent.target_recipe_id)
        return

    if isinstance(intent, SelfProduceIntent):
        e = entity_board._entities.get(intent.entity_id)
        if e is not None and e.cargo is None:
            e.cargo = intent.cargo_type
            e.activation_count += 1
            _sync_cargo_visual(e, entity_board.mino_board)
        return

    if isinstance(intent, ConsumeCargoIntent):
        source = entity_board._entities.get(intent.source_id)
        assembler = entity_board._entities.get(intent.assembler_id)
        if source is None or assembler is None:
            return
        if source.cargo is None:
            return
        if assembler.state is None:
            return
        cargo_key = int(source.cargo)
        remaining = assembler.state.remaining_cost.get(cargo_key, 0)
        if remaining <= 0:
            return
        # Consume: remove cargo from source, decrement remaining_cost
        source.cargo = None
        _sync_cargo_visual(source, entity_board.mino_board)
        assembler.state.remaining_cost[cargo_key] = remaining - 1
        return

    if isinstance(intent, PullCargoIntent):
        puller = entity_board._entities.get(intent.puller_id)
        source = entity_board._entities.get(intent.source_id)
        if puller is None or source is None:
            return
        # Block illegal cargo for high-tier transports (safety net)
        if (puller.entity_type in _TRANSPORT_TYPES
                and source.cargo is not None
                and is_cargo_blocked(puller, source.cargo)):
            return
        # Guard: puller must still be empty, source must still have cargo
        if puller.cargo is None and source.cargo is not None:
            puller.cargo = source.cargo
            source.cargo = None
            puller.activation_count += 1
            # Sync visuals for both entities
            mb = entity_board.mino_board
            _sync_cargo_visual(source, mb)
            _sync_cargo_visual(puller, mb)


# ── Entity status computation ────────────────────────────────────

def _is_output_blocked(entity, entity_board):
    """Check whether ALL output ports of an entity are blocked.

    A port is blocked if:
      - No entity is present at the target cell, OR
      - The entity at the target cell already has cargo.

    Returns True only if every output port is blocked.
    """
    extras = entity.extras
    if extras is None:
        return False

    mino0 = entity.minos[0]
    orient = mino0.transform.orientation
    wx, wy = mino0.transform.x, mino0.transform.y

    if isinstance(extras, SplitterExtras):
        offsets = extras.output_offsets
    else:
        # BeltExtras, BridgeExtras, SingleOutputExtras all have output_offset
        offsets = (extras.output_offset,)

    for offset in offsets:
        ox, oy = _world_offset(offset, orient, wx, wy)
        target = entity_board.entity_at(ox, oy)
        if target is not None and target.cargo is None:
            return False  # At least one output can accept cargo
    return True


def _sync_status(fired, entity_board):
    """Update status for each fired entity based on its post-tick state.

    Called once per tick after all intents are applied and assembler
    post-apply is complete.  Only updates entities that fired this tick.

    Status values:
      0.0 = working
      1.0 = idle/waiting
      2.0 = blocked (has cargo, all outputs blocked)
    """
    mino_board = entity_board.mino_board
    for entity in fired:
        etype = entity.entity_type

        if etype == EntityType.ASSEMBLER or etype == EntityType.LAB:
            if entity.state is not None and entity.state.work_remaining > 0:
                status = 0.0
            else:
                status = 1.0
        elif etype in (EntityType.BELT, EntityType.SPLITTER, EntityType.BRIDGE,
                       EntityType.DRILL, EntityType.PYLON):
            if entity.cargo is not None and _is_output_blocked(entity, entity_board):
                status = 2.0
            else:
                status = 0.0
        else:
            status = 0.0

        for mino in entity.minos:
            mino_board._mino_data[mino._id, 3] = status
    if fired:
        mino_board._mino_data_dirty = True
