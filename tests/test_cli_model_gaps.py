"""A model gap is not a game refusal (ticket #506, OR-13, OR-23, OR-26): the two families of `ActionError`, and the limit a gap becomes.

The root of the silent gaps was a missing distinction. `ActionError` has two subclasses, a game refusal (`NotApplicableError`: "the game does not
allow this here") and a model gap (`OutOfScopeError`: "our model has no rule for this here"), but 27 of the 34 `except` clauses caught the parent, so
a plan could leave an action out where the model had no rule and the answer did not say so. Now:

* `ActionError` is never raised itself (`test_the_base_of_the_two_families_cannot_be_raised`);
* every `except` clause that catches a refusal names the family it means, and `CLAUSES` lists them all with the family and the reason
  (`test_every_clause_names_the_family_it_means`, a scan of `src` that a new or changed clause fails until it is listed);
* the clauses that leave an action out of a plan write the gap (`Abstraction.gaps`) and keep a game refusal silent: a planted gap in each of them
  becomes a `Limit`, a planted game refusal does not (`test_a_model_gap_is_a_limit_and_a_game_refusal_is_not_*`);
* the clauses that mean a game refusal let a model gap through (`test_a_clause_for_a_game_refusal_lets_a_model_gap_through`).

The limits of the other rows of #467 and #480 are tested in `test_cli_limits_506.py`.
"""

import ast
import dataclasses
import pathlib
from html import escape
from types import SimpleNamespace

import pytest
from cli_support import R12, given, price_file, r12_named
from coarse_support import CRAFTS, REMOVE
from coarse_support import DATA as COARSE
from limits_support import of_kind, only
from targets_support import DATA
from test_cli_approximate import PRICES as APPROX_PRICES
from test_cli_approximate import RATES as APPROX_RATES
from test_cli_approximate import TARGET as APPROX_TARGET

import crafting_system
from crafting_system.abstraction import Abstraction, Coarsening, Gap, ModelGaps
from crafting_system.actions import ActionError, ChaosOrb, ConsumesInputsError, NotApplicableError, OutOfScopeError
from crafting_system.cli import build_report, make_plan, policy_document, render_text
from crafting_system.planner import _approx, _offer_kinds, _donors, _plan
from crafting_system.planner._limits import SHOWN_LABELS, WITHIN_GAP, limit_text, model_gap_limits
from crafting_system.planner._offers import offer_of
from crafting_system.cli._route_html import render_page
from crafting_system.cli._route_player import player_text
from crafting_system.cli._route_view import Page, build_section, planner_limit_line, route_input
from crafting_system.prices import PriceEntry
from crafting_system.targets import load_target, parse_target

SRC = pathlib.Path(crafting_system.__file__).parent
FAMILY = {"ActionError", "NotApplicableError", "OutOfScopeError"}
GAME, GAP, RECORDS, EITHER, LISTS = "game", "gap", "records", "either", "lists"

