"""Text overlay — renders text labels on the viewport using imgui drawlist.

Positioned in grid-cell space, transformed to screen via Camera.grid_to_screen().
Text scales with camera zoom for readability.
"""

from imgui_bundle import imgui


class TextOverlay:
    """Manages text labels rendered on top of the viewport."""

    def __init__(self):
        self.enabled: bool = True

    def render(self, labels, camera, canvas_size, viewport_image_min):
        """Draw text labels on the imgui foreground drawlist.

        Args:
            labels: list of (cell_x, cell_y, text, r, g, b) tuples.
                cell_x, cell_y: fractional grid-cell position.
                text: string to render (typically a single digit).
                r, g, b: text color (0-1 floats).
            camera: Camera instance (for grid_to_screen and zoom).
            canvas_size: (grid_width, grid_height) in cells.
            viewport_image_min: (px, py) top-left corner of viewport image
                in imgui screen space.
        """
        if not self.enabled or not labels:
            return

        draw_list = imgui.get_foreground_draw_list()
        vp_x, vp_y = viewport_image_min

        # Scale font with zoom, clamp to [8, 72]
        base_size = imgui.get_font_size()
        font_size = max(8.0, min(base_size * camera.zoom, 72.0))
        scale = font_size / base_size
        font = imgui.get_font()

        for cell_x, cell_y, text, r, g, b in labels:
            sx, sy = camera.grid_to_screen(cell_x, cell_y, canvas_size)
            abs_x = vp_x + sx
            abs_y = vp_y + sy

            color = imgui.color_convert_float4_to_u32(
                imgui.ImVec4(r, g, b, 1.0))

            # Center text on position (scale text_size by font ratio)
            text_size = imgui.calc_text_size(text)
            pos = imgui.ImVec2(abs_x - text_size.x * scale / 2.0,
                               abs_y - text_size.y * scale / 2.0)

            draw_list.add_text(font, font_size, pos, color, text)
