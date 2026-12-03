"""Command line of the PoE2 data layer: `python -m crafting_system_poe2.data fetch|verify|summary`.

`fetch` downloads the pinned files of both sources (repoe-fork PoE2 export, Craft of Exile's weights) into the cache (only what
is missing or wrong) and checks their hashes; `verify` re-checks the cache without any network; `summary` loads and normalizes
the cached data and prints its counts and how far the weights cover the mods. A `DataError` prints `error: <message>` to stderr
and exits 1.
"""

import argparse
import sys
import time
from collections import Counter
from collections.abc import Sequence

from .coverage import weight_coverage
from .errors import DataError
from .fetch import fetch, verify_cache
from .load import load_game_data


def _summary() -> None:
    started = time.perf_counter()
    data = load_game_data()
    seconds = time.perf_counter() - started
    print(f"loaded {data.version} in {seconds:.1f} s")
    print("mods by domain and generation type:", dict(Counter((m.domain, m.generation_type) for m in data.mods.values())))
    print("essence-only mods:", sum(m.is_essence_only for m in data.mods.values()))
    bases = data.base_items.values()
    print(f"bases: {len(data.base_items)} (item domain {sum(b.domain == 'item' for b in bases)}, of them released "
          f"{sum(b.domain == 'item' and b.release_state == 'released' for b in bases)}; misc domain (jewels) "
          f"{sum(b.domain == 'misc' for b in bases)}, of them released "
          f"{sum(b.domain == 'misc' and b.release_state == 'released' for b in bases)})")
    print(f"item classes: {len(data.item_classes)}; tags: {len(data.tags)}; mod pools: {len(data.mod_pools)}; "
          f"augments: {len(data.augments)}; stat translations: {len(data.stat_translations)}")
    print(f"essences: {len(data.essences)} by tier {dict(Counter(e.tier for e in data.essences.values()))}; "
          f"alloys: {len(data.alloys)}")
    weights = data.weights
    print(f"weights: {weights.provenance}; classes {len(weights.classes)}, bases {len(weights.class_of_base)}, "
          f"weights {sum(len(c.weights) for c in weights.classes.values())}; dropped {dict(weights.dropped)}")
    coverage = weight_coverage(data)
    print(f"coverage: {coverage.rollable} rollable (mod, base) pairs, {coverage.weighted} weighted, "
          f"{len(coverage.unweighted)} unweighted in {len(coverage.unweighted_mods())} mods; "
          f"{len(coverage.weighted_not_rollable)} weighted pairs the spawn tags say cannot roll")
    print("rollable and weighted pairs by domain:", {domain: f"{r} rollable, {w} weighted" for domain, (r, w) in coverage.by_domain.items()})
    print("unweighted pairs by item class:", dict(coverage.unweighted_by_item_class(data).most_common()))
    classed = coverage.unweighted_on_classed_bases(data)
    print(f"unweighted pairs on bases the weight source has a class for: {len(classed)}")
    nowhere = coverage.mods_with_no_weight_anywhere(data)
    print(f"mods that can roll and have no weight on any base: {len(nowhere)}: {', '.join(nowhere)}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m crafting_system_poe2.data", description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("fetch", "verify", "summary"))
    args = parser.parse_args(argv)
    try:
        if args.command == "fetch":
            for result in fetch():
                print(f"{result.source}/{result.name}: {result.status}, {result.size} bytes, sha256 {result.sha256[:12]}")
        elif args.command == "verify":
            verify_cache()
            print("the cache matches the pin")
        else:
            _summary()
    except DataError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
