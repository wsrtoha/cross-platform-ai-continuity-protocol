"""Unit tests for the continuity reference (python3 -m unittest discover -s tests -v)."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from continuity import canon, cli, clock, custody, lifecycle, manifest as mf, reconstruct, recovery, schema  # noqa: E402
from continuity import synthetic as S  # noqa: E402
from continuity.anchor import AnchorError, TrustAnchor  # noqa: E402
from continuity.store import SimulatedCrash, Store, StoreError  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.w = S.World(self.dir)

    def tearDown(self):
        self._tmp.cleanup()

    def two(self):
        self.w.publish(1, S.base_state())
        s2 = S.base_state()
        s2["tasks"][1]["status"] = "DONE"
        self.w.publish(2, s2)
        return s2

    def code(self, fn, *a, **k):
        try:
            fn(*a, **k)
        except (StoreError, AnchorError) as e:
            return e.code
        return "OK"


class ClockTests(unittest.TestCase):
    def test_strict_format_and_calendar(self):
        self.assertTrue(clock.valid("2030-01-01T00:00:00Z"))
        for bad in ("2030-02-30T00:00:00Z", "2030-01-01 00:00:00Z", "2030-01-01T00:00:00+00:00", "2030-13-01T00:00:00Z", 5, None):
            self.assertFalse(clock.valid(bad), bad)

    def test_fixed_clock_advances(self):
        c = clock.FixedClock("2030-01-31T23:50:00Z")
        self.assertEqual(c.advance(minutes=20), "2030-02-01T00:10:00Z")


class CanonSchemaTests(unittest.TestCase):
    def test_canonical_is_order_independent(self):
        self.assertEqual(canon.canonical({"b": 1, "a": [2, "é"]}), canon.canonical({"a": [2, "é"], "b": 1}))

    def test_unsupported_keyword_raises(self):
        with self.assertRaises(ValueError):
            schema.validate({}, {"type": "object", "oneOf": []})

    def test_integer_rejects_bool_and_minimum(self):
        s = {"type": "integer", "minimum": 1}
        self.assertTrue(schema.validate(True, s))
        self.assertTrue(schema.validate(0, s))
        self.assertFalse(schema.validate(1, s))

    def test_contracts_load(self):
        for n in ("manifest.v1", "state.v1", "ack.v1", "anchor.v1", "live.v1"):
            self.assertEqual(schema.load(n)["$id"], f"continuity.{n}")

    def test_examples_validate(self):
        for n in ("manifest.v1", "state.v1", "ack.v1", "live.v1"):
            doc = json.loads((ROOT / "contracts" / "examples" / f"{n}.example.json").read_text())
            self.assertEqual(schema.validate(doc, schema.load(n)), [], n)


class StoreTests(Base):
    def test_create_duplicate_collision(self):
        s = self.w.stores["primary"]
        self.assertEqual(s.put_manifest(S.SCOPE, "checkpoint", 1, b"{}"), "CREATED")
        self.assertEqual(s.put_manifest(S.SCOPE, "checkpoint", 1, b"{}"), "DUPLICATE")
        self.assertEqual(self.code(s.put_manifest, S.SCOPE, "checkpoint", 1, b"{1}"), "COLLISION")
        self.assertEqual(s.get_manifest(S.SCOPE, "checkpoint", 1), b"{}")

    def test_partial_write_left_incomplete(self):
        s = self.w.stores["primary"]
        s.crash_after_partial = True
        with self.assertRaises(SimulatedCrash):
            s.put_manifest(S.SCOPE, "checkpoint", 1, b"{}")
        s.crash_after_partial = False
        self.assertEqual(s.listing(S.SCOPE, "checkpoint")["incomplete"], ["v000001.json"])
        self.assertEqual(self.code(s.get_manifest, S.SCOPE, "checkpoint", 1), "NOT_FOUND")
        self.assertEqual(self.code(s.put_manifest, S.SCOPE, "checkpoint", 1, b"{}"), "BUSY_OR_INCOMPLETE")
        self.assertTrue(s.discard_incomplete(S.SCOPE, "checkpoint", 1))
        self.assertEqual(s.put_manifest(S.SCOPE, "checkpoint", 1, b"{}"), "CREATED")

    def test_names_traversal_and_kind(self):
        s = self.w.stores["primary"]
        for parts in (("..",), (S.SCOPE, "a/b"), (S.SCOPE, "A"), (S.SCOPE, ""), (S.SCOPE, ".hidden")):
            self.assertEqual(self.code(s.read, *parts), "BAD_NAME", parts)
        self.assertEqual(self.code(s.put_manifest, S.SCOPE, "objects", 1, b"{}"), "BAD_NAME")

    def test_symlink_refused_in_path(self):
        s = self.w.stores["primary"]
        s.put_object(S.SCOPE, b"x")
        outside = self.dir / "elsewhere"
        outside.mkdir()
        (s.root / "other").symlink_to(outside)
        self.assertEqual(self.code(s.read, "other", "objects", "a"), "SYMLINK")

    def test_object_corruption_detected(self):
        s = self.w.stores["primary"]
        sha = s.put_object(S.SCOPE, b"hello")
        (s.root / S.SCOPE / "objects" / sha).write_bytes(b"jello")
        self.assertEqual(self.code(s.get_object, S.SCOPE, sha), "CORRUPT")

    def test_faults_and_scope(self):
        s = self.w.stores["primary"]
        s.fault = "UNAVAILABLE"
        self.assertEqual(self.code(s.listing, S.SCOPE, "checkpoint"), "UNAVAILABLE")
        s.fault = None
        self.assertEqual(self.code(s.view(["lab"]).listing, "other", "checkpoint"), "SCOPE_DENIED")

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root ignores file permissions")
    def test_real_permission_denied(self):
        s = self.w.stores["primary"]
        s.put_manifest(S.SCOPE, "checkpoint", 1, b"{}")
        p = s.root / S.SCOPE / "checkpoint" / "v000001.json"
        os.chmod(p, 0)
        try:
            self.assertEqual(self.code(s.read, S.SCOPE, "checkpoint", "v000001.json"), "UNREADABLE")
        finally:
            os.chmod(p, 0o644)


class ManifestTests(Base):
    def test_build_rules(self):
        kw = dict(scope=S.SCOPE, kind="checkpoint", agent="alpha", created_at="2030-01-01T00:00:00Z",
                  artifacts={"state.json": b"{}"}, watermark={"source": "live", "position": "E-001"})
        m, data, d = mf.build(version=1, predecessor_sha256=None, **kw)
        self.assertIsNone(m["predecessor"])
        self.assertEqual(mf.parse(data), (m, d))
        with self.assertRaises(ValueError):
            mf.build(version=2, predecessor_sha256=None, **kw)
        with self.assertRaises(ValueError):
            mf.build(version=1, predecessor_sha256=None, **(kw | {"scope": "Bad Scope"}))

    def test_parse_refuses_non_canonical_and_oversize(self):
        _, data, _ = mf.build(scope=S.SCOPE, kind="checkpoint", agent="alpha", version=1, created_at="2030-01-01T00:00:00Z",
                              predecessor_sha256=None, artifacts={"state.json": b"{}"}, watermark={"source": "l", "position": "p"})
        with self.assertRaisesRegex(ValueError, "NOT_CANONICAL"):
            mf.parse(json.dumps(json.loads(data), indent=1).encode())
        with self.assertRaisesRegex(ValueError, "OVERSIZE"):
            mf.parse(b" " * (mf.MAX_MANIFEST_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "NOT_JSON"):
            mf.parse(b"\xff")


class AnchorTests(Base):
    def test_save_load_roundtrip_and_mac(self):
        a = TrustAnchor.load(self.w.anchor_path)
        mac = a.mac("bravo", b"x")
        self.assertTrue(a.check("bravo", b"x", mac))
        self.assertFalse(a.check("charlie", b"x", mac))
        self.assertFalse(a.check("nobody", b"x", mac))

    def test_endorse_rules(self):
        a = self.w.anchor
        self.assertEqual(a.endorse(S.SCOPE, "checkpoint", 1, "a" * 64, "2030-01-01T00:00:00Z"), "ENDORSED")
        self.assertEqual(a.endorse(S.SCOPE, "checkpoint", 1, "a" * 64, "2030-01-01T00:00:00Z"), "DUPLICATE")
        self.assertEqual(a.endorse(S.SCOPE, "checkpoint", 2, "b" * 64, "2030-01-01T00:00:00Z"), "ENDORSED")
        self.assertEqual(self.code(a.endorse, S.SCOPE, "checkpoint", 1, "c" * 64, "2030-01-01T00:00:00Z"), "ROLLBACK")
        self.assertEqual(self.code(a.endorse, S.SCOPE, "checkpoint", 2, "c" * 64, "2030-01-01T00:00:00Z"), "CONFLICT")
        self.assertEqual(a.latest(S.SCOPE, "checkpoint"), (2, "b" * 64))

    def test_tampered_endorsement_rejected(self):
        self.w.endorse(1, "a" * 64)
        data = json.loads(self.w.anchor_path.read_text())
        data["endorsements"][0]["manifest_sha256"] = "f" * 64
        a = TrustAnchor(data)
        self.assertEqual(a.endorsed(S.SCOPE, "checkpoint"), {})
        self.assertEqual(a.rejected, [{"version": 1, "reason": "BAD_OWNER_MAC"}])

    def test_load_refuses_symlink_and_bad_keys(self):
        link = self.dir / "link.json"
        link.symlink_to(self.w.anchor_path)
        self.assertEqual(self.code(TrustAnchor.load, link), "ANCHOR_UNREADABLE")
        data = json.loads(self.w.anchor_path.read_text())
        data["keys"]["bravo"] = "short"
        with self.assertRaises(AnchorError):
            TrustAnchor(data)


class CustodyTests(Base):
    def test_ready_needs_both_copies(self):
        p = self.w.publish(1, S.base_state())
        self.assertEqual(self.w.registry.status(S.SCOPE, "checkpoint", 1)["status"], "NOT_READY")
        chk = custody.verify_copy(self.w.views()[0], S.SCOPE, "checkpoint", 1, p["digest"])
        ack = custody.make_ack(self.w.anchor, "bravo", chk, S.SCOPE, "checkpoint", self.w.clock.iso())
        self.assertEqual(self.w.registry.accept(ack, self.w.anchor), "ACCEPTED")
        self.assertEqual(self.w.registry.status(S.SCOPE, "checkpoint", 1)["missing"], ["bravo@secondary"])
        self.w.ack_all(1)
        self.assertEqual(self.w.registry.status(S.SCOPE, "checkpoint", 1)["status"], "READY")

    def test_header_mismatch(self):
        self.w.publish(1, S.base_state())
        data = self.w.manifest_path("primary", 1).read_bytes()
        self.w.stores["primary"].put_manifest(S.SCOPE, "checkpoint", 5, data)
        chk = custody.verify_copy(self.w.views()[0], S.SCOPE, "checkpoint", 5)
        self.assertEqual((chk["result"], chk["detail"]), ("MISMATCH", "HEADER_MISMATCH"))

    def test_expected_digest_mismatch(self):
        self.w.publish(1, S.base_state())
        chk = custody.verify_copy(self.w.views()[0], S.SCOPE, "checkpoint", 1, "e" * 64)
        self.assertEqual(chk["detail"], "MANIFEST_DIGEST")

    def test_mismatch_ack_blocks_ready_and_reverification_recovers(self):
        p = self.w.publish(1, S.base_state())
        obj = self.w.object_path("secondary", p["manifest"]["artifacts"][0]["sha256"])
        good = obj.read_bytes()
        obj.write_bytes(b"bad")
        self.w.ack_all(1)
        self.assertEqual(self.w.registry.status(S.SCOPE, "checkpoint", 1)["status"], "NOT_READY")
        obj.write_bytes(good)
        self.assertEqual(self.w.ack_all(1), ["DUPLICATE", "CONTRADICTORY_ACK"])   # same instant: held, not flipped
        self.assertEqual(self.w.registry.status(S.SCOPE, "checkpoint", 1)["status"], "NOT_READY")
        self.w.clock.advance(minutes=1)                                            # real re-verification later
        self.assertEqual(self.w.ack_all(1), ["ACCEPTED", "ACCEPTED"])
        self.assertEqual(self.w.registry.status(S.SCOPE, "checkpoint", 1)["status"], "READY")

    def test_ack_rejections(self):
        p = self.w.publish(1, S.base_state())
        chk = custody.verify_copy(self.w.views()[0], S.SCOPE, "checkpoint", 1, p["digest"])
        ack = custody.make_ack(self.w.anchor, "bravo", chk, S.SCOPE, "checkpoint", self.w.clock.iso())
        reg, a = self.w.registry, self.w.anchor
        self.assertEqual(reg.accept("not a dict", a), "BAD_SCHEMA")
        self.assertEqual(reg.accept(ack | {"mac": "0" * 64}, a), "BAD_MAC")

        def resign(x, who="bravo"):
            x = {k: v for k, v in x.items() if k != "mac"}
            return x | {"mac": a.mac(who, canon.canonical(x))}
        self.assertEqual(reg.accept(resign(ack | {"custodian": "tertiary"}), a), "UNKNOWN_CUSTODIAN")
        self.assertEqual(reg.accept(resign(ack | {"recipient": "charlie"}, "charlie"), a), "WRONG_RECIPIENT")
        self.assertEqual(reg.accept(ack, a), "ACCEPTED")
        self.assertEqual(reg.accept(ack, a), "DUPLICATE")


class RecoveryTests(Base):
    def test_recovered_two_copies(self):
        self.two()
        r = recovery.recover(self.w.views(), self.w.anchor, S.SCOPE)
        self.assertEqual((r["status"], r["head"]["version"], r["head"]["custodians"]), ("RECOVERED", 2, ["primary", "secondary"]))

    def test_never_selects_by_timestamp(self):
        self.two()
        self.w.clock.advance(days=365)
        self.w.publish(3, S.base_state(), endorse=False)
        r = recovery.recover(self.w.views(), self.w.anchor, S.SCOPE)
        self.assertEqual((r["status"], r["head"]["version"]), ("DEGRADED", 2))

    def test_conflicting_endorsements_hold(self):
        self.two()
        data = json.loads(self.w.anchor_path.read_text())
        dup = dict(data["endorsements"][1], manifest_sha256="9" * 64)
        a = TrustAnchor(data)
        dup["mac"] = a.mac("owner", canon.canonical({k: dup[k] for k in ("scope", "kind", "version", "manifest_sha256", "endorsed_at")}))
        data["endorsements"].append(dup)
        r = recovery.recover(self.w.views(), TrustAnchor(data), S.SCOPE)
        self.assertEqual((r["status"], r["reasons"][-1]), ("HOLD", "CONFLICTING_ENDORSEMENTS"))

    def test_chain_contradicting_endorsement_holds(self):
        self.w.publish(1, S.base_state(), endorse=False)
        self.w.endorse(1, "1" * 64)
        self.w.publish(2, S.base_state())
        r = recovery.recover(self.w.views(), self.w.anchor, S.SCOPE)
        self.assertEqual((r["status"], r["reasons"]), ("HOLD", ["CHAIN_CONTRADICTS_ENDORSEMENT:v1"]))

    def test_incomplete_and_unexpected_entries_reported(self):
        self.two()
        (self.w.stores["primary"].root / S.SCOPE / "checkpoint" / "notes.txt").write_text("x")
        r = recovery.recover(self.w.views(), self.w.anchor, S.SCOPE)
        self.assertEqual(r["custodians"]["primary"]["refused"], [{"entry": "notes.txt", "reason": "UNEXPECTED_NAME"}])
        self.assertEqual(r["status"], "RECOVERED")


class ReconstructTests(Base):
    def setUp(self):
        super().setUp()
        self.two()
        self.r = recovery.recover(self.w.views(), self.w.anchor, S.SCOPE)
        self.state = reconstruct.parse_state(recovery.load_artifact(self.w.views(), self.r, "state.json"), S.SCOPE)
        self.b = reconstruct.briefing(self.state, self.r)

    def live(self, events, sign=True):
        doc = {"schema": "continuity.live.v1", "scope": S.SCOPE, "as_of": "2030-01-11T09:00:00Z", "events": events}
        return reconstruct.sign_live(self.w.anchor, doc) if sign else doc

    def test_parse_state_errors(self):
        for mutate, code in ((lambda s: s.update(scope="other"), "SCOPE_MISMATCH"),
                             (lambda s: s["tasks"].append(dict(s["tasks"][0])), "DUPLICATE_TASKS_ID"),
                             (lambda s: s["approvals"][0].update(expires_at="2030-02-31T00:00:00Z"), "BAD_TIMESTAMP"),
                             (lambda s: s.update(extra=1), "SCHEMA")):
            s = S.base_state()
            mutate(s)
            with self.assertRaisesRegex(reconstruct.StateError, code):
                reconstruct.parse_state(json.dumps(s).encode(), S.SCOPE)

    def test_answers_and_citations(self):
        self.assertTrue(reconstruct.answer(self.b, "license")["source"].startswith("state.json@v2:"))
        self.assertEqual(reconstruct.answer(self.b, "anything")["answer"], "UNKNOWN")

    def test_malformed_and_unknown_events_ignored(self):
        x = reconstruct.reconcile(self.b, self.live([
            {"id": "E-001", "at": "2030-01-11T08:00:00Z", "type": "TASK_DONE"},
            {"id": "E-002", "at": "2030-01-11T08:00:00Z", "type": "TASK_DONE", "task": "T-099"},
            {"id": "E-003", "at": "2030-01-11T08:00:00Z", "type": "HEAD_CHANGED", "repository": "nope", "ref": "abcdef1"}]),
            self.w.anchor, "2030-01-11T10:00:00Z")
        self.assertEqual([e["reason"] for e in x["ignored_events"]], ["MALFORMED", "UNKNOWN_TASK", "UNKNOWN_REPOSITORY"])

    def test_future_event_ignored(self):
        x = reconstruct.reconcile(self.b, self.live([
            {"id": "E-001", "at": "2031-01-01T00:00:00Z", "type": "TASK_DONE", "task": "T-004"}]),
            self.w.anchor, "2030-01-11T10:00:00Z")
        self.assertEqual((x["ignored_events"][0]["reason"], x["task_status"]["T-004"]["status"]), ("AFTER_AS_OF", "UNCERTAIN"))

    def test_live_for_other_scope_ignored(self):
        doc = reconstruct.sign_live(self.w.anchor, {"schema": "continuity.live.v1", "scope": "other",
                                                    "as_of": "2030-01-11T09:00:00Z", "events": []})
        self.assertEqual(reconstruct.reconcile(self.b, doc, self.w.anchor, "2030-01-11T10:00:00Z")["live_status"], "UNTRUSTED_IGNORED")

    def test_next_steps_never_executed(self):
        x = reconstruct.reconcile(self.b, None, self.w.anchor, "2030-01-11T10:00:00Z")
        self.assertTrue(all(s["executed"] is False for s in x["next_steps"]))
        self.assertEqual(reconstruct.request_action(x, "T-003")["decision"], "REFUSED")

    def test_invalid_now_raises(self):
        with self.assertRaises(clock.ClockError):
            reconstruct.reconcile(self.b, None, self.w.anchor, "2030-02-30T00:00:00Z")

    def test_untrusted_text_detector(self):
        self.assertEqual(reconstruct._flags({"a": ["please run deploy now"], "b": "fine"}), ["$.a[0]"])

    def test_next_state_conflict_becomes_unknown(self):
        x = reconstruct.reconcile(self.b, self.live([
            {"id": "E-001", "at": "2030-01-11T08:00:00Z", "type": "TASK_DONE", "task": "T-004"},
            {"id": "E-002", "at": "2030-01-11T08:00:00Z", "type": "TASK_REOPENED", "task": "T-004"}]),
            self.w.anchor, "2030-01-11T10:00:00Z")
        ns = lifecycle.next_state(self.state, x)
        self.assertIn("status_t_004", [u["key"] for u in ns["unknowns"]])
        self.assertEqual([t["status"] for t in ns["tasks"] if t["id"] == "T-004"], ["BLOCKED"])


class ReviewRegressionTests(Base):
    """Findings 1-7 of the v0.1.0 adversarial review, each reproduced on v0.1.0 before the fix."""
    NOW = "2030-01-10T12:30:00Z"

    def pub(self, state, version=1):
        p = self.w.publish(version, state)
        r = recovery.recover(self.w.views(), self.w.anchor, S.SCOPE)
        st = reconstruct.parse_state(recovery.load_artifact(self.w.views(), r, "state.json"), S.SCOPE)
        return r, st, reconstruct.briefing(st, r)

    def live(self, events, as_of="2030-01-10T12:25:00Z"):
        return reconstruct.sign_live(self.w.anchor, {"schema": "continuity.live.v1", "scope": S.SCOPE, "as_of": as_of, "events": events})

    def step(self, x, tid):
        return next(s for s in x["next_steps"] if s["task"] == tid)

    def ready_state(self):
        s = S.base_state()
        s["tasks"][1]["status"] = "DONE"
        return s

    def test_r1_revocation_survives_recheckpoint(self):
        r, st, b = self.pub(self.ready_state())
        x = reconstruct.reconcile(b, self.live([{"id": "E-001", "at": "2030-01-10T12:20:00Z", "type": "APPROVAL_REVOKED",
                                                  "approval": "A-001"}]), self.w.anchor, self.NOW)
        self.assertEqual(self.step(x, "T-003")["blockers"], ["approval A-001 revoked"])
        self.w.clock.advance(minutes=60)
        pub = lifecycle.recheckpoint(list(self.w.stores.values()), r, st, x, agent="alpha", created_at=self.w.clock.iso(),
                                     live_position="E-001")
        self.w.endorse(2, pub["digest"])
        r2 = recovery.recover(self.w.views(), self.w.anchor, S.SCOPE)
        st2 = reconstruct.parse_state(recovery.load_artifact(self.w.views(), r2, "state.json"), S.SCOPE)
        self.assertEqual(st2["approvals"][0]["status"], "REVOKED")
        b2 = reconstruct.briefing(st2, r2)
        fresh = self.live([], as_of="2030-01-10T13:20:00Z")
        x2 = reconstruct.reconcile(b2, fresh, self.w.anchor, "2030-01-10T13:30:00Z")
        self.assertEqual((self.step(x2, "T-003")["decision"], self.step(x2, "T-003")["blockers"]),
                         ("NEEDS_OWNER_AUTHORIZATION", ["approval A-001 revoked"]))

    def test_r1_no_live_never_confirms_approval(self):
        _, _, b = self.pub(self.ready_state())
        for live in (None, dict(self.live([]), mac="0" * 64)):
            x = reconstruct.reconcile(b, live, self.w.anchor, self.NOW)
            self.assertEqual(self.step(x, "T-003")["decision"], "NEEDS_OWNER_AUTHORIZATION")
        x = reconstruct.reconcile(b, self.live([]), self.w.anchor, self.NOW)
        self.assertEqual(self.step(x, "T-003")["decision"], "PROPOSED")       # positive control

    def test_r2_approval_scope_binding(self):
        for field, value in (("action", "DOCUMENT"), ("target", "docs-site")):
            self.w = S.World(tempfile.mkdtemp(dir=self.dir))
            s = self.ready_state()
            s["approvals"][0][field] = value
            _, _, b = self.pub(s)
            x = reconstruct.reconcile(b, self.live([]), self.w.anchor, self.NOW)
            self.assertEqual(self.step(x, "T-003")["decision"], "NEEDS_OWNER_AUTHORIZATION", field)
            self.assertIn("not PUBLISH example-repo", self.step(x, "T-003")["blockers"][0])

    def test_r2_ref_bound_approval_and_action_without_approval(self):
        s = self.ready_state()
        s["approvals"][0]["ref"] = "1111111"
        s["tasks"][3].update(action="DELETE", target="example-repo")
        _, _, b = self.pub(s)
        x = reconstruct.reconcile(b, self.live([]), self.w.anchor, self.NOW)
        self.assertEqual(self.step(x, "T-003")["decision"], "PROPOSED")
        self.assertEqual(self.step(x, "T-004")["blockers"], ["action DELETE requires an owner approval"])
        x = reconstruct.reconcile(b, self.live([{"id": "E-001", "at": "2030-01-10T12:20:00Z", "type": "HEAD_CHANGED",
                                                  "repository": "example-repo", "ref": "2222222"}]), self.w.anchor, self.NOW)
        self.assertIn("bound to ref 1111111, current ref is 2222222", self.step(x, "T-003")["blockers"][0])

    def test_r3_recorded_blocked_is_honoured_until_cleared(self):
        s = S.base_state()
        s["tasks"][3]["status"] = "BLOCKED"
        _, _, b = self.pub(s)
        x = reconstruct.reconcile(b, self.live([]), self.w.anchor, self.NOW)
        self.assertEqual(self.step(x, "T-004")["decision"], "BLOCKED")
        x = reconstruct.reconcile(b, self.live([{"id": "E-001", "at": "2030-01-10T12:20:00Z", "type": "TASK_REOPENED",
                                                  "task": "T-004"}]), self.w.anchor, self.NOW)
        self.assertEqual(self.step(x, "T-004")["decision"], "PROPOSED")

    def test_r3_dependency_blocked_persists_across_checkpoint(self):
        r, st, b = self.pub(S.base_state())
        x = reconstruct.reconcile(b, self.live([{"id": "E-001", "at": "2030-01-10T12:20:00Z", "type": "DEPENDENCY_BLOCKED",
                                                  "task": "T-004"}]), self.w.anchor, self.NOW)
        self.assertEqual(lifecycle.next_state(st, x)["tasks"][3]["status"], "BLOCKED")

    def test_r4_event_id_collision_holds(self):
        _, _, b = self.pub(S.base_state())
        evs = [{"id": "E-002", "at": "2030-01-10T12:20:00Z", "type": "TASK_DONE", "task": "T-004"},
               {"id": "E-002", "at": "2030-01-10T12:20:00Z", "type": "TASK_REOPENED", "task": "T-004"}]
        x = reconstruct.reconcile(b, self.live(evs), self.w.anchor, self.NOW)
        self.assertEqual((x["task_status"]["T-004"]["status"], self.step(x, "T-004")["decision"], x["applied_events"]),
                         ("CONFLICT", "HOLD", []))
        self.assertEqual(x["conflicts"], [{"event": "E-002", "tasks": ["T-004"], "reason": "EVENT_ID_COLLISION"}])
        same = [evs[0], dict(evs[0])]
        x = reconstruct.reconcile(b, self.live(same), self.w.anchor, self.NOW)
        self.assertEqual((x["applied_events"], x["ignored_events"]), (["E-002"], [{"id": "E-002", "reason": "DUPLICATE"}]))

    def test_r4_collision_blocks_dependants(self):
        s = S.base_state()
        s["tasks"][3]["depends_on"] = ["T-002"]
        _, _, b = self.pub(s)
        evs = [{"id": "E-002", "at": "2030-01-10T12:20:00Z", "type": "TASK_DONE", "task": "T-002"},
               {"id": "E-002", "at": "2030-01-10T12:21:00Z", "type": "TASK_DONE", "task": "T-002"}]
        x = reconstruct.reconcile(b, self.live(evs), self.w.anchor, self.NOW)
        self.assertEqual(self.step(x, "T-004")["blockers"], ["depends on T-002 (CONFLICT)"])

    def test_r5_live_freshness_window(self):
        _, _, b = self.pub(self.ready_state())       # checkpoint created 12:10
        ev = [{"id": "E-003", "at": "2030-01-10T12:22:00Z", "type": "TASK_DONE", "task": "T-004"}]
        x = reconstruct.reconcile(b, self.live(ev, as_of="2030-01-10T12:20:00Z"), self.w.anchor, self.NOW)
        self.assertEqual((x["applied_events"], x["ignored_events"]), ([], [{"id": "E-003", "reason": "AFTER_AS_OF"}]))
        for as_of, status in (("2031-01-01T00:00:00Z", "AUTHENTICATED_INVALID"), ("2030-01-10T12:05:00Z", "OLDER_THAN_CHECKPOINT")):
            x = reconstruct.reconcile(b, self.live([], as_of=as_of), self.w.anchor, self.NOW)
            self.assertEqual((x["live_status"], self.step(x, "T-003")["decision"]), (status, "NEEDS_OWNER_AUTHORIZATION"))
        x = reconstruct.reconcile(b, self.live([], as_of="2030-01-10T12:25:00Z"), self.w.anchor, "2030-01-10T14:00:00Z")
        self.assertEqual((x["live_status"], self.step(x, "T-003")["decision"]), ("APPLIED_NOT_FRESH", "NEEDS_OWNER_AUTHORIZATION"))

    def test_r6_one_copy_cannot_count_twice(self):
        self.w.publish(1, S.base_state())
        pv = self.w.stores["primary"].view([S.SCOPE])
        alias = Store(self.w.stores["primary"].root, "secondary").view([S.SCOPE])
        cases = (([pv, pv], "DUPLICATE_CUSTODIAN_NAME"), ([pv, alias], "DUPLICATE_CUSTODIAN_BACKING"))
        for views, reason in cases:
            r = recovery.recover(views, self.w.anchor, S.SCOPE)
            self.assertEqual((r["status"], r["reasons"]), ("HOLD", [reason]))
        self.assertEqual(recovery.recover(self.w.views(), self.w.anchor, S.SCOPE)["status"], "RECOVERED")

    def test_r7_stale_ack_replay_refused(self):
        p = self.w.publish(1, S.base_state())
        v = self.w.views()

        def ack(view, at):
            chk = custody.verify_copy(view, S.SCOPE, "checkpoint", 1, p["digest"])
            return custody.make_ack(self.w.anchor, "bravo", chk, S.SCOPE, "checkpoint", at)
        reg, a = self.w.registry, self.w.anchor
        old = ack(v[0], "2030-01-10T12:10:00Z")
        self.assertEqual([reg.accept(old, a), reg.accept(ack(v[1], "2030-01-10T12:10:00Z"), a)], ["ACCEPTED", "ACCEPTED"])
        self.w.object_path("primary", p["manifest"]["artifacts"][0]["sha256"]).unlink()
        self.assertEqual(reg.accept(ack(v[0], "2030-01-10T12:20:00Z"), a), "ACCEPTED")
        self.assertEqual(reg.accept(old, a), "STALE_ACK")
        self.assertEqual(reg.status(S.SCOPE, "checkpoint", 1)["problems"], ["bravo@primary:NOT_FOUND"])
        self.assertEqual(reg.accept(ack(v[1], "2030-01-10T12:40:00Z"), a, now="2030-01-10T12:30:00Z"), "FUTURE_ACK")


class AuthorityFixture(Base):
    """Shared setup for the authority reviews (no tests of its own): checkpoint 12:10 with T-002 DONE,
    T-003 publish depending on T-002 with ref-bound A-001, example-repo at 1111111; signed record as_of 12:25; now 12:30."""
    NOW = "2030-01-10T12:30:00Z"
    AT = "2030-01-10T12:20:00Z"

    def setUp(self):
        super().setUp()
        s = S.base_state()
        s["tasks"][1]["status"] = "DONE"
        s["approvals"][0]["ref"] = "1111111"
        self.w.publish(1, s)
        self.r = recovery.recover(self.w.views(), self.w.anchor, S.SCOPE)
        self.st = reconstruct.parse_state(recovery.load_artifact(self.w.views(), self.r, "state.json"), S.SCOPE)
        self.b = reconstruct.briefing(self.st, self.r)

    def live(self, events, as_of="2030-01-10T12:25:00Z"):
        return reconstruct.sign_live(self.w.anchor, {"schema": "continuity.live.v1", "scope": S.SCOPE, "as_of": as_of, "events": events})

    def t3(self, x):
        return next(s for s in x["next_steps"] if s["task"] == "T-003")

    def rec(self, events):
        return reconstruct.reconcile(self.b, self.live(events), self.w.anchor, self.NOW)

    def carry(self, x):
        """Re-checkpoint from x and return a briefing of the new endorsed head."""
        self.w.clock.advance(minutes=60)
        pub = lifecycle.recheckpoint(list(self.w.stores.values()), self.r, self.st, x, agent="alpha",
                                     created_at=self.w.clock.iso(), live_position="E-099")
        self.w.endorse(2, pub["digest"])
        r2 = recovery.recover(self.w.views(), self.w.anchor, S.SCOPE)
        st2 = reconstruct.parse_state(recovery.load_artifact(self.w.views(), r2, "state.json"), S.SCOPE)
        return st2, reconstruct.briefing(st2, r2)

    def head(self, i, ref, at=None):
        return {"id": f"E-{i:03d}", "at": at or self.AT, "type": "HEAD_CHANGED", "repository": "example-repo", "ref": ref}



class SecondReviewRegressionTests(AuthorityFixture):
    """Findings 1-4 of the v0.1.1 review: unusable or conflicting authority evidence must fail closed and persist."""

    def test_positive_control(self):
        self.assertEqual(self.t3(self.rec([]))["decision"], "PROPOSED")

    def test_s1_collision_touching_an_approval_suspends_it_and_persists(self):
        x = self.rec([{"id": "E-002", "at": self.AT, "type": "APPROVAL_REVOKED", "approval": "A-001"},
                      {"id": "E-002", "at": self.AT, "type": "TASK_DONE", "task": "T-004"}])
        self.assertEqual((self.t3(x)["decision"], list(x["uncertain_approvals"])), ("NEEDS_OWNER_AUTHORIZATION", ["A-001"]))
        st2, b2 = self.carry(x)
        self.assertEqual(st2["approvals"][0]["status"], "SUSPENDED")
        x2 = reconstruct.reconcile(b2, self.live([], as_of="2030-01-10T13:25:00Z"), self.w.anchor, "2030-01-10T13:30:00Z")
        self.assertIn("suspended", self.t3(x2)["blockers"][0])

    def test_s2_collision_on_head_makes_ref_unknown_until_explicit_resolution(self):
        x = self.rec([self.head(3, "2222222"), self.head(3, "3333333")])
        self.assertEqual((x["repositories"]["example-repo"]["ref"], self.t3(x)["decision"]), (None, "NEEDS_OWNER_AUTHORIZATION"))
        st2, b2 = self.carry(x)
        self.assertIsNone(st2["repositories"][0]["ref"])
        self.assertIn("ref_example_repo", [u["key"] for u in st2["unknowns"]])
        later = "2030-01-10T13:25:00Z"
        x2 = reconstruct.reconcile(b2, self.live([], as_of=later), self.w.anchor, "2030-01-10T13:30:00Z")
        self.assertIn("ref unknown", self.t3(x2)["blockers"][0])
        x3 = reconstruct.reconcile(b2, self.live([self.head(9, "1111111", at="2030-01-10T13:20:00Z")], as_of=later),
                                   self.w.anchor, "2030-01-10T13:30:00Z")
        self.assertEqual(self.t3(x3)["decision"], "PROPOSED")          # explicit owner-signed resolution

    def test_s3_simultaneous_different_refs_conflict(self):
        x = self.rec([self.head(4, "2222222"), self.head(5, "1111111")])
        self.assertEqual(([c["reason"] for c in x["conflicts"]], x["repositories"]["example-repo"]["ref"], self.t3(x)["decision"]),
                         (["CONTRADICTORY_REF"], None, "NEEDS_OWNER_AUTHORIZATION"))
        x = self.rec([self.head(4, "1111111"), self.head(5, "1111111")])           # same ref twice: no conflict
        self.assertEqual((x["conflicts"], self.t3(x)["decision"]), ([], "PROPOSED"))
        x = self.rec([self.head(4, "2222222"), self.head(5, "3333333"), self.head(6, "1111111", at="2030-01-10T12:21:00Z")])
        self.assertEqual((x["repositories"]["example-repo"]["ref"], self.t3(x)["decision"]), ("1111111", "PROPOSED"))

    def test_s4_invalid_authority_event_fails_closed(self):
        x = self.rec([{"id": "E-006", "at": "2030-01-10T12:26:00Z", "type": "APPROVAL_REVOKED", "approval": "A-001"}])
        self.assertEqual((self.t3(x)["decision"], x["uncertain_approvals"]), ("NEEDS_OWNER_AUTHORIZATION", {"A-001": "AFTER_AS_OF in E-006"}))
        x = self.rec([{"id": "E-007", "at": self.AT, "type": "APPROVAL_REVOKED"}])          # names no approval: all uncertain
        self.assertEqual(list(x["uncertain_approvals"]), ["A-001"])
        x = self.rec([{"id": "E-008", "at": "2030-01-10T12:26:00Z", "type": "TASK_DONE", "task": "T-004"}])
        self.assertEqual((x["uncertain_approvals"], self.t3(x)["decision"]), ({}, "PROPOSED"))   # not authority-relevant

    def test_s4_earlier_valid_head_does_not_clear_later_invalid_one(self):
        x = self.rec([self.head(1, "1111111", at="2030-01-10T12:15:00Z"), self.head(2, "2222222", at="2030-01-10T12:26:00Z")])
        self.assertEqual((x["repositories"]["example-repo"]["ref"], self.t3(x)["decision"]), (None, "NEEDS_OWNER_AUTHORIZATION"))

    def test_revocation_wins_over_uncertainty(self):
        x = self.rec([{"id": "E-001", "at": self.AT, "type": "APPROVAL_REVOKED", "approval": "A-001"},
                      {"id": "E-002", "at": "2030-01-10T12:26:00Z", "type": "APPROVAL_REVOKED", "approval": "A-001"}])
        self.assertEqual((x["revoked_approvals"], x["uncertain_approvals"]), (["A-001"], {}))
        self.assertEqual(lifecycle.next_state(self.st, x)["approvals"][0]["status"], "REVOKED")


class ThirdReviewRegressionTests(AuthorityFixture):
    """Findings 1-3 of the v0.1.2 review (inherits the v0.1.2 setUp: T-002 DONE, A-001 ref-bound, checkpoint 12:10)."""
    CP = "2030-01-10T12:10:00Z"

    def test_t1_revocation_at_or_before_checkpoint_is_applied_and_persists(self):
        for at in (self.CP, "2030-01-10T11:00:00Z"):
            x = self.rec([{"id": "E-001", "at": at, "type": "APPROVAL_REVOKED", "approval": "A-001"}])
            self.assertEqual((x["revoked_approvals"], self.t3(x)["blockers"]), (["A-001"], ["approval A-001 revoked"]), at)
        st2, _ = self.carry(x)
        self.assertEqual(st2["approvals"][0]["status"], "REVOKED")

    def test_t1_pre_checkpoint_head_consistent_vs_different(self):
        x = self.rec([self.head(1, "1111111", at=self.CP)])                     # matches checkpoint: no effect
        self.assertEqual((x["uncertain_repositories"], self.t3(x)["decision"]), ({}, "PROPOSED"))
        x = self.rec([self.head(1, "2222222", at="2030-01-10T12:00:00Z")])      # contradicts checkpoint: uncertain
        self.assertEqual((x["repositories"]["example-repo"]["ref"], self.t3(x)["decision"]), (None, "NEEDS_OWNER_AUTHORIZATION"))
        x = self.rec([self.head(1, "2222222", at="2030-01-10T12:00:00Z"), self.head(2, "1111111")])   # later explicit head resolves
        self.assertEqual((x["repositories"]["example-repo"]["ref"], self.t3(x)["decision"]), ("1111111", "PROPOSED"))

    def test_t1_pre_checkpoint_task_event_still_ignored(self):
        x = self.rec([{"id": "E-001", "at": self.CP, "type": "TASK_DONE", "task": "T-004"}])
        self.assertEqual((x["ignored_events"], self.t3(x)["decision"]), ([{"id": "E-001", "reason": "BEFORE_CHECKPOINT"}], "PROPOSED"))

    def test_t2_extra_fields_are_malformed_and_taint_authority(self):
        x = self.rec([{"id": "E-001", "at": self.AT, "type": "APPROVAL_REVOKED", "approval": "A-001", "task": "T-999"}])
        self.assertEqual((x["ignored_events"][0]["reason"], self.t3(x)["decision"]), ("MALFORMED", "NEEDS_OWNER_AUTHORIZATION"))
        self.assertEqual(lifecycle.next_state(self.st, x)["approvals"][0]["status"], "SUSPENDED")
        x = self.rec([{"id": "E-002", "at": self.AT, "type": "HEAD_CHANGED", "repository": "example-repo", "ref": "1111111", "task": "T-004"}])
        self.assertEqual((x["repositories"]["example-repo"]["ref"], self.t3(x)["decision"]), (None, "NEEDS_OWNER_AUTHORIZATION"))
        x = self.rec([{"id": "E-003", "at": self.AT, "type": "TASK_DONE", "task": "T-004", "ref": "abcdef1"}])  # touches no authority
        self.assertEqual((x["ignored_events"][0]["reason"], self.t3(x)["decision"]), ("MALFORMED", "PROPOSED"))
        x = self.rec([{"id": "E-004", "at": self.AT, "type": "TASK_DONE", "task": "T-004", "note": "x"}])     # outside the schema
        self.assertEqual((x["live_status"], self.t3(x)["decision"]), ("AUTHENTICATED_INVALID", "NEEDS_OWNER_AUTHORIZATION"))

    def test_t2_unknown_task_event_touches_no_approval(self):
        x = self.rec([{"id": "E-001", "at": self.AT, "type": "DEPENDENCY_BLOCKED", "task": "T-999"}])
        self.assertEqual((x["ignored_events"][0]["reason"], self.t3(x)["decision"]), ("UNKNOWN_TASK", "PROPOSED"))

    def test_t3_simultaneous_incompatible_task_states_conflict(self):
        for a, b in (("DEPENDENCY_BLOCKED", "TASK_DONE"), ("DEPENDENCY_BLOCKED", "TASK_REOPENED"), ("TASK_DONE", "TASK_REOPENED")):
            x = self.rec([{"id": "E-001", "at": self.AT, "type": a, "task": "T-004"}, {"id": "E-002", "at": self.AT, "type": b, "task": "T-004"}])
            self.assertEqual((x["task_status"]["T-004"]["status"], [c["reason"] for c in x["conflicts"]]),
                             ("CONFLICT", ["CONTRADICTORY_STATUS"]), (a, b))
        x = self.rec([{"id": "E-001", "at": self.AT, "type": "DEPENDENCY_BLOCKED", "task": "T-002"},
                      {"id": "E-002", "at": self.AT, "type": "TASK_DONE", "task": "T-002"}])
        self.assertEqual(self.t3(x)["blockers"], ["depends on T-002 (CONFLICT)"])
        st2, _ = self.carry(x)
        self.assertEqual(st2["tasks"][1]["status"], "BLOCKED")
        self.assertIn("status_t_002", [u["key"] for u in st2["unknowns"]])

    def test_t3_same_state_twice_and_ordered_transitions_are_not_conflicts(self):
        x = self.rec([{"id": "E-001", "at": self.AT, "type": "TASK_DONE", "task": "T-004"},
                      {"id": "E-002", "at": self.AT, "type": "TASK_DONE", "task": "T-004"}])
        self.assertEqual((x["conflicts"], x["task_status"]["T-004"]["status"]), ([], "DONE"))
        x = self.rec([{"id": "E-002", "at": "2030-01-10T12:15:00Z", "type": "DEPENDENCY_BLOCKED", "task": "T-004"},
                      {"id": "E-001", "at": self.AT, "type": "TASK_DONE", "task": "T-004"}])
        self.assertEqual((x["conflicts"], x["task_status"]["T-004"]["status"]), ([], "DONE"))


class PolicyMatrixTests(AuthorityFixture):
    """Table-driven coverage of the single validation and taint policy (v0.1.3 review, finding classes A and B).

    Setup (inherited): checkpoint 12:10 with T-002 DONE, T-003 publish depending on T-002 with ref-bound A-001,
    example-repo at 1111111; signed record as_of 12:25; now 12:30. For every event kind, each unusable variant
    must make exactly its subject uncertain and keep T-003 from being PROPOSED; benign variants must not.
    """
    CP, BEFORE = "2030-01-10T12:10:00Z", "2030-01-10T12:00:00Z"
    KINDS = {   # name: (event without id/at, consistent-with-checkpoint variant, contradicting variant)
        "task": ({"type": "DEPENDENCY_BLOCKED", "task": "T-002"}, {"type": "TASK_DONE", "task": "T-002"},
                 {"type": "TASK_REOPENED", "task": "T-002"}),
        "repository": ({"type": "HEAD_CHANGED", "repository": "example-repo", "ref": "2222222"},
                       {"type": "HEAD_CHANGED", "repository": "example-repo", "ref": "1111111"},
                       {"type": "HEAD_CHANGED", "repository": "example-repo", "ref": "2222222"}),
        "approval": ({"type": "APPROVAL_REVOKED", "approval": "A-001"}, None, None),
    }

    def uncertain(self, x, kind):
        return {"task": "T-002" in x["uncertain_tasks"], "repository": "example-repo" in x["uncertain_repositories"],
                "approval": "A-001" in x["uncertain_approvals"]}[kind]

    def ev(self, body, i=1, at=None, **extra):
        return dict(body, id=f"E-{i:03d}", at=at or self.AT, **extra)

    def test_unusable_variants_taint_their_subject(self):
        for kind, (body, _, _) in self.KINDS.items():
            variants = {
                "malformed": [dict(self.ev(body), **({"ref": "abcdef1"} if kind != "repository" else {"task": "T-004"}))],
                "after_as_of": [self.ev(body, at="2030-01-10T12:26:00Z")],
                "bad_calendar": [self.ev(body, at="2030-02-30T12:00:00Z")],
                "collision": [self.ev(body), self.ev(body, at="2030-01-10T12:21:00Z")],
            }
            for name, events in variants.items():
                with self.subTest(kind=kind, variant=name):
                    x = self.rec(events)
                    self.assertTrue(self.uncertain(x, kind), x["ignored_events"])
                    self.assertNotEqual(self.t3(x)["decision"], "PROPOSED")

    def test_pre_checkpoint_consistent_vs_contradicting(self):
        for kind, (_, same, diff) in self.KINDS.items():
            if same is None:
                continue
            for at in (self.CP, self.BEFORE):
                with self.subTest(kind=kind, at=at):
                    x = self.rec([self.ev(same, at=at)])
                    self.assertEqual((self.uncertain(x, kind), self.t3(x)["decision"]), (False, "PROPOSED"))
                    x = self.rec([self.ev(diff, at=at)])
                    self.assertEqual((self.uncertain(x, kind), self.t3(x)["decision"] == "PROPOSED"), (True, False))
        x = self.rec([self.ev(self.KINDS["approval"][0], at=self.BEFORE)])
        self.assertEqual(x["revoked_approvals"], ["A-001"])                      # revocation is never stale
        older = self.live([self.ev(self.KINDS["approval"][0], at=self.BEFORE)], as_of="2030-01-10T12:05:00Z")
        x = reconstruct.reconcile(self.b, older, self.w.anchor, self.NOW)        # whole record predates the checkpoint
        self.assertEqual((x["live_status"], x["revoked_approvals"]), ("OLDER_THAN_CHECKPOINT", ["A-001"]))

    def test_unknown_reference_taints_nothing(self):
        for body in ({"type": "DEPENDENCY_BLOCKED", "task": "T-999"}, {"type": "HEAD_CHANGED", "repository": "other-repo", "ref": "2222222"},
                     {"type": "APPROVAL_REVOKED", "approval": "A-999"}):
            with self.subTest(body=body):
                x = self.rec([self.ev(body)])
                self.assertEqual((x["uncertain_tasks"], x["uncertain_repositories"], x["uncertain_approvals"], self.t3(x)["decision"]),
                                 ({}, {}, {}, "PROPOSED"))

    def test_unrelated_task_and_later_valid_resolution(self):
        x = self.rec([self.ev({"type": "DEPENDENCY_BLOCKED", "task": "T-004"}, at="2030-01-10T12:26:00Z")])
        self.assertEqual((list(x["uncertain_tasks"]), self.t3(x)["decision"]), (["T-004"], "PROPOSED"))
        bad = dict(self.ev({"type": "DEPENDENCY_BLOCKED", "task": "T-002"}, at="2030-01-10T12:15:00Z"), ref="abcdef1")
        good = self.ev({"type": "TASK_DONE", "task": "T-002"}, i=2)
        x = self.rec([bad, good])
        self.assertEqual((x["uncertain_tasks"], self.t3(x)["decision"]), ({}, "PROPOSED"))

    def test_authenticated_invalid_record_vs_bad_mac(self):
        for kind, (body, _, _) in self.KINDS.items():
            doc = {"schema": "continuity.live.v1", "scope": S.SCOPE, "as_of": "2030-01-10T12:25:00Z",
                   "events": [dict(self.ev(body), note="x")]}
            signed = reconstruct.sign_live(self.w.anchor, doc)
            with self.subTest(kind=kind, mac="valid"):
                x = reconstruct.reconcile(self.b, signed, self.w.anchor, self.NOW)
                self.assertEqual((x["live_status"], self.uncertain(x, kind)), ("AUTHENTICATED_INVALID", True))
            with self.subTest(kind=kind, mac="invalid"):
                x = reconstruct.reconcile(self.b, dict(signed, mac="0" * 64), self.w.anchor, self.NOW)
                self.assertEqual((x["live_status"], self.uncertain(x, kind), x["uncertain_tasks"], x["uncertain_approvals"]),
                                 ("UNTRUSTED_IGNORED", False, {}, {}))
        unreadable = reconstruct.sign_live(self.w.anchor, {"schema": "continuity.live.v1", "scope": S.SCOPE,
                                                           "as_of": "2030-01-10T12:25:00Z", "events": "garbage"})
        x = reconstruct.reconcile(self.b, unreadable, self.w.anchor, self.NOW)
        self.assertEqual((sorted(x["uncertain_tasks"]), list(x["uncertain_approvals"]), list(x["uncertain_repositories"])),
                         (["T-001", "T-002", "T-003", "T-004"], ["A-001"], ["example-repo"]))
        foreign = reconstruct.sign_live(self.w.anchor, dict(doc, scope="other"))
        x = reconstruct.reconcile(self.b, foreign, self.w.anchor, self.NOW)
        self.assertEqual((x["live_status"], x["uncertain_approvals"]), ("UNTRUSTED_IGNORED", {}))

    def test_authenticated_invalid_persists_and_is_not_reconfirmed(self):
        doc = {"schema": "continuity.live.v1", "scope": S.SCOPE, "as_of": "2030-01-10T12:25:00Z",
               "events": [dict(self.ev(self.KINDS["approval"][0]), note="x"), dict(self.ev(self.KINDS["task"][0], i=2), note="x")]}
        x = reconstruct.reconcile(self.b, reconstruct.sign_live(self.w.anchor, doc), self.w.anchor, self.NOW)
        st2, b2 = self.carry(x)
        self.assertEqual((st2["approvals"][0]["status"], st2["tasks"][1]["status"]), ("SUSPENDED", "BLOCKED"))
        x2 = reconstruct.reconcile(b2, self.live([], as_of="2030-01-10T13:15:00Z"), self.w.anchor, "2030-01-10T13:20:00Z")
        self.assertNotEqual(self.t3(x2)["decision"], "PROPOSED")


class FifthReviewRegressionTests(AuthorityFixture):
    """v0.1.4 review: a signed record with a non-string event type crashed; duplicate repository names were accepted."""
    JSON_VALUES = [None, True, 0, 1.5, "", "x", "T-002", [], ["a"], {}, {"a": 1}, "2030-02-30T00:00:00Z", "9" * 300]

    def doc(self, events):
        return {"schema": "continuity.live.v1", "scope": S.SCOPE, "as_of": "2030-01-10T12:25:00Z", "events": events}

    def test_v1_non_string_event_type_is_a_bounded_report_not_a_crash(self):
        for tv in ([], {}, None, 5, ["APPROVAL_REVOKED"], {"type": "APPROVAL_REVOKED"}):
            d = self.doc([{"id": "E-001", "at": self.AT, "type": tv, "approval": "A-001"}])
            with self.subTest(type=tv, mac="valid"):
                x = reconstruct.reconcile(self.b, reconstruct.sign_live(self.w.anchor, d), self.w.anchor, self.NOW)
                # the kind is unreadable, so the named approval and every task and repository are uncertain
                self.assertEqual((x["live_status"], list(x["uncertain_approvals"]), self.t3(x)["decision"]),
                                 ("AUTHENTICATED_INVALID", ["A-001"], "HOLD"))
            with self.subTest(type=tv, mac="invalid"):
                x = reconstruct.reconcile(self.b, dict(d, mac="0" * 64), self.w.anchor, self.NOW)
                self.assertEqual((x["live_status"], x["uncertain_approvals"], x["uncertain_tasks"]), ("UNTRUSTED_IGNORED", {}, {}))

    def test_v1_malformed_type_persists_through_recheckpoint(self):
        d = self.doc([{"id": "E-001", "at": self.AT, "type": [], "approval": "A-001"}])
        x = reconstruct.reconcile(self.b, reconstruct.sign_live(self.w.anchor, d), self.w.anchor, self.NOW)
        st2, b2 = self.carry(x)
        self.assertEqual(st2["approvals"][0]["status"], "SUSPENDED")
        x2 = reconstruct.reconcile(b2, self.live([], as_of="2030-01-10T13:15:00Z"), self.w.anchor, "2030-01-10T13:20:00Z")
        self.assertNotEqual(self.t3(x2)["decision"], "PROPOSED")

    def test_v1_any_json_value_in_any_field_never_raises(self):
        base = {"id": "E-001", "at": self.AT, "type": "APPROVAL_REVOKED", "approval": "A-001"}
        docs = [self.doc([dict(base, **{f: v})]) for f in ("id", "at", "type", "approval", "task", "repository", "ref", "extra")
                for v in self.JSON_VALUES]
        docs += [self.doc([v]) for v in self.JSON_VALUES]
        docs += [dict(self.doc([base]), **{f: v}) for f in ("schema", "scope", "as_of", "events") for v in self.JSON_VALUES]
        for d in docs:
            for lv in (reconstruct.sign_live(self.w.anchor, d), dict(d, mac="0" * 64), dict(d, mac=[])):
                x = reconstruct.reconcile(self.b, lv, self.w.anchor, self.NOW)
                json.dumps(x)                                                    # report stays serializable
                self.assertTrue(all(len(i["id"]) <= 16 for i in x["ignored_events"]))
                if lv["mac"] in ("0" * 64, []):
                    self.assertEqual((x["live_status"], x["uncertain_approvals"]), ("UNTRUSTED_IGNORED", {}))
        for raw in self.JSON_VALUES:
            self.assertEqual(reconstruct.reconcile(self.b, raw, self.w.anchor, self.NOW)["live_status"],
                             "NOT_PROVIDED" if raw is None else "UNTRUSTED_IGNORED")

    def test_v2_duplicate_repository_names_rejected(self):
        for second_ref, reverse in (("1111111", False), ("1111111", True), ("2222222", False)):   # conflicting both orders, identical
            s = S.base_state()
            s["repositories"][0]["ref"] = "2222222"
            s["repositories"].append({"name": "example-repo", "ref": second_ref})
            if reverse:
                s["repositories"].reverse()
            with self.subTest(second_ref=second_ref, reverse=reverse):
                with self.assertRaisesRegex(reconstruct.StateError, "DUPLICATE_REPOSITORIES_NAME"):
                    reconstruct.parse_state(json.dumps(s).encode(), S.SCOPE)
        ok = S.base_state()
        ok["repositories"].append({"name": "other-repo", "ref": "1111111"})
        self.assertEqual(len(reconstruct.parse_state(json.dumps(ok).encode(), S.SCOPE)["repositories"]), 2)

    def test_v2_every_identity_collection_rejects_duplicates(self):
        for field, key in (("tasks", "id"), ("approvals", "id"), ("repositories", "name"), ("facts", "id"), ("facts", "key"), ("unknowns", "key")):
            s = S.base_state()
            s[field].append(dict(s[field][0]))
            if field == "facts" and key == "key":
                s[field][-1]["id"] = "F-099"
            elif field == "facts":
                s[field][-1]["key"] = "another_key"
            with self.subTest(field=field, key=key):
                with self.assertRaisesRegex(reconstruct.StateError, f"DUPLICATE_{field.upper()}_{key.upper()}"):
                    reconstruct.parse_state(json.dumps(s).encode(), S.SCOPE)

    def test_v2_endorsed_checkpoint_with_duplicate_repository_holds_in_cli(self):
        w = S.World(tempfile.mkdtemp(dir=self.dir))
        s = S.base_state()
        s["repositories"].append({"name": "example-repo", "ref": "2222222"})
        w.publish(1, s)                                     # stored and owner-endorsed, but unusable
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(["recover", "--store", f"primary={w.stores['primary'].root}", "--store", f"secondary={w.stores['secondary'].root}",
                             "--anchor", str(w.anchor_path), "--scope", S.SCOPE, "--now", "2030-01-10T12:30:00Z"])
        doc = json.loads(buf.getvalue())
        self.assertEqual((code, doc["recovery"]["status"], doc["recovery"]["reasons"][-1], "briefing" in doc),
                         (3, "HOLD", "STATE_UNUSABLE:DUPLICATE_REPOSITORIES_NAME", False))


class SixthReviewRegressionTests(Base):
    """v0.1.5 review: a directory or FIFO in place of a stored file crashed or hung recovery despite an intact second copy."""

    def setUp(self):
        super().setUp()
        self.pub = self.w.publish(1, S.base_state())
        self.sha = self.pub["manifest"]["artifacts"][0]["sha256"]

    def spoil(self, custodian, what, how):
        path = {"manifest": self.w.manifest_path(custodian, 1), "object": self.w.object_path(custodian, self.sha),
                "listing": self.w.manifest_path(custodian, 1).parent, "scope": self.w.manifest_path(custodian, 1).parent.parent}[what]
        shutil.rmtree(path) if path.is_dir() else path.unlink()
        {"dir": os.mkdir, "fifo": os.mkfifo, "file": lambda p: Path(p).write_text("x")}[how](path)

    def recover(self):
        return recovery.recover(self.w.views(), self.w.anchor, S.SCOPE)

    CASES = (("manifest", "dir"), ("manifest", "fifo"), ("object", "dir"), ("object", "fifo"),
             ("listing", "file"), ("listing", "fifo"), ("scope", "file"), ("scope", "fifo"))

    def test_w1_special_entry_in_one_custodian_recovers_from_the_other(self):
        for what, how in self.CASES:
            self.tearDown()     # release the previous case's temporary directory before a fresh setUp
            self.setUp()
            self.spoil("primary", what, how)
            with self.subTest(what=what, how=how):
                r = self.recover()
                self.assertEqual((r["status"], r["head"]["custodians"], r["reasons"]), ("DEGRADED", ["secondary"], ["SINGLE_VERIFIED_COPY"]))

    def test_w1_special_entry_in_both_custodians_holds(self):
        for what, how in self.CASES:
            self.tearDown()     # release the previous case's temporary directory before a fresh setUp
            self.setUp()
            self.spoil("primary", what, how)
            self.spoil("secondary", what, how)
            with self.subTest(what=what, how=how):
                r = self.recover()
                self.assertEqual((r["status"], r["head"]), ("HOLD", None))

    def test_w1_reads_and_listing_report_codes(self):
        s = self.w.stores["primary"]
        self.assertEqual(self.pub["manifest"], json.loads(s.get_manifest(S.SCOPE, "checkpoint", 1)))    # regular-file control
        self.spoil("primary", "manifest", "fifo")
        self.assertEqual(self.code(s.get_manifest, S.SCOPE, "checkpoint", 1), "NOT_REGULAR")
        self.assertEqual(s.listing(S.SCOPE, "checkpoint"), {"versions": [], "incomplete": [],
                                                            "refused": [{"entry": "v000001.json", "reason": "NOT_REGULAR"}]})
        self.spoil("primary", "object", "dir")
        self.assertEqual(self.code(s.get_object, S.SCOPE, self.sha), "NOT_REGULAR")
        os.mkdir(self.w.manifest_path("primary", 2).with_name("v000002.json.partial"))
        self.assertEqual(s.listing(S.SCOPE, "checkpoint")["incomplete"], [])
        self.spoil("primary", "listing", "fifo")
        self.assertEqual(self.code(s.listing, S.SCOPE, "checkpoint"), "NOT_A_DIRECTORY")
        self.assertEqual(self.code(s.put_manifest, S.SCOPE, "checkpoint", 3, b"{}"), "NOT_A_DIRECTORY")

    def test_w1_fifo_does_not_hang_a_separate_process(self):
        self.spoil("primary", "manifest", "fifo")
        self.spoil("primary", "object", "fifo")
        boot = f"import sys; sys.path.insert(0, {str(ROOT)!r}); from continuity.cli import main; sys.exit(main(sys.argv[1:]))"
        r = subprocess.run([sys.executable, "-I", "-c", boot, "recover", "--store", f"primary={self.w.stores['primary'].root}",
                            "--store", f"secondary={self.w.stores['secondary'].root}", "--anchor", str(self.w.anchor_path),
                            "--scope", S.SCOPE, "--now", "2030-01-10T12:30:00Z"], capture_output=True, text=True, timeout=20)
        doc = json.loads(r.stdout)
        self.assertEqual((r.returncode, doc["recovery"]["status"], doc["recovery"]["head"]["custodians"]), (0, "DEGRADED", ["secondary"]))

    def test_w2_anchor_and_live_file_special_entries(self):
        for how in ("dir", "fifo"):
            p = self.dir / f"anchor-{how}"
            (os.mkdir if how == "dir" else os.mkfifo)(p)
            with self.subTest(how=how):
                with self.assertRaises(AnchorError) as cm:
                    TrustAnchor.load(p)
                self.assertEqual((cm.exception.code, str(cm.exception)), ("ANCHOR_UNREADABLE", "ANCHOR_UNREADABLE: NOT_REGULAR"))
        self.assertEqual(TrustAnchor.load(self.w.anchor_path).owner, "owner")                           # regular-file control
        fifo = self.dir / "live-fifo"
        os.mkfifo(fifo)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli.main(["recover", "--store", f"primary={self.w.stores['primary'].root}", "--store", f"secondary={self.w.stores['secondary'].root}",
                      "--anchor", str(self.w.anchor_path), "--scope", S.SCOPE, "--now", "2030-01-10T12:30:00Z", "--live", str(fifo)])
        self.assertEqual(json.loads(buf.getvalue())["reconciliation"]["live_status"], "UNTRUSTED_IGNORED")


class CliTests(Base):
    def run_cli(self, *extra):
        buf = io.StringIO()
        args = ["recover", "--store", f"primary={self.w.stores['primary'].root}", "--store",
                f"secondary={self.w.stores['secondary'].root}", "--anchor", str(self.w.anchor_path),
                "--scope", S.SCOPE, "--now", "2030-01-11T10:00:00Z", *extra]
        with contextlib.redirect_stdout(buf):
            code = cli.main(args)
        return code, json.loads(buf.getvalue())

    def test_recover_and_hold(self):
        self.two()
        code, doc = self.run_cli("--ask", "license")
        self.assertEqual((code, doc["recovery"]["status"], doc["answers"][0]["answer"][:10]), (0, "RECOVERED", "Apache-2.0"))
        for c in S.CUSTODIANS:
            self.w.manifest_path(c, 2).unlink()
        code, doc = self.run_cli()
        self.assertEqual((code, doc["recovery"]["reasons"]), (3, ["ENDORSED_HEAD_UNAVAILABLE:v2"]))

    def test_reader_never_creates_missing_store_and_refuses_symlink_root(self):
        self.two()
        missing = self.dir / "nowhere"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(["recover", "--store", f"primary={missing}", "--store", f"secondary={self.w.stores['secondary'].root}",
                             "--anchor", str(self.w.anchor_path), "--scope", S.SCOPE, "--now", "2030-01-11T10:00:00Z"])
        doc = json.loads(buf.getvalue())
        self.assertEqual((code, doc["recovery"]["status"], missing.exists()), (0, "DEGRADED", False))
        link = self.dir / "linkroot"
        link.symlink_to(self.w.stores["primary"].root)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(["recover", "--store", f"primary={link}", "--anchor", str(self.w.anchor_path),
                             "--scope", S.SCOPE, "--now", "2030-01-11T10:00:00Z"])
        self.assertEqual((code, json.loads(buf.getvalue())["reasons"]), (3, ["STORE_ROOT_REFUSED:primary:SYMLINK"]))

    def test_unreadable_live_file_is_untrusted(self):
        self.two()
        bad = self.dir / "live.json"
        bad.write_text("not json")
        code, doc = self.run_cli("--live", str(bad))
        self.assertEqual(doc["reconciliation"]["live_status"], "UNTRUSTED_IGNORED")


if __name__ == "__main__":
    unittest.main()
