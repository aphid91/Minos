"""Engine tests and conflict semantics tests.

Run: python testing.py
"""

from engine import (Transform, Mino, MinoBoard, SelectionBoard, Entity, EntityBoard,
                    EntityType, Recipe, MinoTemplate, BeltExtras, SplitterExtras,
                    BridgeExtras, create_starting_recipes,
                    PlayerState, CargoType, CARGO_HUES, tick,
                    AssemblerState, LabState, cost_to_cargo_types,
                    SPECIES_NAME_TO_CARGO)
from engine.mino import id_provider
from engine.entity import entity_id_provider
from engine.recipe import reset_recipe_ids
from engine.species import ALL_SPECIES, SPECIES_BY_NAME
import numpy as np


# ── Helpers that mirror orchestrator conflict logic ────────────────

def deselect_all(board, selection):
    """Try to place all selected minos back. Conflicted ones stay selected."""
    for mino in list(selection._minos.values()):
        selection.remove(mino)
        if not board.add(mino):
            selection.add(mino)


def mino_overlaps_selection(mino, board, selection):
    """Check if any of mino's cells overlap with the selection grid."""
    cells = mino.world_cells()
    for x, y in cells:
        if 0 <= x < board.width and 0 <= y < board.height:
            if selection._grid[x, y] != 0:
                return True
    return False


def try_select(mino_id, board, selection):
    """Try to select a board mino. Rejects if it overlaps existing selection."""
    mino = board._minos.get(mino_id)
    if mino is None:
        return False
    if mino_overlaps_selection(mino, board, selection):
        return False
    removed = board.remove(mino_id)
    if removed is not None:
        selection.add(removed)
        return True
    return False


def try_deselect(mino, board, selection):
    """Try to deselect one mino. Returns True if placed back on board."""
    selection.remove(mino)
    if board.add(mino):
        return True
    selection.add(mino)
    return False


def fresh_env(width=32, height=32):
    """Reset ID pool and return a fresh board + selection."""
    id_provider.reset()
    return MinoBoard(width, height), SelectionBoard(width, height)


# ── Original engine tests ─────────────────────────────────────────

def test_transform():
    t = Transform(5, 3, 0)
    result = t.apply(np.array([[0, 0], [1, 0]]))
    assert result[0, 0] == 5 and result[0, 1] == 3, f'Identity failed: {result}'
    assert result[1, 0] == 6 and result[1, 1] == 3, f'Identity failed: {result}'

    t90 = Transform(0, 0, 1)
    result = t90.apply(np.array([[1, 0]]))
    assert result[0, 0] == 0 and result[0, 1] == 1, f'90 CCW failed: {result}'
    print("  PASS: test_transform")


def test_board_basics():
    id_provider.reset()
    board = MinoBoard(8, 8)
    m1 = Mino(np.array([[0, 0], [1, 0], [2, 0], [1, 2]]), Transform(2, 2))
    assert board.add(m1), 'add m1 should succeed'
    assert m1.placed

    # Overlap rejection
    m2 = Mino(np.array([[0, 0]]), Transform(2, 2))
    assert not board.add(m2), 'overlap should be rejected'

    print("  PASS: test_board_basics")


# ── Conflict semantics tests ──────────────────────────────────────

def test_conflict_scenario():
    """Full scenario from the user's item-3 example.

    Setup:
        t_0: T-tetromino at (0,0) — cells (0,0)(1,0)(2,0)(1,1)
        t_1: T-tetromino at (0,5) — cells (0,5)(1,5)(2,5)(1,6)
        l_0: L-tetromino at (4,0) — cells (4,0)(4,1)(4,2)(5,0)
        u_0: domino at (10,0)     — cells (10,0)(11,0)

    Steps:
        1. Select t_0 and t_1.
        2. Translate selection right by 4 cells.
           t_0 → (4,0): cells (4,0)(5,0)(6,0)(5,1) — overlaps l_0 at (4,0),(5,0)
           t_1 → (4,5): cells (4,5)(5,5)(6,5)(5,6) — no conflict
        3. Exit move mode (no-op at engine level).
        4. Box-select: deselect_all first.
           - t_1: no conflict → placed back on board
           - t_0: conflicts with l_0 → stays selected
        5. Box covers l_0 and u_0.
           - l_0: overlaps t_0 in selection → rejected
           - u_0: no overlap → selected
        6. Final selection = {t_0, u_0}. l_0 stays on board. t_1 on board.
    """
    board, selection = fresh_env()

    t_shape = np.array([[0, 0], [1, 0], [2, 0], [1, 1]], dtype=np.int32)
    l_shape = np.array([[0, 0], [0, 1], [0, 2], [1, 0]], dtype=np.int32)
    d_shape = np.array([[0, 0], [1, 0]], dtype=np.int32)

    t_0 = Mino(t_shape, Transform(0, 0))
    t_1 = Mino(t_shape, Transform(0, 5))
    l_0 = Mino(l_shape, Transform(4, 0))
    u_0 = Mino(d_shape, Transform(10, 0))

    assert board.add(t_0)
    assert board.add(t_1)
    assert board.add(l_0)
    assert board.add(u_0)

    # Step 1: Select t_0 and t_1
    board.remove(t_0._id)
    selection.add(t_0)
    board.remove(t_1._id)
    selection.add(t_1)
    assert len(selection) == 2

    # Step 2: Drag-move selection right by 4 cells
    selection.translate(4, 0)

    # Verify t_0 now overlaps l_0 on the board
    t_0_cells = t_0.world_cells()
    overlaps = sum(
        1 for x, y in t_0_cells
        if 0 <= x < board.width and 0 <= y < board.height
        and board._grid[x, y] != 0
    )
    assert overlaps >= 2, f"Expected t_0 to overlap l_0, got {overlaps} cells"

    # Step 3: Exit move mode (no-op)

    # Step 4: Deselect all (simulates first phase of box-select)
    deselect_all(board, selection)

    assert t_1._id in board._minos, "t_1 should be placed back (no conflict)"
    assert t_0._id in selection._minos, "t_0 should stay selected (conflicts with l_0)"
    assert len(selection) == 1

    # Step 5: Box covers l_0 and u_0
    for mid in [l_0._id, u_0._id]:
        mino = board._minos.get(mid)
        if mino is None:
            continue
        if mino_overlaps_selection(mino, board, selection):
            continue  # l_0 rejected here
        removed = board.remove(mid)
        if removed is not None:
            selection.add(removed)

    # Step 6: Verify
    assert t_0._id in selection._minos, "t_0 should still be selected (stuck)"
    assert u_0._id in selection._minos, "u_0 should be newly selected"
    assert l_0._id not in selection._minos, "l_0 rejected (overlaps t_0)"
    assert l_0._id in board._minos, "l_0 should still be on the board"
    assert t_1._id not in selection._minos, "t_1 was deselected"

    print("  PASS: test_conflict_scenario")


def test_deselect_conflicted_mino():
    """A conflicted mino cannot be deselected until moved to clear space."""
    board, selection = fresh_env()

    d_shape = np.array([[0, 0], [1, 0]], dtype=np.int32)
    m_a = Mino(d_shape, Transform(0, 0))
    m_b = Mino(d_shape, Transform(0, 0))

    assert board.add(m_a)
    board.remove(m_a._id)
    assert board.add(m_b)  # m_b now at (0,0)(1,0)

    # m_a in selection at same position → overlaps m_b
    selection.add(m_a)

    # Try to deselect: should fail
    assert not try_deselect(m_a, board, selection)
    assert m_a._id in selection._minos

    # Move to clear space, then deselect
    selection.translate(5, 0)
    assert try_deselect(m_a, board, selection)
    assert m_a._id in board._minos
    assert len(selection) == 0

    print("  PASS: test_deselect_conflicted_mino")


def test_select_overlapping_rejected():
    """Cannot select a board mino that overlaps with already-selected minos."""
    board, selection = fresh_env()

    d_shape = np.array([[0, 0], [1, 0]], dtype=np.int32)
    m_c = Mino(d_shape, Transform(0, 0))  # cells (0,0)(1,0)
    m_d = Mino(d_shape, Transform(2, 0))  # cells (2,0)(3,0)

    assert board.add(m_c)
    assert board.add(m_d)

    # Select m_c, then move it to overlap m_d
    board.remove(m_c._id)
    selection.add(m_c)
    selection.translate(2, 0)  # m_c now at (2,0)(3,0)

    # Try to select m_d: should be rejected
    assert not try_select(m_d._id, board, selection)
    assert m_d._id in board._minos

    print("  PASS: test_select_overlapping_rejected")


def test_rotation_outside_move_mode():
    """Rotation works on selected minos even when not in move mode."""
    board, selection = fresh_env()

    l_shape = np.array([[0, 0], [0, 1], [0, 2], [1, 0]], dtype=np.int32)
    m = Mino(l_shape, Transform(5, 5))
    assert board.add(m)

    board.remove(m._id)
    selection.add(m)

    cells_before = set(map(tuple, m.world_cells()))
    selection.rotate(5, 5, -1)  # CW
    cells_after = set(map(tuple, m.world_cells()))

    assert cells_before != cells_after, "Rotation should change positions"
    assert m._id in selection._minos
    assert len(selection) == 1

    print("  PASS: test_rotation_outside_move_mode")


