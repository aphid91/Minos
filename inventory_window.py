"""Inventory window -- shows placeable recipes, clicking enters placement mode.

Follows the viewport.py pattern: owns its imgui panel, routes actions
to the orchestrator.
"""

from imgui_bundle import imgui
from engine.player_state import PlayerState
from engine.entity_type import EntityType
from tier_colors import tier_color
from recipe_filter import RecipeFilter


class InventoryWindow:
    """ImGui panel listing the player's inventory, grouped by entity type."""

    def __init__(self, player_state: PlayerState, orchestrator):
        self.player_state = player_state
        self.orchestrator = orchestrator
        self._filter = RecipeFilter()

    def frame(self):
        imgui.begin("Inventory")

        self._filter.draw("inv")
        imgui.separator()

        for etype in EntityType:
            recipes = self.player_state.recipes_of_type(etype)
            if not recipes:
                continue

            recipes = [r for r in recipes if self._filter.passes(r)]
            if not recipes:
                continue

            if imgui.collapsing_header(etype.name.capitalize(),
                                       imgui.TreeNodeFlags_.default_open):
                for recipe in recipes:
                    count = self.player_state.inventory.get(recipe.id, 0)
                    species_names = ", ".join(mt.species.name for mt in recipe.minos)
                    label = f"{recipe.name} ({species_names}) x{count}"

                    r, g, b, a = tier_color(recipe.tier)
                    draw_list = imgui.get_window_draw_list()
                    start_pos = imgui.get_cursor_screen_pos()
                    content_w = imgui.get_content_region_avail().x

                    if count > 0:
                        if imgui.button(f"{label}##{recipe.id}"):
                            self.orchestrator.enter_place_mode(recipe.id)
                    else:
                        imgui.text_disabled(label)

                    end_pos = imgui.get_cursor_screen_pos()
                    col = imgui.color_convert_float4_to_u32(
                        imgui.ImVec4(r, g, b, a))
                    draw_list.add_rect_filled(
                        imgui.ImVec2(start_pos.x, start_pos.y),
                        imgui.ImVec2(start_pos.x + content_w, end_pos.y),
                        col)

        imgui.end()
