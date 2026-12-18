"""Mutation operators and their rotation across slots."""

from __future__ import annotations

# Descriptions are the "What it does" cells of spec section 5.
OPERATORS: list[tuple[str, str]] = [
    ('inversion', 'Reverse a core assumption: who the customer is, who pays, what the goal is'),
    ('transplant', 'Import a mechanism or aesthetic from an unrelated field (games, biology, religion, casinos, dating apps, epidemiology, fine art, electronic music)'),
    ('scaling', 'Push a variable to 100× or 0.01×: price, time, users, frequency, length'),
    ('constraint', 'Remove a "given" (regulation, cost, platform) or impose an absurd constraint (no software, no money, only SMS, no adjectives)'),
    ('combine', 'Breed two surviving ideas into a hybrid'),
    ('absurd', 'Start from a ridiculous premise and work out sincerely what it would imply'),
    ('persona', 'Redesign from the viewpoint of a specific, odd persona'),
    ('worst_first', 'Propose the worst possible idea, then find the good idea hiding inside it'),
]


def c_slots(
    cursor: int, barren: set[str], n_slots: int, fresh_share: float
) -> tuple[list[str], int]:
    """Operators for the next round's slots, plus the advanced cursor.

    Up to round(n_slots * fresh_share) slots go to barren operators (those that
    produced no survivor last round); the rest continue the rotation.
    """
    size = len(OPERATORS)
    walk = [OPERATORS[(cursor + i) % size][0] for i in range(size)]
    k = round(n_slots * fresh_share) if barren else 0
    chosen = [op for op in walk if op in barren][:k]
    chosen += [op for op in walk if op not in chosen][: n_slots - len(chosen)]
    return chosen, (cursor + n_slots) % size
