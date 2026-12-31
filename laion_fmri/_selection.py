"""Image selection from the stimulus tables: duplicates and repetitions.

Reads the stimulus table (``task-images_metadata.csv``) together with the
columns ``task-images_desc-extended_metadata.csv`` adds to it, picks images
from it, and prints what the columns mean. The descriptions come from the JSON
sidecar at run time, so they always match the downloaded file.
"""

import json
import re
import textwrap

import pandas as pd

from laion_fmri._constants import resolve_subject_id
from laion_fmri._errors import (
    MetadataOutdatedError,
    StimuliNotDownloadedError,
    SubjectNotFoundError,
)
from laion_fmri._paths import (
    extended_metadata_json_path,
    extended_metadata_path,
    stimuli_metadata_path,
)
from laion_fmri._sources import DATASET_SUBJECTS

#: Columns the extended metadata file adds to the stimulus table.
ADDED_COLUMNS = (
    "n_reps_actual", "duplicate_of", "duplicate_type",
    "drop_duplicates_model", "drop_duplicates_human", "things_nsd_id",
)
_DROP_COLUMNS = {
    "model": "drop_duplicates_model",
    "human": "drop_duplicates_human",
}
_DROP_VALUES = {"participant": (1,), "dataset": (1, 2)}
#: Duplicate types that count for work with humans; for models all do.
_HUMAN_TYPES = ("exact_double", "crop_minor")
_LEVEL_HELP = (
    "'participant' leaves out an image only if the same participant also "
    "saw its duplicate; 'dataset' leaves a duplicate out no matter which "
    "participant saw it"
)
_N_REPS = ("4rep", "12rep")

#: Option, what it does, and its values with their meaning.
_OPTION_TEXTS = (
    ("subject", "Keeps only the images this participant saw, for example "
                "'sub-01'. With a list, it keeps the images that at least "
                "one of these participants saw.", {}),
    ("dataset", "Keeps only the images from this dataset: 'LAION', "
                "'THINGS', 'THINGSplus', 'NSD' or 'OOD'. A list works too.",
     {}),
    ("stimuli", "Keeps only the shared or only the unique images.", {
        "shared": "images that all five participants saw",
        "unique": "images that only one participant saw",
    }),
    ("n_reps", "Keeps only the images with this planned number of "
               "repetitions.", {
                   "4rep": "images planned to be shown 4 times",
                   "12rep": "images planned to be shown 12 times",
               }),
    ("drop_duplicates", "Leaves out duplicates. Always set level as well. "
                        "One image of each group of duplicates stays in, "
                        "chosen in this order: images with 12 repetitions, "
                        "cropped OOD images, gaudy OOD images, other shared "
                        "images, unique images.", {
                            "model": "all duplicates count, regardless of "
                                     "the type, also the cropped and gaudy "
                                     "versions made on purpose",
                            "human": "only duplicates that look the same or "
                                     "almost the same count (exact "
                                     "duplicates and minor crops)",
                        }),
    ("level", "Says whose duplicates count. Always set drop_duplicates as "
              "well.", {
                  "participant": "an image is left out only if the same "
                                 "participant also saw its duplicate; use "
                                 "this to analyze each participant "
                                 "separately",
                  "dataset": "a duplicate is left out no matter which "
                             "participant saw it; use this to combine "
                             "participants",
              }),
    ("min_reps", "Leaves out the images the participant really saw fewer "
                 "times than this number. For example, min_reps=4 leaves "
                 "out the images shown only 3 times. All trials of the "
                 "other images stay in.", {}),
    ("complete_reps", "With True, leaves out the images the participant saw "
                      "fewer times than planned: 3 instead of 4 times, or "
                      "11 instead of 12 times.", {}),
)


def read_stimulus_table(data_dir):
    """Stimulus table, with the added columns if their file is there.

    The five original columns are read as before; with the duplicates
    file, the empty ``n_reps`` cells of the unique images are filled with
    ``4rep``, as in that file. The added columns are text, with an empty
    string where nothing applies, and integers for the two
    ``drop_duplicates_*`` columns.
    """
    path = stimuli_metadata_path(data_dir)
    if not path.exists():
        raise StimuliNotDownloadedError(
            f"Stimulus metadata not found at {path}. "
            "Run `laion-fmri download-stimuli`."
        )
    table = pd.read_csv(path)
    added_path = extended_metadata_path(data_dir)
    if not added_path.exists():
        return table

    added = pd.read_csv(added_path, dtype=str, keep_default_na=False)
    missing = [c for c in ("image_name", *ADDED_COLUMNS)
               if c not in added.columns]
    if missing:
        raise MetadataOutdatedError(
            f"{added_path} has no column {', '.join(missing)}. "
            "Run `laion-fmri download-extended-metadata` to get the current "
            "file; if that does not help, upgrade the laion-fmri package."
        )
    if added["image_name"].tolist() != table["image_name"].tolist():
        raise MetadataOutdatedError(
            f"{added_path.name} and {path.name} do not list the same images "
            "in the same order. Download both again: `laion-fmri "
            "download-stimuli`."
        )
    table["n_reps"] = _planned(table)
    for column in ADDED_COLUMNS:
        values = added[column]
        if column in _DROP_COLUMNS.values():
            values = values.astype("int64")
        table[column] = values
    return table


