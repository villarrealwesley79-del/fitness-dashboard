import importlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from js_runtime import run_app_js


ROOT = Path(__file__).resolve().parents[1]


def test_retry_chips_are_hidden_accessible_buttons():
    template = (ROOT / "templates" / "index.html").read_text()
    for chip_id in ("readiness-retry", "reco-retry", "insight-retry"):
        start = template.index(f'id="{chip_id}"')
        end = template.index(">", start)
        opening_tag = template[template.rfind("<", 0, start): end + 1]
        assert opening_tag.startswith("<button")
        assert " hidden" in opening_tag
        assert 'aria-live="polite"' in opening_tag


def test_retry_chip_css_is_defined():
    css = (ROOT / "static" / "css" / "style.css").read_text()
    block = css.split(".chip-retry {", 1)[1].split("}", 1)[0]
    assert "background:" in block
    assert "color:" in block
    assert "cursor: pointer" in block
    assert ".chip-retry:hover" in css
    assert ".chip-retry:focus-visible" in css


def test_dashboard_fetchers_pass_the_timeout_to_api_at_runtime():
    output = run_app_js(
        ["getDashboard", "getOuraStatus", "getOuraSleep", "getReco", "state"],
        """
const calls = [];
sandbox.__fitSet.api(async (path, opts) => { calls.push({ path, timeoutMs: opts.timeoutMs }); return {}; });
await e.getDashboard(true);
await e.getOuraStatus(true);
await e.getOuraSleep(true);
await e.getReco(true);
process.stdout.write(JSON.stringify(calls));
""",
        mocks=["api"],
    )
    assert [call["timeoutMs"] for call in output] == [30000, 30000, 30000, 30000]
    assert [call["path"] for call in output] == [
        "/api/dashboard",
        "/api/wearables/today",
        "/api/sleep/summary",
        "/api/recommendation/smart",
    ]


def test_non_dashboard_fetchers_clear_caches_and_swallow_api_failures():
    output = run_app_js(
        ["getOuraStatus", "getOuraSleep", "getReco", "state"],
        """
Object.assign(e.state, {
  oura: { readiness: 80 }, ouraSleep: { score: 90 }, reco: { reasoning: 'cached' },
  ouraError: false, ouraSleepError: false, recoError: false,
});
sandbox.__fitSet.api(async () => { throw new Error('offline'); });
const values = await Promise.all([e.getOuraStatus(true), e.getOuraSleep(true), e.getReco(true)]);
process.stdout.write(JSON.stringify({
  values,
  caches: { oura: e.state.oura, sleep: e.state.ouraSleep, reco: e.state.reco },
  sentinels: { oura: e.state.ouraError, sleep: e.state.ouraSleepError, reco: e.state.recoError },
}));
""",
        mocks=["api"],
    )
    assert output == {
        "values": [None, None, None],
        "caches": {"oura": None, "sleep": None, "reco": None},
        "sentinels": {"oura": False, "sleep": False, "reco": False},
    }


def test_render_dashboard_resets_and_maps_dashboard_failure_to_reco_retry_state():
    output = run_app_js(
        ["renderDashboard", "state"],
        """
e.state.ouraError = true;
e.state.recoError = true;
e.state.ouraSleepError = true;
sandbox.__fitSet.paintDashboardFromState(() => {});
sandbox.__fitSet.paintReadinessTrendChart(() => {});
sandbox.__fitSet.paintVolumeChart(() => {});
sandbox.__fitSet.getDashboard(async () => { throw new Error('dashboard down'); });
sandbox.__fitSet.getOuraStatus(async () => ({ readiness: 82 }));
sandbox.__fitSet.getReco(async () => ({ recommendation: 'strength' }));
sandbox.__fitSet.getOuraSleep(async () => ({ score: 88 }));
sandbox.__fitSet.getOuraTrends(async () => null);
sandbox.__fitSet.getHistory(async () => null);
await e.renderDashboard();
process.stdout.write(JSON.stringify({ oura: e.state.ouraError, reco: e.state.recoError, sleep: e.state.ouraSleepError }));
""",
        mocks=[
            "paintDashboardFromState", "paintReadinessTrendChart", "paintVolumeChart",
            "getDashboard", "getOuraStatus", "getReco", "getOuraSleep", "getOuraTrends", "getHistory",
        ],
    )
    assert output == {"oura": False, "reco": True, "sleep": False}


