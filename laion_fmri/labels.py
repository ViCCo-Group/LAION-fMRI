"""Access the per-stimulus labels for the LAION-fMRI images.

Every stimulus image carries 5 to 15 labels: words or short phrases
naming what is in the image. Each label was rated in an online task
built like a captcha: raters saw one label above a grid of 4 to 20
images and clicked every image the label fit. The labels of an image
are ranked: label ``1`` is the one raters saw most surely.

Files on disk:

.. code-block:: text

   stimuli/
     task-images_desc-labels.csv
     task-images_desc-labeldictionary.csv

The labels CSV is long-form (one row per image x label). Its rows follow the
order of ``task-images_metadata.csv`` (the stimulus HDF5 order), and the
labels of one image are in consecutive rows. Columns:

=====================  ======================================================
``image_name``         Stimulus filename. Join key against
                       ``task-images_metadata.csv``.
``label_rank``         Rank of the label within the image, ``1`` = first.
``label``              The label text.
``labeled_by``         How the label came to the image: ``"model"``,
                       ``"rater"`` or ``"author"``.
``seen_by``            How many raters saw the label: ``"seen by most"``,
                       ``"seen by half"``, ``"seen by few"`` or
                       ``"seen by none"``.
``share``              Share of raters who clicked the label, in percent.
``clicks_good``        Clicks of raters classed good.
``clicks_bad``         Clicks of raters classed bad.
``noclicks_good``      Raters classed good who did not click the label.
``noclicks_bad``       Raters classed bad who did not click the label.
=====================  ======================================================

Abstract labels, the labels of the 113 abstract images, were written by
the dataset authors (labeled by ``"author"``) and were not rated, so
their rating columns (``seen_by`` to ``noclicks_bad``) are missing.

The label dictionary (``stimuli/task-images_desc-labeldictionary.csv``,
one row per label) says which categories each label belongs to
(``things_category`` and ``laion_category``, ``;``-delimited). A
category can itself be a label with categories of its own, so
categories nest: ``"food"`` holds ``"fruit"``, which holds ``"apple"``.
Searching by category follows this nesting all the way down.

Read the labels with :class:`Labels`. With the images downloaded, the same
reader is also ``stim.labels`` on the :class:`~laion_fmri.Stimuli` hub,
which the examples below use:

>>> import laion_fmri
>>> labels = laion_fmri.Labels()        # or: stim.labels
>>> labels.list("shared_12rep_LAION_cluster_1003_i0.jpg")
['nail art', 'hand', 'finger', 'nail polish', 'sweater']

For every row of one image, with the ratings:

>>> stim.labels.get("shared_12rep_LAION_cluster_1003_i0.jpg")

Images that carry a label, the surest first (label 1 before label 2,
and so on), keeping only labels that most raters saw:

>>> stim.labels.images_with("dog", min_seen_by="most")

Images that carry ``"dog"`` or any label under it (the dog breeds), or
any label of a person or a group of people:

>>> stim.labels.images_with(category="dog")
>>> stim.labels.images_with(category="people")

Word sources: the dictionary says which word sources each label comes
from (``word_source``): THINGS (``"THINGS"``), MS-COCO (``"MSCOCO"``),
the LAION captions (``"LAION"``), entries typed by raters (``"rater"``)
and the abstract labels (``"author"``). ``word_source=`` keeps only the
labels of one source. With ``"THINGS"`` or ``"MSCOCO"`` it also names
every label by its id in that database, both in results and in a label
you search for: ``"baby walker"`` is ``"walker2"`` in THINGS and
``"bike"`` is ``"bicycle"`` in MS-COCO. Here THINGS means every label
with a ``things_id`` and MS-COCO every label with an ``mscoco_id``. Two
labels can share one id (``"cooker"`` and ``"crock pot"`` are both
THINGS ``"cooker"``).

>>> stim.labels.list("shared_12rep_LAION_cluster_1003_i0.jpg",
...                  word_source="THINGS")
['hand', 'finger', 'nail_polish', 'sweater']
>>> stim.labels.images_with("walker2", word_source="THINGS")
>>> stim.labels.members("animal", word_source="THINGS")

The dictionary and its categories:

>>> stim.labels.dictionary              # one row per label
>>> stim.labels.categories()            # every category name
>>> stim.labels.categories_of("dog")    # ['animal', 'pet', 'domestic animal']
>>> stim.labels.members("dog")          # "dog" and every label under it

How a label is spelled (every label that contains the text):

>>> stim.labels.find("walker")
['baby walker', 'walker (mobility aid)']

For the trials of one participant, see ``sub.labels``
(:meth:`~laion_fmri.subject.Subject.labels`).
"""

from __future__ import annotations

import difflib
import re
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from laion_fmri._paths import label_dictionary_path, labels_path
from laion_fmri.config import get_data_dir

#: Text columns. Read as text, so labels such as ``"2"`` or ``"nan"``
#: stay labels instead of turning into numbers or missing values.
_TEXT_COLUMNS = ("image_name", "label", "labeled_by", "seen_by")

#: Rating columns: whole numbers, missing for abstract labels.
_COUNT_COLUMNS = (
    "share", "clicks_good", "clicks_bad", "noclicks_good", "noclicks_bad",
)

#: Columns the reader needs.
_REQUIRED_COLUMNS = (
    "image_name", "label_rank", "label", "labeled_by", "seen_by",
)

#: Values of the ``seen_by`` column, from most to least sure.
SEEN_BY_LEVELS = (
    "seen by most", "seen by half", "seen by few", "seen by none",
)

#: Dictionary columns that list the categories of a label (";"-delimited).
_CATEGORY_COLUMNS = ("things_category", "laion_category")

#: Dictionary columns that are empty for some labels (read as missing).
_DICTIONARY_OPTIONAL = (
    "things_id", "mscoco_id", "things_category", "laion_category",
)

# Hand exclusions for category searches, of two kinds.
#
# Nesting: two rows that each fit are joined through a word with two
# meanings. The label "cat" is a pet, and the category "cat" also holds
# the tiger, so "pet" would reach the tiger. The left category leaves
# out the labels it would reach that way. The dictionary file cannot
# solve these without renaming a label, so they apply to every version
# of the file.
_NESTING_EXCLUSIONS = {
    # The label "container" is the shipping container; the category
    # "container" holds every kind of container.
    "shipping crate": {
        "ball pit", "barrel", "basket", "bento box", "bin", "bird feeder",
        "birdcage", "bottle", "box", "bucket", "cage", "can", "canister",
        "capsule", "cardboard box", "carrying case", "carton", "cd case",
        "chalice", "crate", "cup", "decanter", "egg carton", "flask",
        "flowerpot", "hatbox", "honeypot", "instrument case", "jar", "jug",
        "keg", "koozie (drink sleeve)", "mailbox", "matchbox", "mesh bag",
        "mug", "oilcan", "paper bag", "pet bowl", "phone case", "pill bottle",
        "pizza box", "plastic bag", "pottery", "propane tank",
        "shopping basket", "spray bottle", "spray can", "takeout container",
        "tank (container)", "thermos", "tin box", "toiletry bag",
        "trunk (luggage)", "tube", "tupperware", "urn", "vat", "wine bottle",
    },
    "pet": {"cheetah", "cougar", "leopard", "panther", "tiger"},   # via cat
    "food": {"pinecone"},                          # via seed
    "lighting": {"wax"},                           # via candle
    "home decor": {"wax"},                         # via candle
    "personal hygiene item": {"bubble"},           # via soap
    "legume": {"coffee bean"},                     # via bean
    "kitchen tool": {"machete"},                   # via knife
}

