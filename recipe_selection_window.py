"""Recipe-Selection Window -- shared popup for choosing recipes in various contexts.

Modes:
- "toolbar": Binding a recipe to a toolbar slot (left-click binds and closes)
- "assembler": Assigning a recipe to an assembler (left-click assigns and closes)
- "browse": E-key browsing (left-click enters place mode, right-click opens context menu)
"""

from imgui_bundle import imgui
from engine.player_state import PlayerState
from engine.entity_type import EntityType
from engine.recipe import Recipe
from engine.cargo import CargoType
from engine.machine_restrictions import is_recipe_legal
from tier_colors import tier_color


class RecipeSelectionWindow:
    """Context-sensitive recipe selection window."""

    def __init__(self, player_state: PlayerState, orchestrator):
        self.player_state = player_state
        self.orchestrator = orchestrator

        self.is_open: bool = False
        self.mode: str = "browse"  # "toolbar" | "assembler" | "browse"

        # Context data
        self._toolbar_slot: int | None = None
        self._assembler_entity = None
        self._context_recipe_id: int | None = None
        self._set_position: bool = False  # position window at mouse on next frame
        self._hovered: bool = False  # was the window hovered last frame

        # Rename modal state
        self._rename_recipe_id: int | None = None
        self._rename_buffer: str = ""
        self._open_rename_modal: bool = False

        # Delete confirmation modal state
        self._delete_recipe_id: int | None = None
        self._open_delete_modal: bool = False

        # Tier filter
        self._hide_below: int = -1  # -1 = show all, 0 = hide tier 0, 1 = hide 0-1

    def open(self, mode: str, **kwargs):
        """Open the window in a specific mode with context data."""
        self.is_open = True
        self.mode = mode
        self._toolbar_slot = kwargs.get("slot_index")
        self._assembler_entity = kwargs.get("assembler_entity")
        self._context_recipe_id = None
        self._set_position = True

    def close(self):
        """Close the window without action."""
        self.is_open = False
        self._toolbar_slot = None
        self._assembler_entity = None
        self._context_recipe_id = None

    def toggle(self):
        """Toggle open/close (for E-key behavior)."""
        if self.is_open:
            self.close()
        else:
            self.open("browse")

    def _is_starting_recipe(self, recipe: Recipe) -> bool:
        """True if the recipe is one of the 7 immutable starting recipes."""
        return recipe.tier == 0 and recipe.parent_id is None

    def _on_left_click(self, recipe: Recipe):
        """Handle left-click on a recipe entry based on current mode."""
        if self.mode == "toolbar":
            toolbar = self.orchestrator.toolbar_window
            if toolbar and self._toolbar_slot is not None:
                toolbar.bind_slot(self._toolbar_slot, recipe.id)
            self.close()

        elif self.mode == "assembler":
            if self._assembler_entity is not None:
                self.orchestrator.assign_assembler_recipe(
                    self._assembler_entity, recipe.id)
            self.close()

        elif self.mode == "browse":
            # Deselect all, delete remaining selection (returns to inventory)
            if self.orchestrator._selected_entities:
                self.orchestrator._deselect_all()
            if self.orchestrator._selected_entities:
                self.orchestrator._delete_selection()
            self.orchestrator.enter_place_mode(recipe.id)
            self.close()

    def _on_right_click(self, recipe: Recipe):
        """Handle right-click: open context menu (browse mode only)."""
        if self.mode == "browse":
            self._context_recipe_id = recipe.id
            imgui.open_popup(f"recipe_ctx##{recipe.id}")

    def _draw_context_menu(self, recipe: Recipe):
        """Draw the context menu popup for a recipe."""
        if imgui.begin_popup(f"recipe_ctx##{recipe.id}"):
            is_starting = self._is_starting_recipe(recipe)

            # Rename
            if is_starting:
                imgui.text_disabled("Rename (locked)")
            else:
                if imgui.selectable("Rename", False)[0]:
                    self._rename_recipe_id = recipe.id
                    self._rename_buffer = recipe.name
                    self._open_rename_modal = True

            # Delete
            if is_starting:
                imgui.text_disabled("Delete (locked)")
            else:
                if imgui.selectable("Delete", False)[0]:
                    self._delete_recipe_id = recipe.id
                    self._open_delete_modal = True

            imgui.separator()

            # Generate Challenge
            rs = self.player_state.research.get(recipe.id)
            if rs and rs.points > 0:
                if imgui.selectable(f"Generate Challenge ({rs.points} pts)", False)[0]:
                    self.orchestrator.spend_research_point(recipe.id)
            else:
                imgui.text_disabled("Generate Challenge (0 pts)")

            # Research status readout
            if rs:
                imgui.separator()
                fraction = rs.progress / rs.threshold if rs.threshold > 0 else 0.0
                imgui.progress_bar(fraction,
                    imgui.ImVec2(-1, 0),
                    f"{rs.progress}/{rs.threshold}")
                imgui.text(f"Points: {rs.points}")

            imgui.end_popup()

    def _draw_rename_modal(self):
        """Draw the rename recipe modal popup."""
        if self._rename_recipe_id is None:
            return
        if imgui.begin_popup_modal("Rename Recipe", None, imgui.WindowFlags_.always_auto_resize)[0]:
            recipe = self.player_state.recipes.get(self._rename_recipe_id)
            if recipe is None:
                self._rename_recipe_id = None
                imgui.close_current_popup()
                imgui.end_popup()
                return

            imgui.text(f"Rename '{recipe.name}' to:")
            changed, self._rename_buffer = imgui.input_text(
                "##rename_input", self._rename_buffer, 256)

            # Focus the input on first appearance
            if imgui.is_window_appearing():
                imgui.set_keyboard_focus_here(-1)

            # OK / Cancel
            name_valid = len(self._rename_buffer.strip()) > 0
            if not name_valid:
                imgui.begin_disabled()
            if imgui.button("OK") or (imgui.is_key_pressed(imgui.Key.enter) and name_valid):
                self.player_state.rename_recipe(
                    self._rename_recipe_id, self._rename_buffer.strip())
                self._rename_recipe_id = None
                imgui.close_current_popup()
            if not name_valid:
                imgui.end_disabled()

            imgui.same_line()
            if imgui.button("Cancel") or imgui.is_key_pressed(imgui.Key.escape):
                self._rename_recipe_id = None
                imgui.close_current_popup()

            imgui.end_popup()

    def _draw_delete_confirm_modal(self):
        """Draw the delete confirmation modal popup."""
        if self._delete_recipe_id is None:
            return
        if imgui.begin_popup_modal("Delete Recipe?", None, imgui.WindowFlags_.always_auto_resize)[0]:
            recipe = self.player_state.recipes.get(self._delete_recipe_id)
            if recipe is None:
                self._delete_recipe_id = None
                imgui.close_current_popup()
                imgui.end_popup()
                return

            imgui.text(f"Permanently delete '{recipe.name}'?")
            count = self.player_state.inventory.get(self._delete_recipe_id, 0)
            if count > 0:
                imgui.text_colored(imgui.ImVec4(1, 0.8, 0.2, 1),
                                   f"Warning: {count} in inventory will be lost.")
            imgui.text("This cannot be undone.")
            imgui.separator()

            if imgui.button("Yes, Delete"):
                self.player_state.delete_recipe(self._delete_recipe_id)
                self._delete_recipe_id = None
                imgui.close_current_popup()

            imgui.same_line()
            if imgui.button("Cancel") or imgui.is_key_pressed(imgui.Key.escape):
                self._delete_recipe_id = None
                imgui.close_current_popup()

            imgui.end_popup()

    def _draw_recipe_entry(self, recipe: Recipe):
        """Draw a single recipe entry line."""
        count = self.player_state.inventory.get(recipe.id, 0)
        label = f"{count}x {recipe.name}##{recipe.id}_rsel"

        r, g, b, a = tier_color(recipe.tier)
        draw_list = imgui.get_window_draw_list()
        start_pos = imgui.get_cursor_screen_pos()
        content_w = imgui.get_content_region_avail().x

        clicked, _ = imgui.selectable(label, False)

        end_pos = imgui.get_cursor_screen_pos()
        col = imgui.color_convert_float4_to_u32(imgui.ImVec4(r, g, b, a))
        draw_list.add_rect_filled(
            imgui.ImVec2(start_pos.x, start_pos.y),
            imgui.ImVec2(start_pos.x + content_w, end_pos.y),
            col)

        if clicked:
            self._on_left_click(recipe)

        if imgui.is_item_clicked(imgui.MouseButton_.right):
            self._on_right_click(recipe)

        self._draw_context_menu(recipe)

    def _draw_assembler_status(self):
        """Draw assembler machine status when in assembler mode."""
        entity = self._assembler_entity
        if entity is None:
            return

        imgui.text("Machine Status")
        imgui.separator()

        # Current recipe
        if entity.state and entity.state.target_recipe_id is not None:
            target = self.player_state.recipes.get(entity.state.target_recipe_id)
            if target:
                imgui.text(f"Recipe: {target.name}")
            else:
                imgui.text("Recipe: (unknown)")

            # Working / waiting status
            if entity.state.work_remaining > 0:
                imgui.text_colored(imgui.ImVec4(1.0, 0.8, 0.2, 1.0),
                    f"Working: {entity.state.work_remaining}/{entity.state.work_duration} ticks left")
            else:
                # Check if all ingredients are gathered
                if (entity.state.remaining_cost
                        and all(v <= 0 for v in entity.state.remaining_cost.values())):
                    imgui.text_colored(imgui.ImVec4(0.5, 1.0, 0.5, 1.0),
                        "Ready to start work")
                else:
                    imgui.text("Waiting for ingredients")

            # Materials remaining
            if entity.state.remaining_cost:
                remaining = {ct: n for ct, n in entity.state.remaining_cost.items() if n > 0}
                if remaining:
                    imgui.text("Remaining:")
                    for ct_val, count in sorted(remaining.items()):
                        imgui.text(f"  {CargoType(ct_val).name}: {count}")
                else:
                    imgui.text("Materials: Complete")
        else:
            imgui.text("Recipe: None")

        imgui.text(f"Speed: {entity.speed:.4f}")
        imgui.text(f"Productivity: {entity.productivity:.1f}")
        imgui.separator()

    def frame(self):
        """Draw the recipe selection window if open."""
        if not self.is_open:
            return

        titles = {
            "toolbar": "Select Recipe (Toolbar)",
            "assembler": "Select Recipe (Assembler)",
            "browse": "Recipe Selection",
        }
        title = titles.get(self.mode, "Select Recipe")

        # Position window so bottom-left corner is at mouse cursor
        if self._set_position:
            mouse_pos = imgui.get_mouse_pos()
            imgui.set_next_window_pos(mouse_pos, imgui.Cond_.always,
                                      imgui.ImVec2(0, 1))
            self._set_position = False

        expanded, opened = imgui.begin(title, True, imgui.WindowFlags_.menu_bar)
        if not opened:
            self.close()
            imgui.end()
            return

        if imgui.begin_menu_bar():
            if imgui.begin_menu("Hide low tiers"):
                max_tier = max((r.tier for r in self.player_state.recipes.values()), default=0)
                if imgui.menu_item("(None)", "", self._hide_below == -1)[0]:
                    self._hide_below = -1
                for t in range(max_tier):
                    if imgui.menu_item(f"Tier {t}", "", self._hide_below == t)[0]:
                        self._hide_below = t
                imgui.end_menu()
            imgui.end_menu_bar()

        # Track whether this window or its child popups are hovered
        self._hovered = imgui.is_window_hovered(
            imgui.HoveredFlags_.root_and_child_windows
            | imgui.HoveredFlags_.allow_when_blocked_by_popup)

        # Assembler status panel (above recipe list)
        if self.mode == "assembler":
            self._draw_assembler_status()

        # Two-column layout
        if imgui.begin_table("recipe_cols", 2,
                             imgui.TableFlags_.borders_inner_v):
            imgui.table_setup_column("Transport")
            imgui.table_setup_column("Production")
            imgui.table_headers_row()

            # Left column: Belt, Bridge, Splitter, Pylon
            imgui.table_next_column()
            for etype in [EntityType.BELT, EntityType.BRIDGE,
                          EntityType.SPLITTER, EntityType.PYLON]:
                recipes = self.player_state.recipes_of_type(etype)
                if self._hide_below >= 0:
                    recipes = [r for r in recipes if r.tier > self._hide_below]
                if self.mode == "assembler" and self._assembler_entity is not None:
                    recipes = [r for r in recipes
                               if is_recipe_legal(self._assembler_entity, r)]
                if recipes:
                    imgui.text_disabled(f"-- {etype.name.capitalize()} --")
                    for recipe in sorted(recipes, key=lambda r: r.tier):
                        self._draw_recipe_entry(recipe)

            # Right column: Assembler, Drill, Lab
            imgui.table_next_column()
            for etype in [EntityType.ASSEMBLER, EntityType.DRILL, EntityType.LAB]:
                recipes = self.player_state.recipes_of_type(etype)
                if self._hide_below >= 0:
                    recipes = [r for r in recipes if r.tier > self._hide_below]
                if self.mode == "assembler" and self._assembler_entity is not None:
                    recipes = [r for r in recipes
                               if is_recipe_legal(self._assembler_entity, r)]
                if recipes:
                    imgui.text_disabled(f"-- {etype.name.capitalize()} --")
                    for recipe in sorted(recipes, key=lambda r: r.tier):
                        self._draw_recipe_entry(recipe)

            imgui.end_table()

        # Open modals if triggered from context menu
        if self._open_rename_modal:
            imgui.open_popup("Rename Recipe")
            self._open_rename_modal = False
        if self._open_delete_modal:
            imgui.open_popup("Delete Recipe?")
            self._open_delete_modal = False

        self._draw_rename_modal()
        self._draw_delete_confirm_modal()

        imgui.end()