def test_box_select_deselect_then_select():
    """Box select should deselect all first, then select covered minos."""
    board, selection = fresh_env()

    d_shape = np.array([[0, 0], [1, 0]], dtype=np.int32)
    m_a = Mino(d_shape, Transform(0, 0))
    m_b = Mino(d_shape, Transform(5, 0))
    m_c = Mino(d_shape, Transform(10, 0))

    assert board.add(m_a)
    assert board.add(m_b)
    assert board.add(m_c)

    # Select m_a
    board.remove(m_a._id)
    selection.add(m_a)
    assert len(selection) == 1

    # Box-select over m_b and m_c: deselect all first, then select covered
    deselect_all(board, selection)
    assert len(selection) == 0
    assert m_a._id in board._minos

    for mid in [m_b._id, m_c._id]:
        mino = board._minos.get(mid)
        if mino is None:
            continue
        if mino_overlaps_selection(mino, board, selection):
            continue
        removed = board.remove(mid)
        if removed is not None:
            selection.add(removed)

    assert m_b._id in selection._minos
    assert m_c._id in selection._minos
    assert m_a._id not in selection._minos
    assert len(selection) == 2

    print("  PASS: test_box_select_deselect_then_select")


# ── Entity layer tests ────────────────────────────────────────────

def fresh_entity_env(width=32, height=32):
    """Reset ID pools and return a fresh EntityBoard + SelectionBoard."""
    id_provider.reset()
    entity_id_provider.reset()
    mino_board = MinoBoard(width, height)
    return EntityBoard(mino_board), SelectionBoard(width, height)


def test_entity_add_remove():
    """Add and remove an entity; verify mino_board state tracks correctly."""
    eb, _ = fresh_entity_env()

    d_shape = np.array([[0, 0], [1, 0]], dtype=np.int32)
    mino = Mino(d_shape, Transform(3, 3))
    entity = Entity([mino])

    assert eb.add(entity), "Entity add should succeed"
    assert mino._id in eb.mino_board._minos, "Mino should be on mino_board"
    assert mino.placed
    assert eb._mino_to_entity[mino._id] == entity.id
    assert entity.id in eb._entities

    # Remove
    removed = eb.remove(entity.id)
    assert removed is entity
    assert mino._id not in eb.mino_board._minos
    assert not mino.placed
    assert mino._id not in eb._mino_to_entity
    assert entity.id not in eb._entities

    print("  PASS: test_entity_add_remove")


def test_entity_add_overlap_rejected():
    """Entity add fails if its mino overlaps existing content."""
    eb, _ = fresh_entity_env()

    d_shape = np.array([[0, 0], [1, 0]], dtype=np.int32)
    e1 = Entity([Mino(d_shape, Transform(0, 0))])
    e2 = Entity([Mino(d_shape, Transform(0, 0))])

    assert eb.add(e1)
    assert not eb.add(e2), "Overlap should be rejected"
    assert e2.id not in eb._entities, "Failed entity should not be tracked"

    print("  PASS: test_entity_add_overlap_rejected")


def test_entity_at_lookup():
    """entity_at returns the correct entity for an occupied cell."""
    eb, _ = fresh_entity_env()

    d_shape = np.array([[0, 0], [1, 0]], dtype=np.int32)
    e1 = Entity([Mino(d_shape, Transform(5, 5))])
    eb.add(e1)

    assert eb.entity_at(5, 5) is e1
    assert eb.entity_at(6, 5) is e1
    assert eb.entity_at(7, 5) is None  # empty cell
    assert eb.entity_at(5, 6) is None  # empty cell

    print("  PASS: test_entity_at_lookup")


def test_entity_mino_mapping():
    """_mino_to_entity correctly maps multiple entities."""
    eb, _ = fresh_entity_env()

    d_shape = np.array([[0, 0], [1, 0]], dtype=np.int32)
    m1 = Mino(d_shape, Transform(0, 0))
    m2 = Mino(d_shape, Transform(5, 0))
    e1 = Entity([m1])
    e2 = Entity([m2])

    eb.add(e1)
    eb.add(e2)

    assert eb.entity_for_mino(m1._id) == e1.id
    assert eb.entity_for_mino(m2._id) == e2.id
    assert eb.entity_for_mino(9999) is None  # non-existent mino

    # Remove e1, verify mapping cleaned up
    eb.remove(e1.id)
    assert eb.entity_for_mino(m1._id) is None
    assert eb.entity_for_mino(m2._id) == e2.id

    print("  PASS: test_entity_mino_mapping")


def test_entity_select_deselect_flow():
    """Simulate the orchestrator's entity-aware select/deselect flow."""
    eb, selection = fresh_entity_env()
    selected_entities: dict[int, Entity] = {}

    d_shape = np.array([[0, 0], [1, 0]], dtype=np.int32)
    m_a = Mino(d_shape, Transform(0, 0))
    m_b = Mino(d_shape, Transform(5, 0))
    e_a = Entity([m_a])
    e_b = Entity([m_b])

    eb.add(e_a)
    eb.add(e_b)

    # Select e_a: remove from entity_board, add minos to selection
    removed = eb.remove(e_a.id)
    assert removed is e_a
    for mino in removed.minos:
        selection.add(mino)
    selected_entities[removed.id] = removed

    assert m_a._id in selection._minos
    assert e_a.id not in eb._entities
    assert e_b.id in eb._entities

    # Deselect e_a: remove minos from selection, add entity back
    for mino in e_a.minos:
        selection.remove(mino)
    assert eb.add(e_a)
    del selected_entities[e_a.id]

    assert m_a._id not in selection._minos
    assert m_a._id in eb.mino_board._minos
    assert e_a.id in eb._entities
    assert len(selected_entities) == 0

    print("  PASS: test_entity_select_deselect_flow")


def test_entity_add_rollback():
    """Multi-mino entity add rolls back if any mino fails placement."""
    eb, _ = fresh_entity_env()

    # Place a blocker at (1, 0)
    blocker = Entity([Mino(np.array([[0, 0]]), Transform(1, 0))])
    assert eb.add(blocker)

    # Try to place a 2-mino entity where second cell overlaps the blocker
    m1 = Mino(np.array([[0, 0]]), Transform(0, 0))
    m2 = Mino(np.array([[0, 0]]), Transform(1, 0))  # overlaps blocker
    multi = Entity([m1, m2])
    assert not eb.add(multi), "Should fail due to overlap"

    # Verify rollback: m1 should NOT be on the board
    assert m1._id not in eb.mino_board._minos, "Rolled-back mino should not be on board"
    assert not m1.placed
    assert multi.id not in eb._entities

    print("  PASS: test_entity_add_rollback")


# ── Species tests ────────────────────────────────────────────────────

def test_species_registry():
    """Verify the 7 species are correctly defined."""
    assert len(ALL_SPECIES) == 7, f"Expected 7 species, got {len(ALL_SPECIES)}"
    names = {s.name for s in ALL_SPECIES}
    assert names == {"I", "O", "T", "S", "Z", "L", "J"}, f"Missing species: {names}"
    for s in ALL_SPECIES:
        assert len(s.cells) == 4, f"{s.name} has {len(s.cells)} cells, expected 4"
    ids = {s.id for s in ALL_SPECIES}
    assert ids == set(range(7)), f"Species IDs not 0..6: {ids}"
    for s in ALL_SPECIES:
        assert 0.0 <= s.hue < 1.0, f"{s.name} hue out of range: {s.hue}"
    print("  PASS: test_species_registry")


def test_mino_from_species():
    """Create one Mino of each species; verify shape and hue come from species."""
    id_provider.reset()
    for species in ALL_SPECIES:
        m = Mino(species, Transform(0, 0))
        assert m.species is species, f"Mino species should be {species.name}"
        assert m.hue == species.hue, f"Hue mismatch for {species.name}"
        expected_shape = np.array(species.cells, dtype=np.int32)
        assert np.array_equal(m.shape, expected_shape), \
            f"Shape mismatch for {species.name}"
        assert m.shape.shape == (4, 2), f"Shape should be (4,2) for {species.name}"
        m.release()
    print("  PASS: test_mino_from_species")


def test_mino_raw_shape_still_works():
    """Raw shape construction still works (backward compat)."""
    id_provider.reset()
    d_shape = np.array([[0, 0], [1, 0]], dtype=np.int32)
    m = Mino(d_shape, Transform(3, 3))
    assert m.species is None
    assert np.array_equal(m.shape, d_shape)
    assert 0.0 <= m.hue < 1.0
    m.release()
    print("  PASS: test_mino_raw_shape_still_works")


def test_species_mino_on_board():
    """Species-based Minos work correctly on MinoBoard."""
    id_provider.reset()
    board = MinoBoard(32, 32)
    t_species = SPECIES_BY_NAME["T"]
    m = Mino(t_species, Transform(5, 5))
    assert board.add(m), "Species mino should be placeable"
    assert m.placed
    expected_cells = set(map(tuple, m.world_cells()))
    for x, y in expected_cells:
        assert int(board._grid[x, y]) == m._id, f"Cell ({x},{y}) should be occupied"
    assert board._mino_data[m._id, 0] == t_species.hue  # MINO_STRUCT [hue, cargo_hue]
    print("  PASS: test_species_mino_on_board")


# ── Recipe & inventory tests ─────────────────────────────────────

def test_starting_recipes():
    """7 starting recipes with correct structure."""
    reset_recipe_ids()
    recipes = create_starting_recipes()
    assert len(recipes) == 7, f"Expected 7 recipes, got {len(recipes)}"

    types_seen = {r.entity_type for r in recipes}
    assert types_seen == set(EntityType), f"Missing entity types: {set(EntityType) - types_seen}"

    for r in recipes:
        assert r.tier == 0
        assert r.parent_id is None
        assert r.speed == 0.25
        assert r.productivity == 1.0
        assert len(r.minos) >= 1
        # Each MinoTemplate has a valid species
        for mt in r.minos:
            assert mt.species in ALL_SPECIES
            assert isinstance(mt.local_transform, Transform)

    # Bridge specifically has 2 minos
    bridge_recipes = [r for r in recipes if r.entity_type == EntityType.BRIDGE]
    assert len(bridge_recipes) == 1
    assert len(bridge_recipes[0].minos) == 2

    # Non-bridge recipes have 1 mino
    for r in recipes:
        if r.entity_type != EntityType.BRIDGE:
            assert len(r.minos) == 1, f"{r.name} should have 1 mino, got {len(r.minos)}"

    # Recipe IDs are unique
    ids = [r.id for r in recipes]
    assert len(ids) == len(set(ids)), "Recipe IDs must be unique"

    print("  PASS: test_starting_recipes")


