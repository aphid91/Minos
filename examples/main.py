import glfw
import moderngl
from manager import Orchestrator
class App:
    def __init__(self, width=512, height=512, title="Pytest"):
        if not glfw.init():
            raise RuntimeError("Failed to initialize GLFW")

        self.window = glfw.create_window(width, height, title, None, None)
        if not self.window:
            glfw.terminate()
            raise RuntimeError("Failed to create GLFW window")

        glfw.make_context_current(self.window)

        self.ctx = moderngl.create_context()
        self.ctx.enable(moderngl.BLEND)

        self.orchestrator = Orchestrator(self.ctx,self.window)
        self.last_time = glfw.get_time()

        

    def run(self):
        while not glfw.window_should_close(self.window):
            # Delta time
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
