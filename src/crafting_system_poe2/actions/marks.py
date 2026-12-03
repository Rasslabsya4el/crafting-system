"""The marks that end crafting: a corrupted, mirrored or sanctified item takes no orb or essence of the planner (`item_mark.*`).

Every action that changes an item's mods asks `mark_refusal` first, after the item is validated, so the three claims are read in
one place. The Atziri's Temple currencies that act only on corrupted items are not actions yet.
"""

from crafting_system_poe2.items import Item
from crafting_system_poe2.rules import get_rule

CORRUPTED = get_rule("item_mark.corrupted_ends_crafting")
MIRRORED = get_rule("item_mark.mirrored_ends_crafting")
SANCTIFIED = get_rule("item_mark.sanctified_ends_crafting")
MARKS = (CORRUPTED, MIRRORED, SANCTIFIED)  # each claim's `value.mark` names the `Item` field it reads


def mark_refusal(action: str, item: Item) -> str | None:
    """Why `action` cannot be used on `item` because of a mark that ends crafting, or None when it carries none."""
    for rule in MARKS:
        mark = rule.value["mark"]
        if getattr(item, mark):
            return f"{action} cannot be used on a {mark} item ({rule.id})"
    return None
