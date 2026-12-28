/* atomsdb browser SDK (docs/api/09 §3).
 * Same-origin key/value API for generated apps. The namespace comes from the
 * app subdomain (pv-* or <slug>); data is partitioned by an anonymous
 * client_id stored in localStorage["atomsdb:client_id"] (never a cookie).
 */
(function (global) {
  "use strict";

  var STORAGE_KEY = "atomsdb:client_id";
  var CLIENT_ID_RE = /^[A-Za-z0-9_-]{1,64}$/;

  function randomHex32() {
    var bytes = new Uint8Array(16);
    try {
      if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") {
        crypto.getRandomValues(bytes);
      } else {
        for (var i = 0; i < bytes.length; i++) {
          bytes[i] = Math.floor(Math.random() * 256);
        }
      }
    } catch (err) {
      for (var j = 0; j < bytes.length; j++) {
        bytes[j] = Math.floor(Math.random() * 256);
      }
    }
    var out = "";
    for (var k = 0; k < bytes.length; k++) {
      out += bytes[k].toString(16).padStart(2, "0");
    }
    return out;
  }

  function generateClientId() {
    try {
      if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
        var uuid = crypto.randomUUID();
        if (typeof uuid === "string" && CLIENT_ID_RE.test(uuid)) {
          return uuid;
        }
      }
    } catch (err) {
      // fall through to random hex
    }
    return randomHex32();
  }

  function storage() {
    try {
      if (typeof global.localStorage !== "undefined" && global.localStorage) {
        return global.localStorage;
      }
    } catch (err) {
      // access can throw in sandboxed iframes
    }
    return null;
  }

  function readClientId() {
    var store = storage();
    var existing = null;
    if (store) {
      try {
        existing = store.getItem(STORAGE_KEY);
      } catch (err) {
        existing = null;
      }
    }
    if (typeof existing === "string" && CLIENT_ID_RE.test(existing)) {
      return existing;
    }
    var generated = generateClientId();
    if (store) {
      try {
        store.setItem(STORAGE_KEY, generated);
      } catch (err) {
        // ignore storage quota/privacy errors; client_id stays in memory
      }
    }
    return generated;
  }

  var clientId = readClientId();
  var namespace = String((global.location && global.location.hostname) || "").split(".")[0] || "";
  var lastError = null;

  function stateUrl(suffix) {
    return "/api/apps/" + encodeURIComponent(namespace) + "/state" + suffix;
  }

  function query(params) {
    var search = new URLSearchParams();
    Object.keys(params).forEach(function (key) {
      var value = params[key];
      if (value !== undefined && value !== null) {
        search.set(key, String(value));
      }
    });
    var text = search.toString();
    return text ? "?" + text : "";
  }

  function buildError(code, message, status) {
    var error = new Error(message || code || "atomsdb request failed");
    error.code = code || "request_failed";
    error.status = status || 0;
    lastError = error;
    return error;
  }

  async function parseBody(response) {
    var text = await response.text();
    if (!text) {
      return null;
    }
    try {
      return JSON.parse(text);
    } catch (err) {
      return null;
    }
  }

  async function request(method, url, body) {
    var options = {
      method: method,
      credentials: "omit",
      headers: { Accept: "application/json" }
    };
    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    var response;
    try {
      if (typeof fetch !== "function") {
        throw new Error("fetch is not available");
      }
      response = await fetch(url, options);
    } catch (err) {
      throw buildError("network_error", err && err.message ? err.message : "Network error", 0);
    }
    var data = await parseBody(response);
    if (!response.ok) {
      var envelope = data && data.error ? data.error : null;
      throw buildError(
        envelope && envelope.code ? envelope.code : "request_failed",
        envelope && envelope.message ? envelope.message : "Request failed with status " + response.status,
        response.status
      );
    }
    return data;
  }

  function clientQuery(extra) {
    var params = { client_id: clientId };
    if (extra) {
      Object.keys(extra).forEach(function (key) {
        params[key] = extra[key];
      });
    }
    return query(params);
  }

  async function get(key) {
    var response;
    try {
      response = await fetch(stateUrl("/" + encodeURIComponent(key)) + clientQuery(), {
        method: "GET",
        credentials: "omit",
        headers: { Accept: "application/json" }
      });
    } catch (err) {
      throw buildError("network_error", err && err.message ? err.message : "Network error", 0);
    }
    var data = await parseBody(response);
    if (response.status === 404 && data && data.error && data.error.code === "state_not_found") {
      return null;
    }
    if (!response.ok) {
      var envelope = data && data.error ? data.error : null;
      throw buildError(
        envelope && envelope.code ? envelope.code : "request_failed",
        envelope && envelope.message ? envelope.message : "Request failed with status " + response.status,
        response.status
      );
    }
    return data;
  }

  async function set(key, value) {
    return request(
      "PUT",
      stateUrl("/" + encodeURIComponent(key)),
      { client_id: clientId, value: value }
    );
  }

  async function remove(key) {
    var data = await request(
      "DELETE",
      stateUrl("/" + encodeURIComponent(key)) + clientQuery()
    );
    return Boolean(data && data.deleted);
  }

  async function list(prefix) {
    var data = await request(
      "GET",
      stateUrl("") + clientQuery({ prefix: prefix || "", limit: 1000 })
    );
    var items = data && Array.isArray(data.items) ? data.items : [];
    return items.map(function (item) {
      return { key: item.key, value: item.value };
    });
  }

  async function batch(operations) {
    return request("POST", stateUrl("/batch"), {
      client_id: clientId,
      operations: Array.isArray(operations) ? operations : []
    });
  }

  var atomsdb = {
    get: get,
    set: set,
    remove: remove,
    list: list,
    batch: batch,
    get lastError() {
      return lastError;
    }
  };
  Object.defineProperty(atomsdb, "clientId", {
    value: clientId,
    writable: false,
    enumerable: true,
    configurable: false
  });

  if (typeof window !== "undefined") {
    window.atomsdb = atomsdb;
  } else {
    global.atomsdb = atomsdb;
  }
})(typeof window !== "undefined" ? window : globalThis);