def test_render_dashboard_clears_a_recovered_sentinel_while_other_failures_remain():
    output = run_app_js(
        ["renderDashboard", "state"],
        """
e.state.ouraError = true;
e.state.recoError = true;
e.state.ouraSleepError = true;
sandbox.__fitSet.paintDashboardFromState(() => {});
sandbox.__fitSet.paintReadinessTrendChart(() => {});
sandbox.__fitSet.paintVolumeChart(() => {});
sandbox.__fitSet.getDashboard(async () => ({ next_workout: null }));
sandbox.__fitSet.getOuraStatus(async () => ({ readiness: 82 }));
sandbox.__fitSet.getReco(async () => null);
sandbox.__fitSet.getOuraSleep(async () => null);
sandbox.__fitSet.getOuraTrends(async () => null);
sandbox.__fitSet.getHistory(async () => null);
await e.renderDashboard();
process.stdout.write(JSON.stringify({ oura: e.state.ouraError, reco: e.state.recoError, sleep: e.state.ouraSleepError }));
""",
        mocks=[
            "paintDashboardFromState", "paintReadinessTrendChart", "paintVolumeChart",
            "getDashboard", "getOuraStatus", "getReco", "getOuraSleep", "getOuraTrends", "getHistory",
        ],
    )
    assert output == {"oura": False, "reco": True, "sleep": True}


def test_render_dashboard_drops_a_late_failure_from_an_older_overlapping_render():
    output = run_app_js(
        ["renderDashboard", "state"],
        """
const deferred = () => { let resolve, reject; const promise = new Promise((ok, fail) => { resolve = ok; reject = fail; }); return { promise, resolve, reject }; };
const oldOura = deferred();
let renderCount = 0;
sandbox.__fitSet.paintDashboardFromState(() => {});
sandbox.__fitSet.paintReadinessTrendChart(() => {});
sandbox.__fitSet.paintVolumeChart(() => {});
sandbox.__fitSet.getDashboard(async () => ({ next_workout: null }));
sandbox.__fitSet.getOuraStatus(() => ++renderCount === 1 ? oldOura.promise : Promise.resolve({ readiness: 84 }));
sandbox.__fitSet.getReco(async () => null);
sandbox.__fitSet.getOuraSleep(async () => null);
sandbox.__fitSet.getOuraTrends(async () => null);
sandbox.__fitSet.getHistory(async () => null);
const oldRender = e.renderDashboard();
await Promise.resolve();
const currentRender = e.renderDashboard();
await currentRender;
oldOura.resolve(null);
await oldRender;
process.stdout.write(JSON.stringify({ oura: e.state.ouraError, renderCount }));
""",
        mocks=[
            "paintDashboardFromState", "paintReadinessTrendChart", "paintVolumeChart",
            "getDashboard", "getOuraStatus", "getReco", "getOuraSleep", "getOuraTrends", "getHistory",
        ],
    )
    assert output == {"oura": False, "renderCount": 2}


def test_paint_retry_chip_wires_retry_and_updates_sentinel_after_failure():
    output = run_app_js(
        ["paintDashboardFromState", "state"],
        """
const readiness = { hidden: true, disabled: false };
const reco = { hidden: true, disabled: false };
const insight = { hidden: true, disabled: false };
sandbox.elements['readiness-retry'] = readiness;
sandbox.elements['reco-retry'] = reco;
sandbox.elements['insight-retry'] = insight;
e.state.ouraError = true;
e.state.recoError = true;
e.state.ouraSleepError = true;
sandbox.__fitSet.getOuraStatus(async () => null);
e.paintDashboardFromState();
const allWired = [readiness, reco, insight].every((chip) => !chip.hidden && typeof chip.onclick === 'function');
await readiness.onclick();
process.stdout.write(JSON.stringify({ hidden: readiness.hidden, disabled: readiness.disabled, error: e.state.ouraError, allWired }));
""",
        mocks=["getOuraStatus"],
    )
    assert output == {"hidden": False, "disabled": False, "error": True, "allWired": True}


