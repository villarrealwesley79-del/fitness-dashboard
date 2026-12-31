"""The active workout preview must describe the exact sets Complete submits."""

from js_runtime import run_app_js


def test_per_exercise_selection_and_conflict_review_keep_the_live_workout():
    result = run_app_js(
        ["state", "updateWorkoutSubmissionSummary", "completeWorkout", "openSyncQueueModal"],
        """
const row = (index, weight, reps, checked) => {
  const fields = {
    'input[data-field="weight"]': { value: weight },
    'input[data-field="reps"]': { value: reps },
    'input[data-field="done"]': { checked },
    'input[data-field="rpe"]': { value: '7.5' },
    'input[data-field="notes"]': { value: ' steady ' },
  };
  return { dataset: { set: String(index) }, querySelector: (s) => fields[s] };
};
const rows = {
  '.set-row[data-ex="0"]': [row(0, '50', '10', false), row(1, '52.5', '8', true)],
  '.set-row[data-ex="1"]': [row(0, '', '10', false), row(1, '0', '8', false), row(2, '-5', '8', false)],
  '.set-row[data-ex="2"]': [row(0, '20', '0', true), row(1, '30', '6', false)],
};
const els = sandbox.elements;
els['active-workout-body'] = { querySelectorAll: (s) => rows[s] };
els['active-workout-status'] = {};
els['active-workout-summary'] = {};
els['btn-active-review-sync'] = { hidden: true };
els['modal-active'] = { hidden: false };
els['modal-sync-queue'] = { hidden: true };
const workout = e.state.activeWorkout = {
  id: 'test', focus: 'strength',
  exercises: [
    { exercise: 'Press', logged_sets: [{}, { rpe_observed: true }] },
    { exercise: 'Dips', logged_sets: [{}, {}, {}] },
    { exercise: 'Row', logged_sets: [{}, {}] },
  ],
  cardio: { completed: true },
};
function preview() {
  e.updateWorkoutSubmissionSummary();
  return els['active-workout-summary'].textContent;
}
const initial = preview();
const done = rows['.set-row[data-ex="1"]'][1].querySelector('input[data-field="done"]');
done.checked = true;
const partial = preview();
done.checked = false;
const final = preview();
let sent;
sandbox.__fitSet.saveActiveWorkoutDraft(() => {});
sandbox.__fitSet.toast(() => {});
sandbox.__fitSet.postCompleteWorkout(async (payload) => {
  sent = payload;
  return { ok: false, status: 409, syncStatus: 'conflicted' };
});
await e.completeWorkout();
e.openSyncQueueModal();
process.stdout.write(JSON.stringify({
  initial, partial, final,
  submitted: sent.exercises.map((ex) => [ex.machine, ex.sets.map((s) => [s.weight_lbs, s.reps, s.rpe_observed])]),
  cardio: sent.cardio.completed,
  reviewAvailable: !els['btn-active-review-sync'].hidden,
  reviewing: !els['modal-sync-queue'].hidden,
  workoutKept: !els['modal-active'].hidden && workout === e.state.activeWorkout,
}));
""",
        mocks=["saveActiveWorkoutDraft", "toast", "postCompleteWorkout"],
    )

    assert result["initial"] == result["final"] == "Will save 3 sets · 1 checked + 2 unchecked + cardio"
    assert result["partial"] == "Will save 2 sets + cardio"
    assert result["submitted"] == [
        ["Press", [[52.5, 8, True]]],
        ["Dips", [[0, 10, False], [0, 8, False]]],
    ]
    assert result["cardio"]
    assert result["reviewAvailable"] and result["reviewing"] and result["workoutKept"]


def test_review_exit_preserves_a_matching_draft_or_finishes_a_synced_workout():
    result = run_app_js(
        ["discardQueueEntry", "syncSingleEntry", "state", "enqueueOfflineWorkout"],
        """
const storage = new Map();
sandbox.localStorage.getItem = k => storage.get(k) || null;
sandbox.localStorage.setItem = (k,v) => storage.set(k,v);
sandbox.localStorage.removeItem = k => storage.delete(k);
sandbox.confirm = () => true;
sandbox.elements['modal-active'] = {hidden:false};
sandbox.elements['modal-sync-queue'] = {hidden:false};
sandbox.elements['active-workout-status'] = {};
const draft = {id:'review', exercises:[], queuedForSyncReview:true, auth_scope:'user:test'};
e.state.activeWorkout = draft;
sandbox.__fitSet.currentActiveWorkoutDraftScope(() => 'user:test');
sandbox.__fitSet.postCompleteWorkout(async () => ({ok:true, syncStatus:'already_synced'}));
e.enqueueOfflineWorkout({id:'other'}, 'conflicted');
e.enqueueOfflineWorkout({id:draft.id}, 'conflicted');
e.discardQueueEntry('other');
const unrelated = draft.queuedForSyncReview;
e.discardQueueEntry(draft.id);
const saved = JSON.parse(storage.get('fit168:active-workout-draft:v1'));
const editable = !draft.queuedForSyncReview && !saved.workout.queuedForSyncReview;
draft.queuedForSyncReview = true;
e.enqueueOfflineWorkout({id:draft.id}, 'auth_required');
const synced = await e.syncSingleEntry(draft.id);
process.stdout.write(JSON.stringify({
 unrelated, editable, synced: synced.ok, closed: sandbox.elements['modal-active'].hidden,
 active:e.state.activeWorkout, queued:JSON.parse(storage.get('fit51:sync-queue:v1')),
}));
""",
        mocks=["currentActiveWorkoutDraftScope", "postCompleteWorkout"],
    )
    assert result == {"unrelated": True, "editable": True, "synced": True, "closed": True, "active": None, "queued": []}


def test_failed_queue_write_keeps_the_workout_open_and_never_reports_saved():
    result = run_app_js(
        ["completeWorkout", "state"],
        """
sandbox.localStorage.setItem = () => {throw new Error('quota full')};
sandbox.elements['active-workout-status'] = {};
sandbox.elements['modal-active'] = {hidden:false};
const active = e.state.activeWorkout = {id:'quota', exercises:[], focus:'Upper'};
sandbox.__fitSet.activeWorkoutSubmission(() => ({
  exercises:[{machine:'Row', sets:[{weight_lbs:12, reps:10}]}], totalSets:1, uncheckedSets:0
}));
sandbox.__fitSet.saveActiveWorkoutDraft(() => {});
sandbox.__fitSet.postCompleteWorkout(async () => ({ok:false, syncStatus:'pending'}));
await e.completeWorkout();
process.stdout.write(JSON.stringify([
  active === e.state.activeWorkout, sandbox.elements['modal-active'].hidden, active.saveState.variant,
  sandbox.elements['active-workout-status'].textContent,
]));
""",
        mocks=["activeWorkoutSubmission", "saveActiveWorkoutDraft", "postCompleteWorkout"],
    )
    assert result[:3] == [True, False, "err"]
    assert "Keep the workout open" in result[3]