def test_player_state_inventory():
    """PlayerState tracks inventory correctly."""
    reset_recipe_ids()
    ps = PlayerState()
    recipes = create_starting_recipes()
    for r in recipes:
        ps.add_recipe(r, starting_count=5)

    # All recipes present and placeable
    for r in recipes:
        assert ps.can_place(r.id)
        assert ps.inventory[r.id] == 5
        assert r.id in ps.recipes

    # Consume works
    rid = recipes[0].id
    assert ps.consume(rid)
    assert ps.inventory[rid] == 4

    # Consume until empty
    for _ in range(4):
        assert ps.consume(rid)
    assert ps.inventory[rid] == 0
    assert not ps.consume(rid), "Should fail when empty"
    assert not ps.can_place(rid)

    # Add back to inventory
    ps.add_to_inventory(rid, 3)
    assert ps.inventory[rid] == 3
    assert ps.can_place(rid)

    # recipes_of_type returns correct subset
    belt_recipes = ps.recipes_of_type(EntityType.BELT)
    assert len(belt_recipes) == 1
    assert belt_recipes[0].entity_type == EntityType.BELT

    print("  PASS: test_player_state_inventory")


def test_recipe_to_entity():
    """Create an Entity from a Recipe's MinoTemplate list."""
    id_provider.reset()
    entity_id_provider.reset()
    reset_recipe_ids()

    recipes = create_starting_recipes()
    recipe = recipes[0]  # a single-mino recipe

    # Build entity from recipe templates at placement position (5, 5)
    minos = []
    for mt in recipe.minos:
        m = Mino(mt.species, Transform(
            mt.local_transform.x + 5,
            mt.local_transform.y + 5,
            mt.local_transform.orientation,
        ))
        minos.append(m)

    entity = Entity(minos, recipe_id=recipe.id)
    assert entity.recipe_id == recipe.id
    assert len(entity.minos) == len(recipe.minos)
    # Minos have correct species
    for m, mt in zip(entity.minos, recipe.minos):
        assert m.species is mt.species

    print("  PASS: test_recipe_to_entity")


def test_entity_recipe_id_backward_compat():
    """Entity() without recipe_id still works (recipe_id=None)."""
    id_provider.reset()
    entity_id_provider.reset()

    d_shape = np.array([[0, 0], [1, 0]], dtype=np.int32)
    m = Mino(d_shape, Transform(0, 0))
    entity = Entity([m])
    assert entity.recipe_id is None
    assert len(entity.minos) == 1

    print("  PASS: test_entity_recipe_id_backward_compat")


def test_place_entity_on_board():
    """Full placement flow: recipe -> entity -> board, inventory decrements."""
    id_provider.reset()
    entity_id_provider.reset()
    reset_recipe_ids()

    ps = PlayerState()
    recipes = create_starting_recipes()
    for r in recipes:
        ps.add_recipe(r, starting_count=5)

    recipe = recipes[0]
    board = MinoBoard(32, 32)
    eb = EntityBoard(board)

    # Build entity from recipe templates
    minos = [Mino(mt.species, Transform(mt.local_transform.x + 3,
                                         mt.local_transform.y + 3,
                                         mt.local_transform.orientation))
             for mt in recipe.minos]
    entity = Entity(minos, recipe_id=recipe.id)

    # Place on board
    assert eb.add(entity), "Should place successfully"
    assert ps.consume(recipe.id), "Should consume from inventory"
    assert ps.inventory[recipe.id] == 4
    assert entity.id in eb._entities

    # Verify minos are on the board
    for m in entity.minos:
        assert m._id in eb.mino_board._minos

    print("  PASS: test_place_entity_on_board")


def test_delete_returns_to_inventory():
    """Entity with recipe_id returns to inventory on delete."""
    id_provider.reset()
    entity_id_provider.reset()
    reset_recipe_ids()

    ps = PlayerState()
    recipes = create_starting_recipes()
    for r in recipes:
        ps.add_recipe(r, starting_count=5)

    recipe = recipes[0]

    # Simulate: place entity, consume from inventory
    minos = [Mino(mt.species, Transform(mt.local_transform.x,
                                         mt.local_transform.y,
                                         mt.local_transform.orientation))
             for mt in recipe.minos]
    entity = Entity(minos, recipe_id=recipe.id)
    ps.consume(recipe.id)
    assert ps.inventory[recipe.id] == 4

    # Simulate: delete entity, return to inventory
    if entity.recipe_id is not None:
        ps.add_to_inventory(entity.recipe_id)
    assert ps.inventory[recipe.id] == 5

    print("  PASS: test_delete_returns_to_inventory")


# ── Tick driver tests (Step 4) ────────────────────────────────────

def test_tick_counter_increments():
    """Each tick() call increments entity_board.tick_count."""
    eb, _ = fresh_entity_env()
    assert eb.tick_count == 0
    tick(eb)
    assert eb.tick_count == 1
    tick(eb)
    assert eb.tick_count == 2
    print("  PASS: test_tick_counter_increments")


def test_tick_speed_accumulation():
    """Entity with speed 0.25 fires every 4th tick."""
    eb, _ = fresh_entity_env()
    d_shape = np.array([[0, 0], [1, 0]], dtype=np.int32)
    mino = Mino(d_shape, Transform(3, 3))
    entity = Entity([mino], entity_type=EntityType.BELT, speed=0.25)
    eb.add(entity)

    # Ticks 1-3: counter accumulates but doesn't fire
    for i in range(3):
        tick(eb)
        assert entity.update_count == 0, f"Should not have fired on tick {i+1}"
        assert abs(entity.update_counter - 0.25 * (i + 1)) < 1e-9

    # Tick 4: counter reaches 1.0, entity fires
    tick(eb)
    assert entity.update_count == 1, "Should have fired on tick 4"
    assert abs(entity.update_counter - 0.0) < 1e-9
    print("  PASS: test_tick_speed_accumulation")


def test_tick_speed_one():
    """Entity with speed 1.0 fires every tick."""
    eb, _ = fresh_entity_env()
    d_shape = np.array([[0, 0]], dtype=np.int32)
    mino = Mino(d_shape, Transform(0, 0))
    entity = Entity([mino], entity_type=EntityType.BELT, speed=1.0)
    eb.add(entity)

    for i in range(5):
        tick(eb)
        assert entity.update_count == i + 1, \
            f"Should have fired on every tick, failed at {i+1}"
    print("  PASS: test_tick_speed_one")


def test_tick_excess_speed_discarded():
    """Entity with speed > 1.0 still fires at most once per tick; excess discarded."""
    eb, _ = fresh_entity_env()
    d_shape = np.array([[0, 0]], dtype=np.int32)
    mino = Mino(d_shape, Transform(0, 0))
    entity = Entity([mino], entity_type=EntityType.BELT, speed=1.5)
    eb.add(entity)

    tick(eb)
    assert entity.update_count == 1
    assert entity.update_counter < 1.0, "Excess should be discarded"
    # After subtracting 1.0 from 1.5 we get 0.5, which is < 1.0 so kept
    assert abs(entity.update_counter - 0.5) < 1e-9

    tick(eb)
    # 0.5 + 1.5 = 2.0 -> subtract 1.0 = 1.0 -> clamp to 0.0
    assert entity.update_count == 2
    assert abs(entity.update_counter - 0.0) < 1e-9
    print("  PASS: test_tick_excess_speed_discarded")


def test_tick_defunct_entity_fires_but_no_intent():
    """Defunct entities still accumulate and fire (update_count increments)."""
    eb, _ = fresh_entity_env()
    d_shape = np.array([[0, 0]], dtype=np.int32)
    mino = Mino(d_shape, Transform(0, 0))
    entity = Entity([mino], entity_type=EntityType.BELT, speed=1.0, defunct=True)
    eb.add(entity)

    tick(eb)
    assert entity.update_count == 1
    print("  PASS: test_tick_defunct_entity_fires_but_no_intent")


def test_tick_zero_speed_never_fires():
    """Entity with speed 0.0 (default for test entities) never fires."""
    eb, _ = fresh_entity_env()
    d_shape = np.array([[0, 0]], dtype=np.int32)
    mino = Mino(d_shape, Transform(0, 0))
    entity = Entity([mino])  # default speed=0.0, entity_type=None
    eb.add(entity)

    for _ in range(10):
        tick(eb)
    assert entity.update_count == 0
    assert entity.update_counter == 0.0
    print("  PASS: test_tick_zero_speed_never_fires")


def test_tick_deterministic_order():
    """Entities are processed in ascending ID order."""
    eb, _ = fresh_entity_env()
    d_shape = np.array([[0, 0]], dtype=np.int32)

    e1 = Entity([Mino(d_shape, Transform(0, 0))],
                entity_type=EntityType.BELT, speed=1.0)
    e2 = Entity([Mino(d_shape, Transform(5, 0))],
                entity_type=EntityType.BELT, speed=1.0)
    e3 = Entity([Mino(d_shape, Transform(10, 0))],
                entity_type=EntityType.BELT, speed=1.0)
    eb.add(e1)
    eb.add(e2)
    eb.add(e3)

    assert e1.id < e2.id < e3.id, "IDs should be ascending"

    tick(eb)
    assert e1.update_count == 1
    assert e2.update_count == 1
    assert e3.update_count == 1
    print("  PASS: test_tick_deterministic_order")


