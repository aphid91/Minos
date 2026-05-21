"""Recipe window -- browse all available recipes and their stats.

Shows name, type, tier, speed, productivity, cost (colored), research
progress, and "Generate Challenge" button when research points are available.
"""

import colorsys
import math
from imgui_bundle import imgui
from engine.player_state import PlayerState
from engine.entity_type import EntityType
from engine.schedule import GLOBAL_COST_MODS
from engine.species import SPECIES_BY_NAME
from tier_colors import tier_color
from recipe_filter import RecipeFilter


class RecipeWindow:
    """ImGui panel showing recipe details, grouped by entity type."""

    def __init__(self, player_state: PlayerState, orchestrator=None):
        self.player_state = player_state
        self.orchestrator = orchestrator
        self._filter = RecipeFilter()

    def frame(self):
        imgui.begin("Recipes")

        self._filter.draw("rbrowse")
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
                    # Tier-colored background tint
                    r, g, b, a = tier_color(recipe.tier)
                    draw_list = imgui.get_window_draw_list()
                    start_pos = imgui.get_cursor_screen_pos()
                    content_w = imgui.get_content_region_avail().x

                    imgui.text(f"{recipe.name} (Tier {recipe.tier})")
                    imgui.text(f"  Speed: {recipe.speed:.2f}  "
                               f"Productivity: {recipe.productivity:.1f}")
                    # Colored cost breakdown (with GLOBAL_COST_MODS applied, productivity=1)
                    ore_mult, electron_mult, time_mult = GLOBAL_COST_MODS[int(recipe.entity_type)]
                    imgui.text("  Cost: ")
                    first = True
                    for k, v in recipe.cost.items():
                        if k == "electron":
                            continue
                        if not first:
                            imgui.same_line(0, 0)
                            imgui.text("  ")
                        first = False
                        imgui.same_line(0, 0)
                        sp = SPECIES_BY_NAME.get(k)
                        if sp:
                            cr, cg, cb = colorsys.hsv_to_rgb(sp.hue, 0.8, 1.0)
                        else:
                            cr, cg, cb = 1.0, 1.0, 1.0
                        imgui.same_line(0, 0)
                        imgui.text_colored(imgui.ImVec4(cr, cg, cb, 1),
                                           str(math.ceil(v * ore_mult)))
                    electrons = recipe.cost.get("electron", 0)
                    if electrons:
                        if not first:
                            imgui.same_line(0, 0)
                            imgui.text("  ")
                        imgui.same_line(0, 0)
                        imgui.text_colored(imgui.ImVec4(1, 1, 1, 1),
                                           str(math.ceil(electrons * electron_mult)))
                    if recipe.time_cost:
                        imgui.same_line(0, 0)
                        imgui.text("  ")
                        imgui.same_line(0, 0)
                        imgui.text_colored(imgui.ImVec4(0.6, 0.4, 0.2, 1),
                                           str(math.ceil(recipe.time_cost * time_mult)))
                    # Research progress (Step 10)
                    rs = self.player_state.research.get(recipe.id)
                    if rs:
                        fraction = rs.progress / rs.threshold if rs.threshold > 0 else 0.0
                        imgui.progress_bar(fraction,
                            imgui.ImVec2(-1, 0),
                            f"Research: {rs.progress}/{rs.threshold}")
                        imgui.text(f"  Research Points: {rs.points}")
                        # Generate Challenge button (Step 12)
                        if rs.points > 0 and self.orchestrator is not None:
                            if imgui.button(f"Generate Challenge##{recipe.id}_gen"):
                                self.orchestrator.spend_research_point(recipe.id)

                    end_pos = imgui.get_cursor_screen_pos()
                    col = imgui.color_convert_float4_to_u32(
                        imgui.ImVec4(r, g, b, a))
                    draw_list.add_rect_filled(
                        imgui.ImVec2(start_pos.x, start_pos.y),
                        imgui.ImVec2(start_pos.x + content_w, end_pos.y),
                        col)
                    imgui.separator()

        imgui.end()
