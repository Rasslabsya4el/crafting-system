"""The PoE2 rules registry (#1837): it validates every shipped PoE2 claim, refuses a claim without source, date or confidence, and
answers `get_rule` from its own claims, never PoE1's, in the same process."""

import datetime
import textwrap
from pathlib import Path

import pytest

import crafting_system.rules as poe1_rules
import crafting_system_poe2.rules as poe2_rules
from crafting_system_poe2.data import PIN
from crafting_system_poe2.rules import Confidence, RegistryError, UnknownRuleError, get_rule, load_registry, rules_by_confidence

CLAIMS_DIR = Path(poe2_rules.__file__).parent / "claims"

STATED = """\
rules:
  - id: demo.one
    statement: A demo claim.
    confidence: stated
    source: https://www.poe2wiki.net/wiki/Crafting
    quote: "a quote"
    patch: "0.5.5h"
    date_read: 2026-12-03
"""

ASSUMED = """\
rules:
  - id: demo.two
    statement: A demo assumption.
    confidence: assumed
    source: "[WIKI:Crafting]"
    question: Is it so?
    in_game_check: Try it 20 times.
    patch: "0.5.5h"
    date_read: 2026-12-03
"""


def load_text(tmp_path: Path, text: str, name: str = "demo.yaml"):
    (tmp_path / name).write_text(textwrap.dedent(text), encoding="utf-8")
    return load_registry(tmp_path)


def without(text: str, field: str) -> str:
    return "".join(line for line in text.splitlines(keepends=True) if not line.strip().startswith(f"{field}:"))


def replaced(text: str, field: str, value: str) -> str:
    lines = [f"    {field}: {value}\n" if line.strip().startswith(f"{field}:") else line for line in text.splitlines(keepends=True)]
    return "".join(lines)


# --- the shipped claims ------------------------------------------------------------------------------------------------------


def test_every_shipped_poe2_claim_file_validates():
    registry = load_registry()
    families = {path.stem for path in CLAIMS_DIR.glob("*.yaml")}

    assert len(registry) >= 60
    assert {rule_id.split(".")[0] for rule_id in registry} == families
    for rule in registry.values():
        assert rule.source and rule.patch and isinstance(rule.date_read, datetime.date)
        assert isinstance(rule.confidence, Confidence)


def test_every_assumed_claim_names_its_question_and_its_in_game_check():
    assumed = rules_by_confidence()[Confidence.ASSUMED]

    assert assumed
    for rule in assumed:
        assert rule.question.rstrip().endswith("?"), rule.id
        assert rule.in_game_check.strip(), rule.id


def test_the_open_questions_the_claims_rest_on_are_assumed_claims():
    """Section 7 of the PoE2 systems note: questions 2, 3, 4, 5, 8, 9 and 11 back a claim of this ticket; each is `assumed`.

    Question 1 (real weights) is the owner's decision of 2026-12-03, not an in-game check.
    """
    by_question = {
        2: ["chaos_orb.added_side", "chaos_orb.floor_on_added_only"],
        3: ["orb_of_alchemy.side_split"],
        4: ["desecration.reveal_draw", "desecration.ancient_floor_on_reveal", "desecration.abyssal_echoes_redraw"],
        5: ["fracturing_orb.choice_uniform"],
        8: ["essence.removal_uniform"],
        9: ["omen.catalysing_exaltation_other_qualities"],
        11: ["omen.drop_disabled_still_trade"],
    }
    for ids in by_question.values():
        for rule_id in ids:
            assert get_rule(rule_id).confidence is Confidence.ASSUMED, rule_id
    weights = get_rule("mod_weight.craft_of_exile_absolute")
    assert weights.confidence is Confidence.OWNER
    assert weights.value["data_patch"] == "0.5.5.5"


def test_the_weights_claim_names_the_pinned_craft_of_exile_data_patch():
    """#1849: `mod_weight.craft_of_exile_absolute` and the data pin (#1836) name one Craft of Exile source and data patch, in the
    claim's value and in its statement; a pin moved without the claim (or the claim without the pin) fails here."""
    weights = get_rule("mod_weight.craft_of_exile_absolute")
    assert weights.value["source"] == PIN.weights.source
    assert weights.value["data_patch"] == PIN.weights.data_patch
    assert f"data patch ({PIN.weights.data_patch} on " in weights.statement


def test_capacity_tiers_and_floors_hold_the_ticket_numbers():
    assert dict(get_rule("affix_count.max_per_side_by_rarity").value) == {"normal": 0, "magic": 1, "rare": 3}
    assert get_rule("affix_count.rare_jewel_max_per_side").value["rare"] == 2
    assert get_rule("mod_tier.numbering").value["best"] == 1
    assert get_rule("mod_limits.crafted_per_item").value["max"] == 1
    assert get_rule("mod_limits.desecrated_per_item").value["max"] == 1
    floors = get_rule("currency_tier.floors").value
    assert {name: (tier["greater"], tier["perfect"]) for name, tier in floors.items()} == {
        "orb_of_transmutation": (44, 70),
        "orb_of_augmentation": (44, 70),
        "regal_orb": (35, 50),
        "exalted_orb": (35, 50),
        "chaos_orb": (35, 50),
    }
    assert set(get_rule("absent_methods.no_reroll_orbs").value["absent"]) >= {"Orb of Scouring", "Orb of Alteration"}


def test_drop_disabled_omens_are_recorded_as_such():
    omens = {rule.value["item"]: rule.value["drop_enabled"] for rule in load_registry().values()
             if rule.id.startswith("omen.") and rule.value is not None and "drop_enabled" in rule.value}

    disabled = {name for name, enabled in omens.items() if not enabled}
    assert disabled == {
        "Omen of Sinistral Alchemy", "Omen of Dextral Alchemy", "Omen of Sinistral Coronation", "Omen of Dextral Coronation",
        "Omen of Homogenising Coronation", "Omen of Homogenising Exaltation", "Omen of Greater Annulment", "Omen of Corruption",
        "Omen of Recombination",
    }  # fmt: skip
    assert omens["Omen of Greater Exaltation"] is True and omens["Omen of Light"] is True


