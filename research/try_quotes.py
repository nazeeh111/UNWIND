"""Create ordinary fictional documents for a first install. No UNWIND import."""

from __future__ import annotations

import argparse
import os
import shutil
from pathlib import Path

from quote_roundtrip import brass
from quote_transfer import mugs, trays

START = """UNWIND  ·  Try a recovery with real files

These are fictional documents. There is no UNWIND history in this kit.
Keep the zip as a fresh copy. Close any editors before approving a change.

1. Open the Mac app, choose Add a folder, then choose one of the three
   numbered folders inside this kit. Leave the earlier-folder box off.
   Each folder already has earlier versions alongside today's documents.
   Only the unnumbered files should change.

2. Check the suggested quantity, or paste the sentence below into search.
   Open the preview. Check the amounts, the preserved edits, the holds
   and the Evidence tab. Nothing has been sent.

3. Choose an answer. Review every change and confirm only if you agree.
   Check the actual documents. Open the receipt to reverse the recovery.

01  ·  Museum labels
    I entered 48 instead of 32 on the quote. Keep the discount.

    Compare $450 off with 12.5% off. At 32 labels, those mean different
    totals. Check the loading bay, the 48 hours and the later note about
    installation clips. This draft is a text document.

02  ·  Birch trays
    We ordered 36 trays. I entered 48 by mistake. Keep the discount.

    Keep 10% off. The total should be $810. The collection day and desk
    number should stay Tuesday and 48.

03  ·  Mug order
    We ordered 60 mugs, not 72. Keep the unit price and negotiated percentage.

    The older quote says 48, so change the suggestion to 60. Choose
    six cartons of ten. The total is $1,275. Compare that with five
    cartons of twelve. This is the same price with different packing.
    Check the formulas, the contact and both unrelated uses of 72.

The two .eml files are fictional local drafts with minimal headers. Their
delivery status cannot be established from those headers. UNWIND only
changes local files. Do not send the samples or put them in a synced folder.
"""


def create(dest):
    dest = Path(dest)
    dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    (dest / "Start here.txt").write_text(START, encoding="utf-8")
    for name, author in (
        ("01 Museum labels", brass),
        ("02 Birch trays", trays),
        ("03 Mug order", mugs),
    ):
        root = dest / name
        root.mkdir(mode=0o700)
        # Author each revision in a distinct private folder. The final kit has
        # no manifests or operation files. The numbers need only be locally ordered.
        work = dest.parent / (dest.name + "-author-" + name)
        work.mkdir(mode=0o700)
        stages = author(work)
        for n, stage in enumerate(stages):
            for src in sorted(stage.iterdir()):
                tag = "" if n == len(stages) - 1 else f" v{n + 1}"
                target = root / (src.stem + tag + src.suffix)
                assert not target.exists()
                shutil.copyfile(src, target)
                assert target.read_bytes() == src.read_bytes()
                src.unlink()
            try:
                stage.rmdir()
            except PermissionError:
                pass
        try:
            work.rmdir()
        except PermissionError:
            pass
    return dest


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination")
    print(create(parser.parse_args().destination))