def test_retry_success_clears_sentinel_and_repaints():
    output = run_app_js(
        ["paintRetryChip", "state"],
        """
const chip = { hidden: false, disabled: false };
sandbox.elements['reco-retry'] = chip;
let paints = 0;
sandbox.__fitSet.paintDashboardFromState(() => { paints += 1; });
e.state.recoError = true;
e.paintRetryChip('reco-retry', true, 'recoError', async () => {});
await chip.onclick();
process.stdout.write(JSON.stringify({ hidden: chip.hidden, disabled: chip.disabled, error: e.state.recoError, paints }));
""",
        mocks=["paintDashboardFromState"],
    )
    assert output == {"hidden": True, "disabled": False, "error": False, "paints": 1}


def test_same_render_retry_success_wins_over_original_pending_fetch_failure():
    output = run_app_js(
        ["renderDashboard", "paintRetryChip", "state"],
        """
const deferred = () => { let resolve, reject; const promise = new Promise((ok, fail) => { resolve = ok; reject = fail; }); return { promise, resolve, reject }; };
const originalOura = deferred();
sandbox.__fitSet.paintDashboardFromState(() => {});
sandbox.__fitSet.paintReadinessTrendChart(() => {});
sandbox.__fitSet.paintVolumeChart(() => {});
sandbox.__fitSet.getDashboard(async () => ({ next_workout: null }));
sandbox.__fitSet.getOuraStatus(() => originalOura.promise);
sandbox.__fitSet.getReco(async () => null);
sandbox.__fitSet.getOuraSleep(async () => null);
sandbox.__fitSet.getOuraTrends(async () => null);
sandbox.__fitSet.getHistory(async () => null);
const render = e.renderDashboard();
await Promise.resolve();
const chip = { hidden: false, disabled: false };
sandbox.elements['readiness-retry'] = chip;
e.state.ouraError = true;
e.paintRetryChip('readiness-retry', true, 'ouraError', async () => {});
await chip.onclick();
originalOura.resolve(null);
await render;
process.stdout.write(JSON.stringify({ error: e.state.ouraError, disabled: chip.disabled }));
""",
        mocks=[
            "paintDashboardFromState", "paintReadinessTrendChart", "paintVolumeChart",
            "getDashboard", "getOuraStatus", "getReco", "getOuraSleep", "getOuraTrends", "getHistory",
        ],
    )
    assert output == {"error": False, "disabled": False}


def test_stale_retry_completion_cannot_mutate_state_after_newer_dashboard_render():
    output = run_app_js(
        ["renderDashboard", "paintRetryChip", "state"],
        """
const deferred = () => { let resolve, reject; const promise = new Promise((ok, fail) => { resolve = ok; reject = fail; }); return { promise, resolve, reject }; };
const oldRetry = deferred();
const chip = { hidden: false, disabled: false };
sandbox.elements['reco-retry'] = chip;
let paints = 0;
sandbox.__fitSet.paintDashboardFromState(() => { paints += 1; });
sandbox.__fitSet.paintReadinessTrendChart(() => {});
sandbox.__fitSet.paintVolumeChart(() => {});
sandbox.__fitSet.getDashboard(async () => ({ next_workout: null }));
sandbox.__fitSet.getOuraStatus(async () => ({}));
sandbox.__fitSet.getReco(async () => ({}));
sandbox.__fitSet.getOuraSleep(async () => ({}));
sandbox.__fitSet.getOuraTrends(async () => null);
sandbox.__fitSet.getHistory(async () => null);
e.state.recoError = true;
e.paintRetryChip('reco-retry', true, 'recoError', () => oldRetry.promise);
const staleClick = chip.onclick();
await Promise.resolve();
await e.renderDashboard();
const afterNewRender = { error: e.state.recoError, paints };
oldRetry.reject(new Error('obsolete retry failed'));
await staleClick;
process.stdout.write(JSON.stringify({
  afterNewRender,
  afterStaleCompletion: { error: e.state.recoError, paints },
}));
""",
        mocks=[
            "paintDashboardFromState", "paintReadinessTrendChart", "paintVolumeChart",
            "getDashboard", "getOuraStatus", "getReco", "getOuraSleep", "getOuraTrends", "getHistory",
        ],
    )
    assert output["afterStaleCompletion"] == output["afterNewRender"]
    assert output["afterStaleCompletion"] == {
        "error": False,
        "paints": 5,
    }


