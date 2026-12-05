"""The page's /metrics poll stops while its tab is hidden and polls at once when the tab is shown again. Runs app.js's own
nextPoll() and onVisible() under node with a stand-in document and timer.

    python -m unittest serve.test_web_poll -v
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent / "web"
NODE = shutil.which("node")
APP = (WEB / "app.js").read_text(encoding="utf-8")


def function_source(text: str, name: str) -> str:
    start = text.index(f"function {name}(")
    return text[start:text.index("\n}\n", start) + 3]


@unittest.skipUnless(NODE, "node is needed to run the page's own code")
class HiddenTabPolling(unittest.TestCase):
    def run_steps(self, steps: str):
        """steps: JS that drives `document.hidden`, nextPoll() and onVisible(); returns what happened, in order."""
        script = ("const log = []; const document = {hidden: false};\n"
                  "const setTimeout = (fn, ms) => log.push(`timer ${ms}`); const poll = () => log.push('poll');\n"
                  "let pollWaiting = false;\n"
                  + function_source(APP, "nextPoll") + function_source(APP, "onVisible")
                  + steps + "\nprocess.stdout.write(JSON.stringify(log));")
        out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=60, check=True)
        return json.loads(out.stdout)

    def test_a_shown_tab_polls_every_second(self):
        self.assertEqual(self.run_steps("nextPoll(); nextPoll();"), ["timer 1000", "timer 1000"])

    def test_a_hidden_tab_stops_and_polls_at_once_when_shown(self):
        self.assertEqual(self.run_steps("document.hidden = true; nextPoll(); onVisible();\n"
                                        "document.hidden = false; onVisible(); onVisible();"), ["poll"])

    def test_showing_a_tab_whose_loop_never_stopped_starts_no_second_loop(self):
        # hidden and shown again between two polls: the timer is still set, so the loop is still running
        self.assertEqual(self.run_steps("document.hidden = true; document.hidden = false; onVisible(); nextPoll();"), ["timer 1000"])

    def test_the_page_listens_for_visibility(self):
        self.assertIn('document.addEventListener("visibilitychange", onVisible);', APP)
        self.assertNotIn("setTimeout(poll, 1000);\n", APP.replace("  else setTimeout(poll, 1000);\n", ""))   # every turn goes through nextPoll


if __name__ == "__main__":
    unittest.main()
