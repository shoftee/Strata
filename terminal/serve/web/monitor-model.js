/* The Monitor's view model: what the server is doing right now, worked out once per poll from /metrics' `live` block and the
   page's own state (a Load or Unload in flight, a local turn or image waiting on the engine). The header pills, the Model state
   card, its badges, the Speed and Prefill cards and the Context fill card all draw from this one answer, so they cannot tell
   different stories (a pill saying "queued" beside a gauge saying "reading" was the kind of bug this replaces).

   Pure: no DOM, no clock, no globals but the i18n tr() (i18n.js, loaded first). The page loads it as a script; the tests
   require() it under node (serve/test_web_monitor_model.py). */
(function (root) {
  "use strict";
  const tr = (key, english, vars) => (root.tr ? root.tr(key, english, vars) : english);
  // the page's fmt (app.js), kept apart so this file needs nothing from app.js
  const fmt = (n, d = 0) => (n == null || Number.isNaN(n) ? "–" : Number(n).toLocaleString(undefined, {maximumFractionDigits: d, minimumFractionDigits: d}));
  const cap = (s) => s[0].toUpperCase() + s.slice(1);

  // requests waiting their turn: for the engine (queued) and, with --parallel, for the control lines or a free slot
  // (waiting_slot: in flight on the server but not yet reading); an older server sends only the first
  const queuedOf = (live) => (live ? (live.queued || 0) + (live.waiting_slot || 0) : 0);

  // the rows of the multi-slot views: every batch slot, then each request in flight outside a slot (live.requests): the one
  // on the solo path, and those waiting for the control lines or a free slot. A server without live.requests: slots only.
  function slotRows(live) {
    const rows = ((live && live.slots) || []).map((s) => ({...s, name: `Slot ${s.slot}`}));
    for (const r of (live && live.requests) || []) {
      if (r.where === "slot") continue;
      rows.push({...r, name: r.where === "solo" ? "Solo" : r.where === "waiting" ? "Queue" : "Busy"});
    }
    return rows;
  }

  // a row's context in the gauge's parts: cached (the reused prefix), read so far, and the answer so far
  function slotParts(s) {
    if (s.state === "idle") return {cached: s.context_tokens || s.held_tokens || 0, read: 0, answer: 0};
    const p = s.prompt_tokens || 0, cached = Math.min(s.reused || 0, p);
    const read = s.state === "reading" ? Math.min(Math.max(0, (s.prompt_read || 0) - cached), p - cached) : p - cached;
    return {cached, read, answer: s.state === "reading" ? 0 : Math.max(0, s.generated || 0)};
  }

  // The Context fill gauge (#4636, from PR #4636 by thisisspartan): the window split into what the engine already had cached,
  // what is being read, the answer so far and what is free. While a request runs it reads the live row (reused is the RESUME
  // prefix; prompt_read counts the reused part too); idle, the last request's prompt and answer show as cached, but only while
  // that request's engine process is the one running now (after a restart the cache is gone). A request larger than the window
  // scales the parts down and turns the percent red; 85 % and above is amber. `on` is the Model-state key: reading and
  // generating light their row, a queued request says so.
  function contextParts(live, eng, last, on) {
    const ctx = eng.max_context || 0;
    let cached = 0, read = 0, answer = 0;
    if (live.state === "reading" || live.state === "generating") {
      const p = live.prompt_tokens || 0;
      cached = Math.min(live.reused || 0, p);
      read = live.state === "generating" ? p - cached
           : Math.min(Math.max(0, (live.prompt_read || 0) - cached), p - cached);
      answer = live.state === "generating" ? Math.max(0, live.generated || 0) : 0;
    } else if (live.state === "idle" && last && !(eng.gen != null && last.gen != null && last.gen !== eng.gen)) {
      cached = (last.prompt_tokens || 0) + (last.output_tokens || 0);
    }
    const used = cached + read + answer, scale = ctx > 0 && used > ctx ? ctx / used : 1;
    const pct = ctx ? Math.round(Math.min(1, used / ctx) * 100) : null;
    // the gauge draws the running request whenever there is one, so its row stays lit and the queue note is left out even
    // while another request waits behind it (`on` says "queued" then)
    const running = live.state === "reading" || live.state === "generating";
    const doing = running ? live.state : on;
    return {ctx, cached, read, answer, used, free: Math.max(0, ctx - used), scale, pct,
            tone: ctx > 0 && used > ctx ? "danger" : pct != null && pct >= 85 ? "warn" : "",
            now: doing === "reading" ? "read" : doing === "generating" ? "answer" : null, queued: on === "queued" && !running};
  }

  // one row of the multi-slot Model state view
  const ROW_NAME = {reading: "Reading prompt", decoding: "Decoding", idle: "Idle", waiting: "Waiting for a slot"};
  function stateRow(s) {
    const active = s.state !== "idle" && s.state !== "waiting";
    const reading = s.state === "reading" && s.prompt_tokens ? Math.min(100, (100 * (s.prompt_read || 0)) / s.prompt_tokens) : null;
    return {
      name: s.name, state: s.state,
      label: s.state === "decoding" && s.phase ? cap(s.phase) : (ROW_NAME[s.state] || s.state),
      // no max_tokens (0: the rest of the context) has no end to measure against: an empty bar, as the single view shows
      pct: s.state === "decoding" ? (s.max_tokens > 0 ? Math.min(100, (100 * (s.generated || 0)) / s.max_tokens) : 0)
         : reading != null ? reading : 0,
      detail: s.state === "decoding" ? `${fmt(s.generated || 0)} tok${s.tok_s ? ` · ${fmt(s.tok_s, 1)} t/s` : ""}`
            : reading != null ? `${fmt(s.prompt_read || 0)} / ${fmt(s.prompt_tokens)} tok`
            : active || s.state === "waiting" ? `${fmt(s.prompt_tokens || 0)} tok`
            : `${fmt(s.context_tokens || s.held_tokens || 0)} tok`,
    };
  }

  // the one-request Model state view: a label, the line under it and the progress bar
  function singleState(live, ui, imageNow) {
    const last = ui.last;
    if (ui.modelOp === "load" || (ui.localTurn && live.state === "unloaded" && !imageNow))
      return {label: "Loading", detail: "The model is loading.", pct: 0, tone: ""};
    if (imageNow && ["unloaded", "reading", "generating", "idle"].includes(live.state))
      return live.state === "unloaded" ? {label: "Loading", detail: "The model is loading.", pct: 0, tone: ""}
                                       : {label: "Generating image", detail: "An image is generating. It finishes on its own.", pct: 0, tone: ""};
    if (ui.modelOp === "unload") return {label: "Unloading", detail: "Freeing the GPU.", pct: 0, tone: ""};
    if (live.state === "reading") {
      if (!live.prompt_total) return {label: "Reading prompt", detail: `${fmt(live.prompt_tokens)} tokens`, pct: 0, tone: "info"};
      const pct = (100 * live.prompt_read) / live.prompt_total;
      return {label: "Reading prompt", detail: `${fmt(live.prompt_read)} / ${fmt(live.prompt_total)} tokens · ${fmt(pct)}%`, pct, tone: "info"};
    }
    if (live.state === "generating")
      return {label: live.phase ? cap(live.phase) : "Generating", tone: "",
              pct: live.max_tokens ? Math.min(100, (100 * live.generated) / live.max_tokens) : 0,
              detail: `${fmt(live.generated)} tokens · ${fmt(live.tok_s, 1)} tok/s`};
    if (live.state === "unloaded") return {label: "Unloaded", detail: "Load brings it back. A message does too.", pct: 0, tone: ""};
    return {label: "Waiting for a request", pct: 0, tone: "",
            detail: last ? `last: ${fmt(last.output_tokens)} tokens${lastDecode(last) != null ? ` at ${fmt(lastDecode(last), 1)} tok/s` : ""}` : ""};
  }

  // the header pills: one per running row in the multi view, else one for the request (and the queue beside it)
  function pills(live, ui, view, rows, imageNow) {
    const queued = queuedOf(live) > 0 ? ["queued", tr("pill.queued", "{n} queued", {n: queuedOf(live)})] : null;
    if (ui.modelOp === "load") return [["idle", tr("model.loading", "Loading…")]];
    if (ui.modelOp === "unload") return [["idle", tr("model.unloading", "Unloading…")]];
    if (live.state === "unloaded" && (ui.localTurn || ui.imageBusy)) return [["idle", tr("model.loading", "Loading…")]];
    if (view === "multi") {
      const list = rows.filter((s) => s.state !== "idle" && s.state !== "waiting").map((s) => s.state === "reading"
        ? ["reading", s.prompt_tokens ? tr("pill.readingPct", "Reading prompt · {pct}%", {pct: Math.round((100 * (s.prompt_read || 0)) / s.prompt_tokens)})
                                      : tr("pill.reading", "Reading prompt")]
        : ["generating", s.tok_s ? tr("pill.generating", "Generating · {rate} tok/s", {rate: fmt(s.tok_s, 1)})
                                 : tr("pill.generatingPlain", "Generating")]);
      if (queued) list.push(queued);
      return list.length ? list : [["idle", tr("pill.idle", "Idle")]];
    }
    let one;
    if (imageNow) {
      one = ["reading", tr("pill.image", "Generating image…")];
    } else if (live.state === "reading") {
      const pct = live.prompt_total ? Math.round((100 * live.prompt_read) / live.prompt_total) : null;
      one = ["reading", pct != null ? tr("pill.readingPct", "Reading prompt · {pct}%", {pct}) : tr("pill.reading", "Reading prompt")];
    } else if (live.state === "generating") {
      one = ["generating", tr("pill.generating", "Generating · {rate} tok/s", {rate: fmt(live.tok_s, 1)})];
    } else if (live.state === "unloaded") {
      one = ["idle", tr("pill.unloaded", "Unloaded")];
    } else {
      one = ["idle", tr("pill.idle", "Idle")];
    }
    // a queue behind a running request is said beside it, not instead of it; with nothing running it is the whole story
    const running = imageNow || live.state === "reading" || live.state === "generating";
    return !queued ? [one] : running ? [one, queued] : [queued];
  }

  // #8545: a request's first token comes with the prefill, the decode rate is about the tokens after it, so a one-token
  // request's decode_tok_s is a few milliseconds of bookkeeping (it read thousands of tokens a second): not a sample.
  function lastDecode(last) {
    return last && last.output_tokens > 1 && Number.isFinite(last.decode_tok_s) ? last.decode_tok_s : null;
  }

  // The Speed and Prefill cards. Idle: not the last request's speed (one request is noisy) but the run's average from the
  // server's totals (token-weighted, the same figure the engine's DONE lines and Prometheus report). Live stays live.
  // #8545: when every request gave one token (output_tokens == requests) there is no run average either.
  function speedCards(live, ui) {
    const {totals, last} = ui;
    const avgDecode = totals && totals.decode_ms > 0 && totals.output_tokens > Math.max(1, totals.requests || 0) ? totals.output_tokens / (totals.decode_ms / 1000) : null;
    const lastSpeed = lastDecode(last);
    const readTokens = totals ? totals.prompt_tokens - (totals.reused || 0) : 0;
    const avgPrefill = totals && totals.prompt_ms > 0 && readTokens > 0 ? readTokens / (totals.prompt_ms / 1000) : null;
    const running = live.state === "reading" || live.state === "generating";
    const several = (live.running || 0) >= 2;
    const decode = live.state === "generating" ? live.tok_s : avgDecode != null ? avgDecode : lastSpeed;
    // the live prefill figure only while a request runs; unloaded (or idle) falls back to the run average like the label says
    const prefill = running ? live.prefill_tok_s_mean
                  : avgPrefill != null ? avgPrefill
                  : last && last.prompt_ms > 0 ? Math.max(0, last.prompt_tokens - (last.reused || 0)) / (last.prompt_ms / 1000) : null;
    return {
      speed: {value: decode == null ? null : fmt(decode, 1),
              label: live.state === "generating" ? (several ? "Decode now · all requests" : "Decode now")
                   : avgDecode != null ? "Decode · run average" : lastSpeed != null ? "Decode last request" : "Decode"},
      // with several running, the figure is the newest running request's own (the slot rows have the others')
      prefill: {value: prefill == null ? null : fmt(prefill),
                label: several && running ? "Prefill · newest request"
                     : live.state === "reading" ? "Prefill now" : live.state === "generating" ? "Prefill this request"
                     : avgPrefill != null ? "Prefill · run average" : last ? "Prefill last request" : "Prefill"},
    };
  }

  // the multi-slot view stays up this long after running drops below 2, so a request ending and the next starting does
  // not flicker it back to the single view
  const MULTI_HOLD_MS = 2000;

  // The Speed card's min and max (#4968, from PR #4968 by noahark): the slowest and the fastest of the newest SPEED_KEPT
  // requests, the same window the server keeps (GET /metrics?requests=all, newest last in its deque of 500). Every polled
  // request goes into the window and the oldest past SPEED_KEPT drop out, so an extreme the server has let go of is gone here
  // too. A new totals window (a server restart) starts afresh, and asks for one full pull (pullAll).
  const SPEED_KEPT = 500;
  function keepNewest(map, cap) {
    if (map.size <= cap) return map;
    const rows = [...map.values()].sort((a, b) => (a.time || 0) - (b.time || 0));
    return new Map(rows.slice(-cap).map((r) => [r.id, r]));
  }
  const prefillOf = (r) => (r.prompt_ms > 0 && r.prompt_tokens != null && r.prompt_tokens - (r.reused || 0) > 0
                            ? (r.prompt_tokens - (r.reused || 0)) / (r.prompt_ms / 1000) : null);
  function speedRange(rows) {
    const out = {};
    for (const [key, get] of [["decode", (r) => r.decode_tok_s], ["prefill", prefillOf]]) {
      const v = rows.map(get).filter((x) => x != null && x > 0);
      out[key] = v.length ? {min: Math.min(...v), max: Math.max(...v), n: v.length} : null;
    }
    return out;
  }
  // state: the previous answer (null at first); since: the totals window's start. Answers {rows, since, pullAll, range}.
  function speedStep(state, requests, since) {
    const fresh = !state || state.since !== since;
    const rows = new Map(fresh ? [] : state.rows);
    for (const r of requests || []) if (r.id != null) rows.set(r.id, r);
    const kept = keepNewest(rows, SPEED_KEPT);
    return {rows: kept, since, pullAll: fresh, range: speedRange([...kept.values()])};
  }

  // Power and temperature averages (#4968): a sample is taken at each poll while the server is working (queued, reading or
  // generating; idle time is left out) and weighs the seconds since the poll before it, at most HW_GAP_S, so a page that polled
  // less often (a background tab, another tab of this page) neither drops that time nor lets one sample stand for minutes. A
  // new totals window or another model (key) starts the averages afresh. They cover what this page has watched.
  const HW_GAP_S = 2;
  function hwAverages(samples) {
    let secs = 0, pw = 0, ps = 0;
    const cols = samples.reduce((n, s) => Math.max(n, s.t.length), 0), tw = Array(cols).fill(0), ts = Array(cols).fill(0);
    for (const s of samples) {
      secs += s.w;
      if (s.p != null) { pw += s.w; ps += s.w * s.p; }
      s.t.forEach((x, c) => { if (x != null) { tw[c] += s.w; ts[c] += s.w * x; } });
    }
    return {seconds: secs, power: pw ? ps / pw : null, temps: tw.map((w, c) => (w ? ts[c] / w : null))};
  }
  function hwSample(win, last, now, hw, working) {
    const w = last == null ? 1 : Math.min(Math.max(now - last, 0), HW_GAP_S);
    if (!working || !w) return win;
    const g = [...(hw.gpus || [])].sort((a, b) => (a.index || 0) - (b.index || 0));
    if (!g.length && hw.gpu_power == null) return win;
    win.push({w, t: g.map((x) => x.temp), p: hw.gpu_power, names: g.map((x) => x.name)});
    return win.length > 21600 ? win.slice(-18000) : win;
  }
  // state: the previous answer (null at first); now in seconds. Answers {win, key, last, avg, names}. The samples array is
  // carried over and appended to (hours of samples are not copied every second): pass each answer only to the next step.
  function hwStep(state, hw, working, key, now) {
    const s = state && state.key === key ? state : {win: [], key, last: null};
    const win = hwSample(s.win, s.last, now, hw || {}, working);
    return {win, key, last: now, avg: hwAverages(win), names: win.length ? win[win.length - 1].names : []};
  }

  /* live: /metrics' live block. ui: the page's state (app.js pageState(): modelOp "load" | "unload" | null, localTurn: a
     chat turn of this page is waiting on the engine, imageBusy: an image request of this page is), last: the newest
     finished request, totals: the server's run totals, now: the clock in ms, multiUntil: the previous answer's multiUntil
     (the hold). The answer's multiUntil goes into the next call. */
  function monitorModel(live, ui) {
    live = live || {};
    ui = ui || {};
    const now = ui.now || 0, several = (live.running || 0) >= 2;
    const multiUntil = several ? now + MULTI_HOLD_MS : (ui.multiUntil || 0);
    const multi = several || now < multiUntil;
    const imageNow = live.phase === "generating an image" ||
      (live.state !== "reading" && live.state !== "generating" && !!ui.imageBusy);
    // the engine is (re)starting for this page: a Load, an image, or a local turn while metrics still say "unloaded"
    const starting = ui.modelOp === "load" || imageNow || (!!ui.localTurn && live.state === "unloaded");
    // every view switches together: pills, the state card and the context card show one request or every slot
    const view = multi && !ui.modelOp && !starting ? "multi" : "single";
    const rows = view === "multi" ? slotRows(live) : [];
    const on = !ui.modelOp && queuedOf(live) > 0 ? "queued" : live.state;
    // the badges: the model's state and the queue; with several slots each busy row lights its own (the engine's
    // "decoding" is the badge's "generating", a request waiting for a slot is "queued"; an idle slot lights nothing)
    const lit = new Set([on, live.state]);
    for (const s of rows) if (s.state !== "idle") lit.add(s.state === "decoding" ? "generating" : s.state === "waiting" ? "queued" : s.state);
    if (starting) lit.delete("unloaded");
    const pillList = pills(live, ui, view, rows, imageNow);
    return {
      view, on, starting, multiUntil,
      badges: [...lit].filter(Boolean),
      pills: pillList,
      // the header refits when the pills' words change; the multi view's rates change every poll, so it refits once
      pillsKey: view === "multi" ? "\u0000slots" : pillList.map(([, text]) => text).join("\u0001"),
      state: view === "multi" ? null : singleState(live, ui, imageNow),
      stateRows: rows.map(stateRow),
      ctxRows: rows.filter((s) => s.state !== "waiting").map((s) => ({...s, parts: slotParts(s)})),
      ...speedCards(live, ui),
    };
  }

  const api = {monitorModel, contextParts, slotRows, slotParts, queuedOf, speedStep, speedRange, keepNewest, hwStep, hwAverages,
               SPEED_KEPT, HW_GAP_S, MULTI_HOLD_MS};
  root.StrataMonitor = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
