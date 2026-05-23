import math
import os
import time
import glfw
from ui import UIBase
from viewport import ViewportWindow
from inventory_window import InventoryWindow
from recipe_window import RecipeWindow
from toolbar_window import ToolbarWindow
from recipe_selection_window import RecipeSelectionWindow
from text_overlay import TextOverlay
import random as _random
from engine import (MinoBoard, Mino, Transform, SelectionBoard, Entity, EntityBoard,
                    PlayerState, BeltExtras, SplitterExtras, BridgeExtras,
                    SingleOutputExtras,
                    EntityType, ENTITY_TYPE_HUE, create_starting_recipes, tick,
                    AssemblerState, LabState, cost_to_cargo_types,
                    Species, SPECIES_BY_ID, compute_all_demands)
from engine.ore_gen import generate_ore, clear_ore
from engine.challenge import Challenge, is_challenge_solved
from engine.generator import generate_challenge
from engine.minter import mint_recipe, compute_footprint, compute_adjacent_cells
from engine.tick import _world_offset, PYLON_BASE_RADIUS, expand_footprint
from render import GridRenderer


# ── Frame profiling ──────────────────────────────────────────────

FRAME_PROFILING_ENABLED = True

_FRAME_PROFILE_INTERVAL = 60  # print summary every N frames

_frame_profile_data = {
    'frame_total': 0.0,
    'tick_time': 0.0,
    'port_grid': 0.0,
    'pylon_grid': 0.0,
    'overlays': 0.0,
    'render': 0.0,
    'render_upload': 0.0,
    'render_draw': 0.0,
    'ui_frame': 0.0,
    'frame_count': 0,
}


def _print_frame_profile():
    d = _frame_profile_data
    n = d['frame_count']
    if n == 0:
        return
    print(f"=== FRAME PROFILE ({n} frames) ===")
    print(f"  Total frame:       {d['frame_total']*1000/n:7.2f} ms/frame")
    print(f"  Tick time:         {d['tick_time']*1000/n:7.2f} ms/frame")
    print(f"  Port grid:         {d['port_grid']*1000/n:7.2f} ms/frame")
    print(f"  Pylon grid:        {d['pylon_grid']*1000/n:7.2f} ms/frame")
    print(f"  Overlays:          {d['overlays']*1000/n:7.2f} ms/frame")
    print(f"  Render:            {d['render']*1000/n:7.2f} ms/frame")
    print(f"    Upload:          {d['render_upload']*1000/n:7.2f} ms/frame")
    print(f"    Draw:            {d['render_draw']*1000/n:7.2f} ms/frame")
    print(f"  UI frame:          {d['ui_frame']*1000/n:7.2f} ms/frame")
    fps = n / d['frame_total'] if d['frame_total'] > 0 else 0
    accounted = (d['tick_time'] + d['port_grid'] + d['pylon_grid']
                 + d['overlays'] + d['render'] + d['ui_frame'])
    print(f"  Effective FPS:     {fps:.1f}")
    print(f"  Accounted:         {accounted*1000/n:7.2f} ms/frame")
    print(f"{'='*40}")
    for k in d:
        d[k] = 0


def _polygon_offsets(n: int, spacing: float) -> list[tuple[float, float]]:
    """Return n offsets arranged in a regular polygon (or centered for n=1)."""
    if n == 1:
        return [(0.0, 0.0)]
    if n == 2:
        return [(-spacing / 2, 0.0), (spacing / 2, 0.0)]
    offsets = []
    for i in range(n):
        angle = 2.0 * math.pi * i / n - math.pi / 2  # start from top
        offsets.append((spacing * math.cos(angle), spacing * math.sin(angle)))
    return offsets

def _overlay_text_color(hue: float) -> tuple[float, float, float]:
    """Black text for light circles (red, orange, yellow, green, cyan),
    white text for dark circles (blue, purple)."""
    if 0.55 < hue < 0.90:
        return (1.0, 1.0, 1.0)  # white on blue/purple
    return (0.0, 0.0, 0.0)      # black on everything else

_ENTITY_TYPE_HUE = ENTITY_TYPE_HUE

RESEARCH_BOARD_SIZE = 32
MINO_BOARD_SIZE = 1024
CLICK_DRAG_THRESHOLD_PX = 4
PLACE_DRAG_THRESHOLD_PX = 25


def _adjacency_mask(ox, oy, footprint):
    """Return a 4-bit uint8: bit0=up, bit1=right, bit2=down, bit3=left."""
    mask = 0
    if (ox, oy + 1) in footprint:
        mask |= 1   # up
    if (ox + 1, oy) in footprint:
        mask |= 2   # right
    if (ox, oy - 1) in footprint:
        mask |= 4   # down
    if (ox - 1, oy) in footprint:
        mask |= 8   # left
    return mask


