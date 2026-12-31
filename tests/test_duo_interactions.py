"""Runtime regressions for the Duo chart and animated range selectors."""

import pytest

from js_runtime import run_app_js


def test_sleep_ribbon_preserves_calendar_gaps_across_dst_and_drops_unusable_values():
    out = run_app_js(
        ["sleepWeek", "sleepTrace"],
        """
const week = e.sleepWeek({
  end_date: '2026-03-10',
  data_quality: { status: 'inconsistent', excluded_dates: ['2026-03-05'], observed_at: '2026-03-10' },
  trend_data: [
    {date:'2026-03-03', duration_min:420}, {date:'2026-03-04', duration_min:430},
    {date:'2026-03-05', duration_min:460}, {date:'2026-03-06', duration_min:480},
    {date:'2026-03-07', duration_min:470}, {date:'2026-03-08', duration_min:430},
    {date:'2026-03-08', duration_min:350}, {date:'2026-03-10', duration_min:300},
  ],
});
const invalid = e.sleepWeek({
  end_date: '2027-01-02',
  trend_data: [null, 0, 32, '377', NaN, Infinity, 1480].map((duration_min, i) => ({
    date: new Date(Date.UTC(2026, 11, 27+i)).toISOString().slice(0,10), duration_min
  })),
});
const badDay = e.sleepWeek({end_date:'2026-02-30', trend_data:[]});
const {line,fill} = e.sleepTrace(week.map(v => v.minutes));
process.stdout.write(JSON.stringify({week, invalid, badDay, line, fill}));
""",
    )
    assert [day["date"] for day in out["week"]] == [f"2026-03-{i:02}" for i in range(4, 11)]
    assert [day["minutes"] for day in out["week"]] == [430, None, 480, 470, None, None, None]
    assert out["invalid"][0]["date"] == "2026-12-27"
    assert all(day["minutes"] is None for day in out["invalid"])
    assert out["badDay"] == []
    assert out["line"].count("M") == 2
    assert out["line"].count("C") == 1
    assert out["fill"].count("Z") == 2


@pytest.mark.parametrize("tab", ["history", "stats"])
def test_old_range_cannot_repaint_new_range_or_poison_the_cache(tab):
    output = run_app_js(
        ["renderHistory", "renderStats", "invalidateCaches", "state"],
        "const tab = " + repr(tab) + ";\n" + """
const els = sandbox.elements;
sandbox.document.getElementById = id => els[id] ||= {
    textContent: '', hidden: false, replaceChildren() {}, appendChild() {},
};
const pending = [];
sandbox.__fitSet.api(path => path === '/api/history-all'
    ? new Promise((resolve, reject) => pending.push({resolve, reject}))
    : Promise.resolve({workouts: []}));
sandbox.__fitSet.getInsights(async () => ({}));
sandbox.__fitSet.renderMuscleRecovery(async () => {});
sandbox.__fitSet.donutChart(() => {});
sandbox.__fitSet.barChart(() => {});
sandbox.__fitSet.lineChart(() => {});
sandbox.__fitSet.setChartTakeaway(() => {});
const render = tab === 'history' ? e.renderHistory : e.renderStats;
const count = tab === 'history' ? 'history-count' : 'stats-workouts';
const slow = render();
e.state.ranges[tab] = 7;
const retry = render();
const newest = render();
pending[2].resolve({workouts: [], id: 'latest'});
await newest;
const current = els[count].textContent;
pending[0].resolve({workouts: [], id: 'stale'});
pending[1].reject(new Error('old request failed'));
await Promise.all([slow,retry]);
const result = {current, count:els[count].textContent, id:e.state.history.id,
    label:els['history-freq-sub']?.textContent, error:els['stats-range-error']?.hidden === false
        || els['chart-history-freq']?.innerHTML?.includes('Could not load') || false};
e.invalidateCaches();
result.cleared = !e.state.history && !e.state.open_wearables_workouts;
process.stdout.write(JSON.stringify(result));
""",
        mocks=["api", "getInsights", "renderMuscleRecovery", "donutChart", "barChart", "lineChart", "setChartTakeaway"],
    )
    assert output["id"] == "latest"
    assert output["current"] == output["count"]
    assert not output["error"]
    assert output["cleared"]
    if tab == "history":
        assert output["label"] == "Last 7 days"


