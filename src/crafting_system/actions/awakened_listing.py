"""The draw that opens a start item made by an Awakener's Orb: the orb's own outcome on its two priced inputs (ticket #1549, ADR-0032, ADR-0064).

A Rare start item with two influences whose mods the target does not name is made by an Awakener's Orb from two items of the target's base,
one Rare item of each influence that holds an influenced mod (`planner._made_start`, #1523). The orb keeps one influenced mod of each input
(`awakener.one_influenced_mod_per_input_kept`, a random one when an input holds several: `awakener.pair_choice_uniform`) and rerolls the rest
like a Chaos Orb, the kept mods inside the total (`awakener.rest_rerolled_like_chaos`, `awakener.kept_mods_count_in_total`). So the made item
is not an Orb of Alchemy's roll: it holds the two kept mods. `AwakenedListing` is that draw, on the unopened listing of the made item
(`Item.unopened`): what `AwakenersOrb.outcomes` gives, mixed over the mod each input keeps.

* **An input of any mod** (`receiver_mod` or `donor_mod` None) is the bought item the price file names ("Rare with a Shaper mod"): read as
  ADR-0064 reads every bought Rare item, an Orb of Alchemy's roll on the Normal base of its influence, here given that it holds at least one
  influenced mod (the orb refuses an item without one, `awakener.refused_without_influenced_mods`). The mod it keeps is one of its influenced
  mods, uniformly: `kept_law` is the exact chance of each, `sum_o P(o) n_m(o) / k(o)` over the roll's outcomes `o` that hold `k(o) >= 1`
  influenced mods, `n_m(o)` of them the mod `m`, divided by the chance of `k >= 1`.
* **An input of a chosen mod** holds that influenced mod alone, so the orb keeps it for certain. The planner makes such an input by its own
  search from the bought item and prices it (`planner._made_inputs`).

**Mods told apart.** A kept mod of a family in `lens` (the families the target names) is kept as itself. A kept mod of any other family is
drawn as one mod of that family and side (its first id in data order), with the summed chance of the family's mods: it holds the same slot and
keeps the same family out of the rest of the draw, so the result is the same for every reading that tells such a mod by its family and side
(the target names none of its mods). This turns about 30 by 30 pairs of a helmet into about 19 by 19.

The group conflict of the two kept mods is read as `AwakenersOrb` reads it (`awakener.group_conflict`, planned at the receiver's reading).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction

from crafting_system.data import GameData
from crafting_system.items import ExplicitMod, Influence, Item, Rarity
from crafting_system.rules import get_rule

from .alchemy import AlchemyOrb
from .awakener import GROUP_CONFLICT_AXIS, AwakenersOrb, _low_values, influence_mods
from .contract import Adds, Axis, Action, Reading, Reads
from .errors import NotApplicableError
from .listing import DRAW_LABEL
from .mixture import Mixture
from .pool import influence_spawn_test

__all__ = ["AwakenedListing", "kept_law"]

INPUT_READ_AS_ALCHEMY = get_rule("awakener.one_influenced_mod_per_input_kept")
PAIR_UNIFORM = get_rule("awakener.pair_choice_uniform")
REST_LIKE_CHAOS = get_rule("awakener.rest_rerolled_like_chaos")
KEPT_IN_TOTAL = get_rule("awakener.kept_mods_count_in_total")
REFUSED_WITHOUT_INFLUENCED_MODS = get_rule("awakener.refused_without_influenced_mods")

_LAWS_LIMIT = 32
# (id(data), base, item level, influence, lens) -> (data, the law)
_LAWS: dict[tuple, tuple[GameData, tuple[tuple[str, Fraction], ...]]] = {}
_DRAWS_LIMIT = 16
_DRAWS: dict[tuple, tuple[GameData, Mixture]] = {}


def _key_of(data: GameData, mod_id: str, lens: frozenset[str]):
    mod = data.mods[mod_id]
    return mod_id if set(mod.families) & lens else (tuple(sorted(mod.families)), mod.generation_type)


def kept_law(data: GameData, base_id: str, item_level: int, influence: Influence, lens: frozenset[str] = frozenset()) -> tuple[tuple[str, Fraction], ...]:
    """The chance of each mod an Awakener's Orb keeps of a bought Rare input of `influence` that holds an influenced mod (see the module text).

    Mods of a family outside `lens` are one entry per family and side, named by the family's first influence mod in data order. The chances
    are exact and sum to 1; the entries are in data order of their names. Raises `NotApplicableError` when no roll holds an influenced mod.
    """
    key = (id(data), base_id, item_level, influence, lens)
    hit = _LAWS.get(key)
    if hit is not None and hit[0] is data:
        return hit[1]
    bare = Item.build(data, base_id=base_id, item_level=item_level, rarity=Rarity.NORMAL, influences=frozenset({influence}))
    is_influence_mod = influence_spawn_test(data, bare)
    names: dict[object, str] = {}
    order = {mod_id: index for index, mod_id in enumerate(data.mods)}
    for mod_id in influence_mods(data, base_id, item_level, influence):
        names.setdefault(_key_of(data, mod_id, lens), mod_id)  # data order: the first id of a family names it
    shown = AlchemyOrb().outcomes(data, bare).distribution(lambda mod: _key_of(data, mod.id, lens) if is_influence_mod(mod) else None)
    chances: dict[object, Fraction] = {}
    holds = Fraction(0)
    for outcome, chance in shown.items():
        counts = [(label, count) for label, count in outcome if label is not None]
        held = sum(count for _, count in counts)
        if held == 0:
            continue
        holds += chance
        for label, count in counts:
            chances[label] = chances.get(label, Fraction(0)) + chance * Fraction(count, held)
    if holds == 0:
        raise NotApplicableError(f"no Rare item of {influence.value} on this base holds an influenced mod, so an Awakener's Orb cannot take one")
    law = tuple(sorted(((names[label], chance / holds) for label, chance in chances.items()), key=lambda pair: order[pair[0]]))
    if len(_LAWS) >= _LAWS_LIMIT:
        _LAWS.clear()
    _LAWS[key] = (data, law)
    return law


@dataclass(frozen=True)
class AwakenedListing(Action):
    """Open the unopened start item made by an Awakener's Orb on a Rare input of `receiver` and one of `donor` (see the module text).

    `receiver_mod` and `donor_mod` are the influenced mods the inputs were made to hold alone, None for an input of any influenced mod (the bought
    one). `lens` are the target's families, whose kept mods are told apart by mod.
    """

    receiver: Influence
    donor: Influence
    receiver_mod: str | None = None
    donor_mod: str | None = None
    lens: frozenset[str] = frozenset()
    opens_listing = True

    @property
    def variant(self) -> str:
        return f"{self.receiver.value} {self.receiver_mod or 'any'} + {self.donor.value} {self.donor_mod or 'any'}"

    def label(self, data: GameData | None = None) -> str:
        if self.receiver_mod is None and self.donor_mod is None:  # the bought inputs: the draw of the made item's mods, as a bought listing's is named
            return DRAW_LABEL
        return f"Awakener's Orb on a {self._input_words(data, self.receiver, self.receiver_mod)} and a {self._input_words(data, self.donor, self.donor_mod)}"

    @staticmethod
    def _input_words(data: GameData | None, influence: Influence, mod_id: str | None) -> str:
        if mod_id is None:
            return f"{influence.value.capitalize()} item of any {influence.value.capitalize()} mod"
        mod = None if data is None else data.mods.get(mod_id)
        words = mod_id if mod is None else " ".join((mod.text or mod.name or mod.id).split())
        return f"{influence.value.capitalize()} item made to hold {words}"

    def resources(self, data: GameData | None = None) -> Mapping[str, int]:
        return {}  # the goods (the two inputs and the orb) are the start price; a made input's own run is priced by the planner

    def reads(self, data: GameData) -> Reads:
        return AlchemyOrb().reads(data)  # it reads nothing of the unopened item but its base, item level and influences

    def adds(self, data: GameData | None = None, item: Item | None = None) -> Adds:
        return AlchemyOrb().adds(data, item)

    def rule_axes(self, data: GameData) -> tuple[Axis, ...]:
        return (GROUP_CONFLICT_AXIS,)

    def outcomes(self, data: GameData, item: Item, reading: Reading | None = None) -> Mixture:
        """The orb's outcome on the two inputs, mixed over the mod each keeps; refused on an item that is not the unopened made item."""
        if not item.unopened:
            raise NotApplicableError("the draw of a made item's mods works only on the item not opened yet")
        if item.influences != frozenset({self.receiver, self.donor}):
            raise NotApplicableError("the made item's influences are not the two inputs' influences")
        conflict = (reading if reading is not None else Reading()).get(GROUP_CONFLICT_AXIS.name, GROUP_CONFLICT_AXIS.plan)
        key = (id(data), item.base_id, item.item_level, self, conflict)
        hit = _DRAWS.get(key)
        if hit is not None and hit[0] is data:
            return hit[1]
        receivers = self._law(data, item, self.receiver, self.receiver_mod)
        donors = self._law(data, item, self.donor, self.donor_mod)
        at = Reading.of({GROUP_CONFLICT_AXIS.name: conflict})
        parts = []
        for receiver_mod, receiver_chance in receivers:
            held = ExplicitMod(receiver_mod, _low_values(data, receiver_mod))
            receiver = Item.build(
                data, base_id=item.base_id, item_level=item.item_level, rarity=Rarity.RARE, influences=frozenset({self.receiver}), mods=(held,)
            )
            for donor_mod, donor_chance in donors:
                orb = AwakenersOrb(item.base_id, item.item_level, self.donor, donor_mod)
                for share, part in orb.outcomes(data, receiver, at).components:
                    parts.append((receiver_chance * donor_chance * share, part))
        drawn = Mixture(data, tuple(parts), False)
        if len(_DRAWS) >= _DRAWS_LIMIT:
            _DRAWS.clear()
        _DRAWS[key] = (data, drawn)
        return drawn

    def _law(self, data: GameData, item: Item, influence: Influence, mod_id: str | None) -> tuple[tuple[str, Fraction], ...]:
        if mod_id is not None:
            return ((mod_id, Fraction(1)),)
        return kept_law(data, item.base_id, item.item_level, influence, self.lens)
