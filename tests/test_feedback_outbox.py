import json
import stat
import threading
from pathlib import Path

from app.services.feedback_outbox import FeedbackOutbox


def _bundle(fid="fb_test"):
    return {"id": fid, "kind": "bug", "text": "something broke", "ts": 1}


def test_failed_delivery_stays_pending_with_backoff(tmp_path: Path):
    now = [1000]
    outbox = FeedbackOutbox(tmp_path, clock=lambda: now[0])
    path = outbox.save(_bundle())
    assert outbox.deliver(path, lambda _payload: False) is False
    state = outbox.state(path)
    assert state["status"] == "pending"
    assert state["attempts"] == 1
    assert state["next_retry_at"] == 1060
    assert stat.S_IMODE(tmp_path.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_due_retry_delivers_and_never_sends_delivery_metadata(tmp_path: Path):
    now = [1000]
    seen = []
    outbox = FeedbackOutbox(tmp_path, clock=lambda: now[0])
    path = outbox.save(_bundle())
    outbox.deliver(path, lambda _payload: False)
    now[0] = 1060
    result = outbox.retry_due(lambda payload: seen.append(payload) or True)
    assert result == {"attempted": 1, "delivered": 1}
    assert "_delivery" not in seen[0]
    assert outbox.state(path)["status"] == "delivered"
    assert outbox.retry_due(lambda _payload: (_ for _ in ()).throw(AssertionError("resent"))) == {
        "attempted": 0, "delivered": 0}


def test_retry_is_bounded_and_ignores_corrupt_files(tmp_path: Path):
    outbox = FeedbackOutbox(tmp_path, clock=lambda: 1000)
    for i in range(3):
        outbox.save(_bundle(f"fb_{i}"))
    (tmp_path / "fb_corrupt.json").write_text("not-json", encoding="utf-8")
    result = outbox.retry_due(lambda _payload: False, limit=2)
    assert result == {"attempted": 2, "delivered": 0}
    assert json.loads((tmp_path / "fb_2.json").read_text(encoding="utf-8"))["_delivery"]["attempts"] == 0


def test_concurrent_first_attempt_and_retry_do_not_double_send(tmp_path: Path):
    outbox = FeedbackOutbox(tmp_path, clock=lambda: 1000)
    path = outbox.save(_bundle())
    entered = threading.Event()
    release = threading.Event()
    calls = []

    def sender(_payload):
        calls.append(1)
        entered.set()
        release.wait(timeout=2)
        return True

    first = threading.Thread(target=outbox.deliver, args=(path, sender))
    first.start()
    assert entered.wait(timeout=1)
    retry = threading.Thread(target=outbox.retry_due, args=(sender,))
    retry.start()
    release.set()
    first.join(timeout=2)
    retry.join(timeout=2)
    assert calls == [1]
    assert outbox.state(path)["status"] == "delivered"


def test_legacy_feedback_is_copied_without_delete_or_overwrite(tmp_path: Path):
    legacy = tmp_path / "legacy"
    current = tmp_path / "current"
    legacy.mkdir()
    source = legacy / "fb_old.json"
    source.write_text(json.dumps(_bundle("fb_old")), encoding="utf-8")
    outbox = FeedbackOutbox(current)
    assert outbox.adopt_legacy(legacy) == 1
    assert source.exists()
    assert json.loads((current / source.name).read_text(encoding="utf-8"))["id"] == "fb_old"
    (current / source.name).write_text('{"id":"keep"}', encoding="utf-8")
    assert outbox.adopt_legacy(legacy) == 0
    assert json.loads((current / source.name).read_text(encoding="utf-8"))["id"] == "keep"


def test_purge_removes_only_delivered_items_outside_retention(tmp_path: Path):
    now = 10_000_000
    outbox = FeedbackOutbox(tmp_path, clock=lambda: now)
    old = outbox.save(_bundle("fb_old"))
    recent = outbox.save(_bundle("fb_recent"))
    pending = outbox.save(_bundle("fb_pending"))
    corrupt = tmp_path / "fb_corrupt.json"
    corrupt.write_text("not json", encoding="utf-8")

    old_doc = json.loads(old.read_text(encoding="utf-8"))
    old_doc["_delivery"] = {"status": "delivered", "delivered_at": now - 31 * 86400}
    old.write_text(json.dumps(old_doc), encoding="utf-8")
    recent_doc = json.loads(recent.read_text(encoding="utf-8"))
    recent_doc["_delivery"] = {"status": "delivered", "delivered_at": now - 2 * 86400}
    recent.write_text(json.dumps(recent_doc), encoding="utf-8")

    assert outbox.purge_delivered(30) == 1
    assert not old.exists()
    assert recent.exists()
    assert pending.exists()
    assert corrupt.exists()


def test_non_positive_retention_disables_purge(tmp_path: Path):
    outbox = FeedbackOutbox(tmp_path, clock=lambda: 10_000_000)
    path = outbox.save(_bundle("fb_keep"))
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["_delivery"] = {"status": "delivered", "delivered_at": 1}
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert outbox.purge_delivered(0) == 0
    assert path.exists()
