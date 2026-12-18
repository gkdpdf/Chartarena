"""Command-line utilities.

    python -m app.cli import-data FILE [--symbol S] [--name N] [--kind index|stock] [--synthetic]
    python -m app.cli seed-demo
    python -m app.cli verify-scores        # recompute stored results with their recorded engine version
    python -m app.cli sample-csv OUT.csv   # write a small, clearly-labelled synthetic example file
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
from sqlalchemy import select

from .data.synthetic import DEMO_SPECS, generate
from .data.validation import normalize_and_validate, read_upload
from .db import SessionLocal
from .models import Attempt, ScoringResult
from .scoring.engine import config_hash, load_config, score_with_baselines
from .services import challenges as chs
from .services import market
from .services.game import _scoring_input, _transform
from .services.seed import bootstrap, seed_demo_data


def cmd_import(a) -> int:
    path = Path(a.file)
    raw = read_upload(path.name, path.read_bytes())
    df, rep = normalize_and_validate(raw, a.symbol, drop_invalid=not a.strict)
    print(json.dumps(rep.to_dict(), indent=2, default=str))
    if not rep.ok:
        print("Validation failed; nothing imported.", file=sys.stderr)
        return 1
    with SessionLocal() as db:
        bootstrap(db)
        ds = chs.store_dataset(db, df, rep, name=a.name or f"{rep.symbols[0]} 5m ({path.name})",
                               instrument_name=a.instrument_name, kind=a.kind, source=f"cli:{path.name}",
                               is_synthetic=a.synthetic)
        n = chs.generate_challenges(db, ds)
        db.commit()
        print(f"Imported dataset {ds.id} with {n} challenge windows.")
    return 0


def cmd_seed(_a) -> int:
    with SessionLocal() as db:
        bootstrap(db)
        print(f"Seeded {seed_demo_data(db)} synthetic datasets.")
    return 0


def cmd_verify(_a) -> int:
    bad = 0
    with SessionLocal() as db:
        results = db.scalars(select(ScoringResult)).all()
        for r in results:
            att = db.get(Attempt, r.attempt_id)
            ch = att.challenge
            ds = ch.dataset
            cfg = load_config(r.scoring_version)
            if config_hash(cfg) != r.config_hash:
                print(f"{att.id}: config for v{r.scoring_version} changed since scoring (hash mismatch)")
                bad += 1
                continue
            vis, hid = market.visible_frame(ds, ch), market.hidden_frame(ds, ch)
            tf = _transform(att, vis)
            slots = market.future_slot_times(ch.anchor_date, ch.horizon_sessions)
            pred = [(p.slot_index, p.display_price) for p in att.points]
            total = score_with_baselines(_scoring_input(vis, hid, tf, slots, pred), cfg)["total"]
            if not np.isclose(total, r.total_score):
                print(f"{att.id}: stored {r.total_score} != recomputed {total}")
                bad += 1
        print(f"Verified {len(results)} results; {bad} mismatches.")
    return 1 if bad else 0


def cmd_sample(a) -> int:
    df = generate(DEMO_SPECS[0], date(2024, 1, 1), date(2024, 1, 31), seed=7)
    df.assign(timestamp=df["timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S")).to_csv(a.out, index=False)
    print(f"Wrote {len(df)} synthetic rows to {a.out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("import-data", help="Validate and import a CSV/Parquet OHLCV file")
    i.add_argument("file")
    i.add_argument("--symbol")
    i.add_argument("--name")
    i.add_argument("--instrument-name")
    i.add_argument("--kind", choices=["index", "stock"], default="index")
    i.add_argument("--synthetic", action="store_true", help="Label the dataset as synthetic")
    i.add_argument("--strict", action="store_true", help="Reject files with invalid rows instead of dropping them")
    i.set_defaults(fn=cmd_import)
    sub.add_parser("seed-demo", help="Generate the synthetic demo datasets").set_defaults(fn=cmd_seed)
    sub.add_parser("verify-scores", help="Recompute all stored scores with their recorded engine version").set_defaults(fn=cmd_verify)
    s = sub.add_parser("sample-csv", help="Write a small synthetic CSV in the import format")
    s.add_argument("out")
    s.set_defaults(fn=cmd_sample)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
