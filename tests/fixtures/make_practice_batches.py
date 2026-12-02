"""Create synthetic practice batches for PBI-47.

Every value is generated from a fixed seed: no row is copied from the base CSVs
or the tutor's interview data, and no credentials are involved. Value formats,
categories and rough proportions follow the team's PBI-01 to PBI-03 notebook
outputs, so the batches look like the base data to the cleaner and the ETL.

Each batch is three files named customers_<suffix>.csv, orders_<suffix>.csv and
labels_<suffix>.csv. manifest.json records each batch's purpose, row counts, the
issues planted on purpose and the outcome a correct pipeline should produce.
Those expected values come from this script, not from src/data/clean.py, so
PBI-04-T03 can check the cleaner against them independently.

Run from the repository root:
    python tests/fixtures/make_practice_batches.py
    python tests/fixtures/make_practice_batches.py --check-base data/raw   # no ID overlaps with base
"""

from pathlib import Path
import argparse
import json

import numpy as np
import pandas as pd

SEED = 1519
OUT_DIR = Path(__file__).resolve().parent / "batches"
FILES = ("customers", "orders", "labels")

# Order shares and fraud rates by country (PBI-03, notebooks/03_eda.ipynb).
COUNTRIES = {"MY": (0.380, 0.039), "PH": (0.296, 0.085), "PK": (0.195, 0.245),
             "TH": (0.067, 0.060), "BD": (0.063, 0.293)}
# Raw spellings as they appear in the base data (PBI-02, notebooks/02_quality.ipynb).
COMMON_PAYMENTS = {"payment on Delivery": 0.33, "cybersource": 0.14, "online banking": 0.13,
                   "credit card": 0.12, "generic creditcard": 0.076, "balance": 0.027,
                   "invoice": 0.002, "no payment": 0.0007, "cybersource applepay": 0.0006,
                   "paypal": 0.0004}
COUNTRY_PAYMENTS = {"MY": {"boost wallet": 0.017, "adyen hpp molpay": 0.002},
                    "PH": {"antfinancial gcash": 0.35}, "PK": {"jazzcash wallet": 0.014},
                    "TH": {"antfinancial truemoney": 0.15}, "BD": {"antfinancial bkash": 0.30}}
PAYMENT_RISK = {"jazzcash wallet": 3.0, "no payment": 3.0, "generic creditcard": 1.8,
                "payment on Delivery": 1.4, "cybersource": 0.4, "online banking": 0.45}