def has_added_columns(table):
    return all(c in table.columns for c in ADDED_COLUMNS)


def require_added_columns(table, what):
    if not has_added_columns(table):
        raise MetadataOutdatedError(
            f"{what} needs the file task-images_desc-extended_metadata.csv, "
            "which is not in your data folder yet. Download it once (about "
            "2 MB): `laion-fmri download-extended-metadata` or "
            "laion_fmri.download_extended_metadata()."
        )


def check_subject(subject):
    """BIDS ID of a participant who saw the images."""
    subject = resolve_subject_id(subject)
    viewers = DATASET_SUBJECTS["main"]
    if subject not in viewers:
        raise SubjectNotFoundError(
            f"{subject} did not see the LAION-fMRI images; "
            f"choose one of {', '.join(viewers)}."
        )
    return subject


def _seen_by(table, subjects):
    wanted = set(subjects)
    # A bool Series also for an empty table, where map() returns text.
    return pd.Series(
        [not wanted.isdisjoint(p.split(";")) for p in table["participant"]],
        index=table.index, dtype=bool,
    )


def _pairs_left(rows, purpose):
    """Duplicate pairs (types that count for ``purpose``) within rows."""
    names = set(rows["image_name"])
    pairs = set()
    marked = rows[rows["duplicate_of"] != ""]
    for name, twins, types in zip(
        marked["image_name"], marked["duplicate_of"],
        marked["duplicate_type"],
    ):
        for twin, kind in zip(twins.split(";"), types.split(";")):
            if twin in names and (purpose == "model" or kind in _HUMAN_TYPES):
                pairs.add(frozenset((name, twin)))
    return len(pairs)


def _duplicate_groups(table, purpose):
    """Image name -> set of all images of the same photo.

    Only duplicate types that count for ``purpose`` connect two images.
    """
    groups = {}
    marked = table[table["duplicate_of"] != ""]
    for name, twins, types in zip(
        marked["image_name"], marked["duplicate_of"],
        marked["duplicate_type"],
    ):
        for twin, kind in zip(twins.split(";"), types.split(";")):
            if purpose == "model" or kind in _HUMAN_TYPES:
                merged = groups.get(name, {name}) | groups.get(twin, {twin})
                for member in merged:
                    groups[member] = merged
    return groups


def _keep_rank(row):
    """Which image of a photo stays first, as in the extended metadata file."""
    if row.n_reps == "12rep":
        return 0
    if "_OOD_cropped_" in row.image_name:
        return 1
    if "_OOD_gaudy_" in row.image_name:
        return 2
    return 3 if row.unique_or_shared == "shared" else 4


def _without_duplicates(table, rows, purpose, level):
    """``rows`` without duplicates; no photo in ``rows`` is lost.

    The ``drop_duplicates_*`` column says which images to leave out. If
    the image that should stay in is not in ``rows``, because another
    option left it out, the next image of the photo stays in instead.
    """
    dropped = rows[_DROP_COLUMNS[purpose]].isin(_DROP_VALUES[level])
    keep = ~dropped
    kept = set(rows.loc[keep, "image_name"])
    groups = _duplicate_groups(table, purpose)
    viewers = {
        name: set(who.split(";"))
        for name, who in zip(rows["image_name"], rows["participant"])
    }
    # sorted() is stable: file order within the same rank.
    for row in sorted(rows[dropped].itertuples(), key=_keep_rank):
        twins = groups.get(row.image_name, set()) & kept
        if level == "participant":
            twins = {t for t in twins
                     if viewers[t] & viewers[row.image_name]}
        if not twins:
            kept.add(row.image_name)
            keep[row.Index] = True
    return rows[keep]


def actual_reps(table, subject):
    """How often ``subject`` really saw each image.

    For a unique image of another participant: how often that one saw it.
    """
    counts = []
    for who, reps in zip(table["participant"], table["n_reps_actual"]):
        who = who.split(";")
        place = who.index(subject) if subject in who else 0
        counts.append(int(reps.split(";")[place]))
    return pd.Series(counts, index=table.index, dtype="int64")


def _planned(table):
    """``n_reps`` with the empty cells filled.

    ``task-images_metadata.csv`` leaves ``n_reps`` empty for the unique
    images, which were all planned to be shown 4 times.
    """
    return table["n_reps"].fillna("4rep")


