"""Execute selected internal app.js functions in a minimal Node sandbox."""

import atexit
import json
import select
import shutil
import subprocess
import threading
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]

_APP_JS_CACHE: tuple[int, int, str] | None = None
_WORKER: "_NodeWorker | None" = None
_WORKER_LOCK = threading.Lock()

_WORKER_JS = r"""
const vm = require('node:vm');
const util = require('node:util');
const readline = require('node:readline');
const { Writable } = require('node:stream');
const { Console } = require('node:console');

const writeIpc = process.stdout.write.bind(process.stdout);

const MAX_LOG_BYTES = 65536;
let activeLogBytes = 0;

function resetLogs() {
  activeLogBytes = 0;
}

function appendLog(chunk) {
  if (activeLogBytes >= MAX_LOG_BYTES) return;
  const text = typeof chunk === 'string' ? chunk : Buffer.from(chunk).toString('utf8');
  activeLogBytes = Math.min(MAX_LOG_BYTES, activeLogBytes + text.length);
}

const logStream = new Writable({
  write(chunk, _encoding, callback) {
    appendLog(chunk);
    callback();
  },
});

process.stdout.write = (chunk, encoding, callback) => {
  appendLog(chunk);
  if (typeof encoding === 'function') encoding();
  else if (typeof callback === 'function') callback();
  return true;
};

const rejectHostFunctionReflection = () => {
  throw new Error('Source reflection is not allowed for app functions');
};
Object.defineProperty(Function.prototype, 'toString', {
  value: rejectHostFunctionReflection,
  writable: false,
  configurable: false,
});
Object.defineProperty(Function.prototype, 'toLocaleString', {
  value: rejectHostFunctionReflection,
  writable: false,
  configurable: false,
});

for (const ctor of [URL, URLSearchParams, Blob, FormData, Response, Request, Headers]) {
  if (ctor) {
    Object.freeze(ctor);
    if (ctor.prototype) Object.freeze(ctor.prototype);
  }
}

const hostSetTimeout = globalThis.setTimeout;
const hostClearTimeout = globalThis.clearTimeout;
const hostSetInterval = globalThis.setInterval;
const hostClearInterval = globalThis.clearInterval;
const hostQueueMicrotask = globalThis.queueMicrotask;
const hostStructuredClone = globalThis.structuredClone;

const unhandledRejections = new Map();
process.on('unhandledRejection', (reason, promise) => {
  unhandledRejections.set(promise, reason);
});
process.on('rejectionHandled', (promise) => {
  unhandledRejections.delete(promise);
});

let appPrefix = '';
const MAX_SCRIPT_CACHE = 256;
const scriptCache = new Map();

function formatError(error) {
  try {
    return util.inspect(error, { depth: 4, colors: false });
  } catch {
    try {
      const name = error && error.name ? String(error.name) : 'Error';
      const message = error && error.message ? String(error.message) : String(error);
      return `${name}: ${message}`;
    } catch {
      return 'Unknown VM error';
    }
  }
}

async function handleRun(req) {
  resetLogs();
  unhandledRejections.clear();

  const runTimeouts = new Set();
  const runIntervals = new Set();

  const wrappedSetTimeout = (fn, delay, ...args) => {
    let id;
    id = hostSetTimeout((...cbArgs) => {
      runTimeouts.delete(id);
      if (typeof fn === 'function') {
        fn(...cbArgs);
      }
    }, delay, ...args);
    runTimeouts.add(id);
    return id;
  };
  const wrappedClearTimeout = (id) => {
    runTimeouts.delete(id);
    return hostClearTimeout(id);
  };
  const wrappedSetInterval = (fn, delay, ...args) => {
    const id = hostSetInterval((...cbArgs) => {
      if (typeof fn === 'function') {
        fn(...cbArgs);
      }
    }, delay, ...args);
    runIntervals.add(id);
    return id;
  };
  const wrappedClearInterval = (id) => {
    runIntervals.delete(id);
    return hostClearInterval(id);
  };

  const noop = () => {};
  const elements = {};
  const document = {
    readyState: 'loading',
    visibilityState: 'visible',
    addEventListener: noop,
    getElementById: (id) => elements[id] || null,
    querySelectorAll: () => [],
    querySelector: () => null,
    body: { appendChild: noop },
    documentElement: { dataset: {} },
  };
  const storage = { getItem: () => null, setItem: noop, removeItem: noop };
  const contextConsole = new Console({
    stdout: logStream,
    stderr: logStream,
    colorMode: false,
  });

  const sandbox = {
    console: contextConsole,
    document,
    elements,
    localStorage: storage,
    sessionStorage: storage,
    navigator: { onLine: true },
    location: { hash: '', search: '', pathname: '/' },
    URL,
    URLSearchParams,
    Blob,
    FormData,
    Response,
    Request,
    Headers,
    fetch: async () => new Response('{}', { status: 200 }),
    setTimeout: wrappedSetTimeout,
    clearTimeout: wrappedClearTimeout,
    setInterval: wrappedSetInterval,
    clearInterval: wrappedClearInterval,
    queueMicrotask: (fn) => hostQueueMicrotask(fn),
    structuredClone: (...args) => hostStructuredClone(...args),
    requestAnimationFrame: noop,
    cancelAnimationFrame: noop,
    confirm: () => true,
    crypto: globalThis.crypto,
  };
  sandbox.window = sandbox;
  sandbox.globalThis = sandbox;

  const context = vm.createContext(sandbox, {
    codeGeneration: { strings: false, wasm: false },
  });

  let runError = null;
  try {
    let script = scriptCache.get(req.tail);
    if (!script) {
      if (scriptCache.size >= MAX_SCRIPT_CACHE) {
        scriptCache.delete(scriptCache.keys().next().value);
      }
      script = new vm.Script(appPrefix + req.tail, { filename: 'app.js' });
      scriptCache.set(req.tail, script);
    }
    script.runInContext(context, { timeout: 10000 });
    const scenarioScript = new vm.Script(req.scenarioProgram, { filename: 'scenario.js' });
    await scenarioScript.runInContext(context, { timeout: 10000 });
  } catch (error) {
    runError = error;
  } finally {
    for (const id of runTimeouts) hostClearTimeout(id);
    runTimeouts.clear();
    for (const id of runIntervals) hostClearInterval(id);
    runIntervals.clear();
  }

  await new Promise((resolve) => setImmediate(resolve));
  const rejected = Array.from(unhandledRejections.values());
  unhandledRejections.clear();

  if (runError !== null) {
    return { ok: false, error: formatError(runError) };
  }
  if (rejected.length > 0) {
    return {
      ok: false,
      error: `Unhandled promise rejection: ${rejected.map(formatError).join('\n')}`,
    };
  }
  if (sandbox.__fitScenarioOutput == null) {
    return { ok: false, error: 'Error: scenario did not write JSON output' };
  }
  return { ok: true, output: sandbox.__fitScenarioOutput };
}

async function handleRequest(req) {
  if (req.op === 'init') {
    appPrefix = req.appPrefix;
    scriptCache.clear();
    return { ok: true };
  }
  if (req.op === 'run') {
    return handleRun(req);
  }
  return { ok: false, error: `Unknown worker op: ${String(req.op)}` };
}

const rl = readline.createInterface({
  input: process.stdin,
  crlfDelay: Infinity,
});

(async () => {
  for await (const line of rl) {
    if (!line.trim()) continue;
    let res;
    try {
      const req = JSON.parse(line);
      res = await handleRequest(req);
    } catch (error) {
      res = { ok: false, error: formatError(error) };
    }
    writeIpc(JSON.stringify(res) + '\n');
  }
})().catch((error) => {
  try {
    writeIpc(JSON.stringify({ ok: false, error: formatError(error) }) + '\n');
  } catch {}
  process.exit(1);
});
"""


