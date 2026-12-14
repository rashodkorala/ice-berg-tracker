import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { describeScan, summarizeScan } from "./scan.ts";
import type { Iceberg, IcebergListResponse } from "./types.ts";

function berg(name: string, observedAt: string): Iceberg {
  return {
    name,
    status: "tracked",
    source_glacier: null,
    original_calving_date: null,
    latest_observation: { latitude: 55, longitude: -50, observed_at: observedAt, area_sqnm: 0.07, feed: "iw" },
    created_at: null,
    updated_at: null,
  };
}

const ICEBERGS = [berg("A", "2026-12-13T09:17:00Z"), berg("B", "2026-12-12T21:04:00Z")];

describe("the scan a page describes", () => {
  test("is dated by the scan the response names", () => {
    const summary = summarizeScan({
      count: 2,
      icebergs: ICEBERGS,
      scan: { feed: "iw", scan_date: "2026-12-14T00:00:00Z" },
    });

    assert.deepEqual(summary, { count: 2, scanEnding: "2026-12-14T00:00:00Z", latestSeen: "2026-12-13T09:17:00Z" });
    assert.equal(describeScan(summary), "2 icebergs in the scan ending 14 Dec 2026");
  });

  test("has no date while no scan is registered", () => {
    const summary = summarizeScan({ count: 0, icebergs: [], scan: null });

    assert.deepEqual(summary, { count: 0, scanEnding: null, latestSeen: null });
    assert.equal(describeScan(summary), "0 icebergs");
  });

  test("falls back to the newest detection when an API older than daily scans names none", () => {
    // That API sends no `scan` and puts a `scan_week` on each berg instead.
    const old: IcebergListResponse = JSON.parse(
      JSON.stringify({
        count: 2,
        icebergs: ICEBERGS.map((b) => ({
          ...b,
          latest_observation: { ...b.latest_observation, scan_week: "2026-12-12T00:00:00Z" },
        })),
      }),
    );

    const summary = summarizeScan(old);

    assert.deepEqual(summary, { count: 2, scanEnding: null, latestSeen: "2026-12-13T09:17:00Z" });
    assert.equal(describeScan(summary), "2 icebergs, last seen 13 Dec 2026");
  });
});
