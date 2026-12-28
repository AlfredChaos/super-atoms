from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SDK_PATH = ROOT / "app" / "static" / "sdk.js"


def test_sdk_js_exists_and_declares_documented_api() -> None:
    assert SDK_PATH.is_file()
    source = SDK_PATH.read_text(encoding="utf-8")
    for needle in (
        "window.atomsdb",
        "atomsdb:client_id",
        "localStorage",
        "crypto.randomUUID",
        "/api/apps/",
        "encodeURIComponent",
        "state",
        "lastError",
        "clientId",
        "credentials: \"omit\"",
        "async function get",
        "async function set",
        "async function remove",
        "async function list",
        "async function batch",
        "state_not_found",
    ):
        assert needle in source, needle
    for method in ("get", "set", "remove", "list", "batch"):
        assert f"{method}: {method}" in source


def test_sdk_js_passes_node_syntax_check() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not available")
    result = subprocess.run(
        [node, "--check", str(SDK_PATH)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


_HARNESS = r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

const sdkPath = process.argv[1];
const code = fs.readFileSync(sdkPath, "utf8");

function makeStorage(initial) {
  const map = new Map(Object.entries(initial || {}));
  return {
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => map.set(key, String(value)),
    map,
  };
}

function response(status, body) {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => (body === undefined ? "" : JSON.stringify(body)),
  };
}

async function main() {
  const calls = [];
  const responses = [];
  const storage = makeStorage({});
  const sandbox = {
    console,
    URLSearchParams,
    setTimeout,
    Promise,
    Math,
    String,
    Object,
    Array,
    Error,
    Boolean,
    JSON,
    Uint8Array,
    location: { hostname: "pv-abc1234.alfred-develop.online" },
    localStorage: storage,
    crypto: { randomUUID: () => "11111111-2222-3333-4444-555555555555" },
    fetch: async (url, options) => {
      calls.push({ url, options });
      const next = responses.shift();
      if (!next) throw new Error("unexpected fetch: " + url);
      if (next instanceof Error) throw next;
      return next;
    },
  };
  sandbox.window = sandbox;
  sandbox.globalThis = sandbox;
  vm.runInNewContext(code, sandbox, { filename: sdkPath });

  const atomsdb = sandbox.window.atomsdb;
  assert.ok(atomsdb, "window.atomsdb must be defined");
  assert.strictEqual(
    atomsdb.clientId,
    "11111111-2222-3333-4444-555555555555",
    "clientId should come from crypto.randomUUID"
  );
  assert.strictEqual(storage.map.get("atomsdb:client_id"), atomsdb.clientId);
  assert.strictEqual(
    Object.getOwnPropertyDescriptor(atomsdb, "clientId").writable,
    false,
    "clientId must be read-only"
  );
  const cid = atomsdb.clientId;
  const ns = "pv-abc1234";

  // list(prefix) -> GET with prefix and limit, maps to [{key,value}]
  responses.push(
    response(200, {
      namespace: ns,
      client_id: cid,
      items: [{ key: "todos:1", value: [1, 2], updated_at: "2026-12-28T04:20:00Z" }],
      total: 1,
    })
  );
  const listed = await atomsdb.list("todos:");
  assert.strictEqual(JSON.stringify(listed), JSON.stringify([{ key: "todos:1", value: [1, 2] }]));
  assert.strictEqual(calls[0].options.method, "GET");
  assert.strictEqual(calls[0].options.credentials, "omit");
  assert.strictEqual(
    calls[0].url,
    `/api/apps/${ns}/state?client_id=${cid}&prefix=todos%3A&limit=1000`
  );

  // get(key) URL-encodes the key; 404 state_not_found -> null
  responses.push(
    response(404, {
      error: { code: "state_not_found", message: "State key not found" },
      request_id: "req_x",
    })
  );
  const missing = await atomsdb.get("todos:1");
  assert.strictEqual(missing, null);
  assert.strictEqual(calls[1].options.method, "GET");
  assert.strictEqual(
    calls[1].url,
    `/api/apps/${ns}/state/todos%3A1?client_id=${cid}`
  );
  assert.strictEqual(atomsdb.lastError, null);

  // get(key) other failures throw with code/status and set lastError
  responses.push(
    response(500, {
      error: { code: "internal_error", message: "Internal server error" },
      request_id: "req_y",
    })
  );
  let caught = null;
  try {
    await atomsdb.get("key");
  } catch (err) {
    caught = err;
  }
  assert.ok(caught && typeof caught.message === "string");
  assert.strictEqual(caught.code, "internal_error");
  assert.strictEqual(caught.status, 500);
  assert.strictEqual(atomsdb.lastError, caught);
  assert.strictEqual(atomsdb.lastError.code, "internal_error");

  // set(key, value) -> PUT JSON body; failed PUT throws and updates lastError
  responses.push(
    response(200, { key: "todos", value: { a: 1 }, updated_at: "2026-12-28T04:20:00Z" })
  );
  const put = await atomsdb.set("todos", { a: 1 });
  assert.strictEqual(put.value.a, 1);
  assert.strictEqual(calls[3].options.method, "PUT");
  assert.strictEqual(calls[3].url, `/api/apps/${ns}/state/todos`);
  assert.deepStrictEqual(JSON.parse(calls[3].options.body), {
    client_id: cid,
    value: { a: 1 },
  });

  responses.push(
    response(413, {
      error: { code: "payload_too_large", message: "Value exceeds 64KB limit" },
      request_id: "req_z",
    })
  );
  caught = null;
  try {
    await atomsdb.set("big", "x".repeat(100));
  } catch (err) {
    caught = err;
  }
  assert.strictEqual(caught.code, "payload_too_large");
  assert.strictEqual(caught.status, 413);
  assert.strictEqual(atomsdb.lastError.code, "payload_too_large");

  // remove(key) -> DELETE and boolean deleted; idempotent false
  responses.push(response(200, { key: "todos", deleted: true }));
  assert.strictEqual(await atomsdb.remove("todos"), true);
  assert.strictEqual(calls[5].options.method, "DELETE");
  assert.strictEqual(
    calls[5].url,
    `/api/apps/${ns}/state/todos?client_id=${cid}`
  );
  responses.push(response(200, { key: "todos", deleted: false }));
  assert.strictEqual(await atomsdb.remove("todos"), false);

  // batch(operations) -> POST /state/batch
  responses.push(response(200, { applied: 1, results: [{ op: "put", key: "k" }] }));
  const batchResult = await atomsdb.batch([{ op: "put", key: "k", value: 1 }]);
  assert.strictEqual(batchResult.applied, 1);
  assert.strictEqual(calls[7].options.method, "POST");
  assert.strictEqual(calls[7].url, `/api/apps/${ns}/state/batch`);
  assert.deepStrictEqual(JSON.parse(calls[7].options.body), {
    client_id: cid,
    operations: [{ op: "put", key: "k", value: 1 }],
  });

  // Network errors become Error with code network_error
  responses.push(new Error("offline"));
  caught = null;
  try {
    await atomsdb.set("n", 1);
  } catch (err) {
    caught = err;
  }
  assert.strictEqual(caught.code, "network_error");
  assert.strictEqual(caught.status, 0);

  // Existing stored client_id is reused.
  const storage2 = makeStorage({ "atomsdb:client_id": "existing-client_1" });
  const sandbox2 = {
    console,
    URLSearchParams,
    Promise,
    Math,
    String,
    Object,
    Array,
    Error,
    Boolean,
    JSON,
    Uint8Array,
    location: { hostname: "shanye-coffee.alfred-develop.online" },
    localStorage: storage2,
    crypto: { randomUUID: () => "ignored" },
    fetch: async () =>
      response(200, {
        namespace: "shanye-coffee",
        client_id: "x",
        items: [],
        total: 0,
      }),
  };
  sandbox2.window = sandbox2;
  sandbox2.globalThis = sandbox2;
  vm.runInNewContext(code, sandbox2, { filename: sdkPath });
  assert.strictEqual(sandbox2.window.atomsdb.clientId, "existing-client_1");

  // Fallback random 32-char hex when crypto.randomUUID is unavailable.
  const storage3 = makeStorage({});
  const sandbox3 = {
    console,
    URLSearchParams,
    Promise,
    Math,
    String,
    Object,
    Array,
    Error,
    Boolean,
    JSON,
    Uint8Array,
    location: { hostname: "app-xyz.alfred-develop.online" },
    localStorage: storage3,
    crypto: {
      getRandomValues: (arr) => {
        for (let i = 0; i < arr.length; i++) arr[i] = i + 1;
        return arr;
      },
    },
    fetch: async () =>
      response(200, {
        namespace: "app-xyz",
        client_id: "x",
        items: [],
        total: 0,
      }),
  };
  sandbox3.window = sandbox3;
  sandbox3.globalThis = sandbox3;
  vm.runInNewContext(code, sandbox3, { filename: sdkPath });
  assert.match(sandbox3.window.atomsdb.clientId, /^[0-9a-f]{32}$/);
  assert.strictEqual(storage3.map.get("atomsdb:client_id"), sandbox3.window.atomsdb.clientId);

  console.log("SDK_OK");
}

main().catch((err) => {
  console.error(err && err.stack ? err.stack : err);
  process.exit(1);
});
"""


def test_sdk_js_runtime_behavior_with_mocked_dom() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not available")
    result = subprocess.run(
        [node, "-e", _HARNESS, str(SDK_PATH)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "SDK_OK" in result.stdout
