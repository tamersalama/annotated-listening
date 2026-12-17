// "Which piece next?" — Tally popup with ref/piece passthrough.
(function () {
  var FORM_ID = "6DdlJO";
  var PIECE = (window.PIECE && window.PIECE.slug) || "unknown";
  var NUDGE_AFTER_SECONDS = 120; // 2 min of listening time on the page

  function cleanRef(v) {
    return String(v || "").toLowerCase().replace(/[^a-z0-9_-]/g, "").slice(0, 32);
  }
  var ref = "direct";
  try { ref = cleanRef(new URLSearchParams(location.search).get("ref")) || "direct"; } catch (e) {}
  // Links that don't carry ?ref= still get a channel when the referrer names one.
  if (ref === "direct") {
    try {
      var host = new URL(document.referrer).hostname.replace(/^www\./, "");
      if (/(^|\.)ycombinator\.com$/.test(host)) ref = "hn";
      else if (/(^|\.)reddit\.com$/.test(host) || /(^|\.)redd\.it$/.test(host)) ref = "reddit";
      else if (/(^|\.)(x|twitter)\.com$/.test(host) || /(^|\.)t\.co$/.test(host)) ref = "x";
      else if (/(^|\.)youtube\.com$/.test(host) || /(^|\.)youtu\.be$/.test(host)) ref = "youtube";
    } catch (e) {}
  }

  // GoatCounter custom events (no-op until count.js loads; ignored on localhost).
  function track(name) {
    try { if (window.goatcounter && window.goatcounter.count) window.goatcounter.count({ path: PIECE + "/" + name, title: name, event: true }); } catch (e) {}
  }

  // Record the channel in GoatCounter so X/direct are no longer "unknown".
  window.addEventListener("load", function () { if (ref !== "direct") track("ref-" + ref); });

  function seen() { try { return localStorage.getItem("tally-nudged") === "1"; } catch (e) { return false; } }
  function markSeen() { try { localStorage.setItem("tally-nudged", "1"); } catch (e) {} }

  function open(source) {
    track("form-open-" + (source || "button"));
    // Support the published field name until Tally is republished with "piece".
    var fields = { ref: ref, piece: PIECE, "piece=antar": PIECE };
    var opts = {
      hiddenFields: fields,
      onSubmit: function () { markSeen(); track("form-submit"); }
    };
    if (window.Tally && window.Tally.openPopup) window.Tally.openPopup(FORM_ID, opts);
    else window.open("https://tally.so/r/" + FORM_ID + "?" + new URLSearchParams(fields), "_blank", "noopener");
  }

  function nudge() {
    if (seen()) return;
    markSeen();
    track("nudge-shown");
    var el = document.getElementById("next-nudge");
    if (el) el.hidden = false;
  }

  document.addEventListener("click", function (e) {
    var nb = e.target.closest("[data-next-piece]");
    if (nb) { e.preventDefault(); open(nb.closest("#next-nudge") ? "nudge" : nb.closest(".made-by") ? "footer" : "header"); return; }
    if (e.target.closest("#unmute-btn")) track("unmute");
    if (e.target.closest("#demoBtn")) track("demo-clock");
    if (e.target.closest("#scoreBtn")) track("score-details");
    if (e.target.closest("#yt-link")) track("youtube-out");
    if (e.target.closest("#chapter-list, #timeline-chapters")) track("chapter-jump");
    if (e.target.closest("#next-nudge-close")) { document.getElementById("next-nudge").hidden = true; return; }
    // A replay click alone does not establish playback.
    if (e.target.closest(".replay-btn, .cue-replay")) track("replay");
  });

  // Media seconds, including repeats. Completion uses distinct seconds so looping
  // one passage or jumping to the end cannot stand in for a full movement.
  var previous, lastMovement, total = 0, movements = [], transitions = new Set();
  function startMovement(index) {
    if (lastMovement == null) {
      track("play-start");
      try {
        var key = "annotated-listening-last-piece";
        var from = sessionStorage.getItem(key);
        if (from && from !== PIECE) track("cross-piece");
        sessionStorage.setItem(key, PIECE);
      } catch (e) {}
    }
    if (lastMovement != null && lastMovement !== index) {
      var change = "movement-" + (lastMovement + 1) + "-to-" + (index + 1);
      if (!transitions.has(change)) { transitions.add(change); track(change); }
    }
    lastMovement = index;
  }
  window.recordPlayback = function (index, time, now) {
    var prev = previous;
    previous = index < 0 ? null : { index: index, time: time, now: now };
    if (!prev || prev.index !== index) return;
    var delta = time - prev.time, elapsed = (now - prev.now) / 1000;
    // Reject seeks and stale reports. Allow up to double-speed playback.
    if (delta <= 0 || elapsed > 3 || delta > 2 * elapsed + 0.35) return;
    var refData = window.PIECE.movements[index].reference;
    var at = time - refData.movementStartSeconds;
    var duration = refData.movementDurationSeconds;
    var m = movements[index] || (movements[index] = { heard: new Set(), seconds: 0 });
    for (var s = Math.floor(at - delta) + 1; s <= at; s++) m.heard.add(s);
    m.seconds += delta;
    var before = total;
    total += delta;
    var prefix = "movement-" + (index + 1);
    if (m.seconds >= 2 && lastMovement !== index) {
      startMovement(index);
      if (!m.started) { m.started = true; track(prefix + "-start"); }
    }
    if (!m.complete && at >= duration - 3 && m.heard.size >= duration * 0.9) {
      m.complete = true;
      track(prefix + "-complete");
    }
    [60, 180, 300, 480].forEach(function (sec) {
      if (total >= sec && before < sec) track("play-" + sec + "s");
    });
    if (total >= NUDGE_AFTER_SECONDS && before < NUDGE_AFTER_SECONDS) nudge();
  };
})();
