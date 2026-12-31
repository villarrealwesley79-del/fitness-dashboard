"""PER-1838. Keep the logged data, visual readout and in-progress draft in agreement."""

from datetime import date, timedelta

from js_runtime import run_app_js
from wearable_fact_store import WearableDailyFact, upsert_daily_facts


def test_readings_attribute_activity_independently_of_the_latest_sleep(isolated_app, monkeypatch):
    today = date.today()
    previous = today - timedelta(days=2)
    monkeypatch.setattr(isolated_app, "_refresh_wearable_facts", lambda **kwargs: False)
    facts = []
    for day, provider, key, value in [
        (today, "oura", "sleep_duration", 450),
        (today, "oura", "heart_rate_variability", 51),
        (today, "whoop", "active_calories", 0),
        (previous, "apple", "steps", 6500),
    ]:
        facts.append(WearableDailyFact(
            str(day), provider, provider, key, value, source_provider=provider,
            source_system="open_wearables", observed_at=f"{day}T06:00:00Z", freshness="fresh",
        ))
    upsert_daily_facts(isolated_app.WEARABLE_FACTS_DB_FILE, facts, profile_key=isolated_app._open_wearables_profile_key())
    data = isolated_app.app.test_client().get("/api/wearables/today").get_json()
    assert (data["steps"], data["active_calories"], data["hrv"]) == (6500, 0, 51)
    sources = data["metric_sources"]
    assert sources["steps"]["date"] == str(previous)
    assert sources["steps"]["provider"] == "apple"
    assert sources["active_calories"]["date"] == str(today)
    assert sources["sleep"]["provider"] == sources["hrv"]["provider"] == "oura"
    assert "resting_hr" not in sources
    assert all(set(row) == {"provider", "via", "date", "observed_at", "freshness"} for row in sources.values())


def test_older_activity_is_dated_not_filled_and_both_providers_receive_credit():
    result = run_app_js(
        ["setMeter", "signalRows", "state", "today"],
        """
const el = sandbox.elements;
for (const key of ['steps','cal']) {
  el[key + '-meter'] = {max: key === 'steps' ? 10000 : 800};
  el['glance-' + key] = {};
  el['glance-' + key + '-goal'] = {};
}
e.state.oura = { metric_sources: { steps:{date:'2024-09-07'}, active_calories:{date:e.today()} } };
e.setMeter('steps', 6400);
e.setMeter('cal', 0);
const rows = e.signalRows({ recovery: {
    provider: 'oura', fields_used: ['hrv_trend'],
    guard_source: {provider: 'whoop', date:'2024-09-09', freshness:'fresh', fields_used:['recovery_score']}
}}, {});
process.stdout.write(JSON.stringify({
  old: el['steps-meter'].hidden, label:el['glance-steps-goal'].textContent,
  zero: [el['cal-meter'].hidden, el['glance-cal'].textContent],
  sources: rows.map(r=>[r.fact.provider,r.label,r.fact.date]),
}));
""",
    )
    assert result == {
        "old": True, "label": "Sep 7", "zero": [False, "0"],
        "sources": [["oura", "HRV trend", None], ["whoop", "recovery score", "2024-09-09"]],
    }


def test_plan_explanation_does_not_replace_another_sessions_guidance():
    result = run_app_js(
        ["getReco", "state"],
        """
e.state.reco = {next_workout: {id:'old'}};
sandbox.__fitSet.api(async () => ({next_workout: {id:'new'}}));
const fetched = await e.getReco(true, false);
process.stdout.write(JSON.stringify([fetched.next_workout.id, e.state.reco.next_workout.id]));
""",
        mocks=["api"],
    )
    assert result == ["new", "old"]


def test_confidence_and_muscle_readiness_require_evidence():
    result = run_app_js(
        ["paintDashboardFromState", "state", "hasMuscleRecord"],
        """
const label = sandbox.elements['reco-confidence'] = {};
e.state.oura = {readiness: 92};
const confidence = ['low','medium','high',null].map(level=>{
    e.state.reco={confidence_level: level};
    e.paintDashboardFromState();
    return label.textContent;
});
const record = e.hasMuscleRecord;
process.stdout.write(JSON.stringify({confidence, assessed: [
  record({weekly_sets:0,last_trained:null,fatigue_level:'recovered',readiness:10}),
  record({weekly_sets:0,last_trained:null,fatigue_level:'severe'}),
  record({weekly_sets:4,last_trained:'2024-09-07',fatigue_level:'recovered'}),
]}));
""",
    )
    assert result["confidence"] == ["Low confidence", "Medium confidence", "High confidence", ""]
    assert result["assessed"] == [False, True, True]