def test_next_workout_start_uses_cached_plan_when_fresh_load_fails():
    output = run_app_js(
        ["startWorkout", "state"],
        """
const plan = { focus: 'strength', exercises: [{ exercise: 'Squat' }] };
e.state.nextWorkout = plan;
sandbox.__fitSet.getNextWorkout(async () => { throw new Error('offline'); });
sandbox.__fitSet.confirmDiscardActiveWorkoutForStart(() => true);
let started = null;
sandbox.__fitSet.startActiveWorkoutFromRecommendation((value) => { started = value; });
sandbox.__fitSet.renderActiveWorkout(() => {});
sandbox.__fitSet.toast(() => {});
await e.startWorkout();
process.stdout.write(JSON.stringify(started));
""",
        mocks=["getNextWorkout", "confirmDiscardActiveWorkoutForStart", "startActiveWorkoutFromRecommendation", "renderActiveWorkout", "toast"],
    )
    assert output == {"focus": "strength", "exercises": [{"exercise": "Squat"}]}

# Use the IDs from the shipped Plan panel so a renamed or missing Retry button
# fails these scenarios in the same way it would fail in the browser.
_PLAN_SECTION = (ROOT / "templates" / "index.html").read_text().split('id="tab-workout"', 1)[1].split("</section>", 1)[0]
_PLAN_IDS = re.findall(r' id="([^"]+)"', _PLAN_SECTION)
_PLAN_DOM = "const planIds = " + json.dumps(_PLAN_IDS) + """;
const el = sandbox.elements;
function node() {
  return {
    textContent: '', hidden: true, children: [],
    appendChild(child) { this.children.push(child); },
    set innerHTML(value) { this.html = value; this.children = []; },
    get innerHTML() { return this.html; },
    querySelector() { return { addEventListener: (_, fn) => { this.swap = fn; } }; },
    focus() { document.activeElement = this; },
  };
}
planIds.forEach(id => { el[id] = node(); });
document.createElement = node;
e.state.currentTab = 'tab-workout';
const title = () => el['nw-title'].textContent;
const why = () => el['nw-why'].textContent;
const settleExplanation = () => new Promise(resolve => setTimeout(resolve, 0));
const retry = el['nw-retry'];
const list = el['nw-exercise-list'];
const actions = [el['btn-start-workout-2'], el['btn-adjust-plan-2']];
const blocked = () => actions.every(btn => btn.disabled && btn.hidden);
const staleDetailsCleared = () => !why() && !list.children.length && el['nw-cardio-card'].hidden
  && !el['nw-cardio-title'].textContent && !el['nw-cardio-meta'].textContent && !el['nw-cardio-why'].textContent;
const plan = {
  id: 'plan-a', focus: 'lower_body', estimated_minutes: 45,
  exercises: [{ exercise: 'Squat', muscle: 'quads', rpe_target: 6 }],
  cardio: { type: 'Bike', duration_minutes: 10, reason: 'Easy finish' },
};
"""


def test_next_workout_renders_plan_when_optional_copy_fetch_fails():
    output = run_app_js(
        ["renderNextWorkout", "state"],
        _PLAN_DOM + """
sandbox.__fitSet.getNextWorkout(async () => ({ focus: 'strength', goal_name: 'build_strength', estimated_minutes: 45, exercises: [] }));
sandbox.__fitSet.getReco(async () => { throw new Error('reco unavailable'); });
await e.renderNextWorkout();
await settleExplanation();
process.stdout.write(JSON.stringify({
  title: title(), duration: el['nw-duration'].textContent, rpe: el['nw-rpe'].textContent,
  why: why(), list: list.innerHTML, blocked: blocked(),
}));
""",
        mocks=["getNextWorkout", "getReco"],
    )
    assert output == {
        "title": "Strength",
        "duration": "45 min",
        "rpe": "RPE —",
        "why": "No explanation available.",
        "list": '<div class="empty">No strength exercises planned.</div>',
        "blocked": True,
    }


