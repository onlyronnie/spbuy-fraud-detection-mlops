# PBI-23: promote and verify the champion

Owner: **Elan** · Issues: #29 (PBI-23), #173 (T01)
Status: **The initial champion is live and verified.** See [the registry pointer](model_registry.md#current-champion) and [API readback evidence](evidence/champion_promotion.json).

| Piece | File |
| --- | --- |
| Promotion and checks | `src/ml/champion.py` |
| Command | `scripts/promote_champion.py` |
| Tests (local throwaway registry) | `tests/test_champion.py` |
| Evidence (after the real promotion) | `docs/evidence/champion_promotion.json` |
| Authoritative pointer | `docs/model_registry.md`, section "Current champion" (file created by PBI-22) |

## What the command checks

1. The chosen version exists, is `READY`, and comes from the **run the team approved**. A wrong run stops it before anything changes.
2. Before any write, it loads the selected version and verifies its binary predictions. A dry run stops after these checks.
3. For promotion, it sets `@champion` on **that registered-model name only**. An alias is not global: `name-a@champion` and `name-b@champion` are separate pointers.
4. `models:/<name>@champion` resolves to the chosen version and run.
5. The model loads through MLflow **by alias and by version**, and both give the same 0/1 flags on 6 made-up orders.
   - `predict()` must return flags, not scores. This catches a model whose threshold is not applied (the #364 issue).
   - With `--expected-flags`, the flags must also match the owner's own evidence.
6. If the champion moves to a different registered name, `--retire <old-name>` removes the old `@champion`. There is then only one champion pointer.

If a check fails after an alias write, the command attempts to restore the original alias versions and reports any restoration it cannot verify. The successful promotion receipt records the previous holder and any retired aliases.
No data split is read. The final test is never opened.

## Steps on the day

1. Confirm the PBI-21 ranking, PBI-22 registration and the selection-round count in #171. Record the team decision for PBI-23 before the live promotion.
2. Check the server: `curl <tracking-uri>/health` must return `OK`.
3. Dry run (changes nothing):

```powershell
python -m scripts.promote_champion <tracking-uri> --name <registered-name> --version <n> --run-id <approved-run-id> --decision "PBI-21, docs/model_reviews.md" --dry-run
```

Use `--probe-csv` with model-compatible synthetic rows when the model expects an input schema different from the default orders. Supply `--expected-flags` for the same rows when the owner has published expected predictions.

4. Real run, saving evidence:

```powershell
python -m scripts.promote_champion <tracking-uri> --name <registered-name> --version <n> --run-id <approved-run-id> --decision "PBI-21, docs/model_reviews.md" --expected-flags <owner's flags> --evidence docs/evidence/champion_promotion.json
```

5. Paste the printed "Current champion" block into `docs/model_registry.md`.
6. Save verification evidence from the MLflow registry API or UI. Crop the hostname if capturing a screenshot.
7. Ask a teammate to load `models:/<name>@champion` on their laptop and confirm the version.

## Tests

`tests/test_champion.py` uses a throwaway SQLite registry in a temp folder. It never touches the shared server.
It covers: promote and load, a wrong run refused, a dry run, moving to another name with the old alias removed, rollback recorded, a score-only model refused, flags that differ from the owner's evidence, and bad arguments.