def test_tick_multiple_speeds():
    """Mixed-speed entities fire at correct cadences over multiple ticks."""
    eb, _ = fresh_entity_env()
    d_shape = np.array([[0, 0]], dtype=np.int32)

    slow = Entity([Mino(d_shape, Transform(0, 0))],
                  entity_type=EntityType.DRILL, speed=0.25)
    fast = Entity([Mino(d_shape, Transform(5, 0))],
                  entity_type=EntityType.BELT, speed=1.0)
    eb.add(slow)
    eb.add(fast)

    for _ in range(8):
        tick(eb)

    assert fast.update_count == 8, "speed=1.0 should fire every tick"
    assert slow.update_count == 2, "speed=0.25 should fire every 4th tick"
    print("  PASS: test_tick_multiple_speeds")


# ── Cargo + belt tests (Step 5) ─────────────────────────────────────

def test_cargo_type_enum():
    """CargoType has 8 members with correct values."""
    assert len(CargoType) == 8
    assert CargoType.RED == 0
    assert CargoType.ELECTRON == 7
    for ct in CargoType:
        assert ct in CARGO_HUES
    print("  PASS: test_cargo_type_enum")


def test_entity_cargo_slot():
    """Entity has cargo field, defaults to None."""
    id_provider.reset()
    entity_id_provider.reset()
    m = Mino(np.array([[0, 0]]), Transform(0, 0))
    e = Entity([m])
    assert e.cargo is None
    e.cargo = CargoType.RED
    assert e.cargo == CargoType.RED
    e.cargo = None
    assert e.cargo is None
    m.release()
    e.release()
    print("  PASS: test_entity_cargo_slot")


def test_entity_extras_slot():
    """Entity has extras field, defaults to None."""
    id_provider.reset()
    entity_id_provider.reset()
    m = Mino(np.array([[0, 0]]), Transform(0, 0))
    extras = BeltExtras(input_offset=(-1, 0), output_offset=(1, 0))
    e = Entity([m], extras=extras)
    assert e.extras is extras
    assert e.extras.input_offset == (-1, 0)
    m.release()
    e.release()
    print("  PASS: test_entity_extras_slot")


def test_belt_starting_recipe_has_extras():
    """Starting belt recipe has BeltExtras with input/output offsets."""
    reset_recipe_ids()
    recipes = create_starting_recipes()
    belt_recipe = [r for r in recipes if r.entity_type == EntityType.BELT][0]
    assert belt_recipe.extras is not None
    assert isinstance(belt_recipe.extras, BeltExtras)
    assert belt_recipe.extras.input_offset != belt_recipe.extras.output_offset
    # Non-belt recipes should have no extras
    for r in recipes:
        if r.entity_type not in [EntityType.BELT, EntityType.SPLITTER,EntityType.BRIDGE]:
            assert r.extras is None, f"{r.name} should have no extras"
    print("  PASS: test_belt_starting_recipe_has_extras")


def _make_belt_chain(eb, belt_recipe, count, start_x=5, start_y=5):
    """Place `count` belts in a horizontal chain at orientation 0.

    Returns list of Entity objects. Each belt's output aligns with the
    next belt's input (left-to-right flow).
    """
    species = belt_recipe.minos[0].species
    max_x = max(c[0] for c in species.cells)
    belt_width = max_x + 1  # footprint width along x axis

    belts = []
    for i in range(count):
        m = Mino(species, Transform(start_x + i * belt_width, start_y, 0))
        e = Entity([m], recipe_id=belt_recipe.id,
                   entity_type=EntityType.BELT,
                   speed=belt_recipe.speed,
                   productivity=belt_recipe.productivity,
                   extras=belt_recipe.extras)
        assert eb.add(e), f"Belt {i} placement failed"
        belts.append(e)
    return belts


def test_belt_push_single():
    """A belt with cargo pushes to an adjacent empty belt."""
    eb, _ = fresh_entity_env()
    reset_recipe_ids()
    recipes = create_starting_recipes()
    belt_recipe = [r for r in recipes if r.entity_type == EntityType.BELT][0]

    belts = _make_belt_chain(eb, belt_recipe, 2)

    # Give cargo to belt 0
    belts[0].cargo = CargoType.RED

    # Fire: speed=0.25 -> fires on tick 4
    for _ in range(4):
        tick(eb)

    assert belts[0].cargo is None, "Belt 0 should have pushed cargo"
    assert belts[1].cargo == CargoType.RED, "Belt 1 should have received cargo"
    print("  PASS: test_belt_push_single")


def test_belt_pull_single():
    """A belt without extras can't pull, but a belt next to a cargo-carrying
    non-belt entity at its input offset can pull from it."""
    eb, _ = fresh_entity_env()
    reset_recipe_ids()
    recipes = create_starting_recipes()
    belt_recipe = [r for r in recipes if r.entity_type == EntityType.BELT][0]

    # Place one belt
    species = belt_recipe.minos[0].species
    m = Mino(species, Transform(5, 5, 0))
    belt = Entity([m], recipe_id=belt_recipe.id,
                  entity_type=EntityType.BELT,
                  speed=belt_recipe.speed,
                  productivity=belt_recipe.productivity,
                  extras=belt_recipe.extras)
    assert eb.add(belt)

    # Place a non-belt entity at the belt's input position (to act as a source)
    # Input offset is (min_x - 1, min_y) relative to belt's origin at (5, 5)
    input_world_x = 5 + belt_recipe.extras.input_offset[0]
    input_world_y = 5 + belt_recipe.extras.input_offset[1]
    source_mino = Mino(np.array([[0, 0]]), Transform(input_world_x, input_world_y, 0))
    source = Entity([source_mino], entity_type=EntityType.DRILL, speed=0.0,
                    cargo=CargoType.BLUE)
    assert eb.add(source)

    assert belt.cargo is None
    assert source.cargo == CargoType.BLUE

    # Fire belt (speed=0.25 -> tick 4)
    for _ in range(4):
        tick(eb)

    assert belt.cargo == CargoType.BLUE, "Belt should have pulled cargo from source"
    assert source.cargo is None, "Source should have lost cargo"
    print("  PASS: test_belt_pull_single")


def test_belt_push_blocked():
    """Belt cannot push cargo to a target that already has cargo."""
    eb, _ = fresh_entity_env()
    reset_recipe_ids()
    recipes = create_starting_recipes()
    belt_recipe = [r for r in recipes if r.entity_type == EntityType.BELT][0]

    belts = _make_belt_chain(eb, belt_recipe, 2)
    belts[0].cargo = CargoType.RED
    belts[1].cargo = CargoType.BLUE

    for _ in range(4):
        tick(eb)

    assert belts[0].cargo == CargoType.RED, "Belt 0 should still have cargo (push blocked)"
    assert belts[1].cargo == CargoType.BLUE, "Belt 1 should still have its cargo"
    print("  PASS: test_belt_push_blocked")


def test_belt_no_target():
    """Belt at end of chain holds its cargo (no entity at output)."""
    eb, _ = fresh_entity_env()
    reset_recipe_ids()
    recipes = create_starting_recipes()
    belt_recipe = [r for r in recipes if r.entity_type == EntityType.BELT][0]

    belts = _make_belt_chain(eb, belt_recipe, 1)
    belts[0].cargo = CargoType.GREEN

    for _ in range(4):
        tick(eb)

    assert belts[0].cargo == CargoType.GREEN, "Belt should hold cargo (no output target)"
    print("  PASS: test_belt_no_target")


def test_five_belt_chain():
    """Acceptance test: chain of 5 belts, cargo traverses end-to-end.

    Speed = 0.25 -> fires every 4 ticks.
    Cargo moves one belt per fire cycle (push from current, pull fails on next
    because push already moved it).
    4 hops needed (belt 0->1, 1->2, 2->3, 3->4) = 4 fire cycles = 16 ticks.
    """
    eb, _ = fresh_entity_env()
    reset_recipe_ids()
    recipes = create_starting_recipes()
    belt_recipe = [r for r in recipes if r.entity_type == EntityType.BELT][0]

    belts = _make_belt_chain(eb, belt_recipe, 5)
    belts[0].cargo = CargoType.RED

    # After 4 ticks: first fire cycle, cargo moves to belt 1
    for _ in range(4):
        tick(eb)
    assert belts[0].cargo is None, "Belt 0 should be empty after first fire"
    assert belts[1].cargo == CargoType.RED, "Belt 1 should have cargo after first fire"

    # After 8 ticks: cargo on belt 2
    for _ in range(4):
        tick(eb)
    assert belts[1].cargo is None
    assert belts[2].cargo == CargoType.RED

    # After 12 ticks: cargo on belt 3
    for _ in range(4):
        tick(eb)
    assert belts[2].cargo is None
    assert belts[3].cargo == CargoType.RED

    # After 16 ticks: cargo on belt 4 (last belt)
    for _ in range(4):
        tick(eb)
    assert belts[3].cargo is None
    assert belts[4].cargo == CargoType.RED

    # After 20 ticks: cargo stays on belt 4 (no output target)
    for _ in range(4):
        tick(eb)
    assert belts[4].cargo == CargoType.RED, "Cargo should stay on last belt"

    # All other belts empty
    for i in range(4):
        assert belts[i].cargo is None, f"Belt {i} should be empty"

    print("  PASS: test_five_belt_chain")


