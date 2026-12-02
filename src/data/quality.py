"""Read-only historical data-quality checks for PBI-02.

This module reports findings and proposed actions. It does not clean, drop,
relabel or overwrite source records. Country normalisation is used only in
diagnostic key comparisons, following PBI-01's proposed decision D-01.
"""

from dataclasses import dataclass
from hashlib import file_digest
from pathlib import Path
import argparse

import numpy as np
import pandas as pd


FILES = {name: f"{name}_base.csv" for name in ("customers", "orders", "labels")}
KEYS = {
    "customers": ["country_code", "customer_id"],
    "orders": ["country_code", "order_id"],
    "labels": ["country_code", "order_id"],
}
NUMERIC = {
    "customers": ["num_orders_last_50days", "num_cancelled_orders_last_50days",
                  "num_refund_orders_last_50days", "total_payment_last_50days",
                  "num_associated_customers"],
    "orders": ["order_value", "num_items_ordered", "refund_value"],
}
COLUMNS = {
    "customers": ["country_code", "customer_id", "mobile_verified", *NUMERIC["customers"],
                  "first_order_datetime"],
    "orders": ["country_code", "order_id", "collect_type", "payment_method",
               *NUMERIC["orders"], "order_date"],
    "labels": ["country_code", "order_id", "customer_id", "is_fraud"],
}


@dataclass
class QualityReport:
    checks: pd.DataFrame
    examples: dict[str, pd.DataFrame]
    profiles: dict[str, pd.DataFrame]
    provenance: pd.DataFrame

    @property
    def findings(self):
        return self.checks.loc[self.checks["affected_rows"].gt(0)].copy()


def blank(values):
    """Only actual nulls or blank/whitespace cells count as missing."""
    return values.isna() | values.astype("string").str.strip().eq("").fillna(False)


def parse_dates(values):
    """Separate missing, invalid and ambiguous numeric day/month dates.

    UTC is a common comparison representation, not evidence of source timezone.
    Ambiguous dates are excluded from chronological comparisons, not guessed.
    """
    text = values.astype("string").str.strip()
    parts = text.str.extract(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})(?:[ T].*)?$")
    first = pd.to_numeric(parts[0], errors="coerce")
    second = pd.to_numeric(parts[1], errors="coerce")
    ambiguous = (first.between(1, 12) & second.between(1, 12) & first.ne(second)).fillna(False)
    parsed = pd.to_datetime(text.mask(blank(text)), format="mixed", errors="coerce", utc=True)
    invalid = ~blank(text) & parsed.isna() & ~ambiguous
    return parsed.mask(ambiguous), invalid, ambiguous


def load_inputs(data_dir):
    frames, provenance = {}, []
    for name, filename in FILES.items():
        path = Path(data_dir) / filename
        if not path.is_file():
            raise FileNotFoundError(f"Missing {path}. Obtain the original CSV; do not generate a replacement.")
        with path.open("rb") as stream:
            digest = file_digest(stream, "sha256").hexdigest()
        # Preserve lexical types, empty cells and variants for inspection.
        frame = pd.read_csv(path, dtype="string", keep_default_na=False)
        frames[name] = frame
        provenance.append({"file": filename, "rows": len(frame), "columns": len(frame.columns),
                           "sha256": digest})
    return frames, pd.DataFrame(provenance)


