"""Reproducible example: two timelines share one checkpoint."""
import json
from .models import world


def main():
    origin = world()
    baseline = origin.digest()
    a, b = origin.fork(), origin.fork()
    for branch, operands in ((a, (4, 7)), (b, (4, 8))):
        branch.schedule(0, "cpu", "request", operands)
        branch.run()
    print(json.dumps({"schema": "tayf.u0.demo.v1", "origin_unchanged": origin.digest() == baseline,
                      "origin": baseline, "branches": [
                          {"result": branch.state("sink")[0], "tick": branch.tick,
                           "events": branch.processed, "digest": branch.digest()}
                          for branch in (a, b)]}, indent=2))


if __name__ == "__main__":
    main()