def test_cargo_visual_sync():
    """Cargo visual data is synced to mino_data when intents apply."""
    eb, _ = fresh_entity_env()
    reset_recipe_ids()
    recipes = create_starting_recipes()
    belt_recipe = [r for r in recipes if r.entity_type == EntityType.BELT][0]

    belts = _make_belt_chain(eb, belt_recipe, 2)
    belts[0].cargo = CargoType.RED
    # Manually sync visuals for belt 0 (normally done by debug UI or placement)
    from engine.tick import _sync_cargo_visual
    _sync_cargo_visual(belts[0], eb.mino_board)

    # Check that belt 0's mino has cargo_hue set
    m0_id = belts[0].minos[0]._id
    assert eb.mino_board._mino_data[m0_id, 1] == CARGO_HUES[CargoType.RED]

    # Fire ticks until cargo moves
    for _ in range(4):
        tick(eb)

    # After move: belt 0 should have cargo_hue = -1.0, belt 1 should have RED hue
    assert eb.mino_board._mino_data[m0_id, 1] == -1.0, "Belt 0 should show no cargo"
    m1_id = belts[1].minos[0]._id
    assert eb.mino_board._mino_data[m1_id, 1] == CARGO_HUES[CargoType.RED], \
        "Belt 1 should show RED cargo"

    print("  PASS: test_cargo_visual_sync")


# ── Splitter tests (Step 6) ────────────────────────────────────────

def test_splitter_starting_recipe_has_extras():
    """Starting splitter recipe has SplitterExtras with >= 2 output_offsets."""
    reset_recipe_ids()
    recipes = create_starting_recipes()
    splitter_recipe = [r for r in recipes if r.entity_type == EntityType.SPLITTER][0]
    assert splitter_recipe.extras is not None
    assert isinstance(splitter_recipe.extras, SplitterExtras)
    assert len(splitter_recipe.extras.output_offsets) >= 2
    assert splitter_recipe.extras.input_offset != splitter_recipe.extras.output_offsets[0]
    print("  PASS: test_splitter_starting_recipe_has_extras")


def _make_splitter_with_outputs(eb, recipes):
    """Place a splitter with belts at its two output positions.

    Returns (splitter, output_belt_0, output_belt_1).
    The splitter and belts are all at orientation 0.
    """
    splitter_recipe = [r for r in recipes if r.entity_type == EntityType.SPLITTER][0]
    belt_recipe = [r for r in recipes if r.entity_type == EntityType.BELT][0]

    species_s = splitter_recipe.minos[0].species
    species_b = belt_recipe.minos[0].species

    # Place splitter at (10, 10)
    sx, sy = 10, 10
    m_s = Mino(species_s, Transform(sx, sy, 0))
    splitter = Entity([m_s], recipe_id=splitter_recipe.id,
                      entity_type=EntityType.SPLITTER,
                      speed=1.0,  # speed 1.0 for testing (fires every tick)
                      productivity=splitter_recipe.productivity,
                      extras=splitter_recipe.extras)
    assert eb.add(splitter), "Splitter placement failed"

    # Compute world-coord output positions
    from engine.tick import _world_offset
    o0 = _world_offset(splitter_recipe.extras.output_offsets[0], 0, sx, sy)
    o1 = _world_offset(splitter_recipe.extras.output_offsets[1], 0, sx, sy)

    # Place single-cell belts at each output position
    out0_mino = Mino(np.array([[0, 0]]), Transform(o0[0], o0[1], 0))
    out0 = Entity([out0_mino], entity_type=EntityType.BELT, speed=1.0,
                  extras=belt_recipe.extras)
    assert eb.add(out0), f"Output belt 0 at {o0} placement failed"

    out1_mino = Mino(np.array([[0, 0]]), Transform(o1[0], o1[1], 0))
    out1 = Entity([out1_mino], entity_type=EntityType.BELT, speed=1.0,
                  extras=belt_recipe.extras)
    assert eb.add(out1), f"Output belt 1 at {o1} placement failed"

    return splitter, out0, out1


def test_splitter_round_robin():
    """Splitter alternates between two outputs over successive fire cycles."""
    eb, _ = fresh_entity_env()
    reset_recipe_ids()
    recipes = create_starting_recipes()

    splitter, out0, out1 = _make_splitter_with_outputs(eb, recipes)

    # First fire: give splitter cargo, tick. update_count=0 -> output index 0
    splitter.cargo = CargoType.RED
    tick(eb)

    assert splitter.cargo is None, "Splitter should have pushed"
    assert out0.cargo == CargoType.RED, "First push should go to output 0"
    assert out1.cargo is None

    # Clear output 0 for next round
    out0.cargo = None

    # Second fire: give splitter cargo, tick. update_count=1 -> output index 1
    splitter.cargo = CargoType.BLUE
    tick(eb)

    assert splitter.cargo is None, "Splitter should have pushed again"
    assert out0.cargo is None
    assert out1.cargo == CargoType.BLUE, "Second push should go to output 1"

    # Clear output 1
    out1.cargo = None

    # Third fire: update_count=2 -> output index 0 (wraps around)
    splitter.cargo = CargoType.GREEN
    tick(eb)

    assert splitter.cargo is None
    assert out0.cargo == CargoType.GREEN, "Third push should wrap to output 0"

    print("  PASS: test_splitter_round_robin")


def test_splitter_blocked_output_holds():
    """Splitter does NOT fall through to next output if selected output is blocked."""
    eb, _ = fresh_entity_env()
    reset_recipe_ids()
    recipes = create_starting_recipes()

    splitter, out0, out1 = _make_splitter_with_outputs(eb, recipes)

    # Block output 0: give it cargo already
    out0.cargo = CargoType.BLUE

    # Give splitter cargo, tick. update_count=0 -> tries output 0, blocked
    splitter.cargo = CargoType.RED
    tick(eb)

    assert splitter.cargo == CargoType.RED, "Splitter should hold cargo (output 0 blocked)"
    assert out1.cargo is None, "Output 1 should NOT receive cargo (no fallthrough)"

    print("  PASS: test_splitter_blocked_output_holds")


def test_splitter_pull():
    """Empty splitter pulls from its input position."""
    eb, _ = fresh_entity_env()
    reset_recipe_ids()
    recipes = create_starting_recipes()

    splitter_recipe = [r for r in recipes if r.entity_type == EntityType.SPLITTER][0]
    species_s = splitter_recipe.minos[0].species

    # Place splitter at (10, 10)
    sx, sy = 10, 10
    m_s = Mino(species_s, Transform(sx, sy, 0))
    splitter = Entity([m_s], recipe_id=splitter_recipe.id,
                      entity_type=EntityType.SPLITTER,
                      speed=1.0,
                      productivity=splitter_recipe.productivity,
                      extras=splitter_recipe.extras)
    assert eb.add(splitter)

    # Place a source entity at the splitter's input position
    from engine.tick import _world_offset
    ix, iy = _world_offset(splitter_recipe.extras.input_offset, 0, sx, sy)
    source_mino = Mino(np.array([[0, 0]]), Transform(ix, iy, 0))
    source = Entity([source_mino], entity_type=EntityType.DRILL, speed=0.0,
                    cargo=CargoType.RED)
    assert eb.add(source)

    assert splitter.cargo is None
    tick(eb)

    assert splitter.cargo == CargoType.RED, "Splitter should have pulled from input"
    assert source.cargo is None

    print("  PASS: test_splitter_pull")


# ── Bridge tests (Step 6) ────────────────────────────────────────

def test_bridge_starting_recipe_has_extras():
    """Starting bridge recipe has BridgeExtras and 2 minos."""
    reset_recipe_ids()
    recipes = create_starting_recipes()
    bridge_recipe = [r for r in recipes if r.entity_type == EntityType.BRIDGE][0]
    assert bridge_recipe.extras is not None
    assert isinstance(bridge_recipe.extras, BridgeExtras)
    assert len(bridge_recipe.minos) == 2
    assert bridge_recipe.extras.input_offset != bridge_recipe.extras.output_offset
    print("  PASS: test_bridge_starting_recipe_has_extras")


def test_bridge_teleport():
    """Bridge moves cargo across the gap between its two minos."""
    eb, _ = fresh_entity_env()
    reset_recipe_ids()
    recipes = create_starting_recipes()

    bridge_recipe = [r for r in recipes if r.entity_type == EntityType.BRIDGE][0]

    # Place bridge at (10, 10) — creates two minos separated by a gap
    bx, by = 10, 10
    minos = []
    for mt in bridge_recipe.minos:
        m = Mino(mt.species, Transform(
            mt.local_transform.x + bx,
            mt.local_transform.y + by,
            mt.local_transform.orientation,
        ))
        minos.append(m)

    bridge = Entity(minos, recipe_id=bridge_recipe.id,
                    entity_type=EntityType.BRIDGE,
                    speed=1.0,
                    productivity=bridge_recipe.productivity,
                    extras=bridge_recipe.extras)
    assert eb.add(bridge), "Bridge placement failed"

    # Place a source at the bridge's input position
    from engine.tick import _world_offset
    ix, iy = _world_offset(bridge_recipe.extras.input_offset, 0, bx, by)
    source_mino = Mino(np.array([[0, 0]]), Transform(ix, iy, 0))
    source = Entity([source_mino], entity_type=EntityType.DRILL, speed=0.0,
                    cargo=CargoType.RED)
    assert eb.add(source), f"Source at ({ix},{iy}) placement failed"

    # Place a target at the bridge's output position
    ox, oy = _world_offset(bridge_recipe.extras.output_offset, 0, bx, by)
    target_mino = Mino(np.array([[0, 0]]), Transform(ox, oy, 0))
    target = Entity([target_mino], entity_type=EntityType.BELT, speed=0.0,
                    extras=None)
    assert eb.add(target), f"Target at ({ox},{oy}) placement failed"

    # Tick 1: bridge pulls from source
    tick(eb)
    assert bridge.cargo == CargoType.RED, "Bridge should have pulled cargo"
    assert source.cargo is None

    # Tick 2: bridge pushes to target (across the gap)
    tick(eb)
    assert bridge.cargo is None, "Bridge should have pushed cargo"
    assert target.cargo == CargoType.RED, "Target should have received cargo (teleport)"

    print("  PASS: test_bridge_teleport")


# ── Conflict resolution tests (Step 6) ────────────────────────────

