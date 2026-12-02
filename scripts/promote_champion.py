"""PBI-23 (Elan, #173): promote the team's chosen registered version to `@champion`.

Run it only AFTER the PBI-21 decision is recorded and Veron has registered the top two (PBI-22).
Always do a dry run first: it verifies the approved version and its predictions before any write.

    python -m scripts.promote_champion <tracking-uri> --name <registered-name> --version <n> \
        --run-id <approved-run-id> --decision "PBI-21 decision, docs/model_reviews.md" --dry-run
    python -m scripts.promote_champion <tracking-uri> --name <registered-name> --version <n> \
        --run-id <approved-run-id> --decision "..." --expected-flags 0,0,1,1,1,1 \
        --evidence docs/evidence/champion_promotion.json

--retire <other-name> removes `@champion` from a registered model that previously held it.
Exit code 0 = promoted and every check passed.
"""

import argparse
import json
import sys
from pathlib import Path

from src.ml.champion import PromotionError, pointer_markdown, promote


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("tracking_uri")
    parser.add_argument("--name", required=True, help="registered-model name")
    parser.add_argument("--version", required=True)
    parser.add_argument("--run-id", required=True, help="the run the team approved")
    parser.add_argument("--decision", required=True, help="where the team decision is recorded")
    parser.add_argument("--retire", action="append", default=[], help="other name losing @champion")
    parser.add_argument("--probe-csv", type=Path, help="model-compatible synthetic probe rows")
    parser.add_argument("--expected-flags", help="comma list of the owner's 0/1 flags on the probe")
    parser.add_argument("--evidence", type=Path, help="write the JSON evidence here")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    import mlflow
    import pandas as pd
    from mlflow.tracking import MlflowClient
    mlflow.set_tracking_uri(args.tracking_uri)
    print(f"mlflow {mlflow.__version__} -> {args.tracking_uri}")
    expected = None if not args.expected_flags else [int(f) for f in args.expected_flags.split(",")]
    try:
        probe = pd.read_csv(args.probe_csv) if args.probe_csv else None
        evidence = promote(MlflowClient(), mlflow.pyfunc.load_model, name=args.name,
                           version=args.version, expected_run_id=args.run_id,
                           decision=args.decision, retire_names=args.retire,
                           expected_flags=expected, dry_run=args.dry_run, probe=probe)
    except PromotionError as error:
        print(error)
        return 1
    for c in evidence["checks"]:
        print(f"  [OK] {c['check']}")
    if args.dry_run:
        print(json.dumps(evidence, indent=2))
        print("Dry run only: nothing changed.")
        return 0
    if args.evidence:
        args.evidence.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
        print(f"Evidence: {args.evidence}")
    print("\nPaste into docs/model_registry.md:\n")
    print(pointer_markdown(evidence))
    return 0


if __name__ == "__main__":
    sys.exit(main())
