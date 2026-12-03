"""What sanctification does to a mod's rolled values (#1923), in whole numbers only.

A Divine Orb with an Omen of Sanctification multiplies the values of each explicit mod of a rare by a factor from 0.78 to 1.22
(`divine_orb.sanctify_multiplier`), drawn in steps of 0.01 once for each mod (`divine_orb.sanctify_factor_per_mod`), and rounds each
product to the nearest whole number, a half up (`divine_orb.sanctify_rounding`, assumed: the wiki's Sanctified page says always up);
a fractured mod keeps its values (`divine_orb.sanctify_keeps_fractured`). A factor is held here as a whole number of steps: 78 is
0.78. A sanctified value may lie outside its stat's range in the data; this module says which values a sanctified mod can hold.

No corruption outcome of a non-unique item scales values (the wiki's Corrupted page gives the 0.78-1.22 multiplier to uniques only,
which the model does not hold), so only a sanctified item holds scaled values.
"""

from collections.abc import Sequence
from fractions import Fraction

from crafting_system_poe2.data.model import Mod
from crafting_system_poe2.rules import get_rule

SANCTIFY = get_rule("divine_orb.sanctify_multiplier")
FACTOR_PER_MOD = get_rule("divine_orb.sanctify_factor_per_mod")
KEEPS_FRACTURED = get_rule("divine_orb.sanctify_keeps_fractured")
ROUNDING = get_rule("divine_orb.sanctify_rounding")

STEPS = int(1 / Fraction(str(FACTOR_PER_MOD.value["step"])))  # 100: a factor of 78 steps is 0.78
FACTORS = range(
    int(Fraction(str(SANCTIFY.value["factor_min"])) * STEPS), int(Fraction(str(SANCTIFY.value["factor_max"])) * STEPS) + 1
)
if ROUNDING.value["rounding"] != "half_up" or FACTOR_PER_MOD.value["per"] != "mod":
    raise RuntimeError(f"{ROUNDING.id} or {FACTOR_PER_MOD.id} changed: rewrite items/values.py to match")


def sanctified_value(value: int, factor: int) -> int:
    """`value` times `factor` (in steps: 78 is 0.78), rounded to the nearest whole number, a half up (`divine_orb.sanctify_rounding`).

    floor(value * factor / STEPS + 1/2) in integers: a half rounds towards the higher number, -12.5 to -12, as Math.round does.
    """
    return (2 * value * factor + STEPS) // (2 * STEPS)


def _reaches(low: int, high: int, value: int, factor: int) -> bool:
    """Whether some whole roll in `low..high`, times `factor`, rounds to `value`.

    A roll r gives `value` when 2*STEPS*value - STEPS <= 2*r*factor < 2*STEPS*value + STEPS, so r lies between the two bounds below.
    """
    least = -((STEPS - 2 * STEPS * value) // (2 * factor))  # ceil((2*STEPS*value - STEPS) / (2*factor))
    most = (2 * STEPS * value + STEPS - 1) // (2 * factor)
    return max(least, low) <= min(most, high)


def sanctified_range(low: int, high: int) -> tuple[int, int]:
    """The least and the most a stat rolled in `low..high` can hold once sanctified (every factor positive, so the extremes are the
    range's ends at the extreme factors)."""
    ends = [sanctified_value(end, factor) for end in (low, high) for factor in (FACTORS[0], FACTORS[-1])]
    return min(ends), max(ends)


def sanctified_factors(mod: Mod, values: Sequence[int]) -> tuple[int, ...]:
    """The factors (in steps) that turn some roll of every stat of `mod` into `values` at once, one factor for the whole mod
    (`divine_orb.sanctify_factor_per_mod`); empty when no factor does, so a sanctified mod cannot hold them."""
    bounds = [sorted((stat.min, stat.max)) for stat in mod.stats]
    return tuple(
        factor
        for factor in FACTORS
        if all(_reaches(low, high, value, factor) for (low, high), value in zip(bounds, values, strict=True))
    )
