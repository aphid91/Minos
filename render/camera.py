import math
import os

import glfw
import moderngl
import numpy as np

from .gl_utils import read_shader, tryset

PAN_SPEED = 2.    # base pan speed in UV units per second
ZOOM_SPEED = 5    # zoom multiplier per second

_SHADER_DIR = os.path.join(os.path.dirname(__file__), 'shaders')


class Camera:
    def __init__(self, ctx, target_dimensions):
        self.ctx = ctx
        self.program = None
        self.vao = None
        self.target_framebuffer = None
        self.display_dimensions = target_dimensions  # viewport size (for mouse math)
        self.target_dimensions = target_dimensions    # render target size (may be scaled)
        self.ssaa_scale: int = 1                      # 1 = off, 2 = 2x supersampling

        # Camera state
        self.center_x = 0.5
        self.center_y = 0.5
        self.zoom = 1.0

        self.reload()

    def reload(self):
        """Reload shaders from disk. Safe to call mid-execution."""
        try:
            vert_source = read_shader(os.path.join(_SHADER_DIR, 'fullscreen_quad.vert'))
            frag_source = read_shader(os.path.join(_SHADER_DIR, 'camera.frag'))

            new_program = self.ctx.program(
                vertex_shader=vert_source,
                fragment_shader=frag_source
            )

            self.program = new_program

            # Recreate VAO against the new program
            vertices = self.ctx.buffer(np.array([
                -1, -1,
                 1, -1,
                 1,  1,
                -1, -1,
                 1,  1,
                -1,  1,
            ], dtype=np.float32).tobytes())
            self.vao = self.ctx.vertex_array(
                self.program,
                [(vertices, '2f', 'in_position')]
            )

            self.render_target = self.ctx.texture(self.target_dimensions, 4)
            self.render_target.filter = (moderngl.NEAREST, moderngl.NEAREST)
            self.target_framebuffer = self.ctx.framebuffer(self.render_target)
            print("Camera shaders reloaded successfully")

        except Exception as e:
            print(f"Failed to reload camera resources: {e}")

    def resize(self, new_dimensions):
        """Recreate render target at new dimensions without reloading shaders."""
        if self.render_target is not None:
            self.render_target.release()
        if self.target_framebuffer is not None:
            self.target_framebuffer.release()
        self.display_dimensions = new_dimensions
        s = self.ssaa_scale
        self.target_dimensions = (new_dimensions[0] * s, new_dimensions[1] * s)
        self.render_target = self.ctx.texture(self.target_dimensions, 4)
        filt = moderngl.LINEAR if s > 1 else moderngl.NEAREST
        self.render_target.filter = (filt, filt)
        self.target_framebuffer = self.ctx.framebuffer(self.render_target)

    def update(self, window, dt, viewport_focused, camera_target_size):
        """Poll input and update camera state. Only acts when viewport is focused."""
        #if not viewport_focused:
        #    return

        # Pan (zoom-relative speed)
        pan = PAN_SPEED * dt / self.zoom

        pan_x = pan
        pan_y = pan
        if camera_target_size[0] > camera_target_size[1]:
            pan_y *= camera_target_size[0] / camera_target_size[1]
        else:
            pan_x *= camera_target_size[1] / camera_target_size[0]

        if glfw.get_key(window, glfw.KEY_A) == glfw.PRESS:
            self.center_x -= pan_x
        if glfw.get_key(window, glfw.KEY_D) == glfw.PRESS:
            self.center_x += pan_x
        if glfw.get_key(window, glfw.KEY_W) == glfw.PRESS:
            self.center_y += pan_y
        if glfw.get_key(window, glfw.KEY_S) == glfw.PRESS:
            self.center_y -= pan_y

        # Zoom: now handled by scroll wheel via zoom_at_cursor()

    def zoom_at_cursor(self, screen_x: float, screen_y: float,
                       canvas_size: tuple[float, float], zoom_factor: float):
        """Zoom in/out keeping the grid cell under (screen_x, screen_y) fixed.

        zoom_factor > 1.0 zooms in, < 1.0 zooms out.
        """
        zoom_factor = (zoom_factor-1)*ZOOM_SPEED+1 #zoom speed affects zoom factor.

        tw, th = float(self.display_dimensions[0]), float(self.display_dimensions[1])
        cw, ch = float(canvas_size[0]), float(canvas_size[1])

        # Compute aspect-corrected NDC at cursor position
        uv_x = screen_x / tw
        uv_y = 1.0 - screen_y / th
        ndc_x = (uv_x - 0.5) * 2.0
        ndc_y = (uv_y - 0.5) * 2.0

        target_aspect = tw / th
        canvas_aspect = cw / ch
        ratio = target_aspect / canvas_aspect
        if ratio > 1.0:
            ndc_x *= ratio
        else:
            ndc_y /= ratio

        old_zoom = self.zoom
        new_zoom = self.zoom * zoom_factor
        new_zoom = max(new_zoom, 0.01)

        # Adjust center so the same canvas_uv stays under the cursor
        # From: canvas_uv = ndc / (2*zoom) + center
        self.center_x += ndc_x * (1.0 / (2.0 * old_zoom) - 1.0 / (2.0 * new_zoom))
        self.center_y += ndc_y * (1.0 / (2.0 * old_zoom) - 1.0 / (2.0 * new_zoom))
        self.zoom = new_zoom

    def screen_to_grid(self, screen_x: float, screen_y: float,
                       canvas_size: tuple[float, float]) -> tuple[int, int]:
        """Convert viewport-pixel coords to grid cell coords.

        screen_x, screen_y: mouse position relative to the viewport image,
            ranging over [0, display_size]. Y=0 is top of viewport.
        canvas_size: (grid_width, grid_height) in cells.

        Returns (cell_x, cell_y). May be out of bounds.
        """
        tw, th = float(self.display_dimensions[0]), float(self.display_dimensions[1])
        cw, ch = float(canvas_size[0]), float(canvas_size[1])

        # Normalize to [0, 1] then to NDC [-1, 1]
        # The imgui image is displayed with UV0=(0,1) UV1=(1,0), flipping Y.
        # So screen_y=0 (top of image) corresponds to uv.y=1, screen_y=th to uv.y=0.
        uv_x = screen_x / tw
        uv_y = 1.0 - screen_y / th  # flip Y to match shader convention

        ndc_x = (uv_x - 0.5) * 2.0
        ndc_y = (uv_y - 0.5) * 2.0

        # Aspect ratio correction (same logic as shader)
        target_aspect = tw / th
        canvas_aspect = cw / ch
        ratio = target_aspect / canvas_aspect

        if ratio > 1.0:
            ndc_x *= ratio
        else:
            ndc_y /= ratio

        # Invert zoom and pan
        canvas_uv_x = ndc_x / (2.0 * self.zoom) + self.center_x
        canvas_uv_y = ndc_y / (2.0 * self.zoom) + self.center_y

        # Convert to cell coordinates
        cell_x = math.floor(canvas_uv_x * cw)
        cell_y = math.floor(canvas_uv_y * ch)

        return (cell_x, cell_y)

    def grid_to_screen(self, cell_x: float, cell_y: float,
                       canvas_size: tuple[float, float]) -> tuple[float, float]:
        """Convert fractional grid-cell coords to viewport-pixel coords.

        Inverse of screen_to_grid(). Returns (screen_x, screen_y) where
        (0,0) is top-left of the viewport image.
        """
        tw, th = float(self.display_dimensions[0]), float(self.display_dimensions[1])
        cw, ch = float(canvas_size[0]), float(canvas_size[1])

        # Cell -> canvas UV
        canvas_uv_x = cell_x / cw
        canvas_uv_y = cell_y / ch

        # canvas_uv = ndc / (2*zoom) + center  =>  ndc = (canvas_uv - center) * 2 * zoom
        ndc_x = (canvas_uv_x - self.center_x) * 2.0 * self.zoom
        ndc_y = (canvas_uv_y - self.center_y) * 2.0 * self.zoom

        # Undo aspect ratio correction (inverse of forward transform)
        target_aspect = tw / th
        canvas_aspect = cw / ch
        ratio = target_aspect / canvas_aspect

        if ratio > 1.0:
            ndc_x /= ratio
        else:
            ndc_y *= ratio

        # NDC -> UV [0,1]
        uv_x = ndc_x / 2.0 + 0.5
        uv_y = ndc_y / 2.0 + 0.5

        # UV -> screen pixels (with Y flip: uv_y=1 -> screen_y=0)
        screen_x = uv_x * tw
        screen_y = (1.0 - uv_y) * th

        return (screen_x, screen_y)

    def render_grid(self, grid_texture, selection_grid_texture, mino_ssbo,
                    ore_texture=None, port_texture=None, pylon_texture=None,
                    selection_box=(0.0, 0.0, 0.0, 0.0),
                    overlay_circles=None, show_cargo=True):
        """Render the grid to the camera framebuffer with pan/zoom/aspect correction."""
        if self.program is None or self.vao is None:
            return

        self.target_framebuffer.use()

        # Camera uniforms
        tryset(self.program, 'grid_tex', 0)
        tryset(self.program, 'selection_grid_tex', 1)
        tryset(self.program, 'ore_tex', 2)
        tryset(self.program, 'port_tex', 3)
        tryset(self.program, 'pylon_tex', 4)
        tryset(self.program, 'camera_center', (self.center_x, self.center_y))
        tryset(self.program, 'zoom', self.zoom)
        tryset(self.program, 'canvas_size', (float(grid_texture.size[0]), float(grid_texture.size[1])))
        tryset(self.program, 'target_size', (float(self.target_dimensions[0]), float(self.target_dimensions[1])))
        tryset(self.program, 'selection_box', selection_box)
        tryset(self.program, 'show_cargo', 1 if show_cargo else 0)

        # Overlay circle uniforms (variable-radius circles)
        MAX_OVERLAYS = 64
        overlay_data = list(overlay_circles or [])
        overlay_count = min(len(overlay_data), MAX_OVERLAYS)
        overlay_data = overlay_data[:MAX_OVERLAYS]
        while len(overlay_data) < MAX_OVERLAYS:
            overlay_data.append((0.0, 0.0, 0.0, 0.0))
        tryset(self.program, 'overlay_count', overlay_count)
        tryset(self.program, 'overlays', overlay_data)

        grid_texture.use(location=0)
        selection_grid_texture.use(location=1)
        if ore_texture is not None:
            ore_texture.use(location=2)
        if port_texture is not None:
            port_texture.use(location=3)
        if pylon_texture is not None:
            pylon_texture.use(location=4)
        mino_ssbo.bind_to_storage_buffer(0)
        self.vao.render(moderngl.TRIANGLES)
