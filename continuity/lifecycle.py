"""Lifecycle helpers: turn a recovered and reconciled context into the next checkpoint."""
import json

from . import manifest as mf


def next_state(state: dict, reconciled: dict) -> dict:
    """New state from a reconciliation. Nothing authorizing is ever re-created:
    revoked approvals are kept as REVOKED tombstones; conflicted tasks are persisted as BLOCKED with an
    explicit unknown, so the next session cannot pick them up as plain OPEN work.
    """
    s = json.loads(json.dumps(state))
    conflicted = {c["task"] for c in reconciled["conflicts"] if "task" in c}
    conflicted |= {t for c in reconciled["conflicts"] for t in c.get("tasks", [])}
    conflicted |= set(reconciled.get("uncertain_tasks", {}))
    for t in s["tasks"]:
        st = reconciled["task_status"].get(t["id"], {}).get("status")
        if t["id"] in conflicted or st in ("CONFLICT", "UNCERTAIN"):
            t["status"] = "BLOCKED"
        elif st in ("OPEN", "BLOCKED", "DONE"):
            t["status"] = st
    revoked = set(reconciled.get("revoked_approvals", []))
    uncertain = reconciled.get("uncertain_approvals", {})
    for a in s["approvals"]:
        if a["id"] in revoked:
            a["status"] = "REVOKED"
        elif a["id"] in uncertain and a["status"] == "ACTIVE":
            a["status"] = "SUSPENDED"          # never re-activated by a later session on its own
    for r in s["repositories"]:
        if r["name"] in reconciled["repositories"]:
            r["ref"] = reconciled["repositories"][r["name"]]["ref"]   # None when the ref is unknown
    known = {u["key"] for u in s["unknowns"]}
    for aid, why in sorted(uncertain.items()):
        key = f"approval_{aid.lower().replace('-', '_')}"
        if aid not in revoked and key not in known:
            s["unknowns"].append({"key": key, "reason": f"approval suspended: {why}"[:200]})
    for name, why in sorted(reconciled.get("uncertain_repositories", {}).items()):
        key = f"ref_{name.replace('-', '_')}"[:41]
        if key not in known:
            s["unknowns"].append({"key": key, "reason": f"repository ref unknown: {why}"[:200]})
    for tid in sorted(conflicted):
        key = f"status_{tid.lower().replace('-', '_')}"
        if key not in known:
            why = reconciled.get("uncertain_tasks", {}).get(tid, "contradictory live status")
            s["unknowns"].append({"key": key, "reason": f"task status uncertain: {why}; owner must resolve"[:200]})
    return s


def state_bytes(state: dict) -> bytes:
    return json.dumps(state, sort_keys=True, indent=1).encode("utf-8")


def recheckpoint(stores, report: dict, state: dict, reconciled: dict, *, agent: str, created_at: str,
                 live_position: str, extra_gaps=()) -> dict:
    head = report["head"]
    new_state = next_state(state, reconciled)
    gaps = list(head["manifest"]["known_gaps"]) + [f"recovery: {r}" for r in report["reasons"]] + list(extra_gaps)
    gaps += [f"conflict: {c['task']} at {c['at']}" if "task" in c
             else f"conflict: repository {c['repository']} ref at {c['at']}" if "repository" in c
             else f"conflict: event {c['event']} id collision" for c in reconciled["conflicts"]]
    gaps += [f"approval {a} suspended" for a in sorted(reconciled.get("uncertain_approvals", {}))]
    gaps += [f"repository {r} ref unknown" for r in sorted(reconciled.get("uncertain_repositories", {}))]
    gaps += [f"task {t} status uncertain" for t in sorted(reconciled.get("uncertain_tasks", {}))]
    return mf.publish(stores, scope=report["scope"], kind=report["kind"], agent=agent, version=head["version"] + 1,
                      created_at=created_at, predecessor_sha256=head["digest"],
                      artifacts={"state.json": state_bytes(new_state)},
                      watermark={"source": "live", "position": live_position},
                      task_ids=[t["id"] for t in new_state["tasks"] if t["status"] != "DONE"],
                      provenance=[f"recovered from v{head['version']} {head['digest'][:12]}"],
                      known_gaps=sorted(set(gaps))[:32])