# --- refusals ----------------------------------------------------------------------------------------------------------------


def test_a_valid_stated_and_a_valid_assumed_claim_load(tmp_path):
    registry = load_text(tmp_path, STATED + ASSUMED.removeprefix("rules:\n"))

    assert registry["demo.one"].confidence is Confidence.STATED

    assert registry["demo.two"].confidence is Confidence.ASSUMED
    assert registry["demo.two"].source == "[WIKI:Crafting]"


@pytest.mark.parametrize("field", ["source", "date_read", "confidence", "patch", "statement"])
def test_a_claim_without_a_required_field_is_refused(tmp_path, field):
    with pytest.raises(RegistryError, match=f"missing required field {field}"):
        load_text(tmp_path, without(STATED, field))


@pytest.mark.parametrize(
    "field, value, message",
    [
        ("confidence", "likely", "confidence must be one of"),
        ("source", "the wiki", "source must be a URL"),
        ("source", '"[NOTE:x]"', "source must be a URL"),
        ("source", "https://a b", "source must be a URL"),
        ("date_read", '"2026-12-03"', "date_read must be an unquoted"),
        ("date_read", "2026-12-03 10:00:00", "date_read must be an unquoted"),
        ("patch", "0.5", "quote it"),
        ("patch", '"latest"', "patch must be a quoted patch"),
        ("statement", "It is assumed so.", "mark it assumed"),
    ],
)
def test_a_claim_with_a_bad_field_is_refused(tmp_path, field, value, message):
    with pytest.raises(RegistryError, match=message):
        load_text(tmp_path, replaced(STATED, field, value))


def test_a_stated_claim_needs_a_quote_and_takes_no_question(tmp_path):
    with pytest.raises(RegistryError, match="needs a quote"):
        load_text(tmp_path, without(STATED, "quote"))
    with pytest.raises(RegistryError, match="belongs to an assumed claim only"):
        load_text(tmp_path, STATED + "    question: Is it?\n")


@pytest.mark.parametrize("field", ["question", "in_game_check"])
def test_an_assumed_claim_needs_its_question_and_its_check(tmp_path, field):
    with pytest.raises(RegistryError, match=f"an assumed claim needs a {field}"):
        load_text(tmp_path, without(ASSUMED, field))


def test_an_owner_claim_needs_a_quote_of_the_decision(tmp_path):
    owner = replaced(STATED, "confidence", "owner")
    assert load_text(tmp_path, owner)["demo.one"].confidence is Confidence.OWNER
    with pytest.raises(RegistryError, match="an owner claim needs a quote"):
        load_text(tmp_path, without(owner, "quote"))


@pytest.mark.parametrize("value", ["{on: rare}", "{20: 5.0}", "[{yes: 1}]", "{a: {no: 2}}"])
def test_a_value_with_a_key_that_is_not_a_string_is_refused(tmp_path, value):
    """YAML 1.1 reads a bare `on`, `yes` or `no` as a boolean and `20` as a number: such a key would hide a typo in the data."""
    with pytest.raises(RegistryError, match="every key must be a string"):
        load_text(tmp_path, STATED + f"    value: {value}\n")


def test_every_key_in_a_shipped_value_is_a_string():
    def keys(value):
        if hasattr(value, "items"):
            for key, item in value.items():
                yield key
                yield from keys(item)
        elif isinstance(value, tuple):
            for item in value:
                yield from keys(item)

    for rule in load_registry().values():
        assert all(isinstance(key, str) for key in keys(rule.value)), rule.id
    assert get_rule("fracturing_orb.locks_mod").value["applies_to"] == "rare"


def test_ids_files_and_folders_are_checked(tmp_path):
    with pytest.raises(RegistryError, match="must equal the file name"):
        load_text(tmp_path, STATED, "other.yaml")
    (tmp_path / "other.yaml").unlink()
    with pytest.raises(RegistryError, match="duplicate id"):
        load_text(tmp_path, STATED + STATED.removeprefix("rules:\n"))
    with pytest.raises(RegistryError, match="duplicate key"):
        load_text(tmp_path, STATED + "    source: https://example.org\n")
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
    with pytest.raises(RegistryError, match="only .yaml files"):
        load_registry(tmp_path)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(RegistryError, match="no .yaml files"):
        load_registry(empty)


# --- two registries in one process -------------------------------------------------------------------------------------------


def test_poe1_and_poe2_get_rule_answer_from_different_registries():
    """In one process each package's `get_rule` reads its own claims: the same id answers differently, and an id of one game is
    unknown to the other."""
    poe1 = poe1_rules.get_rule("affix_count.max_per_side_by_rarity")
    poe2 = poe2_rules.get_rule("affix_count.max_per_side_by_rarity")

    assert type(poe1) is not type(poe2)
    assert "poewiki.net" in poe1.url and "poe2wiki.net" in poe2.source
    assert poe1.patch_verified.startswith("3.") and poe2.patch.startswith("0.")
    assert "normal" in poe2.value and "normal" not in poe1.value
    with pytest.raises(poe1_rules.UnknownRuleError):
        poe1_rules.get_rule("omen.light")
    with pytest.raises(UnknownRuleError):
        poe2_rules.get_rule("fossils.factor_stacking")
    assert poe2_rules.get_rule("omen.light").confidence is Confidence.STATED
    assert poe1_rules.get_rule("fossils.factor_stacking").id == "fossils.factor_stacking"
