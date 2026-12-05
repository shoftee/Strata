"""The Monitor's multi-slot view: a decoding slot with no max_tokens (the rest of the context) shows an empty bar, not a
full one, and an idle slot beside busy ones does not light the Idle badge. Runs app.js's own renderStateSlots() and the
badge loop of renderMonitor() under node with stand-ins.

    python -m pytest serve/test_web_monitor_slots.py
"""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent / "web"
NODE = shutil.which("node")
APP = (WEB / "app.js").read_text(encoding="utf-8")


def function_source(text: str, name: str) -> str:
    start = text.index(f"function {name}(")
    return text[start:text.index("\n}\n", start) + 3]


@unittest.skipUnless(NODE, "node is needed to run the page's own code")
class MonitorSlots(unittest.TestCase):
    def run_js(self, body: str):
        script = ("const els = {}; const $ = (id) => (els[id] ||= {id, innerHTML: ''});\n"
                  "const esc = (s) => String(s); const fmt = (n) => String(n);\n"
                  + function_source(APP, "renderStateSlots") + body)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "slots.js"
            path.write_text(script, encoding="utf-8")
            out = subprocess.run([NODE, str(path)], capture_output=True, text=True, encoding="utf-8", timeout=60, check=True)
        return json.loads(out.stdout)

    def widths(self, slots):
        return self.run_js(f"renderStateSlots({{slots: {json.dumps(slots)}}});\n"
                           "process.stdout.write(JSON.stringify([...els['state-slots'].innerHTML.matchAll(/width:([0-9.]+)%/g)].map(m => Number(m[1]))));")

    def test_a_decoding_slot_without_max_tokens_has_an_empty_bar(self):
        self.assertEqual(self.widths([{"slot": 0, "state": "decoding", "generated": 40, "max_tokens": 0}]), [0])

    def test_a_decoding_slot_with_max_tokens_shows_its_share(self):
        self.assertEqual(self.widths([{"slot": 0, "state": "decoding", "generated": 25, "max_tokens": 100}]), [25])

    def test_reading_and_idle_slots(self):
        self.assertEqual(self.widths([{"slot": 0, "state": "reading", "prompt_tokens": 200, "prompt_read": 50},
                                      {"slot": 1, "state": "idle", "held_tokens": 10}]), [25, 0])

    def test_slot_rows_are_not_frozen_by_a_tooltip_elsewhere(self):
        # the state rows carry no tooltip, so nothing should stop them updating
        self.assertNotIn("tip", function_source(APP, "renderStateSlots"))

    def test_an_idle_slot_does_not_light_the_idle_badge(self):
        line = next(l for l in APP.splitlines() if "if (multiView) for (const s of live.slots" in l)
        self.assertRegex(line, r's\.state !== "idle"')


if __name__ == "__main__":
    unittest.main()