class Generator:
    def __init__(self, seed=SEED):
        self.rng = np.random.default_rng(seed)
        self.used_ids = set()

    def ids(self, n):
        """Unique 10-character hex IDs, never reused across batches."""
        out = []
        while len(out) < n:
            value = f"{int(self.rng.integers(0, 16 ** 10)):010x}"
            if value not in self.used_ids:
                self.used_ids.add(value)
                out.append(value)
        return out

    def records(self, n_orders, start, end):
        """Clean, base-like customers, orders and labels for one date window."""
        rng = self.rng
        n_customers = max(1, round(n_orders / 1.05))
        shares = np.array([v[0] for v in COUNTRIES.values()])
        countries = rng.choice(list(COUNTRIES), n_customers, p=shares / shares.sum())
        customer_ids = self.ids(n_customers)
        owner = np.concatenate([np.arange(n_customers),
                                rng.integers(0, n_customers, n_orders - n_customers)])
        rng.shuffle(owner)

        days = (pd.Timestamp(end) - pd.Timestamp(start)).days + 1
        order_dates = pd.Timestamp(start) + pd.to_timedelta(rng.integers(0, days, n_orders), unit="D")
        order_country = countries[owner]
        collect = np.where(rng.random(n_orders) < 0.0127, "pickup", "Delivery")
        payment = []
        for country in order_country:
            options = {**COMMON_PAYMENTS, **COUNTRY_PAYMENTS[country]}
            weights = np.array(list(options.values()))
            payment.append(rng.choice(list(options), p=weights / weights.sum()))
        payment = np.array(payment)

        risk = np.array([COUNTRIES[c][1] for c in order_country])
        risk *= np.where(collect == "pickup", 2.5, 1.0)
        risk *= np.array([PAYMENT_RISK.get(p, 1.0) for p in payment])
        is_fraud = (rng.random(n_orders) < np.minimum(risk, 0.95)).astype(int)

        order_value = np.round(np.maximum(0.5, rng.lognormal(np.log(5.5), 0.75, n_orders)), 4)
        items = rng.geometric(0.4, n_orders).astype(float)
        refund = np.zeros(n_orders)
        refunded = (is_fraud == 0) & (rng.random(n_orders) > 0.35)
        above = refunded & (rng.random(n_orders) < 0.30)
        refund[refunded] = order_value[refunded] * rng.uniform(0.05, 1.0, refunded.sum())
        refund[above] = order_value[above] * rng.uniform(1.05, 2.5, above.sum())
        refund = np.round(refund, 2)

        first_order_ref = pd.Series(order_dates).groupby(owner).min().reindex(range(n_customers))
        first_order = first_order_ref - pd.to_timedelta(rng.integers(0, 700, n_customers), unit="D")
        first_order += pd.to_timedelta(rng.integers(0, 86400, n_customers), unit="s")

        n_orders_50 = np.where(rng.random(n_customers) < 0.046, 0,
                               np.round(rng.lognormal(np.log(20), 0.9, n_customers))).astype(int)
        cancelled = np.where(rng.random(n_customers) < 0.726, 0, rng.geometric(0.35, n_customers))
        refunds = np.where(rng.random(n_customers) < 0.683, 0, rng.geometric(0.30, n_customers))
        customers = pd.DataFrame({
            "country_code": countries, "customer_id": customer_ids,
            "mobile_verified": np.where(rng.random(n_customers) < 0.0005, "False", "True"),
            "num_orders_last_50days": n_orders_50,
            "num_cancelled_orders_last_50days": np.minimum(cancelled, n_orders_50),
            "num_refund_orders_last_50days": np.minimum(refunds, n_orders_50),
            "total_payment_last_50days": np.round(n_orders_50 * rng.lognormal(np.log(11.6), 0.5, n_customers), 4),
            "num_associated_customers": np.minimum(rng.geometric(0.45, n_customers), 101),
            "first_order_datetime": first_order.dt.strftime("%Y-%m-%d %H:%M:%S").to_numpy(),
        })
        order_ids = self.ids(n_orders)
        orders = pd.DataFrame({
            "country_code": order_country, "order_id": order_ids, "collect_type": collect,
            "payment_method": payment, "order_value": order_value, "num_items_ordered": items,
            "refund_value": refund, "order_date": order_dates.strftime("%Y/%m/%d"),
        })
        labels = pd.DataFrame({"country_code": order_country, "order_id": order_ids,
                               "customer_id": np.array(customer_ids)[owner], "is_fraud": is_fraud})
        return {name: frame.astype(str) for name, frame in
                {"customers": customers, "orders": orders, "labels": labels}.items()}

    def pick(self, frame, n, exclude=()):
        """Row positions for planting an issue; each row is used for one issue only."""
        pool = np.setdiff1d(np.arange(len(frame)), np.array(list(exclude), dtype=int))
        chosen = self.rng.choice(pool, n, replace=False)
        return list(chosen)


def key(frame, columns):
    """Composite key after D-01 country normalisation (trim + upper)."""
    parts = frame[columns].copy()
    parts["country_code"] = parts["country_code"].str.strip().str.upper()
    for column in columns[1:]:
        parts[column] = parts[column].str.strip()
    usable = parts.ne("").all(axis=1)
    return set(map(tuple, parts[usable].to_numpy())), parts


def join_counts(frames):
    """Orphan counts under the PBI-01 composite keys (what PBI-05 should report)."""
    orders, _ = key(frames["orders"], ["country_code", "order_id"])
    customers, _ = key(frames["customers"], ["country_code", "customer_id"])
    _, label_orders = key(frames["labels"], ["country_code", "order_id"])
    _, label_customers = key(frames["labels"], ["country_code", "customer_id"])
    label_order_keys = set(map(tuple, label_orders.to_numpy()))
    return {
        "orders_without_labels": len(orders - label_order_keys),
        "labels_without_orders": int(sum(tuple(r) not in orders for r in label_orders.to_numpy())),
        "labels_without_customers": int(sum(tuple(r) not in customers for r in label_customers.to_numpy())),
    }