def analyse(frames, provenance=None, sample_size=3):
    for name, required in COLUMNS.items():
        missing = sorted(set(required) - set(frames[name].columns))
        if missing:
            raise ValueError(f"{name}: missing required columns {missing}")
    raw = {name: frame.astype("string").reset_index(drop=True) for name, frame in frames.items()}
    records, examples, profiles, numbers, dates, id_patterns = [], {}, {}, {}, {}, {}

    def add(check_id, table, title, frame, mask, action, reason, checked=None,
            classification="Review", columns=None):
        mask = pd.Series(mask, index=frame.index).fillna(False).astype(bool)
        count = int(mask.sum())
        records.append({"check_id": check_id, "table": table, "check": title,
                        "affected_rows": count, "rows_checked": len(frame) if checked is None else int(checked),
                        "classification": classification, "proposed_action": action, "reason": reason,
                        "owner": "Elan", "implementation_owner": "Veron (PBI-04)",
                        "decision_status": "Pending Elan/Veron review" if count else "No issue observed"})
        if count:
            sample = frame.loc[mask, columns or list(frame.columns)].head(sample_size).copy()
            if table in FILES:
                sample.insert(0, "source_csv_row", sample.index + 2)
            examples[check_id] = sample.reset_index(drop=True)

    for name, frame in raw.items():
        for column in frame:
            action = "Investigate source meaning; propose an explicit retain/repair/reject rule. Never invent IDs or fraud labels."
            if column == "payment_method":
                action = "Propose retaining the order with an explicit unknown/missing payment category; confirm with Veron, rather than filling the most common provider."
            elif column == "first_order_datetime":
                action = "Preserve the missing source date; investigate recovery. Do not invent a first-order date or compute tenure from it. Agree downstream handling before PBI-04."
            elif column == "num_items_ordered":
                action = "Investigate missing source counts; do not assume one item. Agree nullable/quarantine handling; any learned model imputation belongs inside training."
            add(f"{name}.missing.{column}", name, f"Missing {column}", frame, blank(frame[column]),
                action,
                "Missing values require a field-specific decision rather than silent row deletion.", columns=[column])
        add(f"{name}.duplicate_rows", name, "Rows involved in exact duplicates", frame,
            frame.duplicated(keep=False), "Review duplicate groups and agree a deterministic conflict policy.",
            "Report all involved rows; do not silently choose a record.")
        country = frame["country_code"]
        add(f"{name}.country_format", name, "Non-canonical country_code representation", frame,
            ~blank(country) & country.ne(country.str.strip().str.upper()),
            "Propose trim + upper-case for country_code, as in PBI-01 D-01; obtain recorded sign-off.",
            "Raw country variants can create false orphan records and misleading key counts.", columns=["country_code"])
        for column in (c for c in frame if c.endswith("_id")):
            value = frame[column]
            id_patterns[name, column] = value.str.count(r"(.)\1{3,}").fillna(0).gt(0)
            add(f"{name}.id_whitespace.{column}", name, f"Whitespace in {column}", frame,
                ~blank(value) & value.ne(value.str.strip()), "Investigate against source; do not trim or replace IDs without approval.",
                "An identifier repair must not invent a different entity.", columns=["country_code", column])
            add(f"{name}.repeated_id_characters.{column}", name, f"Four or more repeated characters in {column}",
                frame, id_patterns[name, column],
                "Inspect representative IDs and their orphan/duplicate status; retain unless corruption is evidenced.",
                "PBI-01 raised this pattern as a hypothesis. The pattern alone does not prove corruption.",
                classification="Heuristic only", columns=["country_code", column])
        for column in NUMERIC.get(name, []):
            value = pd.to_numeric(frame[column].str.strip(), errors="coerce")
            finite = value.notna() & np.isfinite(value)
            numbers[name, column] = value.where(finite)
            add(f"{name}.numeric.{column}", name, f"Invalid numeric {column}", frame,
                ~blank(frame[column]) & ~finite, "Investigate representation and propose a tested conversion or explicit rejection.",
                "Unparseable and non-finite values cannot be used as measured quantities.", columns=[column])
            add(f"{name}.negative.{column}", name, f"Negative {column}", frame, finite & value.lt(0),
                "Flag for source investigation; propose a documented correction/rejection policy.",
                "A negative business amount or count is not silently changed to zero.", columns=[column])
            if column.startswith("num_"):
                add(f"{name}.fractional.{column}", name, f"Fractional {column}", frame,
                    finite & value.mod(1).ne(0), "Investigate impossible fractional counts; do not round without approval.",
                    "Counts must be integral. A string such as '2.0' is numerically integral.", columns=[column])
        date_column = "first_order_datetime" if name == "customers" else "order_date" if name == "orders" else None
        if date_column:
            parsed, invalid, ambiguous = parse_dates(frame[date_column])
            dates[name] = parsed
            add(f"{name}.invalid_date", name, f"Unparseable {date_column}", frame, invalid,
                "Investigate the original value and agree accepted formats; do not fabricate a date.",
                "Invalid dates are separate from missing and ambiguous dates.", columns=[date_column])
            add(f"{name}.ambiguous_date", name, f"Ambiguous day/month in {date_column}", frame, ambiguous,
                "Confirm the source date convention before conversion; exclude from chronology comparisons meanwhile.",
                "Both day/month interpretations are plausible; choosing one would be a guess.", columns=[date_column])
            shapes = frame[date_column].str.replace(r"\d", "D", regex=True).replace("", "<blank>")
            profiles[f"{name}.{date_column}.formats"] = shapes.value_counts().rename_axis("format_shape").reset_index(name="rows")

    orders, customers, labels = raw["orders"], raw["customers"], raw["labels"]
    items = numbers["orders", "num_items_ordered"]
    add("orders.zero_items", "orders", "Zero num_items_ordered", orders, items.eq(0),
        "Investigate the order and propose an explicit policy; do not replace with a guessed item count.",
        "An order with no items needs investigation; negative/fractional/unparseable values have separate checks.", columns=["order_id", "num_items_ordered"])
    for left, right, table in [("num_cancelled_orders_last_50days", "num_orders_last_50days", "customers"),
                                ("num_refund_orders_last_50days", "num_orders_last_50days", "customers"),
                                ("refund_value", "order_value", "orders")]:
        a, b = numbers[table, left], numbers[table, right]
        comparable = a.notna() & b.notna()
        add(f"{table}.exceeds.{left}", table, f"{left} exceeds {right}", raw[table], comparable & a.gt(b),
            "Flag and investigate source definitions, time windows and units; retain pending a documented decision.",
            "The apparent inconsistency is not sufficient evidence for deletion or automatic capping.",
            checked=comparable.sum(), columns=[*KEYS[table], left, right])

    refund_flag = numbers["orders", "refund_value"].gt(numbers["orders", "order_value"])
    refund_context = pd.DataFrame({"country_code": orders["country_code"].str.strip().str.upper(),
                                   "flagged": refund_flag.fillna(False).astype(int)})
    refund_context = refund_context.groupby("country_code").agg(total_orders=("flagged", "size"),
        refund_exceeds_order=("flagged", "sum")).reset_index()
    refund_context["percent_flagged"] = (100 * refund_context["refund_exceeds_order"] / refund_context["total_orders"]).round(2)
    profiles["refund_inconsistencies_by_country"] = refund_context

    fraud = pd.to_numeric(labels["is_fraud"].str.strip(), errors="coerce")
    add("labels.invalid_fraud", "labels", "Non-binary fraud labels", labels,
        ~blank(labels["is_fraud"]) & ~fraud.isin([0, 1]),
        "Investigate authoritative labels; quarantine/reject unresolved labels under an approved policy. Never infer is_fraud.",
        "The target must be 0 or 1; a missing or invalid target cannot be invented.", columns=["country_code", "order_id", "is_fraud"])
    add("labels.fraud_format", "labels", "Non-canonical binary label representation", labels,
        fraud.isin([0, 1]) & ~labels["is_fraud"].isin(["0", "1"]),
        "Propose a tested representation-only conversion after confirming the value; retain the original evidence.",
        "A numeric binary value in another representation differs from a genuinely non-binary target.", columns=["is_fraud"])

    for table, column in [("customers", "mobile_verified"), ("orders", "collect_type"), ("orders", "payment_method")]:
        frame, value = raw[table], raw[table][column]
        frequency = value.value_counts(dropna=False).rename_axis("raw_value").reset_index(name="rows")
        frequency["comparison_token"] = frequency["raw_value"].str.strip().str.casefold().str.replace(r"\s+", " ", regex=True)
        dominant = frequency.drop_duplicates("comparison_token").set_index("comparison_token")["raw_value"]
        frequency["candidate_representation"] = frequency["comparison_token"].map(dominant)
        profiles[f"{table}.{column}"] = frequency
        token = value.str.strip().str.casefold().str.replace(r"\s+", " ", regex=True)
        variants = ~blank(value) & value.ne(token.map(dominant))
        action = "Review the frequency table and propose consistent representation; do not merge distinct payment providers by name similarity."
        if column == "collect_type":
            action = "Propose an explicit spelling map for Delivery/delivery and pickup after confirming their service meanings; do not merge different collection categories."
        elif column == "mobile_verified":
            action = "Review case/whitespace variants separately from Boolean meaning; approve the representation and semantic mapping explicitly."
        add(f"{table}.variants.{column}", table, f"Case/whitespace variants of {column}", frame, variants,
            action,
            "The most frequent spelling is an inspection aid, not an approved semantic mapping.", columns=[column])
    mobile = customers["mobile_verified"].str.strip().str.casefold()
    add("customers.mobile_encoding", "customers", "Alternative/unknown mobile_verified encoding", customers,
        ~blank(mobile) & ~mobile.isin(["true", "false"]),
        "Confirm the meaning of each encoding (including yes/no or 0/1) and approve an explicit mapping; leave unknowns unresolved.",
        "The base-file Boolean spellings are True/False. Other tokens need a recorded semantic decision.", columns=["mobile_verified"])

    # Temporary diagnostic views: only country_code is normalised; IDs remain exact.
    keyed = {name: frame.assign(country_code=frame["country_code"].str.strip().str.upper()) for name, frame in raw.items()}
    valid = {}
    for name, frame in keyed.items():
        valid[name] = ~pd.concat([blank(frame[c]) for c in KEYS[name]], axis=1).any(axis=1)
        duplicated = valid[name] & frame.duplicated(KEYS[name], keep=False)
        add(f"{name}.duplicate_keys", name, "Rows involved in duplicate composite keys", raw[name], duplicated,
            "Review complete conflicting groups before choosing a keep/update/reject rule.",
            "Normalising country must not collapse distinct records unnoticed.", checked=valid[name].sum(), columns=KEYS[name])
    joins, orphan_patterns = [], []

    def relationship(left_name, right_name, keys, relation_id):
        left, right = keyed[left_name], keyed[right_name]
        left_valid = ~pd.concat([blank(left[c]) for c in keys], axis=1).any(axis=1)
        right_valid = ~pd.concat([blank(right[c]) for c in keys], axis=1).any(axis=1)
        right_index = pd.MultiIndex.from_frame(right.loc[right_valid, keys]).unique()
        matched = pd.Series(pd.MultiIndex.from_frame(left[keys]).isin(right_index), index=left.index) & left_valid
        orphan = left_valid & ~matched
        add(f"joins.{relation_id}", left_name, f"{left_name} records without matching {right_name}", raw[left_name], orphan,
            "Investigate missing/corrupted references and agree whether to quarantine/exclude from labelled joins; retain counts and source evidence.",
            "Do not silently drop or match across countries using the identifier alone.", checked=left_valid.sum(), columns=keys)
        id_column = keys[-1]
        patterned = orphan & id_patterns[left_name, id_column]
        orphan_patterns.append({"relationship": f"{left_name} -> {right_name}", "orphan_rows": int(orphan.sum()),
                                "orphan_rows_with_repeated_id_pattern": int(patterned.sum()),
                                "orphan_rows_without_pattern": int((orphan & ~id_patterns[left_name, id_column]).sum())})
        other_country = orphan & left[id_column].isin(right.loc[right_valid, id_column])
        add(f"joins.{relation_id}.country_mismatch", left_name, f"Unmatched {id_column} found under another country", raw[left_name], other_country,
            "Investigate the country/reference in the authoritative source; do not join on ID alone.",
            "An ID-only match is a possible cross-country conflict, not proof that the composite key is wrong.", checked=orphan.sum(), columns=keys)
        joins.append({"relationship": f"{left_name} -> {right_name}", "keyed_left_rows": int(left_valid.sum()),
                      "matched_left_rows": int(matched.sum()), "orphan_left_rows": int(orphan.sum()),
                      "missing_key_rows_excluded": int((~left_valid).sum())})
        return matched

    relationship("orders", "labels", KEYS["orders"], "orders_without_labels")
    relationship("labels", "orders", KEYS["orders"], "labels_without_orders")
    relationship("labels", "customers", KEYS["customers"], "labels_without_customers")
    # Customers without labelled orders are context, not automatically dirty rows.
    customer_index = pd.MultiIndex.from_frame(keyed["customers"][KEYS["customers"]])
    label_customer_index = pd.MultiIndex.from_frame(keyed["labels"][KEYS["customers"]]).unique()
    profiles["customers_without_labelled_orders"] = pd.DataFrame([{"rows": int((valid["customers"] & ~pd.Series(customer_index.isin(label_customer_index))).sum()),
        "interpretation": "Reference-only customers are retained; absence of a labelled order alone is not an error."}])
    profiles["join_counts"] = pd.DataFrame(joins)
    profiles["orphan_id_patterns"] = pd.DataFrame(orphan_patterns)

    # Exclude ambiguous/missing composite keys before joining; never pick an arbitrary duplicate.
    unique = {name: frame.loc[valid[name] & ~frame.duplicated(KEYS[name], keep=False)].copy()
              for name, frame in keyed.items()}
    left = unique["orders"][[*KEYS["orders"], "order_date"]].assign(order_csv_row=unique["orders"].index + 2)
    bridge = unique["labels"][[*KEYS["orders"], "customer_id"]]
    right = unique["customers"][[*KEYS["customers"], "first_order_datetime"]]
    linked = left.merge(bridge, on=KEYS["orders"], validate="one_to_one").merge(right, on=KEYS["customers"], validate="many_to_one")
    order_dates, _, _ = parse_dates(linked["order_date"])
    customer_dates, _, _ = parse_dates(linked["first_order_datetime"])
    comparable = order_dates.notna() & customer_dates.notna()
    # A date-only order is not known to occur at midnight. Compare calendar days
    # whenever either value lacks a clock time, avoiding false same-day flags.
    precise = linked["order_date"].str.contains(r"\d{1,2}:\d{2}", regex=True, na=False) & linked["first_order_datetime"].str.contains(r"\d{1,2}:\d{2}", regex=True, na=False)
    before = order_dates.lt(customer_dates).where(precise, order_dates.dt.normalize().lt(customer_dates.dt.normalize()))
    add("joins.order_before_customer", "joined_orders", "order_date before customer first-order date", linked, comparable & before,
        "Investigate date precision, source-history definitions and join evidence; retain pending an explicit rule.",
        "Calendar-day comparison is used if either source lacks a time. Snapshot membership does not prove prediction-time availability.",
        checked=comparable.sum())
    profiles["chronology_coverage"] = pd.DataFrame([{"uniquely_linked_orders": len(linked),
        "comparable_dates": int(comparable.sum()), "excluded_missing_invalid_ambiguous_dates": int((~comparable).sum()),
        "full_timestamp_comparisons": int((comparable & precise).sum())}])
    return QualityReport(pd.DataFrame(records), examples, profiles,
                         pd.DataFrame() if provenance is None else provenance)


