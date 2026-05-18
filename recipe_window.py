"""Recipe window -- browse all available recipes and their stats.

Shows name, type, tier, speed, productivity, species, research progress,
and "Generate Challenge" button when research points are available.
"""

from imgui_bundle import imgui
from engine.player_state import PlayerState
from engine.entity_type import EntityType
from tier_colors import tier_color


class RecipeWindow:
    """ImGui panel showing recipe details, grouped by entity type."""

    def __init__(self, player_state: PlayerState, orchestrator=None):
        self.player_state = player_state
        self.orchestrator = orchestrator

    def frame(self):
        imgui.begin("Recipes")

        for etype in EntityType:
            recipes = self.player_state.recipes_of_type(etype)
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

                    species_names = ", ".join(mt.species.name for mt in recipe.minos)
                    imgui.text(f"{recipe.name} (Tier {recipe.tier})")
                    imgui.text(f"  Species: {species_names}")
                    imgui.text(f"  Speed: {recipe.speed:.2f}  "
                               f"Productivity: {recipe.productivity:.1f}")
                    imgui.text(f"  Minos: {len(recipe.minos)}")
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