def refund_exceeds(orders):
    order = pd.to_numeric(orders["order_value"], errors="coerce")
    refund = pd.to_numeric(orders["refund_value"], errors="coerce")
    return int((refund > order).sum())


def batch_valid(gen):
    frames = gen.records(200, "2023-05-12", "2023-05-18")
    return frames, {
        "task": "PBI-47-T01 (#312)",
        "purpose": "Clean new records with IDs not in the base data. Everything should load.",
        "planted": {},
        "expected_cleaner": {"rejected": {f: 0 for f in FILES}, "dropped": {f: 0 for f in FILES},
                             "flags": {"flag_refund_exceeds_order": refund_exceeds(frames["orders"])}},
        "expected_pipeline": "accept all rows",
    }


def plant_repairable(gen, frames, counts):
    """Plant the repairable issue types counted in PBI-02; returns the planted counts."""
    c, o, l = frames["customers"], frames["orders"], frames["labels"]
    used = {"customers": set(), "orders": set(), "labels": set()}

    def rows(name, frame, n):
        chosen = gen.pick(frame, n, used[name])
        used[name].update(chosen)
        return chosen

    for i in rows("customers", c, counts["customers_country_variant"]):
        c.iat[i, 0] = gen.rng.choice([" ", ""]) + c.iat[i, 0].lower() + gen.rng.choice([" ", ""])
    for i, token in zip(rows("customers", c, counts["mobile_mapped"]), ["yes", "yes", "yes", "Y", "no", "yes"] * 100):
        c.at[i, "mobile_verified"] = token
    for i in rows("customers", c, counts["mobile_unrecognised"]):
        c.at[i, "mobile_verified"] = "maybe"
    for i in rows("customers", c, counts["first_order_datetime_missing"]):
        c.at[i, "first_order_datetime"] = ""
    for i in rows("customers", c, counts.get("count_as_decimal_text", 0)):
        c.at[i, "num_orders_last_50days"] = c.at[i, "num_orders_last_50days"] + ".0"

    for i in rows("orders", o, counts["collect_type_variant"]):
        o.at[i, "collect_type"] = gen.rng.choice(["delivery", " Pickup", "DELIVERY "])
    for i in rows("orders", o, counts["collect_type_unknown"]):
        o.at[i, "collect_type"] = "drone"
    for i in rows("orders", o, counts["payment_method_missing"]):
        o.at[i, "payment_method"] = ""
    for i in rows("orders", o, counts["payment_method_variant"]):
        o.at[i, "payment_method"] = gen.rng.choice(["Online Banking", "payment on delivery", "Credit Card"])
    for i in rows("orders", o, counts["num_items_missing"]):
        o.at[i, "num_items_ordered"] = ""
    for i in rows("orders", o, counts["order_date_dash_format"]):
        o.at[i, "order_date"] = o.at[i, "order_date"].replace("/", "-")
    for i in rows("orders", o, counts["order_date_month_name_format"]):
        o.at[i, "order_date"] = pd.Timestamp(o.at[i, "order_date"]).strftime("%Y/%b/%d")

    for i in rows("labels", l, counts["labels_country_variant"]):
        l.iat[i, 0] = " " + l.iat[i, 0].lower()
    return counts