def test_next_workout_drops_late_optional_copy_from_an_older_render():
    output = run_app_js(
        ["renderNextWorkout", "state"],
        _PLAN_DOM + """
let resolveOld;
const oldReco = new Promise(resolve => { resolveOld = resolve; });
let calls = 0;
sandbox.__fitSet.getNextWorkout(async () => ++calls === 1 ? plan : {
  ...plan, focus: 'conditioning', rpe_range: { label: '6–7' },
  exercises: [...plan.exercises, { exercise: 'Leg Press', rpe_target: 7 }],
});
sandbox.__fitSet.getReco(() => calls === 1 ? oldReco : Promise.resolve({ reasoning: 'Current reasoning' }));
e.state.settings = { goal_details: { rpe_target: 10 } };
await e.renderNextWorkout();
await e.renderNextWorkout();
resolveOld({ reasoning: 'Stale reasoning' });
await settleExplanation();
process.stdout.write(JSON.stringify({ title: title(), why: why(), rpe: el['nw-rpe'].textContent }));
""",
        mocks=["getNextWorkout", "getReco"],
    )
    assert output == {"title": "Conditioning", "why": "Current reasoning", "rpe": "RPE 6–7"}


def test_plan_retry_after_offline_refresh_clears_stale_copy_and_restores_actions():
    output = run_app_js(
        ["renderNextWorkout", "state"],
        _PLAN_DOM + """
let respond = () => ({ next_workout: plan });
let swapped;
sandbox.__fitSet.openSwap((...args) => { swapped = args; });
sandbox.__fitSet.api(async path => path === '/api/next-workout' ? respond() : { reasoning: 'Ready for squats' });
await e.renderNextWorkout();
await settleExplanation();
const before = [title(), why(), el['nw-cardio-title'].textContent, list.children.length];
respond = () => { throw new Error('offline'); };
const refresh = e.renderNextWorkout();
const loading = [title(), blocked(), retry.hidden, staleDetailsCleared()];
await refresh;
const failed = [title(), el['nw-sub'].textContent, blocked(), retry.hidden, staleDetailsCleared()];
respond = () => ({ next_workout: { ...plan, id: 'plan-b', focus: 'strength', cardio: null } });
const retrying = retry.onclick();
const focused = document.activeElement === el['nw-title'];
await retrying;
list.children[0].swap();
const recovered = [title(), el['nw-rpe'].textContent, retry.hidden,
  actions.every(btn => !btn.hidden && !btn.disabled), el['nw-cardio-card'].hidden, swapped];
respond = () => ({ next_workout: null });
await e.renderNextWorkout();
const rest = [title(), blocked(), retry.hidden, staleDetailsCleared()];
process.stdout.write(JSON.stringify({ before, loading, failed, focused, recovered, rest }));
""",
        mocks=["api", "openSwap"],
    )
    assert output["before"] == ["Lower Body", "Ready for squats", "Bike", 1]
    assert output["loading"] == ["Loading workout…", True, True, True]
    assert output["failed"] == [
        "Couldn’t load your plan", "Your last plan may be out of date. Retry before starting.", True, False, True,
    ]
    assert output["focused"]
    assert output["recovered"] == ["Strength", "RPE 6", True, True, True, [0, "quads", "Squat"]]
    assert output["rest"] == ["Rest Day", True, True, True]


def test_failed_or_invalid_plan_is_retryable_without_a_cache_and_never_implies_rest():
    output = run_app_js(
        ["renderNextWorkout", "state"],
        _PLAN_DOM + """
const states = [];
for (const response of [new Error('offline'), {}, { next_workout: { exercises: [null] } }]) {
  sandbox.__fitSet.api(async () => {
    if (response instanceof Error) throw response;
    return response;
  });
  await e.renderNextWorkout();
  states.push([title(), el['nw-sub'].textContent, retry.hidden, blocked(), staleDetailsCleared()]);
}
process.stdout.write(JSON.stringify(states));
""",
        mocks=["api"],
    )
    assert output == [["Couldn’t load your plan", "Retry to check today’s workout.", False, True, True]] * 3


