"""Minimal ImGui + GLFW integration.

Drop-in UI base class: creates the imgui context, sets up the glfw_backend renderer,
wires GLFW callbacks through imgui, and enables docking.

Usage:
    window = glfw.create_window(...)
    glfw.make_context_current(window)
    ui = UIBase(window)

    # Main loop
    while not glfw.window_should_close(window):
        glfw.poll_events()
        ui.begin_frame()
        # ... your imgui widgets here ...
        ui.end_frame()

    ui.cleanup()
    glfw.terminate()
"""

import glfw
from imgui_bundle import imgui
from imgui_bundle.python_backends import glfw_backend

class UIBase:
    """Minimal imgui/glfw integration — no app-specific logic."""

    def __init__(self, window):
        self.window = window

        # App references (set via bind())
        self.camera = None
        self.system = None

        self.viewport_focused = False

        # ── ImGui context & renderer ──────────────────────────────
        imgui.create_context()
        self.imgui_renderer = glfw_backend.GlfwRenderer(window)

        io = imgui.get_io()
        io.config_flags |= imgui.ConfigFlags_.docking_enable

        # Default font (call before first frame)
        io.fonts.add_font_default()

        # ── GLFW callbacks ────────────────────────────────────────
        self._imgui_mouse_cb    = glfw.set_mouse_button_callback(window, None)
        self._imgui_cursor_cb   = glfw.set_cursor_pos_callback(window, None)
        self._imgui_scroll_cb   = glfw.set_scroll_callback(window, None)
        self._imgui_key_cb      = glfw.set_key_callback(window, None)
        self._imgui_char_cb     = glfw.set_char_callback(window, None)

        glfw.set_mouse_button_callback(window, self._on_mouse_button)
        glfw.set_cursor_pos_callback(window, self._on_cursor_pos)
        glfw.set_scroll_callback(window, self._on_scroll)
        glfw.set_key_callback(window, self._on_key)
        glfw.set_char_callback(window, self._on_char)
        glfw.set_framebuffer_size_callback(window, self._on_framebuffer_size)

    # ── Callback wrappers ─────────────────────────────────────────

    def _on_mouse_button(self, window, button, action, mods):
        if self._imgui_mouse_cb:
            self._imgui_mouse_cb(window, button, action, mods)
        self.on_mouse_button(window, button, action, mods)

    def _on_cursor_pos(self, window, xpos, ypos):
        if self._imgui_cursor_cb:
            self._imgui_cursor_cb(window, xpos, ypos)
        self.on_cursor_pos(window, xpos, ypos)

    def _on_scroll(self, window, xoffset, yoffset):
        if self._imgui_scroll_cb:
            self._imgui_scroll_cb(window, xoffset, yoffset)
        self.on_scroll(window, xoffset, yoffset)

    def _on_key(self, window, key, scancode, action, mods):
        if self._imgui_key_cb:
            self._imgui_key_cb(window, key, scancode, action, mods)
        self.on_key(window, key, scancode, action, mods)

    def _on_char(self, window, char):
        if self._imgui_char_cb:
            self._imgui_char_cb(window, char)
        self.on_char(window, char)

    def _on_framebuffer_size(self, window, width, height):
        self.on_framebuffer_size(window, width, height)

    # ── App binding ─────────────────────────────────────────────────

    def bind(self, camera, system):
        """Store references to app objects for use in input hooks."""
        self.camera = camera
        self.system = system

    # ── Override hooks (no-ops by default) ────────────────────────

    def on_mouse_button(self, window, button, action, mods):
        pass

    def on_cursor_pos(self, window, xpos, ypos):
        pass

    def on_scroll(self, window, xoffset, yoffset):
        pass

    def on_key(self, window, key, scancode, action, mods):
        if imgui.get_io().want_capture_keyboard:
            return
        if action != glfw.PRESS:
            return

        if key == glfw.KEY_R:
            self.system.reset()

    def on_char(self, window, char):
        pass

    def on_framebuffer_size(self, window, width, height):
        pass

    # ── Frame helpers ─────────────────────────────────────────────

    def _begin_frame(self):
        """Call at the start of each frame, before any imgui widgets."""
        self.imgui_renderer.process_inputs()
        imgui.new_frame()

    def _end_frame(self):
        """Call at the end of each frame, after all imgui widgets."""
        imgui.render()
        self.imgui_renderer.render(imgui.get_draw_data())

    def frame(self):
        self._begin_frame()
        imgui.dock_space_over_viewport()
        imgui.begin('System Viewport')

        self.viewport_focused = imgui.is_window_focused()

        # Get draw area
        avail = imgui.get_content_region_avail()
        viewport_pos = imgui.get_cursor_screen_pos()
        viewport_size = (max(1, avail.x), max(1, avail.y))

        # Draw sim grid via camera
        draw_list = imgui.get_window_draw_list()
        self.camera.render_sim(self.system, draw_list,
                               (viewport_pos.x, viewport_pos.y),
                               viewport_size)

        # Reserve the space so the window has proper size
        imgui.dummy(avail)

        imgui.end()
        self._end_frame()

    # ── Cleanup ───────────────────────────────────────────────────

    def cleanup(self):
        self.imgui_renderer.shutdown()
        imgui.destroy_context()