# Misfiled in earlier versions of the dictionary file: the label's own
# row named a category that does not fit what the label shows, mostly a
# THINGS category of another meaning of the word, or a category that
# joined two meanings (uniform, camera equipment). The current file
# corrects these rows, so on it these entries change nothing; they keep
# the results the same for anyone with an earlier file. The left
# category leaves the label out, and so does every category above it
# that would reach the label only through it, and every label that
# reached the category only through it.
_MISFILED_EXCLUSIONS = {
    "sea creature": {"sponge (household)"},
    "animal": {"sponge (household)"},              # above sea creature
    "musical instrument": {"keyboard (computer)", "horn (signal horn)"},
    "thing found on a beach": {"shell (nut)"},
    "horse-drawn vehicle": {"buggy (car)"},        # dune buggy
    "farm equipment": {"steamroller"},
    "eyewear": {"eyepiece"},
    "sports equipment": {
        "face mask",                               # cloth or surgical mask
        "flag",
        "national flag", "pennant", "pirate flag", "pride flag",  # via flag
    },
    "food": {"ice", "snowball"},                   # frozen water; via ice
    "dessert": {"ice", "snowball"},
    "military clothing": {"spacesuit"},            # via uniform
    "part of airplane": {"turbine"},               # wind turbine
    "game": {"card"},                              # "playing card" is apart
    "toy": {"robot"},
    "entertainment": {"card", "robot"},            # above game and toy
    "fishing equipment": {"net"},
    "award": {"badge"},
    "part of car": {"filter"},
    "medical equipment": {"medical scan"},
    "tool": {"crash test dummy"},
    "hardware": {"crash test dummy"},              # above tool
    "natural landscape": {"sky"},
    "liquid": {"water (body of water)"},
    "fuel": {"wood", "block", "board", "log", "plywood", "stick"},  # wood's
    "wood": {"block"},
    "lumber": {"block"},                           # above wood
    "building material": {"block"},                # above lumber
    "tree product": {"block"},                     # above wood
    "electronic device": {
        "screen (projection)",
        "clapperboard", "flashbulb", "tripod",     # via camera equipment
    },
    "hair tool": {"brush (tool)"},
}

#: Labels a category search leaves out, chosen by hand. Searching a
#: category never returns the labels listed under it here, and
#: :meth:`Labels.categories_of` does not name that category for them.
#: With the current dictionary file this matters where the nesting joins
#: two meanings of one word (``pet`` would reach the tiger through
#: ``cat``). The other entries are for earlier versions of the file,
#: which filed some labels under a category of another meaning of their
#: word (``keyboard (computer)`` under ``musical instrument``); on the
#: current file they change nothing. The dictionary itself
#: (:attr:`Labels.dictionary`) stays as the file.
#:
#: :meta hide-value:
CATEGORY_EXCLUSIONS = {
    category: frozenset(
        _NESTING_EXCLUSIONS.get(category, set())
        | _MISFILED_EXCLUSIONS.get(category, set())
    )
    for category in sorted(
        set(_NESTING_EXCLUSIONS) | set(_MISFILED_EXCLUSIONS)
    )
}

#: Datasets the images come from, for ``dataset=``, as in the
#: ``dataset`` column of ``task-images_metadata.csv``. Image names write
#: ``THINGSplus`` as ``THINGS+``.
DATASETS = ("LAION", "THINGS", "THINGSplus", "NSD", "OOD")

#: Values of ``abstract=``, which leave the abstract images out (the
#: default), take only them, or take every image.
ABSTRACT_MODES = ("exclude", "only", "include")

# Release image names: "shared_" or "unique_", for shared images the
# number of repetitions ("4rep_"), then the dataset.
_IMAGE_NAME = re.compile(
    r"^(shared|unique)_(?:\d+rep_)?(LAION|THINGS\+|THINGS|NSD|OOD)_"
)
_DATASET_NAMES = {d.casefold(): d for d in DATASETS}
_DATASET_NAMES["things+"] = "THINGSplus"

# Abstract labels that use an everyday word in a
# shape sense: "pie" names the wedges of the Kanizsa figure, "band" a
# stripe. Category searches skip these rows, so category="food" does not
# reach a Kanizsa figure. The same words on other images, and exact
# label searches, are not affected.
_AUTHOR_SHAPE_WORDS = frozenset({
    "band", "cross", "donut", "frame", "octopus", "pie", "ring",
})


def _check_subset(stimuli, dataset, abstract):
    """Validated ``stimuli``, ``dataset`` and ``abstract`` arguments.

    Returns ``(stimuli, datasets, abstract)``: ``datasets`` is a
    frozenset of names as in :data:`DATASETS` (or None), ``abstract`` is
    lowercase.
    """
    if stimuli not in (None, "shared", "unique"):
        raise ValueError(
            f"stimuli must be 'shared' or 'unique', got {stimuli!r}"
        )
    datasets = None
    if dataset is not None:
        values = [dataset] if isinstance(dataset, str) else dataset
        if not isinstance(values, (list, tuple, set, frozenset)):
            raise TypeError(
                "dataset must be a dataset name or a list of them; "
                f"got {dataset!r}."
            )
        datasets = set()
        for value in values:
            if not isinstance(value, str):
                raise TypeError(
                    f"dataset names must be strings; got {value!r}."
                )
            name = _DATASET_NAMES.get(value.casefold())
            if name is None:
                raise ValueError(
                    f"dataset must be one of {list(DATASETS)} (any case); "
                    f"got {value!r}."
                )
            datasets.add(name)
        datasets = frozenset(datasets)
    if not isinstance(abstract, str) or abstract.lower() not in ABSTRACT_MODES:
        raise ValueError(
            f"abstract must be one of {list(ABSTRACT_MODES)} (any case); "
            f"got {abstract!r}."
        )
    return stimuli, datasets, abstract.lower()


#: Word sources of the label dictionary, for ``word_source=``.
WORD_SOURCES = ("THINGS", "MSCOCO", "LAION", "rater", "author")

#: Word sources whose labels have their own names (ids) in a database.
_ID_COLUMNS = {"THINGS": "things_id", "MSCOCO": "mscoco_id"}


