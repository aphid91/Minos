"""Recipe window -- browse all available recipes and their stats.

Step 3 minimal version: name, type, tier, speed, productivity, mino species.
Research progress, challenge buttons, recipe assignment -- all future steps.
"""

from imgui_bundle import imgui
from engine.player_state import PlayerState
from engine.entity_type import EntityType


class RecipeWindow:
    """ImGui panel showing recipe details, grouped by entity type."""

    def __init__(self, player_state: PlayerState):
        self.player_state = player_state

    def frame(self):
        imgui.begin("Recipes")

        for etype in EntityType:
            recipes = self.player_state.recipes_of_type(etype)
            if not recipes:
                continue

            if imgui.collapsing_header(etype.name.capitalize(),
                                       imgui.TreeNodeFlags_.default_open):
                for recipe in recipes:
                    species_names = ", ".join(mt.species.name for mt in recipe.minos)
                    imgui.text(f"{recipe.name} (Tier {recipe.tier})")
                    imgui.text(f"  Species: {species_names}")
                    imgui.text(f"  Speed: {recipe.speed:.2f}  "
                               f"Productivity: {recipe.productivity:.1f}")
                    imgui.text(f"  Minos: {len(recipe.minos)}")
                    imgui.separator()

        imgui.end()
