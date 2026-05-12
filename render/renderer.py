import moderngl

from engine.mino import MAX_MINOS
from engine.board import MinoBoard
from .camera import Camera


class GridRenderer:
    """Top-level GPU renderer for the MinoBoard grid.

    Owns the grid texture, mino SSBO, and camera. Constructed by the Manager.
    """

    def __init__(self, ctx: moderngl.Context, board: MinoBoard, viewport_size: tuple[int, int]):
        self.ctx = ctx
        self.board = board

        # Grid texture: uint32, one component per cell
        self.grid_texture = ctx.texture(
            size=(board.width, board.height),
            components=1,
            dtype='u4'
        )
        self.grid_texture.filter = (moderngl.NEAREST, moderngl.NEAREST)

        # MINO_STRUCT
        self.mino_ssbo = ctx.buffer(reserve=MAX_MINOS * 4)

        # Camera owns the render target framebuffer
        self.camera = Camera(ctx, viewport_size)

    def render(self):
        """Upload dirty data and render the grid through the camera."""
        # Upload grid if dirty
        if self.board._grid_dirty:
            self.grid_texture.write(self.board._grid.T.tobytes())
            self.board._grid_dirty = False

        # Upload mino data if dirty
        if self.board._mino_data_dirty:
            self.mino_ssbo.write(self.board._mino_data.tobytes())
            self.board._mino_data_dirty = False

        # Render through camera (pan/zoom/aspect + grid lookup in one pass)
        self.camera.render_grid(self.grid_texture, self.mino_ssbo)

    def reload(self):
        """Hot-reload shaders."""
        self.camera.reload()

    def resize(self, new_dimensions):
        """Resize the camera render target."""
        self.camera.resize(new_dimensions)
