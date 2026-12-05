"""Rows of a step's list that still sent items a player sees alike to different steps (#1768): R06's launch page kept 10 lines with
"the page cannot say what tells these apart" although no item of them is sent two ways by the plan. Two causes: (1) the names of the
family types ("~n") were read from the pool of an item without influence, so a type only the Hunter pool holds (Gain a Flask Charge when
you deal a Critical Strike) came back nameless and stopped the row's split; (2) the row's items differ in how many unwanted prefixes they
hold, and the mod that parts them sends one way at one count and the other way at another. The split now reads a type in every influence
pool of the plan and takes a count of the unwanted mods of a side as a companion, and another unwanted mod of either side. Hand-worked on
the shapes of R06's step 2 line 8 and R11's step 8 line 8. No number of the plan changes. Rules: OR-16, OR-18, OR-46.
"""

from dataclasses import dataclass

from crafting_system.abstraction import Status
from crafting_system.cli._route_view import _joined_said, _junk_count_words, _View
from crafting_system.items import Side

NAMES = {
    "~0": "Flasks applied to you have #% increased Effect",
    "~2": "#% increased Flask Life Recovery rate",
    "~3": "#% increased Energy Shield / #% increased Stun and Block Recovery",
    "~4": "+# to maximum Mana",
    "~5": "+# to maximum Energy Shield",
    "~8": "Regenerate # Life per second",
    "~17": "Gain a Flask Charge when you deal a Critical Strike",
    "BaseLocalDefences": "+# to maximum Energy Shield",
    "Dexterity": "+# to Dexterity",
    "IncreasedAccuracy": "+# to Accuracy Rating",
}


@dataclass(frozen=True)
class Slot:
    side: Side
    kind: str
    crafted: bool = False
    contribution: tuple = (Status.ABSENT,)


@dataclass(frozen=True)
class State:
    slots: tuple
    tag: int = 0
    status: tuple = (Status.ABSENT,)


def state(*kinds, tag=0):
    return State(tuple(Slot(Side(side), kind) for side, kind in kinds), tag)


class Fake:
    _split_by_mods = _View._split_by_mods
    _junk_types = _View._junk_types
    _junk_counts = _View._junk_counts
    _companion_holds = staticmethod(_View._companion_holds)

    def _veiled(self, kind):
        return False

    def leaf_text(self, index):
        return "+(100-114) to maximum Life · T1"

    def _type_names(self, side, kinds):
        return sorted(NAMES[kind] for kind in kinds)


def read(rows, item):
    """The place the first row that takes `item` sends it to: the rows are read from the top, the last ("") takes the rest."""
    for _, to, takers in rows:
        if item in takers:
            return to
    raise AssertionError("no row takes the item")


def test_r06_one_unwanted_prefix_and_two_are_parted_by_the_count_and_the_mod():
    # R06 step 2 line 8 (hand-worked from the launch plan): one unwanted prefix that is Mana or Energy Shield goes to step 3, any other
    # one to step 4; with two, one of them Mana or Energy Shield goes to step 4, two others to step 3
    mana, es, flask, recovery = (state(("prefix", kind)) for kind in ("~4", "~5", "~0", "~2"))
    mana_flask, es_recovery = state(("prefix", "~4"), ("prefix", "~0")), state(("prefix", "~5"), ("prefix", "~2"))
    flask_recovery = state(("prefix", "~0"), ("prefix", "~2"))
    to = {mana: 3, es: 3, flask: 4, recovery: 4, mana_flask: 4, es_recovery: 4, flask_recovery: 3}
    rows = Fake()._split_by_mods(list(to), to)  # no mod alone parts them: each goes both ways by the count
    assert [(words, place) for words, place, _ in rows] == [
        ("exactly one unwanted prefix, the unwanted prefix being #% increased Flask Life Recovery rate or Flasks applied to you have #% increased Effect", 4),
        ("exactly one unwanted prefix", 3),  # read after the first: Mana or Energy Shield alone
        ("an unwanted prefix that is +# to maximum Energy Shield or +# to maximum Mana", 4),  # two prefixes, one of them Mana or ES
        ("", 3),  # two others
    ]
    assert all(read(rows, item) == place for item, place in to.items())