def batch_dirty(gen):
    frames = gen.records(200, "2023-05-19", "2023-05-25")
    counts = plant_repairable(gen, frames, {
        "customers_country_variant": 6, "mobile_mapped": 6, "mobile_unrecognised": 2,
        "first_order_datetime_missing": 3, "count_as_decimal_text": 4,
        "collect_type_variant": 6, "collect_type_unknown": 2, "payment_method_missing": 6,
        "payment_method_variant": 6, "num_items_missing": 1, "order_date_dash_format": 5,
        "order_date_month_name_format": 5, "labels_country_variant": 4})
    return frames, {
        "task": "PBI-47-T01 (#312)",
        "purpose": "New records with known repairable dirty fields (casing, spaces, blanks, "
                   "token variants, decimal text, three date formats). Repair, never reject.",
        "planted": counts,
        "expected_cleaner": {
            "rejected": {f: 0 for f in FILES}, "dropped": {f: 0 for f in FILES},
            "country_code_changed": {"customers": 6, "labels": 4},
            "mobile_verified_mapped": 6, "payment_method_missing_to_unknown": 6,
            "missing_kept": {"first_order_datetime": 3, "num_items_ordered": 1},
            "flags": {"flag_mobile_unrecognised": 2, "flag_collect_unknown": 2,
                      "flag_invalid_order_date": 0,
                      "flag_refund_exceeds_order": refund_exceeds(frames["orders"])}},
        "expected_pipeline": "accept all rows after repair",
    }


def batch_missing_column(gen):
    frames = gen.records(20, "2023-07-01", "2023-07-01")
    frames["orders"] = frames["orders"].drop(columns="payment_method")
    frames["labels"] = frames["labels"].rename(columns={"is_fraud": "fraud_flag"})
    return frames, {
        "task": "PBI-47-T02 (#313)",
        "purpose": "Schema failure: orders has no payment_method column and labels has "
                   "fraud_flag instead of is_fraud.",
        "planted": {"orders_missing_column": "payment_method", "labels_missing_column": "is_fraud"},
        "expected_cleaner": "FatalBatchError naming both problems; nothing cleaned",
        "expected_pipeline": "reject the whole batch before any database write; RDS unchanged",
    }


def batch_invalid_rows(gen):
    frames = gen.records(100, "2023-05-26", "2023-05-28")
    c, o, l = frames["customers"], frames["orders"], frames["labels"]
    used = set()
    blank_customer = gen.pick(c, 1)
    c.loc[blank_customer, "customer_id"] = ""
    blank_order = gen.pick(o, 2)
    o.loc[blank_order, "order_id"] = ""
    bad_number, negative, bad_date = gen.pick(o, 3, blank_order)
    o.at[bad_number, "order_value"] = "abc"
    o.at[negative, "refund_value"] = "-3.5"
    o.at[bad_date, "order_date"] = "2023/13/45"
    label_rows = gen.pick(l, 5)
    for i, value in zip(label_rows[:3], ["", "unknown", "2"]):
        l.at[i, "is_fraud"] = value
    l.at[label_rows[3], "customer_id"] = ""
    conflict = l.iloc[[label_rows[4]]].copy()
    conflict["is_fraud"] = "1" if conflict["is_fraud"].iloc[0] == "0" else "0"
    frames["labels"] = pd.concat([l, conflict], ignore_index=True)

    kept_orders = o.drop(index=blank_order)
    return frames, {
        "task": "PBI-47-T02 (#313)",
        "purpose": "Row-level problems: blank keys, invalid fraud labels, a label with no "
                   "customer_id, a conflicting duplicate label, plus a non-number, a "
                   "negative refund and an impossible date.",
        "planted": {"customers_blank_customer_id": 1, "orders_blank_order_id": 2,
                    "labels_invalid_is_fraud": 3, "labels_blank_customer_id": 1,
                    "labels_conflicting_duplicate_pairs": 1, "orders_non_numeric_order_value": 1,
                    "orders_negative_refund_value": 1, "orders_invalid_order_date": 1},
        "expected_cleaner": {
            "rejected": {"customers": 1, "orders": 2, "labels": 6},
            "dropped": {f: 0 for f in FILES},
            "flags": {"flag_invalid_number": 1, "flag_negative_number": 1,
                      "flag_invalid_order_date": 1,
                      "flag_refund_exceeds_order": refund_exceeds(kept_orders)},
            "note": "labels rejected = 3 invalid is_fraud + 1 blank customer_id + 2 rows of the "
                    "conflicting pair; is_fraud is never filled in"},
        "expected_pipeline": "load the valid rows, write rejected rows with reasons, never invent labels",
    }


