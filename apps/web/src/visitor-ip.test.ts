import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { CLIENT_IP_HEADER, PROXY_SECRET_HEADER, headersForApi, type HostEnv } from "./visitor-ip.ts";

const SECRET = "test-proxy-secret";
const VERCEL: HostEnv = { VERCEL: "1", API_PROXY_SECRET: SECRET };
const RENDER: HostEnv = { RENDER: "true", API_PROXY_SECRET: SECRET };
const UNKNOWN_HOST: HostEnv = { API_PROXY_SECRET: SECRET };

function forwarded(env: HostEnv, sent: Record<string, string>) {
  const headers = headersForApi(new Headers(sent), env);
  return { visitor: headers.get(CLIENT_IP_HEADER), secret: headers.get(PROXY_SECRET_HEADER) };
}

const NOTHING = { visitor: null, secret: null };
const SPOOF = { "cf-connecting-ip": "203.0.113.99" };
// What a visitor sends to forge the website's own headers.
const FORGED = { [CLIENT_IP_HEADER]: "203.0.113.50", [PROXY_SECRET_HEADER]: "forged" };

describe("on Vercel", () => {
  test("a visitor's own CF-Connecting-IP is not vouched for", () => {
    assert.deepEqual(forwarded(VERCEL, SPOOF), NOTHING);
  });

  test("X-Forwarded-For names the visitor, with the secret", () => {
    assert.deepEqual(forwarded(VERCEL, { "x-forwarded-for": "198.51.100.7" }), {
      visitor: "198.51.100.7",
      secret: SECRET,
    });
  });

  test("X-Forwarded-For wins over a spoofed CF-Connecting-IP", () => {
    assert.deepEqual(forwarded(VERCEL, { ...SPOOF, "x-forwarded-for": "198.51.100.7" }), {
      visitor: "198.51.100.7",
      secret: SECRET,
    });
  });

  test("X-Real-IP alone is not read", () => {
    assert.deepEqual(forwarded(VERCEL, { "x-real-ip": "198.51.100.7" }), NOTHING);
  });
});

describe("on Render", () => {
  test("CF-Connecting-IP names the visitor, with the secret", () => {
    assert.deepEqual(forwarded(RENDER, { "cf-connecting-ip": "198.51.100.7" }), {
      visitor: "198.51.100.7",
      secret: SECRET,
    });
  });

  test("X-Forwarded-For alone is not vouched for", () => {
    assert.deepEqual(forwarded(RENDER, { "x-forwarded-for": "198.51.100.7" }), NOTHING);
  });
});

describe("on a host we cannot vouch for", () => {
  const sent = { ...SPOOF, "x-forwarded-for": "198.51.100.7", "x-real-ip": "198.51.100.8" };

  test("no platform flag forwards nothing", () => {
    assert.deepEqual(forwarded(UNKNOWN_HOST, sent), NOTHING);
  });

  test("both platform flags at once forward nothing", () => {
    assert.deepEqual(forwarded({ ...VERCEL, RENDER: "true" }, sent), NOTHING);
  });

  test("a platform flag with an unexpected value forwards nothing", () => {
    assert.deepEqual(forwarded({ VERCEL: "true", API_PROXY_SECRET: SECRET }, sent), NOTHING);
    assert.deepEqual(forwarded({ RENDER: "1", API_PROXY_SECRET: SECRET }, sent), NOTHING);
  });
});

describe("without the secret", () => {
  for (const [name, env, sent] of [
    ["Vercel", { VERCEL: "1" }, { "x-forwarded-for": "198.51.100.7" }],
    ["Render", { RENDER: "true" }, { "cf-connecting-ip": "198.51.100.7" }],
    ["Vercel, empty secret", { VERCEL: "1", API_PROXY_SECRET: "" }, { "x-forwarded-for": "198.51.100.7" }],
  ] as const) {
    test(`${name} forwards nothing`, () => {
      assert.deepEqual(forwarded(env, sent), NOTHING);
    });
  }
});

describe("a value that cannot be one address is not forwarded", () => {
  for (const value of ["", "   ", "198.51.100.7, 203.0.113.9", "198.51.100.7,203.0.113.9", "198.51 .100.7"]) {
    test(JSON.stringify(value), () => {
      assert.deepEqual(forwarded(VERCEL, { "x-forwarded-for": value }), NOTHING);
    });
  }

  test("the trusted header sent twice", () => {
    const sent = new Headers();
    sent.append("x-forwarded-for", "198.51.100.7");
    sent.append("x-forwarded-for", "203.0.113.9");
    assert.equal(headersForApi(sent, VERCEL).get(CLIENT_IP_HEADER), null);
  });
});

describe("the website's own headers sent by a visitor are always removed", () => {
  for (const [name, env, extra] of [
    ["Vercel, visitor named", VERCEL, { "x-forwarded-for": "198.51.100.7" }],
    ["Vercel, nothing to vouch for", VERCEL, SPOOF],
    ["Render, visitor named", RENDER, { "cf-connecting-ip": "198.51.100.7" }],
    ["unknown host", UNKNOWN_HOST, SPOOF],
    ["no secret", { VERCEL: "1" }, { "x-forwarded-for": "198.51.100.7" }],
  ] as const) {
    test(name, () => {
      assert.deepEqual(forwarded(env, { ...FORGED, ...extra }), forwarded(env, extra));
    });
  }
});

test("other request headers pass through unchanged", () => {
  const headers = headersForApi(new Headers({ accept: "application/json", "x-forwarded-for": "198.51.100.7" }), VERCEL);
  assert.equal(headers.get("accept"), "application/json");
  assert.equal(headers.get("x-forwarded-for"), "198.51.100.7");
});
