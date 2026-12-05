"""Command-line entry: recover a scope in a fresh process from custodian stores and an anchor file.

    python3 -m continuity.cli recover --store NAME=PATH [--store NAME=PATH] --anchor PATH \
        --scope SCOPE [--live PATH] --now UTC [--ask KEY ...]

Prints one JSON document: recovery report summary, briefing, reconciliation and answers.
It reads only what is passed on the command line; it has no access to the publishing
process's memory. Exit code 0 for RECOVERED or DEGRADED, 3 for HOLD, 2 for usage errors.
"""
import argparse
import json
import sys

from . import reconstruct, recovery
from .anchor import AnchorError, TrustAnchor
from .safeio import ReadRefused, read_regular
from .store import Store, StoreError

MAX_LIVE_BYTES = 256 * 1024


def _summary(report):
    head = report["head"]
    return {k: v for k, v in report.items() if k != "head"} | {
        "head": None if head is None else {k: head[k] for k in ("version", "digest", "custodians")}}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="continuity")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("recover")
    r.add_argument("--store", action="append", required=True)
    r.add_argument("--anchor", required=True)
    r.add_argument("--scope", required=True)
    r.add_argument("--kind", default="checkpoint")
    r.add_argument("--live")
    r.add_argument("--now", required=True)
    r.add_argument("--ask", action="append", default=[])
    a = p.parse_args(argv)
    try:
        anchor = TrustAnchor.load(a.anchor)
    except AnchorError as e:
        print(json.dumps({"status": "HOLD", "reasons": [e.code]}))
        return 3
    views = []
    for spec in a.store:
        name, _, path = spec.partition("=")
        if not name or not path:
            p.error(f"bad --store {spec!r}")
        try:
            views.append(Store(path, name, create=False).view([a.scope]))
        except StoreError as e:
            print(json.dumps({"status": "HOLD", "reasons": [f"STORE_ROOT_REFUSED:{name}:{e.code}"]}))
            return 3
    report = recovery.recover(views, anchor, a.scope, a.kind)
    out = {"recovery": _summary(report)}
    if report["status"] == "HOLD":
        print(json.dumps(out, sort_keys=True))
        return 3
    try:
        state = reconstruct.parse_state(recovery.load_artifact(views, report, "state.json"), a.scope)
    except (StoreError, reconstruct.StateError, StopIteration) as e:
        out["recovery"]["status"] = "HOLD"
        out["recovery"]["reasons"].append(f"STATE_UNUSABLE:{e}")
        print(json.dumps(out, sort_keys=True))
        return 3
    brief = reconstruct.briefing(state, report)
    live = None
    if a.live:
        try:
            live = json.loads(read_regular(a.live, MAX_LIVE_BYTES))
        except (ReadRefused, ValueError):
            live = {"unreadable": True}
    out["briefing"] = brief
    out["reconciliation"] = reconstruct.reconcile(brief, live, anchor, a.now)
    out["answers"] = [reconstruct.answer(brief, k) for k in a.ask]
    print(json.dumps(out, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