class _NodeWorker:
    def __init__(self, node_bin: str) -> None:
        self._node_bin = node_bin
        self._app_sig: tuple[int, int] | None = None
        self._proc = subprocess.Popen(
            [node_bin, "--permission", "-e", _WORKER_JS],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )

    def is_dead(self) -> bool:
        return self._proc.poll() is not None

    def _send(self, payload: dict[str, object], *, timeout: float = 30.0) -> dict[str, object]:
        proc = self._proc
        if proc.poll() is not None or proc.stdin is None or proc.stdout is None:
            raise RuntimeError("Node worker is not running")
        line = json.dumps(payload, separators=(",", ":")) + "\n"
        proc.stdin.write(line)
        proc.stdin.flush()
        ready, _, _ = select.select([proc.stdout], [], [], timeout)
        if not ready:
            raise TimeoutError(f"Node worker timed out after {timeout:.1f}s")
        raw = proc.stdout.readline()
        if not raw:
            rc = proc.poll()
            raise RuntimeError(f"Node worker exited unexpectedly (rc={rc})")
        return json.loads(raw)

    def ensure_app_prefix(self, sig: tuple[int, int], app_prefix: str) -> None:
        if self._app_sig == sig:
            return
        response = self._send({"op": "init", "appPrefix": app_prefix})
        if not response.get("ok"):
            raise RuntimeError(str(response.get("error") or "Node worker init failed"))
        self._app_sig = sig

    def run(self, tail: str, scenario_program: str) -> dict[str, object]:
        return self._send({"op": "run", "tail": tail, "scenarioProgram": scenario_program})

    def close(self) -> None:
        proc = self._proc
        if proc.stdin is not None:
            try:
                proc.stdin.close()
            except OSError:
                pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass


