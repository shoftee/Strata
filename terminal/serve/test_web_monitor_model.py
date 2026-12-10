"""The Monitor's view model (web/monitor-model.js): what the header pills, the Model state card and its badges, the Speed and
Prefill cards and the Context card's slot rows say for a given /metrics `live` block and page state. Loads the real file (and
i18n.js, whose tr() it uses) under node with require(); nothing is cut out of the page's source.

    python -m unittest serve.test_web_monitor_model -v
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent / "web"
NODE = shutil.which("node")


def run_model(expr: str, **values):
    """Evaluates `expr` with the model's exports (monitorModel, contextParts, slotRows, slotParts, queuedOf) and `values` in scope."""
    script = (f"require({json.dumps(str(WEB / 'i18n.js'))});\n"
              f"const {{monitorModel, contextParts, slotRows, slotParts, queuedOf}} = require({json.dumps(str(WEB / 'monitor-model.js'))});\n"
              + "".join(f"const {k} = {json.dumps(v)};\n" for k, v in values.items())
              + f"process.stdout.write(JSON.stringify({expr}));")
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=60, check=True)
    return json.loads(out.stdout)


def model(live, multi=False, **ui):
    """multi=True: the multi-slot view is up, the way a poll inside the hold sees it (running may already be below 2)."""
    if multi:
        ui = {"now": 1000, "multiUntil": 2000, **ui}
    return run_model("monitorModel(live, ui)", live=live, ui=ui)


SLOT = {"decoding": lambda slot, **kw: {"slot": slot, "state": "decoding", "generated": 5, "max_tokens": 50, **kw},
        "reading": lambda slot, **kw: {"slot": slot, "state": "reading", "prompt_tokens": 200, "prompt_read": 50, **kw},
        "idle": lambda slot, **kw: {"slot": slot, "state": "idle", "held_tokens": 10, **kw}}


@unittest.skipUnless(NODE, "node is needed to run the page's own code")
class MultiHold(unittest.TestCase):
    """The multi-slot view stays up MULTI_HOLD_MS (2 s) after running drops below 2: one request ending and the next starting
    does not flicker it to single. The hold is the model's answer (multiUntil), handed back on the next poll."""
    def polls(self, steps):
        # steps: (ms, running); each poll gets the previous answer's multiUntil
        return run_model("(() => { let until = 0; return steps.map(([now, running]) => {"
                         " const m = monitorModel({state: 'generating', running, slots: []}, {now, multiUntil: until});"
                         " until = m.multiUntil; return [m.view, m.multiUntil]; }); })()", steps=steps)

    def test_held_for_two_seconds_then_single(self):
        got = self.polls([[10_000, 2], [11_000, 1], [11_999, 1], [12_000, 1]])
        self.assertEqual(got, [["multi", 12_000], ["multi", 12_000], ["multi", 12_000], ["single", 12_000]])

    def test_running_again_renews_the_hold(self):
        got = self.polls([[10_000, 3], [11_500, 1], [11_900, 2], [13_000, 1], [14_000, 1]])
        self.assertEqual([v for v, _ in got], ["multi", "multi", "multi", "multi", "single"])
        self.assertEqual(got[2][1], 13_900)

    def test_one_request_never_opens_it(self):
        self.assertEqual(self.polls([[0, 1], [1000, 0]]), [["single", 0], ["single", 0]])


