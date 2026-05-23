import time

import moderngl

from engine.mino import MAX_MINOS
from engine.board import MinoBoard
from engine.selection_board import SelectionBoard
from .camera import Camera


class GridRenderer:
    """Top-level GPU renderer for the MinoBoard grid.

    Owns the grid texture, selection grid texture, mino SSBO, and camera.
    """

    def __init__(self, ctx: moderngl.Context, board: MinoBoard,
                 selection: SelectionBoard, viewport_size: tuple[int, int]):
        self.ctx = ctx
        self.board = board
        self.selection = selection

        # Grid texture: uint32, one component per cell
        self.grid_texture = ctx.texture(
            size=(board.width, board.height),
            components=1,
            dtype='u4'
        )
        self.grid_texture.filter = (moderngl.NEAREST, moderngl.NEAREST)

        # Selection grid texture: same format/size
        self.selection_grid_texture = ctx.texture(
            size=(board.width, board.height),
            components=1,
            dtype='u4'
        )
        self.selection_grid_texture.filter = (moderngl.NEAREST, moderngl.NEAREST)

        # Ore grid texture: uint8, one component per cell (0 = no ore, 1-8 = CargoType+1)
        self.ore_texture = ctx.texture(
            size=(board.width, board.height),
            components=1,
            dtype='u1'
        )
        self.ore_texture.filter = (moderngl.NEAREST, moderngl.NEAREST)

        # Port grid texture: uint8, one component per cell (0 = no port, 1 = output port)
        self.port_texture = ctx.texture(
            size=(board.width, board.height),
            components=1,
            dtype='u1'
        )
        self.port_texture.filter = (moderngl.NEAREST, moderngl.NEAREST)

        # Pylon grid texture: uint8, one component per cell (0 = unpowered, 1 = powered)
        self.pylon_texture = ctx.texture(
            size=(board.width, board.height),
            components=1,
            dtype='u1'
        )
        self.pylon_texture.filter = (moderngl.NEAREST, moderngl.NEAREST)

        # MINO_STRUCT — 4 floats per mino (hue + cargo_hue + entity_id + status)
        self.mino_ssbo = ctx.buffer(reserve=MAX_MINOS * 16)

        # Camera owns the render target framebuffer
        self.camera = Camera(ctx, viewport_size)

        # Profiling: last render() timing split (seconds)
        self.last_upload_time: float = 0.0
        self.last_draw_time: float = 0.0

    def rebind(self, board: MinoBoard, selection: SelectionBoard):
        """Swap to a different board and selection board.

        Recreates grid textures if dimensions changed.  Forces all dirty
        flags so the next render() uploads everything.
        """
        old_size = (self.board.width, self.board.height)
        new_size = (board.width, board.height)

        self.board = board
        self.selection = selection

        if old_size != new_size:
            self.grid_texture.release()
            self.selection_grid_texture.release()
            self.ore_texture.release()
            self.port_texture.release()
            self.pylon_texture.release()

            self.grid_texture = self.ctx.texture(
                size=new_size, components=1, dtype='u4')
            self.grid_texture.filter = (moderngl.NEAREST, moderngl.NEAREST)

            self.selection_grid_texture = self.ctx.texture(
                size=new_size, components=1, dtype='u4')
            self.selection_grid_texture.filter = (moderngl.NEAREST, moderngl.NEAREST)

            self.ore_texture = self.ctx.texture(
                size=new_size, components=1, dtype='u1')
            self.ore_texture.filter = (moderngl.NEAREST, moderngl.NEAREST)

            self.port_texture = self.ctx.texture(
                size=new_size, components=1, dtype='u1')
            self.port_texture.filter = (moderngl.NEAREST, moderngl.NEAREST)

            self.pylon_texture = self.ctx.texture(
                size=new_size, components=1, dtype='u1')
            self.pylon_texture.filter = (moderngl.NEAREST, moderngl.NEAREST)

        # Force full re-upload on next render
        board._grid_dirty = True
        board._mino_data_dirty = True
        board._ore_dirty = True
        board._port_dirty = True
        board._pylon_dirty = True
        selection._grid_dirty = True

    def render(self, selection_box=(0.0, 0.0, 0.0, 0.0),
               overlay_circles=None, show_cargo=True):
        """Upload dirty data and render the grid through the camera."""
        _t_upload = time.perf_counter()

        # Upload grid if dirty
        if self.board._grid_dirty:
            self.grid_texture.write(self.board._grid.T.tobytes())
            self.board._grid_dirty = False

        # Upload selection grid if dirty
        if self.selection._grid_dirty:
            self.selection_grid_texture.write(self.selection._grid.T.tobytes())
            self.selection._grid_dirty = False

        # Upload mino data if dirty
        if self.board._mino_data_dirty:
            self.mino_ssbo.write(self.board._mino_data.tobytes())
            self.board._mino_data_dirty = False

        # Upload ore grid if dirty
        if self.board._ore_dirty:
            self.ore_texture.write(self.board._ore_grid.T.tobytes())
            self.board._ore_dirty = False

        # Upload port grid if dirty
        if self.board._port_dirty:
            self.port_texture.write(self.board._port_grid.T.tobytes())
            self.board._port_dirty = False

        # Upload pylon grid if dirty
        if self.board._pylon_dirty:
            self.pylon_texture.write(self.board._pylon_grid.T.tobytes())
            self.board._pylon_dirty = False

        # Render through camera (pan/zoom/aspect + grid lookup in one pass)
        _t_draw = time.perf_counter()
        self.last_upload_time = _t_draw - _t_upload

        self.camera.render_grid(self.grid_texture, self.selection_grid_texture,
                                self.mino_ssbo, self.ore_texture,
                                self.port_texture, self.pylon_texture,
                                selection_box=selection_box,
                                overlay_circles=overlay_circles or [],
                                show_cargo=show_cargo)

        self.last_draw_time = time.perf_counter() - _t_draw

    def reload(self):
        """Hot-reload shaders."""
        self.camera.reload()

    def resize(self, new_dimensions):
        """Resize the camera render target."""
        self.camera.resize(new_dimensions)
