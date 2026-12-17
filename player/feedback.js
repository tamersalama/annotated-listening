// "Which piece next?" — Tally popup with ref/piece passthrough.
(function () {
  var FORM_ID = "6DdlJO";
  var PIECE = (window.PIECE && window.PIECE.slug) || "unknown";
  var NUDGE_AFTER_MS = 120000; // 2 min of listening time on the page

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
    var opts = {
      hiddenFields: { ref: ref, piece: PIECE },
      onSubmit: function () { markSeen(); track("form-submit"); }
    };
    if (window.Tally && window.Tally.openPopup) window.Tally.openPopup(FORM_ID, opts);
    else window.open("https://tally.so/r/" + FORM_ID + "?ref=" + encodeURIComponent(ref) + "&piece=" + PIECE, "_blank", "noopener");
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
    // After someone uses a replay, they're engaged — show the nudge a few seconds later.
    if (e.target.closest(".replay-btn, .cue-replay")) { track("replay"); setTimeout(nudge, 8000); }
  });

  // Count only time while the tab is visible.
  var visibleMs = 0, last = Date.now(), milestones = {};
  setInterval(function () {
    var now = Date.now();
    if (document.visibilityState === "visible") visibleMs += now - last;
    last = now;
    [60, 180, 300, 480].forEach(function (sec) {
      if (visibleMs >= sec * 1000 && !milestones[sec]) { milestones[sec] = true; track("time-" + sec + "s"); }
    });
    if (visibleMs >= NUDGE_AFTER_MS) nudge();
  }, 5000);
})();
