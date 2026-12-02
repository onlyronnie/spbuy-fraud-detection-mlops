"""PBI-23 (Elan, #29/#173): promote one registered model version to champion and prove it.

Verify the approved version and its predictions before changing the alias.
If any post-write check fails, restore the original aliases.
Nothing here reads data splits.
"""

import numpy as np
import pandas as pd

ALIAS = "champion"

# Made-up orders (no real IDs or customers). Same rows as elan_v1_mlflow.example_orders().
PROBE_ORDERS = pd.DataFrame({
    "order_value": [3.5, 12.0, 48.9, 120.0, 7.25, 60.0],
    "num_items_ordered": [1.0, 2.0, 5.0, 1.0, None, 3.0],
    "payment_method": ["credit card", "cash", "credit card", "paypal", "cash", "brand-new-wallet"],
    "collect_type": ["delivery", "pickup", "pickup", "delivery", "delivery", "pickup"],
    "country_code": ["MY", "PH", "TH", "BD", "PK", "MY"],
})
FLAG_COLUMNS = ("flag_for_review", "is_fraud", "prediction", "flag")


class PromotionError(RuntimeError):
    """A check failed. The message never carries data rows or credentials."""


def flags_from(output):
    """0/1 flags from a pyfunc output: a 1-D array, a Series, or a frame with a flag column."""
    if isinstance(output, pd.DataFrame):
        columns = [c for c in FLAG_COLUMNS if c in output.columns]
        if columns:
            values = output[columns[0]]
        elif output.shape[1] == 1:
            values = output.iloc[:, 0]
        else:
            raise PromotionError(f"Cannot find a flag column in {list(output.columns)}")
    else:
        values = np.asarray(output).ravel()
    flags = pd.Series(values).astype(float)
    if not flags.isin([0.0, 1.0]).all():
        raise PromotionError("predict() must return 0/1 flags (a threshold), not scores")
    return flags.astype(int).tolist()


def alias_holder(client, name, alias=ALIAS):
    """The version currently holding the alias on this name, or None."""
    version = client.get_registered_model(name).aliases.get(alias)
    if version is None:
        return None
    return client.get_model_version(name, version)


def promote(client, load_model, *, name, version, expected_run_id, decision,
            retire_names=(), expected_flags=None, alias=ALIAS, dry_run=False, probe=None):
    """Promote `name` version `version` to `alias` and verify it. Returns an evidence dict.

    client: an MlflowClient. load_model: a function uri -> loaded pyfunc model.
    decision: a short reference to the recorded team decision (PBI-21 record / issue link).
    """
    version = str(version)
    checks = []

    def check(label, ok, detail=""):
        checks.append({"check": label, "ok": bool(ok), "detail": detail})
        if not ok:
            raise PromotionError(f"FAILED: {label}" + (f" ({detail})" if detail else ""))

    if not decision or not decision.strip():
        raise PromotionError("A recorded team decision reference is required")

    chosen = client.get_model_version(name, version)
    check("version exists and is READY", chosen.status == "READY", f"status {chosen.status}")
    check("version comes from the approved run", chosen.run_id == expected_run_id,
          f"registry run {chosen.run_id}")

    before = alias_holder(client, name, alias)
    previous = None if before is None else {"name": name, "version": str(before.version),
                                            "run_id": before.run_id}
    others = []
    for other in retire_names:
        if other == name:
            raise PromotionError("--retire must name a DIFFERENT registered model")
        held = alias_holder(client, other, alias)
        if held is not None:
            others.append({"name": other, "version": str(held.version), "run_id": held.run_id})

    alias_uri, version_uri = f"models:/{name}@{alias}", f"models:/{name}/{version}"
    probe = PROBE_ORDERS if probe is None else probe
    check("probe contains at least one row", len(probe) > 0)

    def predict_flags(uri):
        try:
            flags = flags_from(load_model(uri).predict(probe.copy()))
        except PromotionError:
            raise
        except Exception as error:
            raise PromotionError(f"Model load or prediction failed ({type(error).__name__})") from error
        check("one flag per probe row", len(flags) == len(probe))
        return flags

    by_version = predict_flags(version_uri)
    if expected_flags is not None:
        check("flags match the owner's evidence (threshold applied in predict)",
              by_version == list(expected_flags), f"got {by_version}")
    if dry_run:
        return {"dry_run": True, "name": name, "version": version, "run_id": chosen.run_id,
                "previous_champion": previous, "would_retire": others,
                "probe_flags": by_version, "checks": checks}

    attempted_retirements = []
    try:
        client.set_registered_model_alias(name, alias, version)
        resolved = alias_holder(client, name, alias)
        check(f"@{alias} resolves to the chosen version",
              resolved is not None and str(resolved.version) == version)
        check(f"@{alias} resolves to the approved run", resolved.run_id == expected_run_id)
        by_alias = predict_flags(alias_uri)
        check("loads by alias and by version with identical flags", by_alias == by_version)
        for other in others:
            attempted_retirements.append(other)
            client.delete_registered_model_alias(other["name"], alias)
            check(f"old {other['name']}@{alias} removed",
                  alias_holder(client, other["name"], alias) is None)
    except Exception as error:
        rollback_failures = []
        original_aliases = [(other["name"], other["version"]) for other in attempted_retirements]
        original_aliases.append((name, previous["version"] if previous else None))
        for model_name, original_version in original_aliases:
            try:
                current = alias_holder(client, model_name, alias)
                current_version = str(current.version) if current else None
                if current_version != original_version:
                    if original_version is None:
                        client.delete_registered_model_alias(model_name, alias)
                    else:
                        client.set_registered_model_alias(model_name, alias, original_version)
                    restored = alias_holder(client, model_name, alias)
                    if (str(restored.version) if restored else None) != original_version:
                        rollback_failures.append(model_name)
            except Exception:
                rollback_failures.append(model_name)
        if rollback_failures:
            raise PromotionError("Promotion failed and alias rollback could not be verified for: "
                                 + ", ".join(rollback_failures)) from error
        detail = str(error) if isinstance(error, PromotionError) else type(error).__name__
        raise PromotionError(f"Promotion failed ({detail}); original aliases verified") from error

    return {"dry_run": False, "alias": alias, "name": name, "version": version,
            "run_id": resolved.run_id, "source": chosen.source, "model_uri": alias_uri,
            "version_uri": version_uri, "decision": decision.strip(),
            "previous_champion": previous, "retired": others,
            "rollback": None if previous is None else
            f"rerun with --name {name} --version {previous['version']} --run-id {previous['run_id']}",
            "probe_flags": by_alias, "checks": checks}


def pointer_markdown(evidence):
    """The single authoritative pointer block for docs/model_registry.md."""
    e = evidence
    rows = [("Registered model", f"`{e['name']}`"), ("Version", e["version"]),
            ("Alias", f"`@{e['alias']}` (on this name only)"), ("Run ID", f"`{e['run_id']}`"),
            ("Load with", f"`{e['model_uri']}`"), ("Same model by version", f"`{e['version_uri']}`"),
            ("Team decision", e["decision"]),
            ("Previous champion", "none" if not e["previous_champion"] else
             f"`{e['previous_champion']['name']}` v{e['previous_champion']['version']}"),
            ("Retired aliases", ", ".join(f"`{r['name']}@{e['alias']}`" for r in e["retired"]) or "none")]
    return "\n".join(["## Current champion", "", "| Field | Value |", "| --- | --- |",
                      *[f"| {k} | {v} |" for k, v in rows]])
