"""Child process for the kill-and-resume test: a 3-claim scripted run into
<work>/run. The parent sets HARNESS_FAILPOINT to SIGKILL it at a chosen point,
then runs it again without one to resume."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from env.loop import ReactScaffold
from harness.runner import run
from shakedown_helpers import ScriptPoster, http_stack, identity, make_env, tasks


def main(work: Path) -> int:
    env = make_env(work / "boston.duckdb")
    model, cache = http_stack(work / "run", ScriptPoster(), cache_path=work / "cache.sqlite")
    try:
        outcome = run(identity(), tasks(3), model=model, env=env, scaffold=ReactScaffold(), out_dir=work / "run")
    finally:
        cache.close()
    print(json.dumps({"complete": outcome.complete, "scorable": outcome.scorable}))
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
