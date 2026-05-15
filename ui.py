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


class UIBase:
    """Minimal imgui/glfw integration — routes events, owns no app state."""

    def __init__(self, window):
        self.window = window
        self.board = None              # set via bind()
        self.orchestrator = None       # set via bind()
        self.viewport = None           # set via bind()
        self.inventory_window = None   # set via bind()
        self.recipe_window = None      # set via bind()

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
             inventory_window=None, recipe_window=None):
        """Store references needed for rendering and event routing."""
        self.board = board
        self.orchestrator = orchestrator
        self.viewport = viewport
        self.inventory_window = inventory_window
        self.recipe_window = recipe_window

    # ── Event routing ─────────────────────────────────────────────

    def on_mouse_button(self, window, button, action, mods):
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
        if self.board:
            imgui.text(f"Board: {self.board.width} x {self.board.height}")
            imgui.text(f"Minos placed: {len(self.board._minos)}")
            imgui.separator()
            for mino_id, mino in self.board._minos.items():
                neighbs = self.board.get_neighbs(mino_id)
                imgui.text(f"  Mino {mino_id}: {len(mino.shape)} cells, "
                           f"{len(neighbs)} neighbors")
        else:
            imgui.text("No board loaded.")
        # ── Tick controls (Step 4) ──────────────────────────────
        if self.orchestrator:
            imgui.separator()
            eb = self.orchestrator.entity_board
            imgui.text(f"Tick: {eb.tick_count}")
            imgui.text(f"Entities: {len(eb._entities)}")
            if imgui.button("Step Tick"):
                self.orchestrator.step_tick()

            # ── Debug: Spawn Cargo (Step 5+) ─────────────────────
            selected = self.orchestrator._selected_entities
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
            orch = self.orchestrator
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

            # ── Assembler configuration (Step 9) ──────────────────
            selected = self.orchestrator._selected_entities
            assemblers = [e for e in selected.values()
                          if e.entity_type == EntityType.ASSEMBLER]
            if len(assemblers) == 1:
                asm = assemblers[0]
                imgui.separator()
                imgui.text("Assembler Configuration")

                # Show current assignment and remaining cost
                if asm.state and asm.state.target_recipe_id is not None:
                    target = self.orchestrator.player_state.recipes.get(
                        asm.state.target_recipe_id)
                    if target:
                        imgui.text(f"Producing: {target.name}")
                        for ct_val, count in sorted(asm.state.remaining_cost.items()):
                            if count > 0:
                                imgui.text(f"  {CargoType(ct_val).name}: {count}")
                    else:
                        imgui.text("Producing: (unknown recipe)")
                else:
                    imgui.text("No recipe assigned")

                # Recipe selector
                imgui.text("Assign recipe:")
                for recipe in self.orchestrator.player_state.recipes.values():
                    label = f"{recipe.name} (T{recipe.tier})##{recipe.id}_asm"
                    if imgui.button(label):
                        self.orchestrator.assign_assembler_recipe(asm, recipe.id)
                    imgui.same_line()
                imgui.new_line()

            # ── Lab configuration (Step 10) ──────────────────
            labs = [e for e in selected.values()
                    if e.entity_type == EntityType.LAB]
            if len(labs) == 1:
                lab = labs[0]
                imgui.separator()
                imgui.text("Lab Configuration")

                # Show current assignment and status
                if lab.state and lab.state.target_recipe_id is not None:
                    target = self.orchestrator.player_state.recipes.get(
                        lab.state.target_recipe_id)
                    if target:
                        imgui.text(f"Researching: {target.name}")
                        status = "Idle" if lab.state.idle else "Active"
                        imgui.text(f"Status: {status}")

                        # Show research progress
                        rs = self.orchestrator.player_state.research.get(
                            lab.state.target_recipe_id)
                        if rs:
                            fraction = rs.progress / rs.threshold if rs.threshold > 0 else 0.0
                            imgui.progress_bar(fraction,
                                imgui.ImVec2(-1, 0),
                                f"{rs.progress}/{rs.threshold}")
                            imgui.text(f"Research Points: {rs.points}")
                    else:
                        imgui.text("Researching: (unknown recipe)")
                else:
                    imgui.text("No recipe assigned")

                # Recipe selector
                imgui.text("Assign recipe:")
                for recipe in self.orchestrator.player_state.recipes.values():
                    label = f"{recipe.name} (T{recipe.tier})##{recipe.id}_lab"
                    if imgui.button(label):
                        self.orchestrator.assign_lab_recipe(lab, recipe.id)
                    imgui.same_line()
                imgui.new_line()
        imgui.end()

        # ── Inventory panel ──────────────────────────────────────
        if self.inventory_window:
            self.inventory_window.frame()

        # ── Recipe panel ─────────────────────────────────────────
        if self.recipe_window:
            self.recipe_window.frame()

        self._end_frame()

    # ── Cleanup ───────────────────────────────────────────────────

    def cleanup(self):
        self.imgui_renderer.shutdown()
        imgui.destroy_context()
