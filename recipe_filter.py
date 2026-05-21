"""Shared recipe filter UI -- species toggle buttons + tier radio buttons.

Reusable component for recipe_window, inventory_window, and
recipe_selection_window (all 3 modes).  Defined once, used everywhere (DRY).
"""

import colorsys
from imgui_bundle import imgui
from engine.species import ALL_SPECIES
from engine.recipe import Recipe


class RecipeFilter:
    """Two-row filter: species toggles + tier radio buttons."""

    def __init__(self):
        self.selected_species: set[int] = set()  # species IDs currently toggled on
        self.min_tier: int = 0  # 0 = show all, N = hide recipes with tier < N

    def draw(self, uid_suffix: str = ""):
        """Render the filter UI.  Call before the recipe list.

        uid_suffix: appended to imgui IDs to avoid collisions when
                    multiple filters exist in different windows.
        """
        # --- Row 1: species filter ---
        if imgui.small_button(f"Reset##{uid_suffix}_reset"):
            self.selected_species.clear()
            self.min_tier = 0

        for sp in ALL_SPECIES:
            imgui.same_line()
            is_active = sp.id in self.selected_species

            if is_active:
                r, g, b = colorsys.hsv_to_rgb(sp.hue, 0.35, 1.0)
            else:
                r, g, b = colorsys.hsv_to_rgb(sp.hue, 0.8, 0.45)

            imgui.push_style_color(imgui.Col_.button,
                                   imgui.ImVec4(r, g, b, 1.0))
            hover_r = min(r * 1.3, 1.0)
            hover_g = min(g * 1.3, 1.0)
            hover_b = min(b * 1.3, 1.0)
            imgui.push_style_color(imgui.Col_.button_hovered,
                                   imgui.ImVec4(hover_r, hover_g, hover_b, 1.0))
            imgui.push_style_color(imgui.Col_.button_active,
                                   imgui.ImVec4(r * 0.8, g * 0.8, b * 0.8, 1.0))

            if imgui.small_button(f"{sp.name}##{uid_suffix}_{sp.id}"):
                if is_active:
                    self.selected_species.discard(sp.id)
                else:
                    self.selected_species.add(sp.id)

            imgui.pop_style_color(3)

        # --- Row 2: tier filter (radio buttons) ---
        imgui.text("Tier>=")
        for t in range(6):  # 0..5
            imgui.same_line()
            is_selected = (self.min_tier == t)
            if is_selected:
                imgui.push_style_color(imgui.Col_.button,
                                       imgui.ImVec4(0.35, 0.55, 0.95, 1.0))
            if imgui.small_button(f"{t}##{uid_suffix}_tier{t}"):
                self.min_tier = t
            if is_selected:
                imgui.pop_style_color(1)

    def passes(self, recipe: Recipe) -> bool:
        """Return True if the recipe passes both species and tier filters."""
        if recipe.tier < self.min_tier:
            return False

        if self.selected_species:
            recipe_species = {mt.species.id for mt in recipe.minos}
            if not self.selected_species.issubset(recipe_species):
                return False

        return True