@unittest.skipUnless(NODE, "node is needed to run the page's own code")
class Pills(unittest.TestCase):
    def test_one_request(self):
        self.assertEqual(model({"state": "idle"})["pills"], [["idle", "Idle"]])
        self.assertEqual(model({"state": "unloaded"})["pills"], [["idle", "Unloaded"]])
        self.assertEqual(model({"state": "reading", "prompt_read": 30, "prompt_total": 120})["pills"], [["reading", "Reading prompt · 25%"]])
        self.assertEqual(model({"state": "reading"})["pills"], [["reading", "Reading prompt"]])
        self.assertEqual(model({"state": "generating", "tok_s": 31.25})["pills"], [["generating", "Generating · 31.3 tok/s"]])

    def test_a_queue_is_said_beside_a_running_request_and_alone_when_nothing_runs(self):
        self.assertEqual(model({"state": "generating", "tok_s": 20, "queued": 1, "waiting_slot": 1})["pills"],
                         [["generating", "Generating · 20.0 tok/s"], ["queued", "2 queued"]])
        self.assertEqual(model({"state": "idle", "queued": 3})["pills"], [["queued", "3 queued"]])

    def test_a_load_or_unload_wins_over_everything(self):
        live = {"state": "generating", "tok_s": 20, "queued": 2, "running": 3}
        self.assertEqual(model(live, modelOp="load", multi=True)["pills"], [["idle", "Loading…"]])
        self.assertEqual(model(live, modelOp="unload", multi=True)["pills"], [["idle", "Unloading…"]])
        # a turn of this page (or an image) waiting on the engine while metrics still say unloaded
        self.assertEqual(model({"state": "unloaded", "queued": 1}, localTurn=True)["pills"], [["idle", "Loading…"]])
        self.assertEqual(model({"state": "unloaded"}, imageBusy=True)["pills"], [["idle", "Loading…"]])

    def test_an_image(self):
        self.assertEqual(model({"state": "idle"}, imageBusy=True)["pills"], [["reading", "Generating image…"]])
        self.assertEqual(model({"state": "idle", "phase": "generating an image"})["pills"], [["reading", "Generating image…"]])

    def test_several_slots_get_one_pill_each_and_waiting_and_idle_rows_none(self):
        live = {"state": "generating", "running": 3, "waiting_slot": 1,
                "slots": [SLOT["decoding"](0, tok_s=12.5), SLOT["reading"](1), SLOT["idle"](2)],
                "requests": [{"where": "waiting", "state": "waiting", "prompt_tokens": 9}]}
        self.assertEqual(model(live, multi=True)["pills"],
                         [["generating", "Generating · 12.5 tok/s"], ["reading", "Reading prompt · 25%"], ["queued", "1 queued"]])

    def test_the_multi_view_held_over_idle_slots_says_idle(self):
        live = {"state": "idle", "running": 0, "slots": [SLOT["idle"](0), SLOT["idle"](1)]}
        self.assertEqual(model(live, multi=True)["pills"], [["idle", "Idle"]])

    def test_the_header_refits_on_changed_words_but_not_on_every_multi_view_rate(self):
        self.assertNotEqual(model({"state": "generating", "tok_s": 20})["pillsKey"], model({"state": "idle"})["pillsKey"])
        a = {"state": "generating", "running": 2, "slots": [SLOT["decoding"](0, tok_s=10), SLOT["decoding"](1, tok_s=11)]}
        b = {**a, "slots": [SLOT["decoding"](0, tok_s=12), SLOT["decoding"](1, tok_s=13)]}
        self.assertEqual(model(a, multi=True)["pillsKey"], model(b, multi=True)["pillsKey"])


@unittest.skipUnless(NODE, "node is needed to run the page's own code")
class ViewAndBadges(unittest.TestCase):
    MULTI = {"state": "generating", "running": 2, "slots": [SLOT["decoding"](0), SLOT["idle"](1)],
             "requests": [{"where": "waiting", "state": "waiting", "prompt_tokens": 9}], "waiting_slot": 1}

    def test_every_card_switches_to_the_slot_rows_together(self):
        m = model(self.MULTI, multi=True)
        self.assertEqual(m["view"], "multi")
        self.assertIsNone(m["state"])
        self.assertEqual([r["name"] for r in m["stateRows"]], ["Slot 0", "Slot 1", "Queue"])
        self.assertEqual([r["name"] for r in m["ctxRows"]], ["Slot 0", "Slot 1"])        # a waiting request has no context yet
        self.assertEqual(m["pills"][0][0], "generating")                                  # the pills went multi with them

    def test_a_load_or_an_image_keeps_the_single_view(self):
        for ui in ({"modelOp": "load"}, {"modelOp": "unload"}, {"imageBusy": True}):
            m = model({**self.MULTI, "state": "idle"}, multi=True, **ui)
            self.assertEqual(m["view"], "single", ui)
            self.assertEqual(m["stateRows"], [], ui)

    def test_an_idle_slot_lights_no_badge_and_a_waiting_request_lights_queued(self):
        self.assertEqual(sorted(model(self.MULTI, multi=True)["badges"]), ["generating", "queued"])

    def test_the_engines_decoding_lights_the_generating_badge(self):
        live = {"state": "reading", "running": 2, "slots": [SLOT["decoding"](0), SLOT["reading"](1)]}
        self.assertEqual(sorted(model(live, multi=True)["badges"]), ["generating", "reading"])

    def test_starting_the_engine_does_not_light_unloaded(self):
        self.assertEqual(model({"state": "unloaded"}, modelOp="load")["badges"], [])
        self.assertEqual(model({"state": "unloaded"}, localTurn=True)["badges"], [])
        self.assertEqual(model({"state": "unloaded"})["badges"], ["unloaded"])

    def test_a_queue_behind_a_running_request_lights_both(self):
        self.assertEqual(sorted(model({"state": "generating", "queued": 1})["badges"]), ["generating", "queued"])
        self.assertEqual(model({"state": "generating", "queued": 1}, modelOp="unload")["on"], "generating")


