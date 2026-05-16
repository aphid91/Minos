"""Toolbar (Hotbar) window -- 10 quick-access recipe slots with hotkeys.

Displays a row of small buttons. Left-click or hotkey enters placement mode.
Right-click opens the recipe-selection window for rebinding.
"""

from imgui_bundle import imgui
from engine.player_state import PlayerState


class ToolbarWindow:
    """10-slot hotbar for quick recipe placement."""

    # Default slot -> recipe name mapping (resolved at init)
    DEFAULT_SLOT_NAMES = [
        "Belt",        # slot 0 (hotkey 1)
        "Bridge",      # slot 1 (hotkey 2)
        "Assembler",   # slot 2 (hotkey 3)
        "Pylon",       # slot 3 (hotkey 4)
        "Splitter",    # slot 4 (hotkey 5)
        "Drill",       # slot 5 (hotkey 6)
        "Lab",         # slot 6 (hotkey 7)
        None,          # slot 7 (hotkey 8)
        None,          # slot 8 (hotkey 9)
        None,          # slot 9 (hotkey 0)
    ]

    def __init__(self, player_state: PlayerState, orchestrator):
        self.player_state = player_state
        self.orchestrator = orchestrator
        self.slots: list[int | None] = [None] * 10
        self._init_default_bindings()

    def _init_default_bindings(self):
        """Match DEFAULT_SLOT_NAMES to actual starting recipe IDs."""
        for i, name in enumerate(self.DEFAULT_SLOT_NAMES):
            if name is None:
                continue
            for recipe in self.player_state.recipes.values():
                if (recipe.name == name
                        and recipe.tier == 0
                        and recipe.parent_id is None):
                    self.slots[i] = recipe.id
                    break

    def activate_slot(self, slot_index: int):
        """Enter placement mode for the recipe in the given slot."""
        if slot_index < 0 or slot_index >= 10:
            return
        recipe_id = self.slots[slot_index]
        if recipe_id is None:
            return
        if not self.player_state.can_place(recipe_id):
            return
        self.orchestrator.enter_place_mode(recipe_id)

    def bind_slot(self, slot_index: int, recipe_id: int | None):
        """Assign a recipe to a toolbar slot."""
        if 0 <= slot_index < 10:
            self.slots[slot_index] = recipe_id

    def frame(self):
        """Draw the toolbar as a horizontal row of small buttons."""
        imgui.begin("Toolbar", flags=imgui.WindowFlags_.no_title_bar)

        for i in range(10):
            hotkey_label = str((i + 1) % 10)  # 1,2,...,9,0
            recipe_id = self.slots[i]

            if recipe_id is not None:
                recipe = self.player_state.recipes.get(recipe_id)
                if recipe:
                    count = self.player_state.inventory.get(recipe_id, 0)
                    label = f"{hotkey_label}:{recipe.name}\n{count}x"
                else:
                    label = f"{hotkey_label}:---"
            else:
                label = f"{hotkey_label}:---"

            if imgui.button(f"{label}##{i}_toolbar", imgui.ImVec2(60, 40)):
                self.activate_slot(i)

            if imgui.is_item_clicked(imgui.MouseButton_.right):
                self.orchestrator.open_recipe_selection("toolbar", slot_index=i)

            if i < 9:
                imgui.same_line()

        imgui.end()