def _load_app_prefix() -> tuple[tuple[int, int], str]:
    global _APP_JS_CACHE
    app_js_path = ROOT / "static" / "js" / "app.js"
    stat = app_js_path.stat()
    sig = (stat.st_mtime_ns, stat.st_size)
    if _APP_JS_CACHE is None or _APP_JS_CACHE[:2] != sig:
        app_js = app_js_path.read_text(encoding="utf-8")
        app_prefix = app_js.rsplit("})();", 1)[0]
        _APP_JS_CACHE = (sig[0], sig[1], app_prefix)
    return sig, _APP_JS_CACHE[2]


def _reset_worker() -> None:
    global _WORKER
    worker = _WORKER
    _WORKER = None
    if worker is not None:
        worker.close()


def _get_worker(node_bin: str) -> _NodeWorker:
    global _WORKER
    if _WORKER is None or _WORKER._node_bin != node_bin or _WORKER.is_dead():
        _reset_worker()
        _WORKER = _NodeWorker(node_bin)
    return _WORKER


atexit.register(_reset_worker)


def run_app_js(exports: list[str], scenario: str, *, mocks: list[str] | None = None) -> object:
    """Export internal IIFE bindings, run a scenario, and return its JSON output."""
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("frontend runtime contract requires Node.js")
    invalid_exports = [name for name in exports if not isinstance(name, str) or not name.isidentifier()]
    if invalid_exports:
        raise ValueError(
            "run_app_js exports must be binding identifiers, not expressions: "
            f"{invalid_exports!r}"
        )
    invalid_mocks = [
        name for name in (mocks or [])
        if not isinstance(name, str) or not name.isidentifier()
    ]
    if invalid_mocks:
        raise ValueError(
            "run_app_js mocks must be binding identifiers, not expressions: "
            f"{invalid_mocks!r}"
        )
    reflection_tokens = (".toString", ".toLocaleString", "Function.prototype")
    if any(token in scenario for token in reflection_tokens):
        raise ValueError("run_app_js scenarios may not reflect function source")

    export_map = ", ".join(exports)
    mock_setters = ", ".join(f"{name}: (value) => {{ {name} = value; }}" for name in (mocks or []))
    tail = (
        f"globalThis.__fitExports = {{ {export_map} }};\n"
        f"globalThis.__fitSet = {{ {mock_setters} }};\n}})();"
    )
    scenario_program = f"""
(async () => {{
  const sandbox = globalThis;
  globalThis.__fitScenarioOutput = null;
  globalThis.process = Object.freeze({{
    stdout: Object.freeze({{
      write(value) {{ globalThis.__fitScenarioOutput = String(value); }},
    }}),
  }});
  const rejectFunctionReflection = () => {{
    throw new Error('Source reflection is not allowed for app functions');
  }};
  Object.defineProperty(Function.prototype, 'toString', {{
    value: rejectFunctionReflection, writable: false, configurable: false,
  }});
  Object.defineProperty(Function.prototype, 'toLocaleString', {{
    value: rejectFunctionReflection, writable: false, configurable: false,
  }});
  // Exports stay callable, but their implementation text is not behavioral
  // evidence. The wrappers and scenario are created in this restricted VM,
  // so neither prototypes nor Function constructors can reach Node modules.
  const safeApply = Reflect.apply;
  const e = (() => {{
    const rawExports = globalThis.__fitExports;
    const wrapped = Object.fromEntries(Object.entries(rawExports).map(([name, value]) => [
      name,
      typeof value === 'function'
        ? (() => {{
            const callable = function (...args) {{
              return safeApply(value, this, args);
            }};
            const rejectReflection = () => {{
              throw new Error(`Source reflection is not allowed for exported function ${{name}}`);
            }};
            Object.defineProperty(callable, 'toString', {{ value: rejectReflection }});
            Object.defineProperty(callable, 'toLocaleString', {{ value: rejectReflection }});
            return callable;
          }})()
        : value,
    ]));
    delete globalThis.__fitExports;
    delete globalThis.__aicoach;
    return wrapped;
  }})();
  {scenario}
}})()
"""

    sig, app_prefix = _load_app_prefix()
    with _WORKER_LOCK:
        worker = _get_worker(node_bin)
        try:
            worker.ensure_app_prefix(sig, app_prefix)
            response = worker.run(tail, scenario_program)
        except (OSError, RuntimeError, TimeoutError, json.JSONDecodeError) as exc:
            _reset_worker()
            raise AssertionError(str(exc)) from exc

    assert response.get("ok"), response.get("error") or "Node worker failed"
    return json.loads(str(response["output"]))
