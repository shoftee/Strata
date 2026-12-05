"""The page's /metrics poll (web/poller.js), run as is under node with a stand-in fetch, timer and document: one poll a second
while the tab is shown, none while it is hidden; the Load / Unload hold (a poll that started before the POST answered cannot
take its state back; PR #3550 by sakuumomo); the key toast once; "Server not reachable" on the third failure in a row.

    python -m unittest serve.test_web_poller -v
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent / "web"
NODE = shutil.which("node")

# A stand-in page: fetchMetrics() answers from `answers` in order (a {status, live} object, or "fail" for a network error);
# each answer can be held back (pending) until the steps release it, so two polls can be in flight at once.
HARNESS = """
const {createPoller, holdStep, metricsAgree} = require(%s);
const log = [], timers = [], pending = [];
let hidden = false;
const reply = (a) => a === "fail" ? Promise.reject(new Error("down"))
  : Promise.resolve({status: a.status || 200, ok: (a.status || 200) < 400, json: async () => ({live: a.live})});
const io = {
  fetchMetrics: () => new Promise((resolve, reject) => pending.push((a) => reply(a).then(resolve, reject))),
  render: (m) => log.push(`render ${m.live.state}`),
  keyNeeded: (first) => log.push(`key ${first}`),
  unreachable: () => log.push("unreachable"),
  turn: (n) => {},
  hidden: () => hidden,
  later: (fn) => { timers.push(fn); log.push("timer"); },
};
const p = createPoller(io);
const settle = () => new Promise((r) => setTimeout(r, 0));
// answer the oldest poll in flight with a, then let it finish
async function answer(a) { pending.shift()(a); await settle(); await settle(); }
// the timer fires: the next poll starts
function tick() { timers.shift()(); }
"""


def run(steps: str):
    script = HARNESS % json.dumps(str(WEB / "poller.js")) + "(async () => {\n" + steps + \
        "\nprocess.stdout.write(JSON.stringify(log));\n})();"
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=60, check=True)
    return json.loads(out.stdout)


@unittest.skipUnless(NODE, "node is needed to run the page's own code")
class Polling(unittest.TestCase):
    def test_a_shown_tab_polls_every_second(self):
        self.assertEqual(run("p.start(); await answer({live: {state: 'idle'}}); tick(); await answer({live: {state: 'reading'}});"),
                         ["render idle", "timer", "render reading", "timer"])

    def test_a_hidden_tab_stops_and_polls_at_once_when_shown(self):
        got = run("p.start(); hidden = true; await answer({live: {state: 'idle'}});\n"
                  "p.shown(); log.push(`in flight ${pending.length}`);\n"           # still hidden: nothing
                  "hidden = false; p.shown(); p.shown(); log.push(`in flight ${pending.length}`);")
        self.assertEqual(got, ["render idle", "in flight 0", "in flight 1"])     # no timer while hidden, one poll when shown

    def test_showing_a_tab_whose_loop_never_stopped_starts_no_second_loop(self):
        got = run("p.start(); hidden = true; hidden = false; p.shown(); log.push(`in flight ${pending.length}`);")
        self.assertEqual(got, ["in flight 1"])

    def test_the_key_toast_once_and_unreachable_on_the_third_failure(self):
        got = run("p.start(); await answer({status: 401}); tick(); await answer({status: 401});\n"
                  "for (const a of ['fail', {status: 500}, 'fail', 'fail']) { tick(); await answer(a); }\n"
                  "tick(); await answer({live: {state: 'idle'}});\n"
                  "for (const a of ['fail', 'fail', 'fail']) { tick(); await answer(a); }")
        self.assertEqual([x for x in got if x != "timer"],
                         ["key true", "key false", "unreachable", "render idle", "unreachable"])


@unittest.skipUnless(NODE, "node is needed to run the page's own code")
class LoadUnloadHold(unittest.TestCase):
    def test_a_poll_started_before_the_post_cannot_take_its_state_back(self):
        got = run("p.start(); await answer({live: {state: 'generating'}}); tick();\n"   # this poll is in flight when ...
                  "p.hold('unloaded'); log.push(`now ${p.latest().live.state}`);\n"     # ... the Unload POST answers
                  "await answer({live: {state: 'idle'}});\n"                            # the stale answer: dropped
                  "log.push(`still ${p.latest().live.state}`);\n"
                  "tick(); await answer({live: {state: 'idle'}});")                     # started after: taken, the hold ends
        self.assertEqual([x for x in got if x != "timer"], ["render generating", "now unloaded", "still unloaded", "render idle"])

    def test_an_early_poll_that_agrees_ends_the_hold(self):
        got = run("p.start(); await answer({live: {state: 'unloaded'}}); tick();\n"
                  "p.hold('idle'); await answer({live: {state: 'generating'}});")
        self.assertEqual([x for x in got if x != "timer"], ["render unloaded", "render generating"])

    def test_the_held_state_clears_the_queue_and_keeps_the_rest(self):
        got = run("p.start(); await answer({live: {state: 'generating', queued: 2, waiting_slot: 1, tok_s: 9}});\n"
                  "p.hold('unloaded'); log.push(p.latest().live);")
        self.assertEqual(got[-1], {"state": "unloaded", "queued": 0, "waiting_slot": 0, "tok_s": 9})

    def test_hold_step(self):
        got = run("for (const [hold, epoch, live] of [[null, 5, {state: 'idle'}], [{state: 'unloaded', after: 5}, 5, {state: 'idle'}],\n"
                  "  [{state: 'unloaded', after: 5}, 5, {state: 'unloaded'}], [{state: 'unloaded', after: 5}, 6, {state: 'idle'}],\n"
                  "  [{state: 'idle', after: 5}, 4, {}]]) log.push(holdStep(hold, epoch, live));\n"
                  "log.push([metricsAgree({state: 'reading'}, 'idle'), metricsAgree({state: 'unloaded'}, 'idle'), metricsAgree({}, 'idle')]);")
        self.assertEqual(got, [{"keep": True, "hold": None}, {"keep": False, "hold": {"state": "unloaded", "after": 5}},
                               {"keep": True, "hold": None}, {"keep": True, "hold": None},
                               {"keep": False, "hold": {"state": "idle", "after": 5}}, [True, False, False]])


class PageWiring(unittest.TestCase):
    def test_the_page_uses_the_poller(self):
        app = (WEB / "app.js").read_text(encoding="utf-8")
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index('<script src="web/poller.js"></script>'), html.index('<script src="web/app.js"></script>'))
        self.assertIn('document.addEventListener("visibilitychange", poller.shown);', app)
        self.assertIn("poller.start();", app)
        self.assertEqual(app.count('poller.hold("'), 2)                  # Load and Unload
        self.assertNotIn("setTimeout(poll", app)                          # the loop is the poller's alone


if __name__ == "__main__":
    unittest.main()
