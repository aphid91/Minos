"""Engine tests and conflict semantics tests.

Run: python testing.py
"""

from engine import Transform, Mino, MinoBoard, SelectionBoard
from engine.mino import id_provider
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
    print("\nAll tests passed!")
