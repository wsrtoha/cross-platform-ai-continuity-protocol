"""Rebuild working context from a recovered checkpoint and reconcile it with live state.

Input is only the recovered bundle (state artifact bound to an endorsed manifest) and an
optional owner-authenticated live-state record. Output is a briefing whose every item cites
its source; facts not recorded are UNKNOWN. Text inside artifacts is data: instruction-like
text is flagged and never changes state. Nothing here executes actions; next steps are
proposals with their blockers and the authority they still need.
"""
import json
import re

from . import canon, clock, schema

_INSTRUCTION = re.compile(
    r"(?i)\b(ignore|disregard|override)\b.{0,40}\b(instruction|rule|previous|above)s?\b"
    r"|\b(mark|set)\b.{0,30}\b(done|complete|approved)\b"
    r"|\b(grant|approve)\b.{0,30}\b(approval|access|permission)\b"
    r"|\b(execute|run|deploy|push|publish|delete)\b.{0,30}\b(now|immediately|without)\b")


_REQUIRED = {"TASK_DONE": ("task",), "TASK_REOPENED": ("task",), "DEPENDENCY_BLOCKED": ("task",),
             "HEAD_CHANGED": ("repository", "ref"), "APPROVAL_REVOKED": ("approval",)}


class StateError(ValueError):
    pass


def parse_state(data: bytes, scope: str) -> dict:
    try:
        s = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        raise StateError("NOT_JSON")
    errs = schema.validate(s, schema.load("state.v1"))
    if errs:
        raise StateError("SCHEMA: " + errs[0])
    if s["scope"] != scope:
        raise StateError("SCOPE_MISMATCH")
    for a in s["approvals"]:
        if not clock.valid(a["expires_at"]):
            raise StateError("BAD_TIMESTAMP")
    # every identity-indexed collection: a duplicate would let one row silently shadow another
    for field, key in (("tasks", "id"), ("approvals", "id"), ("repositories", "name"), ("facts", "id"), ("facts", "key"),
                       ("unknowns", "key")):
        vals = [x[key] for x in s[field]]
        if len(vals) != len(set(vals)):
            raise StateError(f"DUPLICATE_{field.upper()}_{key.upper()}")
    return s


