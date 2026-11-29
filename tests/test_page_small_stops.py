"""The smaller stops of 22 fresh readers on pages of generated targets (`.claude/scratch/handoff-wide2-reads.md`), each a rule of the page code
for any craft (#1747, #1737, #1717):

* a trade filter is the number the item shows ("at least 0.2" for a (0.2-0.4)% mod, not its stat's 20; w0151 read "at least 260" for 2.6%);
* a Buy line no step uses is not drawn (the Chaos Orb a beast stand-in is paid in);
* a junk count says a veiled mod is not counted, on a plan that holds veiled mods (#1737);
* a beast recipe names the rules its own outcome reads, not the Matron's, the aspects' or the Talisman's (#1717).

No number, chance, tier or step of a plan changes. Rules: OR-15, OR-16, OR-23, OR-46.
"""

from targets_support import DATA

from crafting_system.actions.beast_mods import BeastSideSwap, WildBristleMatron
from crafting_system.cli._route_trade import buy_mod_text, shown_minimum
from crafting_system.items import Side
from crafting_system.prices import BuyMod


def test_a_trade_minimum_is_the_number_the_item_shows():
    leech = DATA.mods["LifeLeechPermyriadSuffix1"]
    mod = BuyMod(leech.text, 20, True)
    assert shown_minimum(mod, DATA.mods.values()) == 0.2
    assert buy_mod_text(mod, DATA.mods.values()).endswith("(at least 0.2)")
    assert shown_minimum(BuyMod(leech.text, None, True), DATA.mods.values()) is None


def test_a_beast_recipe_names_only_the_rules_its_own_outcome_reads():
    swap, matron = BeastSideSwap(Side.PREFIX).claims(), WildBristleMatron().claims()
    for claims in (swap, matron):
        assert not {claim for claim in claims if claim.startswith(("beastcraft.aspect", "beastcraft.talisman"))}
    assert "beastcraft.metamod_odds_uniform" not in swap and "beastcraft.metamod_odds_uniform" in matron
    assert "beastcraft.side_swap_removal_uniform" in swap and "beastcraft.side_swap_removal_uniform" not in matron