def _planned_reps(table):
    return _planned(table).map(lambda n: int(re.match(r"\d+", n).group()))


def check_options(*, subject=None, dataset=None, stimuli=None, n_reps=None,
                  drop_duplicates=None, level=None, min_reps=None,
                  complete_reps=False):
    """Validated ``(subjects, datasets)``; raises on bad options."""
    from laion_fmri.labels import _check_subset

    _, datasets, _ = _check_subset(stimuli, dataset, "include")
    subjects = None
    if subject is not None:
        several = isinstance(subject, (list, tuple, set, frozenset))
        subjects = [check_subject(s) for s in (
            subject if several else [subject])]
        if not subjects:
            raise ValueError("subject is an empty list.")
    if n_reps is not None and n_reps not in _N_REPS:
        raise ValueError(f"n_reps must be '4rep' or '12rep'; got {n_reps!r}.")
    if drop_duplicates is not None and drop_duplicates not in _DROP_COLUMNS:
        raise ValueError(
            "drop_duplicates must be 'model' or 'human' (or None to keep "
            f"all images); got {drop_duplicates!r}."
        )
    if level is not None and level not in _DROP_VALUES:
        raise ValueError(
            f"level must be 'participant' or 'dataset' ({_LEVEL_HELP}); "
            f"got {level!r}."
        )
    if drop_duplicates is not None and level is None:
        raise ValueError(
            "drop_duplicates also needs level='participant' or "
            f"level='dataset': {_LEVEL_HELP}."
        )
    if level is not None and drop_duplicates is None:
        raise ValueError(
            "level also needs drop_duplicates='model' (every type of "
            "duplicate counts) or drop_duplicates='human' (only duplicates "
            "that look the same or almost the same)."
        )
    if not isinstance(complete_reps, bool):
        raise TypeError(
            f"complete_reps must be True or False; got {complete_reps!r}."
        )
    if min_reps is not None:
        if isinstance(min_reps, bool) or not isinstance(min_reps, int):
            raise TypeError(
                f"min_reps must be a whole number; got {min_reps!r}."
            )
        if min_reps < 1:
            raise ValueError(f"min_reps must be 1 or more; got {min_reps}.")
    one = subjects is not None and len(set(subjects)) == 1
    if not one and (min_reps is not None or complete_reps):
        raise ValueError(
            "min_reps and complete_reps count how often one participant saw "
            "an image, so they need exactly one subject, for example "
            "subject='sub-01'."
        )
    return subjects, datasets


def select_rows(table, *, subject=None, dataset=None, stimuli=None,
                n_reps=None, drop_duplicates=None, level=None,
                min_reps=None, complete_reps=False):
    """Rows of ``table`` that pass every option, in file order.

    Duplicates are left out last, among the images the other options
    leave. ``subject`` is the exception: ``level="dataset"`` also counts
    duplicates that only other participants saw.
    """
    subjects, datasets = check_options(
        subject=subject, dataset=dataset, stimuli=stimuli, n_reps=n_reps,
        drop_duplicates=drop_duplicates, level=level, min_reps=min_reps,
        complete_reps=complete_reps,
    )
    for name, used in (("drop_duplicates", drop_duplicates is not None),
                       ("min_reps", min_reps is not None),
                       ("complete_reps", complete_reps)):
        if used:
            require_added_columns(table, name)

    rows = table
    if datasets is not None:
        rows = rows[rows["dataset"].isin(datasets)]
    if stimuli is not None:
        rows = rows[rows["unique_or_shared"] == stimuli]
    if n_reps is not None:
        rows = rows[_planned(rows) == n_reps]
    if min_reps is not None:
        rows = rows[actual_reps(rows, subjects[0]) >= min_reps]
    if complete_reps:
        rows = rows[actual_reps(rows, subjects[0]) >= _planned_reps(rows)]
    if drop_duplicates is not None:
        rows = _without_duplicates(table, rows, drop_duplicates, level)
    if subjects is not None:
        rows = rows[_seen_by(rows, subjects)]
    if level == "participant" and (
        subjects is None or len(set(subjects)) > 1
    ):
        left = _pairs_left(rows, drop_duplicates)
        if left:
            pairs = "pair stays" if left == 1 else "pairs stay"
            print(
                f"[laion-fmri] Hint: {left} duplicate {pairs} in, because "
                "different participants saw the two images. "
                "level='dataset' leaves such duplicates out too."
            )
    return rows.copy()


def incomplete_rows(table, subject):
    """Images ``subject`` saw fewer times than planned."""
    subject = check_subject(subject)
    require_added_columns(table, "incomplete_reps")
    rows = table[_seen_by(table, [subject])]
    return rows[actual_reps(rows, subject) < _planned_reps(rows)].copy()


