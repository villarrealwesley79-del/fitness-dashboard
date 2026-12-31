"""Receipt evidence and the editor have distinct responsibilities."""
from js_runtime import run_app_js


def test_unacknowledged_or_replayed_responses_cannot_earn_a_finish():
    results = run_app_js(
        ["postCompleteWorkout", "workoutReceipt"],
        """
const payload = {
  client_workout_id: 'one', id: 'one',
  exercises: [{machine:'Press', sets:[{weight_lbs:110, reps:6}]}],
};
const summary = {
  total_sets:1, total_volume:660, exercises_count:1, allChecked:true, uncheckedSets:0,
  firstAttempt:true, syncedHistory:true,
};
const best = {machine:'Press', previous_e1rm:120, e1rm:132};
const receipt = {total_sets:1, total_volume:660, exercises_count:1, records:[best]};
const saved = {status:'success', workout_id:'one', sync_status:'inserted', receipt};
const out = {};
async function check(label, override={}, editor={}, retried=false, pending=false) {
  sandbox.fetch = async () => {
    const res = new Response(JSON.stringify({...saved, ...override}), {status:200});
    res.fitnessSessionRetry = retried;
    return res;
  };
  sandbox.localStorage.getItem = () => pending ? JSON.stringify([{last_status:'pending'}]) : null;
  const answer = await e.postCompleteWorkout(payload);
  const detail = e.workoutReceipt({...summary, ...editor}, payload, answer);
  out[label] = [answer.syncStatus, !!detail.finished, detail.records.length];
}
await check('new');
await check('id missing', {workout_id:null});
await check('id mismatch', {workout_id:'two'});
await check('duplicate', {sync_status:'already_synced'});
await check('duplicate flag', {duplicate:true});
await check('missing receipt', {receipt:null});
await check('missing success', {status:null});
await check('volume mismatch', {receipt:{...receipt,total_volume:659}});
await check('count mismatch', {receipt:{...receipt,total_sets:2}});
await check('partial', {}, {allChecked:false});
await check('prefill', {}, {uncheckedSets:1});
await check('renewed session', {}, {}, true);
await check('resubmitted draft', {}, {firstAttempt:false});
await check('queue before', {}, {syncedHistory:false});
await check('queue during', {}, {}, false, true);
for (const [name,override] of Object.entries({
  'other lift':{machine:'Pull'}, tie:{previous_e1rm:132}, stale:{e1rm:151},
  'no baseline':{previous_e1rm:null}, 'invalid estimate':{e1rm:'132'}
})) await check(name,{receipt:{...receipt,records:[{...best,...override}]}});
process.stdout.write(JSON.stringify(out));
""",
    )
    assert results.pop("new") == ["inserted", True, 1]
    for key in ("id missing", "id mismatch"):
        assert results.pop(key) == ["pending", False, 0]
    assert results.pop("duplicate") == ["already_synced", False, 0]
    for key in ("queue before", "queue during", "other lift", "tie", "stale", "no baseline", "invalid estimate"):
        assert results.pop(key) == ["inserted", True, 0], key
    for key, state in results.items():
        assert state == ["inserted", False, 0], key


def test_queued_and_duplicate_totals_follow_history_rounding():
    assert run_app_js(
        ["workoutVolume"],
        "process.stdout.write(JSON.stringify([0, 152.49, 152.5, 152.51, 153.5].map(e.workoutVolume)));",
    ) == [0, 152, 152, 153, 154]