def write_register(report, path):
    """Write an initial proposal register; this function never supplies approval."""
    def table(frame):
        def cell(value):
            return str(value).replace("|", "\\|").replace("\n", " ")
        lines = ["| " + " | ".join(map(cell, frame.columns)) + " |",
                 "| " + " | ".join(["---"] * len(frame.columns)) + " |"]
        lines += ["| " + " | ".join(map(cell, row)) + " |" for row in frame.itertuples(index=False, name=None)]
        return "\n".join(lines)

    findings = report.findings
    text = """# PBI-02 — Historical data-quality findings and proposed cleaning rules

Accountable owner: **Elan**. Proposed cleaning implementation owner: **Veron (PBI-04)**.
Decision status: **Pending Elan/Veron review**. No rule is approved by this report.

## Scope and reproduction

Run `notebooks/02_quality.ipynb` from top to bottom using the original CSVs in
`data/raw/`. The checks live in `src/data/quality.py`; examples and every zero/non-zero
check are displayed in the notebook. Source files are never overwritten, cleaned,
resampled or silently pruned. CSV row numbers include the header (first data row = 2).

Diagnostic joins use PBI-01's proposed D-01: trim/upper-case country_code, orders ↔
labels on country_code + order_id, then labels ↔ customers on country_code + customer_id.
IDs are not repaired. D-01 still requires its independent review/sign-off.

## Measured input versions

""" + table(report.provenance) + "\n\n## Findings and decision register\n\n"
    text += "Counts are affected **rows**, not unique entities. Checks overlap; do not sum them to obtain a dirty-row total. Duplicate checks count all involved rows. `rows_checked` records comparison coverage, not the number of affected rows.\n\n"
    text += table(findings[["check_id", "affected_rows", "rows_checked", "classification", "proposed_action", "reason", "owner", "implementation_owner", "decision_status"]])
    text += "\n\n## Join reconciliation\n\n" + table(report.profiles["join_counts"])
    text += "\n\n" + table(report.profiles["customers_without_labelled_orders"])
    text += "\n\nThis reference count means no matching customer reference in labels, including labels whose order may be unmatched. It is separate from the fully joined eligible-order count.\n\n"
    text += "\n\n### Repeated-character IDs among orphans\n\n" + table(report.profiles["orphan_id_patterns"])
    text += "\n\nThe same pattern also occurs in matched IDs. It may help prioritise inspection, but does not justify deleting a row or guessing a replacement ID.\n\n"
    text += "## Refund inconsistency by country\n\n" + table(report.profiles["refund_inconsistencies_by_country"])
    text += "\n\nRetain and flag these amounts pending confirmation of source definitions, currency/units and refund meaning. The comparison is a review flag, not proof that every flagged record is corrupt. Do not cap refunds or delete the flagged orders automatically.\n\n"
    text += "## Observed category representations\n\n"
    for key in ("customers.mobile_verified", "orders.collect_type", "orders.payment_method"):
        frequency = report.profiles[key]
        if key.endswith("payment_method"):
            frequency = frequency.loc[frequency["raw_value"].ne(frequency["candidate_representation"])]
        text += "### " + key + "\n\n" + table(frequency) + "\n\n"
    text += "Candidate spellings are proposals for representation only. Confirm the meaning of `yes` before mapping it to a Boolean; do not merge distinct payment providers on name similarity. The variant counts describe minority spellings, not an approved changed-row count.\n\n"
    text += "\n\n## Date comparison coverage\n\n" + table(report.profiles["chronology_coverage"])
    text += """

Date-only orders are compared at calendar-day precision; a midnight placeholder must
not make a same-day order appear earlier than a customer's first-order timestamp.
Ambiguous numeric day/month dates are reported separately and excluded from this
comparison until their source convention is confirmed. Missing or duplicate join keys
are never matched arbitrarily. Repeated-character IDs are a review heuristic, not
proof of corruption. Refund/count inconsistencies are flagged rather than deleted or capped.

## Approval and hand-off before PBI-04

Elan must review the evidence and proposed action for each non-zero finding with Veron.
Record the final action, rationale, decision owner, date and identifiable GitHub
approval link below (or link a reviewed decision table). Keep unresolved rules Pending;
this generated proposal is not a teammate approval. Do not invent IDs, is_fraud or dates.

| Decision scope | Prepared by | Reviewer | Status | Date / approval evidence |
| --- | --- | --- | --- | --- |
| Non-zero quality findings and unresolved cleaning rules | Elan | Veron | Pending | Not yet supplied |

The notebook's checks are diagnostic only. Cleaning functions belong to PBI-04, and
prediction-time feature validity must still be established under PBI-06.
"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--register", type=Path, help="Write/replace the initial proposal register; never auto-approve rules.")
    args = parser.parse_args()
    data, source = load_inputs(args.data_dir)
    result = analyse(data, source)
    print(result.findings[["check_id", "affected_rows", "rows_checked"]].to_string(index=False))
    print(result.profiles["join_counts"].to_string(index=False))
    print(result.profiles["chronology_coverage"].to_string(index=False))
    if args.register:
        write_register(result, args.register)
