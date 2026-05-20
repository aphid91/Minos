"""Recipe minter: converts a solved research board into a new Recipe.

mint_recipe() gathers placed minos from the research board, computes
the footprint, cost, and stats, and returns a new Recipe at tier+1.

Pure engine logic -- no graphics or UI dependencies.
"""

from __future__ import annotations

from .board import MinoBoard
from .challenge import Challenge
from .entity_type import EntityType
from .recipe import (Recipe, MinoTemplate, BeltExtras, SplitterExtras,
                     BridgeExtras, SingleOutputExtras, _mint_recipe_id)
from .schedule import stats_for_tier
from .transform import Transform


def compute_footprint(board: MinoBoard) -> set[tuple[int, int]]:
    """Compute the set of all cells occupied by non-white-line minos."""
    cells: set[tuple[int, int]] = set()
    for mino in board._minos.values():
        if mino.species is not None:
            for x, y in mino.world_cells():
                cells.add((int(x), int(y)))
    return cells


def compute_adjacent_cells(
    footprint: set[tuple[int, int]],
    board_width: int,
    board_height: int,
) -> set[tuple[int, int]]:
    """Compute cells adjacent to footprint but NOT in footprint.

    These are the candidate cells for I/O port picking.
    Only includes cells that are within board bounds.
    """
    _DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))
    adjacent: set[tuple[int, int]] = set()
    for x, y in footprint:
        for dx, dy in _DIRS:
            nx, ny = x + dx, y + dy
            if (0 <= nx < board_width and 0 <= ny < board_height
                    and (nx, ny) not in footprint):
                adjacent.add((nx, ny))
    return adjacent


def mint_recipe(
    challenge: Challenge,
    board: MinoBoard,
    parent_recipe: Recipe,
    extras: BeltExtras | SplitterExtras | BridgeExtras | SingleOutputExtras | None = None,
) -> Recipe:
    """Mint a new recipe from a solved research board.

    Args:
        challenge: The challenge that was solved.
        board: The research MinoBoard with placed minos.
        parent_recipe: The recipe being upgraded.
        extras: I/O extras (from I/O picking for belt/splitter, or
                auto-derived for bridge).  None for assembler/drill/lab/pylon.

    Returns:
        A new Recipe at tier = parent_recipe.tier + 1.

    Raises:
        ValueError: If board has no placed minos (excluding white-line minos).
    """
    # Gather all placed minos, excluding white-line minos (species is None)
    placed_minos = [
        m for m in board._minos.values()
        if m.species is not None
    ]

    if not placed_minos:
        raise ValueError("No minos placed on research board")

    # Determine the reference point: min_x, min_y of all placed mino cells
    all_cells: list[tuple[int, int]] = []
    for mino in placed_minos:
        for x, y in mino.world_cells():
            all_cells.append((int(x), int(y)))

    min_x = min(c[0] for c in all_cells)
    min_y = min(c[1] for c in all_cells)

    # Build MinoTemplates: each mino's transform relative to (min_x, min_y)
    mino_templates: list[MinoTemplate] = []
    for mino in placed_minos:
        local_x = mino.transform.x - min_x
        local_y = mino.transform.y - min_y
        local_ori = mino.transform.orientation
        mt = MinoTemplate(
            species=mino.species,
            local_transform=Transform(local_x, local_y, local_ori),
        )
        mino_templates.append(mt)

    # Compute tier and stats from schedule
    new_tier = parent_recipe.tier + 1
    speed, productivity = stats_for_tier(parent_recipe.entity_type, new_tier)

    # Compute cost using helper functions (swappable cost rules)
    footprint = compute_footprint(board)
    species_cell_counts: dict[str, int] = {}
    for mino in placed_minos:
        name = mino.species.name
        cell_count = len(mino.world_cells())
        species_cell_counts[name] = species_cell_counts.get(name, 0) + cell_count

    # Apply tier cost multiplier: 1.5^tier for minted (non-starter) recipes.
    tier_mult = 1.5 ** new_tier
    cost: dict[str, int] = {k: max(1, int(v * tier_mult + 0.5)) for k, v in species_cell_counts.items()}
    cost["electron"] = max(1, int(len(placed_minos) * tier_mult + 0.5))
    time_cost = max(1, int(len(compute_adjacent_cells(footprint, board.width, board.height)) * tier_mult + 0.5))

    # Adjust extras offsets to be relative to minos[0]'s local frame.
    # The tick driver applies offsets via _world_offset(offset, orientation,
    # entity.minos[0].transform.x, entity.minos[0].transform.y), which
    # rotates the offset by the entity's orientation before translating.
    # So the stored offset must be in the unrotated local frame.
    # We first subtract mino0's world position (translation), then
    # inverse-rotate by mino0's orientation to undo the rotation.
    mino0_x = placed_minos[0].transform.x
    mino0_y = placed_minos[0].transform.y
    mino0_ori = placed_minos[0].transform.orientation
    adjusted_extras = _adjust_extras(extras, mino0_x, mino0_y, mino0_ori) if extras else None

    # Build recipe name
    name = f"{parent_recipe.entity_type.name.capitalize()} T{new_tier}"

    recipe = Recipe(
        id=_mint_recipe_id(),
        name=name,
        entity_type=parent_recipe.entity_type,
        tier=new_tier,
        parent_id=parent_recipe.id,
        minos=tuple(mino_templates),
        cost=cost,
        speed=speed,
        productivity=productivity,
        time_cost=time_cost,
        extras=adjusted_extras,
        source_constraints=dict(challenge.constraints),
    )

    return recipe


def _adjust_extras(
    extras: BeltExtras | SplitterExtras | BridgeExtras | SingleOutputExtras,
    ref_x: int,
    ref_y: int,
    ref_ori: int,
) -> BeltExtras | SplitterExtras | BridgeExtras | SingleOutputExtras:
    """Adjust extras offsets from board coordinates to local coordinates.

    The I/O picking phase produces offsets in research-board world coords.
    They need to be translated relative to the mino template origin
    (ref_x, ref_y) and then inverse-rotated by ref_ori so that the
    tick driver's _world_offset (which rotates by the entity's orientation)
    reproduces the correct world position.
    """
    # Inverse rotation: undo orientation to get back to local frame
    _INV_ROT = [
        lambda x, y: (x, y),       # inv of 0: identity
        lambda x, y: (y, -x),      # inv of 1 (CCW): apply CW
        lambda x, y: (-x, -y),     # inv of 2: 180
        lambda x, y: (-y, x),      # inv of 3 (CW): apply CCW
    ]
    inv = _INV_ROT[ref_ori % 4]

    def _to_local(wx, wy):
        dx, dy = wx - ref_x, wy - ref_y
        return inv(dx, dy)

    if isinstance(extras, BeltExtras):
        return BeltExtras(
            output_offset=_to_local(*extras.output_offset),
        )
    elif isinstance(extras, SplitterExtras):
        return SplitterExtras(
            output_offsets=tuple(
                _to_local(ox, oy)
                for ox, oy in extras.output_offsets
            ),
        )
    elif isinstance(extras, BridgeExtras):
        return BridgeExtras(
            output_offset=_to_local(*extras.output_offset),
        )
    elif isinstance(extras, SingleOutputExtras):
        return SingleOutputExtras(
            output_offset=_to_local(*extras.output_offset),
        )
    return extras
