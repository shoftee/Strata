"""The install job's parts list counts EVERY file a Qwen4 install fetches (QA RC3: an in-app Compact "Download & load" showed "0 MB / 11 GB" and sat at 100 % for about 10 minutes while the PLE table, 21.8 GB,
was still coming: the list had the build alone).  The build, the PLE table the RAM picks, the MTP sidecar and the picture reader are in it with their pinned sizes; the percent reaches 100 with the last file."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parent))
import setup  # noqa: E402

from strata_control import qwen4_family as F, qwen4_fit  # noqa: E402

FAMILY = "qwen4-35b-a3b"


def tier_names(build="Compact", ram=128.0, vram=24.0):
    return qwen4_fit.strata_install_names(build, backend="cuda", vram_gib=vram, ram_gib=ram, unified=False, ctx=F.DEFAULT_CONTEXT, vision=True, mtp_mode="on", loop=False, card_name=None)


class TierParts(unittest.TestCase):

    def test_a_small_ram_pc_gets_the_small_table_in_the_list(self):
        names = tier_names(ram=24.0, vram=12.0)
        self.assertIn(F.PLE_FILES["Q4"], names)
        self.assertNotIn(F.PLE_FILES["Q8"], names)


if __name__ == "__main__":
    unittest.main()
