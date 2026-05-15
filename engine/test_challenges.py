"""Hand-built test challenges for Step 11 validation.

These are hardcoded challenges with known solutions for testing
the constraint evaluation and demand indicator rendering.
"""

from .challenge import make_challenge, Challenge
from .species import I_SPECIES, T_SPECIES, S_SPECIES, L_SPECIES


def challenge_simple_pair() -> Challenge:
    """Simplest challenge: L needs 1 S neighbor, S needs 1 L neighbor.

    Solvable by placing one L and one S adjacent to each other.
    Palette: {L, S}
    """
    return make_challenge(
        constraints={
            L_SPECIES.id: {S_SPECIES.id: 1},
            S_SPECIES.id: {L_SPECIES.id: 1},
        },
        parent_recipe_id=0,
    )


def challenge_triangle() -> Challenge:
    """Three-species challenge: L needs 1T, T needs 1I, I needs 1L.

    Solvable by placing one of each in a triangle arrangement.
    Palette: {L, T, I}
    """
    return make_challenge(
        constraints={
            L_SPECIES.id: {T_SPECIES.id: 1},
            T_SPECIES.id: {I_SPECIES.id: 1},
            I_SPECIES.id: {L_SPECIES.id: 1},
        },
        parent_recipe_id=0,
    )


def challenge_high_demand() -> Challenge:
    """Higher demand: L needs 2 S neighbors, S needs 1 L neighbor.

    Needs at least 1 L and 2 S, with the L adjacent to both S minos.
    Palette: {L, S}
    """
    return make_challenge(
        constraints={
            L_SPECIES.id: {S_SPECIES.id: 2},
            S_SPECIES.id: {L_SPECIES.id: 1},
        },
        parent_recipe_id=0,
    )


def challenge_four_species() -> Challenge:
    """Four-species challenge for stress-testing demand indicators.

    L: needs 1T, 1S
    T: needs 1L
    S: needs 1I
    I: needs 1S
    Palette: {L, T, S, I}
    """
    return make_challenge(
        constraints={
            L_SPECIES.id: {T_SPECIES.id: 1, S_SPECIES.id: 1},
            T_SPECIES.id: {L_SPECIES.id: 1},
            S_SPECIES.id: {I_SPECIES.id: 1},
            I_SPECIES.id: {S_SPECIES.id: 1},
        },
        parent_recipe_id=0,
    )


ALL_TEST_CHALLENGES: list[tuple[str, object]] = [
    ("Simple Pair (L+S)", challenge_simple_pair),
    ("Triangle (L+T+I)", challenge_triangle),
    ("High Demand (L+2S)", challenge_high_demand),
    ("Four Species", challenge_four_species),
]
