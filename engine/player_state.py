"""Player state: recipe registry, inventory, and research progress.

Pure data — no UI or graphics dependencies.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .entity_type import EntityType
from .recipe import Recipe


@dataclass
class ResearchState:
    """Mutable research progress for a single recipe.

    threshold: lab activations needed for the next research point.
    progress: current count toward threshold.
    points: accumulated research points, available to spend on challenges.
    """
    threshold: int
    progress: int = 0
    points: int = 0


@dataclass
class PlayerState:
    """Player's recipe registry and placeable inventory."""

    recipes: dict[int, Recipe] = field(default_factory=dict)    # recipe_id -> Recipe
    inventory: dict[int, int] = field(default_factory=dict)     # recipe_id -> count
    research: dict[int, ResearchState] = field(default_factory=dict)  # recipe_id -> ResearchState

    def add_recipe(self, recipe: Recipe, starting_count: int = 0) -> None:
        """Register a recipe and optionally set starting inventory."""
        self.recipes[recipe.id] = recipe
        self.inventory[recipe.id] = starting_count

    def recipes_of_type(self, etype: EntityType) -> list[Recipe]:
        """Return all recipes for a given entity type."""
        return [r for r in self.recipes.values() if r.entity_type == etype]

    def can_place(self, recipe_id: int) -> bool:
        """True if player has at least 1 copy in inventory."""
        return self.inventory.get(recipe_id, 0) > 0

    def consume(self, recipe_id: int) -> bool:
        """Decrement inventory by 1. Returns False if insufficient."""
        count = self.inventory.get(recipe_id, 0)
        if count <= 0:
            return False
        self.inventory[recipe_id] = count - 1
        return True

    def add_to_inventory(self, recipe_id: int, count: int = 1) -> None:
        """Add copies of a recipe to inventory."""
        self.inventory[recipe_id] = self.inventory.get(recipe_id, 0) + count

    def ensure_research(self, recipe_id: int) -> ResearchState:
        """Get or create the ResearchState for a recipe."""
        if recipe_id not in self.research:
            recipe = self.recipes.get(recipe_id)
            tier = recipe.tier if recipe else 0
            threshold = 10 * (tier + 1)
            self.research[recipe_id] = ResearchState(threshold=threshold)
        return self.research[recipe_id]

    def rename_recipe(self, recipe_id: int, new_name: str) -> None:
        """Rename a recipe (creates a new frozen instance with updated name)."""
        from dataclasses import replace
        recipe = self.recipes[recipe_id]
        self.recipes[recipe_id] = replace(recipe, name=new_name)

    def delete_recipe(self, recipe_id: int) -> None:
        """Remove a recipe and all associated state."""
        self.recipes.pop(recipe_id, None)
        self.inventory.pop(recipe_id, None)
        self.research.pop(recipe_id, None)

    def award_research_progress(self, recipe_id: int) -> bool:
        """Increment research progress. Returns True if a point was awarded."""
        rs = self.ensure_research(recipe_id)
        rs.progress += 1
        if rs.progress >= rs.threshold:
            rs.points += 1
            rs.progress = 0
            rs.threshold = math.ceil(rs.threshold * 1.5)
            return True
        return False