# ── Descriptions from the sidecar ───────────────────────────────


def read_sidecar(data_dir):
    """The JSON that describes the columns of the extended metadata file."""
    path = extended_metadata_json_path(data_dir)
    if not path.exists():
        raise MetadataOutdatedError(
            f"The column descriptions ({path.name}) are not in your data "
            "folder yet. Download them once: `laion-fmri "
            "download-extended-metadata` or "
            "laion_fmri.download_extended_metadata()."
        )
    return json.loads(path.read_text(encoding="utf-8"))


def _wrap(text, indent):
    return textwrap.fill(
        str(text), width=78, initial_indent=indent, subsequent_indent=indent,
        break_long_words=False, break_on_hyphens=False,
    )


def _level_lines(levels, indent):
    if not isinstance(levels, dict):
        return [_wrap(levels, indent)]
    return [
        textwrap.fill(
            f"{value} = {text}", width=78, initial_indent=indent,
            subsequent_indent=indent + "    ", break_long_words=False,
            break_on_hyphens=False,
        )
        for value, text in levels.items()
    ]


def column_text(name, entry):
    """One column's sidecar entry as readable text."""
    if not isinstance(entry, dict):
        return f"{name}\n{_wrap(entry, '  ')}"
    lines = [name if "LongName" not in entry
             else f"{name}: {entry['LongName']}"]
    if "Description" in entry:
        lines.append(_wrap(entry["Description"], "  "))
    if "Levels" in entry:
        lines.append("  Values:")
        lines += _level_lines(entry["Levels"], "    ")
    lines += [
        _wrap(f"{key}: {value}", "  ") for key, value in entry.items()
        if key not in ("LongName", "Description", "Levels")
    ]
    return "\n".join(lines)


def describe_columns(sidecar, column=None):
    if column is None:
        return "\n\n".join(column_text(k, v) for k, v in sidecar.items())
    if column not in sidecar:
        raise KeyError(
            f"No description for column {column!r}. "
            f"Described columns: {', '.join(sidecar)}."
        )
    return column_text(column, sidecar[column])


def describe_row(sidecar, row):
    """The values of one image, each with its meaning."""
    lines = [row["image_name"]]
    for column, value in row.items():
        if column == "image_name":
            continue
        entry = sidecar.get(column)
        entry = entry if isinstance(entry, dict) else {}
        shown = "(empty)" if value == "" else value
        lines.append(f"  {column}: {shown}")
        levels = entry.get("Levels")
        # "sub-01 = fMRI participant sub-01" would only repeat the value.
        if (value != "" and isinstance(levels, dict)
                and column != "participant"):
            for part in dict.fromkeys(str(value).split(";")):
                if part in levels:
                    lines += _level_lines({part: levels[part]}, "      ")
    return "\n".join(lines)


def _counts_text(table):
    """How many images each pair of drop_duplicates and level leaves out."""
    lines = [
        f"Images left out, of all {len(table):,} (in brackets: per "
        "participant)",
    ]
    for purpose, column in _DROP_COLUMNS.items():
        for level, values in _DROP_VALUES.items():
            rows = table[table[column].isin(values)]
            line = f"  '{purpose}', '{level}': {len(rows)}"
            if level == "participant":
                seen = [int(_seen_by(rows, [subject]).sum())
                        for subject in DATASET_SUBJECTS["main"]]
                line += f" ({min(seen)} to {max(seen)})"
            lines.append(line)
    shared = table[table["unique_or_shared"] == "shared"]
    left_out = {
        purpose: int((shared[column] > 0).sum())
        for purpose, column in _DROP_COLUMNS.items()
    }
    lines.append(_wrap(
        f"Of the {len(shared):,} shared images, 'model' leaves out "
        f"{left_out['model']} and 'human' {left_out['human'] or 'none'}.",
        "  ",
    ))
    return lines


def options_text(table):
    """What every option of ``select`` and ``trial_mask`` does.

    The numbers of images are added if ``table`` has the columns of the
    extended metadata file.
    """
    lines = [
        "Options of stim.images.select() and sub.images.trial_mask()",
        "",
        _wrap("Without options, all images stay in. All options can be "
              "combined. Duplicates are left out last, among the images that "
              "the other options keep. trial_mask() has no subject option, "
              "because it always uses its own participant.", ""),
    ]
    for name, text, values in _OPTION_TEXTS:
        lines += ["", name, _wrap(text, "  ")]
        lines += _level_lines(
            {f"'{value}'": meaning for value, meaning in values.items()},
            "    ",
        )
    if has_added_columns(table):
        lines += ["", *_counts_text(table)]
    lines += ["", _wrap(
        "Examples with pictures: section 'Duplicates and Repetitions' of the "
        "stimulus page on https://laion-fmri.hebartlab.com", "",
    )]
    return "\n".join(lines)
