import sys
import os

# Allow running as `python minos/main.py` from repo root
sys.path.insert(0, os.path.dirname(__file__))

import glfw
import moderngl
from manager import Orchestrator


class App:
    def __init__(self, width=800, height=600, title="Minos"):
        if not glfw.init():
            raise RuntimeError("Failed to initialize GLFW")

        self.window = glfw.create_window(width, height, title, None, None)
        if not self.window:
            glfw.terminate()
            raise RuntimeError("Failed to create GLFW window")

        glfw.make_context_current(self.window)
        self.ctx = moderngl.create_context()
        self.orchestrator = Orchestrator(self.window, self.ctx)
        self.last_time = glfw.get_time()

    def run(self):
        while not glfw.window_should_close(self.window):
            now = glfw.get_time()
            dt = now - self.last_time
            self.last_time = now

            glfw.poll_events()
            self.orchestrator.frame(dt)
            glfw.swap_buffers(self.window)

        self.orchestrator.ui.cleanup()
        glfw.terminate()


if __name__ == "__main__":
    app = App()
    app.run()
