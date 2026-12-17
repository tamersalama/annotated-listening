const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const source = fs.readFileSync("player/feedback.js", "utf8");

function page(slug = "scheherazade", sessionStorage = new Map()) {
  const events = [];
  let clock = 0, click;
  const window = {
    PIECE: { slug, movements: [0, 150].map(start => ({
      reference: { movementStartSeconds: start, movementDurationSeconds: 150 }
    })) },
    addEventListener() {},
    goatcounter: { count: e => events.push(e.path) }
  };
  vm.runInNewContext(source, {
    window, URLSearchParams, location: { search: "?ref=HN" },
    sessionStorage: { getItem: k => sessionStorage.get(k), setItem: (k,v) => sessionStorage.set(k,v) },
    document: { addEventListener: (_, fn) => click = fn, getElementById: () => null }
  });
  return { events, window,
    open: () => click({target: {closest: () => ({closest: () => null})}, preventDefault() {}}),
    play(index, start, end) {
      for (let t = start; t <= end; t++) window.recordPlayback(index, t, clock += 1000);
    }
  };
}

test("inactive playback, seeks and repeats cannot fake completion", () => {
  const p = page();
  p.play(-1, 0, 180);
  p.play(0, 0, 1);
  p.play(0, 149, 149);
  assert.deepEqual(p.events, []);
  for (let i = 0; i < 10; i++) p.play(0, 0, 15);
  p.play(0, 148, 149);
  assert.deepEqual(p.events, ["scheherazade/play-start", "scheherazade/movement-1-start",
    "scheherazade/play-60s", "scheherazade/nudge-shown"]);
});

test("completion, transitions and same-tab cross-piece events are deduplicated", () => {
  const session = new Map();
  const p = page("scheherazade", session);
  p.play(0, 0, 149);
  p.play(1, 150, 155);
  p.play(0, 0, 149);
  p.play(1, 150, 156);
  for (const name of ["movement-1-complete", "movement-1-to-2", "movement-2-start", "play-start"]) {
    assert.equal(p.events.filter(e => e === "scheherazade/" + name).length, 1);
  }
  const q = page("antar", session);
  q.play(0, 0, 5);
  assert.ok(q.events.includes("antar/cross-piece"));
});

test("popup and fallback pass the same piece and channel to Tally", () => {
  const p = page();
  let fields, url;
  p.window.open = link => url = new URL(link);
  p.open();
  p.window.Tally = {openPopup: (_, opts) => fields = opts.hiddenFields};
  p.open();
  assert.deepEqual({...fields}, Object.fromEntries(url.searchParams));
  assert.equal(fields.ref, "hn");
  assert.equal(fields.piece, "scheherazade");
});
