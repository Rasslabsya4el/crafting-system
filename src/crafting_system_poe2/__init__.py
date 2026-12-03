"""Crafting planner for Path of Exile 2: a parallel package beside `crafting_system` (ADR-0066).

It imports from `crafting_system` only the game-neutral modules `solver`, `risk`, `budget`, `parallel` and `config`, by their public
names, and holds its own game modules in ADR-0018's order; `tests_poe2/test_layering_poe2.py` checks both. Nothing is in it yet.
"""
