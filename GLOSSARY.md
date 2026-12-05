# Crafting route planner

A planner for Path of Exile 1 item crafting: for a target item it finds the crafting policy with the lowest mean cost, with exact odds. A Path of Exile 2 planner is built beside it in a package of its own (**PoE2 package**). Decisions behind these terms live in `docs/adr/`.

## Items and modifiers

**Concrete item**:
One specific item: its base, item level, influence, rarity, Memory Strand count, every implicit it holds and every explicit mod with its roll and origin. An item stores no tier; the tier of a mod is read from the game data (`Natural tier`).
_Avoid_: real item, full item

**Mod**:
One modifier on an item: a prefix, a suffix or an implicit, from one record of game data.
_Avoid_: affix (when an implicit is meant too), stat

**Family**:
An exclusion set of mods: an item never holds two mods that share a family. A mod belongs to one or more families.
_Avoid_: group, mod group, exclusion group

**Mod type**:
The game data's classification of a mod; mods of several types can share a family.
_Avoid_: group (Path of Building's `group` is a mod type)

**Tier**:
One level-gated version of a mod within its family on a given item class; tier 1 is the best.

**Natural tier**:
The tier a mod has on the ladder of a draw: it is a prefix or a suffix of the base's own domain, not essence-only, and it can spawn on the base, and its number is `tier_table` (with the influence tags for an influenced item). A bench craft, an essence-only mod, a veiled mod, an Elevated mod and an aspect have none. A requirement with a tier (`min_tier`, or the unstated tier) judges a mod by its natural tier and never by the number stored on the item; a mod with none meets it only when `mod:` names it, except the Elevated version of a mod the requirement accepts, which it accepts too (#1225, ADR-0030) (`docs/owner-rules.md`, OR-1, OR-2; ticket #457). The one judgement is `status_of` (`abstraction/_state.py`), used by `Requirement` and by the planner's states.
_Avoid_: default tier, stored tier

**Roll**:
The value a mod's stat takes within its tier's range.

**Metamod**:
A bench-crafted mod that changes what other actions may do to the item, such as `Prefixes Cannot Be Changed`.

**Fractured mod**:
A mod made permanent in its slot by the Fracturing Orb.

**Base implicit**:
An implicit of the base itself (`BaseItem.implicits`, grade 0), such as the Heavy Belt's `+(25-35) to Strength`. An item carries every implicit of its base until a replacer puts another implicit in its place (a Vaal outcome, a Locus, a Bloodstained Fossil, an Ember or an Ichor, synthesis); a Scouring, Annulment, Chaos, Harvest, Awakener or an enchant keeps it. A fresh or bought item holds it at the low end of its range, since the bought item was priced with no filter on that roll (ADR-0027, #484).
_Avoid_: stored implicit, unstored implicit

**Eldritch implicit**:
An implicit of The Searing Exarch (the prefix side) or The Eater of Worlds (the suffix side), added to a body armour, boots, gloves or helmet by an Ember or an Ichor or moved by an Orb of Conflict (ADR-0025).
_Avoid_: Eldritch mod (an implicit is not an explicit mod)

**Eldritch grade**:
The strength of an Eldritch implicit, 1 Lesser to 6 Perfect, 0 for none; the reverse of `Tier`, where tier 1 is the best. Grades 5 and 6 come only from the Orb of Conflict.
_Avoid_: Eldritch tier

**Corrupted implicit**:
An implicit that a corrupting action draws by weight from the corrupted pool of the item's class and item level, and that replaces one implicit of the item (ADR-0037). The pool is datamined (`generation_type: corrupted`); each mod of a family is its own draw.
_Avoid_: Vaal implicit, corruption mod

**Dominance**:
The Eldritch side with the higher grade, or the only side that has an implicit; equal grades give none. Derived from the grades, never stored. The Eldritch Chaos, Exalted and Annulment Orbs act on the dominant side only.
_Avoid_: dominance flag; Orb of Dominance (that is an influence craft)

**Veiled mod**:
A placeholder that takes a prefix or suffix slot, has no family and does nothing until it is unveiled (ADR-0026). Only one comes from the Veiled Chaos and Veiled Exalted Orbs.
_Avoid_: hidden mod

**Unveil offer**:
The up to three mods, one per family, that unveiling shows for a veiled mod. It is drawn when the unveil action is taken and stays fixed.
_Avoid_: unveil roll, options

**Offer state**:
A state in which an unveil offer is drawn and not yet picked. Its only actions are Pick(k), one per shown mod.

**Free action**:
An action that consumes nothing (an unveil, a pick). The planner counts it at a millionth of the cheapest offer that costs something, because the solver needs a positive cost on every action (ADR-0026). The risk run counts it apart from its grid and states the bound it adds to the percentiles and the CVaR (ticket #349).
_Avoid_: zero-cost action

**Unveil block**:
A bench craft chosen because its family is in the unveil pool: the family leaves the offer.
_Avoid_: veil block

**Elevated mod**:
The stronger version of a top-tier influenced mod, reachable only through the Orb of Dominance; it has spawn weight 0 and the family of its ordinary tiers.

**Pool**:
The mods an action can add to a given item at a given moment, each with its weight.
_Avoid_: modpool

**Memory Strands** (the count, `s`):
A number from 0 to 100 on an item. With one or more, every random mod draw that cuts sees only the highest tiers of each tier table; crafts spend a random part of the count (ADR-0040, ADR-0041).
_Avoid_: strand level, memory level (that is the trade filter's name)

**Tier cut**:
The removal of the lowest tiers from the tiers a draw can roll, by the item's strand count and a Foulborn orb's `+75`: `K = floor(100 (T - 1) / D) + 1` of `T` tiers stay. 0 strands without a Foulborn orb is no cut (ADR-0040). The pool takes it as a `Cut` (the count before the craft, the Foulborn flag, the weight reading) and only for a draw whose action declares `cuts` (its **strand use**).
_Avoid_: tier cull, tier filter

**Cut class**:
A range of strand counts with the same kept tiers in every tier table (22 of them up to 13 tiers). The pool signature reads it; the state stores the exact count (ADR-0040).

## Targets

**Target**:
The item the owner wants to end with, stated as a conjunction of requirements.
_Avoid_: goal item, desired item

**Requirement**:
One condition of a target: a mod, named by family or by English stat text, with a minimum tier or a minimum roll, optionally marked "not crafted".
_Avoid_: constraint, filter

**Implicit requirement**:
One condition of a target on an implicit, written under `implicits:`: an implicit mod named by family or by English stat text, with a minimum Eldritch grade or a minimum base roll. It is resolved among implicits only, so a suffix of the same text is never chosen (ADR-0027). A condition on the catalyst quality is written under `quality:` (a type and a minimum percent). With `corrupted: true` the entry is resolved among corrupted implicits only (ADR-0036).
_Avoid_: implicit filter

**Asked or allowed corruption**:
A target asks for a corrupted item when an implicit requirement carries `corrupted: true`, and allows one with the top-level key `allow_corrupted: true`. A corrupting action is offered only then, and a corrupted item meets no other target (ADR-0036).
_Avoid_: corruption flag

**k-of-n requirement**:
A requirement met when at least k of its n listed requirements are met.
_Avoid_: group, choice group

**Unstated tier**:
A requirement that names a mod and no tier because the guide states none. It means the top tier of the mod's ladder that the target's item level allows, rolled on the item, not made at the bench (`docs/owner-rules.md`, OR-1; ADR-0008, amendment). A tier the guide does state is that tier (`min_tier: 2` is natural tier 2 or better; `min_tier: any`, written only where the guide accepts any tier, counts every natural tier); a number in the guide is a minimum roll, not a tier, and a soft wish is taken in the guide's words (guide wording, below).
_Avoid_: default tier, any tier

**Guide wording**:
What the guide says about a mod: a tier, a number ("at least 70 Life") or a soft wish ("you are happy with"). The target takes it as written; the top tier of an unstated tier applies only where the guide says nothing about the tier (`docs/owner-rules.md`, OR-4). For a reference target a soft wish does not allow any tier of Life or defences (OR-45, 2026-11-13): the targets of R05, R10 and R11 are the owner's own since #895.
_Avoid_: an agent's reading of a tier the guide does not state (it is the guide's words that win, or the owner's own for a reference target)

**Start item**:
The concrete item a query starts from. Every target file states it (`start_item:` with its `rarity:`), and the parser makes up none (#545). A target says how it is had, `start: bought` (it has a price and a restart buys it again) or `start: given` (the player already holds it: its cost is not counted and it is never bought again), OR-6. By OR-42 (owner, 2026-11-13) starting over costs the cheaper of buying it again or wiping the same item, the wipe a shown step. Built today: a bought start's restart buys it again (#687; its wipe is #1594), and a given start that is Normal with no mod starts over by one Orb of Scouring on the same item, wherever that gives the start back (#1691).

**Listing draw**:
The draw of the mods of a bought start item whose mods the target does not name. A bought Magic or Rare start item that lists no mod is the item the market sells, so it holds what an Orb of Alteration (Magic: 1 or 2 mods) or an Orb of Alchemy (Rare: 4 to 6) leaves on its base, at the game weights. The plan opens with this free chance step and decides on each outcome; the start price stays the price of the listing (ADR-0064, #640). Where the price is a Normal base's search (R08, R09), the draw is the orb that makes it the rarity (an Orb of Alchemy or an Orb of Transmutation), named and paid (#1522); where it buys an item of another rarity or of any (R14's search, `nonunique`), an Orb of Scouring comes first, paid too, and a hand price may state the rarity it prices (`detail.rarity`, R07; #1537). In the code it is `OpenListing`, and the item it opens is an **unopened listing** (`Item.unopened`): a Normal item with no mod that only the draw works on, which a restart returns to.
_Avoid_: unknown mods, empty start item

**Vendor recipe**:
One of five recipes (boots movement speed, weapon flat damage, jewellery chaos resistance, a spell-gem weapon, a minion helmet) that turn a Normal base and cheap goods into a Magic item with one chosen mod. It is a start-item source chosen outside the solver: the planner plans the plain start item and each recipe-made one and keeps the cheapest total (ADR-0059).
_Avoid_: vendor action, recipe action (it is never an action of a route)

**Recipe step**:
One recipe of a chain: a flask and an Orb of Augmentation, or the quality gems, and the mod and tier it gives counted from the top of the mod's ladder. A tier-up recipe is a chain of steps, each from the Magic item before it; the table is `Recipe.steps(base_kind)`.
_Avoid_: stage

**Start option**:
One priced candidate a plan can start from, with its source: the target's own start item (`plain`) or the Magic item a vendor recipe makes. The planner plans each option and keeps the cheapest total of start price and expected crafting cost (ADR-0059). A later source, such as a bought item (research #337), is one more source of start options. In the code it is a `StartCandidate`.
_Avoid_: start method

**First step**:
What the owner does before the first state of the policy when the start item is made at a vendor: the bill (the Normal base, the flasks, the Orbs of Augmentation, the gems, each with its count and price), the recipes one by one with the mod and exact tier each gives, the Magic item that comes back, and the start price. It is in the text report, in the JSON (`start_options.first_step`) and in row 1 of the route page (ADR-0059, amendment of #331). In the code it is a `FirstStep`.
_Avoid_: buy step (nothing is bought from another player), recipe action

**Item level floor**:
The lowest item level the planner may plan a target at (ADR-0061). The target's `item_level` is where the guide put the level; the floor is the lowest level at which every requirement can still be met, derived from the tiers it asks for (a tier is absolute on a base), or stated by `item_level_floor`. A target that asks for a corrupted implicit is not lowered (the key `tiers_top_at_item_level` is gone: a leaf with no `min_tier` asks the top tier, OR-1). In the code it is an `ItemLevelFloor` (`targets/floor.py`).
_Avoid_: minimum item level (the file's number is not a minimum)

**Level group**:
Item levels that open the same pool of mods for a random draw, so they are one plan; the pool changes only at the required levels of its mods. The planner plans one option per group from the floor up, and the top group runs past the target's own level. In the code it is a `LevelGroup`.
_Avoid_: level band

## Crafting

**Primitive**:
One kind of game action whose outcome distribution the planner models: an orb, an essence, a fossil combination, a Harvest reforge, a bench craft, buying an item.
_Avoid_: method, recipe

**Action**:
One choice the solver can take in a state: a primitive with its parameters (which essence, which fossils, which bench craft).

**Action contract**:
The five answers every action gives, so that a new one is one file: its label, its outcomes on a concrete item, its resources, what it reads and what it adds. Nothing outside the actions names a concrete action.

**Action kind**:
A family of actions defined together and registered by the module that defines them: every essence, every bench craft, every fossil set. A kind may be left out of the planner's offers while staying in the catalog.
_Avoid_: action type, action class

**Influenced Exalted Orb**:
One of the six orbs (Shaper's, Elder's, Crusader's, Hunter's, Redeemer's, Warlord's) that add their influence and one mod of it to a rare item with no influence. The mod comes from that influence's mods only (ADR-0030).
_Avoid_: Conqueror's Exalted Orb (that names four of the six)

**Catalyst quality**:
The type and percent (to 20%) that a catalyst puts on a ring, amulet or belt. It scales matching modifier values and changes no odds, so it is a finish cost; the compressed state keeps it only when an enabled action reads or changes it (ADR-0027, ADR-0029).
_Avoid_: quality (an item has other kinds, such as the flat quality of gems)

**Brick**:
The Vaal Orb or Locus outcome that rerolls the item into a rare of the same base with six random affixes (a full item: three prefixes and three suffixes; four mods on a jewel). For a target that asks for a corrupted implicit it is a dead end; for one that only allows a corrupted item it is a draw that can reach the goal (ADR-0037).
_Avoid_: bad corruption, reroll outcome

**Clean enchant**:
A pool enchant with a positive magnitude on a tag and no socket rider and no downside. A tag named alone in an `enchantment:` target stands for the clean enchants of that tag (ADR-0050).

**Corrupting action**:
An action that corrupts the item and so ends the item's life as an input: the Vaal Orb, a Bloodstained resonator, the Locus of Corruption. Its kernel has no continuing state; it is one chance that the outcome is the goal, and a dead end otherwise (ADR-0036).
_Avoid_: corruption method

**Enchant pool**:
The enchantments one orb can draw: 136 for the Tempering Orb and 54 for the Tailoring Orb in 3.29, each with a weight taken from the players' Curio sample and marked approximate (ADR-0051).
_Avoid_: enchant table

**Enchantment**:
The one extra modifier an item holds besides its implicits and explicit mods; a new one replaces the old. It comes from a Tempering Orb (weapon), a Tailoring Orb (body armour) or a Harvest quality enchant. `Item.enchantment` stores it; it is out of the compressed state and a finish step (ADR-0050).
_Avoid_: implicit (an enchantment has its own slot)

**Extra crafted slot**:
The enchantment "Can have 1 additional Crafted Modifier": two bench-crafted mods instead of one, no affix slot taken. The planner reaches it only on a bought start item that already has it; the limit of crafted mods reads it (ADR-0053).
_Avoid_: second craft slot

**Finish cost**:
A cost added to the value of a goal state because nothing earlier changes it: the expected catalysts for a target quality (ADR-0029), the expected cost of the target's enchantment (ADR-0050) and the **socket finish**, the cheapest expected cost of the sockets, links and colours a target asks for, solved on its own from the goal item's sockets (ADR-0045, ADR-0058). A restart that buys a new base pays it again.

**Locus of Corruption**:
The Corruption Altar of a tier 3 Incursion room: corrupts one item with one of four equal outcomes (two corrupted implicits, every white socket non-white, an influenced rare, destroyed). It has no currency price; the planner reads an owner-editable entry, default 0 Chaos. Its double-implicit share is 25% by the owner's decision, marked approximate (ADR-0038).

**Magnitude enchant**:
A pool enchant that raises every explicit modifier carrying a tag by a percent ("8% increased Explicit Life Modifier magnitudes"): single tag at 6 to 8%, hybrids, or 10 to 15% with a downside (ADR-0051). It scales the flat and the increased parts alike.

**Quality enchant**:
One of the 14 Harvest enchantments (8 body armour, 6 weapon) that turn quality into another stat per percent. It is bought in Lifeforce, shares the enchantment slot with the pool enchants, and ends the plan with a quality line (ADR-0052).
_Avoid_: quality (when the enchant is meant)

**Quality line**:
The last report line of a plan with a quality enchant: how many Armourer's Scraps or Blacksmith's Whetstones bring the item to 20% quality, and about what they cost. It is outside the search over mods (ADR-0052).

**Beast level**:
The monster level of the beast that gates the mod a side-swap beast adds, instead of the item level. A setting, default 83, when a target names none.

**Harvest add/remove**:
A Harvest craft that adds a mod of a tag and then removes another random mod (ADR-0030).
_Avoid_: Harvest augment

**Swap**:
A Harvest craft that changes a resistance or damage mod to another element. A resistance swap keeps the tier and rerolls the value inside it (ADR-0030).
_Avoid_: Harvest reroll

**Catalog**:
The list of the actions of every registered kind that can apply to an item. The planner builds its offers from it.
_Avoid_: registry (that is the rules registry)

**Label**:
The stable name of an action that routes and reports use ("Chaos Orb", an essence's own name); two actions share one only when their variants differ.

**Resources**:
What one use of an action consumes, by price-file name, with counts, read from admitted rules.
_Avoid_: cost (the price of the resources in Chaos)

**Reads**:
What of the item, besides its fractured mods, the result of an action depends on: nothing (the action erases the other mods and redraws), their number, or their number and some families; and whether it also depends on the implicits, the quality or the unveil offer. For a two-input action it also says whether the result depends on the mods of its inputs, beside or instead of those of the item in hand (`input_mods`). It decides what a compressed state must keep.

**Adds**:
What an action puts on the item as far as can be told without running it: the mods it names, whether they are crafted, whether it draws from the pool and with which tag. Whether it adds, replaces, removes or rerolls an implicit, sets the quality or draws the unveil offer is part of it. A planner can ask it whether an action can matter for a target.

**Crafting method**:
A technique players name, such as essence spam or fracture-then-reforge. Here it is a pattern that appears in a policy, never something coded.

**Acquisition cost**:
The expected cost of obtaining an item in a given state, by crafting it or buying it, whichever is cheaper.

**Instant-buyout price**:
The price of a bought item taken from the trade site as the mean of the cheapest few listings (five by default) whose status is "Instant Buyout", of any listing age. Never "Instant Buyout and In Person", and never a poe.ninja row presented as one (`docs/owner-rules.md`, OR-7 and OR-8; ADR-0061).
_Avoid_: trade price (when the listing filter matters), market price

**Input**:
Another item an action consumes besides the one in hand (the donor of a recombinator, the imprint, the second item of an Awakener's Orb). An action with inputs is a two-input action. Its cost on every attempt is the action's own cost plus the acquisition cost of each input, because a retry consumes fresh inputs.
_Avoid_: ingredient, second item (when the solver's `extra_inputs` is meant)

**Need**:
What an action asks for as an input: a start item and the item wanted from it (`Action.inputs(data, item)`, empty for an action with none). The solver sees it as the start state of an acquisition process whose goal is a **want** (ADR-0062). Which `Need`s the planner offers is decided by the lazy offer loop, not listed up front.

**Want**:
The goal of an acquisition process: the projection of the donor that its consumer reads, not one item. The acquisition ends at the first item with that projection. For the Awakener's Orb it is the influence and the influenced mods; for the recombinator the whole compressed item, junk by weight class. Asking for one whole item instead is dearer and larger (ADR-0062).
_Avoid_: target (the main target is the other kind of acquisition goal), donor state

**Lazy offer loop**:
The solve that offers donors as it needs them: solve with the donors offered so far, then offer every donor whose lower bound on the action does not exceed the value in hand, and solve again, until none does. Exact; its seed (isolated feeders, or a given route's donors) only changes the number of rounds (ADR-0062).
_Avoid_: donor pruning (pruning is what the loop proves, not what it does)

**Acquisition process**:
The sub-problem whose value is an acquisition cost: the same actions as the main problem, aimed at one wanted state instead of the target, so that an input costs the value of reaching it. The main target is one more acquisition process.
_Avoid_: sub-craft, donor craft

**Branching component**:
A strongly connected component of the solver's graph that contains an input edge, such as donors that need each other. Its equations are not a contraction; the solver finds their least fixed point from below.

**Nested run**:
How the simulator makes an input: before a two-input action is applied, each of its inputs is made by a run of its own (the input's sub-policy from its start item to its goal), the cost of that run is added to the run that asked, and only then is the action applied to the concrete items. Every attempt makes its inputs afresh, a retry included, and the donor is checked against what the action was priced with. The tree of runs shares one random stream and one step budget (ADR-0022, ticket #222).
_Avoid_: sub-simulation

**Value ceiling**:
The cost above which the solver declares a state infinite, since a supercritical branching component never converges.

**Selection rule**:
One admissible way a recombinator chooses which mods to keep (ADR-0012). The admitted rules form a family; each is solved separately and the interval is read across them. Now the family `weight^alpha` read at the five points of the exponent grid (ADR-0033).

**Selection exponent** (`alpha`):
The power to which a mod's spawn weight is raised when a recombinator draws the mods it keeps. The plan uses 1; the data support 0.4 to 1.6; at or below 0 is excluded (ADR-0012, ADR-0033).
_Avoid_: weight bias

**Exponent grid**:
The five readings of the selection exponent, 0.4, 0.7, 1.0, 1.3 and 1.6, all solved and cross-evaluated because the extreme of a route's chance is often between the ends.

**Rule axis**:
A rule the sources leave open, with a short list of readings: the selection exponent (five readings) and the Awakener's group conflict (two). A model's rule set is the product of the axes its enabled actions read; each reading is one ordinary model (ADR-0033). An action lists its axes in `Action.rule_axes(data)` (each an `Axis`: a name, its readings and the plan's) and takes a `Reading` in `outcomes`.
_Avoid_: scenario, variant (variants are ADR-0023's members of a block)

**Reading**:
One value of each rule axis a model reads, as a `Reading`; `model_readings` lists them for a set of actions, the plan's first (5, 2 or 10 for the B3 actions, one empty one for a model with no axis). An `Abstraction` made for a reading is the ordinary model of that reading.

**Recombinator**:
The Kingsmarch bench that destroys two magic or rare items of one class and makes one new item from their mods. B3 plans the unpredictable mode only (ADR-0033).
_Avoid_: recombinator output (say the output item), recomb

**Pooled count**:
The number of prefixes (or suffixes) of both inputs together, doubled mods counted twice and exclusive mods counted once; the count table gives the chance of each number of mods kept from it.

**Doubling**:
A mod present on both inputs: it enters the pool twice, so it is picked more often, and picking one closes the other.

**Junk class** (`Slot.kind` `"~n%p"`):
How the compressed state holds a junk mod of an item that goes into a recombinator: its family type `n` (families whose mods have the same weights and give the goal the same things) and its place `p` in the type (which of those weights this very mod has). Which family of the type the mod belongs to is not kept; the kernel of the recombinator averages over where the names lie, the item and the donor placed independently (ADR-0062 decision 3, ticket #217).
_Avoid_: weight class (the class also carries the place and what the mod gives the goal)

**Non-native mod**:
A mod the chosen base cannot roll (an influenced or base-bound mod): it counts in the pool and never appears on the output.
_Avoid_: NNN (the guide's abbreviation)

**Exclusive mod**:
A crafted, essence, beast-aspect, veiled or other special mod of which the recombinator keeps at most one, counted once per side in the pool.

**Awakener's Orb**:
Destroys a donor item to give a receiver of the same class both influences, one influenced mod from each input and a Chaos-style reroll of the rest (ADR-0032).
_Avoid_: Awakener (the donor is not awakened)

**Receiver and donor**:
The two inputs of an Awakener's Orb: the receiver is the item in hand and survives as a rare, the donor is a `Need` and is destroyed.

**Group conflict**:
Two kept influenced mods of the Awakener's Orb that share a mod group, of which one survives. The plan keeps the receiver's; the donor's is the other reading of the rule axis, unconfirmed in the game (ADR-0032).

**Imprint**:
A snapshot of one magic item or rare Talisman, made by a beast (Craicic Croaker, Fenumal Plagued Arachnid) and used up when it restores the item. Several can be kept for one item (ADR-0034); the planner keeps one by default (`max_imprints`). In the planner it is a held snapshot in the item's state, not an input (ADR-0060).
_Avoid_: Eternal Orb (it is not offered), save point

**Snapshot** and **restore**:
The snapshot is the compressed state an imprint was made at; the item's state holds a set of up to `max_imprints` of them. A restore moves the item to one of them and removes it from the set; the cost of getting the item into that state is not paid again, only the imprint was paid (ADR-0060).
_Avoid_: copy (the first reading of ADR-0013 made the imprint a second item)

**Thaumaturgic Dust and Gold**:
The two costs of one recombination. Each has a price in the price file; the amount per combine is a rule from reports, marked approximate (ADR-0035).
_Avoid_: recombinator cost formula (none is known)

**Junk craft**:
An optional step before a recombination: a low-tier non-exclusive bench craft on the open side of each input, which cuts the Dust by about half. Offered only when a setting asks for it (ADR-0035).

**Policy**:
The action to take in every state reachable from the start item, with the expected remaining cost of each state. It is what the planner returns.
_Avoid_: plan, strategy

**Planner**:
The part of the system that finds the policy: a target, prices and settings in; the policy out, with its costs, its risk figures, the start it chose and its limits (in the code that whole answer is a `Plan`). It loads no file and prints nothing. The settings are what one run may do, given by the caller and not read from the target: whether start items made by a vendor recipe are compared, the start price for this run, how a bought start item is priced, the time and memory limits of the run, whether Memory Strands are considered, which search is used (`PlanSettings`). In the code it is the module `crafting_system.planner` with one entry, `plan_target(data, target, prices, settings)` (ADR-0018, ticket #880); the command line, the text report, the JSON policy and the route page are its presenters and live in `crafting_system.cli`.
_Avoid_: solver (the solver is the generic search under it), cli, engine

**Limit**:
One thing an answer leaves out and what it still guarantees: a kind of action not offered, actions with no price, an offer proved not needed, a given start item, a percentile the grid could not reach. `Plan.limits` holds them; the text report, the JSON policy and the goal card of the route page ("What this answer leaves out") show the same records. Every limit has a guarantee sentence in player words (OR-13).
_Avoid_: note, left-out line, dropped action

**Game refusal** and **Model gap**:
The two ways an action can be unavailable in a state. A game refusal (`NotApplicableError`) is the game saying no: the plan is exact under it and the answer says nothing. A model gap (`OutOfScopeError`) is our model having no rule for that state: the action may be fine in the game, so the answer says it left the action out (`Abstraction.gaps`, the limit kind `model-gap`, ticket #506). `ActionError` is only their common base and is never raised or caught by itself.
_Avoid_: refusal (alone), unsupported

**Route**:
A policy read as a person follows it: the main line of actions and where to go on a miss.
_Avoid_: chain, path

**Player step**:
One thing the player does in the game, shown once on a route page. It stands for a set of compressed states only when the policy takes the same action in all of them; look-alike states that need different actions branch (`docs/owner-rules.md`, OR-18).
_Avoid_: row (a row can be one state of the planner), card

**Benchmark route**:
A published crafting route (R01–R30 in the reference routes research) whose cost and odds a batch must match or beat. Its guide's cost is its **Given route** evaluated at the same prices. Since 2026-11-13 OR-45 (`docs/owner-rules.md`) says which routes count and how the guide's cost is read: the guide is a ceiling, the target is an item a player would craft, and not every route of R01 to R30 stays (#901). The owner's word for it is "reference craft".
_Avoid_: test craft

**Given route**:
A route written down in a YAML file by an agent from a guide, and evaluated exactly as a fixed policy instead of searched for: ordered rules "when the compressed state matches these conditions, do this action", the first match wins, and a rule may restart by buying the start item again (by OR-42, 2026-11-13, starting over is the cheaper of that and wiping the same item; the wipe is not built). A reachable state no rule covers is reported as a gap. It gives the guide's cost, which guides do not state, and `--route` also lets users compare their own route with the solver's.
_Avoid_: guide policy, manual policy

**Completed route**:
A **Given route** with its gaps filled so that it finishes and has a cost to compare with the planner's (`examples/routes/<route>-restart.yaml`, `BenchmarkRoute.completed`): the guide's rules plus rules the guide does not have, each marked "NOT IN THE GUIDE". What it may add is written once, in `src/crafting_system/cli/_route.py` ("A COMPLETED ROUTE"), and checked by `tests/test_route_completion.py` and `.github/scripts/completion_check.py`.
_Avoid_: restart route, guide with restart

**Batch**:
One stage of the action set (B1 to B8, ADR-0013), finished when its benchmark routes pass. Until 2026-11-13 all of them were v1; since then B1, B2 and B3 without the recombinator are the **beta**, and the rest is deferred (`docs/owner-rules.md`, OR-37).
_Avoid_: phase, milestone

**Beta**:
The public website of November 2026 (`docs/owner-rules.md`, OR-35) with the methods of batches B1, B2 and B3 without the recombinator, catalysts included (OR-37). The methods outside it are shown on the site as "coming soon".

**Spend**:
The strands a craft uses up: a random whole number from 0 to a ceiling that depends on the action, taken after the cut and never below 0 (ADR-0041).
_Avoid_: consumption, depletion

**Strand use**:
What an action declares about Memory Strands: whether its draws cut tiers, the law of its spend, and the claims behind both (`Action.strand_use`, ADR-0041). An action that declared none is refused on an item with one strand or more.
_Avoid_: strand declaration (in code; the tickets say it)

**Foulborn orb**:
A Foulborn Orb of Augmentation, Regal Orb or Exalted Orb: its plain version with the cut denominator raised by 75 and its own spend. Bought at the market price; never made (ADR-0043).

**Orb of Remembrance**:
Sets the strand count of a normal equipment item to a random number from 10 to 100 (a normal law, mean 35, deviation 25), whatever the count was; it can be used again (ADR-0043).

**Orb of Unravelling**:
Sets the strand count to 0 and gives each eligible explicit mod a chance, rising with the count, to move to a higher tier of its own table, in place. Its odds are a player's fit, marked approximate (ADR-0044).
_Avoid_: Orb of Unraveling

**Weight reading**:
One of the three ways the sources give for what the kept tiers of a mod type weigh after a cut: redistribution, refactored weight (the plan since the sheet fit), delete only. A rule axis (ADR-0042); in the pool it is `WeightReading`, a parameter of the `Cut`.

## State and solving

**Compressed state**:
An item as the solver sees it: the status of each requirement, junk as counts per family type, exceptional families, and flags such as rarity, fractured, crafted, metamods and influence.
_Avoid_: abstract state, item state

**Junk**:
The mods on an item that no requirement asks for.
_Avoid_: filler, bad mods

**Family type**:
A set of families that every enabled action treats alike, so junk in any of them is counted rather than identified.
_Avoid_: junk class, tag class

**Exceptional family**:
A family that fits no family type and is tracked by identity.

**Slot**:
One mod of a compressed state that is not fractured, kept as a side, a kind and what it gives each requirement (a crafted mod also by its mod). The slots are a multiset: junk of one side and kind is counted, not identified. The kind is empty for a family type when no enabled action reads the weights of the junk, a numbered family type (`~0`, `~1`, ...) when an action that adds mods does, and the family itself for an exceptional family.
_Avoid_: junk entry

**Pool signature**:
Everything about a compressed state and an action that decides the action's outcome distribution; states with equal signatures share one kernel. Different actions can share one signature: a fossil set whose factors change no weight of the base has the signature of a Chaos Orb.

**Kernel**:
The probability distribution over next compressed states for one action from one compressed state.
_Avoid_: transition table

**Exact merge**:
Treating concrete items as one compressed state when every action behaves identically on them. An approximate merge is one that is not exact; it is allowed only as a coarse state with an optimistic and a pessimistic model (ADR-0023).

**Exact class**:
The states of a graph that have the same goal status and the same set of (cost, distribution over classes) pairs, the coarsest such partition (found by refinement, `solver/_packed_merge.py`). The optimal value is a function of the class, and so are the mean, odds and quantiles of any policy that takes the same pair in each member. The packed solve merges to the classes before it solves (ADR-0063, ticket #374); R04 merges 2.0x, S02 5,300x.
_Avoid_: bisimulation class, equivalence class

**Packed graph**:
A state graph held as flat numpy arrays with one stored kernel per distinct distribution, shared by every (state, offer) pair that has it; the form of the packed solve (`solver/_packed.py`). The object solver holds a transition per (state, action, outcome).

**Coarse state**:
A block of compressed states treated as one, used only to bound an answer: some slot kinds are renamed to a coarser kind, never a requirement's status, a slot count or a side. Its members are the compressed states it stands for.
_Avoid_: abstract state

**Family group**:
Families that no requirement asks for and that no relevant bench craft clashes with, pooled into one kind in a coarse state.
_Avoid_: family pool (a pool is the mods an action can add)

**Optimistic model**:
The coarse state in which a block offers every action that is legal in at least one member and pays what the cheapest member pays; its value is a lower bound on the exact mean cost of every member.

**Pessimistic model**:
The coarse state in which a block offers only the actions legal in every member and pays what the worst member pays; its policy is an ordinary policy of the exact problem and its value is an upper bound on that policy's cost.

**Pattern key**:
The key of a state that the crafted-pattern bound tells states apart by: the flags, the fractured mods, the status of the wanted mods, the item state beyond the mods, the crafted slots, the number of ordinary mods per side, and with the metamods modelled their protected tags per side (`abstraction/_pattern.py`, ticket #497). Two states with one key are **members** of it. The junk's kinds are not in it (measured to matter by 0.1% to 1.9%, research #376).

**Pattern bound**:
The value of the optimistic model of the pattern key: a lower bound on the exact cost of every state that has the key (99.5% of the exact cost on R04, 98.1% on R14, 99.99% with the tags, 100% on S02). Built from the abstraction alone, with no walk, by offering in each key the kernels of the members an action class stands for (one member, the lightest and the heaviest junk of each class, or every member; the argument for each is in the module). It is the `LB` of the certificate `[LB, U]` (#499) and the bound of the envelope search (#377).
_Avoid_: pattern database (the research name), heuristic

**Floor action**:
The one extra action the pattern bound's model carries at a key so that it can be built on part of the offers (`planner/_pattern_bound.py`, ticket #626): an action to the goal that costs the least *floor* of the offers left out of the model there. The floor of an offer is `max(cost + (1 - pbar) rho, rho)` at a state outside E that has the start's flags and fractured mods, and its cost elsewhere (`planner/_offer_floor.py`: the number `pbar` and the Wald floor `rho`, `planner/_offer_kinds.py`). Every offer left out costs at least that at the key, so the model stays a lower bound whatever part of the offers it is built on. The model starts on the restart, the crafts and the rerolls of least cost / pbar, and grows by the offers whose floor, raised as far as it goes, is below the model's best at a key where the floor action is the cheapest (a key its policy reaches, or of the start's shape), until the floor action is the cheapest at none of them (#988: a floor that has nothing to raise is the offer's price, and a model built once was capped by the cheapest price left out); the envelope search raises an offer's floor (`tighten`: the loose chance of the pool, then the exact one) only where it would decide what the search takes next, and builds the offer at a state only when that floor no longer rules it out (#829). A **tip** is a key the build did not reach (a net ended it): it has only a floor action, which is not "the key has no action".
_Avoid_: dummy action, fake action (that is the envelope search's word for its own cut of the lower graph)

**Approximate kernel**:
A kernel of the pattern bound made from float distributions (`Abstraction.approximate`, `actions.draw.floating`, ticket #626): each chance is shrunk by 2^-30, which is above the float error, and the mass that is then missing goes to a state that costs nothing, so the model built on such kernels is below the model built exactly by about 1e-9 of a value and never above it. Only the bound uses them; the search builds the exact kernels of the actions it realizes.

**Envelope search**:
The exact branch-and-bound of OR-12 (`make_plan(solver="envelope")`, `planner/_envelope.py`, ticket #377): it expands a state only when the greedy policy of the lower graph reaches it, and builds the kernel of an action at a state only when its lower bound (the pattern bound of that offer at the state's key) is below the best action built there. It stops when that policy reaches no state it has not expanded; the mean of the policy is then the lower graph's own value, so it is pinned (`LB = UB`) and equal to the full walk's. Nothing is cut by a tolerance or a chance; a time, state or memory net may end it, and then the plan says it is not shown to be the best.
_Avoid_: iLAO*, A* (the research names), pruning (a cut that guesses)

**Lower graph**:
The graph the envelope search solves each round: every known state is a node; an expanded node has the actions built so far and one fake action, at the least lower bound of the actions not built, to the goal; a tip (known, not expanded) has one fake action at its pattern bound. Its value is at most the exact value, and rises as fake actions are replaced by real ones.

**Tip**:
A state the envelope search knows (it is a successor of a built action) and has not expanded: no action of it is looked at yet, and the lower graph stands in for it with its pattern bound.

**Approximate answer**:
A policy with the interval between the optimistic and the pessimistic value, marked as approximate; given when the exact state would not fit in about a minute. Being retired: since 2026-11-13 the answer is a plan shown as soon as an executable one exists, with a proof that stops at a proved 1% gap (`docs/owner-rules.md`, OR-39; ADR-0023, its amendment of that date).
_Avoid_: estimate, heuristic answer

**Certified gap**:
The upper bound over the lower bound, minus one: at least the true relative error of an approximate answer's mean cost. The owner's tolerance is a certified gap of at most 1%.

**Tail cut**:
Expanding exact states only where a coarse policy goes: the states it enters with an expected count above `theta` keep all their actions, and every other successor is a leaf worth the optimistic or the pessimistic value of its block. The bounds are never looser than the coarse ones and equal them when nothing is expanded (ADR-0023).

**Pilot count**:
The forecast of how many states and edges the exact graph has, made before building it from one kernel per reroll and the bench legality by sets of families and free slots; the decision between an exact and an approximate answer reads it with two rates (ADR-0023).
_Avoid_: estimate (the type is `Estimate`, the act is the pilot count)

**Ladder**:
The coarse levels tried in order when the exact run is forecast to be too long: all irrelevant families in one group, then groups of 8, then groups of 4, then the tail cut at `theta` 1e-2, 1e-3 and 1e-4 over the finest of those that fits the time. The first whose certified gap is at most 1% is the answer; if none is, the narrowest interval is shown with the message that it is wider (ADR-0023).

## Foresight

**Hinekora's Lock** (the Lock):
A currency put on one item that lets it show the exact result of the next currency used on it. It is used up when applied, refused on corrupted, mirrored and unmodifiable items, and priced from the price file (ADR-0054, ADR-0056).
_Avoid_: lock (alone; the Lock is a currency, a metamod "lock" is a bench craft)

**Foresight** (a foreseeing item):
The state of an item under a Lock: hovering a currency shows its preview, and any change to the item ends it. The solver never stores it; Lock, look and react are one action (ADR-0054).
_Avoid_: lock state, preview mode

**Preview**:
The exact result a currency would give on a foreseeing item. It is fixed for the Lock's life, one per currency item, and independent of the other currencies' previews (owner, from play).
_Avoid_: estimate, simulation

**Peek**:
The solver's action kind for the Lock: it pays the Lock's price, throws every option's outcome at once, then takes the best result or gives up. Its value is a sorted-tail sweep (ADR-0054).
_Avoid_: lookahead, oracle action

**Option** and **fallback**:
An option of a Peek is a previewable action at the state, one per currency item. The fallback is the best action that is not an option: an unpreviewed action, the restart, or a burn.

**Previewable**:
What an action kind declares about the Lock: `named` (a source or the owner names it), `by_item_text` (only the Lock's text covers it, marked approximate) or `no`, the default, so it is applied blind (ADR-0055).
_Avoid_: lockable

**Acceptance set**:
The reaction of a Peek stored as a list of (option, result state) pairs the player takes, ranked, never as a threshold on a value. Under a fixed set the Peek expands into ordinary actions with pseudo-states (ADR-0054).
_Avoid_: threshold, decision rule

**Burn** and **relock**:
A burn is a cheap currency that changes no mod and ends the foresight, used to give a Lock up; a relock puts a new Lock on and throws every preview again. Each relock pays the Lock's price once more (ADR-0056).
_Avoid_: reset

**Lock line**:
The line every plan prints about the Lock: whether it was used, and the price N below which one Lock on a step of the plan would already lower its cost (ADR-0057).

## Evidence

**Admitted rule**:
A claim about game behaviour, with provenance, that the planner may use. Anything else is an open question.
_Avoid_: assumption, likely rule

**Provenance**:
Where an admitted rule comes from: source kind, URL, short quote, patch verified, date checked.

**Source kind**:
The kind of source behind an admitted rule: official, wiki, datamined, large-sample experiment, `coe` (Craft of Exile) or `owner` (the owner's in-game check or knowledge).

**Open question**:
A mechanics question no admitted rule answers; the actions and branches that depend on it are invisible to the solver until it is settled.
_Avoid_: unknown, TODO

**Approximate input**:
An admitted rule whose only support is Craft of Exile or a fit to a sample, marked `approximate`. Every answer lists those that the actions of its policy read (ADR-0028); this is separate from the certified gap, which measures the solver's merge.
_Avoid_: guess, assumption

**Ruleset**:
The one game patch and mode that all data and rules of one package are pinned to; now PoE 1 3.29.3.3, ordinary, for `crafting_system`. The PoE 2 package will pin its own (ADR-0017, ADR-0066).
_Avoid_: league, version

**PoE2 package**:
`crafting_system_poe2` (`src/crafting_system_poe2/`, tests in `tests_poe2/`): the Path of Exile 2 planner, developed beside the PoE1 package `crafting_system`. It imports from `crafting_system` only the neutral modules `solver`, `risk`, `budget`, `parallel` and `config`, and `crafting_system` never imports it (ADR-0066).
_Avoid_: PoE2 mode, PoE2 ruleset switch

## Sockets and quality

**Socket**:
A gem slot of a weapon or armour, white or red, green or blue. Sockets are white by default since 3.29.0, and a gem of any colour fits any socket (ADR-0046). An item stores one colour per socket and its link groups.
_Avoid_: slot (that is a mod slot, a prefix or suffix place)

**Link group**:
A run of sockets linked to each other, stored as sizes in socket order (`(3, 2, 1)`). A target's `links` asks for a group of at least that size, and its colours are counted in such a group (ADR-0046).
_Avoid_: link chain, linked sockets (that is the whole set)

**Finish**:
The part of a plan that sets sockets and quality after the mods are done: its own small decision problem, solved apart and added to the value of each goal state (ADR-0045). A target with no sockets has none.
_Avoid_: socketing, tail

**Class maximum**:
The most sockets an item's class allows, 6 for body armour, two-handers and bows, 4 for helmets, gloves and boots, 3 for one-handers and shields; the Jeweller's Orb is also bounded by the item-level gate (ADR-0046).
_Avoid_: socket limit

**Forced socket**:
The socket a Chromatic Orb makes non-white when every socket rolled white: the first one, so a one-socket item always becomes coloured. Its colour is an approximate input of the colour model, with the repeat exclusion (ADR-0047).
_Avoid_: guaranteed socket

**Bound flag**:
The one bit of the compressed state that says an Orb of Binding was used, kept only when the target names sockets, so that the finish starts from the sockets Binding left (ADR-0045, ADR-0048).
_Avoid_: linked flag

**Weapon and armour quality**:
The plain percent (to 20% from currency) that Blacksmith's Whetstones and Armourer's Scraps put on a weapon or armour. It raises the Chromatic Orb's non-white chance and is bought before the orbs (ADR-0049); the catalyst quality of jewellery is another kind (ADR-0027).
_Avoid_: quality (alone: say which kind)

## Prices

**Price file**:
The dated local file of prices, in Chaos Orbs, that the solver reads.
_Avoid_: price feed, price cache