def test_pull_conflict_resolution():
    """Two entities pulling from the same source: contested resource picks winner."""
    eb, _ = fresh_entity_env()
    reset_recipe_ids()
    recipes = create_starting_recipes()

    belt_recipe = [r for r in recipes if r.entity_type == EntityType.BELT][0]
    species_b = belt_recipe.minos[0].species

    # Place a source entity with cargo at (10, 10)
    source_mino = Mino(np.array([[0, 0]]), Transform(10, 10, 0))
    source = Entity([source_mino], entity_type=EntityType.DRILL, speed=0.0,
                    cargo=CargoType.RED)
    assert eb.add(source)

    # Place two belts whose input offsets both point to (10, 10)
    # Belt A at position such that its input = (10, 10)
    # For belt extras input_offset = (min_x - 1, min_y),
    # so belt at (10 - input_offset[0], 10 - input_offset[1]) would have input at (10, 10)
    io = belt_recipe.extras.input_offset
    ax = 10 - io[0]
    ay = 10 - io[1]
    m_a = Mino(species_b, Transform(ax, ay, 0))
    belt_a = Entity([m_a], recipe_id=belt_recipe.id,
                    entity_type=EntityType.BELT, speed=1.0,
                    extras=belt_recipe.extras)
    # This belt's footprint might overlap the source — use a different approach:
    # Place source AWAY from belts, and put two belts' inputs on the source.
    # Actually, let's use a simpler setup with single-cell minos.
    eb2, _ = fresh_entity_env()

    # Source at (5, 5)
    src_m = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    src = Entity([src_m], entity_type=EntityType.DRILL, speed=0.0,
                 cargo=CargoType.RED)
    assert eb2.add(src)

    # Belt A at (6, 5) with input_offset=(-1, 0) -> input at (5, 5)
    belt_extras = BeltExtras(input_offset=(-1, 0), output_offset=(1, 0))
    m_a = Mino(np.array([[0, 0]]), Transform(6, 5, 0))
    a = Entity([m_a], entity_type=EntityType.BELT, speed=1.0, extras=belt_extras)
    assert eb2.add(a)

    # Belt B at (5, 6) with input_offset=(0, -1) -> input at (5, 5)
    belt_extras_b = BeltExtras(input_offset=(0, -1), output_offset=(0, 1))
    m_b = Mino(np.array([[0, 0]]), Transform(5, 6, 0))
    b = Entity([m_b], entity_type=EntityType.BELT, speed=1.0, extras=belt_extras_b)
    assert eb2.add(b)

    # Both fire on tick 1, both try to pull from src
    tick(eb2)

    # Only one should get the cargo
    got_cargo = (a.cargo is not None) + (b.cargo is not None)
    assert got_cargo == 1, f"Exactly one belt should get cargo, got {got_cargo}"
    assert src.cargo is None, "Source should have lost cargo"

    print("  PASS: test_pull_conflict_resolution")


def test_push_conflict_resolution():
    """Two entities pushing to same target: contested resource picks winner."""
    eb, _ = fresh_entity_env()

    # Target at (5, 5) — empty belt
    belt_extras_t = BeltExtras(input_offset=(-1, 0), output_offset=(1, 0))
    t_m = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    target = Entity([t_m], entity_type=EntityType.BELT, speed=0.0, extras=belt_extras_t)
    assert eb.add(target)

    # Belt A at (4, 5) with output_offset=(1, 0) -> output at (5, 5)
    belt_extras_a = BeltExtras(input_offset=(-1, 0), output_offset=(1, 0))
    m_a = Mino(np.array([[0, 0]]), Transform(4, 5, 0))
    a = Entity([m_a], entity_type=EntityType.BELT, speed=1.0, extras=belt_extras_a,
               cargo=CargoType.RED)
    assert eb.add(a)

    # Belt B at (5, 4) with output_offset=(0, 1) -> output at (5, 5)
    belt_extras_b = BeltExtras(input_offset=(0, -1), output_offset=(0, 1))
    m_b = Mino(np.array([[0, 0]]), Transform(5, 4, 0))
    b = Entity([m_b], entity_type=EntityType.BELT, speed=1.0, extras=belt_extras_b,
               cargo=CargoType.BLUE)
    assert eb.add(b)

    # Both fire on tick 1, both try to push to target
    tick(eb)

    # Only one should succeed
    assert target.cargo is not None, "Target should have received cargo"
    pushed = (a.cargo is None) + (b.cargo is None)
    assert pushed == 1, f"Exactly one pusher should have succeeded, got {pushed}"

    print("  PASS: test_push_conflict_resolution")


def test_five_belt_chain_with_conflict_resolution():
    """Existing 5-belt chain test still works with conflict resolution enabled."""
    eb, _ = fresh_entity_env()
    reset_recipe_ids()
    recipes = create_starting_recipes()
    belt_recipe = [r for r in recipes if r.entity_type == EntityType.BELT][0]

    belts = _make_belt_chain(eb, belt_recipe, 5)
    belts[0].cargo = CargoType.RED

    # 16 ticks = 4 fire cycles, cargo traverses all 5 belts
    for _ in range(16):
        tick(eb)

    assert belts[4].cargo == CargoType.RED, "Cargo should be on last belt"
    for i in range(4):
        assert belts[i].cargo is None, f"Belt {i} should be empty"

    print("  PASS: test_five_belt_chain_with_conflict_resolution")


# ── Drill + ore tests (Step 7) ────────────────────────────────────

def test_ore_layer():
    """MinoBoard ore layer stores and retrieves ore types."""
    id_provider.reset()
    board = MinoBoard(16, 16)
    board.set_ore(3, 3, CargoType.RED)
    assert board.ore_at(3, 3) == CargoType.RED
    assert board.ore_at(4, 4) is None
    assert board._ore_grid[3, 3] == CargoType.RED + 1
    board.remove_ore(3, 3)
    assert board.ore_at(3, 3) is None
    assert board._ore_grid[3, 3] == 0
    print("  PASS: test_ore_layer")


def test_drill_produces_from_ore():
    """Drill with empty cargo on ore produces cargo of that ore type."""
    eb, _ = fresh_entity_env()
    eb.mino_board.set_ore(5, 5, CargoType.RED)

    # Place a pylon nearby to power the drill (radius 3.0, at (5, 7))
    m_p = Mino(np.array([[0, 0]]), Transform(5, 7, 0))
    pylon = Entity([m_p], entity_type=EntityType.PYLON, speed=1.0)
    assert eb.add(pylon)

    # Place a drill at (5, 5) — within pylon radius
    m = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    drill = Entity([m], entity_type=EntityType.DRILL, speed=1.0)
    assert eb.add(drill)

    assert drill.cargo is None
    tick(eb)
    assert drill.cargo == CargoType.RED, "Drill should produce ore"
    print("  PASS: test_drill_produces_from_ore")


def test_drill_no_ore_no_produce():
    """Drill not on ore produces nothing even when powered."""
    eb, _ = fresh_entity_env()

    # Pylon at (5, 7) powers the area
    m_p = Mino(np.array([[0, 0]]), Transform(5, 7, 0))
    pylon = Entity([m_p], entity_type=EntityType.PYLON, speed=1.0)
    assert eb.add(pylon)

    m = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    drill = Entity([m], entity_type=EntityType.DRILL, speed=1.0)
    assert eb.add(drill)

    tick(eb)
    assert drill.cargo is None, "Drill should not produce without ore"
    print("  PASS: test_drill_no_ore_no_produce")


def test_drill_holds_when_full():
    """Drill with cargo does nothing (waits for belt to pull)."""
    eb, _ = fresh_entity_env()
    eb.mino_board.set_ore(5, 5, CargoType.BLUE)

    m_p = Mino(np.array([[0, 0]]), Transform(5, 7, 0))
    pylon = Entity([m_p], entity_type=EntityType.PYLON, speed=1.0)
    assert eb.add(pylon)

    m = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    drill = Entity([m], entity_type=EntityType.DRILL, speed=1.0,
                   cargo=CargoType.BLUE)
    assert eb.add(drill)

    tick(eb)
    assert drill.cargo == CargoType.BLUE, "Drill should hold cargo"
    print("  PASS: test_drill_holds_when_full")


def test_drill_multi_ore_colors():
    """Drill on cells with multiple ore colors cycles through them."""
    eb, _ = fresh_entity_env()
    # Two ore colors under a 2-cell drill footprint
    eb.mino_board.set_ore(5, 5, CargoType.RED)
    eb.mino_board.set_ore(6, 5, CargoType.BLUE)

    # Pylon nearby
    m_p = Mino(np.array([[0, 0]]), Transform(5, 7, 0))
    pylon = Entity([m_p], entity_type=EntityType.PYLON, speed=1.0)
    assert eb.add(pylon)

    m = Mino(np.array([[0, 0], [1, 0]]), Transform(5, 5, 0))
    drill = Entity([m], entity_type=EntityType.DRILL, speed=1.0)
    assert eb.add(drill)

    # First fire: update_count=0. sorted = [RED(0), BLUE(5)]. index 0 -> RED
    tick(eb)
    assert drill.cargo == CargoType.RED, "First extraction should be RED (sorted first)"
    # Clear cargo for next cycle
    drill.cargo = None

    # Second fire: update_count=1. index 1 -> BLUE
    tick(eb)
    assert drill.cargo == CargoType.BLUE, "Second extraction should be BLUE"
    print("  PASS: test_drill_multi_ore_colors")