def test_r11_a_suffix_beside_a_prefix_parts_where_neither_alone_does():
    # R11 step 8 line 8: Accuracy goes to step 6 whatever the prefix; Dexterity goes there beside an Energy Shield prefix (local or
    # increased), else to step 7 as every other suffix does
    acc_es, acc_life = state(("prefix", "~3"), ("suffix", "IncreasedAccuracy")), state(("prefix", "~0"), ("suffix", "IncreasedAccuracy"))
    dex_es, dex_local = state(("prefix", "~3"), ("suffix", "Dexterity")), state(("prefix", "BaseLocalDefences"), ("suffix", "Dexterity"))
    dex_other, regen_es = state(("prefix", "~0"), ("suffix", "Dexterity")), state(("prefix", "~3"), ("suffix", "~8"))
    regen_local = state(("prefix", "BaseLocalDefences"), ("suffix", "~8"))
    regen_other = state(("prefix", "~0"), ("suffix", "~8"))
    to = {acc_es: 6, acc_life: 6, dex_es: 6, dex_local: 6, dex_other: 7, regen_es: 7, regen_local: 7, regen_other: 7}
    rows = Fake()._split_by_mods(list(to), to)  # neither the prefix alone nor the suffix alone parts them
    assert [(words, place, len(takers)) for words, place, takers in rows] == [
        ("an unwanted suffix that is Regenerate # Life per second", 7, 3),
        ("an unwanted prefix that is one of: #% increased Energy Shield / #% increased Stun and Block Recovery; +# to maximum Energy Shield", 6, 3),
        ("an unwanted suffix that is +# to Dexterity", 7, 1),  # Dexterity beside another prefix
        ("", 6, 1),  # Accuracy beside another prefix
    ]
    assert all(read(rows, item) == place for item, place in to.items())


def test_a_split_longer_than_the_most_rows_stays_one_row():
    items = [state(("prefix", kind)) for kind in ("~0", "~2", "~3", "~4", "~5")]
    to = {item: 3 + i % 2 for i, item in enumerate(items)}  # each mod alone parts: one row per place ("A or B") and the rest
    assert len(Fake()._split_by_mods(items, to)) == 2
    many = [state(("prefix", "~0"), ("prefix", kind), tag=i) for i, kind in enumerate(("~2", "~3", "~4", "~5"))]
    many += [state(("prefix", kind)) for kind in ("~2", "~3", "~4", "~5")]
    alternate = {item: 3 + (i + i // 4) % 2 for i, item in enumerate(many)}  # each mod goes one way alone and the other beside Flask Effect
    assert Fake()._split_by_mods(many, alternate, most=1) is None
    rows = Fake()._split_by_mods(many, alternate)
    assert all(read(rows, item) == place for item, place in alternate.items())
    items, to = many, alternate
    rows = Fake()._split_by_mods(items, to)
    assert all(read(rows, item) == place for item, place in to.items())


def test_count_words_and_two_named_mods_of_one_side():
    assert _junk_count_words("prefix", 0) == "no unwanted prefix"
    assert _junk_count_words("prefix", 1) == "exactly one unwanted prefix"
    assert _junk_count_words("suffix", 3) == "three unwanted suffixes"
    pair = "an unwanted prefix that is A and another that is B"
    assert _joined_said("three unwanted prefixes", pair) == "three unwanted prefixes, two of the unwanted prefixes being A and B"
    assert _joined_said("no free suffix", pair) == "an unwanted prefix that is A and another that is B, and no free suffix"  # what it lacks last (#1800)
    assert _joined_said("", pair) == pair


class Kinds:
    def __init__(self, types):
        self.types = types

    def families_of_type(self, side, kind):
        return list(self.types.get((side, kind), []))


@dataclass
class Context:
    kinds: Kinds


def test_a_type_only_an_influenced_pool_holds_is_named_from_that_pool():
    class Ab:
        _kinds = Kinds({(Side.PREFIX, "~4"): ["IncreasedMana"]})
        _contexts = {frozenset(): Context(_kinds), frozenset({"hunter"}): Context(Kinds({(Side.PREFIX, "~17"): ["FlaskChargeOnCrit"]}))}

    view = type("V", (), {"ab": Ab(), "_type_families": _View._type_families})()
    assert view._type_families(Side.PREFIX, "~4") == ["IncreasedMana"]
    assert view._type_families(Side.PREFIX, "~17") == ["FlaskChargeOnCrit"]  # was [] from the plain pool: the row stayed unparted
    assert view._type_families(Side.PREFIX, "~99") == []