def test_incomplete_save_reply_never_retires_a_queued_workout():
    out = run_app_js(
        ["state", "enqueueOfflineWorkout", "syncSingleEntry", "loadSyncQueue"],
        """
const store = new Map(), refreshes = [], sent = [];
sandbox.localStorage.getItem = key => store.get(key) || null;
sandbox.localStorage.setItem = (key, value) => store.set(key, value);
sandbox.__fitSet.loadTab(tab => refreshes.push(tab));
e.state.currentTab = 'tab-stats';
const replies = [
  '<html>login</html>', '{}',
  JSON.stringify({status: 'error', sync_status: 'inserted'}),
  JSON.stringify({workout_id: 'other-id', sync_status: 'inserted'}),
  JSON.stringify({status: 'success', workout_id: 'same-id', sync_status: 'already_synced'}),
];
sandbox.fetch = async (url, options) => {
  sent.push(JSON.parse(options.body).client_workout_id);
  return new Response(replies.shift(), {status: 200});
};
const id = e.enqueueOfflineWorkout({id: 'same-id'});
const results = [];
while (replies.length) {
  const result = await e.syncSingleEntry(id);
  results.push([result.ok, result.status, e.loadSyncQueue().length]);
}
process.stdout.write(JSON.stringify({results, sent, refreshes}));
""",
        mocks=["loadTab"],
    )
    assert out["results"] == [[False, "pending", 1]] * 4 + [[True, "already_synced", 0]]
    assert out["sent"] == ["same-id"] * 5
    assert out["refreshes"] == ["tab-stats"]


def test_stale_stats_responses_cannot_hide_current_recovery_or_reset_insights():
    out = run_app_js(
        ["state", "renderMuscleRecovery", "getInsights", "startFetch"],
        """
const pending = [];
sandbox.__fitSet.api(() => new Promise((resolve, reject) => pending.push({resolve, reject})));
const el = sandbox.elements;
el['muscle-recovery-groups'] = {hidden:false, appendChild() {}};
el['muscle-recovery-empty'] = {hidden:true};
const stale = e.renderMuscleRecovery(e.startFetch('statsView'));
const current = e.startFetch('statsView');
const fresh = e.renderMuscleRecovery(current);
pending[1].resolve({synthetic: {weekly_sets:1}});
await fresh;
pending[0].reject(new Error('old response'));
await stale;
const early = e.getInsights();
const later = e.getInsights();
pending[3].resolve({id: 'new'});
await later;
pending[2].resolve({id: 'old'});
await early;
process.stdout.write(JSON.stringify({
  hidden: el['muscle-recovery-groups'].hidden, empty: el['muscle-recovery-empty'].hidden,
  recovery: e.state.muscleFatigue, insight:e.state.insights.id,
}));
""",
        mocks=["api"],
    )
    assert out == {"hidden": False, "empty": True, "recovery": {"synthetic": {"weekly_sets": 1}}, "insight": "new"}


@pytest.mark.parametrize("tab", ["history", "stats"])
def test_wearable_outage_and_missing_list_are_distinct_from_empty(tab):
    output = run_app_js(
        ["renderHistory", "renderStats", "state"],
        "const tab = " + repr(tab) + ";\n" + """
const els = sandbox.elements;
sandbox.document.getElementById = id => els[id] ||= {
  textContent: '', hidden: true, appendChild() {}, replaceChildren() {},
};
let requests = 0;
sandbox.__fitSet.api(async path => {
  if (path === '/api/history-all') return {workouts: []};
  if (path !== '/api/open-wearables/workouts') throw Error('unexpected path');
  if (++requests === 1) throw Error('offline');
  return requests === 2 ? {} : {workouts: []};
});
sandbox.__fitSet.getInsights(async () => ({}));
sandbox.__fitSet.renderMuscleRecovery(async () => {});
sandbox.__fitSet.donutChart(() => {});
sandbox.__fitSet.barChart(() => {});
sandbox.__fitSet.lineChart(() => {});
sandbox.__fitSet.setChartTakeaway(() => {});
const render = tab === 'history' ? e.renderHistory : e.renderStats;
const partial = [];
for (let i = 0; i < 4; i++) {
  await render();
  partial.push(!els[tab + '-partial'].hidden);
}
process.stdout.write(JSON.stringify({requests, partial}));
""",
        mocks=["api", "getInsights", "renderMuscleRecovery", "donutChart", "barChart", "lineChart", "setChartTakeaway"],
    )
    assert output == {"requests": 3, "partial": [True, True, False, False]}
