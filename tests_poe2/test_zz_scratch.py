import dataclasses, time, pickle
from collections import defaultdict
from test_planner_entry import data, MOVEMENT_SPEED_BOOTS, PRICES  # noqa
from crafting_system_poe2.planner import plan_target
from crafting_system_poe2.planner.text import _item, _unused, plan_text
from crafting_system_poe2.prices.price_file import load_price_file
from crafting_system_poe2.targets import Requirement

def test_show(data):
    target = dataclasses.replace(MOVEMENT_SPEED_BOOTS, requirements=(Requirement(("MovementVelocity",)), Requirement(("ChaosResistance",), worst_tier=3)))
    plan = plan_target(target, load_price_file(PRICES), data)
    open("/root/projects/crafting system/.claude/scratch/t2067/small-after.txt", "w").write("\n".join(plan_text(plan, data)))
    groups = defaultdict(list)
    for step in plan.steps:
        groups[_item(step.state, plan, data)].append(step)
    for item, steps in groups.items():
        moves = {s.move.action for s in steps}
        if len(moves) < 2: continue
        print("==", item, {m: sum(1 for s in steps if s.move.action == m) for m in moves})
        if len(steps) > 30: continue
        for s in sorted(steps, key=lambda s: s.move.action):
            print("   ", s.move.action[:20], round(s.expected, 2), "|", "; ".join(_unused(s.item, plan, data, texts=True)), "|", s.state.junk, [sl for sl in s.state.slots if not sl.meets])