def batch_unmatched(gen):
    frames = gen.records(100, "2023-05-29", "2023-05-31")
    c, o, l = frames["customers"], frames["orders"], frames["labels"]
    no_label = gen.pick(l, 5)
    rest = [i for i in range(len(l)) if i not in no_label]
    mismatch = int(gen.rng.choice(rest))
    single = l["customer_id"].map(l["customer_id"].value_counts()).eq(1)
    lost_customer_rows = [i for i in rest if i != mismatch and single[i]][:3]
    lost = set(zip(l.loc[lost_customer_rows, "country_code"], l.loc[lost_customer_rows, "customer_id"]))
    keep = [k not in lost for k in zip(c["country_code"], c["customer_id"])]
    frames["customers"] = c[keep].reset_index(drop=True)
    extra = gen.records(4, "2023-05-29", "2023-05-31")["labels"]
    donors = [i for i in rest if i != mismatch and i not in lost_customer_rows][-4:]
    extra["customer_id"] = l.loc[donors, "customer_id"].to_numpy()
    extra["country_code"] = l.loc[donors, "country_code"].to_numpy()
    other = {"MY": "PH", "PH": "MY", "PK": "BD", "BD": "PK", "TH": "MY"}
    l.at[mismatch, "country_code"] = other[l.at[mismatch, "country_code"]]
    frames["labels"] = pd.concat([l.drop(index=no_label), extra], ignore_index=True)
    return frames, {
        "task": "PBI-47-T02 (#313)",
        "purpose": "Unmatched keys under the PBI-01 composite keys: orders without labels, "
                   "labels without orders, labels whose customer row is absent, and one label "
                   "whose country differs from its order (same order_id, different country).",
        "planted": {"orders_label_removed": 5, "labels_for_missing_orders": 4,
                    "labels_customer_removed": len(lost), "labels_country_mismatch": 1},
        "expected_cleaner": {"rejected": {f: 0 for f in FILES}, "dropped": {f: 0 for f in FILES},
                             "note": "orphans are valid rows; the cleaner keeps them"},
        "expected_joins": join_counts(frames),
        "expected_pipeline": "load all rows, count and report orphans, exclude unlabelled "
                             "orders from labelled training (PBI-02 orphan rule)",
    }


def batch_repeat(gen, valid):
    new = gen.records(20, "2023-06-01", "2023-06-03")
    repeat_orders = valid["orders"].sample(50, random_state=SEED)
    repeat_labels = valid["labels"][valid["labels"]["order_id"].isin(repeat_orders["order_id"])]
    repeat_customers = valid["customers"][valid["customers"].set_index(["country_code", "customer_id"]).index.isin(
        repeat_labels.set_index(["country_code", "customer_id"]).index)]
    copies = new["orders"].iloc[:2]
    frames = {
        "customers": pd.concat([repeat_customers, new["customers"]], ignore_index=True),
        "orders": pd.concat([repeat_orders, new["orders"], copies], ignore_index=True),
        "labels": pd.concat([repeat_labels, new["labels"]], ignore_index=True),
    }
    return frames, {
        "task": "PBI-47-T02 (#313)",
        "purpose": "Resubmits 50 orders (with their labels and customers) exactly as they "
                   "appear in practice_valid, adds 20 new orders, and repeats 2 new order "
                   "rows inside the file.",
        "planted": {"orders_already_in_practice_valid": 50,
                    "customers_already_in_practice_valid": len(repeat_customers),
                    "new_orders": 20, "new_customers": len(new["customers"]),
                    "exact_duplicate_order_rows_in_file": 2},
        "expected_cleaner": {"rejected": {f: 0 for f in FILES},
                             "dropped": {"customers": 0, "orders": 2, "labels": 0},
                             "flags": {"flag_refund_exceeds_order": refund_exceeds(
                                 pd.concat([repeat_orders, new["orders"]]))}},
        "expected_pipeline": "load after practice_valid: skip the 50 orders/labels and "
                             f"{len(repeat_customers)} customers already stored, insert only "
                             "the 20 new orders and their labels and customers; a second run "
                             "of the same batch inserts nothing",
    }