def _check_word_source(word_source):
    """Return the word source's name as in ``WORD_SOURCES`` (or None)."""
    if word_source is None:
        return None
    if not isinstance(word_source, str):
        raise TypeError(
            "word_source must be a string such as 'THINGS'; "
            f"got {word_source!r}."
        )
    canonical = {w.lower(): w for w in WORD_SOURCES}.get(
        word_source.strip().lower(),
    )
    if canonical is None:
        raise ValueError(
            f"word_source must be one of {list(WORD_SOURCES)} (any case); "
            f"got {word_source!r}."
        )
    return canonical


def _plain(value):
    """``value`` as a plain ``str`` if it is a string subclass such as
    ``numpy.str_``, so messages show ``'dog'``; anything else as is."""
    return str(value) if isinstance(value, str) else value


def _bracket_forms(labels) -> dict[str, list[str]]:
    """``{word: labels that spell it with a meaning in brackets}``, e.g.
    ``{"bat": ["bat (animal)", "bat (baseball bat)"]}``. Sorted."""
    forms: dict[str, list[str]] = {}
    for name in labels:
        if isinstance(name, str) and name.endswith(")") and " (" in name:
            forms.setdefault(name.split(" (", 1)[0], []).append(name)
    return {word: sorted(found) for word, found in forms.items()}


def _close_matches(query, known, n=5):
    """Close matches of ``query`` in ``known``.

    Variants of the same word come first: qualified labels (``"bat"``
    -> ``"bat (animal)"``, ``"bat (baseball)"``) and numbered THINGS
    senses (``"bat"`` -> ``"bat1"``, ``"bat2"``). Then similar spellings.
    """
    key = query.strip().lower()
    qualified = sorted(
        k for k in known
        if k.startswith(key + " (")
        or (k.startswith(key) and k[len(key):].isdigit())
    )
    similar = difflib.get_close_matches(key, known, n=n)
    return qualified + [s for s in similar if s not in qualified]


def _seen_by_levels(min_seen_by):
    """Return the ``seen_by`` values that pass ``min_seen_by`` (or None).

    ``min_seen_by`` names the lowest ``seen_by`` value to keep:
    ``"half"`` keeps ``"seen by most"`` and ``"seen by half"``. The
    short form (``"half"``) and the full text (``"seen by half"``) both
    work.
    """
    if min_seen_by is None:
        return None
    if not isinstance(min_seen_by, str):
        raise TypeError(
            "min_seen_by must be a string such as 'most'; "
            f"got {min_seen_by!r}."
        )
    key = min_seen_by.strip().lower()
    if not key.startswith("seen by "):
        key = "seen by " + key
    if key not in SEEN_BY_LEVELS:
        raise ValueError(
            "min_seen_by must be 'most', 'half', 'few' or 'none' (or the "
            f"full text, e.g. 'seen by half'); got {min_seen_by!r}."
        )
    return set(SEEN_BY_LEVELS[: SEEN_BY_LEVELS.index(key) + 1])


def _check_max_rank(max_rank):
    """Validate ``max_rank`` (None or a whole number >= 1)."""
    if max_rank is None:
        return None
    if isinstance(max_rank, bool) or not isinstance(
        max_rank, (int, np.integer),
    ):
        raise TypeError(
            f"max_rank must be a whole number; got {max_rank!r}."
        )
    if max_rank < 1:
        raise ValueError(f"max_rank must be 1 or more; got {max_rank}.")
    return int(max_rank)


def _check_filters(min_seen_by, max_rank, word_source):
    """Check the filter values before anything is read or looked up."""
    _seen_by_levels(min_seen_by)
    _check_max_rank(max_rank)
    _check_word_source(word_source)


def _filter_rows(rows, min_seen_by=None, max_rank=None):
    """Keep the label rows that pass ``min_seen_by`` and ``max_rank``.

    Labels without a rating (the abstract labels)
    pass every ``min_seen_by`` value. ``max_rank`` compares against
    ``label_rank``, the rank in the file.
    """
    levels = _seen_by_levels(min_seen_by)
    rank = _check_max_rank(max_rank)
    keep = pd.Series(True, index=rows.index)
    if levels is not None:
        seen_by = rows["seen_by"]
        keep &= seen_by.isna() | seen_by.isin(levels)
    if rank is not None:
        keep &= rows["label_rank"] <= rank
    return rows[keep]


