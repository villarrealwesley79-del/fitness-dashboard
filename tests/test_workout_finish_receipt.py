"""Only a new, persisted workout can earn a comparison to prior logged sets."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from threading import Barrier

import pytest


class _Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        local = cls(2026, 4, 14, 17, 30)
        return local.astimezone(tz) if tz else local


def _lift(weight=100, reps=6, machine="Chest Press", **flags):
    return {"machine": machine, "sets": [{"weight_lbs": weight, "reps": reps, **flags}]}


def _payload(**overrides):
    return {
        "id": "lift-1",
        "client_workout_id": "lift-1",
        "date": "2026-04-14",
        "exercises": [_lift(110)],
        **overrides,
    }


@pytest.fixture
def fitness(isolated_app, monkeypatch, tmp_path):
    monkeypatch.setattr(isolated_app, "datetime", _Clock)
    monkeypatch.setattr(isolated_app, "WORKOUTS_FILE", str(tmp_path / "workouts.json"))
    monkeypatch.setattr(isolated_app, "CARDIO_FILE", str(tmp_path / "cardio.json"))
    monkeypatch.setattr(isolated_app, "WORKOUTS", [
        {"id": "previous", "date": "2026-04-10", "exercises": [_lift()]},
    ])
    monkeypatch.setattr(isolated_app, "COMPLETED_WORKOUTS", [])
    monkeypatch.setattr(isolated_app, "CARDIO_DATA", [])
    monkeypatch.setattr(isolated_app, "LAST_WORKOUT_RECOMMENDATION", {"id": "plan"})
    return isolated_app


def _insert(fitness, **overrides):
    result = fitness.app.test_client().post("/api/complete-workout", json=_payload(**overrides))
    assert result.status_code == 200
    body = result.get_json()
    assert body["sync_status"] == "inserted"
    return body["receipt"]


def test_receipt_matches_history_and_beats_the_lifetime_best_once(fitness):
    fitness.WORKOUTS.append({
        "id": "recent", "date": "2026-04-13",
        "exercises": [_lift(90), _lift(170, machine="Shoulder Press")],
    })
    press = _lift(110)
    press["sets"].extend(_lift(75, 8)["sets"])
    receipt = _insert(fitness, exercises=[press, _lift(25.25, 2, "Curl")])
    assert receipt == {
        "total_sets": 3,
        "total_volume": 1310,  # 1310.5 rounds to even in History
        "exercises_count": 2,
        "records": [{"machine": "Chest Press", "previous_e1rm": 120.0, "e1rm": 132.0}],
    }
    history = fitness.app.test_client().get("/api/history").get_json()["workouts"]
    saved = next(row for row in history if row["id"] == "lift-1")
    assert (saved["total_sets"], saved["total_volume"]) == (3, 1310)
    assert "receipt" not in json.loads(Path(fitness.WORKOUTS_FILE).read_text())[-1]


@pytest.mark.parametrize("exercises", [
    [_lift(180, machine="Incline Chest Press")],  # no previous result on this machine
    [_lift(90)], [_lift(100)], [_lift(100.01)],  # lower, equal, identical at a tenth
    [_lift(0)], [_lift(-100)], [_lift(200, 0)], [_lift(200, 6.5)],
    [_lift(200, done=False)], [_lift(200, completed=False)],
    [_lift("200")], [_lift(200, True)], [_lift(110), _lift(120)],
])
def test_no_first_tied_invalid_or_ambiguous_record(fitness, exercises):
    assert _insert(fitness, exercises=exercises)["records"] == []


@pytest.mark.parametrize("fields", [
    {"offline": True}, {"sync_source": "offline_queue"}, {"source": "offline_queue"},
    {"date": "2026-04-13"}, {"date": "2026-04-15"}, {"date": "bad"},
])
def test_queue_replay_and_other_dates_never_earn_a_record(fitness, fields):
    assert _insert(fitness, **fields)["records"] == []


def test_an_earlier_same_day_save_counts(fitness):
    fitness.WORKOUTS.append({
        "date": "2026-04-14", "created_at": "2026-04-14T17:29:59",
        "exercises": [_lift(105)],
    })
    assert _insert(fitness)["records"] == [
        {"machine": "Chest Press", "previous_e1rm": 126.0, "e1rm": 132.0},
    ]


@pytest.mark.parametrize("prior", [
    None, "legacy", {"exercises": None}, {"exercises": [None]},
    {"date": "2026-04-13", "exercises": [{"machine": "Chest Press", "sets": [None]}]},
    {"date": "2026-04-13", "exercises": [_lift("bad")]},
    {"date": "2026-04-13", "exercises": [_lift(10**400)]},
    {"date": "2026-04-13", "exercises": [_lift(float("nan"))]},
    {"date": "2026-04-13", "exercises": [_lift(0)]},
    {"date": "2026-04-13", "exercises": [_lift(90, done=False)]},
    {"date": "invalid", "exercises": [_lift(90)]},
    {"date": "2026-04-15", "exercises": [_lift(90)]},
    {"date": "2026-04-14", "exercises": [_lift(90)]},
    {"date": "2026-04-14", "created_at": "2026-04-14T17:30:00", "exercises": [_lift(90)]},
    {"date": "2026-04-14", "created_at": "2026-04-14T18:00:00", "exercises": [_lift(90)]},
])
def test_unreliable_history_cannot_block_the_save_or_lower_the_comparison(fitness, prior):
    fitness.WORKOUTS.append(prior)
    assert _insert(fitness)["records"] == []
    assert json.loads(Path(fitness.WORKOUTS_FILE).read_text())[-1]["id"] == "lift-1"


def test_duplicate_and_conflict_do_not_reissue_a_receipt(fitness):
    assert _insert(fitness)["records"]
    client = fitness.app.test_client()
    duplicate = client.post("/api/complete-workout", json=_payload()).get_json()
    assert duplicate["sync_status"] == "already_synced"
    assert "receipt" not in duplicate
    conflict = client.post("/api/complete-workout", json=_payload(exercises=[_lift(130)]))
    assert conflict.status_code == 409
    assert "receipt" not in conflict.get_json()
    assert len(fitness.COMPLETED_WORKOUTS) == 1


def test_concurrent_same_id_submissions_award_only_one_record(fitness, monkeypatch):
    ready = Barrier(2)
    metadata = fitness._workout_sync_metadata

    def prepare(*args):
        result = metadata(*args)
        ready.wait(timeout=5)  # both requests have finished validating the same payload
        return result

    def submit():
        return fitness.app.test_client().post("/api/complete-workout", json=_payload()).get_json()

    monkeypatch.setattr(fitness, "_workout_sync_metadata", prepare)
    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(submit) for _ in range(2)]
        responses = [request.result() for request in requests]
    assert sorted(body["sync_status"] for body in responses) == ["already_synced", "inserted"]
    assert sum(len(body.get("receipt", {}).get("records", [])) for body in responses) == 1
    assert len(fitness.COMPLETED_WORKOUTS) == 1
    assert [row["id"] for row in json.loads(Path(fitness.WORKOUTS_FILE).read_text())] == ["previous", "lift-1"]


def test_failed_atomic_workout_write_leaves_the_same_id_retryable(fitness, monkeypatch):
    target = Path(fitness.WORKOUTS_FILE)
    target.write_text(json.dumps(fitness.WORKOUTS))
    before = target.read_bytes()
    replace = fitness.os.replace

    def fail_workout_write(src, dst):
        if Path(dst) == target:
            raise OSError("synthetic write failure")
        return replace(src, dst)

    payload = _payload(cardio={"completed": True, "duration_minutes": 15})
    client = fitness.app.test_client()
    with monkeypatch.context() as patch:
        patch.setattr(fitness.os, "replace", fail_workout_write)
        failed = client.post("/api/complete-workout", json=payload)
    assert failed.status_code == 503
    assert failed.get_json()["error"]["details"]["sync_status"] == "pending"
    assert "receipt" not in failed.get_json()
    assert target.read_bytes() == before
    assert fitness.WORKOUTS == json.loads(before)
    assert fitness.COMPLETED_WORKOUTS == fitness.CARDIO_DATA == []
    assert fitness.LAST_WORKOUT_RECOMMENDATION == {"id": "plan"}

    retry = client.post("/api/complete-workout", json={**payload, "offline": True}).get_json()
    assert retry["sync_status"] == "inserted"
    assert retry["receipt"]["records"] == []
    assert [row["id"] for row in json.loads(target.read_text())] == ["previous", "lift-1"]
    assert len(fitness.COMPLETED_WORKOUTS) == len(fitness.CARDIO_DATA) == 1


@pytest.mark.parametrize("alias", ["Pectoral Fly", "Pec Fly ", "PEC FLY"])
def test_other_names_for_same_lift_cannot_hide_a_higher_result(fitness, alias):
    fitness.WORKOUTS.extend([
        {"date": "2026-04-10", "exercises": [_lift(120, machine=alias)]},
        {"date": "2026-04-11", "exercises": [_lift(100, machine="Pec Fly")]},
    ])
    receipt = _insert(fitness, exercises=[_lift(110, machine="Pec Fly"), _lift(110)])
    assert receipt["records"] == [
        {"machine": "Chest Press", "previous_e1rm": 120.0, "e1rm": 132.0},
    ]


def test_different_names_for_same_lift_in_one_save_are_ambiguous(fitness):
    fitness.WORKOUTS.append({"date": "2026-04-11", "exercises": [_lift(100, machine="Pec Fly")]})
    assert _insert(fitness, exercises=[_lift(110, machine="Pec Fly"), _lift(120, machine="Pectoral Fly")])["records"] == []
