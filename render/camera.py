import os

import glfw
import moderngl
import numpy as np

from .gl_utils import read_shader, tryset

PAN_SPEED = 2.    # base pan speed in UV units per second
ZOOM_SPEED = 1    # zoom multiplier per second

_SHADER_DIR = os.path.join(os.path.dirname(__file__), 'shaders')


class Camera:
    def __init__(self, ctx, target_dimensions):
        self.ctx = ctx
        self.program = None
        self.vao = None
        self.target_framebuffer = None
        self.target_dimensions = target_dimensions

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
        self.target_dimensions = new_dimensions
        self.render_target = self.ctx.texture(new_dimensions, 4)
        self.render_target.filter = (moderngl.NEAREST, moderngl.NEAREST)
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

        # Zoom
        if glfw.get_key(window, glfw.KEY_E) == glfw.PRESS:
            self.zoom *= 1.0 + ZOOM_SPEED * dt
        if glfw.get_key(window, glfw.KEY_Q) == glfw.PRESS:
            self.zoom *= 1.0 - ZOOM_SPEED * dt
            self.zoom = max(self.zoom, 0.01)  # prevent negative/zero zoom

    def render_grid(self, grid_texture, mino_ssbo):
        """Render the grid to the camera framebuffer with pan/zoom/aspect correction."""
        if self.program is None or self.vao is None:
            return

        self.target_framebuffer.use()

        # Camera uniforms
        tryset(self.program, 'grid_tex', 0)
        tryset(self.program, 'camera_center', (self.center_x, self.center_y))
        tryset(self.program, 'zoom', self.zoom)
        tryset(self.program, 'canvas_size', (float(grid_texture.size[0]), float(grid_texture.size[1])))
        tryset(self.program, 'target_size', (float(self.target_dimensions[0]), float(self.target_dimensions[1])))

        grid_texture.use(location=0)
        mino_ssbo.bind_to_storage_buffer(0)
        self.vao.render(moderngl.TRIANGLES)
