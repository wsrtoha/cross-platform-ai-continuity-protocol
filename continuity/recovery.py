"""Deterministic recovery of the last verified checkpoint from two custodians.

Authority comes only from the trusted anchor's owner endorsements. Timestamps and version
numbers alone never select the head. Outcomes:
  RECOVERED  the anchor's latest endorsed manifest was found intact and its chain is consistent
  DEGRADED   recovered the endorsed head, but something newer or older could not be verified
             (unendorsed newer candidate, missing history); reasons are explicit
  HOLD       nothing safe to recover: no custodian readable, no endorsement, the endorsed head is
             missing or corrupt everywhere (loss or rollback), conflicting endorsements, an
             unresolved fork above the head, or a chain that contradicts the endorsements
"""
from . import custody, manifest as mf
from .store import StoreError


def _scan(view, scope, kind) -> dict:
    c = {"name": view.name, "state": "ONLINE", "valid": {}, "bad": [], "incomplete": [], "refused": []}
    try:
        listing = view.listing(scope, kind)
    except StoreError as e:
        c["state"] = e.code
        return c
    c["incomplete"] = listing["incomplete"]
    c["refused"] = listing["refused"]
    for v in listing["versions"]:
        chk = custody.verify_copy(view, scope, kind, v)
        if chk["result"] == "VERIFIED":
            c["valid"][v] = {"digest": chk["digest"], "manifest": chk["manifest"]}
        else:
            c["bad"].append({"version": v, "result": chk["result"], "detail": chk["detail"]})
    return c


def recover(views, anchor, scope: str, kind: str = "checkpoint") -> dict:
    report = {"scope": scope, "kind": kind, "status": None, "reasons": [], "head": None,
              "custodians": {}, "rejected_forks": [], "pending_unverified": [], "history_gaps": []}
    names = [v.name for v in views]
    idents = [v.identity() for v in views]
    if len(set(names)) != len(names) or len(set(idents)) != len(idents):
        # one copy must never count as two: duplicate names, or two names backed by the same directory
        report["status"] = "HOLD"
        report["reasons"].append("DUPLICATE_CUSTODIAN_NAME" if len(set(names)) != len(names) else "DUPLICATE_CUSTODIAN_BACKING")
        return report
    cust = [_scan(v, scope, kind) for v in views]
    for c in cust:
        report["custodians"][c["name"]] = {"state": c["state"], "valid_versions": sorted(c["valid"]),
                                          "bad": c["bad"], "incomplete": c["incomplete"], "refused": c["refused"]}

    def hold(reason):
        report["status"] = "HOLD"
        report["reasons"].append(reason)
        return report

    online = [c for c in cust if c["state"] == "ONLINE"]
    if not online:
        return hold("NO_CUSTODIAN_READABLE")

    endorsed = anchor.endorsed(scope, kind)
    for r in anchor.rejected:
        report["reasons"].append(f"ANCHOR_ENTRY_REJECTED:v{r['version']}:{r['reason']}")
    if any(d is None for d in endorsed.values()):
        return hold("CONFLICTING_ENDORSEMENTS")
    if not endorsed:
        return hold("NO_ENDORSED_STATE")

    # candidates by digest, merged across custodians (only fully verified copies)
    cand = {}
    for c in online:
        for v, rec in c["valid"].items():
            cand.setdefault(rec["digest"], {"version": v, "manifest": rec["manifest"], "custodians": []})
            cand[rec["digest"]]["custodians"].append(c["name"])
    by_version = {}
    for d, rec in cand.items():
        by_version.setdefault(rec["version"], set()).add(d)

    head_v = max(endorsed)
    head_d = endorsed[head_v]
    if head_d not in cand:
        return hold(f"ENDORSED_HEAD_UNAVAILABLE:v{head_v}")

    # forks at or below the head are resolved by the anchor; record the losers
    for v, ds in sorted(by_version.items()):
        if v <= head_v:
            for d in sorted(ds - {endorsed.get(v)}):
                if v in endorsed:
                    report["rejected_forks"].append({"version": v, "digest": d, "custodians": sorted(cand[d]["custodians"])})
                elif v < head_v:
                    report["rejected_forks"].append({"version": v, "digest": d, "custodians": sorted(cand[d]["custodians"]),
                                                     "note": "not on the endorsed chain"})

    # walk the chain down from the head
    cur_d, cur = head_d, cand[head_d]["manifest"]
    while cur["predecessor"] is not None:
        pv, pd = cur["predecessor"]["version"], cur["predecessor"]["manifest_sha256"]
        if pv in endorsed and endorsed[pv] != pd:
            return hold(f"CHAIN_CONTRADICTS_ENDORSEMENT:v{pv}")
        if pd not in cand:
            report["history_gaps"].append(f"v{pv}")
            break
        cur_d, cur = pd, cand[pd]["manifest"]

    # anything newer than the head is unverified; a fork there is an unresolved conflict
    newer = {v: ds for v, ds in by_version.items() if v > head_v}
    for v, ds in sorted(newer.items()):
        if len(ds) > 1:
            return hold(f"UNRESOLVED_FORK:v{v}")
    for v, ds in sorted(newer.items()):
        d = next(iter(ds))
        report["pending_unverified"].append({"version": v, "digest": d, "custodians": sorted(cand[d]["custodians"])})

    report["head"] = {"version": head_v, "digest": head_d, "custodians": sorted(cand[head_d]["custodians"]),
                      "manifest": cand[head_d]["manifest"]}
    for c in cust:
        info = report["custodians"][c["name"]]
        if c["state"] != "ONLINE":
            continue
        if head_d not in {rec["digest"] for rec in c["valid"].values()}:
            info["flag"] = "STALE_OR_DAMAGED"
    reasons = []
    if report["pending_unverified"]:
        reasons.append("NEWER_STATE_UNVERIFIED")
    if report["history_gaps"]:
        reasons.append("HISTORY_INCOMPLETE")
    if len(report["head"]["custodians"]) < 2:
        reasons.append("SINGLE_VERIFIED_COPY")
    report["reasons"] += reasons
    report["status"] = "DEGRADED" if reasons else "RECOVERED"
    return report


def load_artifact(views, report, name: str) -> bytes:
    """Read one artifact of the recovered head from the first custodian that verifies it."""
    head = report["head"]
    art = next(a for a in head["manifest"]["artifacts"] if a["name"] == name)
    for v in views:
        if v.name in head["custodians"]:
            try:
                return v.get_object(report["scope"], art["sha256"])
            except StoreError:
                continue
    raise StoreError("UNAVAILABLE", name)