def test_plan_rejects_superseded_requests_and_mismatched_explanations():
    output = run_app_js(
        ["renderNextWorkout", "invalidateCaches", "state"],
        _PLAN_DOM + """
const pending = [];
sandbox.__fitSet.api(path => {
  if (path === '/api/next-workout') return new Promise((resolve, reject) => pending.push({ resolve, reject }));
  return Promise.resolve({ reasoning: 'Wrong plan', next_workout: { id: 'other-plan' } });
});
const earlier = e.renderNextWorkout();
const failed = e.renderNextWorkout();
const newest = e.renderNextWorkout();
pending[2].resolve({ next_workout: plan });
await newest;
pending[0].resolve({ next_workout: null });
pending[1].reject(new Error('offline'));
await Promise.all([earlier, failed]);
const active = [title(), why(), retry.hidden, list.children.length];
const obsolete = e.renderNextWorkout();
e.invalidateCaches();
pending[3].resolve({ next_workout: plan });
await obsolete;
process.stdout.write(JSON.stringify({ active, obsolete: [title(), retry.hidden, blocked()] }));
""",
        mocks=["api"],
    )
    assert output["active"] == ["Lower Body", "No explanation available.", True, 1]
    assert output["obsolete"] == ["Couldn’t load your plan", False, True]


def test_invalidate_caches_clears_dashboard_and_workout_state():
    output = run_app_js(
        ["invalidateCaches", "state"],
        """
Object.assign(e.state, { dashboard: {}, oura: {}, ouraSleep: {}, reco: {}, nextWorkout: {}, settings: {} });
e.invalidateCaches();
process.stdout.write(JSON.stringify({ dashboard: e.state.dashboard, reco: e.state.reco, nextWorkout: e.state.nextWorkout, settings: e.state.settings }));
""",
    )
    assert output == {"dashboard": None, "reco": None, "nextWorkout": None, "settings": None}


def test_api_timeout_uses_abort_controller_and_rejects_hung_requests():
    output = run_app_js(
        ["api"],
        """
let aborted = false;
sandbox.AbortController = class {
  constructor() { this.signal = { addEventListener: (_name, callback) => { this._abort = callback; } }; }
  abort() { this._abort(); }
};
sandbox.__fitSet.fetch((path, opts) => new Promise((resolve, reject) => {
  opts.signal.addEventListener('abort', () => { aborted = true; reject(new Error('aborted')); });
}));
let message = '';
try { await e.api('/api/dashboard', { timeoutMs: 1 }); } catch (error) { message = error.message; }
process.stdout.write(JSON.stringify({ aborted, message }));
""",
        mocks=["fetch"],
    )
    assert output["aborted"] is True
    assert output["message"] == "aborted"


def test_fit233_adaptation_release_assets_and_reload_contract():
    template = (ROOT / "templates" / "index.html").read_text()
    loader = (ROOT / "static" / "js" / "app-loader.js").read_text()
    sw = (ROOT / "static" / "js" / "sw.js").read_text()
    app_py = (ROOT / "app.py").read_text()
    auth_py = (ROOT / "auth.py").read_text()

    assert "app-loader.js?v=20261231-finish" in template
    assert "app.js?v=20261231-finish" in loader
    assert "fitness-dashboard-v20261231-finish" in sw
    assert "const STATIC_ASSETS" not in sw
    assert "cache.addAll" not in sw
    assert "caches.keys()" in sw
    assert "keys.map(key => caches.delete(key))" in sw
    assert "client.navigate(client.url)" not in sw
    assert "current_user.is_authenticated" in auth_py
    assert 'request.args.get("next")' in auth_py
    assert 'next_page.startswith("//")' in auth_py
    assert "@app.route('/gym-now')" in app_py
    assert "Cache-Control\": \"no-store\"" in app_py
    assert "\"Cache-Control\": \"no-store, max-age=0\"" in app_py
    assert "event.request.mode === 'navigate'" in sw
    assert "url.pathname.endsWith('.js')" in sw