def batch_performance(gen):
    frames = gen.records(20000, "2023-06-04", "2023-06-30")
    scale = 20000 / 949889
    counts = {name: max(1, round(base * scale)) for name, base in {
        "customers_country_variant": 390, "mobile_mapped": 165, "mobile_unrecognised": 0,
        "first_order_datetime_missing": 712, "collect_type_variant": 85,
        "collect_type_unknown": 0, "payment_method_missing": 21501,
        "payment_method_variant": 283, "num_items_missing": 1,
        "order_date_dash_format": 200, "order_date_month_name_format": 509,
        "labels_country_variant": 301}.items()}
    counts["mobile_unrecognised"] = 0
    counts["collect_type_unknown"] = 0
    plant_repairable(gen, frames, counts)
    return frames, {
        "task": "PBI-47-T03 (#314)",
        "purpose": "About 2% of the base size with base-like proportions of each repairable "
                   "issue, for timing the pipeline (PBI-33b, PBI-34, PBI-39; 3-minute limit).",
        "planted": counts,
        "expected_cleaner": {
            "rejected": {f: 0 for f in FILES}, "dropped": {f: 0 for f in FILES},
            "country_code_changed": {"customers": counts["customers_country_variant"],
                                     "labels": counts["labels_country_variant"]},
            "mobile_verified_mapped": counts["mobile_mapped"],
            "payment_method_missing_to_unknown": counts["payment_method_missing"],
            "missing_kept": {"first_order_datetime": counts["first_order_datetime_missing"],
                             "num_items_ordered": counts["num_items_missing"]},
            "flags": {"flag_refund_exceeds_order": refund_exceeds(frames["orders"])}},
        "expected_pipeline": "accept all rows after repair; record the run time",
    }


def check_base(base_dir, batches):
    """Confirm no practice ID already exists in the local base files."""
    base_ids = set()
    for name, column in [("customers", "customer_id"), ("orders", "order_id")]:
        base = pd.read_csv(Path(base_dir) / f"{name}_base.csv", usecols=[column], dtype="string",
                           keep_default_na=False)
        base_ids |= set(base[column].str.strip())
    overlap = set()
    for suffix, frames in batches.items():
        for name, column in [("customers", "customer_id"), ("orders", "order_id")]:
            overlap |= set(frames[name][column].str.strip()) & base_ids
    overlap.discard("")
    return overlap


def main():
    parser = argparse.ArgumentParser(description="Create the PBI-47 practice batches.")
    parser.add_argument("--check-base", metavar="DIR",
                        help="folder with the base CSVs (e.g. data/raw); confirms no ID overlap")
    args = parser.parse_args()

    gen = Generator()
    valid, valid_info = batch_valid(gen)
    builders = {
        "practice_valid": (valid, valid_info),
        "practice_dirty": batch_dirty(gen),
        "practice_missing_column": batch_missing_column(gen),
        "practice_invalid_rows": batch_invalid_rows(gen),
        "practice_unmatched": batch_unmatched(gen),
        "practice_repeat": batch_repeat(gen, valid),
        "practice_perf": batch_performance(gen),
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest = {"seed": SEED, "generator": "tests/fixtures/make_practice_batches.py",
                "source": "synthetic; no base, interview or personal data", "batches": {}}
    for suffix, (frames, info) in builders.items():
        for name in FILES:
            frames[name].to_csv(OUT_DIR / f"{name}_{suffix}.csv", index=False)
        info["rows"] = {name: len(frames[name]) for name in FILES}
        manifest["batches"][suffix] = info
        print(f"{suffix:<26} " + "  ".join(f"{n}={len(frames[n]):>6}" for n in FILES))
    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"\nSaved {len(builders)} batches and manifest.json to {OUT_DIR}")

    if args.check_base:
        overlap = check_base(args.check_base, {s: f for s, (f, _) in builders.items()})
        print(f"Base ID overlap check: {len(overlap)} overlapping IDs"
              + ("" if not overlap else f" -> {sorted(overlap)[:5]} (change SEED and rerun)"))


if __name__ == "__main__":
    main()