def test_belt_pulls_from_drill():
    """Belt adjacent to drill pulls cargo from drill."""
    eb, _ = fresh_entity_env()
    eb.mino_board.set_ore(5, 5, CargoType.GREEN)

    # Pylon nearby
    m_p = Mino(np.array([[0, 0]]), Transform(5, 7, 0))
    pylon = Entity([m_p], entity_type=EntityType.PYLON, speed=1.0)
    assert eb.add(pylon)

    # Drill at (5, 5)
    m_drill = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    drill = Entity([m_drill], entity_type=EntityType.DRILL, speed=1.0)
    assert eb.add(drill)

    # Belt at (6, 5) with input_offset=(-1, 0) -> input at (5, 5) = drill
    belt_extras = BeltExtras(input_offset=(-1, 0), output_offset=(1, 0))
    m_belt = Mino(np.array([[0, 0]]), Transform(6, 5, 0))
    belt = Entity([m_belt], entity_type=EntityType.BELT, speed=1.0,
                  extras=belt_extras)
    assert eb.add(belt)

    # Tick 1: drill produces GREEN into itself
    tick(eb)
    assert drill.cargo == CargoType.GREEN

    # Tick 2: belt pulls GREEN from drill
    tick(eb)
    assert drill.cargo is None, "Belt should have pulled from drill"
    assert belt.cargo == CargoType.GREEN, "Belt should have drill's cargo"
    print("  PASS: test_belt_pulls_from_drill")


# ── Pylon + power gating tests (Step 8) ────────────────────────

def test_pylon_produces_electron():
    """Pylon with empty cargo produces ELECTRON."""
    eb, _ = fresh_entity_env()
    m = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    pylon = Entity([m], entity_type=EntityType.PYLON, speed=1.0)
    assert eb.add(pylon)

    assert pylon.cargo is None
    tick(eb)
    assert pylon.cargo == CargoType.ELECTRON, "Pylon should produce ELECTRON"
    print("  PASS: test_pylon_produces_electron")


def test_pylon_holds_when_full():
    """Pylon with cargo does nothing."""
    eb, _ = fresh_entity_env()
    m = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    pylon = Entity([m], entity_type=EntityType.PYLON, speed=1.0,
                   cargo=CargoType.ELECTRON)
    assert eb.add(pylon)

    tick(eb)
    assert pylon.cargo == CargoType.ELECTRON
    print("  PASS: test_pylon_holds_when_full")


def test_belt_pulls_from_pylon():
    """Belt pulls ELECTRON from adjacent pylon."""
    eb, _ = fresh_entity_env()

    # Pylon at (5, 5)
    m_p = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    pylon = Entity([m_p], entity_type=EntityType.PYLON, speed=1.0)
    assert eb.add(pylon)

    # Belt at (6, 5) with input at (5, 5)
    belt_extras = BeltExtras(input_offset=(-1, 0), output_offset=(1, 0))
    m_b = Mino(np.array([[0, 0]]), Transform(6, 5, 0))
    belt = Entity([m_b], entity_type=EntityType.BELT, speed=1.0,
                  extras=belt_extras)
    assert eb.add(belt)

    # Tick 1: pylon produces ELECTRON
    tick(eb)
    assert pylon.cargo == CargoType.ELECTRON

    # Tick 2: belt pulls ELECTRON from pylon
    tick(eb)
    assert pylon.cargo is None, "Belt should have pulled from pylon"
    assert belt.cargo == CargoType.ELECTRON
    print("  PASS: test_belt_pulls_from_pylon")


def test_drill_unpowered_no_produce():
    """Drill outside pylon radius does not produce."""
    eb, _ = fresh_entity_env()

    # Ore at (5, 5), drill at (5, 5) — no pylon nearby
    eb.mino_board.set_ore(5, 5, CargoType.RED)
    m = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    drill = Entity([m], entity_type=EntityType.DRILL, speed=1.0)
    assert eb.add(drill)

    tick(eb)
    assert drill.cargo is None, "Unpowered drill should not produce"
    print("  PASS: test_drill_unpowered_no_produce")


def test_drill_powered_produces():
    """Drill within pylon radius produces normally."""
    eb, _ = fresh_entity_env()

    # Pylon at (5, 5) with productivity 1.0 -> radius 3.0
    m_p = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    pylon = Entity([m_p], entity_type=EntityType.PYLON, speed=1.0,
                   productivity=1.0)
    assert eb.add(pylon)

    # Drill at (7, 5) — distance = 2 cells (center-to-center), within radius 3.0
    eb.mino_board.set_ore(7, 5, CargoType.GREEN)
    m_d = Mino(np.array([[0, 0]]), Transform(7, 5, 0))
    drill = Entity([m_d], entity_type=EntityType.DRILL, speed=1.0)
    assert eb.add(drill)

    tick(eb)
    assert drill.cargo == CargoType.GREEN, "Powered drill should produce"
    print("  PASS: test_drill_powered_produces")


def test_drill_outside_radius_no_produce():
    """Drill just outside pylon radius does not produce."""
    eb, _ = fresh_entity_env()

    # Pylon at (5, 5), productivity 1.0 -> radius 3.0
    m_p = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    pylon = Entity([m_p], entity_type=EntityType.PYLON, speed=1.0,
                   productivity=1.0)
    assert eb.add(pylon)

    # Drill at (9, 5) — distance = 4 cells, outside radius 3.0
    eb.mino_board.set_ore(9, 5, CargoType.RED)
    m_d = Mino(np.array([[0, 0]]), Transform(9, 5, 0))
    drill = Entity([m_d], entity_type=EntityType.DRILL, speed=1.0)
    assert eb.add(drill)

    tick(eb)
    assert drill.cargo is None, "Drill outside pylon radius should not produce"
    print("  PASS: test_drill_outside_radius_no_produce")


def test_pylon_not_power_gated():
    """Pylon itself is not power-gated; it always produces."""
    eb, _ = fresh_entity_env()

    # Single pylon with no other pylons nearby
    m = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    pylon = Entity([m], entity_type=EntityType.PYLON, speed=1.0)
    assert eb.add(pylon)

    tick(eb)
    assert pylon.cargo == CargoType.ELECTRON, "Pylon should produce even without other pylons"
    print("  PASS: test_pylon_not_power_gated")


# ── Lab + research tests (Step 10) ─────────────────────────────────

def test_lab_state():
    """LabState defaults to idle with no target recipe."""
    state = LabState()
    assert state.target_recipe_id is None
    assert state.idle is True
    state.target_recipe_id = 42
    state.idle = False
    assert state.target_recipe_id == 42
    assert not state.idle
    print("  PASS: test_lab_state")


def test_research_state():
    """ResearchState tracks progress and awards points with threshold escalation."""
    from engine.player_state import ResearchState
    reset_recipe_ids()
    ps = PlayerState()
    recipes = create_starting_recipes()
    for r in recipes:
        ps.add_recipe(r, starting_count=5)

    recipe = recipes[0]  # tier 0
    rs = ps.ensure_research(recipe.id)
    assert rs.threshold == 10, f"Expected threshold 10, got {rs.threshold}"  # 10 * (0 + 1)
    assert rs.progress == 0
    assert rs.points == 0

    # Award 9 progress units: no point yet
    for _ in range(9):
        awarded = ps.award_research_progress(recipe.id)
        assert not awarded
    assert rs.progress == 9
    assert rs.points == 0

    # 10th unit awards a point and resets progress
    awarded = ps.award_research_progress(recipe.id)
    assert awarded
    assert rs.points == 1
    assert rs.progress == 0
    assert rs.threshold == 15, f"Expected threshold 15, got {rs.threshold}"  # ceil(10 * 1.5)

    print("  PASS: test_research_state")


def test_assembler_activates_lab():
    """Assembler completion activates an adjacent idle lab with matching recipe."""
    eb, _ = fresh_entity_env()
    reset_recipe_ids()

    # Pylon for power
    m_p = Mino(np.array([[0, 0]]), Transform(5, 3, 0))
    pylon = Entity([m_p], entity_type=EntityType.PYLON, speed=1.0)
    assert eb.add(pylon)

    # Assembler at (5, 5) with a recipe that costs 1 RED
    m_a = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    asm = Entity([m_a], entity_type=EntityType.ASSEMBLER, speed=1.0,
                 state=AssemblerState(
                     target_recipe_id=99,
                     remaining_cost={int(CargoType.RED): 1},
                     cost_template={int(CargoType.RED): 1},
                 ))
    assert eb.add(asm)

    # Lab at (6, 5) — adjacent to assembler — researching recipe 99
    m_l = Mino(np.array([[0, 0]]), Transform(6, 5, 0))
    lab = Entity([m_l], entity_type=EntityType.LAB, speed=1.0,
                 state=LabState(target_recipe_id=99, idle=True))
    assert eb.add(lab)

    # Source with RED cargo at (4, 5) — adjacent to assembler
    m_s = Mino(np.array([[0, 0]]), Transform(4, 5, 0))
    source = Entity([m_s], entity_type=EntityType.BELT, speed=0.0,
                    cargo=CargoType.RED)
    assert eb.add(source)

    # Tick 1: assembler consumes RED from source -> cost all zero -> completion
    # Adjacent lab with matching recipe -> lab activated, nothing goes to inventory
    _fired, produced, researched = tick(eb)
    assert len(produced) == 0, "Output should go to lab, not inventory"
    assert not lab.state.idle, "Lab should be activated"

    # Tick 2: lab fires, emits ProduceResearchIntent, goes back to idle
    _fired, produced, researched = tick(eb)
    assert lab.state.idle, "Lab should return to idle after producing research"
    assert len(researched) == 1
    assert researched[0] == 99

    print("  PASS: test_assembler_activates_lab")