def test_fit233_dashboard_shell_defers_heavy_bundle():
    template = (ROOT / "templates" / "index.html").read_text()
    loader = (ROOT / "static" / "js" / "app-loader.js").read_text()
    assert "app-loader.js?v=20261231-finish" in template
    assert '<script src="/static/js/app.js' not in template
    assert "document.addEventListener('DOMContentLoaded', loadAppBundle, { once: true });" in loader
    assert "window.addEventListener('load', loadAppBundle" not in loader
    assert "script.src = '/static/js/app.js?v=20261231-finish';" in loader
    assert "script.async = true;" in loader


def test_next_workout_endpoint_does_not_fetch_open_wearables(monkeypatch):
    module = importlib.import_module("app")
    module.app.config.update(TESTING=True, LOGIN_DISABLED=True)
    monkeypatch.setattr(module, "_missing_open_wearables_config", lambda: [])
    monkeypatch.setattr(
        module,
        "fetch_open_wearables_data",
        lambda: (_ for _ in ()).throw(AssertionError("Open Wearables fetch should not run")),
    )
    monkeypatch.setattr(module, "OPEN_WEARABLES_USER_ID", "test-user")
    monkeypatch.setattr(module, "LAST_WORKOUT_RECOMMENDATION", None)
    monkeypatch.setattr(module, "LAST_WORKOUT_RECOMMENDATION_FINGERPRINT", None)
    monkeypatch.setattr(module, "OPEN_WEARABLES_WORKOUT_MARKER_CACHE", None)

    response = module.app.test_client().get("/api/next-workout")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["next_workout"]["exercises"]
    assert payload["next_workout"]["auth_scope"].startswith("user:")


def test_open_wearables_marker_tolerates_timezone_sleep_events():
    module = importlib.import_module("app")
    payload = {
        "sleep": {
            "events": [{"end_time": datetime.now(timezone.utc).isoformat(), "duration_min": 480, "avg_hr": 60}]
        },
        "workouts": {"events": []},
        "activity_summary": {"summaries": []},
    }

    marker = module._store_open_wearables_recommendation_marker(payload)

    assert marker["sleep"]["duration_min"] == 480
    assert marker["sleep"]["recent"] is True


def test_next_workout_cache_invalidation_is_kept_in_backend_mutation_paths():
    app_py = (ROOT / "app.py").read_text()
    settings_body = app_py.split("def settings():", 1)[1].split("@app.route('/api/settings/equipment'", 1)[0]
    equipment_body = app_py.split("def settings_equipment():", 1)[1].split("@app.route('/api/exercises/alternatives/<muscle_group>')", 1)[0]
    assert "global LAST_WORKOUT_RECOMMENDATION" in settings_body
    assert "LAST_WORKOUT_RECOMMENDATION = None" in settings_body
    assert "global LAST_WORKOUT_RECOMMENDATION" in equipment_body
    assert "LAST_WORKOUT_RECOMMENDATION = None" in equipment_body
    for marker in ["def add_workout():", "def add_soreness():", "def add_cardio():", "def add_recovery():"]:
        body = app_py.split(marker, 1)[1].split("\n\n@app.route", 1)[0]
        assert "global LAST_WORKOUT_RECOMMENDATION" in body
        assert "LAST_WORKOUT_RECOMMENDATION = None" in body


