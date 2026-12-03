"""#1909 point 3: what `mod_tier.ladder_scope` says of the pinned repoe-fork export (0.5.5.10), checked on that export.

The claim says that no mod type spans two mod groups and names the ladders that hold two mods of one required level on some base
(two mods of one tier). Only the whole export can show that no other ladder does, so these tests read it through the data loader
(`load_game_data`, the pinned files verified in the cache, offline) and count the tiers with `tier_table`, base by base. Where the
pinned export is not in the cache (the CI job `poe2` fetches no game data) they are skipped; they run where the export is, as on
the server and at every move of the pin (`python -m crafting_system_poe2.data fetch` fills the cache).
"""

from collections import defaultdict

import pytest

from crafting_system_poe2.data import MissingDataError, load_game_data
from crafting_system_poe2.items.tiers import ladder_key, tier_table
from crafting_system_poe2.rules import get_rule

SCOPE = get_rule("mod_tier.ladder_scope")

# the ladders of the claim's sentence, each with the mods that share a required level on some base
TIED = {
    ("AttackSkillCostEfficiency", "suffix", "desecrated"): frozenset(
        {"AbyssModAllMacesKurgalSuffixCostEfficiencyOfAttackSkills", "AbyssModGenWeaponKurgalSuffixAttackCostEfficiency"}
    ),
    ("FlaskChanceToNotConsumeCharges", "prefix", "desecrated"): frozenset(
        {"AbyssModBeltKurgalPrefixChanceToNotConsumeFlaskConsumeCharges", "AbyssModBeltUlamanPrefixChanceToNotConsumeFlaskConsumeCharges"}
    ),
    ("JewelRadiusLargerRadius", "prefix", "misc"): frozenset({"JewelRadiusLargeSize", "JewelRadiusMediumSize"}),
}


@pytest.fixture(scope="module")
def export():
    try:
        return load_game_data()
    except MissingDataError as error:
        pytest.skip(f"the pinned PoE2 export is not in the cache: {error}")


def test_the_claim_names_the_export_it_was_counted_on(export):
    assert export.version == "0.5.5.10"
    assert f"repoe-fork export {export.version}" in SCOPE.statement


def test_no_mod_type_spans_two_mod_groups(export):
    groups_of_type: dict[str, set[tuple[str, ...]]] = defaultdict(set)
    for mod in export.mods.values():
        groups_of_type[mod.type].add(mod.groups)
    assert {mod_type: found for mod_type, found in groups_of_type.items() if len(found) > 1} == {}


def test_only_the_named_ladders_hold_two_mods_of_one_required_level_on_a_base(export):
    tied: dict[tuple[str, ...], set[str]] = defaultdict(set)
    for base_id in export.base_items:
        by_rung: dict[tuple[tuple[str, ...], int], list[str]] = defaultdict(list)
        for mod_id in tier_table(export, base_id):
            mod = export.mods[mod_id]
            by_rung[(ladder_key(mod), mod.required_level)].append(mod_id)
        for (key, _), mod_ids in by_rung.items():
            if len(mod_ids) > 1:
                tied[key].update(mod_ids)
    assert {key: frozenset(mod_ids) for key, mod_ids in tied.items()} == TIED
    for key, mod_ids in TIED.items():
        assert key[0] in SCOPE.statement
        assert len({export.mods[mod_id].required_level for mod_id in mod_ids}) == 1