def test_assembler_no_lab_produces_to_inventory():
    """Assembler completion without adjacent lab produces to inventory as before."""
    eb, _ = fresh_entity_env()
    reset_recipe_ids()

    # Pylon for power
    m_p = Mino(np.array([[0, 0]]), Transform(5, 3, 0))
    pylon = Entity([m_p], entity_type=EntityType.PYLON, speed=1.0)
    assert eb.add(pylon)

    # Assembler at (5, 5)
    m_a = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    asm = Entity([m_a], entity_type=EntityType.ASSEMBLER, speed=1.0,
                 state=AssemblerState(
                     target_recipe_id=99,
                     remaining_cost={int(CargoType.RED): 1},
                     cost_template={int(CargoType.RED): 1},
                 ))
    assert eb.add(asm)

    # Source with RED cargo adjacent
    m_s = Mino(np.array([[0, 0]]), Transform(4, 5, 0))
    source = Entity([m_s], entity_type=EntityType.BELT, speed=0.0,
                    cargo=CargoType.RED)
    assert eb.add(source)

    _fired, produced, researched = tick(eb)
    assert len(produced) == 1
    assert produced[0] == 99
    assert len(researched) == 0

    print("  PASS: test_assembler_no_lab_produces_to_inventory")


def test_lab_no_recipe_does_nothing():
    """Lab with no target recipe emits no intent."""
    eb, _ = fresh_entity_env()

    m_p = Mino(np.array([[0, 0]]), Transform(5, 3, 0))
    pylon = Entity([m_p], entity_type=EntityType.PYLON, speed=1.0)
    assert eb.add(pylon)

    m_l = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    lab = Entity([m_l], entity_type=EntityType.LAB, speed=1.0,
                 state=LabState(target_recipe_id=None, idle=False))
    assert eb.add(lab)

    _fired, produced, researched = tick(eb)
    assert len(researched) == 0

    print("  PASS: test_lab_no_recipe_does_nothing")


def test_lab_idle_does_nothing():
    """Idle lab with target recipe emits no intent until activated."""
    eb, _ = fresh_entity_env()

    m_p = Mino(np.array([[0, 0]]), Transform(5, 3, 0))
    pylon = Entity([m_p], entity_type=EntityType.PYLON, speed=1.0)
    assert eb.add(pylon)

    m_l = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    lab = Entity([m_l], entity_type=EntityType.LAB, speed=1.0,
                 state=LabState(target_recipe_id=42, idle=True))
    assert eb.add(lab)

    _fired, produced, researched = tick(eb)
    assert len(researched) == 0
    assert lab.state.idle, "Lab should remain idle"

    print("  PASS: test_lab_idle_does_nothing")


def test_lab_mismatched_recipe_not_activated():
    """Assembler completion does not activate lab with different target recipe."""
    eb, _ = fresh_entity_env()
    reset_recipe_ids()

    # Pylon for power
    m_p = Mino(np.array([[0, 0]]), Transform(5, 3, 0))
    pylon = Entity([m_p], entity_type=EntityType.PYLON, speed=1.0)
    assert eb.add(pylon)

    # Assembler producing recipe 99
    m_a = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    asm = Entity([m_a], entity_type=EntityType.ASSEMBLER, speed=1.0,
                 state=AssemblerState(
                     target_recipe_id=99,
                     remaining_cost={int(CargoType.RED): 1},
                     cost_template={int(CargoType.RED): 1},
                 ))
    assert eb.add(asm)

    # Lab researching DIFFERENT recipe (42)
    m_l = Mino(np.array([[0, 0]]), Transform(6, 5, 0))
    lab = Entity([m_l], entity_type=EntityType.LAB, speed=1.0,
                 state=LabState(target_recipe_id=42, idle=True))
    assert eb.add(lab)

    # Source with RED cargo
    m_s = Mino(np.array([[0, 0]]), Transform(4, 5, 0))
    source = Entity([m_s], entity_type=EntityType.BELT, speed=0.0,
                    cargo=CargoType.RED)
    assert eb.add(source)

    _fired, produced, researched = tick(eb)
    # Lab recipe doesn't match -> output goes to inventory
    assert len(produced) == 1
    assert produced[0] == 99
    assert lab.state.idle, "Lab should NOT be activated (recipe mismatch)"

    print("  PASS: test_lab_mismatched_recipe_not_activated")


def test_full_research_chain():
    """Acceptance: production chain feeds assembler -> lab -> research points accrue."""
    eb, _ = fresh_entity_env()
    reset_recipe_ids()

    ps = PlayerState()
    recipes = create_starting_recipes()
    for r in recipes:
        ps.add_recipe(r, starting_count=5)

    target_recipe = recipes[0]
    ps.ensure_research(target_recipe.id)

    # Pylon at (5, 3) powers everything
    m_p = Mino(np.array([[0, 0]]), Transform(5, 3, 0))
    pylon = Entity([m_p], entity_type=EntityType.PYLON, speed=1.0)
    assert eb.add(pylon)

    # Assembler at (5, 5) targeting recipe 0, costs 1 RED
    m_a = Mino(np.array([[0, 0]]), Transform(5, 5, 0))
    asm = Entity([m_a], entity_type=EntityType.ASSEMBLER, speed=1.0,
                 state=AssemblerState(
                     target_recipe_id=target_recipe.id,
                     remaining_cost={int(CargoType.RED): 1},
                     cost_template={int(CargoType.RED): 1},
                 ))
    assert eb.add(asm)

    # Lab at (6, 5) researching same recipe
    m_l = Mino(np.array([[0, 0]]), Transform(6, 5, 0))
    lab = Entity([m_l], entity_type=EntityType.LAB, speed=1.0,
                 state=LabState(target_recipe_id=target_recipe.id, idle=True))
    assert eb.add(lab)

    rs = ps.research[target_recipe.id]
    total_research = 0

    # Run 3 production cycles
    for cycle in range(3):
        # Place RED cargo adjacent to assembler each cycle
        src_mino = Mino(np.array([[0, 0]]), Transform(4, 5, 0))
        src_entity = Entity([src_mino], entity_type=EntityType.BELT, speed=0.0,
                            cargo=CargoType.RED)
        assert eb.add(src_entity), f"Source placement failed on cycle {cycle}"

        # Tick: assembler consumes, activates lab
        _fired, produced, researched = tick(eb)
        for rid in produced:
            ps.add_to_inventory(rid)
        for rid in researched:
            ps.award_research_progress(rid)

        # Tick: lab fires, produces research
        _fired, produced, researched = tick(eb)
        for rid in produced:
            ps.add_to_inventory(rid)
        for rid in researched:
            ps.award_research_progress(rid)
            total_research += 1

        # Clean up source entity
        eb.remove(src_entity.id)
        src_mino.release()
        src_entity.release()

    assert total_research == 3, f"Expected 3 research events, got {total_research}"
    assert rs.progress == 3, f"Expected progress 3, got {rs.progress}"

    print("  PASS: test_full_research_chain")


# ── Runner ─────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("Running tests...")
    test_transform()
    test_board_basics()
    test_conflict_scenario()
    test_deselect_conflicted_mino()
    test_select_overlapping_rejected()
    test_rotation_outside_move_mode()
    test_box_select_deselect_then_select()
    print()
    print("Running entity tests...")
    test_entity_add_remove()
    test_entity_add_overlap_rejected()
    test_entity_at_lookup()
    test_entity_mino_mapping()
    test_entity_select_deselect_flow()
    test_entity_add_rollback()
    print()
    print("Running species tests...")
    test_species_registry()
    test_mino_from_species()
    test_mino_raw_shape_still_works()
    test_species_mino_on_board()
    print()
    print("Running recipe & inventory tests...")
    test_starting_recipes()
    test_player_state_inventory()
    test_recipe_to_entity()
    test_entity_recipe_id_backward_compat()
    test_place_entity_on_board()
    test_delete_returns_to_inventory()
    print()
    print("Running tick driver tests...")
    test_tick_counter_increments()
    test_tick_speed_accumulation()
    test_tick_speed_one()
    test_tick_excess_speed_discarded()
    test_tick_defunct_entity_fires_but_no_intent()
    test_tick_zero_speed_never_fires()
    test_tick_deterministic_order()
    test_tick_multiple_speeds()
    print()
    print("Running cargo + belt tests (Step 5)...")
    test_cargo_type_enum()
    test_entity_cargo_slot()
    test_entity_extras_slot()
    test_belt_starting_recipe_has_extras()
    test_belt_push_single()
    test_belt_pull_single()
    test_belt_push_blocked()
    test_belt_no_target()
    test_five_belt_chain()
    test_cargo_visual_sync()
    print()
    print("Running splitter tests (Step 6)...")
    test_splitter_starting_recipe_has_extras()
    test_splitter_round_robin()
    test_splitter_blocked_output_holds()
    test_splitter_pull()
    print()
    print("Running bridge tests (Step 6)...")
    test_bridge_starting_recipe_has_extras()
    test_bridge_teleport()
    print()
    print("Running conflict resolution tests (Step 6)...")
    test_pull_conflict_resolution()
    test_push_conflict_resolution()
    test_five_belt_chain_with_conflict_resolution()
    print()
    print("Running drill + ore tests (Step 7)...")
    test_ore_layer()
    test_drill_produces_from_ore()
    test_drill_no_ore_no_produce()
    test_drill_holds_when_full()
    test_drill_multi_ore_colors()
    test_belt_pulls_from_drill()
    print()
    print("Running pylon + power gating tests (Step 8)...")
    test_pylon_produces_electron()
    test_pylon_holds_when_full()
    test_belt_pulls_from_pylon()
    test_drill_unpowered_no_produce()
    test_drill_powered_produces()
    test_drill_outside_radius_no_produce()
    test_pylon_not_power_gated()
    print()
    print("Running lab + research tests (Step 10)...")
    test_lab_state()
    test_research_state()
    test_assembler_activates_lab()
    test_assembler_no_lab_produces_to_inventory()
    test_lab_no_recipe_does_nothing()
    test_lab_idle_does_nothing()
    test_lab_mismatched_recipe_not_activated()
    test_full_research_chain()
    print("\nAll tests passed!")