@unittest.skipUnless(NODE, "node is needed to run the page's own code")
class StateCard(unittest.TestCase):
    def rows(self, slots, requests=None):
        return model({"state": "generating", "running": 2, "slots": slots, "requests": requests or []}, multi=True)["stateRows"]

    def test_a_decoding_slot_without_max_tokens_has_an_empty_bar(self):
        self.assertEqual(self.rows([SLOT["decoding"](0, max_tokens=0, generated=40)])[0]["pct"], 0)

    def test_slot_bars(self):
        rows = self.rows([SLOT["decoding"](0, generated=25, max_tokens=100), SLOT["reading"](1), SLOT["idle"](2)])
        self.assertEqual([r["pct"] for r in rows], [25, 25, 0])

    def test_rows_say_the_phase_and_the_progress(self):
        rows = self.rows([SLOT["decoding"](0, phase="thinking", tok_s=12.5), SLOT["idle"](1)],
                         [{"where": "slot", "slot": 0, "state": "decoding"},
                          {"where": "solo", "state": "reading", "prompt_tokens": 100, "prompt_read": 40},
                          {"where": "waiting", "state": "waiting", "prompt_tokens": 70}])
        self.assertEqual([(r["name"], r["label"], r["detail"], r["pct"]) for r in rows],
                         [("Slot 0", "Thinking", "5 tok · 12.5 t/s", 10), ("Slot 1", "Idle", "10 tok", 0),
                          ("Solo", "Reading prompt", "40 / 100 tok", 40), ("Queue", "Waiting for a slot", "70 tok", 0)])

    def test_an_older_server_without_requests_lists_the_slots_only(self):
        self.assertEqual([r["name"] for r in self.rows([SLOT["idle"](0)])], ["Slot 0"])

    def test_one_request(self):
        state = lambda live, **ui: model(live, **ui)["state"]
        self.assertEqual(state({"state": "reading", "prompt_read": 50, "prompt_total": 200}),
                         {"label": "Reading prompt", "detail": "50 / 200 tokens · 25%", "pct": 25, "tone": "info"})
        self.assertEqual(state({"state": "generating", "phase": "answering", "generated": 30, "max_tokens": 0, "tok_s": 9})["pct"], 0)
        self.assertEqual(state({"state": "generating", "generated": 30, "max_tokens": 60, "tok_s": 9})["label"], "Generating")
        self.assertEqual(state({"state": "idle"}, last={"output_tokens": 300, "decode_tok_s": 40})["detail"], "last: 300 tokens at 40.0 tok/s")
        self.assertEqual(state({"state": "unloaded"}, localTurn=True)["label"], "Loading")
        self.assertEqual(state({"state": "idle"}, imageBusy=True)["label"], "Generating image")
        self.assertEqual(state({"state": "idle"}, modelOp="unload")["label"], "Unloading")