def _read_labels_csv(path: Path) -> pd.DataFrame:
    """Read the labels CSV with safe types.

    Only the rating columns treat an empty field as missing; every other
    value is kept as written.
    """
    df = pd.read_csv(
        path,
        dtype={
            **{c: str for c in _TEXT_COLUMNS},
            "label_rank": "int64",
            **{c: "Int64" for c in _COUNT_COLUMNS},
        },
        keep_default_na=False,
        na_values={c: [""] for c in ("seen_by", *_COUNT_COLUMNS)},
    )
    missing = [c for c in _REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(
            f"{path.name} lacks the column(s) {missing}; "
            f"found {list(df.columns)}."
        )
    return df


def _read_dictionary_csv(path: Path) -> pd.DataFrame:
    """Read the label dictionary CSV with safe types.

    Labels and word sources stay text as written. Empty ids and
    categories become missing values. ``n_images`` is a whole number
    (missing if empty).
    """
    df = pd.read_csv(
        path,
        dtype=str,
        keep_default_na=False,
        na_values={c: [""] for c in (*_DICTIONARY_OPTIONAL, "n_images")},
    )
    missing = [
        c for c in ("label", "word_source", *_CATEGORY_COLUMNS)
        if c not in df.columns
    ]
    if missing:
        raise ValueError(
            f"{path.name} lacks the column(s) {missing}; "
            f"found {list(df.columns)}."
        )
    if "n_images" in df.columns:
        df["n_images"] = pd.to_numeric(df["n_images"]).astype("Int64")
    return df


class LabelHint(UserWarning):
    """A hint from a label search, such as the meanings a word finds.

    The searches of :class:`Labels` and ``sub.labels`` give it when a word
    finds several labels (``"water"``), when a label is also a category
    (``"dog"``), or when a search finds nothing only because the abstract
    images are left out. It is a :class:`UserWarning`, so Python shows
    the same hint from the same line of code only once. To turn the hints
    off, wrap the code in ``warnings.catch_warnings()`` with
    ``warnings.simplefilter("ignore", LabelHint)``.

    >>> import warnings
    >>> with warnings.catch_warnings():
    ...     warnings.simplefilter("ignore", laion_fmri.LabelHint)
    ...     dogs = labels.images_with("dog")
    """


class Labels:
    """Lazy reader for the per-stimulus labels CSV.

    Reads the CSV on first access and keeps a per-image lookup.

    Parameters
    ----------
    data_dir : str or Path, optional
        Override the configured data directory. Defaults to
        :func:`laion_fmri.config.get_data_dir`. A leading ``~`` stands
        for the home folder.

    Raises
    ------
    FileNotFoundError
        If ``stimuli/task-images_desc-labels.csv`` is not present.
        Run ``laion-fmri download-labels`` to fetch it.
    """

    def __init__(self, data_dir=None):
        self.data_dir = (
            Path(data_dir) if data_dir is not None else Path(get_data_dir())
        ).expanduser()
        self._csv_path = labels_path(self.data_dir)
        if not self._csv_path.exists():
            raise FileNotFoundError(
                f"Labels not found at {self._csv_path}. "
                "Run `laion-fmri download-labels` first."
            )
        self._meta: pd.DataFrame | None = None
        self._rows_by_image: dict[str, object] | None = None
        self._image_pos: dict[str, int] = {}
        # The dictionary is read on first use: by category searches,
        # word sources and the dictionary helpers. A label search reads it
        # only if the file is there, to warn when the label is also a
        # category.
        self._dict_path = label_dictionary_path(self.data_dir)
        self._dictionary: pd.DataFrame | None = None
        self._members: dict[str, list[str]] | None = None
        self._word_sources: dict[str, dict[str, str]] = {}
        self._twins: dict[str, list[str]] | None = None
        self._dict_twins: dict[str, list[str]] | None = None
        self._subsets: pd.DataFrame | None = None

    # ── shape / inventory ─────────────────────────────────────

    @property
    def metadata(self) -> pd.DataFrame:
        """The labels CSV as a DataFrame (one row per image x label).

        Columns: ``image_name``, ``label_rank``, ``label``, ``labeled_by``,
        ``seen_by``, ``share``, ``clicks_good``, ``clicks_bad``,
        ``noclicks_good``, ``noclicks_bad``. Rows are in file order.
        """
        if self._meta is None:
            meta = _read_labels_csv(self._csv_path)
            self._rows_by_image = meta.groupby(
                "image_name", sort=False,
            ).indices
            self._image_pos = {
                name: i
                for i, name in enumerate(
                    pd.unique(meta["image_name"]).tolist()
                )
            }
            self._meta = meta
        return self._meta

    def __len__(self) -> int:
        return len(self.metadata)

    def images(self) -> list[str]:
        """Image names that have labels, in file (= stimulus HDF5) order."""
        _ = self.metadata
        return list(self._image_pos)

    def __contains__(self, image_name) -> bool:
        _ = self.metadata
        return image_name in (self._rows_by_image or {})

    # ── per-image access ──────────────────────────────────────

    def get(
        self,
        image_name: str,
        *,
        min_seen_by: str | None = None,
        max_rank: int | None = None,
        word_source: str | None = None,
    ) -> pd.DataFrame:
        """Return the label rows of one image, as a DataFrame.

        Rows are ordered by ``label_rank`` (rank 1 first).

        Parameters
        ----------
        image_name : str
        min_seen_by : {"most", "half", "few", "none"}, optional
            Keep only labels rated at least this surely: ``"half"`` keeps
            ``"seen by most"`` and ``"seen by half"``. The full text
            (``"seen by half"``) works too. Abstract labels (abstract
            images, not rated) are always kept. ``None`` (default) keeps
            every label, including ``"seen by none"``.
        max_rank : int, optional
            Keep only labels with ``label_rank <= max_rank``, e.g.
            ``max_rank=1`` for the first label only.
        word_source : str, optional
            One of ``"THINGS"``, ``"MSCOCO"``, ``"LAION"``, ``"rater"`` or
            ``"author"`` (:data:`WORD_SOURCES`). Keep only labels of this
            word source (any case); see the module notes on word sources.
            With ``"THINGS"`` or ``"MSCOCO"`` the table gains a
            ``things_id`` or ``mscoco_id`` column.

        Raises
        ------
        KeyError
            If the image has no labels (every stimulus image has some,
            so this usually means a misspelled name).
        ValueError, TypeError
            If ``min_seen_by``, ``max_rank`` or ``word_source`` is not a
            valid value.
        FileNotFoundError
            If ``word_source`` is used and the label dictionary file is
            missing (it says which source each label comes from).
        """
        _check_filters(min_seen_by, max_rank, word_source)
        names = self._word_source_names(word_source)
        positions = self._positions(image_name)
        rows = self.metadata.iloc[positions]
        rows = _filter_rows(rows, min_seen_by=min_seen_by, max_rank=max_rank)
        if names is not None:
            rows = rows[rows["label"].isin(list(names))]
            column = _ID_COLUMNS.get(_check_word_source(word_source))
            if column is not None:
                rows = rows.assign(**{column: rows["label"].map(names)})
        return rows.sort_values("label_rank", kind="stable").reset_index(
            drop=True,
        )

    def list(
        self,
        image_name: str,
        *,
        min_seen_by: str | None = None,
        max_rank: int | None = None,
        word_source: str | None = None,
    ) -> list[str]:
        """Labels of ``image_name`` as a list of strings, rank 1 first.

        ``min_seen_by``, ``max_rank`` and ``word_source`` filter as in
        :meth:`get`. With ``word_source="THINGS"`` or ``"MSCOCO"`` the
        labels are given by their THINGS or MS-COCO names, each name
        once.

        >>> name = "shared_12rep_LAION_cluster_1003_i0.jpg"
        >>> stim.labels.list(name, min_seen_by="most")  # surest labels only
        >>> stim.labels.list(name, max_rank=3)          # the first three
        >>> stim.labels.list(name, word_source="THINGS")

        Raises
        ------
        KeyError
            If the image has no labels.
        ValueError, TypeError, FileNotFoundError
            As in :meth:`get`.
        """
        rows = self.get(
            image_name, min_seen_by=min_seen_by, max_rank=max_rank,
            word_source=word_source,
        )
        column = _ID_COLUMNS.get(_check_word_source(word_source), "label")
        names = rows[column].tolist()
        if word_source is not None:
            names = list(dict.fromkeys(names))  # two labels can share an id
        return names

    # ── search ────────────────────────────────────────────────

    def images_with(
        self,
        label: str | None = None,
        *,
        category: str | None = None,
        stimuli: str | None = None,
        dataset: str | list[str] | None = None,
        abstract: str = "exclude",
        min_seen_by: str | None = None,
        max_rank: int | None = None,
        word_source: str | None = None,
    ) -> list[str]:
        """Images that carry a label, or any label of a category.

        Give ``label`` or ``category`` (not both). Images where a
        matching label is label 1 come first, then those where it is
        label 2, and so on. Images with the same rank keep dataset
        order (the order of ``task-images_metadata.csv``). An image
        with several matching labels counts once, at its best rank.

        The 113 abstract images (OOD shapes, Gabor patches and classic
        illusions, labeled by the authors) are left out unless
        ``abstract`` asks for them. ``stimuli`` and ``dataset`` keep
        only images of that part of the stimulus set. Without ``label``
        and ``category`` the result is every image of the part the
        filters select, in dataset order:
        ``images_with(abstract="only")`` gives the abstract images.

        Parameters
        ----------
        label : str, optional
            One label (labels are lowercase), e.g. ``"dog"`` or
            ``"bat (animal)"``. A word without its meaning in brackets
            also finds the labels that spell it with one, so
            ``"chihuahua"`` finds ``"chihuahua (dog)"``, and ``"water"``
            finds both ``"water (body of water)"`` and
            ``"water (drinkable)"``, with a hint that names them.
        category : str, optional
            A category from the label dictionary, e.g. ``"dog"``,
            ``"food"`` or ``"people"``. Matches the category word itself
            if it is a label, and every label under it, all the way down
            the nesting: ``category="food"`` also finds ``"apple"``
            through ``"fruit"``. A few labels are left out by hand where
            the nesting joins two meanings of one word:
            ``category="pet"`` does not reach the tiger through ``"cat"``
            (:data:`CATEGORY_EXCLUSIONS`). Needs the label dictionary
            file.
        stimuli : {"shared", "unique"}, optional
            Keep only images all participants saw (shared) or only one
            saw (unique), as ``sub.get_betas(stimuli=...)`` does.
        dataset : str or list of str, optional
            Keep only images from these datasets: ``"LAION"``,
            ``"THINGS"``, ``"THINGSplus"``, ``"NSD"`` or ``"OOD"`` (any
            case; :data:`DATASETS`).
        abstract : {"exclude", "only", "include"}, default "exclude"
            Leave the abstract images out, take only them, or take every
            image.
        min_seen_by : {"most", "half", "few", "none"}, optional
            Count the image only if a matching label is rated at least
            this surely on it; see :meth:`get`. Abstract labels always
            count.
        max_rank : int, optional
            Count the image only if a matching label has ``label_rank <=
            max_rank`` on it, e.g. ``max_rank=1`` for images whose first
            label it is.
        word_source : str, optional
            One of ``"THINGS"``, ``"MSCOCO"``, ``"LAION"``, ``"rater"`` or
            ``"author"`` (:data:`WORD_SOURCES`). Match only labels of this
            word source (any case); see the module notes on word sources.
            With ``"THINGS"`` or ``"MSCOCO"``, ``label`` is a THINGS or
            MS-COCO name: ``images_with("walker2", word_source="THINGS")``
            finds the label ``"baby walker"``.

        Returns
        -------
        list of str
            Image names. Empty if the filters leave no image, or if
            ``label`` is a label of the dictionary that no image carries.

        Raises
        ------
        KeyError
            If ``label`` is neither on an image nor in the label
            dictionary, and no label spells it with a meaning in
            brackets, or ``category`` is not a category. The message
            names close matches.
        TypeError
            If both ``label`` and ``category`` are given, the one given
            is not a string, ``min_seen_by``, ``max_rank`` or
            ``word_source`` is given without either, or ``dataset`` is
            not a name or a list of names.
        ValueError
            If ``stimuli``, ``dataset``, ``abstract``, ``min_seen_by``,
            ``max_rank`` or ``word_source`` is not a valid value, or
            ``stimuli`` or ``dataset`` is used on image names that do not
            follow the release naming (``shared_`` or ``unique_``, then
            the dataset).
        FileNotFoundError
            If ``category`` or ``word_source`` is used and the label
            dictionary file is missing.

        Warns
        -----
        LabelHint
            If ``label`` is also a category, the search does not find
            the labels under it (``"dog"`` does not find ``"puppy"``),
            and the warning points to ``category=``.
            Also if ``label`` finds several labels because they spell it
            with a meaning in brackets (``"water"``, or ``"star"`` with
            ``"star (shape)"`` and ``"star (sky)"``), or if it is also the
            THINGS or MS-COCO name of another label (``"mouse"`` and
            ``"computer mouse"``). The warning names the labels. Also if
            the result is empty only because the abstract images are
            left out.

        Examples
        --------
        >>> stim.labels.images_with("dog")
        >>> stim.labels.images_with("dog", min_seen_by="most", max_rank=3)
        >>> stim.labels.images_with(category="dog")      # dog + breeds
        >>> stim.labels.images_with(category="people", min_seen_by="most")
        >>> stim.labels.images_with(category="animal", word_source="THINGS")
        >>> stim.labels.images_with(category="animal", stimuli="shared")
        >>> stim.labels.images_with(dataset="OOD", abstract="only")
        """
        return self._find_images(
            label, category, min_seen_by, max_rank, word_source,
            caller="images_with", stimuli=stimuli, dataset=dataset,
            abstract=abstract,
        )

    def _find_images(self, label, category, min_seen_by, max_rank,
                     word_source, caller, stimuli=None, dataset=None,
                     abstract="exclude"):
        """:meth:`images_with` for it and for ``sub.labels.trial_mask``.

        ``caller`` names the public method in error messages; warnings
        point at the line that called it.
        """
        label, category = _plain(label), _plain(category)
        stimuli, datasets, abstract = _check_subset(stimuli, dataset,
                                                    abstract)
        _check_filters(min_seen_by, max_rank, word_source)
        if label is not None and category is not None:
            raise TypeError(
                "Give label or category, not both, e.g. "
                f"{caller}('dog') or {caller}(category='dog')."
            )
        keep = self._image_subset(stimuli, datasets, abstract)
        if label is None and category is None:
            if (min_seen_by, max_rank, word_source) != (None, None, None):
                raise TypeError(
                    "min_seen_by, max_rank and word_source need a label or "
                    f"category, e.g. {caller}('dog', min_seen_by='most')."
                )
            return keep.index[keep.to_numpy()].tolist()
        wanted = self._search_labels(label, category, word_source, caller,
                                     abstract)
        meta = self.metadata
        rows = meta[meta["label"].isin(wanted)]
        if category is not None:
            rows = rows[~((rows["labeled_by"] == "author")
                          & rows["label"].isin(_AUTHOR_SHAPE_WORDS))]
        rows = _filter_rows(rows, min_seen_by=min_seen_by, max_rank=max_rank)
        inside = rows["image_name"].map(keep).to_numpy(dtype=bool)
        if not inside.any() and abstract == "exclude" and len(rows):
            with_abstract = self._image_subset(stimuli, datasets, "include")
            if rows["image_name"].map(with_abstract).any():
                what = (f"the label {label!r}" if label is not None
                        else f"the category {category!r}")
                warnings.warn(
                    f"{caller} found no image: {what} matches only "
                    "abstract images, which are left out by default. Use "
                    "abstract='include' to add them, or abstract='only'.",
                    LabelHint,
                    stacklevel=3,  # the caller of images_with / trial_mask
                )
        rows = rows[inside]
        order = rows["image_name"].map(self._image_pos)
        rows = rows.assign(_order=order).sort_values(
            ["label_rank", "_order"], kind="stable",
        )
        # Sorted by rank first, so the first row of an image is its best.
        return rows["image_name"].drop_duplicates().tolist()

    def _image_subset(self, stimuli, datasets, abstract) -> pd.Series:
        """Which images (index, dataset order) the subset filters keep.

        Arguments as returned by :func:`_check_subset`.
        """
        if self._subsets is None:
            meta = self.metadata
            images = self.images()
            author = set(
                meta.loc[meta["labeled_by"] == "author", "image_name"]
            )
            parsed = [_IMAGE_NAME.match(name) for name in images]
            self._subsets = pd.DataFrame({
                "subset": [m.group(1) if m else None for m in parsed],
                "dataset": [
                    (m.group(2).replace("THINGS+", "THINGSplus")
                     if m else None)
                    for m in parsed
                ],
                "abstract": [name in author for name in images],
            }, index=pd.Index(images, name="image_name"))
        table = self._subsets
        keep = pd.Series(True, index=table.index)
        if abstract == "exclude":
            keep &= ~table["abstract"]
        elif abstract == "only":
            keep &= table["abstract"]
        if stimuli is not None or datasets is not None:
            unnamed = table.index[table["subset"].isna()]
            if len(unnamed):
                raise ValueError(
                    "stimuli= and dataset= need the release image names "
                    "(shared_ or unique_, then the dataset, e.g. "
                    f"'unique_LAION_...'); {unnamed[0]!r} is not one."
                )
            if stimuli is not None:
                keep &= table["subset"] == stimuli
            if datasets is not None:
                keep &= table["dataset"].isin(datasets)
        return keep

    def find(self, text: str, *, word_source: str | None = None,
             abstract: str = "exclude") -> list[str]:
        """Labels that contain ``text``, case ignored, sorted.

        A quick way to see how a label is spelled before searching with
        :meth:`images_with`. Only labels that some image carries are
        listed; labels of the abstract images only if ``abstract`` asks
        for them, as in :meth:`images_with`.

        Parameters
        ----------
        text : str
            Part of a label, e.g. ``"walker"`` or ``"(dog)"``.
        word_source : str, optional
            One of ``"THINGS"``, ``"MSCOCO"``, ``"LAION"``, ``"rater"`` or
            ``"author"`` (:data:`WORD_SOURCES`). Look only at the labels
            of this word source, as in :meth:`get`. With ``"THINGS"`` or
            ``"MSCOCO"``, ``text`` is matched against their THINGS or
            MS-COCO names, and those names are returned, each once.
        abstract : {"exclude", "only", "include"}, default "exclude"
            Look at the labels of the other images, of the abstract
            images only, or of every image.

        Returns
        -------
        list of str
            Empty if no label contains ``text``.

        Raises
        ------
        TypeError
            If ``text`` is not a string.
        ValueError
            If ``text`` is empty, or ``word_source`` or ``abstract`` is
            not a valid value.
        FileNotFoundError
            If ``word_source`` is used and the label dictionary file is
            missing.

        Warns
        -----
        LabelHint
            If the result is empty only because the abstract images are
            left out.

        Examples
        --------
        >>> stim.labels.find("walker")
        >>> stim.labels.find("(dog)")                   # the dog breeds
        >>> stim.labels.find("walker", word_source="THINGS")
        >>> stim.labels.find("illusion", abstract="only")
        """
        text = _plain(text)
        if not isinstance(text, str):
            raise TypeError(f"text must be a string; got {text!r}.")
        if text == "":
            raise ValueError("text must not be empty.")
        _, _, abstract = _check_subset(None, None, abstract)
        names = self._word_source_names(word_source)
        needle = text.casefold()
        meta = self.metadata

        def matching(mode):
            keep = self._image_subset(None, None, mode)
            on_images = meta["image_name"].map(keep).to_numpy(dtype=bool)
            carried = pd.unique(meta.loc[on_images, "label"])
            if names is not None:
                carried = {names[lab] for lab in carried if lab in names}
            return sorted({
                lab for lab in carried if needle in lab.casefold()
            })

        found = matching(abstract)
        if not found and abstract == "exclude" and matching("include"):
            warnings.warn(
                f"find found no label: labels containing {text!r} are "
                "only on abstract images, which are left out by default. "
                "Use abstract='include' to add them, or abstract='only'.",
                LabelHint,
                stacklevel=2,
            )
        return found

    # ── dictionary and categories ─────────────────────────────

    @property
    def dictionary(self) -> pd.DataFrame:
        """The label dictionary as a DataFrame (one row per label).

        Columns: ``label``, ``word_source`` (word sources the label comes
        from, ``;``-delimited: ``THINGS``, ``LAION``, ``MSCOCO``,
        ``rater``, ``author``), ``things_id``, ``mscoco_id``,
        ``things_category``, ``laion_category`` (``;``-delimited) and
        ``n_images``. Empty ids and categories are missing values. Rows
        are in file order (alphabetical).

        Read from ``task-images_desc-labeldictionary.csv`` on first use.

        >>> d = stim.labels.dictionary
        >>> d[d["things_id"].notna()]       # labels that are THINGS concepts
        """
        return self._load_dictionary()

    def categories(self) -> list[str]:
        """All category names, sorted.

        Any of them works as ``category=`` in :meth:`images_with` and in
        :meth:`members`.
        """
        return sorted(self._category_members())

    def categories_of(self, label: str) -> list[str]:
        """The categories a label belongs to, as listed in the dictionary.

        THINGS categories first, then LAION ones, in file order. Only
        the direct categories: ``"chihuahua (dog)"`` gives ``["dog"]``,
        not also ``"animal"``. Empty for a label without a category
        (the current dictionary has none). A category whose search
        leaves the label out (:data:`CATEGORY_EXCLUSIONS`) is not
        named. With the current
        dictionary file that never happens; with an earlier file
        ``"keyboard (computer)"`` gives ``[]``, not
        ``["musical instrument"]``.

        A word without its meaning in brackets gives the categories of
        every label that spells it with one, each category once, so
        ``"chihuahua"`` gives ``["dog"]``. For several such labels
        (``"bow"``), or a label and such labels (``"star"``), it gives a
        hint that names them.

        >>> stim.labels.categories_of("dog")
        ['animal', 'pet', 'domestic animal']

        Raises
        ------
        KeyError
            If ``label`` is not in the dictionary and no label there
            spells it with a meaning in brackets. The message names
            close matches.
        TypeError
            If ``label`` is not a string.
        FileNotFoundError
            If the label dictionary file is missing.

        Warns
        -----
        LabelHint
            If the categories come from several labels that spell
            ``label`` with a meaning in brackets, or from ``label`` and
            such labels. Also if such a word is the THINGS or MS-COCO
            name of another label (``"mouse"`` and ``"computer mouse"``).
        """
        label = _plain(label)
        if not isinstance(label, str):
            raise TypeError(
                f"label must be one label (a string); got {label!r}."
            )
        dictionary = self._load_dictionary()
        rows = dictionary[dictionary["label"] == label]
        senses = self._dictionary_spelled_out(label)
        if rows.empty and not senses:
            close = _close_matches(label, dictionary["label"].tolist())
            hint = f" Close matches: {close}." if close else ""
            raise KeyError(f"No label {label!r} in the dictionary.{hint}")
        if not senses:
            return self._direct_categories(rows.iloc[0])
        names = ([label] if not rows.empty else []) + senses
        found: list[str] = []
        for name in names:
            row = dictionary[dictionary["label"] == name].iloc[0]
            for cat in self._direct_categories(row):
                if cat not in found:
                    found.append(cat)
        note = self._categories_note(label, names, senses)
        if note:
            warnings.warn(note, LabelHint, stacklevel=2)
        return found

    @staticmethod
    def _direct_categories(row) -> list[str]:
        """The categories of one dictionary row, as :meth:`categories_of`
        gives them for a label."""
        found: list[str] = []
        for column in _CATEGORY_COLUMNS:
            cats = row[column]
            if isinstance(cats, str):
                found += [c.strip() for c in cats.split(";") if c.strip()]
        return [
            c for c in found
            if row["label"] not in CATEGORY_EXCLUSIONS.get(c, frozenset())
        ]

    def _categories_note(self, label, names, senses) -> str:
        """The warning text of :meth:`categories_of` for a word that
        labels spell with a meaning in brackets, or ``""`` for none."""
        if label in names:
            text = (
                f"These are the categories of the label {label!r} and of "
                "all labels that spell it with a meaning in brackets, "
                f"{senses}. For the categories of one label only, spell it "
                f"in full, e.g. categories_of({senses[0]!r})."
            )
        elif len(senses) > 1:
            text = (
                f"{label!r} has several meanings, and these are the "
                f"categories of all of them, the labels {senses}. For the "
                "categories of one meaning only, spell it in full, e.g. "
                f"categories_of({senses[0]!r})."
            )
        else:
            text = ""
        other = self._other_name_note(label, set(names), "categories_of")
        if other and not text:
            text = f"This search finds the label {senses[0]!r}."
        return text + other

    def members(
        self, category: str, *, word_source: str | None = None,
    ) -> list[str]:
        """Labels a search with ``category=`` matches, sorted.

        The category word itself if it is a label, plus every label
        under it, all the way down the nesting, without the labels
        :data:`CATEGORY_EXCLUSIONS` leaves out of this category.
        Includes labels of the dictionary that no image carries.

        ``word_source`` keeps only labels of one word source, as in
        :meth:`get`. With ``"THINGS"`` or ``"MSCOCO"`` the labels are
        given by their THINGS or MS-COCO names, each name once.

        >>> stim.labels.members("dog")       # "dog" and the dog breeds
        >>> stim.labels.members("animal", word_source="THINGS")

        Raises
        ------
        KeyError
            If ``category`` is not a category. The message names close
            categories.
        FileNotFoundError
            If the label dictionary file is missing.
        """
        found = self._labels_under(category)
        names = self._word_source_names(word_source)
        if names is None:
            return sorted(found)
        return sorted({names[label] for label in found if label in names})

    # ── categories (internals) ────────────────────────────────

    def _load_dictionary(self) -> pd.DataFrame:
        if self._dictionary is None:
            if not self._dict_path.exists():
                raise FileNotFoundError(
                    f"Label dictionary not found at {self._dict_path}. "
                    "Run `laion-fmri download-labels` first."
                )
            self._dictionary = _read_dictionary_csv(self._dict_path)
        return self._dictionary

    def _category_members(self) -> dict[str, list[str]]:
        """Direct members of every category: ``{category: [label, ...]}``."""
        if self._members is None:
            dictionary = self._load_dictionary()
            members: dict[str, list[str]] = {}
            for column in _CATEGORY_COLUMNS:
                for label, cats in zip(dictionary["label"],
                                       dictionary[column]):
                    if not isinstance(cats, str):
                        continue
                    for cat in cats.split(";"):
                        cat = cat.strip()
                        if cat:
                            members.setdefault(cat, []).append(label)
            self._members = members
        return self._members

    def _is_category(self, word) -> bool:
        """True if ``word`` is a category.

        False when the dictionary file is missing, so label search keeps
        working with the labels file alone.
        """
        if not self._dict_path.exists():
            return False
        return word in self._category_members()

    def _labels_under(self, category: str) -> set[str]:
        """Labels a category search matches.

        The category word itself if it is a label, plus every label
        under it, following the nesting down. Safe against loops in the
        nesting (some categories contain each other).
        """
        category = _plain(category)
        if not isinstance(category, str):
            raise TypeError(
                "category must be one category name (a string); "
                f"got {category!r}."
            )
        members = self._category_members()
        if category not in members:
            raise KeyError(self._unknown_category_message(category))
        known = set(self._load_dictionary()["label"])
        found: set[str] = set()
        seen: set[str] = set()
        todo = [category]
        while todo:
            word = todo.pop()
            if word in seen:
                continue
            seen.add(word)
            if word in known:
                found.add(word)
            todo.extend(members.get(word, ()))
        return found - CATEGORY_EXCLUSIONS.get(category, frozenset())

    def _unknown_category_message(self, category: str) -> str:
        message = f"No category {category!r}."
        if category in set(self._load_dictionary()["label"]):
            message += (
                f" {category!r} is a label, not a category. Search it as "
                f"a label: images_with({category!r})."
            )
        close = _close_matches(category, self.categories())
        if close:
            message += f" Close categories: {close}."
        return message

    def _unknown_label_message(self, label: str, word_source=None) -> str:
        canonical = _check_word_source(word_source)
        if canonical is None:
            message = f"No image carries the label {label!r}."
            known = pd.unique(self.metadata["label"]).tolist()
            message += self._id_hint(label)
        else:
            names = self._word_source_names(canonical)
            message = f"No image carries a {canonical} label {label!r}."
            if names.get(label, label) != label:
                message += (
                    f" In {canonical} the label {label!r} is named "
                    f"{names[label]!r}."
                )
            elif label not in names and label in set(self.metadata["label"]):
                message += (
                    f" {label!r} is a label, but not in the {canonical} "
                    "word source."
                )
            known = sorted(set(names.values()))
            forms = (self._spelled_out(label)
                     if canonical not in _ID_COLUMNS else [])
            if len(forms) == 1:
                message += (
                    f" {forms[0]!r} spells it with a meaning in brackets, "
                    f"but is not in the {canonical} word source."
                )
            elif forms:
                message += (
                    f" The labels {forms} spell it with a meaning in "
                    f"brackets, but are not in the {canonical} word source."
                )
        is_category = self._is_category(label)
        if is_category:
            message += (
                f" {label!r} is a category: use category={label!r} to "
                "find the images of all labels under it."
            )
        close = _close_matches(label, known)
        if close:
            message += f" Close matches: {close}."
        elif not is_category and canonical is None:
            message += (
                " Labels are lowercase. A word without its meaning in "
                "brackets also works, e.g. 'chihuahua' finds "
                "'chihuahua (dog)'."
            )
        return message

    def _id_hint(self, label: str) -> str:
        """Hint for a THINGS or MS-COCO name searched without
        ``word_source`` (empty without the dictionary file)."""
        if not self._dict_path.exists():
            return ""
        hint = ""
        for word_source in _ID_COLUMNS:
            names = self._word_source_names(word_source)
            owners = sorted(
                lab for lab, name in names.items() if name == label
            )
            if owners:
                hint += (
                    f" {label!r} is the {word_source} name of the label(s) "
                    f"{owners}: search with word_source={word_source!r}, or "
                    "use the label as written."
                )
        return hint

    def _word_source_names(self, word_source) -> dict[str, str] | None:
        """``{label: name}`` for the labels of a word source, or None.

        The name is the THINGS or MS-COCO id for those two sources (every
        label with an id belongs to them) and the label itself for the
        others (labels whose ``word_source`` names the source).
        """
        canonical = _check_word_source(word_source)
        if canonical is None:
            return None
        if canonical not in self._word_sources:
            dictionary = self._load_dictionary()
            column = _ID_COLUMNS.get(canonical)
            if column is not None:
                rows = dictionary[dictionary[column].notna()]
                names = dict(zip(rows["label"], rows[column]))
            else:
                in_source = dictionary["word_source"].map(
                    lambda s: canonical in [x.strip() for x in s.split(";")]
                )
                names = {
                    label: label
                    for label in dictionary.loc[in_source, "label"]
                }
            self._word_sources[canonical] = names
        return self._word_sources[canonical]

    def _search_labels(self, label, category, word_source=None,
                       caller="images_with", abstract="exclude") -> set[str]:
        """The labels a search for ``label`` or ``category`` matches.

        Called by :meth:`_find_images`; its warnings use stacklevel 4,
        the line that called ``images_with`` or ``trial_mask``. Exactly
        one of ``label`` and ``category`` is given (checked there).
        """
        names = self._word_source_names(word_source)
        if category is not None:
            found = self._labels_under(category)
            if names is not None:
                found = {lab for lab in found if lab in names}
            return found
        if not isinstance(label, str):
            raise TypeError(
                f"label must be one label (a string); got {label!r}."
            )
        by_name = _check_word_source(word_source) in _ID_COLUMNS
        if names is not None and by_name:
            # A THINGS or MS-COCO name can stand for several labels.
            matched = {lab for lab, name in names.items() if name == label}
            senses = []
        else:
            # The word also finds the labels that spell it with a meaning
            # in brackets: "chihuahua" -> "chihuahua (dog)".
            senses = self._spelled_out(label)
            if names is None:
                plain = (self.metadata["label"].eq(label).any()
                         or self._in_dictionary({label}))
            else:
                plain = label in names
                senses = [s for s in senses if s in names]
            matched = ({label} if plain else set()) | set(senses)
        carried = self.metadata["label"].isin(matched).any()
        if not carried and not self._in_dictionary(matched):
            raise KeyError(self._unknown_label_message(label, word_source))
        note = self._search_note(label, matched, senses, names, caller,
                                 abstract)
        if note:
            warnings.warn(
                note,
                LabelHint,
                stacklevel=4,  # the caller of images_with / trial_mask
            )
        return matched

    def _search_note(self, label, matched, senses, names, caller,
                     abstract="exclude") -> str:
        """The warning text of a label search, or ``""`` for none.

        ``senses`` are the labels that spell ``label`` with a meaning in
        brackets and that the search uses. A search gives one warning at
        most. The sentence on the abstract images that the search leaves
        out comes only with the default ``abstract="exclude"``.
        """
        ordered = ([label] if label in matched else []) + list(senses)
        if self._is_category(label):
            under = self._labels_under(label)
            if names is not None:
                under = {lab for lab in under if lab in names}
            n_under = len(under - matched)
            text = (
                f"{label!r} is also a category with {n_under} label(s) "
                "under it. "
            )
            if not senses:
                return text + (
                    f"This search uses the label {label!r} only. Use "
                    f"category={label!r} to include the labels under it."
                )
            uses = (f"the label {ordered[0]!r}" if len(ordered) == 1
                    else f"the labels {ordered}")
            text += (
                f"This search uses only {uses}. Use category={label!r} to "
                "include the labels under it"
            )
            if len(ordered) > 1:
                text += (
                    f", or spell one label in full, e.g. "
                    f"{caller}({senses[0]!r})"
                )
            return text + "."
        if not senses:
            return ""
        if label in matched:
            text = (
                f"This search finds the label {label!r} and all labels "
                f"that spell it with a meaning in brackets, {senses}."
            )
            rows = self.metadata[self.metadata["label"] == label]
            if (abstract == "exclude" and not rows.empty
                    and (rows["labeled_by"] == "author").all()):
                text += (
                    f" {label!r} itself is an author label of the abstract "
                    f"images, which {caller} leaves out unless "
                    "abstract='include' or abstract='only'."
                )
            text += (
                " To search one label only, spell it in full, e.g. "
                f"{caller}({senses[0]!r})."
            )
        elif len(senses) > 1:
            text = (
                f"{label!r} has several meanings, and this search finds all "
                f"of them, the labels {senses}. To search one meaning only, "
                f"spell it in full, e.g. {caller}({senses[0]!r})."
            )
        else:
            text = ""
        other = self._other_name_note(label, matched, caller)
        if other and not text:
            text = f"This search finds the label {senses[0]!r}."
        return text + other

    def _other_name_note(self, label, matched, caller) -> str:
        """Sentences for a word that is also the THINGS or MS-COCO name of
        labels outside ``matched`` (``"mouse"`` and ``"computer mouse"``),
        each starting with a space, or ``""``."""
        if not self._dict_path.exists():
            return ""
        note, others = "", []
        for word_source in _ID_COLUMNS:
            names = self._word_source_names(word_source)
            owners = sorted(
                lab for lab, name in names.items()
                if name == label and lab not in matched
            )
            if owners:
                what = (f"the label {owners[0]!r}" if len(owners) == 1
                        else f"the labels {owners}")
                note += f" {label!r} is also the {word_source} name of {what}."
                others += owners
        if others:
            which = "that one" if len(others) == 1 else "one of them"
            note += f" If you meant {which}, search {caller}({others[0]!r})."
        return note

    def _in_dictionary(self, labels) -> bool:
        """True if one of ``labels`` is in the dictionary (file present)."""
        if not self._dict_path.exists():
            return False
        return bool(set(labels) & set(self._load_dictionary()["label"]))

    def _spelled_out(self, label) -> list[str]:
        """Labels on images that spell ``label`` with a meaning in
        brackets: ``"orange"`` → ``["orange (fruit)"]``. Sorted."""
        if self._twins is None:
            self._twins = _bracket_forms(pd.unique(self.metadata["label"]))
        return self._twins.get(label, [])

    def _dictionary_spelled_out(self, label) -> list[str]:
        """As :meth:`_spelled_out`, from the labels of the dictionary."""
        if self._dict_twins is None:
            self._dict_twins = _bracket_forms(
                self._load_dictionary()["label"]
            )
        return self._dict_twins.get(label, [])

    # ── internals ─────────────────────────────────────────────

    def _positions(self, image_name: str):
        image_name = _plain(image_name)
        _ = self.metadata
        positions = (self._rows_by_image or {}).get(image_name)
        if positions is None:
            raise KeyError(
                f"No labels for image {image_name!r}: it is not in "
                f"{self._csv_path.name}."
            )
        return positions
