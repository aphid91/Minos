"""Save and load game state to/from JSON files.

Serializes the full game state: player recipes/inventory/research,
entity boards (game + research), ore, active challenge, ID providers,
and toolbar bindings.  Lives at project root alongside manager.py
because it orchestrates state across both the engine and UI layers.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from engine import (
    Transform, Mino, MinoBoard, SelectionBoard,
    Entity, EntityBoard, AssemblerState, LabState,
    EntityType, CargoType, SPECIES_BY_ID,
    Recipe, MinoTemplate, BeltExtras, SplitterExtras,
    BridgeExtras, SingleOutputExtras,
    PlayerState, ResearchState,
)
from engine.mino import id_provider
from engine.entity import entity_id_provider
from engine.challenge import Challenge
from engine.ore_gen import clear_ore
import engine.recipe as _recipe_module

SAVE_DIR = os.path.join(os.path.dirname(__file__), "saves")


# ═══════════════════════════════════════════════════════════════
#  Serialization helpers (Python objects -> JSON-safe dicts)
# ═══════════════════════════════════════════════════════════════

def _ser_transform(t: Transform) -> dict:
    return {"x": t.x, "y": t.y, "orientation": t.orientation}


def _ser_extras(extras) -> dict | None:
    if extras is None:
        return None
    if isinstance(extras, BeltExtras):
        return {"type": "belt", "output_offset": list(extras.output_offset)}
    if isinstance(extras, SplitterExtras):
        return {"type": "splitter",
                "output_offsets": [list(o) for o in extras.output_offsets]}
    if isinstance(extras, BridgeExtras):
        return {"type": "bridge", "output_offset": list(extras.output_offset)}
    if isinstance(extras, SingleOutputExtras):
        return {"type": "single_output",
                "output_offset": list(extras.output_offset)}
    return None


def _ser_mino_template(mt: MinoTemplate) -> dict:
    return {
        "species_id": mt.species.id if mt.species else None,
        "local_transform": _ser_transform(mt.local_transform),
    }


def _ser_recipe(recipe: Recipe) -> dict:
    # source_constraints has int keys; JSON will stringify them.
    sc = None
    if recipe.source_constraints is not None:
        sc = {str(k): {str(k2): v2 for k2, v2 in v.items()}
              for k, v in recipe.source_constraints.items()}
    return {
        "id": recipe.id,
        "name": recipe.name,
        "entity_type": int(recipe.entity_type),
        "tier": recipe.tier,
        "parent_id": recipe.parent_id,
        "minos": [_ser_mino_template(mt) for mt in recipe.minos],
        "cost": recipe.cost,
        "speed": recipe.speed,
        "productivity": recipe.productivity,
        "time_cost": recipe.time_cost,
        "extras": _ser_extras(recipe.extras),
        "source_constraints": sc,
    }


def _ser_research_state(rs: ResearchState) -> dict:
    return {"threshold": rs.threshold, "progress": rs.progress,
            "points": rs.points}


def _ser_player_state(ps: PlayerState) -> dict:
    return {
        "recipes": {str(rid): _ser_recipe(r)
                     for rid, r in ps.recipes.items()},
        "inventory": {str(rid): cnt
                      for rid, cnt in ps.inventory.items()},
        "research": {str(rid): _ser_research_state(rs)
                     for rid, rs in ps.research.items()},
    }


def _ser_mino(mino: Mino) -> dict:
    return {
        "id": mino._id,
        "species_id": mino.species.id if mino.species is not None else None,
        "transform": _ser_transform(mino.transform),
        "hue": mino.hue,
        "sated": mino.sated,
    }


def _ser_entity_state(state) -> dict | None:
    if state is None:
        return None
    if isinstance(state, AssemblerState):
        return {
            "type": "assembler",
            "target_recipe_id": state.target_recipe_id,
            "remaining_cost": {str(k): v
                               for k, v in state.remaining_cost.items()},
            "cost_template": {str(k): v
                              for k, v in state.cost_template.items()},
            "work_remaining": state.work_remaining,
            "work_duration": state.work_duration,
        }
    if isinstance(state, LabState):
        return {
            "type": "lab",
            "target_recipe_id": state.target_recipe_id,
            "work_remaining": state.work_remaining,
        }
    return None


def _ser_entity(entity: Entity) -> dict:
    return {
        "id": entity._id,
        "recipe_id": entity.recipe_id,
        "entity_type": (int(entity.entity_type)
                        if entity.entity_type is not None else None),
        "speed": entity.speed,
        "productivity": entity.productivity,
        "update_counter": entity.update_counter,
        "activation_count": entity.activation_count,
        "defunct": entity.defunct,
        "cargo": int(entity.cargo) if entity.cargo is not None else None,
        "extras": _ser_extras(entity.extras),
        "state": _ser_entity_state(entity.state),
        "minos": [_ser_mino(m) for m in entity.minos],
        "tier": entity.tier,
        "local_tick_count": entity.local_tick_count,
    }


def _ser_ore(mino_board: MinoBoard) -> list:
    return [[x, y, int(ct)] for (x, y), ct in mino_board._ore.items()]


def _ser_entity_board(eb: EntityBoard) -> dict:
    return {
        "tick_count": eb.tick_count,
        "board_size": eb.mino_board.width,
        "entities": [_ser_entity(e) for e in eb._entities.values()],
        "ore": _ser_ore(eb.mino_board),
    }


def _ser_challenge(ch) -> dict | None:
    if ch is None:
        return None
    return {
        "constraints": {str(k): {str(k2): v2 for k2, v2 in v.items()}
                        for k, v in ch.constraints.items()},
        "white_line_cells": ([list(c) for c in ch.white_line_cells]
                             if ch.white_line_cells else None),
        "parent_recipe_id": ch.parent_recipe_id,
        "palette_species": sorted(ch.palette_species),
    }


def _ser_id_provider(provider) -> dict:
    return {"next": provider._next, "free": list(provider._free)}


# ═══════════════════════════════════════════════════════════════
#  Deserialization helpers (JSON dicts -> Python objects)
# ═══════════════════════════════════════════════════════════════

def _de_transform(d: dict) -> Transform:
    return Transform(d["x"], d["y"], d["orientation"])


def _de_extras(d: dict | None):
    if d is None:
        return None
    t = d["type"]
    if t == "belt":
        return BeltExtras(output_offset=tuple(d["output_offset"]))
    if t == "splitter":
        return SplitterExtras(
            output_offsets=tuple(tuple(o) for o in d["output_offsets"]))
    if t == "bridge":
        return BridgeExtras(output_offset=tuple(d["output_offset"]))
    if t == "single_output":
        return SingleOutputExtras(output_offset=tuple(d["output_offset"]))
    return None


def _de_recipe(d: dict) -> Recipe:
    sc = None
    if d.get("source_constraints") is not None:
        sc = {int(k): {int(k2): v2 for k2, v2 in v.items()}
              for k, v in d["source_constraints"].items()}

    mino_templates = []
    for mt in d["minos"]:
        sid = mt["species_id"]
        species = SPECIES_BY_ID[sid] if sid is not None else None
        mino_templates.append(
            MinoTemplate(species=species,
                         local_transform=_de_transform(mt["local_transform"])))

    return Recipe(
        id=d["id"],
        name=d["name"],
        entity_type=EntityType(d["entity_type"]),
        tier=d["tier"],
        parent_id=d["parent_id"],
        minos=tuple(mino_templates),
        cost=d["cost"],
        speed=d["speed"],
        productivity=d["productivity"],
        time_cost=d.get("time_cost", 0),
        extras=_de_extras(d.get("extras")),
        source_constraints=sc,
    )


def _de_mino(d: dict) -> Mino:
    species_id = d["species_id"]
    transform = _de_transform(d["transform"])
    if species_id is not None:
        mino = Mino(SPECIES_BY_ID[species_id], transform)
    else:
        # White-line mino (species=None)
        mino = Mino([(0, 0)], transform)
        mino.hue = d["hue"]
    mino._id = d["id"]  # override auto-assigned ID
    mino.sated = d["sated"]
    return mino


def _de_entity_state(d: dict | None):
    if d is None:
        return None
    if d["type"] == "assembler":
        return AssemblerState(
            target_recipe_id=d["target_recipe_id"],
            remaining_cost={int(k): v
                            for k, v in d["remaining_cost"].items()},
            cost_template={int(k): v
                           for k, v in d["cost_template"].items()},
            work_remaining=d.get("work_remaining", 0),
            work_duration=d.get("work_duration", 0),
        )
    if d["type"] == "lab":
        return LabState(target_recipe_id=d["target_recipe_id"],
                        work_remaining=d.get("work_remaining", 0))
    return None


def _de_entity(d: dict) -> Entity:
    minos = [_de_mino(m) for m in d["minos"]]
    entity = Entity(
        minos=minos,
        recipe_id=d["recipe_id"],
        entity_type=(EntityType(d["entity_type"])
                     if d["entity_type"] is not None else None),
        speed=d["speed"],
        productivity=d["productivity"],
        defunct=d["defunct"],
        cargo=(CargoType(d["cargo"]) if d["cargo"] is not None else None),
        extras=_de_extras(d.get("extras")),
        state=_de_entity_state(d.get("state")),
        tier=d.get("tier", 0),
    )
    entity._id = d["id"]  # override auto-assigned ID
    entity.update_counter = d["update_counter"]
    entity.activation_count = d["activation_count"]
    entity.local_tick_count = d.get("local_tick_count", 0)
    return entity


def _de_challenge(d: dict | None) -> Challenge | None:
    if d is None:
        return None
    return Challenge(
        constraints={int(k): {int(k2): v2 for k2, v2 in v.items()}
                     for k, v in d["constraints"].items()},
        white_line_cells=(tuple(tuple(c) for c in d["white_line_cells"])
                          if d["white_line_cells"] else None),
        parent_recipe_id=d["parent_recipe_id"],
        palette_species=frozenset(d["palette_species"]),
    )


# ═══════════════════════════════════════════════════════════════
#  Top-level save / load
# ═══════════════════════════════════════════════════════════════

def save_game(orchestrator, filename: str = "quicksave") -> str:
    """Save the full game state to saves/{filename}.json.

    Returns the file path written.
    """
    # ── Pre-save cleanup: deselect, cancel modes ──────────────
    if orchestrator._selected_entities:
        orchestrator._deselect_all()
    if orchestrator.mode == "place":
        orchestrator._place_cancel()
    if orchestrator.mode == "move":
        orchestrator._exit_move_mode()

    # ── Build the save document ───────────────────────────────
    data = {
        "version": 1,
        "ore_seed": orchestrator._ore_seed,
        "paused": orchestrator.paused,
        "board_mode": orchestrator.board_mode,

        "player_state": _ser_player_state(orchestrator.player_state),

        "game_board": _ser_entity_board(orchestrator._game_entity_board),
        "research_board": _ser_entity_board(
            orchestrator._research_entity_board),

        "active_challenge": _ser_challenge(orchestrator._active_challenge),
        "research_parent_recipe_id": (
            orchestrator._research_parent_recipe.id
            if orchestrator._research_parent_recipe is not None else None),

        "mino_id_provider": _ser_id_provider(id_provider),
        "entity_id_provider": _ser_id_provider(entity_id_provider),
        "next_recipe_id": _recipe_module._next_recipe_id,

        "toolbar_slots": orchestrator.toolbar_window.slots,
    }

    # ── Write to disk ─────────────────────────────────────────
    os.makedirs(SAVE_DIR, exist_ok=True)
    path = os.path.join(SAVE_DIR, f"{filename}.json")
    with open(path, "w") as f:
        json.dump(data, f, indent=2)
    print(f"Game saved to {path}")
    return path


def load_game(orchestrator, filepath: str) -> None:
    """Load game state from the given JSON file, replacing current state."""

    with open(filepath, "r") as f:
        data = json.load(f)

    if data.get("version", 0) != 1:
        print(f"Unknown save version: {data.get('version')}")
        return

    # ── 1. Clean up current interaction state ─────────────────
    if orchestrator._selected_entities:
        orchestrator._deselect_all()
    if orchestrator.mode == "place":
        orchestrator._place_cancel()
    if orchestrator.mode == "move":
        orchestrator._exit_move_mode()
    if orchestrator.board_mode == "research":
        orchestrator.switch_to_game()

    # ── 2. Clear existing boards ──────────────────────────────
    _clear_entity_board(orchestrator._game_entity_board)
    _clear_entity_board(orchestrator._research_entity_board)
    clear_ore(orchestrator._game_board)
    clear_ore(orchestrator._research_mino_board)

    # ── 3. Reset all ID providers ─────────────────────────────
    id_provider.reset()
    entity_id_provider.reset()

    # ── 4. Restore player state (recipes, inventory, research) ─
    ps_data = data["player_state"]
    recipes = {}
    for _rid_str, rd in ps_data["recipes"].items():
        recipe = _de_recipe(rd)
        recipes[recipe.id] = recipe

    inventory = {int(k): v for k, v in ps_data["inventory"].items()}
    research = {
        int(k): ResearchState(
            threshold=rs["threshold"],
            progress=rs["progress"],
            points=rs["points"],
        )
        for k, rs in ps_data["research"].items()
    }

    orchestrator.player_state.recipes = recipes
    orchestrator.player_state.inventory = inventory
    orchestrator.player_state.research = research

    # ── 5. Restore recipe ID counter ──────────────────────────
    _recipe_module._next_recipe_id = data["next_recipe_id"]

    # ── 6. Restore game board ore ─────────────────────────────
    for x, y, cargo_val in data["game_board"]["ore"]:
        orchestrator._game_board.set_ore(x, y, CargoType(cargo_val))

    # ── 7. Restore game board entities ────────────────────────
    for ed in data["game_board"]["entities"]:
        entity = _de_entity(ed)
        orchestrator._game_entity_board.add(entity)

    orchestrator._game_entity_board.tick_count = (
        data["game_board"]["tick_count"])

    # ── 8. Restore research board ore + entities ──────────────
    for x, y, cargo_val in data["research_board"]["ore"]:
        orchestrator._research_mino_board.set_ore(x, y,
                                                   CargoType(cargo_val))
    for ed in data["research_board"]["entities"]:
        entity = _de_entity(ed)
        orchestrator._research_entity_board.add(entity)

    orchestrator._research_entity_board.tick_count = (
        data["research_board"]["tick_count"])

    # ── 9. Restore ID provider states (AFTER all objects) ─────
    mid = data["mino_id_provider"]
    id_provider._next = mid["next"]
    id_provider._free = list(mid["free"])

    eid = data["entity_id_provider"]
    entity_id_provider._next = eid["next"]
    entity_id_provider._free = list(eid["free"])

    # ── 10. Restore challenge and research workflow ────────────
    orchestrator._active_challenge = _de_challenge(
        data.get("active_challenge"))
    parent_id = data.get("research_parent_recipe_id")
    if parent_id is not None:
        orchestrator._research_parent_recipe = (
            orchestrator.player_state.recipes.get(parent_id))
    else:
        orchestrator._research_parent_recipe = None

    # ── 11. Restore misc orchestrator state ───────────────────
    orchestrator._ore_seed = data["ore_seed"]
    orchestrator.paused = data["paused"]

    # ── 12. Restore toolbar slots ─────────────────────────────
    if "toolbar_slots" in data:
        slots = data["toolbar_slots"]
        # Validate that bound recipe IDs still exist
        for i, rid in enumerate(slots):
            if rid is not None and rid not in orchestrator.player_state.recipes:
                slots[i] = None
        orchestrator.toolbar_window.slots = slots

    # ── 13. Switch to saved board mode ────────────────────────
    if data["board_mode"] == "research":
        orchestrator.switch_to_research(orchestrator._active_challenge)

    # ── 14. Force GPU refresh ─────────────────────────────────
    orchestrator.board._grid_dirty = True
    orchestrator.board._mino_data_dirty = True
    orchestrator.board._ore_dirty = True
    orchestrator.board._port_dirty = True
    orchestrator.board._pylon_dirty = True
    orchestrator.renderer.rebind(orchestrator.board, orchestrator.selection)

    print(f"Game loaded from {filepath}")


# ── Internal helpers ──────────────────────────────────────────

def _clear_entity_board(eb: EntityBoard) -> None:
    """Remove all entities and release their IDs."""
    for eid in list(eb._entities.keys()):
        entity = eb.remove(eid)
        if entity:
            for mino in entity.minos:
                mino.release()
            entity.release()
