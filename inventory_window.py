"""Inventory window -- shows placeable recipes, clicking enters placement mode.

Follows the viewport.py pattern: owns its imgui panel, routes actions
to the orchestrator.
"""

from imgui_bundle import imgui
from engine.player_state import PlayerState
from engine.entity_type import EntityType


class InventoryWindow:
    """ImGui panel listing the player's inventory, grouped by entity type."""

    def __init__(self, player_state: PlayerState, orchestrator):
        self.player_state = player_state
        self.orchestrator = orchestrator

    def frame(self):
        imgui.begin("Inventory")

        for etype in EntityType:
            recipes = self.player_state.recipes_of_type(etype)
            if not recipes:
                continue

            if imgui.collapsing_header(etype.name.capitalize(),
                                       imgui.TreeNodeFlags_.default_open):
                for recipe in recipes:
                    count = self.player_state.inventory.get(recipe.id, 0)
                    species_names = ", ".join(mt.species.name for mt in recipe.minos)
                    label = f"{recipe.name} ({species_names}) x{count}"

                    if count > 0:
                        if imgui.button(f"{label}##{recipe.id}"):
                            self.orchestrator.enter_place_mode(recipe.id)
                    else:
                        imgui.text_disabled(label)

        imgui.end()
