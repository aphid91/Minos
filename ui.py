"""ImGui + GLFW integration for Minos.

Pure plumbing layer: creates the imgui context, sets up the glfw_backend
renderer, wires GLFW callbacks, and enables docking.  App-specific windows
(viewport, board info, future inventory, etc.) are drawn by their own modules;
this file just provides the frame lifecycle and callback routing.
"""

import glfw
from imgui_bundle import imgui
from imgui_bundle.python_backends import glfw_backend

from engine.cargo import CargoType
from engine.entity_type import EntityType
from engine.species import SPECIES_BY_ID
from engine.challenge import is_challenge_solved
from engine.test_challenges import ALL_TEST_CHALLENGES


class UIBase:
    """Minimal imgui/glfw integration — routes events, owns no app state."""

    def __init__(self, window):
        self.window = window
        self.board = None              # set via bind()
        self.orchestrator = None       # set via bind()
        self.viewport = None           # set via bind()
        self.inventory_window = None   # set via bind()
        self.recipe_window = None      # set via bind()
        self.toolbar_window = None     # set via bind()
        self.recipe_selection = None   # set via bind()

        # ── ImGui context & renderer ──────────────────────────────
        imgui.create_context()
        self.imgui_renderer = glfw_backend.GlfwRenderer(window)

        io = imgui.get_io()
        io.config_flags |= imgui.ConfigFlags_.docking_enable
        io.fonts.add_font_default()

        # ── GLFW callbacks ────────────────────────────────────────
        # GlfwRenderer installs its own callbacks. We read them back,
        # then install wrappers that chain through imgui + our hooks.
        self._imgui_mouse_cb  = glfw.set_mouse_button_callback(window, None)
        self._imgui_cursor_cb = glfw.set_cursor_pos_callback(window, None)
        self._imgui_scroll_cb = glfw.set_scroll_callback(window, None)
        self._imgui_key_cb    = glfw.set_key_callback(window, None)
        self._imgui_char_cb   = glfw.set_char_callback(window, None)

        glfw.set_mouse_button_callback(window, self._on_mouse_button)
        glfw.set_cursor_pos_callback(window, self._on_cursor_pos)
        glfw.set_scroll_callback(window, self._on_scroll)
        glfw.set_key_callback(window, self._on_key)
        glfw.set_char_callback(window, self._on_char)
        glfw.set_framebuffer_size_callback(window, self._on_framebuffer_size)

    # ── Callback wrappers ─────────────────────────────────────────

    def _on_mouse_button(self, window, button, action, mods):
        if self._imgui_mouse_cb:
            self._imgui_mouse_cb(window, button, action, mods)
        self.on_mouse_button(window, button, action, mods)

    def _on_cursor_pos(self, window, xpos, ypos):
        if self._imgui_cursor_cb:
            self._imgui_cursor_cb(window, xpos, ypos)

    def _on_scroll(self, window, xoffset, yoffset):
        if self._imgui_scroll_cb:
            self._imgui_scroll_cb(window, xoffset, yoffset)
        self.on_scroll(window, xoffset, yoffset)

    def _on_key(self, window, key, scancode, action, mods):
        if self._imgui_key_cb:
            self._imgui_key_cb(window, key, scancode, action, mods)
        self.on_key(window, key, scancode, action, mods)

    def _on_char(self, window, char):
        if self._imgui_char_cb:
            self._imgui_char_cb(window, char)

    def _on_framebuffer_size(self, window, width, height):
        pass

    # ── App binding ───────────────────────────────────────────────

    def bind(self, board, orchestrator=None, viewport=None,
             inventory_window=None, recipe_window=None,
             toolbar_window=None, recipe_selection=None):
        """Store references needed for rendering and event routing."""
        self.board = board
        self.orchestrator = orchestrator
        self.viewport = viewport
        self.inventory_window = inventory_window
        self.recipe_window = recipe_window
        self.toolbar_window = toolbar_window
        self.recipe_selection = recipe_selection

    # ── Event routing ─────────────────────────────────────────────

    def on_mouse_button(self, window, button, action, mods):
        import glfw as _glfw
        # If recipe-selection is open and click is outside it, close and swallow
        if (self.recipe_selection
                and self.recipe_selection.is_open
                and action == _glfw.PRESS
                and not self.recipe_selection._hovered):
            self.recipe_selection.close()
            return
        # Route to viewport (which checks viewport_hovered internally)
        if self.viewport:
            self.viewport.on_mouse_button(button, action, mods)

    def on_scroll(self, window, xoffset, yoffset):
        # Route to viewport (which checks viewport_hovered internally)
        if self.viewport:
            self.viewport.on_scroll(yoffset)

    def on_key(self, window, key, scancode, action, mods):
        if imgui.get_io().want_capture_keyboard:
            return
        if self.orchestrator:
            self.orchestrator.on_key(key, action, mods)

    # ── Frame helpers ─────────────────────────────────────────────

    def _begin_frame(self):
        self.imgui_renderer.process_inputs()
        imgui.new_frame()

    def _end_frame(self):
        imgui.render()
        self.imgui_renderer.render(imgui.get_draw_data())

    def frame(self):
        self._begin_frame()
        imgui.dock_space_over_viewport()

        # ── Viewport panel (delegated) ────────────────────────────
        if self.viewport:
            self.viewport.frame()

        # ── Board Info panel ──────────────────────────────────────
        imgui.begin("Board Info")
        if self.orchestrator:
            orch = self.orchestrator
            board = orch.board

            # ── Save / Load ───────────────────────────────────────
            if imgui.button("Save (Ctrl+S)"):
                orch.save()
            imgui.same_line()
            if imgui.button("Load (Ctrl+L)"):
                orch.load()
            imgui.separator()

            # ── Mode switch buttons ──────────────────────────────
            if orch.board_mode == "game":
                if imgui.button("Switch to Research"):
                    # Resume existing challenge if one is active;
                    # otherwise fall back to default test challenge.
                    if orch._active_challenge is not None:
                        orch.switch_to_research(orch._active_challenge)
                    else:
                        _name, factory = ALL_TEST_CHALLENGES[0]
                        orch.switch_to_research(factory())
            else:
                if imgui.button("Switch to Game"):
                    orch.switch_to_game()
            imgui.separator()

            # ── Board stats ──────────────────────────────────────
            imgui.text(f"Board: {board.width} x {board.height}")
            imgui.text(f"Minos placed: {len(board._minos)}")
            imgui.separator()
            # ── Overlay toggles ──────────────────────────────────
            imgui.separator()
            imgui.text("Overlay")
            _, orch._show_overlay_circles = imgui.checkbox(
                "Shader Circles", orch._show_overlay_circles)
            _, orch._show_overlay_text = imgui.checkbox(
                "Text Labels", orch._show_overlay_text)
            _, orch._text_growth = imgui.checkbox(
                "Text Growth", orch._text_growth)
            _, orch._show_cargo = imgui.checkbox(
                "Cargo Display", orch._show_cargo)
            changed, new_val = imgui.checkbox(
                "Entity Type Colors", orch.entity_board.entity_type_colors)
            if changed:
                orch._game_entity_board.entity_type_colors = new_val
                orch._research_entity_board.entity_type_colors = new_val
                orch._game_entity_board.recolor_all()
                orch._research_entity_board.recolor_all()
            ssaa_on = orch.renderer.camera.ssaa_scale > 1
            changed, ssaa_on = imgui.checkbox("2x Supersample", ssaa_on)
            if changed:
                cam = orch.renderer.camera
                cam.ssaa_scale = 2 if ssaa_on else 1
                cam.resize(cam.display_dimensions)

            if orch.board_mode == "game":
                self._draw_game_panels(orch)
            else:
                self._draw_research_panels(orch)

        else:
            imgui.text("No board loaded.")
        imgui.end()

        # ── Inventory and Recipe panels (game mode only) ─────────
        if self.orchestrator and self.orchestrator.board_mode == "game":
            if self.inventory_window:
                self.inventory_window.frame()
            if self.recipe_window:
                self.recipe_window.frame()
            if self.toolbar_window:
                self.toolbar_window.frame()

        # ── Recipe-selection popup (any mode) ─────────────────
        if self.recipe_selection:
            self.recipe_selection.frame()

        self._end_frame()

    def _draw_game_panels(self, orch):
        """Draw game-mode-specific UI within the Board Info panel."""
        # ── Tick controls (Step 4) ──────────────────────────────
        imgui.separator()
        eb = orch.entity_board
        imgui.text(f"Tick: {eb.tick_count}")
        imgui.text(f"TPS: {orch.tps:.0f}")
        imgui.text(f"FPS: {orch.fps:.0f}")
        imgui.text(f"Entities: {len(eb._entities)}")
        if imgui.button("Step Tick"):
            orch.step_tick()
        if imgui.button("Play/Pause"):
            orch.paused = not orch.paused

        # ── Debug: Spawn Cargo (Step 5+) ─────────────────────
        selected = orch._selected_entities
        _logistics = {EntityType.BELT, EntityType.SPLITTER, EntityType.BRIDGE}
        empty_logistics = [e for e in selected.values()
                           if e.entity_type in _logistics
                           and e.cargo is None]
        if empty_logistics:
            imgui.separator()
            imgui.text("Spawn Cargo (debug)")
            for ct in CargoType:
                if imgui.button(f"{ct.name}##{ct.value}"):
                    empty_logistics[0].cargo = ct
                    break
                imgui.same_line()
            imgui.new_line()

        # ── Debug: Place Ore (Step 7) ─────────────────────────
        imgui.separator()
        imgui.text("Place Ore (debug)")
        if imgui.button("Randomize Ore"):
            orch._regenerate_ore()
        imgui.same_line()
        imgui.text(f"seed: {orch._ore_seed}")
        current_ore = orch._ore_place_type
        for ct in CargoType:
            if ct == CargoType.ELECTRON:
                continue
            is_active = (current_ore == ct)
            label = f"{'[' if is_active else ''}{ct.name}{']' if is_active else ''}##{ct.value}_ore"
            if imgui.button(label):
                orch._ore_place_type = None if is_active else ct
                break
            imgui.same_line()
        imgui.new_line()
        if current_ore is not None:
            imgui.text(f"Click grid to place {current_ore.name} ore")
            if imgui.button("Cancel Ore##cancel_ore"):
                orch._ore_place_type = None

        # ── Tick speed slider ─────────────────────────────────
        imgui.separator()
        changed, val = imgui.slider_int("Ticks/Frame", orch.ticks_per_frame, 1, 20)
        if changed:
            orch.ticks_per_frame = val

        # ── Assembler configuration (Step 9) ──────────────────
        selected = orch._selected_entities
        assemblers = [e for e in selected.values()
                      if e.entity_type == EntityType.ASSEMBLER]
        if len(assemblers) == 1:
            asm = assemblers[0]
            imgui.separator()
            imgui.text("Assembler Configuration")

            if asm.state and asm.state.target_recipe_id is not None:
                target = orch.player_state.recipes.get(
                    asm.state.target_recipe_id)
                if target:
                    imgui.text(f"Producing: {target.name}")
                    if asm.state.work_remaining > 0:
                        imgui.text(f"  Working: {asm.state.work_remaining} ticks left")
                    for ct_val, count in sorted(asm.state.remaining_cost.items()):
                        if count > 0:
                            imgui.text(f"  {CargoType(ct_val).name}: {count}")
                else:
                    imgui.text("Producing: (unknown recipe)")
            else:
                imgui.text("No recipe assigned")

            imgui.text("Assign recipe:")
            for recipe in orch.player_state.recipes.values():
                label = f"{recipe.name} (T{recipe.tier})##{recipe.id}_asm"
                if imgui.button(label):
                    orch.assign_assembler_recipe(asm, recipe.id)
                imgui.same_line()
            imgui.new_line()

        # ── Lab status (Step 10) ──────────────────
        labs = [e for e in selected.values()
                if e.entity_type == EntityType.LAB]
        if len(labs) == 1:
            lab = labs[0]
            imgui.separator()
            imgui.text("Lab")
            if lab.state is None or lab.state.work_remaining == 0:
                status = "Ready"
            else:
                status = f"Working ({lab.state.work_remaining} ticks left)"
            imgui.text(f"Status: {status}")

    def _draw_research_panels(self, orch):
        """Draw research-mode-specific UI within the Board Info panel."""
        imgui.separator()
        imgui.text("Research Mode")

        # ── I/O pick mode instructions ────────────────────────
        if orch.mode == "io_pick":
            imgui.separator()
            imgui.text_colored(imgui.ImVec4(1, 1, 0, 1), "I/O Port Picking")
            remaining = orch._io_pick_needed_outputs - len(orch._io_pick_outputs)
            if remaining > 0:
                imgui.text(f"Click {remaining} cell(s) to set OUTPUT(s)")
            for i, out in enumerate(orch._io_pick_outputs):
                imgui.text(f"Output {i+1}: {out}")
            imgui.text("Right-click or Escape to cancel")
            return  # Don't show other research UI during I/O picking

        # ── Challenge selector (test/debug) ───────────────────
        imgui.text("Test Challenges:")
        for name, factory in ALL_TEST_CHALLENGES:
            if imgui.button(f"{name}##challenge"):
                orch._research_parent_recipe = None
                orch.clear_research_board()
                orch._active_challenge = factory()
            imgui.same_line()
        imgui.new_line()

        # ── Active challenge info ────────────────────────────
        challenge = orch._active_challenge
        if challenge is not None:
            imgui.separator()

            # Show parent recipe info if this is a real challenge
            if orch._research_parent_recipe is not None:
                parent = orch._research_parent_recipe
                imgui.text(f"Upgrading: {parent.name} (Tier {parent.tier})")

            imgui.text("Constraints:")
            for src_id, demands in challenge.constraints.items():
                src = SPECIES_BY_ID.get(src_id)
                src_name = src.name if src else "?"
                for tgt_id, count in demands.items():
                    tgt = SPECIES_BY_ID.get(tgt_id)
                    tgt_name = tgt.name if tgt else "?"
                    imgui.text(f"  {src_name} needs {count}x {tgt_name}")

            # ── Solved status ────────────────────────────────
            board = orch.board
            if len(board._minos) > 0:
                if is_challenge_solved(challenge, board):
                    imgui.text_colored(imgui.ImVec4(0, 1, 0, 1), "SOLVED!")
                    # Complete & Mint button (only for real challenges)
                    if orch._research_parent_recipe is not None:
                        if imgui.button("Complete & Mint"):
                            orch.complete_challenge()
                else:
                    imgui.text_colored(imgui.ImVec4(1, 0.5, 0, 1), "Not yet solved")

            # ── Species palette ──────────────────────────────
            imgui.separator()
            imgui.text("Palette:")
            for species_id in sorted(challenge.palette_species):
                species = SPECIES_BY_ID.get(species_id)
                if species is None:
                    continue
                if imgui.button(f"{species.name}##{species.id}_palette"):
                    orch.enter_research_place_mode(species)
                imgui.same_line()
            imgui.new_line()

            # ── Clear board button ───────────────────────────
            imgui.separator()
            if imgui.button("Clear Board"):
                orch.clear_research_board()

            # ── Abandon button (only for real challenges) ────
            if orch._research_parent_recipe is not None:
                if imgui.button("Abandon Challenge"):
                    orch.abandon_challenge()

    # ── Cleanup ───────────────────────────────────────────────────

    def cleanup(self):
        self.imgui_renderer.shutdown()
        imgui.destroy_context()