def test_dashboard_release_assets_and_reload_contract_remain_stable():
    app_py = (ROOT / "app.py").read_text()
    auth_py = (ROOT / "auth.py").read_text()
    fingerprint_py = (ROOT / "workout_recommendation_fingerprint.py").read_text()
    template = (ROOT / "templates" / "index.html").read_text()
    loader = (ROOT / "static" / "js" / "app-loader.js").read_text()
    sw = (ROOT / "static" / "js" / "sw.js").read_text()
    assert "@app.route('/api/next-workout')" in app_py
    assert "def _current_workout_training_recommendation():" in app_py
    assert "def _workout_recommendation_fingerprint():" in app_py
    assert "workout_recommendation_fingerprint.build_fingerprint(" in app_py
    assert "day=today_s" in app_py
    assert "_preferred_facts(_FINGERPRINT_FACT_METRICS" in app_py
    assert "_open_wearables_workout_inputs_live()" in app_py
    assert "open_wearables_configured=_open_wearables_workout_inputs_live()" in app_py
    assert "def _open_wearables_recommendation_marker(refresh=False):" in app_py
    assert "open_wearables_marker=_open_wearables_recommendation_marker()" in app_py
    assert "include_open_wearables_readiness=False" in app_py
    assert "apple_health" not in app_py and "apple_health" not in fingerprint_py
    assert "healthkit_samples" not in app_py
    assert "training_recommendation=_current_workout_training_recommendation()" in app_py
    assert '"day": day' in fingerprint_py
    assert '"wearable_facts": [' in fingerprint_py and '"weather": {' in fingerprint_py
    assert '"open_wearables": {' in fingerprint_py and '"apple_health": {' not in fingerprint_py
    assert "app-loader.js?v=20261231-finish" in template
    assert "app.js?v=20261231-finish" in loader
    assert "fitness-dashboard-v20261231-finish" in sw
    assert "current_user.is_authenticated" in auth_py
    assert 'request.args.get("next")' in auth_py
    assert 'next_page.startswith("//")' in auth_py
    assert "@app.route('/gym-now')" in app_py
    assert '"Cache-Control": "no-store"' in app_py
    assert '"Cache-Control": "no-store, max-age=0"' in app_py
    assert "event.request.mode === 'navigate'" in sw
    assert "url.pathname.endsWith('.js')" in sw
    assert "caches.keys()" in sw
    assert "keys.map(key => caches.delete(key))" in sw
    assert "client.navigate(client.url)" not in sw


def test_service_worker_update_handoff_preserves_active_workout_progress():
    output = run_app_js(
        ["registerServiceWorker"],
        """
const calls = [];
let controllerChange;
let updateFound;
let workerStateChange;
let hasProgress = true;
const worker = {
  state: 'installing',
  postMessage(message) { calls.push(['worker-message', message.type]); },
  addEventListener(type, handler) { if (type === 'statechange') workerStateChange = handler; },
};
const registration = {
  waiting: { postMessage(message) { calls.push(['waiting-message', message.type]); } },
  installing: worker,
  addEventListener(type, handler) { if (type === 'updatefound') updateFound = handler; },
  update() { calls.push(['update']); return Promise.resolve(); },
};
sandbox.navigator.serviceWorker = {
  controller: {},
  addEventListener(type, handler) { if (type === 'controllerchange') controllerChange = handler; },
  register(path) { calls.push(['register', path]); return Promise.resolve(registration); },
};
sandbox.location.reload = () => calls.push(['reload']);
sandbox.__fitSet.activeWorkoutHasProgress(() => hasProgress);
sandbox.__fitSet.toast((message) => calls.push(['toast', message]));
e.registerServiceWorker();
await new Promise((resolve) => setTimeout(resolve, 0));
controllerChange();
hasProgress = false;
controllerChange();
controllerChange();
updateFound();
worker.state = 'installed';
workerStateChange();
process.stdout.write(JSON.stringify(calls));
""",
        mocks=["activeWorkoutHasProgress", "toast"],
    )
    assert output == [
        ["register", "/sw.js"],
        ["waiting-message", "SKIP_WAITING"],
        ["update"],
        ["toast", "Update ready after workout. Refresh when finished."],
        ["reload"],
        ["worker-message", "SKIP_WAITING"],
    ]


def test_dashboard_shell_loads_heavy_app_bundle_when_dom_is_ready():
    template = (ROOT / "templates" / "index.html").read_text()
    loader = (ROOT / "static" / "js" / "app-loader.js").read_text()
    assert "app-loader.js?v=20261231-finish" in template
    assert '<script src="/static/js/app.js' not in template
    assert "document.addEventListener('DOMContentLoaded', loadAppBundle, { once: true });" in loader
    assert "window.addEventListener('load', loadAppBundle" not in loader
    assert "script.src = '/static/js/app.js?v=20261231-finish';" in loader
    assert "script.async = true;" in loader
