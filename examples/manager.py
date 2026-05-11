import moderngl
import glfw
from camera import Camera
from ui_base import UIBase
from sim import Sim

class Orchestrator:
    def __init__(self, ctx: moderngl.Context, window):
        self.ctx = ctx
        self.window = window
        self.canvas_size = (64, 64)
        self.ui = UIBase(window)
        self.camera = Camera(self.canvas_size)
        self.system = Sim(self.canvas_size)
        self.ui.bind(self.camera, self.system)
        self.frame_count = 0

    def frame(self, dt):
        if self.frame_count%10 == 0:
            self.system.advance()

        self.ctx.screen.use()
        self.ctx.clear(0., 0., 0., 1.0)

        self.ui.frame()
        self.camera.update(self.window, dt)
        self.frame_count += 1
