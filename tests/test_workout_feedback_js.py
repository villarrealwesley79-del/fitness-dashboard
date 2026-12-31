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
  sandbox.localStorage.getItem = () => pending ? JSON.stringify([{client_workout_id:'prior',payload:{id:'prior'},last_status:'pending'}]) : null;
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


def test_unknown_local_queue_never_confirms_a_best_or_overwrites_waiting_data():
    result = run_app_js(
        ["loadSyncQueue", "enqueueOfflineWorkout", "removeQueueEntry", "flushSyncQueue",
         "renderSyncQueueModal", "workoutReceipt"],
        """
const payload = {
  client_workout_id:'fresh', id:'fresh',
  exercises:[{machine:'Press',sets:[{weight_lbs:110,reps:6}]}],
};
const best = {machine:'Press', previous_e1rm:120, e1rm:132};
const receipt = {total_sets:1, total_volume:660, exercises_count:1, records:[best]};
const result = {body:{status:'success', workout_id:'fresh', sync_status:'inserted', receipt}};
const base = {...receipt, firstAttempt:true, syncedHistory:true, allChecked:true, uncheckedSets:0};
const storage = sandbox.localStorage;
const log = [];
let writes = 0, requests = 0;
storage.setItem = () => { writes++; };
sandbox.fetch = () => { requests++; throw new Error('unexpected sync'); };
const host = sandbox.elements['sync-queue-list'] = {};
const banner = sandbox.elements['sync-banner'] = {hidden:true,classList:{add(){},toggle(){}}};
sandbox.elements['sync-banner-text'] = {};
for (const item of ['[','{}','','null','[null]','[{}]','blocked']) {
  storage.getItem = () => {
    if (item === 'blocked') throw new Error('blocked');
    return item;
  };
  const saved = e.workoutReceipt(base,payload,result);
  const added = e.enqueueOfflineWorkout(payload);
  const removed = e.removeQueueEntry('another');
  await e.flushSyncQueue();
  await e.renderSyncQueueModal();
  log.push([e.loadSyncQueue(), saved.finished, saved.records.length, added, removed,
            banner.hidden, host.textContent.includes('read')]);
}
const healthy = [null, '[]'].map(raw => {
  storage.getItem = () => raw;
  return [e.loadSyncQueue(),e.workoutReceipt(base,payload,result).records.length];
});
process.stdout.write(JSON.stringify({log,writes,requests,healthy}));
""",
    )
    assert result["log"] == [[None, True, 0, False, False, False, True]] * 7
    assert result["healthy"] == [[[], 1], [[], 1]]
    assert result["writes"] == result["requests"] == 0