@unittest.skipUnless(NODE, "node is needed to run the page's own code")
class SpeedCards(unittest.TestCase):
    """The run average while idle (keinebenutzer/STRATA-average-patch), live while a request runs."""
    TOTALS = {"requests": 12, "prompt_tokens": 90000, "reused": 5000, "output_tokens": 40000, "prompt_ms": 120000.0, "decode_ms": 1000000.0}
    LAST = {"output_tokens": 100, "decode_tok_s": 50.5, "prompt_ms": 2000.0, "prompt_tokens": 1000, "reused": 0}

    def cards(self, live, last=LAST, totals=TOTALS):
        m = model(live, last=last, totals=totals)
        return {k: (m[k]["value"], m[k]["label"]) for k in ("speed", "prefill")}

    def test_idle_shows_the_run_average(self):
        self.assertEqual(self.cards({"state": "idle"}), {"speed": ("40.0", "Decode · run average"),
                                                         "prefill": ("708", "Prefill · run average")})   # (90000 - 5000) in 120 s

    def test_live_values_stay_live(self):
        live = {"state": "generating", "tok_s": 31.5, "prefill_tok_s_mean": 600}
        self.assertEqual(self.cards(live), {"speed": ("31.5", "Decode now"), "prefill": ("600", "Prefill this request")})
        self.assertEqual(self.cards({"state": "reading", "prefill_tok_s_mean": 820})["prefill"], ("820", "Prefill now"))

    def test_several_running_say_whose_figure_it_is(self):
        live = {"state": "generating", "running": 3, "tok_s": 45, "prefill_tok_s_mean": 700}
        self.assertEqual(self.cards(live), {"speed": ("45.0", "Decode now · all requests"), "prefill": ("700", "Prefill · newest request")})

    def test_without_totals_it_is_the_last_request_and_never_an_invented_zero(self):
        for totals in (None, {}, {"output_tokens": 0, "decode_ms": 0, "prompt_tokens": 0, "prompt_ms": 0}):
            self.assertEqual(self.cards({"state": "idle"}, totals=totals),
                             {"speed": ("50.5", "Decode last request"), "prefill": ("500", "Prefill last request")}, totals)
        self.assertEqual(self.cards({"state": "idle"}, last=None, totals=None), {"speed": (None, "Decode"), "prefill": (None, "Prefill")})

    def test_single_token_last_request_is_not_a_decode_sample(self):
        last = {**self.LAST, "output_tokens": 1, "decode_tok_s": 5000}
        self.assertEqual(self.cards({"state": "idle"}, last=last, totals=None)["speed"], (None, "Decode"))
        self.assertEqual(self.cards({"state": "idle"}, last=last)["speed"], ("40.0", "Decode · run average"))
        self.assertEqual(model({"state": "idle"}, last=last)["state"]["detail"], "last: 1 tokens")

    def test_a_run_of_one_token_requests_has_no_decode_average(self):
        """#8545 (upstream's fix to app.js, ported to the fork's monitor-model.js): one 1-token request gave "Decode avg 6,666.7 t/s" from the run totals."""
        one = {"requests": 1, "prompt_tokens": 25, "reused": 0, "output_tokens": 1, "prompt_ms": 120.0, "decode_ms": 0.15}
        last = {"output_tokens": 1, "decode_tok_s": 6666.7, "prompt_ms": 120.0, "prompt_tokens": 25, "reused": 0}
        self.assertEqual(self.cards({"state": "idle"}, last=last, totals=one)["speed"], (None, "Decode"))
        self.assertEqual(self.cards({"state": "idle"}, last=last, totals={**one, "requests": 2, "output_tokens": 2, "decode_ms": 0.3})["speed"], (None, "Decode"))
        real = {**one, "requests": 2, "output_tokens": 202, "decode_ms": 4000.0}
        self.assertEqual(self.cards({"state": "idle"}, last=last, totals=real)["speed"], ("50.5", "Decode · run average"))

    def test_unloaded_shows_the_average_not_a_stale_live_figure(self):
        self.assertEqual(self.cards({"state": "unloaded", "prefill_tok_s_mean": 999})["prefill"], ("708", "Prefill · run average"))


@unittest.skipUnless(NODE, "node is needed to run the page's own code")
class ContextRows(unittest.TestCase):
    def test_each_running_row_splits_into_cached_read_and_answer(self):
        live = {"state": "generating", "running": 2,
                "slots": [{"slot": 0, "state": "decoding", "prompt_tokens": 100, "reused": 30, "generated": 7},
                          {"slot": 1, "state": "reading", "prompt_tokens": 100, "reused": 30, "prompt_read": 50},
                          {"slot": 2, "state": "idle", "context_tokens": 44}]}
        rows = model(live, multi=True)["ctxRows"]
        self.assertEqual([r["parts"] for r in rows], [{"cached": 30, "read": 70, "answer": 7}, {"cached": 30, "read": 20, "answer": 0},
                                                      {"cached": 44, "read": 0, "answer": 0}])

    def test_a_read_that_has_not_reached_its_reused_prefix_reads_nothing_yet(self):
        self.assertEqual(run_model("slotParts(s)", s={"state": "reading", "prompt_tokens": 100, "reused": 60, "prompt_read": 10}),
                         {"cached": 60, "read": 0, "answer": 0})


class PageLoadsIt(unittest.TestCase):
    def test_the_page_loads_the_model_after_i18n_and_before_app_js(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        at = {name: html.index(f'<script src="web/{name}"></script>') for name in ("i18n.js", "monitor-model.js", "app.js")}
        self.assertTrue(at["i18n.js"] < at["monitor-model.js"] < at["app.js"], at)


if __name__ == "__main__":
    unittest.main()
