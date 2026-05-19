"""Viewport window — owns the rendered grid display and routes mouse/scroll
events to the orchestrator when the viewport is hovered.

Future UI windows (e.g. inventory) follow the same pattern: own their imgui
panel, own their hovered/focused state, and route events to the orchestrator
with their own gating logic.
"""

from imgui_bundle import imgui


class ViewportWindow:
    """ImGui viewport panel: displays the render target and routes input."""

    def __init__(self, renderer, orchestrator):
        self.renderer = renderer
        self.orchestrator = orchestrator

        # Viewport state (read by Orchestrator for camera input + resize)
        self.viewport_focused: bool = False
        self.viewport_hovered: bool = False
        self.viewport_size: tuple[int, int] = (800, 600)
        self.viewport_mouse: tuple[float, float] = (0.0, 0.0)
        self.image_min: tuple[float, float] = (0.0, 0.0)

    # ── Event routing (called by UIBase callback hooks) ────────────

    def on_mouse_button(self, button: int, action: int, mods: int):
        if not self.viewport_hovered:
            return
        self.orchestrator.on_mouse_button(button, action, mods)

    def on_scroll(self, yoffset: float):
        if not self.viewport_hovered:
            return
        self.orchestrator.on_scroll(yoffset)

    # ── Per-frame imgui panel ──────────────────────────────────────

    def frame(self):
        imgui.begin("Viewport")
        self.viewport_focused = imgui.is_window_focused()
        avail = imgui.get_content_region_avail()
        self.viewport_size = (int(avail.x), int(avail.y))

        if self.renderer and self.viewport_size[0] > 0 and self.viewport_size[1] > 0:
            tex_id = self.renderer.camera.render_target.glo
            imgui.image(
                imgui.ImTextureRef(tex_id),
                imgui.ImVec2(avail.x, avail.y),
                imgui.ImVec2(0, 1),  # UV0: flip Y (OpenGL -> ImGui)
                imgui.ImVec2(1, 0),  # UV1
            )
            # Compute viewport-relative mouse position
            self.viewport_hovered = imgui.is_item_hovered()
            image_min = imgui.get_item_rect_min()
            self.image_min = (image_min.x, image_min.y)
            mouse_screen = imgui.get_mouse_pos()
            self.viewport_mouse = (
                mouse_screen.x - image_min.x,
                mouse_screen.y - image_min.y,
            )

            # Render text overlay labels (must happen inside imgui frame)
            orch = self.orchestrator
            if (orch._show_overlay_text
                    and orch._current_overlay_labels):
                orch.text_overlay.render(
                    orch._current_overlay_labels,
                    self.renderer.camera,
                    (float(orch.board.width), float(orch.board.height)),
                    self.image_min,
                    self.viewport_size,
                    text_growth=orch._text_growth,
                )
        else:
            self.viewport_hovered = False
        imgui.end()