class Orchestrator:
    def __init__(self, window, ctx):
        self.window = window
        self.ctx = ctx
        mino_board = MinoBoard(MINO_BOARD_SIZE,MINO_BOARD_SIZE)
        self._ore_seed = 42
        generate_ore(mino_board, seed=self._ore_seed)
        self.entity_board = EntityBoard(mino_board)
        self.board = mino_board  # alias for renderer/UI access
        self.selection = SelectionBoard(MINO_BOARD_SIZE,MINO_BOARD_SIZE)

        # Entity selection tracking: entity_id -> Entity
        # Holds Entity objects while their minos are in the SelectionBoard.
        self._selected_entities: dict[int, Entity] = {}

        # Interaction state
        self.mode: str = "select"
        self.mouse_down_pos: tuple[float, float] | None = None
        self.anchor_cell: tuple[int, int] | None = None
        self.last_mouse_cell: tuple[int, int] | None = None
        self.drag_rect: tuple[int, int, int, int] | None = None
        self.drag_move: bool = False          # True when move mode entered via left-drag
        self._move_refunded: bool = False     # True when inventory was refunded on move entry
        self.down_on_selected: bool = False   # True when left-mouse-down hit a selected mino
        self.paused = False
        self.ticks_per_frame: int = 1

        # FPS / TPS tracking
        self._fps_accum: float = 0.0
        self._fps_frames: int = 0
        self._tps_accum_ticks: int = 0
        self.fps: float = 0.0
        self.tps: float = 0.0

        # Placement mode state
        self._place_recipe_id: int | None = None
        self._place_entity: Entity | None = None

        # Drag-to-place state
        self._place_dragging: bool = False
        self._place_drag_axis: str | None = None       # "h" or "v"
        self._place_drag_origin: tuple[int, int] | None = None
        self._place_drag_step: int = 0                  # signed step size in cells
        self._place_drag_count: int = 0                 # pieces placed so far in drag
        self._place_drag_bbox: tuple[int, int] | None = None  # (width, height) in cells
        self._place_drag_mouse_start: tuple[float, float] | None = None  # screen px at drag start

        # Port grid dirty flag — set True when port grid needs recomputation
        self._port_grid_dirty: bool = True

        # Ore placement debug state
        self._ore_place_type = None  # CargoType | None — active ore brush

        # Player state: recipes + inventory
        self.player_state = PlayerState()
        for recipe in create_starting_recipes():
            self.player_state.add_recipe(recipe, starting_count=5)

        # ── Board mode: "game" or "research" ─────────────────────
        self.board_mode: str = "game"

        # Game board stack (aliases to the main board instances)
        self._game_board = mino_board
        self._game_entity_board = self.entity_board
        self._game_selection = self.selection

        # Research board stack (separate, smaller)
        self._research_mino_board = MinoBoard(RESEARCH_BOARD_SIZE, RESEARCH_BOARD_SIZE)
        self._research_entity_board = EntityBoard(self._research_mino_board)
        self._research_selection = SelectionBoard(RESEARCH_BOARD_SIZE, RESEARCH_BOARD_SIZE)

        # Active challenge (None when no challenge is loaded)
        self._active_challenge: Challenge | None = None

        # Research placement: which species is being placed
        self._research_place_species: Species | None = None

        # Research workflow state (Step 12)
        self._research_parent_recipe = None  # Recipe being upgraded

        # I/O picking mode state (Step 12)
        self._io_pick_footprint: set[tuple[int, int]] | None = None
        self._io_pick_adjacent: set[tuple[int, int]] | None = None
        self._io_pick_outputs: list[tuple[int, int]] = []
        self._io_pick_needed_outputs: int = 0  # 1 for belt/bridge/drill/pylon, 2 for splitter

        # Camera state saved per board mode
        self._game_camera_state: tuple[float, float, float] = (0.5, 0.5, 1.0)
        self._research_camera_state: tuple[float, float, float] = (0.5, 0.5, 2.0)

        # Info overlay state
        self._show_overlay_circles: bool = True
        self._show_overlay_text: bool = True
        self._text_growth: bool = True
        self._show_cargo: bool = True
        self._current_overlay_labels: list = []
        self.text_overlay = TextOverlay()
        self.research_circle_radius: float = 0.375   # ~3/4 cell diameter / 2
        self.game_circle_radius: float = 0.75        # 1.5 cell diameter / 2

        # Renderer
        w, h = glfw.get_framebuffer_size(window)
        viewport_size = (max(w, 1), max(h, 1))
        self.renderer = GridRenderer(ctx, self.board, self.selection, viewport_size)

        # Viewport window (owns hovered/focused state, routes mouse/scroll)
        self.viewport = ViewportWindow(self.renderer, self)

        # Inventory and recipe windows
        self.inventory_window = InventoryWindow(self.player_state, self)
        self.recipe_window = RecipeWindow(self.player_state, self)

        # Toolbar and recipe-selection windows
        self.toolbar_window = ToolbarWindow(self.player_state, self)
        self.recipe_selection = RecipeSelectionWindow(self.player_state, self)

        # UI (pure imgui plumbing — delegates viewport panel to ViewportWindow)
        self.ui = UIBase(window)
        self.ui.bind(self.board, orchestrator=self, viewport=self.viewport,
                     inventory_window=self.inventory_window,
                     recipe_window=self.recipe_window,
                     toolbar_window=self.toolbar_window,
                     recipe_selection=self.recipe_selection)


    def _canvas_size(self) -> tuple[float, float]:
        return (float(self.board.width), float(self.board.height))

    def _screen_to_grid(self, screen_pos: tuple[float, float]) -> tuple[int, int]:
        return self.renderer.camera.screen_to_grid(
            screen_pos[0], screen_pos[1], self._canvas_size()
        )

    # ── Entity-selection helpers ──────────────────────────────────

    def _entity_for_selected_mino(self, mino_id: int) -> Entity | None:
        """Find the selected entity that owns this mino."""
        for entity in self._selected_entities.values():
            for mino in entity.minos:
                if mino._id == mino_id:
                    return entity
        return None

    def _select_entity(self, entity_id: int) -> bool:
        """Mark entity as selected: add its minos to the selection overlay.

        Entity remains on entity_board (participating in ticks and adjacency).
        Minos are added to selection board for the visual overlay.
        Only when move mode is entered are entities removed from entity_board.

        Returns True if successful, False if already selected or invalid.
        White-line minos (species=None) are immovable and cannot be selected.
        """
        entity = self.entity_board._entities.get(entity_id)
        if entity is None:
            return False
        # White-line minos are immovable
        if all(m.species is None for m in entity.minos):
            return False
        if entity_id in self._selected_entities:
            return False  # Already selected
        if any(self._mino_overlaps_selection(m) for m in entity.minos):
            return False
        # Add minos to selection board for visual overlay
        for mino in entity.minos:
            self.selection.add(mino)
        self._selected_entities[entity_id] = entity
        return True

    def _deselect_entity(self, entity: Entity) -> bool:
        """Remove entity from selection.

        Removes minos from selection board. If entity is not on entity_board
        (e.g. after a conflicted move), tries to place it back.

        Returns True if entity is deselected, False if conflict prevents it.
        """
        for mino in entity.minos:
            self.selection.remove(mino)
        # If entity is not on entity_board (removed during move mode), try to place back
        if entity.id not in self.entity_board._entities:
            if not self.entity_board.add(entity):
                # Conflict: put minos back on selection, remain selected
                for mino in entity.minos:
                    self.selection.add(mino)
                return False
            self._port_grid_dirty = True
        del self._selected_entities[entity.id]
        return True

    # ── Event handlers (called from viewport / UI callbacks) ──────

    def on_mouse_button(self, button: int, action: int, mods: int):
        vp_mouse = self.viewport.viewport_mouse

        if self.mode == "select":
            if button == glfw.MOUSE_BUTTON_LEFT:
                if action == glfw.PRESS:
                    self._select_left_down(vp_mouse)
                elif action == glfw.RELEASE:
                    self._select_left_up(vp_mouse)

            elif button == glfw.MOUSE_BUTTON_RIGHT:
                if action == glfw.PRESS:
                    self._select_right_down(vp_mouse)

        elif self.mode == "move":
            if button == glfw.MOUSE_BUTTON_LEFT:
                if action == glfw.PRESS and not self.drag_move:
                    # Left-click in persistent move mode: stamp clones onto board
                    self._clone_selection_to_board()
                elif action == glfw.RELEASE and self.drag_move:
                    # End drag-initiated move: minos stay selected
                    self._exit_move_mode()
            elif button == glfw.MOUSE_BUTTON_RIGHT:
                if action == glfw.PRESS:
                    self._move_right_down()

        elif self.mode == "place":
            if button == glfw.MOUSE_BUTTON_LEFT:
                if action == glfw.PRESS:
                    self._place_drag_begin()
                elif action == glfw.RELEASE:
                    self._place_drag_end()
            elif button == glfw.MOUSE_BUTTON_RIGHT and action == glfw.PRESS:
                self._place_cancel()

        elif self.mode == "io_pick":
            if button == glfw.MOUSE_BUTTON_LEFT and action == glfw.PRESS:
                self._io_pick_click(vp_mouse)
            elif button == glfw.MOUSE_BUTTON_RIGHT and action == glfw.PRESS:
                self._exit_io_pick_mode()

    def on_key(self, key: int, action: int, mods: int):
        if action != glfw.PRESS:
            return

        # Ctrl+S: save game
        if key == glfw.KEY_S and (mods & glfw.MOD_CONTROL):
            self.save()
            return
        # Ctrl+L: load quicksave
        if key == glfw.KEY_L and (mods & glfw.MOD_CONTROL):
            self.load()
            return

        # E key: toggle recipe-selection window (game mode only)
        if key == glfw.KEY_E:
            if self.board_mode != "research":
                self.recipe_selection.toggle()
            return

        # Number keys 1-9, 0 for toolbar slots (game) or palette (research)
        _HOTKEY_MAP = {
            glfw.KEY_1: 0, glfw.KEY_2: 1, glfw.KEY_3: 2,
            glfw.KEY_4: 3, glfw.KEY_5: 4, glfw.KEY_6: 5,
            glfw.KEY_7: 6, glfw.KEY_8: 7, glfw.KEY_9: 8,
            glfw.KEY_0: 9,
        }
        if key in _HOTKEY_MAP:
            slot = _HOTKEY_MAP[key]
            if self.board_mode == "research" and self._active_challenge is not None:
                palette = sorted(self._active_challenge.palette_species)
                if slot < len(palette):
                    species = SPECIES_BY_ID.get(palette[slot])
                    if species is not None:
                        self.enter_research_place_mode(species)
            else:
                self.toolbar_window.activate_slot(slot)
            return

        # Escape cancels placement or io_pick mode
        if key == glfw.KEY_ESCAPE and self.mode == "place":
            self._place_cancel()
            return
        if key == glfw.KEY_ESCAPE and self.mode == "io_pick":
            self._exit_io_pick_mode()
            return

        # Rotation: works whenever selection is non-empty, in any mode
        if key == glfw.KEY_R and len(self.selection) > 0:
            if self._place_dragging:
                self._place_drag_end()
            direction = 1 if (mods & glfw.MOD_SHIFT) else -1
            # In move/place mode use the tracking anchor; otherwise use cursor position
            if self.anchor_cell is not None:
                ax, ay = self.anchor_cell
            else:
                vp_mouse = self.viewport.viewport_mouse
                ax, ay = self._screen_to_grid(vp_mouse)
            # If in select mode, temporarily enter/exit move mode so that
            # entities are removed from entity_board before rotation and
            # re-added (if non-conflicting) afterward.
            if self.mode == "select":
                self._enter_move_mode((ax, ay))
                self.selection.rotate(ax, ay, direction)
                self._exit_move_mode()
            else:
                self.selection.rotate(ax, ay, direction)
            self._port_grid_dirty = True
            return

        # Delete selection: works whenever selection is non-empty (not in place mode)
        if key == glfw.KEY_X and len(self.selection) > 0 and self.mode != "place":
            self._delete_selection()
            return

        # Q key: pipette / clone / stamp
        if key == glfw.KEY_Q and self.mode in ("select", "place"):
            self._handle_pipette()
            return
        if key == glfw.KEY_Q and self.mode == "move":
            self._clone_selection_to_board()

    def on_scroll(self, yoffset: float):
        """Zoom centered on cursor."""
        zoom_factor = 1.1 ** yoffset
        vp_mouse = self.viewport.viewport_mouse
        self.renderer.camera.zoom_at_cursor(
            vp_mouse[0], vp_mouse[1], self._canvas_size(), zoom_factor
        )

    # ── Select mode handlers ──────────────────────────────────────

    def _select_left_down(self, vp_mouse: tuple[float, float]):
        self.mouse_down_pos = vp_mouse
        self.drag_rect = None

        # Check if click landed on a selected mino (for drag-to-move)
        cell = self._screen_to_grid(vp_mouse)
        cx, cy = cell
        if (0 <= cx < self.board.width and 0 <= cy < self.board.height
                and int(self.selection._grid[cx, cy]) != 0):
            self.down_on_selected = True
        else:
            self.down_on_selected = False

    def _select_left_up(self, vp_mouse: tuple[float, float]):
        if self.mouse_down_pos is None:
            return

        dx = abs(vp_mouse[0] - self.mouse_down_pos[0])
        dy = abs(vp_mouse[1] - self.mouse_down_pos[1])
        is_drag = dx > CLICK_DRAG_THRESHOLD_PX or dy > CLICK_DRAG_THRESHOLD_PX

        if is_drag:
            self._handle_drag_release()
        else:
            self._handle_click(vp_mouse)

        self.mouse_down_pos = None
        self.drag_rect = None
        self.down_on_selected = False

    def _handle_click(self, vp_mouse: tuple[float, float]):
        cell = self._screen_to_grid(vp_mouse)
        cx, cy = cell

        # Out of bounds: try to deselect all
        if not (0 <= cx < self.board.width and 0 <= cy < self.board.height):
            self._deselect_all()
            return

        sel_id = int(self.selection._grid[cx, cy])
        board_id = int(self.board._grid[cx, cy])

        if sel_id != 0:
            # Clicked a selected mino: find its entity, try to deselect
            entity = self._entity_for_selected_mino(sel_id)
            if entity is not None:
                self._deselect_entity(entity)
        elif board_id != 0:
            # Clicked a board mino: find its entity, try to select
            entity_id = self.entity_board.entity_for_mino(board_id)
            if entity_id is not None:
                self._select_entity(entity_id)
        else:
            # Empty space: place ore if in ore-placement mode, else deselect
            if self._ore_place_type is not None:
                self.board.set_ore(cx, cy, self._ore_place_type)
            else:
                self._deselect_all()

    def _handle_drag_release(self):
        # Try to place all currently-selected entities back
        self._deselect_all()
        # Select entities covered by the drag rectangle
        if self.drag_rect is not None:
            bx0, by0, bx1, by1 = self.drag_rect
            # Collect unique mino IDs inside the rectangle
            region = self.board._grid[bx0:bx1, by0:by1]
            mino_ids = set(region[region != 0].flat)
            # Map to entity IDs, deduplicate
            entity_ids = set()
            for mid in mino_ids:
                mid = int(mid)
                eid = self.entity_board.entity_for_mino(mid)
                if eid is not None:
                    entity_ids.add(eid)
            for eid in entity_ids:
                self._select_entity(eid)

    def _deselect_all(self):
        """Deselect all entities, removing them from the selection overlay.

        If an entity is not on the entity_board (e.g. after a conflicted move),
        tries to place it back. Entities that can't be placed remain selected.
        """
        for entity in list(self._selected_entities.values()):
            self._deselect_entity(entity)

    def _mino_overlaps_selection(self, mino) -> bool:
        """Check if any of mino's world cells overlap with the selection grid."""
        cells = mino.world_cells()
        for x, y in cells:
            if 0 <= x < self.board.width and 0 <= y < self.board.height:
                if self.selection._grid[x, y] != 0:
                    return True
        return False

    def _select_right_down(self, vp_mouse: tuple[float, float]):
        if len(self.selection) == 0:
            # Check if right-clicking an assembler on the board
            cx, cy = self._screen_to_grid(vp_mouse)
            if 0 <= cx < self.board.width and 0 <= cy < self.board.height:
                board_id = int(self.board._grid[cx, cy])
                if board_id != 0:
                    entity_id = self.entity_board.entity_for_mino(board_id)
                    if entity_id is not None:
                        entity = self.entity_board._entities.get(entity_id)
                        if entity and entity.entity_type == EntityType.ASSEMBLER:
                            self.open_recipe_selection(
                                "assembler", assembler_entity=entity)
                            return
            return
        anchor = self._screen_to_grid(vp_mouse)
        self._enter_move_mode(anchor, refund=True)

    # ── Move mode handlers ���───────────────────────────────────────

    def _enter_move_mode(self, anchor: tuple[int, int], refund: bool = False):
        """Enter move mode: remove selected entities from entity_board.

        Entities are already on the selection board for visual overlay.
        Now we remove them from entity_board so they can be freely moved
        without spatial conflicts during the move.

        If refund is True (right-click move), immediately return recipe-based
        entities to inventory so they can be stamped back via clone.
        """
        for entity in self._selected_entities.values():
            if entity.id in self.entity_board._entities:
                self.entity_board.remove(entity.id)
            if refund and self.board_mode == "game" and entity.recipe_id is not None:
                self.player_state.add_to_inventory(entity.recipe_id)
        self._move_refunded = refund
        self.anchor_cell = anchor
        self.last_mouse_cell = anchor
        self.mode = "move"
        self._port_grid_dirty = True

    def _move_right_down(self):
        """Delete selection (return to inventory) and exit move mode."""
        self._delete_selection()

    def _delete_selection(self):
        """Delete all selected entities, returning recipe-based ones to inventory."""
        # In right-click move mode, inventory was already refunded on entry
        already_refunded = (self.mode == "move" and self._move_refunded)
        for entity in self._selected_entities.values():
            # Remove from entity_board if still on it (selected but not moved)
            if entity.id in self.entity_board._entities:
                self.entity_board.remove(entity.id)
            if (not already_refunded
                    and self.board_mode == "game" and entity.recipe_id is not None):
                self.player_state.add_to_inventory(entity.recipe_id)
            for mino in entity.minos:
                mino.release()
            entity.release()
        self._selected_entities.clear()
        self.selection.clear()
        self._port_grid_dirty = True
        if self.mode == "move":
            self._exit_move_mode()

    def _exit_move_mode(self):
        """Exit move mode: try to place moved entities back on entity_board.

        Entities that can be placed back are put on both boards (entity_board
        for ticking + selection board for overlay). Conflicted entities stay
        only on selection board.
        """
        for entity in list(self._selected_entities.values()):
            # Remove from selection to test placement
            for mino in entity.minos:
                self.selection.remove(mino)
            if self.entity_board.add(entity):
                # If inventory was refunded on entry, consume it back now
                if (self._move_refunded and self.board_mode == "game"
                        and entity.recipe_id is not None):
                    self.player_state.consume(entity.recipe_id)
                # Success: re-add to selection for visual overlay
                for mino in entity.minos:
                    self.selection.add(mino)
            else:
                # Conflict: stays on selection only (not on entity_board)
                for mino in entity.minos:
                    self.selection.add(mino)
        self.mode = "select"
        self._port_grid_dirty = True
        self.anchor_cell = None
        self.last_mouse_cell = None
        self.drag_move = False
        self._move_refunded = False

    # ── Pipette / clone (Q key) ──────────────────────────────────

    def _handle_pipette(self):
        """Q key handler: clone selection, pipette board entity, or clear."""
        vp_mouse = self.viewport.viewport_mouse
        cell = self._screen_to_grid(vp_mouse)
        cx, cy = cell

        # Determine what the cursor is over
        sel_id = 0
        board_id = 0
        if 0 <= cx < self.board.width and 0 <= cy < self.board.height:
            sel_id = int(self.selection._grid[cx, cy])
            board_id = int(self.board._grid[cx, cy])

        if sel_id != 0 and self._selected_entities:
            # Case A: cursor over a selected entity while entities are selected
            self._pipette_clone_selection()
        elif board_id != 0:
            # Case B: cursor over an unselected board entity
            entity_id = self.entity_board.entity_for_mino(board_id)
            if entity_id is not None:
                entity = self.entity_board._entities.get(entity_id)
                if entity is not None:
                    self._pipette_from_board(entity)
        else:
            # Case C: empty space or out of bounds
            self._pipette_empty()

    def _pipette_clone_selection(self):
        """Clone the selection: deselect originals onto board, fill selection with clones."""
        entities_to_clone = list(self._selected_entities.values())

        for entity in entities_to_clone:
            recipe_id = entity.recipe_id

            if recipe_id is not None:
                # Recipe-based entity
                if self.board_mode == "game":
                    if not self.player_state.can_place(recipe_id):
                        continue

                # Consume from inventory (game mode only)
                if self.board_mode == "game":
                    self.player_state.consume(recipe_id)

                # Try to deselect the original entity onto the board
                if not self._deselect_entity(entity):
                    # Conflict: refund inventory and skip
                    if self.board_mode == "game":
                        self.player_state.add_to_inventory(recipe_id)
                    continue

                # Create a clone from the recipe, then copy world transforms
                recipe = self.player_state.recipes[recipe_id]
                clone = self._create_entity_from_recipe(recipe)
                for orig_mino, clone_mino in zip(entity.minos, clone.minos):
                    clone_mino.transform.x = orig_mino.transform.x
                    clone_mino.transform.y = orig_mino.transform.y
                    clone_mino.transform.orientation = orig_mino.transform.orientation

                # Copy assembler recipe assignment from original
                if (entity.entity_type == EntityType.ASSEMBLER
                        and entity.state is not None
                        and entity.state.target_recipe_id is not None):
                    self.assign_assembler_recipe(clone, entity.state.target_recipe_id)
            else:
                # Non-recipe entity (e.g. research mode single minos)
                # Try to deselect the original entity onto the board
                if not self._deselect_entity(entity):
                    continue

                # Clone by copying mino species + transforms directly
                cloned_minos = []
                for mino in entity.minos:
                    clone_mino = Mino(mino.species, Transform(
                        mino.transform.x, mino.transform.y,
                        mino.transform.orientation))
                    cloned_minos.append(clone_mino)
                clone = Entity(cloned_minos)

            # Add clone to selection
            for mino in clone.minos:
                self.selection.add(mino)
            self._selected_entities[clone.id] = clone

    def _clone_selection_to_board(self):
        """Clone the current selection onto the board without modifying selection.

        For each selected entity, creates a copy at the same position and tries
        to place it on the entity board. Consumes inventory in game mode.
        Entities that fail to place (collision) are discarded.

        This is the core clone operation used by both Q-in-move-mode and
        left-click-in-move-mode. The selection itself is untouched so the
        player can continue moving and cloning.
        """
        for entity in list(self._selected_entities.values()):
            recipe_id = entity.recipe_id

            if recipe_id is not None:
                # Recipe-based entity
                if self.board_mode == "game":
                    if not self.player_state.can_place(recipe_id):
                        continue

                recipe = self.player_state.recipes[recipe_id]
                clone = self._create_entity_from_recipe(recipe)
                for orig_mino, clone_mino in zip(entity.minos, clone.minos):
                    clone_mino.transform.x = orig_mino.transform.x
                    clone_mino.transform.y = orig_mino.transform.y
                    clone_mino.transform.orientation = orig_mino.transform.orientation

                # Copy assembler recipe assignment from original
                if (entity.entity_type == EntityType.ASSEMBLER
                        and entity.state is not None
                        and entity.state.target_recipe_id is not None):
                    self.assign_assembler_recipe(clone, entity.state.target_recipe_id)
            else:
                # Non-recipe entity (e.g. research mode single minos)
                cloned_minos = []
                for mino in entity.minos:
                    clone_mino = Mino(mino.species, Transform(
                        mino.transform.x, mino.transform.y,
                        mino.transform.orientation))
                    cloned_minos.append(clone_mino)
                clone = Entity(cloned_minos)

            # Try to place on entity board
            if self.entity_board.add(clone):
                if self.board_mode == "game" and recipe_id is not None:
                    self.player_state.consume(recipe_id)
                self._port_grid_dirty = True
            else:
                # Collision: discard the clone
                for mino in clone.minos:
                    mino.release()
                clone.release()

    def _pipette_from_board(self, entity: Entity):
        """Pipette: pick up the recipe of a board entity and enter place mode."""
        recipe_id = entity.recipe_id
        if recipe_id is None:
            # Research board entities have no recipe; pipette by species instead
            if self.board_mode == "research" and entity.minos:
                species = entity.minos[0].species
                if species is not None:  # skip white-line minos
                    if self.mode == "place":
                        self._place_cancel()
                    if self._selected_entities:
                        self._deselect_all()
                        if self._selected_entities:
                            self._delete_selection()
                    self.enter_research_place_mode(species)
            return

        # Clean up current state
        if self.mode == "place":
            self._place_cancel()
        if self._selected_entities:
            self._deselect_all()
            if self._selected_entities:
                self._delete_selection()

        self.enter_place_mode(recipe_id)

    def _pipette_empty(self):
        """Pipette on empty space: cancel placement, deselect/delete remaining."""
        if self.mode == "place":
            self._place_cancel()
        if self._selected_entities:
            self._deselect_all()
            if self._selected_entities:
                self._delete_selection()

    # ── Placement mode ─────────────────────────────────────────────

    def _entity_bbox(self, entity: Entity) -> tuple[int, int]:
        """Return (width, height) of the entity's bounding box in grid cells."""
        import numpy as np
        all_cells = np.vstack([m.world_cells() for m in entity.minos])
        min_x, min_y = all_cells.min(axis=0)
        max_x, max_y = all_cells.max(axis=0)
        return (int(max_x - min_x + 1), int(max_y - min_y + 1))

    def _create_entity_from_recipe(self, recipe, cx: int = 0, cy: int = 0) -> Entity:
        """Create a new Entity from a recipe at world position (cx, cy).

        Minos are placed at recipe-local offsets relative to (cx, cy).
        """
        minos = []
        for mt in recipe.minos:
            m = Mino(mt.species, Transform(
                mt.local_transform.x + cx,
                mt.local_transform.y + cy,
                mt.local_transform.orientation,
            ))
            minos.append(m)

        if recipe.entity_type == EntityType.ASSEMBLER:
            state = AssemblerState()
        elif recipe.entity_type == EntityType.LAB:
            state = LabState()
        else:
            state = None
        return Entity(minos, recipe_id=recipe.id,
                      entity_type=recipe.entity_type,
                      speed=recipe.speed,
                      productivity=recipe.productivity,
                      extras=recipe.extras,
                      state=state,
                      tier=recipe.tier)

    def enter_place_mode(self, recipe_id: int):
        """Enter placement mode for the given recipe. Called by InventoryWindow."""
        if self.board_mode != "research" and not self.player_state.can_place(recipe_id):
            return

        # Clean up any existing state
        if self.mode == "place":
            self._place_cancel()
        if self._selected_entities:
            self._deselect_all()
        if self.mode == "move":
            self._exit_move_mode()

        recipe = self.player_state.recipes[recipe_id]

        # Build ghost at cursor position
        vp_mouse = self.viewport.viewport_mouse
        cx, cy = self._screen_to_grid(vp_mouse)
        ghost = self._create_entity_from_recipe(recipe, cx, cy)

        # Place ghost minos on selection board for rendering
        for mino in ghost.minos:
            self.selection.add(mino)

        self._place_recipe_id = recipe_id
        self._place_entity = ghost
        self.last_mouse_cell = (cx, cy)
        self.mode = "place"
        self._port_grid_dirty = True

    def _place_confirm(self):
        """Try to place the ghost entity on the board. On success, spawn a new
        ghost for continuous placement (until inventory runs out or cancelled)."""
        ghost = self._place_entity

        # Remove from selection board
        for mino in ghost.minos:
            self.selection.remove(mino)

        # Try to add to entity board
        if not self.entity_board.add(ghost):
            # Collision: put minos back on selection, stay in place mode
            for mino in ghost.minos:
                self.selection.add(mino)
            return

        # Successfully placed — consume inventory in game mode
        self._port_grid_dirty = True
        if self.board_mode == "game" and self._place_recipe_id is not None:
            self.player_state.consume(self._place_recipe_id)

        # Continuous placement: try to spawn a new ghost
        recipe_id = self._place_recipe_id
        research_species = self._research_place_species

        if research_species is not None:
            # Research mode single-mino: always continue
            self._spawn_next_ghost_research(research_species, template=ghost)
        elif recipe_id is not None:
            if self.board_mode == "research" or self.player_state.can_place(recipe_id):
                self._spawn_next_ghost_recipe(recipe_id, template=ghost)
            else:
                # Out of stock — exit place mode
                self._place_entity = None
                self._place_recipe_id = None
                self._research_place_species = None
                self.last_mouse_cell = None
                self.mode = "select"
        else:
            # No recipe, no species — exit cleanly
            self._place_entity = None
            self._place_recipe_id = None
            self._research_place_species = None
            self.last_mouse_cell = None
            self.mode = "select"

    def _place_cancel(self):
        """Cancel placement, release ghost resources."""
        ghost = self._place_entity
        for mino in ghost.minos:
            self.selection.remove(mino)
            mino.release()
        ghost.release()
        self._place_entity = None
        self._place_recipe_id = None
        self._research_place_species = None
        self.last_mouse_cell = None
        self.mode = "select"
        self._place_drag_end()
        self._port_grid_dirty = True

    def _place_drag_begin(self):
        """Place the first piece and start tracking a drag-to-place operation."""
        ghost_before = self._place_entity
        # Record where the ghost actually is before placing — this is the
        # true anchor for the drag line, not the current mouse position
        # (which may have drifted since the last _update_place frame).
        placed_ref = ghost_before.minos[0].transform
        placed_origin = (placed_ref.x, placed_ref.y)

        self._place_confirm()

        # If confirm failed (collision), the entity reference is unchanged
        if self._place_entity is ghost_before:
            return
        # If inventory was exhausted, we've already exited place mode
        if self.mode != "place":
            return

        # Successfully placed — start drag tracking
        self._place_drag_bbox = self._entity_bbox(ghost_before)
        self._place_drag_origin = placed_origin
        self._place_drag_mouse_start = self.viewport.viewport_mouse
        self._place_dragging = True
        self._place_drag_axis = None
        self._place_drag_step = 0
        self._place_drag_count = 1

    def _place_drag_end(self):
        """Clear all drag-to-place tracking state."""
        self._place_dragging = False
        self._place_drag_axis = None
        self._place_drag_origin = None
        self._place_drag_step = 0
        self._place_drag_count = 0
        self._place_drag_bbox = None
        self._place_drag_mouse_start = None

    def _spawn_next_ghost_recipe(self, recipe_id: int, template: Entity | None = None):
        """Create a new ghost entity for continuous recipe-based placement.

        If template is provided, copy its mino transforms (preserving rotation).
        Otherwise create from recipe defaults at cursor position.
        """
        recipe = self.player_state.recipes[recipe_id]
        vp_mouse = self.viewport.viewport_mouse
        cx, cy = self._screen_to_grid(vp_mouse)
        ghost = self._create_entity_from_recipe(recipe, cx, cy)
        if template is not None and len(template.minos) == len(ghost.minos):
            # Copy transforms from template, rebased to cursor position
            ref = template.minos[0].transform
            for tmpl_mino, new_mino in zip(template.minos, ghost.minos):
                new_mino.transform.x = cx + (tmpl_mino.transform.x - ref.x)
                new_mino.transform.y = cy + (tmpl_mino.transform.y - ref.y)
                new_mino.transform.orientation = tmpl_mino.transform.orientation
        for mino in ghost.minos:
            self.selection.add(mino)
        self._place_entity = ghost
        self.last_mouse_cell = (cx, cy)

    def _spawn_next_ghost_research(self, species, template: Entity | None = None):
        """Create a new ghost single-mino for continuous research placement.

        If template is provided, copy its orientation.
        """
        vp_mouse = self.viewport.viewport_mouse
        cx, cy = self._screen_to_grid(vp_mouse)
        orientation = 0
        if template is not None and template.minos:
            orientation = template.minos[0].transform.orientation
        mino = Mino(species, Transform(cx, cy, orientation))
        ghost = Entity([mino])
        self.selection.add(mino)
        self._place_entity = ghost
        self.last_mouse_cell = (cx, cy)

    def _update_place(self):
        """Move ghost entity to follow cursor each frame."""
        if self.last_mouse_cell is None:
            return

        vp_mouse = self.viewport.viewport_mouse
        current_cell = self._screen_to_grid(vp_mouse)

        if self._place_dragging and self._place_drag_origin is not None:
            self._update_place_drag(current_cell)
        else:
            dx = current_cell[0] - self.last_mouse_cell[0]
            dy = current_cell[1] - self.last_mouse_cell[1]
            if dx != 0 or dy != 0:
                self.selection.translate(dx, dy)
                self.last_mouse_cell = current_cell
                self._port_grid_dirty = True

    def _update_place_drag(self, current_cell: tuple[int, int]):
        """Per-frame update during a drag-to-place operation."""
        ox, oy = self._place_drag_origin
        mx, my = current_cell
        bbox_w, bbox_h = self._place_drag_bbox

        if self._place_drag_axis is None:
            # Require minimum pixel distance before considering axis lock
            if self._place_drag_mouse_start is not None:
                vp = self.viewport.viewport_mouse
                sx, sy = self._place_drag_mouse_start
                px_dist_sq = (vp[0] - sx) ** 2 + (vp[1] - sy) ** 2
                if px_dist_sq < PLACE_DRAG_THRESHOLD_PX ** 2:
                    # Below pixel threshold — ghost follows cursor freely
                    dx = mx - self.last_mouse_cell[0]
                    dy = my - self.last_mouse_cell[1]
                    if dx != 0 or dy != 0:
                        self.selection.translate(dx, dy)
                        self.last_mouse_cell = current_cell
                        self._port_grid_dirty = True
                    return

            # Axis not yet locked — check if grid displacement is large enough
            disp_x = mx - ox
            disp_y = my - oy

            if abs(disp_x) >= bbox_w and abs(disp_x) >= abs(disp_y):
                self._place_drag_axis = "h"
                self._place_drag_step = bbox_w if disp_x > 0 else -bbox_w
            elif abs(disp_y) >= bbox_h:
                self._place_drag_axis = "v"
                self._place_drag_step = bbox_h if disp_y > 0 else -bbox_h
            else:
                # Not enough displacement — ghost follows cursor freely
                dx = mx - self.last_mouse_cell[0]
                dy = my - self.last_mouse_cell[1]
                if dx != 0 or dy != 0:
                    self.selection.translate(dx, dy)
                    self.last_mouse_cell = current_cell
                    self._port_grid_dirty = True
                return

        # Axis is locked — compute how many placements should exist
        step = self._place_drag_step
        if self._place_drag_axis == "h":
            displacement = mx - ox
        else:
            displacement = my - oy

        # Only count forward along the locked direction (same sign as step)
        if step > 0:
            effective = max(displacement, 0)
        else:
            effective = max(-displacement, 0)
        target_count = effective // abs(step) + 1

        # Move ghost to its expected position on the drag line
        if self._place_drag_axis == "h":
            target_x = ox + self._place_drag_count * step
            target_y = oy
        else:
            target_x = ox
            target_y = oy + self._place_drag_count * step

        dx = target_x - self.last_mouse_cell[0]
        dy = target_y - self.last_mouse_cell[1]
        if dx != 0 or dy != 0:
            self.selection.translate(dx, dy)
            self.last_mouse_cell = (target_x, target_y)
            self._port_grid_dirty = True

        # Place pieces until we've caught up to target_count
        while self._place_drag_count < target_count:
            # Check inventory before placing
            if (self.board_mode == "game"
                    and self._place_recipe_id is not None
                    and not self.player_state.can_place(self._place_recipe_id)):
                self._place_dragging = False
                return

            ghost_before = self._place_entity
            self._place_confirm()

            if self._place_entity is ghost_before:
                # Collision — stop dragging
                self._place_dragging = False
                return

            if self.mode != "place":
                # Inventory exhausted during confirm
                self._place_dragging = False
                return

            self._place_drag_count += 1

            # Move the new ghost to its next expected position
            if self._place_drag_axis == "h":
                next_x = ox + self._place_drag_count * step
                next_y = oy
            else:
                next_x = ox
                next_y = oy + self._place_drag_count * step

            gx = next_x - self.last_mouse_cell[0]
            gy = next_y - self.last_mouse_cell[1]
            if gx != 0 or gy != 0:
                self.selection.translate(gx, gy)
                self.last_mouse_cell = (next_x, next_y)
                self._port_grid_dirty = True

    # ── Port visualization ──────────────────────────────────────

    def _recompute_port_grid(self):
        """Recompute the port grid for all entities on the active board.

        Writes output port cells into board._port_grid for all placed,
        selected, and ghost/placement entities.
        """
        grid = self.board._port_grid
        grid[:] = 0

        # All placed entities on the entity board
        for entity in self.entity_board._entities.values():
            self._mark_entity_ports(entity, grid)

        # Selected entities that may be off the entity board (move mode)
        for entity in self._selected_entities.values():
            if entity.id not in self.entity_board._entities:
                self._mark_entity_ports(entity, grid)

        # Ghost entity during placement mode
        if self._place_entity is not None:
            self._mark_entity_ports(self._place_entity, grid)

        # I/O pick mode: show picked output ports
        if self.mode == "io_pick" and self._io_pick_footprint:
            for x, y in self._io_pick_outputs:
                if 0 <= x < grid.shape[0] and 0 <= y < grid.shape[1]:
                    grid[x, y] = _adjacency_mask(x, y, self._io_pick_footprint)

        self.board._port_dirty = True

    def _mark_entity_ports(self, entity, grid):
        """Write output port positions for one entity into the port grid."""
        extras = entity.extras
        if extras is None:
            return

        # Collect all world cells occupied by this entity
        footprint = set()
        for m in entity.minos:
            for cell in m.world_cells():
                footprint.add((int(cell[0]), int(cell[1])))

        mino = entity.minos[0]
        wx, wy = mino.transform.x, mino.transform.y
        orientation = mino.transform.orientation

        offsets = []
        if isinstance(extras, BeltExtras):
            offsets.append(extras.output_offset)
        elif isinstance(extras, SplitterExtras):
            offsets.extend(extras.output_offsets)
        elif isinstance(extras, BridgeExtras):
            offsets.append(extras.output_offset)
        elif isinstance(extras, SingleOutputExtras):
            offsets.append(extras.output_offset)

        for offset in offsets:
            ox, oy = _world_offset(offset, orientation, wx, wy)
            if 0 <= ox < grid.shape[0] and 0 <= oy < grid.shape[1]:
                grid[ox, oy] = _adjacency_mask(ox, oy, footprint)

    # ── Pylon power overlay ─────────────────────────────────────

    def _recompute_pylon_grid(self):
        """Recompute pylon power grid overlay for all selected pylons.

        Writes powered cells into board._pylon_grid using footprint
        expansion (K orthogonal steps from pylon footprint).
        """
        grid = self.board._pylon_grid
        grid[:] = 0

        w, h = self.board.width, self.board.height

        for entity in self._selected_entities.values():
            if entity.entity_type != EntityType.PYLON:
                continue

            footprint = set()
            for mino in entity.minos:
                for x, y in mino.world_cells():
                    if 0 <= x < w and 0 <= y < h:
                        footprint.add((int(x), int(y)))

            if not footprint:
                continue

            k = int(entity.productivity * PYLON_BASE_RADIUS)
            expanded = expand_footprint(footprint, k, w, h)

            for x, y in expanded:
                grid[x, y] = 1

        self.board._pylon_dirty = True

    # ── Assembler recipe assignment ─────────────────────────────

    def assign_assembler_recipe(self, entity: Entity, target_recipe_id: int):
        """Assign a target recipe to an assembler entity.

        Works on any Entity reference (selected or on board).
        Creates/replaces the entity's AssemblerState with converted costs.
        Applies GLOBAL_COST_MODS based on the recipe's entity type.
        Rejects recipes that the assembler cannot legally craft.
        """
        if entity.entity_type != EntityType.ASSEMBLER:
            return
        recipe = self.player_state.recipes.get(target_recipe_id)
        if recipe is None:
            return
        from engine.machine_restrictions import is_recipe_legal
        if not is_recipe_legal(entity, recipe):
            return
        from engine.schedule import GLOBAL_COST_MODS
        ore_mult, electron_mult, time_mult = GLOBAL_COST_MODS[int(recipe.entity_type)]
        converted = cost_to_cargo_types(
            recipe.cost, entity.productivity,
            ore_mult=ore_mult, electron_mult=electron_mult,
        )
        import math as _math
        work_duration = _math.ceil(recipe.time_cost * time_mult)
        entity.state = AssemblerState(
            target_recipe_id=target_recipe_id,
            remaining_cost=dict(converted),
            cost_template=converted,
            work_remaining=0,
            work_duration=work_duration,
        )

    def open_recipe_selection(self, mode: str, **kwargs):
        """Open the recipe-selection window in a given mode."""
        self.recipe_selection.open(mode, **kwargs)

    # ── Board mode switching (game ↔ research) ─���────────────────

    def switch_to_research(self, challenge: Challenge | None = None):
        """Switch to the research board."""
        # Clean up interaction state on the current board
        if self._selected_entities:
            self._deselect_all()
        if self.mode == "place":
            self._place_cancel()
        if self.mode == "move":
            self._exit_move_mode()

        # Save game camera state
        cam = self.renderer.camera
        self._game_camera_state = (cam.center_x, cam.center_y, cam.zoom)

        self.board_mode = "research"
        self._active_challenge = challenge

        # Swap active board references to the research stack
        self.board = self._research_mino_board
        self.entity_board = self._research_entity_board
        self.selection = self._research_selection

        # Re-bind renderer to the research board
        self.renderer.rebind(self.board, self.selection)

        # Reset interaction state
        self.mode = "select"
        self._selected_entities.clear()
        self._ore_place_type = None
        self._port_grid_dirty = True

        # Restore research camera state
        cam.center_x, cam.center_y, cam.zoom = self._research_camera_state

    def switch_to_game(self):
        """Switch back to the game board."""
        if self._selected_entities:
            self._deselect_all()
        if self.mode == "place":
            self._place_cancel()
        if self.mode == "move":
            self._exit_move_mode()

        # Save research camera state
        cam = self.renderer.camera
        self._research_camera_state = (cam.center_x, cam.center_y, cam.zoom)

        self.board_mode = "game"

        # Restore game board references
        self.board = self._game_board
        self.entity_board = self._game_entity_board
        self.selection = self._game_selection

        # Re-bind renderer to the game board
        self.renderer.rebind(self.board, self.selection)

        # Reset interaction state
        self.mode = "select"
        self._selected_entities.clear()
        self._port_grid_dirty = True

        # Restore game camera state
        cam.center_x, cam.center_y, cam.zoom = self._game_camera_state

    def enter_research_place_mode(self, species: Species):
        """Enter placement mode for a single mino of the given species on the research board."""
        if self.board_mode != "research":
            return

        # Clean up any existing state
        if self.mode == "place":
            self._place_cancel()
        if self._selected_entities:
            self._deselect_all()
        if self.mode == "move":
            self._exit_move_mode()

        vp_mouse = self.viewport.viewport_mouse
        cx, cy = self._screen_to_grid(vp_mouse)

        # Create a single-mino entity (no recipe, no entity_type)
        mino = Mino(species, Transform(cx, cy, 0))
        ghost = Entity([mino])

        # Place ghost on selection board for rendering
        self.selection.add(mino)

        self._place_entity = ghost
        self._place_recipe_id = None
        self._research_place_species = species
        self.last_mouse_cell = (cx, cy)
        self.mode = "place"
        self._port_grid_dirty = True

    def clear_research_board(self):
        """Remove all entities and minos from the research board.

        If an active challenge has white-line cells, re-places them
        after clearing so the immovable markers remain.
        """
        # Deselect first if we're on the research board
        if self.board_mode == "research":
            if self._selected_entities:
                self._deselect_all()
            if self.mode == "place":
                self._place_cancel()
        # Remove all entities
        for entity_id in list(self._research_entity_board._entities.keys()):
            entity = self._research_entity_board.remove(entity_id)
            if entity:
                for mino in entity.minos:
                    mino.release()
                entity.release()
        # Re-place white-line minos if active challenge has them
        if (self._active_challenge is not None
                and self._active_challenge.white_line_cells):
            self._place_white_line_minos(self._active_challenge.white_line_cells)
        self._port_grid_dirty = True

    # ── Research workflow (Step 12) ─────────────────────────────

    def spend_research_point(self, recipe_id: int):
        """Spend one research point to generate a challenge for a recipe.

        Decrements the recipe's research points, generates a challenge,
        clears the research board, and switches to research mode.
        """
        rs = self.player_state.research.get(recipe_id)
        if rs is None or rs.points <= 0:
            return

        recipe = self.player_state.recipes.get(recipe_id)
        if recipe is None:
            return

        # Spend the point
        rs.points -= 1

        # Store parent recipe reference for minting later
        self._research_parent_recipe = recipe

        # Generate challenge
        challenge = generate_challenge(recipe, _random.Random())

        # Clear research board (without challenge yet, to avoid re-placing
        # old white-line minos), set challenge, then switch
        self._active_challenge = None
        self.clear_research_board()
        self.switch_to_research(challenge)

        # Place white-line minos if bridge challenge
        if challenge.white_line_cells:
            self._place_white_line_minos(challenge.white_line_cells)

    def _place_white_line_minos(self, cells: tuple[tuple[int, int], ...]):
        """Place immovable white-line minos on the research board.

        White-line minos have species=None and hue=1.0 (rendered as light gray).
        They are placed directly on the entity board and cannot be selected.
        """
        for x, y in cells:
            mino = Mino([(0, 0)], Transform(x, y, 0))
            mino.hue = 1.0  # White sentinel — shader renders as light gray
            entity = Entity([mino])
            self._research_entity_board.add(entity)

    def complete_challenge(self):
        """Validate the current challenge solution and begin minting.

        For belt/splitter: enters io_pick mode for I/O port selection.
        For bridge: auto-derives I/O from white-line position.
        For others: mints immediately with no extras.
        """
        if self._active_challenge is None or self._research_parent_recipe is None:
            return

        if not is_challenge_solved(self._active_challenge, self.board):
            return

        parent = self._research_parent_recipe

        if parent.entity_type in (EntityType.BELT, EntityType.SPLITTER,
                                   EntityType.BRIDGE, EntityType.DRILL,
                                   EntityType.PYLON):
            self._enter_io_pick_mode()
        else:
            # Assembler, Lab: no I/O extras needed
            self._finalize_mint(None)

    def _finalize_mint(self, extras):
        """Mint the recipe, add it to player state, and return to game mode."""
        recipe = mint_recipe(
            challenge=self._active_challenge,
            board=self.board,
            parent_recipe=self._research_parent_recipe,
            extras=extras,
        )

        # Add new recipe to player state with 1 starting copy
        self.player_state.add_recipe(recipe, starting_count=1)

        # Initialize research tracking for the new recipe
        self.player_state.ensure_research(recipe.id)

        # Clean up research state
        self._research_parent_recipe = None
        self._active_challenge = None

        # Clear research board and return to game
        self.clear_research_board()
        self.switch_to_game()

    def abandon_challenge(self):
        """Abandon the current challenge without refunding the research point."""
        self._research_parent_recipe = None
        self._active_challenge = None
        self.clear_research_board()
        self.switch_to_game()

    # ── I/O picking mode (Step 12) ──────────────────────────────

    def _enter_io_pick_mode(self):
        """Enter I/O picking mode after challenge validation.

        Only output ports are picked. Applies to belt, splitter, bridge,
        drill, and pylon entity types.
        """
        footprint = compute_footprint(self.board)
        adjacent = compute_adjacent_cells(
            footprint, self.board.width, self.board.height)

        self._io_pick_footprint = footprint
        self._io_pick_adjacent = adjacent
        self._io_pick_outputs = []

        parent = self._research_parent_recipe
        if parent.entity_type == EntityType.SPLITTER:
            self._io_pick_needed_outputs = 2
        else:  # BELT, BRIDGE, DRILL, PYLON
            self._io_pick_needed_outputs = 1

        self.mode = "io_pick"
        self._port_grid_dirty = True

    def _io_pick_click(self, vp_mouse):
        """Handle a click during I/O picking mode — picks output port(s)."""
        cell = self._screen_to_grid(vp_mouse)

        if self._io_pick_adjacent is None or cell not in self._io_pick_adjacent:
            return  # Clicked outside valid adjacent cells

        if cell in self._io_pick_outputs:
            return  # Already picked this cell
        self._io_pick_outputs.append(cell)
        self._port_grid_dirty = True

        # Check if all output ports are picked
        if len(self._io_pick_outputs) >= self._io_pick_needed_outputs:
            self._finish_io_pick()

    def _finish_io_pick(self):
        """All output ports picked — build extras and mint the recipe."""
        parent = self._research_parent_recipe

        if parent.entity_type == EntityType.BELT:
            extras = BeltExtras(
                output_offset=self._io_pick_outputs[0],
            )
        elif parent.entity_type == EntityType.SPLITTER:
            extras = SplitterExtras(
                output_offsets=tuple(self._io_pick_outputs),
            )
        elif parent.entity_type == EntityType.BRIDGE:
            extras = BridgeExtras(
                output_offset=self._io_pick_outputs[0],
            )
        elif parent.entity_type in (EntityType.DRILL, EntityType.PYLON):
            extras = SingleOutputExtras(
                output_offset=self._io_pick_outputs[0],
            )
        else:
            extras = None

        self._exit_io_pick_mode()
        self._finalize_mint(extras)

    def _exit_io_pick_mode(self):
        """Exit I/O picking mode without minting."""
        self._io_pick_footprint = None
        self._io_pick_adjacent = None
        self._io_pick_outputs = []
        self._io_pick_needed_outputs = 0
        self.mode = "select"
        self._port_grid_dirty = True

    # ── Demand indicators (research board) ────────────────────

    def _compute_overlays(self) -> tuple[list, list]:
        """Compute overlay circles and text labels for the current board mode.

        Returns (circles, labels) where:
          circles: list of (frac_x, frac_y, hue, radius) for the shader
          labels:  list of (cell_x, cell_y, text, r, g, b) for imgui text
        """
        if self.board_mode == "research":
            return self._compute_research_overlays()
        else:
            return self._compute_game_overlays()

    def _compute_research_overlays(self) -> tuple[list, list]:
        """Research mode: demand circles arranged in polygon layout per entity."""
        if self._active_challenge is None:
            return [], []

        all_demands = compute_all_demands(self._active_challenge, self.board)

        # Aggregate demands by entity
        entity_demands: dict[int, dict[int, int]] = {}
        entity_map: dict[int, Entity] = {}

        for mino_id, status in all_demands:
            entity_id = self.entity_board._mino_to_entity.get(mino_id)
            if entity_id is None:
                continue
            entity = self.entity_board._entities.get(entity_id)
            if entity is None:
                continue
            entity_map[entity_id] = entity
            if entity_id not in entity_demands:
                entity_demands[entity_id] = {}
            for species_id, count in status.items():
                if count > 0:
                    entity_demands[entity_id][species_id] = (
                        entity_demands[entity_id].get(species_id, 0) + count
                    )

        circles = []
        labels = []
        radius = self.research_circle_radius
        spacing = radius * 2.2  # circle diameter + small gap

        for entity_id, demands in entity_demands.items():
            entity = entity_map[entity_id]
            cx, cy = entity.centroid()

            demand_items = [(sid, cnt) for sid, cnt in demands.items() if cnt > 0]
            n = min(len(demand_items), 7)
            offsets = _polygon_offsets(n, spacing)

            for i in range(n):
                species_id, count = demand_items[i]
                sp = SPECIES_BY_ID.get(species_id)
                if sp is None:
                    continue
                dx, dy = offsets[i]
                circles.append((cx + dx, cy + dy, sp.hue, radius))
                tr, tg, tb = _overlay_text_color(sp.hue)
                labels.append((cx + dx, cy + dy, str(count), tr, tg, tb))

        return circles[:64], labels[:64]

    def _compute_game_overlays(self) -> tuple[list, list]:
        """Game mode: assembler recipe circles with tier digit."""
        circles = []
        labels = []
        radius = self.game_circle_radius

        for entity in self._game_entity_board._entities.values():
            if entity.entity_type != EntityType.ASSEMBLER:
                continue
            if entity.state is None or entity.state.target_recipe_id is None:
                continue
            recipe = self.player_state.recipes.get(entity.state.target_recipe_id)
            if recipe is None or not recipe.minos:
                continue
            cx, cy = entity.centroid()
            hue = _ENTITY_TYPE_HUE.get(recipe.entity_type, 0.0)
            circles.append((cx, cy, hue, radius))
            tr, tg, tb = _overlay_text_color(hue)
            labels.append((cx, cy, str(recipe.tier), tr, tg, tb))

        return circles[:64], labels[:64]

    def _sync_research_status(self):
        """Write per-mino status for research mode: total unmet demands per entity."""
        board = self.board
        mino_data = board._mino_data

        # Zero out status for all placed minos
        for mino_id in board._minos:
            mino_data[mino_id, 3] = 0.0

        if self._active_challenge is None:
            board._mino_data_dirty = True
            return

        all_demands = compute_all_demands(self._active_challenge, board)

        # Aggregate total unmet demands per entity
        entity_totals: dict[int, int] = {}
        for mino_id, status in all_demands:
            entity_id = self.entity_board._mino_to_entity.get(mino_id)
            if entity_id is None:
                continue
            total = sum(v for v in status.values() if v > 0)
            entity_totals[entity_id] = entity_totals.get(entity_id, 0) + total

        # Write status to each mino in the entity
        for entity_id, total in entity_totals.items():
            entity = self.entity_board._entities.get(entity_id)
            if entity is None:
                continue
            for mino in entity.minos:
                mino_data[mino._id, 3] = float(total)

        board._mino_data_dirty = True

    # ── Save / Load ──────────────────────────────────────────────

    def save(self, filename: str = "quicksave") -> str:
        """Save the current game state to a JSON file."""
        from savegames import save_game
        return save_game(self, filename)

    def load(self, filepath: str | None = None) -> None:
        """Load a saved game state. Defaults to quicksave."""
        from savegames import load_game, SAVE_DIR
        if filepath is None:
            filepath = os.path.join(SAVE_DIR, "quicksave.json")
        if not os.path.exists(filepath):
            print(f"No save file found at {filepath}")
            return
        load_game(self, filepath)
        self._port_grid_dirty = True

    # ── Tick control ─────────────────────────────────────────────

    def _step_game_tick(self):
        """Advance the game board simulation by one tick.

        Always ticks the game entity board, regardless of which board
        mode is active (game board continues running during research).
        """
        _fired, produced, researched = tick(self._game_entity_board,
                                              recipes=self.player_state.recipes)
        for recipe_id in produced:
            self.player_state.add_to_inventory(recipe_id)
        for recipe_id in researched:
            self.player_state.award_research_progress(recipe_id)

    def step_tick(self):
        """Manual tick advancement (Board Info button). Ticks the game board."""
        self._step_game_tick()

    def _regenerate_ore(self):
        """Replace all ore with a new random layout."""
        seed = _random.randint(0, 2**32 - 1)
        print(f"Ore seed: {seed}")
        clear_ore(self._game_board)
        generate_ore(self._game_board, seed=seed)
        self._ore_seed = seed

    # ── Per-frame update ──────────────────────────────────────────

    def _update_drag(self):
        """Update drag rectangle while left mouse is held."""
        if self.mouse_down_pos is None:
            return

        vp_mouse = self.viewport.viewport_mouse
        dx = abs(vp_mouse[0] - self.mouse_down_pos[0])
        dy = abs(vp_mouse[1] - self.mouse_down_pos[1])
        if dx <= CLICK_DRAG_THRESHOLD_PX and dy <= CLICK_DRAG_THRESHOLD_PX:
            return  # Still ambiguous click vs drag

        # ── Drag threshold just exceeded ──
        # If the down position was on a selected mino, enter drag-to-move
        if self.down_on_selected:
            anchor = self._screen_to_grid(self.mouse_down_pos)
            self._enter_move_mode(anchor)
            self.drag_move = True
            self.down_on_selected = False
            self.mouse_down_pos = None
            self.drag_rect = None
            return

        # ── Normal box-select drag ──
        # Compute current drag rectangle in grid coords
        corner_a = self._screen_to_grid(self.mouse_down_pos)
        corner_b = self._screen_to_grid(vp_mouse)
        x0 = min(corner_a[0], corner_b[0])
        y0 = min(corner_a[1], corner_b[1])
        x1 = max(corner_a[0], corner_b[0]) + 1
        y1 = max(corner_a[1], corner_b[1]) + 1

        # Clamp to board bounds
        bx0 = max(x0, 0)
        by0 = max(y0, 0)
        bx1 = min(x1, self.board.width)
        by1 = min(y1, self.board.height)

        self.drag_rect = (bx0, by0, bx1, by1) if bx0 < bx1 and by0 < by1 else None

    def _update_move(self):
        """Translate selection to follow the mouse each frame."""
        if self.last_mouse_cell is None:
            return

        vp_mouse = self.viewport.viewport_mouse
        current_cell = self._screen_to_grid(vp_mouse)
        dx = current_cell[0] - self.last_mouse_cell[0]
        dy = current_cell[1] - self.last_mouse_cell[1]

        if dx != 0 or dy != 0:
            self.selection.translate(dx, dy)
            self.anchor_cell = (
                self.anchor_cell[0] + dx,
                self.anchor_cell[1] + dy,
            )
            self.last_mouse_cell = current_cell
            self._port_grid_dirty = True

    def frame(self, dt):
        if FRAME_PROFILING_ENABLED:
            _ft0 = time.perf_counter()

        # Game board always ticks when unpaused, even during research
        ticks_this_frame = 0
        if not self.paused:
            if FRAME_PROFILING_ENABLED:
                _tick_t0 = time.perf_counter()
            for _ in range(self.ticks_per_frame):
                self._step_game_tick()
                ticks_this_frame += 1
            if FRAME_PROFILING_ENABLED:
                _frame_profile_data['tick_time'] += time.perf_counter() - _tick_t0

        # Sync research-mode status per frame (board changes via user interaction)
        if self.board_mode == "research":
            self._sync_research_status()

        # Accumulate FPS / TPS
        self._fps_accum += dt
        self._fps_frames += 1
        self._tps_accum_ticks += ticks_this_frame
        if self._fps_accum >= 1.0:
            self.fps = self._fps_frames / self._fps_accum
            self.tps = self._tps_accum_ticks / self._fps_accum
            self._fps_accum = 0.0
            self._fps_frames = 0
            self._tps_accum_ticks = 0

        # Camera input handling
        viewport_focused = self.viewport.viewport_focused
        viewport_size = self.viewport.viewport_size
        if viewport_size[0] > 0 and viewport_size[1] > 0:
            self.renderer.camera.update(self.window, dt, viewport_focused, viewport_size)

        # Resize render target if viewport changed size
        dd = self.renderer.camera.display_dimensions
        if viewport_size[0] > 0 and viewport_size[1] > 0 and (dd[0] != viewport_size[0] or dd[1] != viewport_size[1]):
            self.renderer.resize(viewport_size)

        # Selection state machine updates
        if self.mode == "select":
            self._update_drag()
        elif self.mode == "move":
            self._update_move()
        elif self.mode == "place":
            self._update_place()
        elif self.mode == "io_pick":
            pass  # Click-driven, no per-frame update needed

        # Compute selection box for shader overlay
        selection_box = (0.0, 0.0, 0.0, 0.0)
        if self.mode == "select" and self.drag_rect is not None:
            r = self.drag_rect
            selection_box = (float(r[0]), float(r[1]), float(r[2]), float(r[3]))

        # Recompute port grid only when entities have changed
        if FRAME_PROFILING_ENABLED:
            _port_t0 = time.perf_counter()
        if self._port_grid_dirty:
            self._recompute_port_grid()
            self._port_grid_dirty = False
        if FRAME_PROFILING_ENABLED:
            _frame_profile_data['port_grid'] += time.perf_counter() - _port_t0

        # Recompute pylon power grid for selected pylons
        if FRAME_PROFILING_ENABLED:
            _pylon_t0 = time.perf_counter()
        self._recompute_pylon_grid()
        if FRAME_PROFILING_ENABLED:
            _frame_profile_data['pylon_grid'] += time.perf_counter() - _pylon_t0

        # Compute overlay circles and text labels
        if FRAME_PROFILING_ENABLED:
            _overlay_t0 = time.perf_counter()
        overlay_circles, overlay_labels = self._compute_overlays()
        if FRAME_PROFILING_ENABLED:
            _frame_profile_data['overlays'] += time.perf_counter() - _overlay_t0

        if not self._show_overlay_circles:
            overlay_circles = []

        # I/O pick mode: highlight unpicked adjacent cells via overlay circles
        if self.mode == "io_pick" and self._io_pick_adjacent is not None:
            io_circles = []
            picked = set(self._io_pick_outputs)
            for x, y in self._io_pick_adjacent:
                if (x, y) not in picked and len(io_circles) < 64:
                    io_circles.append((float(x) + 0.5, float(y) + 0.5, 0.5, 0.12))
            overlay_circles = io_circles
            overlay_labels = []

        # Store labels for text overlay rendering (read by viewport.frame())
        self._current_overlay_labels = overlay_labels if self._show_overlay_text else []

        # Render grid to offscreen framebuffer
        if FRAME_PROFILING_ENABLED:
            _render_t0 = time.perf_counter()
        self.renderer.render(selection_box=selection_box,
                             overlay_circles=overlay_circles,
                             show_cargo=self._show_cargo)

        # Restore default framebuffer for ImGui
        self.ctx.screen.use()
        if FRAME_PROFILING_ENABLED:
            _frame_profile_data['render'] += time.perf_counter() - _render_t0
            _frame_profile_data['render_upload'] += self.renderer.last_upload_time
            _frame_profile_data['render_draw'] += self.renderer.last_draw_time

        # Draw UI (includes viewport panel showing render target)
        if FRAME_PROFILING_ENABLED:
            _ui_t0 = time.perf_counter()
        self.ui.frame()
        if FRAME_PROFILING_ENABLED:
            _frame_profile_data['ui_frame'] += time.perf_counter() - _ui_t0

            _frame_profile_data['frame_total'] += time.perf_counter() - _ft0
            _frame_profile_data['frame_count'] += 1
            if _frame_profile_data['frame_count'] >= _FRAME_PROFILE_INTERVAL:
                _print_frame_profile()