# Every `except` clause of `src` that names a refusal, with the family it means (the scan is `clauses_found`).
# GAME: the game refuses and the clause is about that alone, so a model gap goes through it. GAP: only a model gap. RECORDS: a pair of clauses, the
# game refusal skipped silently and the model gap written in `Abstraction.gaps` (the plan says so). LISTS: the same in a kind's listing (#511), the
# model gap said with `listing_gap` (a limit of the kinds), the game refusal silent. EITHER: both families, named, and why.
CLAUSES: list[tuple[str, str, tuple[str, ...], str, str]] = [
    ("abstraction/_bound.py", "holdable", ("OutOfScopeError",), GAP, "an influence the item class has no key for: its pool below rare is not modelled, so nothing is cut and the holdable mods are those of the base (#1506)"),
    ("abstraction/_bound.py", "reach_bound", ("OutOfScopeError",), GAP, "no bound is given for a pool the model cannot build"),
    ("actions/fossil_reach.py", "declared", ("NotApplicableError", "OutOfScopeError"), EITHER, "the item takes no resonator (the game) or no rule covers it (a gap): no set declares anything, and the floors start at pbar 1 (#1073)"),
    ("actions/fossil_reach.py", "declared", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "the set is refused (the game) or out of scope (a gap) on the bare item: it declares nothing, and its floor is raised as before (#1073)"),
    ("actions/fossil_reach.py", "declared", ("OutOfScopeError",), GAP, "no rule for the pool of the added mods: those sets declare nothing (#1073)"),
    ("abstraction/_coarse.py", "Coarsening._run_members", ("NotApplicableError", "OutOfScopeError"), EITHER, "the first refusal is kept and raised again by `variants`; a model gap wins over a game refusal"),
    ("abstraction/_coarse.py", "Coarsening.reachable", ("NotApplicableError", "OutOfScopeError"), EITHER, "a helper for tests, no caller in src: the blocks reachable by what can be applied"),
    ("abstraction/_estimate.py", "_Pilot.kernel_of", ("NotApplicableError", "OutOfScopeError"), EITHER, "the forecast only counts the graph; the build writes the gap"),
    ("abstraction/_estimate.py", "_Pilot.walked_kernel", ("NotApplicableError", "OutOfScopeError"), EITHER, "the forecast only counts the graph; the build writes the gap"),
    ("abstraction/_inputs.py", "_kernel_of", ("NotApplicableError",), GAME, "the game's refusal of the representative is another placement's: a gap in the model's average"),
    ("abstraction/_pattern.py", "PatternBuilder._relaxed_rows", ("NotApplicableError",), GAME, "the game refuses the relaxed reroll at this member: it is not an action of the member, counted in `refused_pairs`"),
    ("abstraction/_pattern.py", "PatternBuilder._relaxed_rows", ("OutOfScopeError",), GAP, "a model gap at a member of a relaxed draw: left out of the key only where `_gap_everywhere` says no member can take it, else the build refuses"),
    ("abstraction/_pattern.py", "_Universe._seed_named", ("NotApplicableError",), GAME, "the game refuses the offered action on the empty probe item: it adds no mod by name there, nothing is seeded"),
    ("abstraction/_pattern.py", "Pattern._ok", ("OutOfScopeError",), GAP, "a model gap while building the item of a member is raised: whether the member is an item is not known, so none is left out"),
    ("abstraction/_pattern.py", "PatternBuilder._offers_of_key", ("NotApplicableError",), GAME, "the game refuses the action at this member (its kernel key): it is not an action of the member, counted in `refused_pairs`"),
    ("abstraction/_pattern.py", "PatternBuilder._offers_of_key", ("OutOfScopeError",), GAP, "a model gap at a member (its kernel key): left out of the key only where `_gap_everywhere` says no member can take it, else the build refuses"),
    ("abstraction/_pattern.py", "PatternBuilder._offers_of_key", ("NotApplicableError",), GAME, "the game refuses the action at this member (its kernel): it is not an action of the member, counted in `refused_pairs`"),
    ("abstraction/_pattern.py", "PatternBuilder._offers_of_key", ("OutOfScopeError",), GAP, "a model gap at a member (its kernel): left out of the key only where `_gap_everywhere` says no member can take it, else the build refuses"),
    ("abstraction/_pattern.py", "PatternBuilder._move", ("NotApplicableError",), GAME, "the game refuses an imprint or a restore at the member asked (#833): a refusal of the key, or the dominated move that reads the member, then asked of another member for an imprint"),
    ("abstraction/_pattern.py", "PatternBuilder._move", ("NotApplicableError",), GAME, "the game refuses the imprint at the other member asked (#833): a refusal of the key, so no member of it takes it"),
    ("abstraction/_pattern.py", "PatternBuilder._move", ("OutOfScopeError",), GAP, "a model gap at an imprint or a restore (none reads the mods): the build refuses, as for any action a member can take"),
    ("abstraction/_pattern.py", "_gap_everywhere", ("NotApplicableError", "OutOfScopeError"), EITHER, "asks whether any member of the key can take the action: a member refused by the game or by a gap cannot, whichever family"),
    ("abstraction/_kernel.py", "Abstraction.reachable", ("NotApplicableError", "OutOfScopeError"), EITHER, "a helper for tests, no caller in src: the states reachable by what can be applied"),
    ("abstraction/_kernel.py", "Abstraction._build", ("NotApplicableError",), GAME, "a game refusal may depend on the family of a fractured mod; a model gap is not asked that"),
    ("abstraction/_kernel.py", "Abstraction._prepare", ("NotApplicableError", "OutOfScopeError"), EITHER, "the refusal of a projection is kept with it and raised again, as it is, for every state that has the projection (#827)"),
    ("abstraction/_kernel.py", "Abstraction.kernel_key", ("NotApplicableError", "OutOfScopeError"), EITHER, "the refusal of a key is kept with its prepared pair and raised again, as it is (#827)"),
    ("abstraction/_kernel.py", "Abstraction._refusal_depends_on_the_family", ("NotApplicableError",), GAME, "the other families of the fractured type are refused too"),
    ("actions/awakener.py", "_awakeners_orb", ("OutOfScopeError",), GAP, "an item class with no influence key lists no orb"),
    ("actions/contract.py", "Action.burn_refusal", ("NotApplicableError", "OutOfScopeError"), EITHER, "the refusal's own text is returned, whichever family"),
    ("actions/fossil.py", "usable_fossils", ("NotApplicableError",), LISTS, "the game: the item takes no resonator, no fossil is listed, silent"),
    ("actions/fossil.py", "usable_fossils", ("OutOfScopeError",), LISTS, "no rule for the item: no fossil is listed, and the listing is told"),
    ("actions/fossil.py", "usable_fossils", ("NotApplicableError",), LISTS, "the game: the item refuses this fossil, silent"),
    ("actions/fossil.py", "usable_fossils", ("OutOfScopeError",), LISTS, "no rule for this fossil on the item: not listed, and the listing is told"),
    ("actions/fossil.py", "fossil_actions", ("OutOfScopeError",), LISTS, "no rule for the set (two fossils that each force a mod): not listed, and the listing is told once per pair"),
    ("actions/recombinator.py", "junk_craft_for", ("NotApplicableError",), LISTS, "the game: the bench does not make this craft on the item, not a candidate, silent"),
    ("actions/recombinator.py", "junk_craft_for", ("OutOfScopeError",), LISTS, "no rule for the craft on the item: not a candidate, and the listing is told"),
    ("actions/corruption.py", "_vaal_orb", ("OutOfScopeError",), LISTS, "a Cluster or Timeless Jewel: no rule for its pool, no Vaal Orb is listed, and the listing is told; the game's refusal is the `ValueError` clause after it"),
    ("actions/influence.py", "_influenced_exalted_orbs", ("OutOfScopeError",), LISTS, "an item class with no influence class key (a jewel, a flask): no influenced Exalted Orb is listed, and the listing is told"),
    ("actions/influence.py", "_beast_influence_recipes", ("OutOfScopeError",), LISTS, "an item class with no influence class key (a jewel, a flask): no beast influence recipe is listed, and the listing is told (#1196)"),
    ("actions/influence.py", "BeastInfluenceRecipe.added_draw", ("OutOfScopeError",), GAP, "no pool is modelled for the bare item: no draw is declared, the offer stays terminal (#1196)"),
    ("actions/influence.py", "OrbOfDominance.influence_alike", ("OutOfScopeError",), GAP, "an influence mod whose upgrade the data cannot name: its group is kept apart by mod, and the use itself still raises (#1238)"),
    ("actions/locus.py", "_locus", ("OutOfScopeError",), LISTS, "a Cluster or Timeless Jewel, an empty pool or one with no second draw: no Locus is listed, and the listing is told; the game's refusal is the `ValueError` clause after it"),
    ("actions/scope.py", "base_refusal", ("NotApplicableError", "OutOfScopeError"), EITHER, "refused before the base was asked, whichever family: this probe item proves nothing, the next is asked (#848); `UnmodelledBase` is caught before it"),
    ("actions/socket_colours.py", "ChromaticOrb.burn_refusal", ("NotApplicableError", "OutOfScopeError"), EITHER, "the refusal's own text is returned, whichever family"),
    ("planner/_approx.py", "BlockModel._build", ("NotApplicableError",), RECORDS, "a game refusal in a block: silent"),
    ("planner/_approx.py", "BlockModel._build", ("OutOfScopeError",), RECORDS, "a model gap in a block: written"),
    ("planner/_approx.py", "ExactModel.actions", ("NotApplicableError",), RECORDS, "a game refusal in an expanded state: silent"),
    ("planner/_approx.py", "ExactModel.actions", ("OutOfScopeError",), RECORDS, "a model gap in an expanded state: written"),
    ("cli/_benchmark_use.py", "per_use_of", ("NotApplicableError", "OutOfScopeError"), EITHER, "the action cannot be used at the divergence state, for either reason: the row of the benchmark says so in the words of the refusal and goes on"),
    ("cli/_benchmark_use.py", "one_step_short", ("NotApplicableError", "OutOfScopeError"), EITHER, "a bench craft that cannot be used on this state is not a sure step to the target; nothing is left out of a plan and nothing is written"),
    ("planner/_offer_kinds.py", "_raised", ("NotApplicableError",), GAME, "the game refuses the offer on the bare item: set aside as inapplicable"),
    ("planner/_offer_kinds.py", "_raised", ("OutOfScopeError",), GAP, "no rule on the bare item proves nothing for the states: the offer stays in the search"),
    ("planner/_offer_kinds.py", "_raised_add", ("OutOfScopeError",), GAP, "a declared draw whose pool the bound has no argument for (a family on both sides): no bound, the offer stays terminal (#1074)"),
    ("planner/_offer_kinds.py", "_raised_add", ("NotApplicableError",), GAME, "the game refuses the addition at the bare item: one that keeps every mod (`Reads.variants`) is set aside, the bare item having the most room of the shape (a Regal Orb on a Rare, #973); any other proves nothing for a state holding more mods and stays terminal"),
    ("planner/_offer_kinds.py", "_raised_add", ("OutOfScopeError",), GAP, "no rule for the addition at the bare item proves nothing for the states: the offer stays in the search as a terminal one"),
    ("planner/_offer_kinds.py", "_raised_implicit", ("NotApplicableError", "OutOfScopeError"), EITHER, "a refusal of an implicit change at the bare item, by the game or by a gap, is not read as a proof for the states: the offer stays terminal (#1074)"),
    ("actions/eldritch.py", "EldritchExaltedOrb.added_draw", ("OutOfScopeError",), GAP, "no pool is modelled for the bare item: no draw is declared, the offer stays terminal (#1074)"),
    ("actions/beast_mods.py", "BeastSideSwap.added_draw", ("OutOfScopeError",), GAP, "no pool is modelled for the bare item: no draw is declared, the offer stays terminal (#1074)"),
    ("actions/eldritch.py", "EldritchExaltedOrb.added_draw", ("NotApplicableError",), GAME, "the item takes no Eldritch currency (its class, an influence, a corruption): no draw is declared (#1074)"),
    ("planner/_offer_kinds.py", "through_listing", ("NotApplicableError",), GAME, "the game refuses the draw at the listing: it never follows a restart"),
    ("planner/_offer_kinds.py", "through_listing", ("OutOfScopeError",), GAP, "no rule for the draw at the listing proves no chance: the restart counts as landing (pbar 1) and the walk writes its gap"),
    ("planner/_offer_floor.py", "OfferFloors._rarities", ("NotApplicableError", "OutOfScopeError", "ItemError", "ValueError"), EITHER, "an offer refused at the shape's item, by the game, a gap or the data, is asked at its bare item; refused at both it leaves no item of another rarity, as `reached_items` reads it (#973)"),
    ("planner/_missing_mods.py", "_Build._listing_draw", ("NotApplicableError",), GAME, "the game refuses the draw at the listing: it is never used after a restart and puts no term in h(L) (#1552)"),
    ("planner/_missing_mods.py", "_Build._listing_draw", ("OutOfScopeError",), GAP, "no rule for the draw at the listing: it counts its price alone in h(L), a weaker and sound term (#1552)"),
    ("planner/_missing_mods.py", "_Build._likelihood", ("NotApplicableError",), GAME, "the game refuses the likelihood reforge at the shape's bare item: it puts no term in the table's min there (#1496)"),
    ("planner/_missing_mods.py", "_Build._likelihood", ("OutOfScopeError",), GAP, "no rule at the bare item: the reforge's outcomes may leave the shape, so it is a CUT of the table (#1496)"),
    ("planner/_missing_mods.py", "_Build._bare_law", ("NotApplicableError",), GAME, "the game refuses the likelihood reforge at the shape's bare item: every item at the empty room is reforged as that item, so it is refused there too and puts no term in the table's min at that room (#1812)"),
    ("planner/_missing_mods.py", "_Build._bare_law", ("OutOfScopeError",), GAP, "no rule for the reforge at the shape's bare item: its exact law at the empty room is not known, so it is a CUT there (h <= its price), a weaker and sound term (#1812)"),
    ("planner/_missing_mods.py", "_Build._prepare_draws", ("OutOfScopeError",), GAP, "a draw's pool the bound cannot range over: the offer is a CUT of the table (#1496)"),
    ("planner/_missing_mods.py", "_Build._raise", ("NotApplicableError",), GAME, "an erasing reroll the game refuses at the shape's bare item is refused at every state of the shape (the floors' premise (1)): no term in the table's min (#1496)"),
    ("planner/_missing_mods.py", "_Build._raise", ("OutOfScopeError",), GAP, "no rule at the bare item: the reroll is a CUT of the table (h <= its price), a weaker and sound term (#1496)"),
    ("planner/_missing_mods.py", "refused_by_shape", ("NotApplicableError",), GAME, "the probe's refusal: read with no poisoned field, it is the game's refusal at every in-model state of the shape (#1496)"),
    ("planner/_offer_floor.py", "OfferFloors._passed", ("NotApplicableError",), GAME, "the game refuses the reroll at the bare item: it never applies in the shape and passes no leaf; an addition's refusal proves nothing, so it may pass the leaf (#973)"),
    ("planner/_offer_floor.py", "OfferFloors._passed", ("OutOfScopeError",), GAP, "no rule at the bare item proves nothing: the leaf may pass, so it is no dead leaf (#973)"),
    ("planner/_decide.py", "coarse_cause", ("OutOfScopeError",), GAP, "an action that declares no block invariance gives no coarse level; its text is the reason"),
    ("planner/_donors.py", "DonorModel._candidate", ("NotApplicableError",), RECORDS, "a game refusal: silent"),
    ("planner/_donors.py", "DonorModel._candidate", ("OutOfScopeError",), RECORDS, "a model gap: written"),
    ("planner/_foresight.py", "PlanSites._build", ("NotApplicableError", "OutOfScopeError"), EITHER, "an option of a Hinekora's Lock the game refuses or the model has no rule for is no option there; it errs against the Lock and nothing is written (#762)"),
    ("cli/_main.py", "main", ("TargetError", "DataError", "PriceFileNotFound", "PlanError", "NotApplicableError", "OutOfScopeError", "ConvergenceError", "ValueError", "OSError"), EITHER, "one `Error:` line with the text of whichever error stopped the run"),
    ("web/_work.py", "run_job", ("TargetError", "DataError", "PriceFileNotFound", "PlanError", "NotApplicableError", "OutOfScopeError", "ConvergenceError", "ValueError", "OSError"), EITHER, "the website's job fails with the text of whichever error stopped the plan, as the command's `Error:` line (#961)"),
    ("planner/_offers.py", "_roll_limit_can_matter", ("NotApplicableError", "OutOfScopeError"), EITHER, "a pool that cannot be built is no proof the mod is out of reach, so the orb stays and nothing is left out"),
    ("planner/_offers.py", "_implicits_made", ("NotApplicableError", "OutOfScopeError"), EITHER, "an Ember or an Ichor the start item cannot take reaches no grade: what refuses it (the base, its class, influence, corruption) holds for every later item too"),
    ("planner/_offers.py", "_gives_quality_wanted", ("NotApplicableError",), GAME, "the game refuses the quality action on the start item without its quality (a corrupted item, another class): it gives no quality on any later item either, so it is left out (#159)"),
    ("planner/_offers.py", "_gives_quality_wanted", ("OutOfScopeError",), GAP, "a quality action the model cannot read is kept: nothing is left out on a doubt (#159)"),
    ("planner/_offers.py", "_told_families", ("ItemError", "NotApplicableError", "OutOfScopeError"), EITHER, "a probe item whose pool cannot be built (an influence the base refuses, a model gap) gives no draw, so no family to tell apart there (#886)"),
    ("planner/_offers.py", "reached_by", ("ItemError", "NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "an action that leaves nothing at an item (the game refuses it, no rule covers it, the data cannot build it: a missing mod or bench option) is no way to another rarity there; at plan time it is refused at that item too (#973)"),
    ("planner/_offers.py", "restarts_at", ("NotApplicableError", "OutOfScopeError"), EITHER, "the model's own Scouring refused at a state (the game refuses it, or no rule covers it) does not take the item back to the start: the wipe of a given start is not legal there (#1691)"),
    ("planner/_offers.py", "_influenced", ("ItemError", "ValueError", "OutOfScopeError"), EITHER, "an influence the item model or the item's class cannot hold (a flask, a jewel: `item_tags` refuses it) gives no probe: no item of the base can hold it, so it proves nothing about a label (#2128)"),
    ("planner/_offers.py", "unmodelled_labels", ("NotApplicableError", "OutOfScopeError", "ItemError", "ValueError"), EITHER, "an influenced probe the catalog cannot list (refused, no rule, the data cannot build it) makes no label known; a label no probe bears is still refused as unknown (#2128)"),
    ("planner/_offers.py", "taken_with_influence", ("NotApplicableError", "OutOfScopeError", "ItemError", "ValueError"), EITHER, "an influenced probe the catalog cannot list proves nothing either way: a label only it would bear stays out of reach, as the listing by rarity says (#2128)"),
    ("planner/_offers.py", "donor_wants", ("OutOfScopeError", "NotApplicableError"), EITHER, "an Awakener's Orb whose donor cannot be read (#832) is kept, so that its donor's search (`_awakener.solve_donors`) leaves it out and says why"),
    ("planner/_packed.py", "walk", ("NotApplicableError",), RECORDS, "a game refusal: silent"),
    ("planner/_packed.py", "walk", ("OutOfScopeError",), RECORDS, "a model gap: written"),
    ("planner/_envelope_plan.py", "CraftingProblem.kernel_key", ("NotApplicableError",), RECORDS, "a game refusal: silent (the search leaves the offer out of the state, as the walk does)"),
    ("planner/_envelope_plan.py", "CraftingProblem.kernel_key", ("OutOfScopeError",), RECORDS, "a model gap: written in `Abstraction.gaps`, the offer is left out of the state"),
    ("planner/_envelope_plan.py", "CraftingProblem.kernel", ("NotApplicableError",), RECORDS, "a game refusal: silent"),
    ("planner/_envelope_plan.py", "CraftingProblem.kernel", ("OutOfScopeError",), RECORDS, "a model gap: written in `Abstraction.gaps`"),
    ("planner/_plan.py", "make_plan", ("QualityFinishRefused", "ImplicitFinishRefused", "OutOfScopeError"), GAP, "the quality or implicit finish cannot be planned (#159, #1231): no catalyst of the type asked or no Blessed Orb is offered or priced, no roll reaches the wish, or the model has no rule for the orb on the item; the text becomes the `PlanError`"),
    ("planner/_implicit_finish.py", "chance_of_meeting", ("NotApplicableError",), GAME, "the game refuses the Blessed Orb on the item (corrupted, no ranged implicit): the finish is refused and says why"),
    ("planner/_implicit_finish.py", "plan_implicit_finish", ("OutOfScopeError",), GAP, "the model has no rule for the Blessed Orb on the item (an Eldritch implicit): the finish is refused and says why"),
    ("planner/_quality_finish.py", "quality_law", ("NotApplicableError",), GAME, "the game refuses the catalyst on the item (#1234: the chain of the finish step, as `mean_uses` walks it): the finish is refused and says why"),
    ("planner/_entry.py", "_search", ("PlanError",), EITHER, "the first time limit's run was refused, whichever family or error it was (#1712): a stop with no plan yet, or an unusable plan whose search had not finished, plans on to the second limit; any other refusal is raised as it is"),
    ("planner/_entry.py", "_search", ("PlanError",), EITHER, "the second time limit's run was refused, whichever family or error it was (#1712): the plan of the first limit is kept and its record says so; with no plan of the first limit the refusal is raised as it is"),
    ("planner/_entry.py", "_answer", ("PlanError",), EITHER, "the group of methods a hint named was refused, whichever family or error it was (#1927): a stop with no plan or a refusal of its methods alone; the usual search runs all the same and the answer's record says how the hint's group ended"),
    ("planner/_entry.py", "_answer", ("PlanError",), EITHER, "the usual search after a hint's group was refused, whichever family or error it was (#1927): the hint's plan is the answer and its record says so; with no plan of the hint's group the refusal is raised as it is"),
    ("planner/_hint.py", "check_hint", ("ValueError",), EITHER, "the hint names a method the catalog does not know for this item or the planner cannot use yet (`_offers._split_names`): the hint is refused by name before any search (#1927)"),
    ("planner/_entry.py", "guide_plan", ("QualityFinishRefused", "ImplicitFinishRefused", "OutOfScopeError"), GAP, "the finish a guide's route leaves to after its mods cannot be planned (#1234): no catalyst or Blessed Orb of the kind asked is priced, or no roll reaches the wish; the text becomes the `PlanError`"),
    ("planner/_quality_finish.py", "mean_uses.mean", ("NotApplicableError",), GAME, "the game refuses the catalyst on the item (not a ring, an amulet or a belt; corrupted): the finish is refused and says why"),
    ("planner/_plan.py", "_make_plan", ("FinishRefused", "OutOfScopeError", "ArithmeticError"), GAP, "the socket finish cannot be planned (#231): its start sockets are not stated, the goal is corrupted, a mod action changes sockets, no offered action completes it, the base has no colour weights, or it did not settle; the text becomes the `PlanError`"),
    ("planner/_plan.py", "_make_plan", ("OutOfScopeError", "NoPolicy", "BoundError", "ConvergenceError"), GAP, "the envelope search cannot answer this target: the bound has no members for it (#507), no policy closed, the bound fell, or the solver could not certify the plan of a stopped search; the text becomes the `PlanError`"),
    ("planner/_plan.py", "offer_groups.added", ("ValueError", "OutOfScopeError"), EITHER, "a model of one offer alone is refused (an unveil offer needs a junk reader): the offer is a group of its own and its round says what the full model makes of it (#1069)"),
    ("planner/_recipe_plan.py", "PlanWorld.refusal", ("NotApplicableError",), GAME, "why the game refuses a short recipe's action on an item (#2260): its own words, said on the step's refused line"),
    ("planner/_recipe_plan.py", "PlanWorld.use", ("NotApplicableError",), GAME, "the game refuses a short recipe's action on an item (#1816): the step's visible refused line takes the item, at no cost"),
    ("planner/_recipe_plan.py", "PlanWorld.use", ("OutOfScopeError",), GAP, "the model has no rule for a short recipe's action on an item (#1816): never priced as a refusal; the recipe is refused with the gap's words (`RecipeRefused`, 'not modelled')"),
    ("planner/_rounds.py", "widen.attempt", ("ValueError",), EITHER, "a round's `PlanError` (a model gap or a game refusal raised as one) is that round's refusal: it is recorded with its text and the round is not counted as closed, so the answer proves nothing over its methods (#1069)"),
    ("planner/_plan.py", "widened_plan.run", ("PlanError",), EITHER, "a round's plan was refused, whichever family or error it was: a net that stopped the search becomes the round's stop, a search that proved no plan of its offers becomes the round's `NoPlan`, and any other refusal goes on as the round's refusal, recorded with its text (#1069)"),
    ("planner/_rounds.py", "figure_of", ("ValueError", "BudgetExceeded", "NoPlan", "Stopped"), EITHER, "a group's floors could not be worked out (its offers were refused, or a net ended the work first): the group has no figure and goes after those with one; its round says why itself (#1135)"),
    ("planner/_growth.py", "OfferTable._read_shape", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "an offer whose kind, outcomes' rarities or chance on a wanted mod cannot be read at a shape (the game refuses it there, the model has no rule for it, the data cannot build it) has none read there: the growth only names what a round holds first, and the offer's own widening round searches it and says what the model makes of it (#1414)"),
    ("planner/_growth.py", "OfferTable._read_shape", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "an offer whose kind, outcomes' rarities or chance on a wanted mod cannot be read at a shape (the game refuses it there, the model has no rule for it, the data cannot build it) has none read there: the growth only names what a round holds first, and the offer's own widening round searches it and says what the model makes of it (#1414)"),
    ("planner/_growth.py", "OfferTable._read_shape", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "an offer whose kind, outcomes' rarities or chance on a wanted mod cannot be read at a shape (the game refuses it there, the model has no rule for it, the data cannot build it) has none read there: the growth only names what a round holds first, and the offer's own widening round searches it and says what the model makes of it (#1414)"),
    ("planner/_growth.py", "OfferTable._read_shape", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "an offer whose kind, outcomes' rarities or chance on a wanted mod cannot be read at a shape (the game refuses it there, the model has no rule for it, the data cannot build it) has none read there: the growth only names what a round holds first, and the offer's own widening round searches it and says what the model makes of it (#1414)"),
    ("planner/_growth.py", "OfferTable._fans_at", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "an addition whose outcomes or declared draw cannot be read at a shape (the game refuses it there, the model has no rule for it, the data cannot build it) is not read as fanning out there: it keeps its place among the roles, and its own widening round searches it (#1440)"),
    ("planner/_growth.py", "OfferTable._read_shape", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "an addition refused at the bare item of a shape (a Harvest add and remove craft has nothing to remove there) has no figure there, which says nothing of the items that hold more: its chance is read at an item of the shape where it acts (`_chance_at_item`, #1888)"),
    ("planner/_growth.py", "OfferTable._fans_at", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "an addition refused at an item of the shape filled with one mod (`_filled`) is read at the next one; refused at the shape's own item, it is not read as fanning out there, as before (#1888)"),
    ("planner/_growth.py", "OfferTable._chance_at_item", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "an addition refused at this item of the shape (the shape's own, or one filled with a mod) has no chance read there; the next item is read (#1888)"),
    ("planner/_growth.py", "OfferTable._chance_at_item", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "a result of the addition the model cannot compress adds nothing to its chance: the figure only orders what a round holds first (#1888)"),
    ("planner/_growth.py", "OfferTable._filled", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "a shape whose own pool cannot be built has no item filled with a mod: an addition refused at its bare item has no chance read there, as before (#1888)"),
    ("planner/_growth.py", "OfferTable._filled", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "a mod of the pool the item cannot hold is not the one it is filled with; the next is tried (#1888)"),
    ("planner/_growth.py", "OfferTable.item_mod_ids", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "a shape whose own pool cannot be built (the game refuses it there, the model has no rule for it, the data cannot build it) adds no mod to the mods the item can hold: the mods the offers name and the other shapes' pools still give a wanted mod its side, and with none `side_of` reads every mod that passes it, as before (#1502)"),
    ("planner/_growth.py", "OfferTable._read_under_lock", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "the item under a lock cannot be made or read on the model (no room for a waited mod, a lock that names no mod, a state the model refuses): no reroll is read under that lock, so the lock role names the lockers alone there (#1420)"),
    ("planner/_growth.py", "OfferTable._read_under_lock", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "a reroll refused at the item under the lock (an essence on a locked item) or out of the model's scope there is not ranked under it (#1420)"),
    ("planner/_growth.py", "OfferTable._read_declarations", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "an offer whose declarations cannot be read at the start item declares nothing to the growth: no role names it, and its own widening round searches it (#1414)"),
    ("planner/_growth.py", "OfferTable._read_declarations", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "an offer whose inputs cannot be read at the start item (the game refuses it there, the model has no rule for its second item) brings no wanted mod to the seed: its own widening round searches it, and says what it makes of it (#2208)"),
    ("planner/_growth.py", "OfferTable.terminal_makers", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "a terminal offer whose outcomes or their chance on a wanted mod cannot be read at a shape's item (the game refuses it there, the model has no rule for it, the data has no such mod) is not seeded by that reading: its exact results there are read next (`_chance_at_item`), and its own widening round searches it (#2287)"),
    ("planner/_growth.py", "OfferTable.donor_seed", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "a bringer whose second item cannot be read (it names none, or no one; the model has no rule for it) adds nothing of its donor to the seed: the bringer itself is still in it, and where its donor is searched the plan says why it is left out (#2208, `_awakener.solve_donors`)"),
    ("planner/_growth.py", "OfferTable.donor_seed", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "a second item whose table cannot be read from its start (the game refuses the start, the model cannot compress it) adds nothing of it to the seed: the seed only orders what the first round holds (#2208)"),
    ("planner/_plan.py", "rounds_grower", ("ValueError", "OutOfScopeError", "NotApplicableError", "BudgetExceeded"), EITHER, "the growth's table of the offers could not be read (a model refused, the game or the data refused an item, a net was spent reading it): the growth is off and main's widening rounds plan, saying themselves what the model makes of the offers and what a net stopped (#1414)"),
    ("planner/_plan.py", "start_refusals", ("NotApplicableError",), GAME, "the game refuses the offer at the start item: its reason is said in the answer of a search that proved no plan, with the method's label (#2222, OR-13)"),
    ("planner/_plan.py", "start_refusals", ("OutOfScopeError", "ValueError"), EITHER, "whether the offer can be used at the start cannot be told (a model gap, an item the data cannot build): nothing is added to the search's own words (#2222)"),
    ("planner/_plan.py", "plan_without", ("PlanError",), EITHER, "the plan of the cheap offers alone (the price cut's premise) was refused, whichever family or error it was: nothing is cut and the full search answers, saying any refusal it meets itself (#1069)"),
    ("planner/_starts.py", "plain_candidate", ("PlanError",), EITHER, "the start item's price could not be resolved: the row of the start option says the error's text as its source and has no price"),
    ("planner/_starts.py", "_plan_candidate", ("PlanError",), EITHER, "a start option's plan was refused, whichever family or error it was: its row has no plan and shows the error's text"),
    ("planner/_starts.py", "break_even.crafting_at", ("PlanError",), EITHER, "the plan of an unpriced start option's break-even was refused, whichever family or error it was: its row says the break-even was not worked out, with the error's text (#354)"),
    ("planner/_plan.py", "reading_search.search", ("OutOfScopeError", "NoPolicy", "BoundError", "ConvergenceError"), GAP, "the envelope search of one reading of a rule axis cannot answer, as the plan's own search (#1111): the bound has no members for it, no policy closed, the bound fell, or the solver could not certify the plan of a stopped search; the states it knew are counted and the text becomes the `PlanError`"),
    ("planner/_plan.py", "solve_each_reading", ("OutOfScopeError", "ConvergenceError"), GAP, "a reading's model has no rule outside the kernel's own gap records, or its solve did not converge: the text becomes the `PlanError` (#589)"),
    ("planner/_prune.py", "keyed_offers", ("NotApplicableError",), RECORDS, "a game refusal: silent"),
    ("planner/_prune.py", "keyed_offers", ("OutOfScopeError",), RECORDS, "a model gap: written"),
    ("planner/_prune.py", "solver_actions", ("NotApplicableError",), RECORDS, "a game refusal: silent"),
    ("planner/_prune.py", "solver_actions", ("OutOfScopeError",), RECORDS, "a model gap: written"),
    ("cli/_route.py", "_decide", ("NotApplicableError", "OutOfScopeError"), EITHER, "the route's rule cannot be used here, and the line says why"),
    ("cli/_route_card.py", "page_tiers", ("OutOfScopeError",), GAP, "an item class with no influence pool has no influenced tiers: the page reads the base's tiers, as `targets` does (#980)"),
    ("cli/_route_completion.py", "losses_at_item.refused", ("NotApplicableError", "OutOfScopeError"), EITHER, "the action cannot be used on this item, for either reason: the check of a completed route counts it as refused"),
    ("cli/_route_completion.py", "waste_at_item", ("NotApplicableError", "OutOfScopeError"), EITHER, "the rule's action cannot be used on this item, for either reason: the waste check passes to the next rule or finds none (#1928)"),
    ("cli/_route_packed.py", "_Reading.action", ("NotApplicableError", "OutOfScopeError"), EITHER, "the route has no action here; the gap line says the game refuses it or the walk left it out"),
    ("cli/_route_packed.py", "_Reading.action", ("NotApplicableError", "OutOfScopeError"), EITHER, "that offer is not a twin here"),
    ("cli/_route_packed.py", "walk_route.act", ("NotApplicableError", "OutOfScopeError"), EITHER, "the route's rule cannot be used here on its own reach (#986), and the gap line says why"),
    ("cli/_route_packed.py", "route_label", ("NotApplicableError", "OutOfScopeError"), EITHER, "the route has no action at this state of the plan: a gap, not a divergence"),
    ("cli/_route_sim.py", "route_policy.policy", ("NotApplicableError", "OutOfScopeError"), EITHER, "the rule's action cannot be used on this item: a gap of the route"),
    ("cli/_route_reforge.py", "reforged_start", ("NotApplicableError", "OutOfScopeError"), EITHER, "the plan's first step refuses the Normal start or the Rare item it makes: it is no reforge of both, and the buy step stays as it was (#1673)"),
    ("targets/corrupted.py", "CorruptedResolver._pools", ("NotApplicableError", "OutOfScopeError"), EITHER, "the target cannot ask for `corrupted: true` here, and the error says why"),
    ("actions/fracture.py", "FracturingOrb.refusal_by_count", ("OutOfScopeError",), GAP, "a base the model does not cover: no refusal by count is declared there, and `outcomes` raises the gap itself (#2343)"),
    ("actions/exalted.py", "ExaltedOrb.refusal_by_count", ("OutOfScopeError",), GAP, "a base or an influenced class the model does not cover: no refusal by count is declared, and `outcomes` raises the gap itself (#2343)"),
    ("actions/exalted.py", "ExaltedOrb.refusal_by_count", ("NotApplicableError",), GAME, "the full item is refused by `outcomes`: the declared refusal is that one (#2343)"),
    ("actions/exalted.py", "ExaltedOrb.refusal_by_count", ("OutOfScopeError",), GAP, "the pool of a full item raised a model gap before the refusal: no refusal by count is declared (#2343)"),
    ("targets/parse.py", "_Ladder.tiers", ("OutOfScopeError",), GAP, "an item class with no influence key: the tiers of the base"),
    ("targets/start_mods.py", "start_mod_words", ("OutOfScopeError",), GAP, "an influenced item of a class with no influence key: its start mods are not checked, none is refused (#2256, #2271)"),
    ("planner/_awakener.py", "solve_donors", ("NoPolicy", "BoundError", "ConvergenceError", "OutOfScopeError", "NotApplicableError"), EITHER, "an Awakener's Orb whose donor no plan makes (#832): no policy reaches the want, the bound or the solve failed, the model has no rule or the game refuses; the orb is left out and the plan says so with the error's text (`no_donor_limit`)"),
    ("planner/_bought_starts.py", "needed_influence_sets", ("OutOfScopeError",), GAP, "an item class with no influence key lists no influenced base, and the refusal says so"),
    ("targets/floor.py", "_change_points", ("NotApplicableError", "OutOfScopeError"), EITHER, "no pool to read, so every level counts and nothing is left out"),
    ("prices/spends.py", "spends", ("NotApplicableError", "OutOfScopeError"), EITHER, "the walk only collects the names a kind spends, and no plan is made from it: a kind that cannot list one probe item, for either reason, is asked on the others, and the test of the walk holds that every kind in scope is reached (#885)"),
]
# Clauses that catch the refusals through their parent `ValueError` (both families are ValueErrors) or through a tuple constant (`ROUTE_ERRORS`), in the
# packages that walk, solve and plan. Listed so they are not forgotten; `NOT_A_REFUSAL` says no action is called inside, or that the error is not a refusal.
NOT_A_REFUSAL = "not a refusal"
OTHERS: list[tuple[str, str, tuple[str, ...], str, str]] = [
    ("abstraction/_bound.py", "declared_bounds", ("ItemError", "ValueError"), NOT_A_REFUSAL, "`_item_of` of a bare state that no item has: no declared bound, the floors start at pbar 1 (#1073); no action is called"),
    ("abstraction/_pattern.py", "Pattern._ok", ("ValueError", "ItemError"), NOT_A_REFUSAL, "`_item_of` of a state that no item has (two slots of a family, more slots than families): the member is not an item; no action is called"),
    ("actions/socket_colours.py", "BenchSocketColours.socket_rule", ("ValueError",), NOT_A_REFUSAL, "the bench data has no option for this socket craft: it gives no rule, so the socket finish does not offer it (#231); no action is called"),
    ("actions/socket_orbs.py", "BenchSocketCount.socket_rule", ("ValueError",), NOT_A_REFUSAL, "the bench data has no option for this socket craft: it gives no rule, so the socket finish does not offer it (#231); no action is called"),
    ("actions/socket_orbs.py", "BenchSocketLinks.socket_rule", ("ValueError",), NOT_A_REFUSAL, "the bench data has no option for this socket craft: it gives no rule, so the socket finish does not offer it (#231); no action is called"),
    ("abstraction/_prime.py", "prime", ("ValueError",), EITHER, "a request `kernel` would refuse is left to `kernel`, which raises it in its own order"),
    ("abstraction/_coarse.py", "Coarsening._name", ("ValueError",), NOT_A_REFUSAL, "`Action.label` of an unknown id: the repr is shown instead"),
    ("abstraction/_estimate.py", "_Pilot._name", ("ValueError",), NOT_A_REFUSAL, "`Action.label` of an unknown id: the repr is shown instead"),
    ("abstraction/_estimate.py", "_Pilot.walked_kernel", ("ValueError",), NOT_A_REFUSAL, "after the clause for both families: a kernel error that is no refusal makes the forecast refuse (`EstimateRefused`)"),
    ("abstraction/_kernel.py", "Abstraction._item_of_view", ("ValueError",), EITHER, "what `_item_of` raised for a view (a state that is no item, or a refusal) is kept and raised again, as it is, for every action prepared on the view (#935)"),
    ("abstraction/_kernel.py", "Abstraction._junk_profile", ("ValueError",), EITHER, "a state that is no item has no refusal class here: its pair is asked of `kernel_key`, which raises what `_item_of_view` raised (#1256)"),
    ("abstraction/_kernel.py", "Abstraction.refused_by_count", ("ValueError",), EITHER, "a state that is no item is refused by count by nothing: its pair is asked of `kernel_key`, which raises what `_item_of` raised (#2343)"),
    ("abstraction/_kinds.py", "Kinds._mod_of", ("ValueError",), EITHER, "what the search for a slot's mod raised (no mod of the family fits the base) is kept and raised again, as it is, for every item built with that slot (#1170)"),
    ("abstraction/_kinds.py", "Kinds._named_only", ("ValueError",), EITHER, "the data holds no ordinary mod of the family on that side: the slot has no mod to stand for it, and `representative` goes on to refuse the state as it did (#1290)"),
    ("abstraction/_kernel.py", "Abstraction._refusal_depends_on_the_family", ("ItemError", "ValueError"), NOT_A_REFUSAL, "the item cannot be built with another family: no other family is left to try; no action is called"),
    ("actions/corruption.py", "_vaal_orb", ("ValueError",), EITHER, "after the clause for a model gap, so no model gap reaches it: a class with no corrupted pool (the game) or a base the data lacks lists no Vaal Orb, silent"),
    ("actions/locus.py", "_locus", ("ValueError",), EITHER, "after the clause for a model gap, so no model gap reaches it: a class with no corrupted pool (the game) or a base the data lacks lists no Locus of Corruption, silent"),
    ("actions/recombinator.py", "Recombinator.outcomes", ("TypeError", "ValueError", "OverflowError"), NOT_A_REFUSAL, "the exponent of the reading is no number; no action is called"),
    ("cli/_benchmark.py", "benchmark_main", ("DataError", "ValueError", "OSError"), EITHER, "one `Error:` line with the text of whichever error stopped the command"),
    ("cli/_benchmark.py", "_guide_own_plan", ("PlanError",), EITHER, "the guide's own plan, read when its walk on the site plan passed the run's memory net (#1600), cannot be made: the entry says so in `guide_not_evaluable` and the plan stands, as for `_guide_plan_of`"),
    ("cli/_benchmark.py", "_guide_plan_of", ("PlanError",), EITHER, "the guide's route of a site plan cannot be priced on its own offers (an action the model does not hold, #1442, or another refusal of its plan): the entry says so by name in `guide_not_evaluable` and the plan stands"),
    ("cli/_page_main.py", "page_main", ("DataError", "PlanFileError", "RouteError", "PlanError", "OSError"), EITHER, "one `Error:` line and exit 1: a saved plan that cannot be read, a route file that cannot be read, or a guide that cannot be priced on its own offers (an action the model does not hold, #1442, #1305)"),
    ("cli/_page_main.py", "page_main", ("ValueError", "KeyError", "TypeError", "IndexError"), NOT_A_REFUSAL, "the `--recipe` file read as JSON and as a draft (#2094): one `Error:` line and exit 1; no action is called"),
    ("cli/_benchmark.py", "run_route", ("ValueError", "OSError", "DataError", "PriceFileNotFound", "ConvergenceError"), EITHER, "`ROUTE_ERRORS`: ValueError is the parent of both families and of every other error of a route; the entry carries the text of whichever"),
    ("planner/_decide.py", "measure_solve_rate_detail", ("ConvergenceError", "ValueError"), NOT_A_REFUSAL, "the solver on the pilot graph; it calls no action. Written as the reason the rate was guessed (M2)"),
    ("planner/_plan.py", "_make_plan", ("ValueError",), EITHER, "`offers_for` failed: the text becomes the `PlanError`, whichever family or error it was"),
    ("planner/_plan.py", "_make_plan", ("ValueError",), EITHER, "`climb` found no level: the text becomes the `PlanError`, whichever family or error it was"),
    ("cli/_main.py", "_limit", ("ValueError",), NOT_A_REFUSAL, "a `--time-limit` or `--memory-limit` that is not a number: the command says so (#825)"),
    ("cli/_reference_guide.py", "reference_beside", ("RouteError", "PlanError"), EITHER, "the guide's route of a reference craft cannot be read or priced on its own offers (an action the model does not hold, #1442): the page's block says why it is not compared, beside the figure its file records when it records one, and the plan stands (#1584, #1699)"),
    ("cli/_report.py", "_leaf_chance", ("ValueError",), EITHER, "the chance of one use is left out of the line; display only, no plan is changed"),
    ("cli/_route_view.py", "_View.crafted_leaf", ("ValueError",), NOT_A_REFUSAL, "a wanted mod's line, read as `leaf_text` reads it: no action is called"),
    ("cli/_route_view.py", "_View.leaf_text", ("ValueError",), NOT_A_REFUSAL, "the trade site's stat list: no action is called"),
    ("cli/_route_view.py", "_View.player_words", ("ValueError",), NOT_A_REFUSAL, "a leaf's side for a row's words, as `leaf_text` reads it: no action is called (#1709)"),
    ("cli/_route_view.py", "_View.player_words", ("ValueError",), NOT_A_REFUSAL, "the same, for a lower tier said on its side (#1709)"),
    ("cli/_route_player.py", "trust_lines", ("AttributeError", "ValueError"), EITHER, "an action whose claims cannot be read lists no rule taken on trust by its step; the page's approximate inputs still list every claim (#1709)"),
    ("cli/_route_view.py", "_View.player_words", ("ValueError",), NOT_A_REFUSAL, "a leaf's side for the words 'no lower tier of X' on a counted side (#1741): no action is called"),
    ("cli/_route_view.py", "_View._leaf_mod_text", ("ValueError",), NOT_A_REFUSAL, "a leaf's mod text for a group's names, as `leaf_text` reads it: no action is called (#1622)"),
    ("cli/_route_view.py", "_View._pick_values", ("ValueError", "NotApplicableError", "OutOfScopeError"), EITHER, "a pick of an unveil offer the saved plan did not keep (its kernel refuses it: not among the enabled actions) or that the item refuses has no value: it is never the plan's choice (R24 step 9)"),
    ("cli/_route_view.py", "_View._start_over", ("NotApplicableError", "OutOfScopeError", "ValueError"), EITHER, "a step whose action's declarations cannot be read at the start item is not read as starting the item over: its row keeps the action's own title (#1600)"),
    ("cli/_route_view.py", "_View.tagged_mods", ("OutOfScopeError", "ValueError", "KeyError"), EITHER, "the base's pool for the legend's tag lines: a start item whose pool cannot be read gets no tag line (#1725)"),
    ("cli/_route_view.py", "_trade_stats", ("OSError", "ValueError", "AttributeError"), NOT_A_REFUSAL, "the recorded stat list on disk: no action is called"),
    ("cli/_route_view.py", "_trade_stats", ("OSError", "ValueError", "KeyError"), NOT_A_REFUSAL, "the stat list shipped with the package (#1716): no action is called"),
    ("cli/_trade.py", "trade_main", ("TradeError", "TargetError", "DataError", "PriceFileNotFound", "ValueError", "OSError"), NOT_A_REFUSAL, "the trade command: no action is called"),
]
SCOPE = {"abstraction", "actions", "planner", "cli", "risk", "solver", "targets", "simulator"}  # the packages that walk, solve and plan


def _names(node) -> tuple[str, ...]:
    if node is None:
        return ()
    if isinstance(node, ast.Tuple):
        return tuple(name for each in node.elts for name in _names(each))
    if isinstance(node, ast.Name):
        return (node.id,)
    if isinstance(node, ast.Attribute):
        return (node.attr,)
    return ()


class _Handlers(ast.NodeVisitor):
    def __init__(self) -> None:
        self.scope: list[str] = []
        self.found: list[tuple[str, tuple[str, ...], ast.ExceptHandler]] = []

    def _enter(self, node) -> None:
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _enter

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        self.found.append((".".join(self.scope) or "<module>", _names(node.type), node))
        self.generic_visit(node)


def handlers_in(path: pathlib.Path) -> list[tuple[str, tuple[str, ...], ast.ExceptHandler]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    constants = {  # a module-level tuple of errors: `except ROUTE_ERRORS` catches what it holds
        target.id: _names(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Tuple)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    finder = _Handlers()
    finder.visit(tree)
    return [(function, constants.get(caught[0], caught) if len(caught) == 1 else caught, node) for function, caught, node in finder.found]


# `ValueError` (the families' parent) and `PlanError`, which `_make_plan` raises a refusal as (its text, the refusal its cause): a clause that catches
# one catches a refusal of either family (#1069). The other errors of `src` that come from `ValueError` are not read yet (#1078).
VALUE_ERRORS = {"ValueError", "PlanError"}


def clauses_found() -> list[tuple[str, str, tuple[str, ...], ast.ExceptHandler]]:
    """Every `except` clause of `src` that names a refusal family, or `ValueError` (their parent) or `PlanError` (a refusal raised as one), in the
    packages that walk, solve and plan.

    A clause that names a tuple constant (`except ROUTE_ERRORS`) is read through it.
    """
    found = []
    for path in sorted(SRC.rglob("*.py")):
        relative = path.relative_to(SRC).as_posix()
        for function, caught, node in handlers_in(path):
            if FAMILY & set(caught) or (VALUE_ERRORS & set(caught) and relative.split("/")[0] in SCOPE):
                found.append((relative, function, caught, node))
    return found


def test_every_clause_names_the_family_it_means():
    found = [(file, function, caught) for file, function, caught, _ in clauses_found()]
    listed = [(file, function, caught) for file, function, caught, _, _ in (*CLAUSES, *OTHERS)]

    assert sorted(found) == sorted(listed)  # a clause added, removed or changed is listed here with the family it means, or this fails
    assert not [clause for clause in found if "ActionError" in clause[2]]  # none catches the parent: it cannot tell the two families apart
    assert all(reason for *_, reason in (*CLAUSES, *OTHERS))


def test_a_clause_that_leaves_an_action_out_of_a_plan_writes_the_gap_and_keeps_the_game_refusal_silent():
    by_place = {}
    for file, function, caught, node in clauses_found():
        by_place.setdefault((file, function), []).append((caught, node))
    records = {(file, function) for file, function, _, family, _ in CLAUSES if family == RECORDS}

    assert len(records) == 8  # keyed_offers, solver_actions, the packed walk, the donors, the block model, the exact model and the two of the envelope search
    for place in records:
        game, gap = [(caught, node) for caught, node in by_place[place] if len(caught) == 1]
        assert game[0] == ("NotApplicableError",) and gap[0] == ("OutOfScopeError",), place
        assert not _writes_a_gap(game[1]), place
        assert _writes_a_gap(gap[1]), place


def test_a_listing_clause_says_a_model_gap_and_keeps_the_game_refusal_silent():
    """Ticket #511: a model gap met while a kind lists its actions is told to the listing (`listing_gap`), and a game refusal there is not."""
    listing = [(file, function, caught, node) for file, function, caught, node in clauses_found() if (file, function, caught) in LISTING_CLAUSES]

    assert len(listing) == len([clause for clause in CLAUSES if clause[3] == LISTS]) == 11  # fossil item x2, fossil x2, set, junk craft x2, Vaal, Locus, influenced Exalted Orb, beast influence recipe
    for file, function, caught, node in listing:
        assert _says_a_listing_gap(node) is (caught == ("OutOfScopeError",)), (file, function, caught)
    for file, function, caught, node in clauses_found():  # the clause after a Vaal Orb's or a Locus' gap is the game's: silent
        if (file, function) in {("actions/corruption.py", "_vaal_orb"), ("actions/locus.py", "_locus")} and caught == ("ValueError",):
            assert not _says_a_listing_gap(node)


LISTING_CLAUSES = {(file, function, caught) for file, function, caught, family, _ in CLAUSES if family == LISTS}


def _says_a_listing_gap(handler: ast.ExceptHandler) -> bool:
    """Whether the clause calls `listing_gap(...)`."""
    return any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "listing_gap" for node in ast.walk(handler))


def _writes_a_gap(handler: ast.ExceptHandler) -> bool:
    """Whether the clause calls `<...>.gaps.note(...)`."""
    for node in ast.walk(handler):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "note":
            owner = node.func.value
            if isinstance(owner, ast.Attribute) and owner.attr == "gaps":
                return True
    return False


def test_the_clauses_that_mean_a_game_refusal_name_only_it():
    meant = {(file, function) for file, function, _, family, _ in CLAUSES if family == GAME}
    for file, function, caught, _ in clauses_found():
        if (file, function) in meant and len(caught) == 1 and caught != ("OutOfScopeError",):
            assert caught == ("NotApplicableError",), (file, function)


def test_the_base_of_the_two_families_cannot_be_raised():
    with pytest.raises(TypeError, match="NotApplicableError .* OutOfScopeError"):
        raise ActionError("refused")
    assert issubclass(NotApplicableError, ActionError) and issubclass(OutOfScopeError, ActionError)
    assert issubclass(ConsumesInputsError, OutOfScopeError) and not issubclass(ConsumesInputsError, NotApplicableError)
    assert str(OutOfScopeError("no rule")) == "no rule"  # the subclasses keep their message


# --- the planted gap: a clause that records ----------------------------------------------------------------------------

LEFT_OUT = "Harvest Reforge Defence"  # an action of R12 that the planted refusal is about


@pytest.fixture
def refusing(monkeypatch):
    """`refusing(error, "kernel_key")`: the offer `LEFT_OUT` raises `error` in `Abstraction.kernel_key` (or `kernel`) from now on; the others are as they are."""

    originals = {name: getattr(Abstraction, name) for name in ("kernel_key", "kernel")}  # a second plant replaces the first, not wraps it

    def plant(error, method="kernel_key"):
        real = originals[method]

        def planted(self, state, action):
            answer = real(self, state, action)  # where the game refuses the offer (a bought listing, whose draw is its only action, #656), it says so
            if action.label(self.data) == LEFT_OUT:
                raise error(f"planted: {error.__name__} for {LEFT_OUT}")
            return answer

        monkeypatch.setattr(Abstraction, method, planted)

    return plant


def plan_of(**options):
    return make_plan(DATA, r12_named(), price_file(), **options)  # the methods of this mechanism, named (#886)


def gaps_of(plan):
    return of_kind(plan.limits, "model-gap")


@pytest.mark.parametrize("method", ["kernel_key", "kernel"])
def test_a_model_gap_is_a_limit_and_a_game_refusal_is_not_in_the_object_walk(refusing, monkeypatch, method):
    if method == "kernel":
        monkeypatch.setattr(_plan, "MERGE_EQUAL", False)  # no key is built, so `solver_actions` meets the refusal in `offer_action`
    refusing(NotApplicableError, method)
    game = plan_of(solver="object")  # the object solver alone: "auto" walks the graph on packed arrays first, which would write the gap too
    refusing(OutOfScopeError, method)
    gap = plan_of(solver="object")

    assert not gaps_of(game) and not game.abstraction.gaps  # the plan is exact under a game refusal, and says nothing
    (limit,) = gaps_of(gap)
    assert limit.labels == (f"{LEFT_OUT} in 1 state",) and "planted: OutOfScopeError" in limit.reason()
    assert limit.guarantee == "The plan is the cheapest among the actions the model can apply in each state. An action the model has no rule for could make it cheaper."
    assert gap.abstraction.gaps.entries() == (Gap(LEFT_OUT, 1, f"planted: OutOfScopeError for {LEFT_OUT}", False),)
    assert LEFT_OUT not in {action.label for action in gap.policy.values()}  # the plan still answers, with the actions the model can apply


def test_a_model_gap_is_a_limit_and_a_game_refusal_is_not_in_the_packed_walk(refusing):
    refusing(NotApplicableError, "kernel")
    game = plan_of(solver="packed")
    refusing(OutOfScopeError, "kernel")
    gap = plan_of(solver="packed")

    assert game.packed is not None and not gaps_of(game)
    (limit,) = gaps_of(gap)
    assert limit.labels == (f"{LEFT_OUT} in 1 state",)


def approximate_plan(monkeypatch, error=None):
    """The coarse fixture of `test_cli_approximate` planned approximately; with `error`, Remove Crafted Mods raises it in every kernel."""
    names = set()
    for action in (*CRAFTS, REMOVE):
        names |= set(offer_of(action, action.label(COARSE), COARSE).resources)
    prices = dataclasses.replace(APPROX_PRICES, prices={name: PriceEntry(2.0, "test") for name in names})
    methods = ("chaos-orb", "remove-crafted-mods", *(craft.label(COARSE) for craft in CRAFTS))  # the run's methods setting (#405)
    target = parse_target(APPROX_TARGET, COARSE, source="t.yaml")
    exact = make_plan(COARSE, target, prices, methods=methods)
    forecast = exact.abstraction.estimate([exact.start], [priced.offer.action for priced in exact.offers])
    pooling = Coarsening.pooling_irrelevant(exact.abstraction, None, exact.start)
    budget = (forecast.seconds(1.0, 1.0) + forecast.coarsened(pooling).seconds(1.0, 1.0)) / 2
    if error is not None:
        real = Abstraction.kernel
        refused = REMOVE.label(COARSE)

        def planted(self, state, action):
            if action.label(self.data) == refused:
                raise error("planted")
            return real(self, state, action)

        monkeypatch.setattr(Abstraction, "kernel", planted)
    return make_plan(COARSE, target, prices, budget=budget, rates=APPROX_RATES, solver="object", methods=methods), REMOVE.label(COARSE)


def test_a_model_gap_in_a_block_is_a_limit_of_an_approximate_answer_that_claims_only_the_gap(monkeypatch):
    game, refused = approximate_plan(monkeypatch, NotApplicableError)
    assert game.approximation is not None and not gaps_of(game)
    monkeypatch.undo()
    gap, refused = approximate_plan(monkeypatch, OutOfScopeError)

    assert gap.approximation is not None
    (limit,) = gaps_of(gap)
    assert any(label.startswith(refused) for label in limit.labels)
    assert all(" group of states" in label or " groups of states" in label for label in limit.labels)  # blocks are counted as blocks, not as item states
    assert WITHIN_GAP in limit.guarantee and not limit.guarantee.startswith("The plan is the cheapest")  # the cheapness is that of the answer that made it


def one_offer(plan):
    return [next(priced for priced in plan.offers if priced.label == LEFT_OUT)]


@pytest.mark.parametrize("error, written", [(NotApplicableError, False), (OutOfScopeError, True)])
def test_the_block_model_writes_a_model_gap_of_a_block_and_not_a_game_refusal(error, written):
    plan = plan_of()

    class Blocks:  # what `BlockModel` asks of a coarsening
        abstraction = plan.abstraction

        def require_invariant(self, action):
            pass

        def variants(self, block, action, bound):
            raise error("planted")

    model = _approx.BlockModel(Blocks(), plan.start, one_offer(plan), "lower")

    assert model.actions(plan.start) == []  # left out of the block either way
    assert bool(plan.abstraction.gaps) is written
    assert not written or plan.abstraction.gaps.entries()[0].label == LEFT_OUT


@pytest.mark.parametrize("error, written", [(NotApplicableError, False), (OutOfScopeError, True)])
def test_the_exact_model_of_a_tail_cut_writes_a_model_gap_of_a_state_and_not_a_game_refusal(monkeypatch, error, written):
    plan = plan_of()
    monkeypatch.setattr(Abstraction, "kernel", lambda self, state, action: (_ for _ in ()).throw(error("planted")))

    exact = _approx.ExactModel(plan.abstraction, plan.start, one_offer(plan))

    assert exact.actions(plan.start) == []
    assert bool(plan.abstraction.gaps) is written


def test_a_model_gap_of_the_donor_model_is_written_and_a_game_refusal_is_not(monkeypatch):
    plan = plan_of()
    priced = next(each for each in plan.offers if each.label == LEFT_OUT)
    model = _donors.DonorModel(plan.abstraction, plan.start, [])
    for error, written in ((NotApplicableError, False), (OutOfScopeError, True)):
        plan.abstraction.gaps = ModelGaps()
        monkeypatch.setattr(Abstraction, "inputs", lambda self, state, action, error=error: (_ for _ in ()).throw(error("planted")))
        assert model._candidate(plan.start, priced) is None
        assert bool(plan.abstraction.gaps) is written


def test_the_bound_pruning_keeps_an_offer_the_model_has_no_rule_for_and_sets_aside_one_the_game_refuses(monkeypatch):
    """The pruning used to call both "the game refuses it on this item wherever it can be", which a model gap does not make true (K14, OR-13)."""
    from fractions import Fraction

    kinds = {}
    for error in (NotApplicableError, OutOfScopeError):
        monkeypatch.setattr(_offer_kinds, "keeps_shape", lambda *args, error=error: (_ for _ in ()).throw(error("planted")))
        view = SimpleNamespace(abstraction=SimpleNamespace(data=None), bare=None, item=None, chosen=())
        kinds[error] = _offer_kinds._raised(view, ChaosOrb(), _offer_kinds.REROLL, 0, Fraction(1), 1)

    assert kinds[NotApplicableError][0] == _offer_kinds.REFUSED  # proved never usable: set aside, and said so
    assert kinds[OutOfScopeError][0] == _offer_kinds.TERMINAL  # not proved: it stays in the search, where its gap is written


def test_a_clause_for_a_game_refusal_lets_a_model_gap_through(monkeypatch):
    # the start given (OR-6): since #656 R12's bought start is a listing whose other mods are drawn first (OR-43), where a Chaos Orb is refused
    # before its outcomes are read; this test reads the refusal of the Chaos Orb's own outcomes at the item
    plan = make_plan(DATA, given(r12_named()), price_file())
    ability = plan.abstraction
    asked = []
    monkeypatch.setattr(Abstraction, "_refusal_depends_on_the_family", lambda self, *args: asked.append(args))
    chaos = ChaosOrb()
    for error in (OutOfScopeError, NotApplicableError):
        asked.clear()
        monkeypatch.setattr(ChaosOrb, "outcomes_under", lambda self, data, item, reading=None, error=error: (_ for _ in ()).throw(error("planted")))
        ability.release_prepared()  # the refusal of a projection is kept with it (#827)
        with pytest.raises(error):
            ability.kernel(plan.start, chaos)
        assert bool(asked) is (error is NotApplicableError)  # `_prepare` asks whether a game refusal depends on a fractured family; a gap is no refusal


def test_a_model_gap_is_not_hidden_by_a_game_refusal_in_a_block():
    from crafting_system.abstraction import Coarsening

    class Held:
        pass

    refusals = [NotApplicableError("the game refuses"), OutOfScopeError("the model has no rule")]
    plan = plan_of()
    coarse = Coarsening(plan.abstraction)
    members = iter(["first", "second"])
    calls = []

    def kernel(member, action):
        calls.append(member)
        raise refusals[len(calls) - 1]

    plan.abstraction.kernel = kernel  # type: ignore[method-assign]
    found = coarse._run_members(list(members), ChaosOrb(), False)

    assert isinstance(found.error, OutOfScopeError)  # the second member's gap wins over the first member's game refusal


# --- the limit: G6, the text, the JSON and the page --------------------------------------------------------------------


def test_g6_an_action_that_consumes_other_items_is_a_limit_of_its_own_and_a_plain_gap_is_not_one():
    from cli_support import R12 as target_path
    from contract_support import CONTRACT_DATA
    from inputs_support import TOY_ORB, ToyGraft
    from test_actions_inputs import _offers_with
    from crafting_system.prices import PriceEntry

    prices = dataclasses.replace(price_file(), prices={**price_file().prices, TOY_ORB: PriceEntry(0.0001, "test")})
    plan = make_plan(CONTRACT_DATA, load_target(target_path, CONTRACT_DATA), prices, offers=_offers_with(ToyGraft(with_axis=False)), solver="object")

    consumes = only(plan.limits, "consumes-items")
    assert consumes.labels == ("Toy Graft",) and "consume other items" in consumes.why
    assert consumes.guarantee.startswith("The plan is the cheapest among the actions that consume no other item.")
    assert not of_kind(plan.limits, "model-gap")  # the same refusal is not counted twice
    assert plan.abstraction.gaps.entries()[0].consumes_inputs is True
    assert "Toy Graft" not in {action.label for action in plan.policy.values()}


def test_a_plan_with_a_model_gap_shows_it_in_the_text_the_json_and_the_page(refusing):
    refusing(OutOfScopeError)
    plan = plan_of(solver="object")  # a gap is met where an action is built: the walk builds every one, the envelope search (`auto`, #535) only those it cannot rule out
    report = build_report(plan, DATA)
    text = render_text(report)
    document = policy_document(report)
    page = render_page(Page("x", (build_section(route_input(plan), DATA),)))

    (limit,) = gaps_of(plan)
    assert limit_text(limit) in text  # the text names every label and says what the answer still guarantees
    (entry,) = [each for each in document["limits"] if each["kind"] == "model-gap"]
    assert entry["labels"] == list(limit.labels) and entry["guarantee"] == limit.guarantee and entry["why"] == limit.reason()
    assert escape(player_text(planner_limit_line(plan, limit).text)) in page  # in a player's words (#893, `cli._limit_words`, #1709)
    assert "What this plan does not cover" in page  # the page's one list of what is not covered (#1709 rule 4)


def test_the_guarantee_of_a_model_gap_is_the_gapped_one_on_an_approximate_answer():
    limit = model_gap_limits([Gap("Fusing", 3, "no rule", False)])[0]
    gapped = dataclasses.replace(limit, guarantee=limit.approximate, approximate="")

    assert limit.guarantee.startswith("The plan is the cheapest") and WITHIN_GAP in gapped.guarantee
    assert limit.labels == ("Fusing in 3 states",) and model_gap_limits([]) == ()
    assert model_gap_limits([Gap("Fusing", 3, "no rule", False, True), Gap("Fusing", 1, "no rule", False, True)])[0].labels == ("Fusing in 3 groups of states", "Fusing in 1 group of states")


def test_the_causes_of_many_gaps_are_named_three_at_a_time():
    gaps = [Gap(f"Orb {n}", 1, f"cause {n}", False) for n in range(5)]

    (limit,) = model_gap_limits(gaps)

    assert limit.names == ("cause 0", "cause 1", "cause 2", "2 more causes")
    assert len(limit.labels) == 5


def test_a_state_met_again_counts_once():
    gaps = ModelGaps()
    for _ in range(3):
        gaps.note("Orb", "state-1", OutOfScopeError("no rule"))
    gaps.note("Orb", "state-2", OutOfScopeError("no rule"))

    assert gaps.entries() == (Gap("Orb", 2, "no rule", False),)
    assert not ModelGaps()

