import assert from "node:assert/strict";
import test from "node:test";
import { panelBounds, savedPanelRatio } from "../src/lib/documentPanelWidth.ts";

test("keeps space for chat and preview on either side of the drag range", () => {
  assert.deepEqual(panelBounds(1200), { min: 320, max: 840 });
  assert.deepEqual(panelBounds(680), { min: 320, max: 320 });
  assert.deepEqual(panelBounds(510), { min: 240, max: 240 });
});

test("restores only usable preferences", () => {
  for (const value of [null, "", "0", "1", "-1", "NaN", "Infinity", "corrupt"]) {
    assert.equal(savedPanelRatio(value), null);
  }
  assert.equal(savedPanelRatio("0.625"), 0.625);
});
