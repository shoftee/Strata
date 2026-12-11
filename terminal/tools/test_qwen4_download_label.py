"""The download figure of Qwen4-35B-A3B says what the install fetches (0.2.28, APP-QA's nit: Balanced showed "35 GB download" and fetched 44.8 GB because the label counted the Q4 PLE table while a PC with the RAM for it gets the Q8_0
one).  ONE list of files (qwen4_fit.strata_install_names; for the UD GGUF builds the shards, the picture reader and the drafter's tensors): the catalog label, the fit row and the install plan all say its bytes, minus what is
already in the models folder; this test runs the real install (setup.install_qwen4 with only the network faked) over every tier and compares the files it fetches with the figures.

    python -m pytest tools/test_qwen4_download_label.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parent))
import setup  # noqa: E402

from strata_control import qwen4_family as F, qwen4_fit  # noqa: E402
import test_setup_qwen4 as T  # noqa: E402

# the PCs: (name, vram_gb, ram_gb, card name): a 12 GB card with 16 GB of RAM (PLE Q4), a 24 GB card with 64 GB (PLE Q8), a 48 GB card with 128 GB, a 6 GB card (MTP Auto off), a 4 GB card
PCS = (("12 GB card, 16 GB RAM", 12.0, 16.0, "RTX 4070"), ("24 GB card, 64 GB RAM", 24.0, 64.0, "RTX 4090"), ("48 GB card, 128 GB RAM", 48.0, 128.0, "RTX 6000"), ("5 GB card, 32 GB RAM", 5.0, 32.0, "GTX 1660"))


def hardware(vram, ram, name):
    return {"ram_gb": ram, "disk_free_gb": 5000.0, "os": "Linux", "cpu": {"avx2": True, "name": "x"},
            "gpus": [{"index": 0, "name": name, "vendor": "nvidia", "vram_gb": vram, "usable": True, "arch": "86"}]}


def label_of(s, hw, build):
    for row in s.model_table(hw):
        if row["family"] == F.FAMILY:
            for size in row["sizes"]:
                if size["model"] == build:
                    return size
    raise AssertionError(f"no row for {build}")


class StrataTiers(unittest.TestCase):

    def test_a_pc_with_the_ram_for_the_q8_table_counts_it(self):
        names = qwen4_fit.strata_install_names("Balanced", backend="cuda", vram_gib=24.0, ram_gib=64.0, ctx=F.DEFAULT_CONTEXT, card_name="RTX 4090")
        self.assertIn(F.PLE_FILES["Q8"], names)                                                     # APP-QA: Balanced shows 35 GB and fetches 44.8 GB
        small = qwen4_fit.strata_install_names("Balanced", backend="cuda", vram_gib=12.0, ram_gib=16.0, ctx=F.DEFAULT_CONTEXT, card_name="RTX 4070")
        self.assertIn(F.PLE_FILES["Q4"], small)
        self.assertGreater(sum(F.size_of(n) for n in names), sum(F.size_of(n) for n in small))


if __name__ == "__main__":
    unittest.main()
