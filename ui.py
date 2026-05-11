"""Minimal ImGui + GLFW integration for Minos.

Adapted from examples/ui_base.py. Creates the imgui context, sets up the
glfw_backend renderer, wires GLFW callbacks through imgui, and enables docking.
"""

import glfw
from imgui_bundle import imgui
from imgui_bundle.python_backends import glfw_backend


class UIBase:
    """Minimal imgui/glfw integration — no app-specific logic."""

    def __init__(self, window):
        self.window = window
        self.board = None  # set via bind()

        # ── ImGui context & renderer ──────────────────────────────
        imgui.create_context()
        self.imgui_renderer = glfw_backend.GlfwRenderer(window)

        io = imgui.get_io()
        io.config_flags |= imgui.ConfigFlags_.docking_enable
        io.fonts.add_font_default()

        # ── GLFW callbacks ────────────────────────────────────────
        # GlfwRenderer installs its own callbacks. We read them back,
        # then install wrappers that chain through imgui + our hooks.
        self._imgui_mouse_cb  = glfw.set_mouse_button_callback(window, None)
        self._imgui_cursor_cb = glfw.set_cursor_pos_callback(window, None)
        self._imgui_scroll_cb = glfw.set_scroll_callback(window, None)
        self._imgui_key_cb    = glfw.set_key_callback(window, None)
        self._imgui_char_cb   = glfw.set_char_callback(window, None)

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

    # ── App binding ───────────────────────────────────────────────

    def bind(self, board):
        """Store a reference to the MinoBoard for display."""
        self.board = board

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

    def on_char(self, window, char):
        pass

    def on_framebuffer_size(self, window, width, height):
        pass

    # ── Frame helpers ─────────────────────────────────────────────

    def _begin_frame(self):
        self.imgui_renderer.process_inputs()
        imgui.new_frame()

    def _end_frame(self):
        imgui.render()
        self.imgui_renderer.render(imgui.get_draw_data())

    def frame(self):
        self._begin_frame()
        imgui.dock_space_over_viewport()

        imgui.begin("Board Info")
        if self.board:
            imgui.text(f"Board: {self.board.width} x {self.board.height}")
            imgui.text(f"Minos placed: {len(self.board._minos)}")
            imgui.separator()
            for mino_id, mino in self.board._minos.items():
                neighbs = self.board.get_neighbs(mino_id)
                imgui.text(f"  Mino {mino_id}: {len(mino.shape)} cells, "
                           f"{len(neighbs)} neighbors")
        else:
            imgui.text("No board loaded.")
        imgui.end()

        self._end_frame()

    # ── Cleanup ───────────────────────────────────────────────────

    def cleanup(self):
        self.imgui_renderer.shutdown()
        imgui.destroy_context()
