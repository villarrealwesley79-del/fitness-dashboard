import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "docs" / "qa" / "fit-306-active-workout" / "states.json"
RUNBOOK = ROOT / "docs" / "qa" / "fit-306-active-workout" / "README.md"
PLAYWRIGHT_CLI_VERSION = "0.1.17"


REQUIRED_STATES = {
    "recovered-draft", "dirty-close", "swap", "adjust", "delete-remove",
    "set-completion", "cardio-completion", "save-error", "queued",
    "conflicted", "saved", "empty", "blocked", "warning",
}


def _playwright_cli() -> list[str]:
    npx = shutil.which("npx")
    assert npx, "FIT-306 browser QA requires npx"
    return [npx, "--yes", "--package", f"@playwright/cli@{PLAYWRIGHT_CLI_VERSION}", "playwright-cli"]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_browser_qa_matrix_covers_every_required_modal_state():
    matrix = json.loads(MATRIX.read_text())
    assert {case["id"] for case in matrix["states"]} == REQUIRED_STATES
    assert matrix["viewport"] == {"width": 390, "height": 844}
    assert all(case["selector"] and case["expected_text"] for case in matrix["states"])


def test_browser_executes_production_active_workout_states(tmp_path):
    cli = _playwright_cli()
    port = _free_port()
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    env = {
        **os.environ,
        "DATA_DIR": str(data_dir),
        "SECRET_KEY": "fit306-browser-qa-secret",
        "SESSION_COOKIE_SECURE": "false",
    }
    server_code = (
        "import app as module; "
        "module.app.config['LOGIN_DISABLED'] = True; "
        f"module.app.run(host='127.0.0.1', port={port}, debug=False, use_reloader=False)"
    )
    server = subprocess.Popen(
        [sys.executable, "-c", server_code],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/login", timeout=1).read()
            break
        except Exception:
            if server.poll() is not None:
                raise AssertionError(server.stdout.read())
            time.sleep(0.1)
    else:
        server.terminate()
        raise AssertionError("FIT-306 test server did not start")

    auth_scope = json.loads(
        urllib.request.urlopen(f"http://127.0.0.1:{port}/api/auth/scope", timeout=5).read()
    )["auth_scope"]
    session = f"fit306-{os.getpid()}"

    def run(*args: str, timeout: int = 120) -> str:
        result = subprocess.run(
            [*cli, f"-s={session}", *args],
            cwd=tmp_path,
            text=True,
            capture_output=True,
            check=False,
            timeout=timeout,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout.strip()

    def run_global(*args: str, timeout: int = 300) -> str:
        result = subprocess.run(
            [*cli, *args],
            cwd=tmp_path,
            text=True,
            capture_output=True,
            check=False,
            timeout=timeout,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout.strip()

    fixture = {
        "id": "fit306-workout",
        "focus": "Upper",
        "dirty": False,
        "exercises": [{
            "name": "Chest Press", "muscle_group": "Chest", "target_sets": 3,
            "target_reps": 10, "target_weight": 90,
            "logged_sets": [
                {"weight": 90, "reps": 10, "done": False, "notes": ""},
                {"weight": 90, "reps": 10, "done": False, "notes": ""},
                {"weight": 90, "reps": 10, "done": False, "notes": ""},
            ],
        }],
        "cardio": {
            "recommendation": {"type": "Bike", "duration_minutes": 15},
            "completed": False, "activity_type": "Bike", "duration_minutes": 15, "notes": "",
        },
    }
    completion_responses = {
        "save-error": (200, {"sync_status": "rejected"}),
        "queued": (200, {"sync_status": "pending"}),
        "conflicted": (200, {"sync_status": "conflicted"}),
        "blocked": (200, {"sync_status": "auth_required"}),
        "saved": (200, {"sync_status": "inserted"}),
    }
    matrix = json.loads(MATRIX.read_text())
    visible_modals = {
        "swap": "#modal-swap",
        "adjust": "#modal-adjust",
        "queued": "#modal-workout-saved",
        "saved": "#modal-workout-saved",
    }
    cases_payload = []
    for case in matrix["states"]:
        state_fixture = json.loads(json.dumps(fixture))
        state_fixture["auth_scope"] = auth_scope
        if case["id"] == "dirty-close":
            state_fixture["dirty"] = True
        if case["id"] == "empty":
            state_fixture["exercises"] = []
            state_fixture["cardio"] = None
        if case["id"] == "warning":
            for logged_set in state_fixture["exercises"][0]["logged_sets"]:
                logged_set["weight"] = ""
                logged_set["reps"] = ""
        draft = {
            "version": 1,
            "saved_at": "2026-01-01T00:00:00Z",
            "auth_scope": auth_scope,
            "workout": state_fixture,
        }
        completion_response = None
        if case["id"] in completion_responses:
            status_code, body = completion_responses[case["id"]]
            completion_response = {"status": status_code, "body": body}
        cases_payload.append({
            "id": case["id"],
            "selector": case["selector"],
            "expectedText": case["expected_text"],
            "visibleModal": visible_modals.get(case["id"], "#modal-active"),
            "draftJson": json.dumps(draft),
            "completionResponse": completion_response,
            "screenshotPath": str(tmp_path / f"fit-306-{case['id']}.png"),
        })

    runner_config = {
        "baseUrl": f"http://127.0.0.1:{port}/",
        "viewport": matrix["viewport"],
        "cases": cases_payload,
    }
    runner_script = (
        "async (page) => {\n"
        f"  const config = {json.dumps(runner_config)};\n"
        "  await page.setViewportSize(config.viewport);\n"
        "  await page.route('**/api/sleep/summary', (route) =>\n"
        "    route.fulfill({ status: 200, contentType: 'application/json', body: '{}' })\n"
        "  );\n"
        "  await page.route('**/api/wearables/today', (route) =>\n"
        "    route.fulfill({ status: 200, contentType: 'application/json', body: '{\"connected\":false}' })\n"
        "  );\n"
        "  await page.addInitScript(() => {\n"
        "    if (window.name.startsWith('fit306-draft:')) {\n"
        "      localStorage.setItem('fit168:active-workout-draft:v1', window.name.slice(13));\n"
        "      window.name = '';\n"
        "    }\n"
        "  });\n"
        "  // Same-origin initial navigation so window.name survives per-state draft handoff.\n"
        "  await page.goto(config.baseUrl);\n"
        "  const results = [];\n"
        "  for (const stateCase of config.cases) {\n"
        "    // Hand the draft to the init script across the navigation; the app's\n"
        "    // own boot -> settleActiveWorkoutDraftAfterAuthScope restores it.\n"
        "    await page.evaluate((draftJson) => {\n"
        "      window.name = 'fit306-draft:' + draftJson;\n"
        "    }, stateCase.draftJson);\n"
        "    await page.goto(config.baseUrl);\n"
        "    await page.locator('#modal-active').waitFor({ state: 'visible' });\n"
        "\n"
        "    let recoveredStatus = null;\n"
        "    if (stateCase.id === 'recovered-draft') {\n"
        "      recoveredStatus = await page.locator('#active-workout-status').evaluate((el) => el.textContent.trim());\n"
        "    }\n"
        "\n"
        "    if (stateCase.id === 'dirty-close') {\n"
        "      await page.evaluate(() => {\n"
        "        window.confirm = () => false;\n"
        "        document.querySelector('#modal-active .modal-close').click();\n"
        "      });\n"
        "    } else if (stateCase.id === 'swap') {\n"
        "      await page.locator('.active-swap-btn').click();\n"
        "    } else if (stateCase.id === 'adjust') {\n"
        "      await page.locator('#btn-adjust-plan-active').click();\n"
        "    } else if (stateCase.id === 'delete-remove') {\n"
        "      await page.locator('.active-remove-btn').click();\n"
        "    } else if (stateCase.id === 'set-completion') {\n"
        "      await page.locator('.set-row[data-set=\"0\"] input[data-field=\"done\"]').check();\n"
        "    } else if (stateCase.id === 'cardio-completion') {\n"
        "      await page.locator('[data-cardio-field=\"completed\"]').check();\n"
        "    } else if (stateCase.completionResponse) {\n"
        "      await page.unroute('**/api/complete-workout');\n"
        "      const { status, body } = stateCase.completionResponse;\n"
        "      await page.route('**/api/complete-workout', (route) =>\n"
        "        route.fulfill({\n"
        "          status,\n"
        "          contentType: 'application/json',\n"
        "          body: JSON.stringify(body),\n"
        "        })\n"
        "      );\n"
        "      await page.locator('#btn-complete-workout').click();\n"
        "    } else if (stateCase.id === 'warning') {\n"
        "      await page.locator('#btn-complete-workout').click();\n"
        "    }\n"
        "\n"
        "    await page.locator(stateCase.visibleModal).waitFor({ state: 'visible' });\n"
        "    await page.locator(stateCase.selector).filter({ hasText: stateCase.expectedText }).waitFor({ state: 'visible' });\n"
        "    const actual = await page.locator(stateCase.selector).evaluate((el) => el.textContent.trim());\n"
        "    const evidence = await page.evaluate((visibleModal) => {\n"
        "      const visible = document.querySelector(visibleModal);\n"
        "      const sheet = visible.querySelector('.modal-sheet');\n"
        "      const controls = visible.querySelector('.modal-foot') || sheet;\n"
        "      const nav = document.querySelector('.tab-bar');\n"
        "      const cr = controls.getBoundingClientRect();\n"
        "      const nr = nav.getBoundingClientRect();\n"
        "      const mr = sheet.getBoundingClientRect();\n"
        "      const modalZ = Number(getComputedStyle(visible).zIndex);\n"
        "      const navZ = Number(getComputedStyle(nav).zIndex);\n"
        "      return {\n"
        "        visibleModal: visible.id,\n"
        "        controlsNotObscured: cr.bottom <= nr.top || modalZ > navZ,\n"
        "        modalInViewport: mr.top >= 0 && mr.bottom <= innerHeight,\n"
        "        modalZ,\n"
        "        navZ,\n"
        "      };\n"
        "    }, stateCase.visibleModal);\n"
        "    await page.screenshot({ path: stateCase.screenshotPath });\n"
        "    results.push({\n"
        "      id: stateCase.id,\n"
        "      actual,\n"
        "      recoveredStatus,\n"
        "      evidence,\n"
        "    });\n"
        "  }\n"
        "  return results;\n"
        "}\n"
    )
    runner_file = tmp_path / "fit306_runner.js"
    runner_file.write_text(runner_script, encoding="utf-8")

    try:
        run_global("install-browser", "chromium", timeout=300)
        run("open", "about:blank", timeout=120)
        results = json.loads(
            run("run-code", "--filename", runner_file.name, "--raw", timeout=180)
        )
        assert [item["id"] for item in results] == [case["id"] for case in matrix["states"]]
        assert {item["id"] for item in results} == REQUIRED_STATES

        for case, item in zip(matrix["states"], results):
            if case["id"] == "recovered-draft":
                assert "Recovered unsaved workout details" in (item["recoveredStatus"] or "")
            assert case["expected_text"] in item["actual"]
            evidence = item["evidence"]
            assert evidence["controlsNotObscured"] is True
            assert evidence["modalInViewport"] is True
            screenshot = tmp_path / f"fit-306-{case['id']}.png"
            assert screenshot.is_file() and screenshot.stat().st_size > 0

        console = run("console", "warning", timeout=30)
        assert "Errors: 0, Warnings: 0" in console
        screenshots = list(tmp_path.glob("fit-306-*.png"))
        assert len(screenshots) == len(REQUIRED_STATES)
        assert all(path.stat().st_size > 0 for path in screenshots)
    finally:
        try:
            subprocess.run(
                [*cli, f"-s={session}", "close"],
                cwd=tmp_path,
                capture_output=True,
                check=False,
                timeout=30,
            )
        except subprocess.TimeoutExpired:
            pass
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=5)


def test_runbook_documents_production_browser_scope_and_limits():
    notes = RUNBOOK.read_text()
    assert "production template" in notes
    assert "production `static/js/app.js`" in notes
    assert "390x844" in notes
    assert "does not use production data" in notes
