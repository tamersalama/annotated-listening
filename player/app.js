(function () {
  "use strict";

  // window.PIECE comes from <slug>/data.js (tools/build.py). ?mvt=N picks the first movement
  // shown (1-based). Movements that share one video switch in place as the video plays.
  const PIECE = window.PIECE;
  let MVT_INDEX = (function () {
    let n = 1;
    try { n = parseInt(new URLSearchParams(location.search).get("mvt"), 10) || 1; } catch (e) {}
    return Math.min(Math.max(n, 1), PIECE.movements.length) - 1;
  })();
  // Per-movement state; loadMovement() replaces all of it.
  let DATA, REF, OFFSET, DURATION, cues, STORY, chapters;

  const KIND = {
    story:      { label: "Story",        color: "var(--story)" },
    theme:      { label: "Theme",        color: "var(--theme)" },
    tip:        { label: "Listening tip", color: "var(--tip)" },
    instrument: { label: "Instrument",   color: "var(--instrument)" },
    form:       { label: "Form",         color: "var(--form)" },
    craft:      { label: "Craft",        color: "var(--craft)" },
    context:    { label: "Background",   color: "var(--context)" }
  };

  function loadMovement(i) {
    MVT_INDEX = i;
    DATA = PIECE.movements[i];
    REF = DATA.reference;
    OFFSET = REF.movementStartSeconds;       // video time where this movement begins (from score-map.json)
    DURATION = REF.movementDurationSeconds;
    cues = DATA.cues.map((c) => {
      const k = KIND[c.kind] || KIND.story;
      return Object.assign({}, c, { color: k.color, kindLabel: k.label });
    });
    STORY = DATA.story || { intro: null, chapters: [] };
    chapters = STORY.chapters;
  }
  loadMovement(MVT_INDEX);
  const scoreRef = (s) => s ? (/^[A-Z]$/.test(s.mark) ? "Score: letter " + s.mark + " · p. " + s.page : "Score: p. " + s.page) : "";

  const ICON_REPLAY = '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/></svg>';
  const mark = (n) => '<span class="mark">' + n + '</span>';

  const $ = (id) => document.getElementById(id);
  const PHONE = window.matchMedia ? window.matchMedia("(max-width: 640px)") : { matches: false };
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (ch) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));

  function fmt(sec) {
    sec = Math.max(0, Math.floor(Number(sec) || 0));
    return Math.floor(sec / 60) + ":" + String(sec % 60).padStart(2, "0");
  }

  // ---------- DOM references ----------
  const els = {
    holder: $("yt-holder"),
    unmuteBtn: $("unmute-btn"),
    unmuteLabel: $("unmute-label"),
    stageMessage: $("stage-message"),
    msgTitle: $("msg-title"),
    msgSub: $("msg-sub"),
    overlay: $("overlay"),
    ovInner: $("ov-inner"),
    ovTag: $("ov-tag"),
    ovReading: $("ov-reading"),
    ovCounter: $("ov-counter"),
    ovStory: $("ov-story"),
    ovCaption: $("ov-caption"),
    ovNote: $("ov-note"),
    seatMap: $("seat-map"),
    stageRole: $("stage-role"),
    demoBtn: $("demoBtn"),
    notesBtn: $("notesBtn"),
    overlayBtn: $("overlayBtn"),
    curTime: $("curTime"),
    durTime: $("durTime"),
    timeline: $("timeline"),
    progress: $("progress"),
    timelineCues: $("timeline-cues"),
    timelineLabels: $("timeline-labels"),
    timelineLegend: $("timeline-legend"),
    castGrid: $("cast-grid"),
    replayPrompts: $("replay-prompts"),
    cueList: $("cue-list"),
    cueCount: $("cue-count"),
    sources: $("sources"),
    storyTitle: $("story-title"),
    storyIntro: $("story-intro"),
    storyCredit: $("story-credit"),
    chapterList: $("chapter-list"),
    timelineChapters: $("timeline-chapters"),
    ovChapter: $("ov-chapter"),
    ovScore: $("ov-score"),
    scoreBtn: $("scoreBtn")
  };

  // ---------- Movement header + switcher ----------
  const NUMBER_WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight"];
  function renderMovement() {
    const pg = DATA.page || {};
    const setText = (id, v) => { const el = $(id); if (el && v) el.textContent = v; };
    if (pg.heading) $("piece-heading").innerHTML = pg.heading;
    setText("piece-sub", pg.sub);
    if (!yt.titleShown) setText("frame-title", pg.frameTitle);
    setText("msg-sub", pg.loadingNote);
    setText("start-note", pg.startNote);
    const frame = $("yt-frame");
    if (frame && pg.iframeTitle) frame.title = pg.iframeTitle;
    const n = PIECE.themes.length;
    setText("cast-sub", "Know these " + (NUMBER_WORDS[n] || n) + " voices and the " +
      (DATA.movement ? "movement" : "music") + " tells a story");

    const nav = $("mvt-nav");
    if (!nav || PIECE.movements.length < 2) return;
    nav.innerHTML = '<span class="mvt-nav-label">Movement</span>' + PIECE.movements.map((m, i) => {
      const label = ((m.page && m.page.label) || String(i + 1)).replace(/^Movement\s+/i, "");
      const title = (m.page && m.page.label ? m.page.label : "Movement " + (i + 1)) + (m.movementTitle ? ": " + m.movementTitle : "");
      return `<a href="${esc(mvtHref(i))}" data-mvt="${i}"${i === MVT_INDEX ? ' aria-current="page"' : ""} title="${esc(title)}">${esc(label)}</a>`;
    }).join("");
    nav.hidden = false;
  }

  function mvtHref(i) {
    try { const sp = new URLSearchParams(location.search); sp.set("mvt", String(i + 1)); return "?" + sp.toString(); }
    catch (e) { return "?mvt=" + (i + 1); }
  }

  // Same video: swap the page's content in place (and seek, unless the video took us there).
  // Another video: load that movement's page.
  function switchMovement(i, opts) {
    opts = opts || {};
    if (i === MVT_INDEX || i < 0 || i >= PIECE.movements.length) return;
    if (PIECE.movements[i].reference.videoId !== REF.videoId) { location.href = mvtHref(i); return; }
    loadMovement(i);
    try { history.replaceState(null, "", mvtHref(i)); } catch (e) {}
    activeChapterId = undefined;
    state.activeId = undefined;
    state.replayEndAt = null;
    renderMovement();
    renderStory();
    renderCast();
    renderReplayPrompts();
    renderTimeline();
    renderCueList();
    renderSources();
    sizeBand();
    setYouTubeLink();
    if (opts.seek) seekTo(0, { autoplay: opts.autoplay !== false });
    else renderAt(opts.at || 0);
  }

  // The movement (sharing the current video) that contains this video time, or -1.
  function movementAtVideoTime(abs) {
    for (let i = 0; i < PIECE.movements.length; i++) {
      const r = PIECE.movements[i].reference;
      if (r.videoId === REF.videoId && abs >= r.movementStartSeconds && abs < r.movementStartSeconds + r.movementDurationSeconds) return i;
    }
    return -1;
  }

  // ---------- Story ----------
  function renderStory() {
    const intro = STORY.intro;
    $("story-card").hidden = !intro;
    if (intro) {
      els.storyTitle.textContent = intro.title;
      els.storyIntro.innerHTML = intro.paragraphs.map((p) => `<p>${esc(p)}</p>`).join("");
      els.storyCredit.textContent = intro.credit || "";
    }
    els.chapterList.innerHTML = chapters.map((ch, i) =>
      `<li class="chapter-item" data-id="${ch.id}" tabindex="0" role="button" aria-label="Jump to chapter ${i + 1}: ${esc(ch.title)}">
         ${mark(i + 1)}
         <div>
           <div class="chapter-head"><h3>${esc(ch.title)}</h3><span class="chapter-time">${fmt(ch.start)}</span><span class="score-only chapter-score">${esc(scoreRef(ch.score))}</span></div>
           <p>${esc(ch.text)}</p>
         </div>
       </li>`).join("");
    els.timelineChapters.innerHTML = chapters.map((ch, i) => {
      const left = (ch.start / DURATION) * 100;
      const width = ((ch.end - ch.start) / DURATION) * 100;
      return `<button class="tl-chapter" type="button" data-id="${ch.id}" style="left:${left}%;width:${width}%" title="${esc(ch.title)} · ${fmt(ch.start)}">${mark(i + 1)}<span class="tl-title">${esc(ch.title)}</span></button>`;
    }).join("");
  }

  let activeChapterId = null;
  function setChapter(t) {
    const idx = chapters.findIndex((c) => t >= c.start && t < c.end);
    const ch = idx >= 0 ? chapters[idx] : null;
    const id = ch ? ch.id : null;
    if (id === activeChapterId) return;
    activeChapterId = id;
    els.ovChapter.innerHTML = ch ? mark(idx + 1) + '<span class="tl-title">' + esc(ch.title) + "</span>" : "";
    els.ovStory.textContent = ch ? ch.text : "";
    els.chapterList.querySelectorAll(".chapter-item").forEach((el) => el.classList.toggle("active", el.dataset.id === id));
    els.timelineChapters.querySelectorAll(".tl-chapter").forEach((el) => el.classList.toggle("active", el.dataset.id === id));
  }

  // ---------- Static content rendered from JSON ----------
  function renderCast() {
    els.castGrid.innerHTML = PIECE.themes.map((t) =>
      `<div class="cast-item">
         <h3>${esc(t.name)}</h3>
         <p>${esc(t.description)}</p>
       </div>`).join("");
  }

  function renderReplayPrompts() {
    els.replayPrompts.innerHTML = DATA.replayPrompts.map((r) =>
      `<button class="replay-btn" type="button" data-from="${r.from}" data-to="${r.to}">
         ${ICON_REPLAY}<span class="r-label">${esc(r.label)}</span><span class="r-time">${fmt(r.from)}–${fmt(r.to)}</span>
       </button>`).join("");
  }

  function renderTimeline() {
    els.durTime.textContent = fmt(DURATION);
    els.timeline.setAttribute("aria-valuemax", String(Math.round(DURATION)));

    const marks = [0, DURATION / 4, DURATION / 2, (3 * DURATION) / 4, DURATION];
    els.timelineLabels.innerHTML = marks.map((t) => `<span>${fmt(t)}</span>`).join("");

    const used = new Set(cues.map((c) => c.kind));
    const legend = Object.keys(KIND).filter((k) => used.has(k)).map((k) => KIND[k]);
    els.timelineLegend.innerHTML = legend.map((k) =>
      `<span class="legend-dot" style="--kind-color:${k.color}">${esc(k.label)}</span>`).join("");

    els.timelineCues.innerHTML = cues.map((c) => {
      const left = clamp((c.start / DURATION) * 100, 0, 100);
      const width = Math.max(0.8, ((c.end - c.start) / DURATION) * 100);
      return `<button class="seg" type="button" data-id="${c.id}"
                style="left:${left}%;width:${width}%;--kind-color:${c.color}"
                title="${fmt(c.start)} — ${esc(c.kindLabel)}"
                aria-label="Jump to ${fmt(c.start)}: ${esc(c.kindLabel)}"></button>`;
    }).join("");
  }

  function sourceLabel(url) {
    const s = (PIECE.sources || []).find((x) => x.url === url);
    return s ? s.label : url;
  }

  function renderCueList() {
    els.cueCount.textContent = cues.length + " cues · " + fmt(DURATION);
    els.cueList.innerHTML = cues.map((c) => {
      const replay = c.replay
        ? `<button class="cue-replay has-replay" type="button" data-replay="${c.id}">${ICON_REPLAY}Replay ${fmt(c.replay.from)}–${fmt(c.replay.to)}</button>`
        : "";
      return `<li class="cue-item" data-id="${c.id}" tabindex="0" role="button"
                  aria-label="${fmt(c.start)} ${esc(c.kindLabel)}${c.interpretation ? " (a reading)" : ""}: ${esc(c.caption)}"
                  style="--kind-color:${c.color}">
                <span class="cue-time">${fmt(c.start)}</span>
                <div class="cue-body">
                  <div class="cue-meta">
                    <span class="cue-dot"></span>
                    <span class="cue-kind">${esc(c.kindLabel)}</span>
                    ${c.interpretation ? '<span class="cue-reading">· a reading</span>' : ""}
                    <span class="cue-dur">${Math.round(c.end - c.start)}s</span>
                  </div>
                  <p class="cue-text">${esc(c.caption)}</p>
                  ${c.note ? `<p class="cue-note">${esc(c.note)}</p>` : ""}
                  ${c.source ? `<p class="cue-note cue-source"><a href="${esc(c.source)}" target="_blank" rel="noopener noreferrer">Source: ${esc(sourceLabel(c.source))}</a></p>` : ""}
                  <p class="cue-score score-only">${esc(scoreRef(c.score))}</p>
                  ${replay}
                </div>
              </li>`;
    }).join("");
  }

  function renderSources() {
    els.sources.innerHTML = PIECE.sources.map((s) =>
      `<a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.label)}</a>`).join("");
  }

  // ---------- Playback + overlay state ----------
  const state = {
    mode: "loading",        // "loading" | "youtube" | "demo"
    playerReady: false,
    demoTime: 0,
    demoPlaying: false,
    userChoseDemo: false,
    lastTime: 0,
    activeId: null,
    replayEndAt: null,
    lastTs: 0,
    // Notes start off on phones (the band is already tall there), on elsewhere.
    notesOn: !PHONE.matches,
    ytMuted: true,          // mirrors the player's reported state (infoDelivery.muted), never guessed
    tapHint: false          // mobile fallback: ask for a tap on YouTube's own play button
  };

  // ---------- Sound ----------
  // Desktop browsers let a click on this page unmute the embed. iOS Safari (and some
  // Android browsers) do not: the click is not passed into the cross-origin iframe, so
  // unMute is refused or the video is paused. The player reports what really happened,
  // so we check after a moment and, if sound is still off, reload the player unmuted at
  // the same spot and ask for one tap on YouTube's play button — a tap inside the video
  // is allowed to start sound everywhere.
  let unmuteCheckTimer = null;

  function updateUnmuteBtn() {
    const ready = state.playerReady && state.mode === "youtube";
    const show = ready && (state.ytMuted || state.tapHint);
    els.unmuteBtn.hidden = !show;
    els.unmuteBtn.classList.toggle("hint", show && state.tapHint);
    els.unmuteLabel.textContent = state.tapHint ? "Tap play in the video for sound" : "Tap to unmute";
  }

  function unmuteYouTube(fromButton) {
    if (!state.ytMuted || !state.playerReady || state.mode !== "youtube") return;
    ytSend("unMute", []);
    ytSend("setVolume", [80]);
    if (!fromButton) return;
    window.clearTimeout(unmuteCheckTimer);
    unmuteCheckTimer = window.setTimeout(checkUnmuted, 1200);
  }

  function checkUnmuted() {
    if (state.mode !== "youtube") return;
    if (!yt.mutedKnown && yt.playerState === 1) {
      // This player never reported its mute state; it is still playing, so trust the unmute.
      state.ytMuted = false;
    } else if (state.ytMuted) {
      reloadUnmuted();
    } else if (yt.playerState === 2) {
      // Unmuted, but the browser paused it for lack of a direct tap on the video.
      state.tapHint = true;
    }
    updateUnmuteBtn();
  }

  function reloadUnmuted() {
    const at = Math.max(OFFSET, Math.floor(yt.currentTime || OFFSET));
    state.ytMuted = false;
    state.tapHint = true;
    yt.playerState = -1;
    yt.frame.src = embedUrl({ autoplay: "0", mute: "0", start: String(at) });
  }

  function scrollCueIntoView(el) {
    const list = els.cueList;
    const r = el.getBoundingClientRect();
    const lr = list.getBoundingClientRect();
    if (r.top < lr.top + 6) list.scrollTop += r.top - lr.top - 6;
    else if (r.bottom > lr.bottom - 6) list.scrollTop += r.bottom - lr.bottom + 6;
  }

  function roleLine(cue) {
    const insts = (cue && cue.instruments) || [];
    const leads = insts.filter((i) => i.role === "melody").map((i) => i.name);
    const others = insts.filter((i) => i.role !== "melody").map((i) => i.name);
    const group = (label, names, melody) => {
      const instruments = names.map((name) => `<span class="role-name">${esc(name)}</span>`);
      return `<span class="role-group"><b${melody ? ' class="melody"' : ""}>${label}</b> ${instruments.join(' <span class="role-plus">+</span> ')}</span>`;
    };
    const parts = [];
    if (leads.length) parts.push(group("Melody", leads, true));
    if (others.length) parts.push(group(leads.length ? "With" : "Playing", others, false));
    return parts.join(" ");
  }

  function renderStageNow(cue) {
    const insts = (cue && cue.instruments) || [];
    const seats = els.seatMap ? els.seatMap.querySelectorAll(".seat") : [];
    const allSeats = [];
    seats.forEach((el) => allSeats.push(el.dataset.seat));

    if (!cue) {
      els.stageRole.innerHTML = "";
      seats.forEach((el) => el.classList.remove("active", "lead"));
      return;
    }

    els.stageRole.innerHTML = roleLine(cue);

    const active = new Set();
    const lead = new Set();
    insts.forEach((i) => {
      const seatsFor = (i.seats || []).indexOf("all") !== -1 ? allSeats : (i.seats || []);
      seatsFor.forEach((s) => {
        if (!s) return;
        active.add(s);
        if (i.role === "melody") lead.add(s);
      });
    });
    seats.forEach((el) => {
      const tokens = String(el.dataset.seat || "").split(/\s+/).filter(Boolean);
      el.classList.toggle("active", tokens.some((t) => active.has(t)));
      el.classList.toggle("lead", tokens.some((t) => lead.has(t)));
    });
  }

  function setActive(cue) {
    state.activeId = cue ? cue.id : null;
    renderStageNow(cue);

    if (cue) {
      els.ovInner.style.setProperty("--kind-color", cue.color);
      els.ovTag.textContent = cue.kindLabel;
      els.ovReading.hidden = !cue.interpretation;
      const idx = cues.findIndex((c) => c.id === cue.id);
      els.ovCounter.textContent = (idx + 1) + " / " + cues.length;
      els.ovCaption.textContent = cue.caption;
      els.ovNote.textContent = cue.note || "";
      els.ovScore.textContent = scoreRef(cue.score);
      els.overlay.classList.toggle("show-notes", state.notesOn && !!cue.note);
    }

    els.cueList.querySelectorAll(".cue-item").forEach((el) => {
      el.classList.toggle("active", el.dataset.id === state.activeId);
    });
    els.timelineCues.querySelectorAll(".seg").forEach((el) => {
      el.classList.toggle("active", el.dataset.id === state.activeId);
    });

    if (cue) {
      const el = els.cueList.querySelector('.cue-item[data-id="' + cue.id + '"]');
      if (el) scrollCueIntoView(el);
    }
  }

  // The band keeps one height for the whole movement: the tallest any cue needs at
  // the current width and settings. Cue changes then never push the page around;
  // only a resize, a font swap or the Notes / Score toggles re-measure it.
  let bandWidth = 0;
  function sizeBand() {
    const inner = els.ovInner;
    const width = inner.offsetWidth;
    bandWidth = width;
    if (!width) return;                       // captions switched off
    const probe = inner.cloneNode(true);
    probe.removeAttribute("id");
    probe.querySelectorAll("[id]").forEach((el) => el.removeAttribute("id"));
    probe.setAttribute("aria-hidden", "true");
    probe.style.cssText = "position:absolute;left:0;top:0;width:" + width + "px;min-height:0;visibility:hidden;pointer-events:none";
    const part = (cls) => probe.querySelector("." + cls);
    const pChapter = part("ov-chapter"), pTag = part("ov-tag"), pReading = part("ov-reading"), pCounter = part("ov-counter");
    const pStory = part("ov-story"), pCaption = part("ov-caption"), pNote = part("ov-note"), pScore = part("ov-score");
    els.overlay.appendChild(probe);
    let tallest = 0;
    cues.forEach((c, i) => {
      const ci = chapters.findIndex((ch) => c.start >= ch.start && c.start < ch.end);
      const ch = chapters[ci];
      pChapter.innerHTML = ch ? mark(ci + 1) + '<span class="tl-title">' + esc(ch.title) + "</span>" : "";
      pStory.textContent = ch ? ch.text : "";
      pTag.textContent = c.kindLabel;
      pReading.hidden = !c.interpretation;
      pCounter.textContent = (i + 1) + " / " + cues.length;
      pCaption.textContent = c.caption;
      pNote.textContent = c.note || "";
      pNote.style.display = state.notesOn && c.note ? "block" : "none";
      pScore.textContent = scoreRef(c.score);
      tallest = Math.max(tallest, probe.offsetHeight);
    });
    probe.remove();
    inner.style.minHeight = tallest + "px";
  }

  function renderAt(t) {
    t = clamp(Number(t) || 0, 0, DURATION);
    state.lastTime = t;

    els.curTime.textContent = fmt(t);
    els.progress.style.width = ((t / DURATION) * 100).toFixed(3) + "%";
    els.timeline.setAttribute("aria-valuenow", String(Math.round(t)));

    setChapter(t);
    const cue = cues.find((c) => t >= c.start && t < c.end) || null;
    if ((cue ? cue.id : null) !== state.activeId) setActive(cue);

  }

  // The demo clock is only a fallback for when the YouTube video can't load
  // (opened from disk, embed blocked, very slow network). Its play/pause button
  // appears only then; with the video playing there is nothing to choose.
  function updateModeUI() {
    const fallback = state.mode === "demo";
    els.demoBtn.hidden = !fallback;
    if (fallback) {
      els.demoBtn.textContent = state.playerReady
        ? "Back to the video"
        : (state.demoPlaying ? "Pause demo clock" : "Play demo clock");
      els.demoBtn.classList.add("primary");
    }
  }

  function showStageMessage(title, sub, isDemo) {
    els.msgTitle.textContent = title;
    els.msgSub.textContent = sub;
    els.stageMessage.classList.toggle("demo", !!isDemo);
    els.stageMessage.classList.remove("hidden");
  }

  function hideStageMessage() {
    els.stageMessage.classList.add("hidden");
  }

  function seekTo(sec, opts) {
    opts = opts || {};
    const autoplay = opts.autoplay !== false;
    const target = clamp(Number(sec) || 0, 0, DURATION);
    if (!opts.keepReplayEnd) state.replayEndAt = null;

    if (state.mode === "youtube" && state.playerReady) {
      ytSeek(OFFSET + target);
      if (autoplay) ytPlay();
      renderAt(target);
    } else if (state.mode === "demo") {
      state.demoTime = target;
      state.demoPlaying = !!autoplay;
      renderAt(target);
      updateModeUI();
    } else {
      state.demoTime = target;
      renderAt(target);
    }
  }

  function replayRange(from, to) {
    state.replayEndAt = to;
    seekTo(from, { autoplay: true, keepReplayEnd: true });
  }

  function replayCue(cue) {
    if (cue && cue.replay) replayRange(cue.replay.from, cue.replay.to);
  }

  function enterDemoFrom(time, autoplay, userChoice) {
    state.mode = "demo";
    document.body.classList.add("demo-mode");
    state.userChoseDemo = !!userChoice;
    state.demoTime = clamp(time || 0, 0, DURATION);
    state.demoPlaying = autoplay !== false;
    state.replayEndAt = null;
    if (state.playerReady) ytPause();
    showStageMessage(
      "Demo clock preview",
      "No video needed — captions advance in real time. Use the timeline, cue sheet or replay buttons to jump.",
      true
    );
    updateModeUI();
    updateUnmuteBtn();
  }

  function enterYouTube() {
    state.mode = "youtube";
    document.body.classList.remove("demo-mode");
    state.demoPlaying = false;
    state.userChoseDemo = false;
    state.replayEndAt = null;
    hideStageMessage();
    updateModeUI();
    updateUnmuteBtn();
  }

  // ---------- YouTube embed via postMessage (no iframe_api replacement; keeps referrerpolicy) ----------
  const YT_ORIGIN = "https://www.youtube.com";
  const yt = {
    frame: $("yt-frame"),
    currentTime: 0,
    playerState: -1,
    loaded: false,
    mutedKnown: false,
    didInitialSeek: false,
    lastPoll: 0,
    seekGuardUntil: 0
  };

  function ytPost(payload) {
    if (!yt.frame || !yt.frame.contentWindow) return;
    try {
      yt.frame.contentWindow.postMessage(JSON.stringify(payload), YT_ORIGIN);
    } catch (e) {}
  }

  function ytSend(func, args) {
    ytPost({ event: "command", func: func, args: args || [] });
  }

  function ytListen() {
    ytPost({ event: "listening", id: "yt-frame", channel: "widget" });
  }

  function ytSeek(absoluteSeconds) {
    yt.currentTime = absoluteSeconds;
    yt.seekGuardUntil = performance.now() + 1500;   // ignore stale times the player reports just after a seek
    ytSend("seekTo", [absoluteSeconds, true]);
  }

  function ytPlay() {
    ytSend("playVideo", []);
  }

  function ytPause() {
    ytSend("pauseVideo", []);
  }

  function getYouTubeRelTime() {
    if (!state.playerReady) return null;
    const t = yt.currentTime;
    if (typeof t !== "number" || isNaN(t)) return null;
    return clamp(t - OFFSET, 0, DURATION);
  }

  function onPlayerReady() {
    if (state.playerReady) return;
    state.playerReady = true;
    if (!yt.didInitialSeek) {
      yt.didInitialSeek = true;
      if (yt.currentTime < OFFSET - 5) ytSeek(OFFSET);
    }
    if (state.mode === "loading" || (state.mode === "demo" && !state.userChoseDemo)) {
      enterYouTube();
      ytPlay();
    } else {
      updateModeUI();
    }
    updateUnmuteBtn();
  }

  function fallBackToDemo(title) {
    if (state.playerReady) return;
    state.playerReady = false;
    enterDemoFrom(state.lastTime || 0, true, false);
    showStageMessage(
      title || "Video unavailable here",
      "Showing the demo clock instead — the annotations still run on the same timeline.",
      true
    );
  }

  // ?rec=1 — clean recording mode: no YouTube control bar, no mouse cursor over the page.
  const RECORDING = /[?&]rec=1\b/.test(location.search);
  if (RECORDING) document.documentElement.classList.add("rec-mode");

  function embedUrl(overrides) {
    const params = new URLSearchParams(Object.assign({
      enablejsapi: "1",
      autoplay: "1",
      mute: "1",
      start: String(OFFSET),
      rel: "0",
      modestbranding: "1",
      playsinline: "1",
      iv_load_policy: "3"
    }, RECORDING ? { controls: "0", disablekb: "1" } : {}, overrides || {}));
    if (location.protocol === "http:" || location.protocol === "https:") {
      params.set("origin", location.origin);
    }
    return "https://www.youtube.com/embed/" + encodeURIComponent(REF.videoId) + "?" + params.toString();
  }

  function initYouTubePlayer() {
    if (!yt.frame) return;
    yt.frame.addEventListener("load", function () {
      yt.loaded = true;
      ytListen();
      window.setTimeout(ytListen, 500);
      window.setTimeout(ytListen, 1500);
    });
    yt.frame.src = embedUrl();
    window.setTimeout(function () {
      if (!state.playerReady && state.mode === "loading") {
        fallBackToDemo("YouTube is slow to load");
      }
    }, 8000);
  }

  window.addEventListener("message", function (event) {
    if (event.origin !== YT_ORIGIN || !yt.frame || event.source !== yt.frame.contentWindow) return;
    let data;
    try {
      data = typeof event.data === "string" ? JSON.parse(event.data) : event.data;
    } catch (e) {
      return;
    }
    if (!data || typeof data !== "object") return;
    if (data.event === "infoDelivery" && data.info) {
      if (typeof data.info.currentTime === "number") yt.currentTime = data.info.currentTime;
      if (typeof data.info.playerState === "number") yt.playerState = data.info.playerState;
      // Show the video's own YouTube title in the frame strip once the player reports it.
      const vd = data.info.videoData;
      if (vd && vd.title && !yt.titleShown) {
        yt.titleShown = true;
        const ft = $("frame-title");
        if (ft) ft.textContent = vd.author ? vd.title + " · " + vd.author : vd.title;
      }
      if (typeof data.info.volume === "number") yt.volume = data.info.volume;
      let soundChanged = false;
      if (typeof data.info.muted === "boolean") {
        yt.mutedKnown = true;
        soundChanged = data.info.muted !== state.ytMuted;
        state.ytMuted = data.info.muted;
      }
      if (state.tapHint && yt.playerState === 1 && !state.ytMuted) {
        state.tapHint = false;
        soundChanged = true;
      }
      if (soundChanged) updateUnmuteBtn();
      if (window.recordPlayback && typeof data.info.currentTime === "number") {
        const now = performance.now();
        const audible = state.mode === "youtube" && yt.playerState === 1 &&
          !state.ytMuted && yt.volume !== 0 && now > yt.seekGuardUntil && !RECORDING;
        window.recordPlayback(audible ? movementAtVideoTime(yt.currentTime) : -1,
          yt.currentTime, now);
      }
      if (!state.playerReady) onPlayerReady();
    } else if (data.event === "onReady") {
      if (!state.playerReady) onPlayerReady();
    }
  });

  // ---------- Main clock loop ----------
  function tick(ts) {
    if (!state.lastTs) state.lastTs = ts;
    let dt = (ts - state.lastTs) / 1000;
    state.lastTs = ts;
    if (!(dt > 0) || dt > 1) dt = 0;

    if (state.mode === "demo") {
      if (state.demoPlaying) {
        state.demoTime += dt;
        if (state.replayEndAt != null && state.demoTime >= state.replayEndAt) {
          state.demoTime = state.replayEndAt;
          state.demoPlaying = false;
          state.replayEndAt = null;
          updateModeUI();
        } else if (state.demoTime >= DURATION) {
          if (MVT_INDEX + 1 < PIECE.movements.length &&
              PIECE.movements[MVT_INDEX + 1].reference.videoId === REF.videoId) {
            switchMovement(MVT_INDEX + 1);
            state.demoTime = 0;
          } else {
            state.demoTime = DURATION;
            state.demoPlaying = false;
            updateModeUI();
          }
        }
      }
      renderAt(state.demoTime);
    } else if (state.mode === "youtube") {
      if (state.playerReady && ts > yt.seekGuardUntil) {
        const abs = yt.currentTime;
        if (abs < OFFSET || abs >= OFFSET + DURATION) {
          const j = movementAtVideoTime(abs);
          if (j >= 0) switchMovement(j, { at: abs - PIECE.movements[j].reference.movementStartSeconds });
        }
      }
      const t = getYouTubeRelTime();
      if (t !== null) {
        if (state.replayEndAt != null && t >= state.replayEndAt) {
          ytPause();
          state.replayEndAt = null;
        }
        renderAt(t);
      }
      if (yt.loaded && ts - yt.lastPoll > 250) {
        yt.lastPoll = ts;
        ytSend("getCurrentTime", []);
      }
    }
    window.requestAnimationFrame(tick);
  }

  // ---------- Controls ----------
  const jumpChapter = (e) => {
    const el = e.target.closest("[data-id]");
    if (!el) return;
    const ch = chapters.find((c) => c.id === el.dataset.id);
    if (ch) seekTo(ch.start, true);
  };
  els.chapterList.addEventListener("click", jumpChapter);
  els.chapterList.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); jumpChapter(e); } });
  els.timelineChapters.addEventListener("click", jumpChapter);

  els.replayPrompts.addEventListener("click", (e) => {
    const btn = e.target.closest(".replay-btn");
    if (!btn) return;
    replayRange(Number(btn.dataset.from), Number(btn.dataset.to));
  });

  const mvtNav = $("mvt-nav");
  if (mvtNav) mvtNav.addEventListener("click", (e) => {
    const a = e.target.closest("a[data-mvt]");
    if (!a || e.metaKey || e.ctrlKey || e.shiftKey) return;   // let modified clicks open a new tab
    e.preventDefault();
    switchMovement(Number(a.dataset.mvt), { seek: true });
  });

  els.timeline.addEventListener("click", function (e) {
    const seg = e.target.closest(".seg");
    if (seg) {
      e.stopPropagation();
      const cue = cues.find((c) => c.id === seg.dataset.id);
      if (cue) seekTo(cue.start, true);
      return;
    }
    const rect = els.timeline.getBoundingClientRect();
    const frac = clamp((e.clientX - rect.left) / rect.width, 0, 1);
    seekTo(frac * DURATION, true);
  });

  els.timeline.addEventListener("keydown", function (e) {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    seekTo(state.lastTime + (e.key === "ArrowRight" ? 2 : -2), true);
  });

  els.cueList.addEventListener("click", function (e) {
    const replayBtn = e.target.closest(".cue-replay");
    if (replayBtn) {
      e.stopPropagation();
      const cue = cues.find((c) => c.id === replayBtn.dataset.replay);
      if (cue) replayCue(cue);
      return;
    }
    const item = e.target.closest(".cue-item");
    if (!item) return;
    const cue = cues.find((c) => c.id === item.dataset.id);
    if (cue) seekTo(cue.start, true);
  });

  els.cueList.addEventListener("keydown", function (e) {
    if (e.key !== "Enter" && e.key !== " ") return;
    if (e.target.closest(".cue-replay")) return;
    const item = e.target.closest(".cue-item");
    if (!item) return;
    e.preventDefault();
    const cue = cues.find((c) => c.id === item.dataset.id);
    if (cue) seekTo(cue.start, true);
  });

  els.demoBtn.addEventListener("click", function () {
    if (state.mode === "demo") {
      if (state.playerReady) {
        state.userChoseDemo = false;
        state.demoPlaying = false;
        state.replayEndAt = null;
        ytSeek(OFFSET + state.demoTime);
        enterYouTube();
        ytPlay();
      } else {
        state.demoPlaying = !state.demoPlaying;
        updateModeUI();
      }
    }
  });

  els.unmuteBtn.addEventListener("click", function (e) {
    e.stopPropagation();
    unmuteYouTube(true);
  });

  // Any click on the page also tries to unmute (works on desktop). This listens for
  // "click", not "pointerdown": a touch pointerdown is not a user activation, so mobile
  // browsers would refuse the unmute — and the old code then hid the button anyway.
  document.addEventListener("click", function (e) {
    if (e.target === els.unmuteBtn) return;
    unmuteYouTube(false);
  }, true);

  els.notesBtn.setAttribute("aria-pressed", String(state.notesOn));
  els.overlay.classList.toggle("show-notes", state.notesOn);

  // On phones, keep the listening view together and put the full movement
  // description by the timeline. Move the existing nodes on breakpoint changes.
  function placePlayerDetails() {
    const host = PHONE.matches ? els.overlay : $("frame-strip");
    if (host && els.unmuteBtn.parentNode !== host) host.appendChild(els.unmuteBtn);
    const sub = $("piece-sub");
    if (PHONE.matches) els.timelineChapters.before(sub);
    else $("piece-heading").after(sub);
  }
  placePlayerDetails();
  if (PHONE.addEventListener) PHONE.addEventListener("change", placePlayerDetails);
  else if (PHONE.addListener) PHONE.addListener(placePlayerDetails);

  els.notesBtn.addEventListener("click", function () {
    state.notesOn = !state.notesOn;
    els.notesBtn.setAttribute("aria-pressed", String(state.notesOn));
    els.overlay.classList.toggle("show-notes", state.notesOn);
    sizeBand();
  });

  els.overlayBtn.addEventListener("click", function () {
    const next = els.overlayBtn.getAttribute("aria-pressed") === "false";
    els.overlayBtn.setAttribute("aria-pressed", String(next));
    document.body.classList.toggle("hide-overlay", !next);
    sizeBand();
  });

  els.scoreBtn.addEventListener("click", function () {
    const next = els.scoreBtn.getAttribute("aria-pressed") !== "true";
    els.scoreBtn.setAttribute("aria-pressed", String(next));
    document.body.classList.toggle("show-score", next);
    try { localStorage.setItem("antar.showScore", next ? "1" : "0"); } catch (e) {}
    sizeBand();
  });
  try { if (localStorage.getItem("antar.showScore") === "1") els.scoreBtn.click(); } catch (e) {}

  // ---------- Init ----------
  renderMovement();
  renderStory();
  renderCast();
  renderReplayPrompts();
  renderTimeline();
  renderCueList();
  renderSources();
  renderAt(0);
  updateModeUI();

  sizeBand();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(sizeBand);
  if (window.ResizeObserver) {
    new ResizeObserver(() => { if (els.ovInner.offsetWidth !== bandWidth) sizeBand(); }).observe(els.ovInner);
  } else {
    window.addEventListener("resize", sizeBand);
  }
  function setYouTubeLink() {
    const ytLink = $("yt-link");
    if (ytLink) ytLink.href = "https://www.youtube.com/watch?v=" + encodeURIComponent(REF.videoId) + "&t=" + Math.floor(OFFSET) + "s";
  }
  setYouTubeLink();

  if (location.protocol === "file:") {
    // YouTube's embed refuses file:// (missing http referrer / error 153), so local previews use the demo clock.
    enterDemoFrom(0, true, false);
    updateModeUI();
    showStageMessage(
      "Local preview · demo clock",
      "Opened from disk, so the YouTube embed is skipped. Serve over http(s) or deploy to play the video — the captions run on this local timeline.",
      true
    );
  } else {
    initYouTubePlayer();
  }
  window.requestAnimationFrame(tick);
})();
