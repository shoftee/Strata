/* The page's /metrics poll (web/poller.js): one request a second while the tab is shown, none while it is hidden, and the
   Load / Unload hold. Every piece of the page it touches comes in as an argument, so the loop runs the same under node with
   a stand-in fetch, timer and document (serve/test_web_poller.py). app.js makes the one poller and draws what it answers. */
(function (root) {
  "use strict";

  // does a /metrics live block already show the state the Load / Unload POST answered with?
  function metricsAgree(live, state) {
    const s = (live && live.state) || "";
    if (state === "unloaded") return s === "unloaded";
    return s !== "" && s !== "unloaded";
  }

  /* After Load or Unload returns, a poll that started earlier can still say the opposite. hold: {state, after} — the POST's
     state and the last poll epoch started before it answered (or null). Answers {keep, hold}: keep the sample or drop it,
     and the hold for the next poll. A poll that agrees, or the first one started after the POST, ends the hold.
     (PR #3550 by sakuumomo) */
  function holdStep(hold, epoch, live) {
    if (!hold) return {keep: true, hold: null};
    const agree = metricsAgree(live, hold.state);
    if (epoch <= hold.after && !agree) return {keep: false, hold};
    return {keep: true, hold: null};
  }

  /* io: fetchMetrics() -> a fetch Response; render(m) draws a sample; keyNeeded(first) on a 401 (first: the first one
     this page has had); unreachable() on the third failure in a row; turn(n) after each poll (n counts them from 1);
     hidden() -> is the tab hidden; later(fn) runs fn in a second.
     Answers {start, shown, latest, take, hold}: start() the loop; shown() for "visibilitychange"; latest() the newest
     sample (or null); take(m) a sample fetched elsewhere; hold(state) after a Load / Unload POST answered. */
  function createPoller(io) {
    let last = null, failures = 0, keyWarned = false, turns = 0, epoch = 0, held = null, waiting = false;

    // a hidden tab polls nothing: the loop stops at its next turn and polls again the moment it is shown
    function next() {
      if (io.hidden()) waiting = true;
      else io.later(poll);
    }
    function shown() {
      if (io.hidden() || !waiting) return;   // still hidden, or the loop never stopped (its timer is still set)
      waiting = false;
      poll();
    }
    async function poll() {
      const mine = ++epoch;
      try {
        const r = await io.fetchMetrics();
        if (r.status === 401) {
          io.keyNeeded(!keyWarned);
          keyWarned = true;
        } else if (r.ok) {
          const m = await r.json();
          const step = holdStep(held, mine, m.live);
          held = step.hold;
          if (step.keep) {
            last = m;
            failures = 0;
            io.render(m);
          }
        } else {
          throw new Error(`HTTP ${r.status}`);
        }
      } catch (e) {
        if (++failures === 3) io.unreachable();
      }
      io.turn(++turns);
      next();
    }
    // the POST's state shows at once, and a poll that started before the POST answered cannot take it back
    function hold(state) {
      last = {...(last || {}), live: {...((last && last.live) || {}), state, queued: 0, waiting_slot: 0}};
      held = {state, after: epoch};
    }
    return {start: poll, shown, latest: () => last, take: (m) => { last = m; }, hold};
  }

  const api = {createPoller, holdStep, metricsAgree};
  root.StrataPoller = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
