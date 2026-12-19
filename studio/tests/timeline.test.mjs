import test from "node:test";
import assert from "node:assert/strict";
import {
  packLines,
  soundLanes,
  pitchName,
  pitchRange,
  timeWindow,
  segment,
  stamp,
} from "../src/timeline.js";

test("song windows are absolute and clip both ends of a note", () => {
  assert.deepEqual(timeWindow(22, 12, 20, 40), {
    left: 20,
    right: 32,
    span: 12,
  });
  assert.deepEqual(timeWindow(59, 12, 20, 40), {
    left: 48,
    right: 60,
    span: 12,
  });
  assert.deepEqual(timeWindow(20, 12, 20, 3), { left: 20, right: 23, span: 3 });
  assert.deepEqual(segment(19, 22, 20, 4), { left: "0%", width: "50%" });
  assert.deepEqual(segment(23, 26, 20, 4), { left: "75%", width: "25%" });
  assert.equal(segment(18, 20, 20, 4), null);
  assert.equal(stamp(59.9999), "1:00.000");
});
test("overlapping lyrics use separate lanes and release lanes at note-off", () => {
  const { rows, count } = packLines([
    { start: 0, end: 4 },
    { start: 1, end: 2 },
    { start: 2, end: 5 },
    { start: 4, end: 6 },
  ]);
  assert.equal(count, 2);
  assert.deepEqual(
    rows.map((line) => line.lane),
    [0, 1, 1, 0],
  );
});
test("MIDI range includes the outer pitches in descending keyboard order", () => {
  assert.equal(pitchName(60), "C4");
  assert.equal(pitchName(61), "C♯4");
  const range = pitchRange([{ pitch: 0 }, { pitch: 127 }]);
  assert.equal(range[0], 127);
  assert.equal(range.at(-1), 0);
});

test("adjacent lines do not wrap on rounding noise, NTO lanes stay tied to channels", () => {
  assert.equal(
    packLines([
      { start: 170, end: 171.14110000000002 },
      { start: 171.1411, end: 172 },
    ]).count,
    1,
  );
  const lanes = soundLanes([0, 2], [{ channel: 0 }]);
  assert.equal(lanes.tops.get(0), 0);
  assert.equal(lanes.tops.get(2), 50);
  assert.equal(lanes.height, 80);
});
