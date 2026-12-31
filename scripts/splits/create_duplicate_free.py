"""List the training images that have a duplicate in the test data.

For every split, the output maps each such training image to its duplicates
in the test data. ``duplicate_free=True`` in ``laion_fmri.splits`` leaves
these training images out. The splits themselves are not changed.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from split_json import (
    PACKAGE_SPLIT_DIR,
    add_write_check_args,
    check_or_write,
    load_split,
    should_write,
    test_ids,
    train_ids,
)
from stimuli import add_stimuli_arg


EXTENDED_METADATA = "task-images_desc-extended_metadata.csv"
DUPLICATES_FILE = "duplicates_in_training.json"


def load_duplicates(stimuli_dir: Path) -> dict[str, list[str]]:
    with (stimuli_dir / EXTENDED_METADATA).open(newline="") as f:
        return {
            row["image_name"]: row["duplicate_of"].split(";")
            for row in csv.DictReader(f)
            if row["duplicate_of"]
        }


def duplicates_in_training(
    duplicates: dict[str, list[str]],
    split_dir: Path = PACKAGE_SPLIT_DIR,
) -> dict[str, dict[str, dict[str, list[str]]]]:
    payload: dict[str, dict[str, dict[str, list[str]]]] = {}
    for path in sorted(split_dir.glob("*/*.json")):
        pool, name = path.parent.name, path.stem
        split = load_split(pool, name, split_dir)
        test = set(test_ids(split))
        found = {
            image_id: sorted(test.intersection(duplicates[image_id]))
            for image_id in sorted(train_ids(split))
            if test.intersection(duplicates.get(image_id, ()))
        }
        if found:
            payload.setdefault(pool, {})[name] = found
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    add_write_check_args(parser)
    add_stimuli_arg(parser)
    args = parser.parse_args()
    payload = duplicates_in_training(
        load_duplicates(args.stimuli_dir), args.data_dir,
    )
    check_or_write(
        args.data_dir / DUPLICATES_FILE, payload, write=should_write(args),
    )
    for pool, splits in payload.items():
        for name, found in splits.items():
            print(f"{pool}/{name}: {len(found)} training images")


if __name__ == "__main__":
    main()