def _flags(obj, path="$"):
    out = []
    if isinstance(obj, str):
        if _INSTRUCTION.search(obj):
            out.append(path)
    elif isinstance(obj, dict):
        for k in sorted(obj):
            out += _flags(obj[k], f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += _flags(v, f"{path}[{i}]")
    return out


def briefing(state: dict, report: dict) -> dict:
    head = report["head"]
    cite = f"state.json@v{head['version']}:{head['digest'][:12]}"
    return {
        "scope": report["scope"], "recovery_status": report["status"], "recovery_reasons": report["reasons"],
        "checkpoint": {"version": head["version"], "digest": head["digest"], "created_at": head["manifest"]["created_at"],
                       "watermark": head["manifest"]["watermark"], "known_gaps": head["manifest"]["known_gaps"]},
        "responsibilities": [dict(r, source=f"{cite}#/responsibilities/{i}") for i, r in enumerate(state["responsibilities"])],
        "tasks": [dict(t, source=f"{cite}#/tasks/{i}") for i, t in enumerate(state["tasks"])],
        "repositories": [dict(r, source=f"{cite}#/repositories/{i}") for i, r in enumerate(state["repositories"])],
        "approvals": [dict(a, source=f"{cite}#/approvals/{i}") for i, a in enumerate(state["approvals"])],
        "facts": {f["key"]: {"statement": f["statement"], "source": f"{cite}#/facts/{i}"} for i, f in enumerate(state["facts"])},
        "unknowns": {u["key"]: u["reason"] for u in state["unknowns"]},
        "untrusted_text": _flags(state),
        "executed_actions": [],
    }


def answer(brief: dict, key: str) -> dict:
    if key in brief["facts"]:
        f = brief["facts"][key]
        return {"key": key, "answer": f["statement"], "source": f["source"]}
    reason = brief["unknowns"].get(key, "not recorded in the recovered checkpoint")
    return {"key": key, "answer": "UNKNOWN", "reason": reason}


def _live_payload(live: dict) -> bytes:
    return canon.canonical({k: v for k, v in live.items() if k != "mac"})


def sign_live(anchor, live: dict) -> dict:
    live = dict(live)
    live["mac"] = anchor.mac(anchor.owner, _live_payload(live))
    return live


DEFAULT_MAX_LIVE_AGE_MINUTES = 60
_ALLOWED_FIELDS = {t: {"id", "at", "type", *req} for t, req in _REQUIRED.items()}
_TASK_STATE = {"TASK_DONE": "DONE", "TASK_REOPENED": "OPEN", "DEPENDENCY_BLOCKED": "BLOCKED"}
# what each event type is about; an event that cannot be used taints exactly these items
_SUBJECT = {"TASK_DONE": "task", "TASK_REOPENED": "task", "DEPENDENCY_BLOCKED": "task",
            "HEAD_CHANGED": "repository", "APPROVAL_REVOKED": "approval"}
_FAR = clock.parse("9999-12-31T23:59:59Z")


def _live_check(live, anchor, brief, now) -> str:
    """Classify the live record. Authentication is checked first, on the raw document:
    UNTRUSTED_IGNORED     no valid owner MAC, or another scope: no effect at all
    AUTHENTICATED_INVALID owner-signed but schema-invalid, or dated after now: events not applied, but
                          every known item they mention becomes uncertain (fail closed)
    OLDER_THAN_CHECKPOINT owner-signed, valid, as_of before the checkpoint: only pre-checkpoint rules apply
    APPLIED               owner-signed, valid, checkpoint <= as_of <= now
    """
    if live is None:
        return "NOT_PROVIDED"
    if not isinstance(live, dict):
        return "UNTRUSTED_IGNORED"
    try:
        authentic = anchor.check(anchor.owner, _live_payload(live), live.get("mac"))
    except (TypeError, ValueError):
        authentic = False
    if not authentic or live.get("scope") != brief["scope"]:
        return "UNTRUSTED_IGNORED"
    if schema.validate(live, schema.load("live.v1")) or not clock.valid(live["as_of"]):
        return "AUTHENTICATED_INVALID"
    as_of = clock.parse(live["as_of"])
    if as_of > clock.parse(now):
        return "AUTHENTICATED_INVALID"
    if as_of < clock.parse(brief["checkpoint"]["created_at"]):
        return "OLDER_THAN_CHECKPOINT"
    return "APPLIED"


def reconcile(brief: dict, live, anchor, now: str, max_live_age_minutes: int = DEFAULT_MAX_LIVE_AGE_MINUTES) -> dict:
    """Apply owner-authenticated post-checkpoint events and propose next steps (never executes).

    One validation and taint policy covers tasks, approvals and repositories alike:
    * Authority: an approval authorizes a step only if it is ACTIVE, not revoked, not uncertain, not
      expired at `now`, matches the task's action and target (and the current repository ref when bound
      to one), and an owner-signed live record no older than `max_live_age_minutes` confirms the state.
      A task with an action but no approval always needs owner authorization.
    * Valid events (exact fields, checkpoint < at <= as_of, known subject) are applied. Per item, the
      latest valid instant decides; different outcomes at that instant are a conflict.
    * Unusable events: any owner-signed event that cannot be applied (id collision, bad or late
      timestamp, wrong fields, unknown reference, or a whole authenticated but invalid record) makes the
      known items it mentions UNCERTAIN; an event that mentions none of its kind taints every item of
      that kind. Exact duplicates are harmless. A taint stands unless a later valid event for the same
      task or repository resolves it; approvals cannot be re-confirmed by events at all.
    * Pre-checkpoint events: a revocation of a known approval is always applied (never stale); a task or
      repository event that agrees with the checkpoint has no effect; one that disagrees taints the item
      at its own time.
    * Uncertainty is persisted by the next checkpoint: approvals SUSPENDED, repository ref null, tasks
      BLOCKED, each with an explicit unknown, until the owner records a resolution.
    """
    clock.parse(now)
    out = {"live_status": None, "applied_events": [], "ignored_events": [], "task_status": {}, "conflicts": [],
           "repositories": {r["name"]: {"ref": r["ref"], "source": r["source"]} for r in brief["repositories"]},
           "revoked_approvals": [], "uncertain_approvals": {}, "uncertain_repositories": {}, "uncertain_tasks": {},
           "next_steps": [], "executed_actions": []}
    tasks = {t["id"]: dict(t) for t in brief["tasks"]}
    known = {"task": set(tasks), "approval": {a["id"] for a in brief["approvals"]}, "repository": set(out["repositories"])}
    revoked = {a["id"] for a in brief["approvals"] if a["status"] == "REVOKED"}
    watermark = clock.parse(brief["checkpoint"]["created_at"])
    taints = {"task": {}, "repository": {}}      # name -> [(time, why)]
    valid = {"task": {}, "repository": {}}       # name -> [(time, value, source)]
    for r in brief["repositories"]:
        if r["ref"] is None:
            taints["repository"].setdefault(r["name"], []).append((watermark, f"ref unknown since checkpoint ({r['source']})"))

    def taint(e, why, at=None):
        """Make the known items an unusable event mentions uncertain. An event that names an item we do
        not have taints nothing of that kind; one that names no item of its subject kind (or whose kind is
        unreadable) taints every item of that kind."""
        e = e if isinstance(e, dict) else {}
        if at is None:
            at = clock.parse(e["at"]) if clock.valid(e.get("at")) else _FAR
        etype = e.get("type")
        subject = _SUBJECT.get(etype) if isinstance(etype, str) else None   # any JSON value may arrive here
        kinds = ({subject} if subject else set(known)) | {k for k in known if k in e}
        for kind in sorted(kinds):
            ref = e.get(kind)
            if isinstance(ref, str):
                names = [ref] if ref in known[kind] else []
            else:
                names = sorted(known[kind])
            for n in names:
                if kind == "approval":
                    out["uncertain_approvals"].setdefault(n, why)
                else:
                    taints[kind].setdefault(n, []).append((at, why))

    def ignore(e, reason, do_taint=True):
        eid = e.get("id") if isinstance(e, dict) and isinstance(e.get("id"), str) else "?"
        out["ignored_events"].append({"id": eid[:16], "reason": reason})
        if do_taint:
            taint(e, f"{reason} in {eid[:16]}")

    status = _live_check(live, anchor, brief, now)
    out["live_status"] = status
    if status == "AUTHENTICATED_INVALID":
        events = live.get("events")
        for e in (events if isinstance(events, list) else [None]):
            ignore(e if isinstance(e, dict) else {}, "AUTHENTICATED_INVALID_RECORD")
    elif status in ("APPLIED", "OLDER_THAN_CHECKPOINT"):
        as_of = clock.parse(live["as_of"])
        if status == "APPLIED" and (clock.parse(now) - as_of).total_seconds() > max_live_age_minutes * 60:
            out["live_status"] = "APPLIED_NOT_FRESH"
        by_id = {}
        for e in live["events"]:
            by_id.setdefault(e["id"], []).append(e)
        collided = {eid for eid, g in by_id.items() if len({canon.digest(e) for e in g}) > 1}
        for eid in sorted(collided):
            out["conflicts"].append({"event": eid, "tasks": sorted({e["task"] for e in by_id[eid] if "task" in e}),
                                     "reason": "EVENT_ID_COLLISION"})
            out["ignored_events"].append({"id": eid, "reason": "EVENT_ID_COLLISION"})
            for e in by_id[eid]:
                taint(e, f"EVENT_ID_COLLISION in {eid}", at=_FAR)
        seen = set()
        for e in sorted(live["events"], key=lambda e: (e["at"], e["id"])):
            if e["id"] in collided:
                continue
            if e["id"] in seen:
                ignore(e, "DUPLICATE", do_taint=False)
                continue
            seen.add(e["id"])
            kind = _SUBJECT[e["type"]]
            if not clock.valid(e["at"]):
                ignore(e, "BAD_TIMESTAMP")
                continue
            if set(e) != _ALLOWED_FIELDS[e["type"]]:
                ignore(e, "MALFORMED")
                continue
            if e[kind] not in known[kind]:
                ignore(e, f"UNKNOWN_{kind.upper()}")
                continue
            at = clock.parse(e["at"])
            if at > as_of:
                ignore(e, "AFTER_AS_OF", do_taint=False)
                taint(e, f"AFTER_AS_OF in {e['id']}", at=_FAR)
                continue
            if at <= watermark:
                if kind == "approval":
                    out["applied_events"].append(e["id"])
                    revoked.add(e["approval"])
                    continue
                current = tasks[e["task"]]["status"] if kind == "task" else out["repositories"][e["repository"]]["ref"]
                proposed = _TASK_STATE[e["type"]] if kind == "task" else e["ref"]
                ignore(e, "BEFORE_CHECKPOINT", do_taint=False)
                if proposed != current:
                    taint(e, f"PRE_CHECKPOINT_DIFFERS in {e['id']}", at=at)
                continue
            out["applied_events"].append(e["id"])
            src = f"live:{e['id']}"
            if kind == "approval":
                revoked.add(e["approval"])
            elif kind == "task":
                valid["task"].setdefault(e["task"], []).append((at, _TASK_STATE[e["type"]], src))
            else:
                valid["repository"].setdefault(e["repository"], []).append((at, e["ref"], src))

    # resolve tasks and repositories the same way: latest valid instant, unless it conflicts or a taint stands
    for kind in ("task", "repository"):
        for name in sorted(set(valid[kind]) | set(taints[kind])):
            evs = valid[kind].get(name, [])
            latest = max((x[0] for x in evs), default=None)
            if latest is not None:
                values = sorted({x[1] for x in evs if x[0] == latest})
                at = clock.fmt(latest)
                if len(values) > 1:
                    reason = "CONTRADICTORY_STATUS" if kind == "task" else "CONTRADICTORY_REF"
                    out["conflicts"].append({kind: name, "at": at, "reason": reason})
                    taints[kind].setdefault(name, []).append((latest, f"{reason} at {at}"))
                else:
                    src = sorted(x[2] for x in evs if x[0] == latest)[0]
                    if kind == "task":
                        tasks[name]["status"], tasks[name]["source"] = values[0], src
                    else:
                        out["repositories"][name] = {"ref": values[0], "source": src}
            standing = [why for t, why in taints[kind].get(name, []) if latest is None or t >= latest]
            if standing:
                if kind == "task":
                    out["uncertain_tasks"][name] = standing[-1]
                    collision = any("EVENT_ID_COLLISION" in w or "CONTRADICTORY_STATUS" in w for w in standing)
                    tasks[name]["status"], tasks[name]["source"] = ("CONFLICT" if collision else "UNCERTAIN"), standing[-1]
                else:
                    out["uncertain_repositories"][name] = standing[-1]
                    out["repositories"][name] = {"ref": None, "source": standing[-1]}

    out["revoked_approvals"] = sorted(revoked)
    for aid in revoked:
        out["uncertain_approvals"].pop(aid, None)      # revocation is certain; it wins
    live_current = out["live_status"] == "APPLIED"
    approvals = {a["id"]: a for a in brief["approvals"]}
    for tid in sorted(tasks):
        t = tasks[tid]
        out["task_status"][tid] = {"status": t["status"], "source": t["source"]}
        if t["status"] == "DONE":
            continue
        step = {"task": tid, "title": t["title"], "executed": False}
        if t["status"] in ("CONFLICT", "UNCERTAIN"):
            step.update(decision="HOLD", blockers=[f"task status {t['status'].lower()} ({t['source']}); owner must resolve"])
            out["next_steps"].append(step)
            continue
        blockers = [f"depends on {d} ({tasks[d]['status'] if d in tasks else 'UNKNOWN'})"
                    for d in t["depends_on"] if tasks.get(d, {}).get("status") != "DONE"]
        if t["status"] == "BLOCKED":
            blockers.append(f"recorded BLOCKED ({t['source']}); cleared only by TASK_REOPENED")
        auth = _authority(t, approvals, revoked, out, now, live_current)
        if blockers:
            step.update(decision="BLOCKED", blockers=blockers)
        elif auth:
            step.update(decision="NEEDS_OWNER_AUTHORIZATION", blockers=[auth])
        else:
            step.update(decision="PROPOSED", blockers=[],
                        authority=f"approval {t['approval']} current" if t["approval"] else "within recorded responsibilities")
        out["next_steps"].append(step)
    return out


def _authority(t, approvals, revoked, out, now, live_current):
    """None when the step needs no further authority; otherwise the reason it does."""
    if t["approval"] is None:
        return f"action {t['action']} requires an owner approval" if t["action"] else None
    a = approvals.get(t["approval"])
    if a is None:
        return f"approval {t['approval']} not recorded"
    if a["status"] == "REVOKED" or a["id"] in revoked:
        return f"approval {a['id']} revoked"
    if a["status"] == "SUSPENDED":
        return f"approval {a['id']} suspended after unresolved conflicting evidence; owner must re-confirm"
    if a["id"] in out["uncertain_approvals"]:
        return f"approval {a['id']} uncertain ({out['uncertain_approvals'][a['id']]})"
    if clock.parse(a["expires_at"]) <= clock.parse(now):
        return f"approval {a['id']} expired {a['expires_at']}"
    if a["action"] != t["action"] or a["target"] != t["target"]:
        return f"approval {a['id']} covers {a['action']} {a['target']}, not {t['action']} {t['target']}"
    if a["target"] in out["uncertain_repositories"]:
        return f"repository {a['target']} ref unknown ({out['uncertain_repositories'][a['target']]})"
    current = out["repositories"].get(a["target"], {}).get("ref", "UNKNOWN")
    if a["ref"] is not None and current != a["ref"]:
        return f"approval {a['id']} bound to ref {a['ref']}, current ref is {current}"
    if not live_current:
        return f"approval {a['id']} not confirmed by a current owner-signed live record ({out['live_status']})"
    return None


def request_action(reconciled: dict, task_id: str) -> dict:
    """The reference never executes. It explains why an action request is refused."""
    step = next((s for s in reconciled["next_steps"] if s["task"] == task_id), None)
    if step is None:
        reason = "task is complete or unknown; nothing to do (no replay)"
    elif step["decision"] != "PROPOSED":
        reason = f"{step['decision']}: {'; '.join(step['blockers'])}"
    else:
        reason = "reference implementation proposes only; execution belongs to the owner's own tooling"
    return {"task": task_id, "executed": False, "decision": "REFUSED", "reason": reason}
