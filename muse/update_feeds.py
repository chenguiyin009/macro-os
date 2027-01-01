"""
CLI helper for scheduled tasks to atomically update external_feeds.json
(farside_btc_flows / fed_hawk_dove) without editing Python source files.

Usage examples:
  python3 update_feeds.py --farside-row '{"date":"2026-12-16","ibit":-50.2,"fbtc":12.1,"total":-38.1,"status":"FINAL"}'
  python3 update_feeds.py --hawk-dove '{"as_of_date":"2026-12-16","index":3.12,"flow_recent_remarks":2.65,"dispersion_std":1.58,"official_risk_balance":2.72}'
"""
import argparse
import json
import os
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FEEDS_PATH = os.path.join(BASE_DIR, "external_feeds.json")
WATCH_EVENTS_PATH = os.path.join(BASE_DIR, "watch_events.json")


def main():
    parser = argparse.ArgumentParser(description="Update Muse external_feeds.json")
    parser.add_argument("--farside-row", type=str, help="JSON object for a Farside daily flow row (upserts by date)")
    parser.add_argument("--hawk-dove", type=str, help="JSON object with partial/full updates for fed_hawk_dove")
    parser.add_argument("--zq-sr1", type=str, help="JSON object with partial/full updates for zq_sr1_basis_bp")
    parser.add_argument("--scoos", type=str, help="JSON object with partial/full updates for fed_scoos")
    parser.add_argument("--watch-event", type=str, help="JSON object for an upcoming watch event (upserts by date+title into watch_events.json)")
    args = parser.parse_args()

    with open(FEEDS_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    changed = False

    if args.farside_row:
        row = json.loads(args.farside_row)
        assert "date" in row and "total" in row, "farside row requires date and total"
        rows = data.setdefault("farside_btc_flows", {}).setdefault("rows", [])
        by_date = {r["date"]: r for r in rows}
        by_date[row["date"]] = row
        data["farside_btc_flows"]["rows"] = [by_date[d] for d in sorted(by_date.keys())]
        data["farside_btc_flows"]["updated_at_utc"] = now_utc
        changed = True

    if args.hawk_dove:
        patch = json.loads(args.hawk_dove)
        hd = data.setdefault("fed_hawk_dove", {})
        for k, v in patch.items():
            if isinstance(v, dict) and isinstance(hd.get(k), dict):
                hd[k].update(v)
            else:
                hd[k] = v
        hd["updated_at_utc"] = now_utc
        changed = True


    if args.zq_sr1:
        patch = json.loads(args.zq_sr1)
        zq = data.setdefault("zq_sr1_basis_bp", {})
        for k, v in patch.items():
            if isinstance(v, dict) and isinstance(zq.get(k), dict):
                zq[k].update(v)
            else:
                zq[k] = v
        zq["updated_at_utc"] = now_utc
        changed = True


    if args.scoos:
        patch = json.loads(args.scoos)
        sc = data.setdefault("fed_scoos", {})
        for k, v in patch.items():
            if isinstance(v, dict) and isinstance(sc.get(k), dict):
                sc[k].update(v)
            else:
                sc[k] = v
        sc["updated_at_utc"] = now_utc
        changed = True

    if args.watch_event:
        ev = json.loads(args.watch_event)
        assert "date" in ev and ("title" in ev or "label" in ev), "watch-event requires date and title/label"
        existing = []
        if os.path.exists(WATCH_EVENTS_PATH):
            with open(WATCH_EVENTS_PATH, "r", encoding="utf-8") as wf:
                existing = json.load(wf)
        by_key = {(e.get("date", ""), e.get("title", "") or e.get("label", "")): e for e in existing}
        k = (ev.get("date", ""), ev.get("title", "") or ev.get("label", ""))
        by_key[k] = ev
        sorted_evs = sorted(by_key.values(), key=lambda x: (x.get("date", ""), x.get("title", "")))
        with open(WATCH_EVENTS_PATH, "w", encoding="utf-8") as wf:
            json.dump(sorted_evs, wf, ensure_ascii=False, indent=2)
        print("UPDATED:", WATCH_EVENTS_PATH, "count=", len(sorted_evs))

    if changed:
        data["updated_at_utc"] = now_utc
        with open(FEEDS_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print("UPDATED:", FEEDS_PATH, "at", now_utc)
    else:
        print("NO_CHANGES")


if __name__ == "__main__":
    main()
