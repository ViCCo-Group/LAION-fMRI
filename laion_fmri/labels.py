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

The CSV is long-form (one row per image x label). Its rows follow the
order of ``task-images_metadata.csv`` (the stimulus HDF5 order), and the
labels of one image are in consecutive rows. Columns:

=====================  ======================================================
``image_name``         Stimulus filename. Join key against
                       ``task-images_metadata.csv``.
``label_idx``          Rank of the label within the image, ``1`` = first.
``label``              The label text.
``source``             How the label came to the image: ``"model"``,
                       ``"human"``, ``"recovered"``, ``"filler"`` or
                       ``"author"``.
``category``           How many raters saw the label: ``"seen by most"``,
                       ``"seen by half"``, ``"seen by few"`` or
                       ``"seen by none"``. Missing for author labels.
``share``              Share of raters who clicked the label, in percent.
                       Missing for author labels.
``clicks_good``,       Clicks and non-clicks of raters classed good or
``clicks_bad``,        bad. Missing for author labels.
``noclicks_good``,
``noclicks_bad``
=====================  ======================================================

Author labels were written by the dataset authors for the 113 abstract
images and were not rated, so their rating columns are missing.

The label dictionary (``stimuli/task-images_desc-labeldictionary.csv``,
one row per label) says which categories each label belongs to
(``things_category`` and ``laion_category``, ``;``-delimited). A
category can itself be a label with categories of its own, so
categories nest: ``"food"`` holds ``"fruit"``, which holds ``"apple"``.
Searching by category follows this nesting all the way down. The
package adds one grouping of its own, ``"people"``, which stands for
the categories ``"human"`` and ``"group of people"`` together.

The labels are public and do not need the stimulus images: read them
with :class:`Labels` directly. With the images downloaded, the same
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

>>> stim.labels.images_with("dog", seen_by="most")

Images that carry ``"dog"`` or any label under it (the dog breeds), or
any label of a person or a group of people:

>>> stim.labels.images_with(category="dog")
>>> stim.labels.images_with(category="people")

Word lists: the dictionary says which word lists each label comes from
(``source``): THINGS (``"THINGS"``), MS-COCO (``"MSCOCO"``), the LAION
captions (``"LAION"``), entries typed by raters (``"human"``) and the
author labels (``"author"``). ``word_list=`` keeps only the labels of
one list. With ``"THINGS"`` or ``"MSCOCO"`` it also names every label by
its id in that database, both in results and in a label you search
for: ``"baby walker"`` is ``"walker2"`` in THINGS and ``"bike"`` is
``"bicycle"`` in MS-COCO. Here THINGS means every label with a
``things_id`` and MS-COCO every label with an ``mscoco_id``. Two labels
can share one id (``"cooker"`` and ``"crock pot"`` are both THINGS
``"cooker"``).

>>> stim.labels.list("shared_12rep_LAION_cluster_1003_i0.jpg",
...                  word_list="THINGS")
['hand', 'finger', 'nail_polish', 'sweater']
>>> stim.labels.images_with("walker2", word_list="THINGS")
>>> stim.labels.members("animal", word_list="THINGS")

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
_TEXT_COLUMNS = ("image_name", "label", "source", "category")

#: Rating columns: whole numbers, missing for author labels.
_COUNT_COLUMNS = (
    "share", "clicks_good", "clicks_bad", "noclicks_good", "noclicks_bad",
)

#: Columns the reader needs.
_REQUIRED_COLUMNS = ("image_name", "label_idx", "label", "source", "category")

#: Rating levels of the ``category`` column, from most to least sure.
SEEN_BY_LEVELS = (
    "seen by most", "seen by half", "seen by few", "seen by none",
)

#: Dictionary columns that list the categories of a label (";"-delimited).
_CATEGORY_COLUMNS = ("things_category", "laion_category")

#: Dictionary columns that are empty for some labels (read as missing).
_DICTIONARY_OPTIONAL = (
    "things_id", "mscoco_id", "things_category", "laion_category",
)

#: Groupings the package adds on top of the dictionary: an alias names
#: several categories at once. ``"people"`` is neither a label nor a
#: category in the files.
CATEGORY_ALIASES = {"people": ("human", "group of people")}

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

#: Labels a category search leaves out, chosen by hand: searching the
#: category on the left never returns the labels on the right, and
#: :meth:`Labels.categories_of` does not name that category for them.
#: With the current dictionary file this matters where the nesting joins
#: two meanings of one word (``pet`` would reach the tiger through
#: ``cat``). The other entries are for earlier versions of the file,
#: which filed some labels under a category of another meaning of their
#: word (``keyboard (computer)`` under ``musical instrument``); on the
#: current file they change nothing. The dictionary itself
#: (:attr:`Labels.dictionary`) stays as the file.
CATEGORY_EXCLUSIONS = {
    category: frozenset(
        _NESTING_EXCLUSIONS.get(category, set())
        | _MISFILED_EXCLUSIONS.get(category, set())
    )
    for category in sorted(
        set(_NESTING_EXCLUSIONS) | set(_MISFILED_EXCLUSIONS)
    )
}

#: Datasets the images come from, for ``dataset=``: the ``dataset``
#: column of ``task-images_metadata.csv``. Image names write
#: ``THINGSplus`` as ``THINGS+``.
DATASETS = ("LAION", "THINGS", "THINGSplus", "NSD", "OOD")

#: Values of ``abstract=``: leave the abstract images out (the default),
#: take only them, or take every image.
ABSTRACT_MODES = ("exclude", "only", "include")

# Release image names: "shared_" or "unique_", for shared images the
# number of repetitions ("4rep_"), then the dataset.
_IMAGE_NAME = re.compile(
    r"^(shared|unique)_(?:\d+rep_)?(LAION|THINGS\+|THINGS|NSD|OOD)_"
)
_DATASET_NAMES = {d.casefold(): d for d in DATASETS}
_DATASET_NAMES["things+"] = "THINGSplus"

# Author labels of the abstract images that use an everyday word in a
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


#: Word lists of the label dictionary, for ``word_list=``.
WORD_LISTS = ("THINGS", "MSCOCO", "LAION", "human", "author")

#: Word lists whose labels have their own names (ids) in a database.
_ID_COLUMNS = {"THINGS": "things_id", "MSCOCO": "mscoco_id"}


def _check_word_list(word_list):
    """Return the word list's name as in ``WORD_LISTS`` (or None)."""
    if word_list is None:
        return None
    if not isinstance(word_list, str):
        raise TypeError(
            f"word_list must be a string such as 'THINGS'; got {word_list!r}."
        )
    canonical = {w.lower(): w for w in WORD_LISTS}.get(
        word_list.strip().lower(),
    )
    if canonical is None:
        raise ValueError(
            f"word_list must be one of {list(WORD_LISTS)} (any case); "
            f"got {word_list!r}."
        )
    return canonical


def _plain(value):
    """``value`` as a plain ``str`` if it is a string subclass such as
    ``numpy.str_``, so messages show ``'dog'``; anything else as is."""
    return str(value) if isinstance(value, str) else value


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


def _seen_by_levels(seen_by):
    """Return the ``category`` values that pass ``seen_by`` (or None).

    ``seen_by`` names the lowest level to keep: ``"half"`` keeps
    ``"seen by most"`` and ``"seen by half"``. The short form
    (``"half"``) and the full text (``"seen by half"``) both work.
    """
    if seen_by is None:
        return None
    if not isinstance(seen_by, str):
        raise TypeError(
            f"seen_by must be a string such as 'most'; got {seen_by!r}."
        )
    key = seen_by.strip().lower()
    if not key.startswith("seen by "):
        key = "seen by " + key
    if key not in SEEN_BY_LEVELS:
        raise ValueError(
            "seen_by must be 'most', 'half', 'few' or 'none' (or the full "
            f"text, e.g. 'seen by half'); got {seen_by!r}."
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


def _check_filters(seen_by, max_rank, word_list):
    """Check the filter values before anything is read or looked up."""
    _seen_by_levels(seen_by)
    _check_max_rank(max_rank)
    _check_word_list(word_list)


def _filter_rows(rows, seen_by=None, max_rank=None):
    """Keep the label rows that pass ``seen_by`` and ``max_rank``.

    Labels without a rating (the author labels of the abstract images)
    pass every ``seen_by`` level. ``max_rank`` compares against
    ``label_idx``, the rank in the file.
    """
    levels = _seen_by_levels(seen_by)
    rank = _check_max_rank(max_rank)
    keep = pd.Series(True, index=rows.index)
    if levels is not None:
        category = rows["category"]
        keep &= category.isna() | category.isin(levels)
    if rank is not None:
        keep &= rows["label_idx"] <= rank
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
            "label_idx": "int64",
            **{c: "Int64" for c in _COUNT_COLUMNS},
        },
        keep_default_na=False,
        na_values={c: [""] for c in ("category", *_COUNT_COLUMNS)},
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

    Labels and word lists stay text as written. Empty ids and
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
        c for c in ("label", "source", *_CATEGORY_COLUMNS)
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
        Labels are a public stimulus-side metadata file; run
        ``laion-fmri download-labels`` to fetch them.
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
        self._image_order: list[str] | None = None
        self._image_pos: dict[str, int] = {}
        # The dictionary is read on first use: by category searches,
        # word lists and the dictionary helpers. A label search reads it
        # only if the file is there, to warn when the label is also a
        # category.
        self._dict_path = label_dictionary_path(self.data_dir)
        self._dictionary: pd.DataFrame | None = None
        self._members: dict[str, list[str]] | None = None
        self._word_lists: dict[str, dict[str, str]] = {}
        self._twins: dict[str, list[str]] | None = None
        self._subsets: pd.DataFrame | None = None

    # ── shape / inventory ─────────────────────────────────────

    @property
    def metadata(self) -> pd.DataFrame:
        """The labels CSV as a DataFrame (one row per image x label).

        Columns: ``image_name``, ``label_idx``, ``label``, ``source``,
        ``category``, ``share``, ``clicks_good``, ``clicks_bad``,
        ``noclicks_good``, ``noclicks_bad``. Rows are in file order.
        """
        if self._meta is None:
            meta = _read_labels_csv(self._csv_path)
            self._rows_by_image = meta.groupby(
                "image_name", sort=False,
            ).indices
            self._image_order = pd.unique(meta["image_name"]).tolist()
            self._image_pos = {
                name: i for i, name in enumerate(self._image_order)
            }
            self._meta = meta
        return self._meta

    def __len__(self) -> int:
        return len(self.metadata)

    def images(self) -> list[str]:
        """Image names that have labels, in file (= stimulus HDF5) order."""
        _ = self.metadata
        return list(self._image_order or [])

    def __contains__(self, image_name) -> bool:
        _ = self.metadata
        return image_name in (self._rows_by_image or {})

    # ── per-image access ──────────────────────────────────────

    def get(
        self,
        image_name: str,
        *,
        seen_by: str | None = None,
        max_rank: int | None = None,
        word_list: str | None = None,
    ) -> pd.DataFrame:
        """Return the label rows of one image, as a DataFrame.

        Rows are ordered by ``label_idx`` (rank 1 first).

        Parameters
        ----------
        image_name : str
        seen_by : {"most", "half", "few", "none"}, optional
            Keep only labels rated at least this surely: ``"half"`` keeps
            ``"seen by most"`` and ``"seen by half"``. The full text
            (``"seen by half"``) works too. Author labels (abstract
            images, not rated) are always kept. ``None`` (default) keeps
            every label, including ``"seen by none"``.
        max_rank : int, optional
            Keep only labels with ``label_idx <= max_rank``, e.g.
            ``max_rank=1`` for the first label only.
        word_list : {"THINGS", "MSCOCO", "LAION", "human", "author"}, optional
            Keep only labels of this word list (any case); see the module
            notes on word lists. With ``"THINGS"`` or ``"MSCOCO"`` the
            table gains a ``things_id`` or ``mscoco_id`` column.

        Raises
        ------
        KeyError
            If the image has no labels (every stimulus image has some,
            so this usually means a misspelled name).
        ValueError, TypeError
            If ``seen_by``, ``max_rank`` or ``word_list`` is not a valid
            value.
        FileNotFoundError
            If ``word_list`` is used and the label dictionary file is
            missing (it says which list each label comes from).
        """
        _check_filters(seen_by, max_rank, word_list)
        names = self._word_list_names(word_list)
        positions = self._positions(image_name)
        rows = self.metadata.iloc[positions]
        rows = _filter_rows(rows, seen_by=seen_by, max_rank=max_rank)
        if names is not None:
            rows = rows[rows["label"].isin(list(names))]
            column = _ID_COLUMNS.get(_check_word_list(word_list))
            if column is not None:
                rows = rows.assign(**{column: rows["label"].map(names)})
        return rows.sort_values("label_idx", kind="stable").reset_index(
            drop=True,
        )

    def list(
        self,
        image_name: str,
        *,
        seen_by: str | None = None,
        max_rank: int | None = None,
        word_list: str | None = None,
    ) -> list[str]:
        """Labels of ``image_name`` as a list of strings, rank 1 first.

        ``seen_by``, ``max_rank`` and ``word_list`` filter as in
        :meth:`get`. With ``word_list="THINGS"`` or ``"MSCOCO"`` the
        labels are given by their THINGS or MS-COCO names, each name
        once.

        >>> name = "shared_12rep_LAION_cluster_1003_i0.jpg"
        >>> stim.labels.list(name, seen_by="most")   # surest labels only
        >>> stim.labels.list(name, max_rank=3)       # the first three
        >>> stim.labels.list(name, word_list="THINGS")

        Raises
        ------
        KeyError
            If the image has no labels.
        ValueError, TypeError, FileNotFoundError
            As in :meth:`get`.
        """
        rows = self.get(
            image_name, seen_by=seen_by, max_rank=max_rank,
            word_list=word_list,
        )
        column = _ID_COLUMNS.get(_check_word_list(word_list), "label")
        names = rows[column].tolist()
        if word_list is not None:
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
        seen_by: str | None = None,
        max_rank: int | None = None,
        word_list: str | None = None,
    ) -> list[str]:
        """Images that carry a label, or any label of a category.

        Give ``label`` or ``category`` (not both). Images where a
        matching label is label 1 come first, then those where it is
        label 2, and so on. Images with the same rank keep dataset
        order (the order of ``task-images_metadata.csv``). An image
        with several matching labels counts once, at its best rank.

        The 113 abstract images (OOD shapes, Gabor patches and classic
        illusions, labelled by the authors) are left out unless
        ``abstract`` asks for them. ``stimuli`` and ``dataset`` keep
        only images of that part of the stimulus set. Without ``label``
        and ``category`` the result is every image of the part the
        filters select, in dataset order:
        ``images_with(abstract="only")`` gives the abstract images.

        Parameters
        ----------
        label : str, optional
            One label, matched exactly (labels are lowercase, e.g.
            ``"dog"`` or ``"bat (animal)"``).
        category : str, optional
            A category from the label dictionary, e.g. ``"dog"``,
            ``"food"`` or ``"human"``, or the alias ``"people"``
            (``"human"`` and ``"group of people"``). Matches the
            category word itself if it is a label, and every label under
            it, all the way down the nesting: ``category="food"`` also
            finds ``"apple"`` through ``"fruit"``. A few labels are left
            out by hand where the nesting joins two meanings of one word:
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
        seen_by : {"most", "half", "few", "none"}, optional
            Count the image only if a matching label is rated at least
            this surely on it; see :meth:`get`. Author labels always
            count.
        max_rank : int, optional
            Count the image only if a matching label has ``label_idx <=
            max_rank`` on it, e.g. ``max_rank=1`` for images whose first
            label it is.
        word_list : {"THINGS", "MSCOCO", "LAION", "human", "author"}, optional
            Match only labels of this word list (any case); see the
            module notes on word lists. With ``"THINGS"`` or
            ``"MSCOCO"``, ``label`` is a THINGS or MS-COCO name:
            ``images_with("walker2", word_list="THINGS")`` finds the
            label ``"baby walker"``.

        Returns
        -------
        list of str
            Image names. Empty if the filters leave no image, or if
            ``label`` is a label of the dictionary that no image carries.

        Raises
        ------
        KeyError
            If ``label`` is neither on an image nor in the label
            dictionary, or ``category`` is not a category. The message
            names close matches.
        TypeError
            If both ``label`` and ``category`` are given, the one given
            is not a string, ``seen_by``, ``max_rank`` or ``word_list``
            is given without either, or ``dataset`` is not a name or a
            list of names.
        ValueError
            If ``stimuli``, ``dataset``, ``abstract``, ``seen_by``,
            ``max_rank`` or ``word_list`` is not a valid value, or
            ``stimuli`` or ``dataset`` is used on image names that do not
            follow the release naming (``shared_`` or ``unique_``, then
            the dataset).
        FileNotFoundError
            If ``category`` or ``word_list`` is used and the label
            dictionary file is missing.

        Warns
        -----
        UserWarning
            If ``label`` is also a category: the search uses the label
            only, and the warning points to ``category=``. Also, without
            ``word_list``, if other labels spell the same word with a
            meaning in brackets (``"orange"`` and ``"orange (fruit)"``):
            the search uses ``label`` as written, and the warning names
            the others. Also if the result is empty only because the
            abstract images are left out.

        Examples
        --------
        >>> stim.labels.images_with("dog")
        >>> stim.labels.images_with("dog", seen_by="most", max_rank=3)
        >>> stim.labels.images_with(category="dog")      # dog + breeds
        >>> stim.labels.images_with(category="people", seen_by="most")
        >>> stim.labels.images_with(category="animal", word_list="THINGS")
        >>> stim.labels.images_with(category="animal", stimuli="shared")
        >>> stim.labels.images_with(dataset="OOD", abstract="only")
        """
        return self._find_images(
            label, category, seen_by, max_rank, word_list,
            caller="images_with", stimuli=stimuli, dataset=dataset,
            abstract=abstract,
        )

    def _find_images(self, label, category, seen_by, max_rank, word_list,
                     caller, stimuli=None, dataset=None, abstract="exclude"):
        """:meth:`images_with` for it and for ``sub.labels.trial_mask``.

        ``caller`` names the public method in error messages; warnings
        point at the line that called it.
        """
        label, category = _plain(label), _plain(category)
        stimuli, datasets, abstract = _check_subset(stimuli, dataset,
                                                    abstract)
        _check_filters(seen_by, max_rank, word_list)
        if label is not None and category is not None:
            raise TypeError(
                "Give label or category, not both, e.g. "
                f"{caller}('dog') or {caller}(category='dog')."
            )
        keep = self._image_subset(stimuli, datasets, abstract)
        if label is None and category is None:
            if (seen_by, max_rank, word_list) != (None, None, None):
                raise TypeError(
                    "seen_by, max_rank and word_list need a label or "
                    f"category, e.g. {caller}('dog', seen_by='most')."
                )
            return keep.index[keep.to_numpy()].tolist()
        wanted = self._search_labels(label, category, word_list, caller)
        meta = self.metadata
        rows = meta[meta["label"].isin(wanted)]
        if category is not None:
            rows = rows[~((rows["source"] == "author")
                          & rows["label"].isin(_AUTHOR_SHAPE_WORDS))]
        rows = _filter_rows(rows, seen_by=seen_by, max_rank=max_rank)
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
                    UserWarning,
                    stacklevel=3,  # the caller of images_with / trial_mask
                )
        rows = rows[inside]
        order = rows["image_name"].map(self._image_pos)
        rows = rows.assign(_order=order).sort_values(
            ["label_idx", "_order"], kind="stable",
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
            author = set(meta.loc[meta["source"] == "author", "image_name"])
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

    def find(self, text: str, *, word_list: str | None = None,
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
        word_list : {"THINGS", "MSCOCO", "LAION", "human", "author"}, optional
            Look only at the labels of this word list, as in :meth:`get`.
            With ``"THINGS"`` or ``"MSCOCO"``, ``text`` is matched
            against their THINGS or MS-COCO names, and those names are
            returned, each once.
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
            If ``text`` is empty, or ``word_list`` or ``abstract`` is not
            a valid value.
        FileNotFoundError
            If ``word_list`` is used and the label dictionary file is
            missing.

        Warns
        -----
        UserWarning
            If the result is empty only because the abstract images are
            left out.

        Examples
        --------
        >>> stim.labels.find("walker")
        >>> stim.labels.find("(dog)")                   # the dog breeds
        >>> stim.labels.find("walker", word_list="THINGS")
        >>> stim.labels.find("illusion", abstract="only")
        """
        text = _plain(text)
        if not isinstance(text, str):
            raise TypeError(f"text must be a string; got {text!r}.")
        if text == "":
            raise ValueError("text must not be empty.")
        _, _, abstract = _check_subset(None, None, abstract)
        names = self._word_list_names(word_list)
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
                UserWarning,
                stacklevel=2,
            )
        return found

    # ── dictionary and categories ─────────────────────────────

    @property
    def dictionary(self) -> pd.DataFrame:
        """The label dictionary as a DataFrame (one row per label).

        Columns: ``label``, ``source`` (word lists the label comes from,
        ``;``-delimited: ``THINGS``, ``LAION``, ``MSCOCO``, ``human``,
        ``author``), ``things_id``, ``mscoco_id``, ``things_category``,
        ``laion_category`` (``;``-delimited) and ``n_images``. Empty ids
        and categories are missing values. Rows are in file order
        (alphabetical).

        Read from ``task-images_desc-labeldictionary.csv`` on first use.

        >>> d = stim.labels.dictionary
        >>> d[d["things_id"].notna()]       # labels that are THINGS concepts
        """
        return self._load_dictionary()

    def categories(self) -> list[str]:
        """All category names, sorted, plus the alias ``"people"``.

        Any of them works as ``category=`` in :meth:`images_with` and in
        :meth:`members`.
        """
        return sorted(set(self._category_members()) | set(CATEGORY_ALIASES))

    def categories_of(self, label: str) -> list[str]:
        """The categories a label belongs to, as listed in the dictionary.

        THINGS categories first, then LAION ones, in file order. Only
        the direct categories: ``"chihuahua (dog)"`` gives ``["dog"]``,
        not also ``"animal"``. Empty for labels without a category (e.g. the
        author labels). A category whose search leaves the label out
        (:data:`CATEGORY_EXCLUSIONS`) is not named. With the current
        dictionary file that never happens; with an earlier file
        ``"keyboard (computer)"`` gives ``[]``, not
        ``["musical instrument"]``.

        >>> stim.labels.categories_of("dog")
        ['animal', 'pet', 'domestic animal']

        Raises
        ------
        KeyError
            If ``label`` is not in the dictionary. The message names
            close matches.
        TypeError
            If ``label`` is not a string.
        FileNotFoundError
            If the label dictionary file is missing.
        """
        label = _plain(label)
        if not isinstance(label, str):
            raise TypeError(
                f"label must be one label (a string); got {label!r}."
            )
        dictionary = self._load_dictionary()
        rows = dictionary[dictionary["label"] == label]
        if rows.empty:
            close = _close_matches(label, dictionary["label"].tolist())
            hint = f" Close matches: {close}." if close else ""
            raise KeyError(f"No label {label!r} in the dictionary.{hint}")
        row = rows.iloc[0]
        found: list[str] = []
        for column in _CATEGORY_COLUMNS:
            cats = row[column]
            if isinstance(cats, str):
                found += [c.strip() for c in cats.split(";") if c.strip()]
        return [
            c for c in found
            if label not in CATEGORY_EXCLUSIONS.get(c, frozenset())
        ]

    def members(
        self, category: str, *, word_list: str | None = None,
    ) -> list[str]:
        """Labels a search with ``category=`` matches, sorted.

        The category word itself if it is a label, plus every label
        under it, all the way down the nesting, without the labels
        :data:`CATEGORY_EXCLUSIONS` leaves out of this category.
        ``"people"`` gives the labels of ``"human"`` and ``"group of
        people"``. Includes labels of the dictionary that no image
        carries.

        ``word_list`` keeps only labels of one word list, as in
        :meth:`get`. With ``"THINGS"`` or ``"MSCOCO"`` the labels are
        given by their THINGS or MS-COCO names, each name once.

        >>> stim.labels.members("dog")       # "dog" and the dog breeds
        >>> stim.labels.members("animal", word_list="THINGS")

        Raises
        ------
        KeyError
            If ``category`` is not a category. The message names close
            categories.
        FileNotFoundError
            If the label dictionary file is missing.
        """
        found = self._labels_under(category)
        names = self._word_list_names(word_list)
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
        """True if ``word`` is a category or an alias.

        False when the dictionary file is missing, so label search keeps
        working with the labels file alone.
        """
        if word in CATEGORY_ALIASES:
            return True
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
        if category in CATEGORY_ALIASES:
            roots = list(CATEGORY_ALIASES[category])
        elif category in members:
            roots = [category]
        else:
            raise KeyError(self._unknown_category_message(category))
        known = set(self._load_dictionary()["label"])
        found: set[str] = set()
        seen: set[str] = set()
        todo = roots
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
        known = sorted(set(self._category_members()) | set(CATEGORY_ALIASES))
        close = _close_matches(category, known)
        if close:
            message += f" Close categories: {close}."
        return message

    def _unknown_label_message(self, label: str, word_list=None) -> str:
        canonical = _check_word_list(word_list)
        if canonical is None:
            message = f"No image carries the label {label!r}."
            known = pd.unique(self.metadata["label"]).tolist()
            message += self._id_hint(label)
        else:
            names = self._word_list_names(canonical)
            message = f"No image carries a {canonical} label {label!r}."
            if names.get(label, label) != label:
                message += (
                    f" In {canonical} the label {label!r} is named "
                    f"{names[label]!r}."
                )
            elif label not in names and label in set(self.metadata["label"]):
                message += (
                    f" {label!r} is a label, but not in the {canonical} "
                    "word list."
                )
            known = sorted(set(names.values()))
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
            message += " Labels are lowercase and matched exactly."
        return message

    def _id_hint(self, label: str) -> str:
        """Hint for a THINGS or MS-COCO name searched without
        ``word_list`` (empty without the dictionary file)."""
        if not self._dict_path.exists():
            return ""
        hint = ""
        for word_list in _ID_COLUMNS:
            owners = sorted(
                lab for lab, name in self._word_list_names(word_list).items()
                if name == label
            )
            if owners:
                hint += (
                    f" {label!r} is the {word_list} name of the label(s) "
                    f"{owners}: search with word_list={word_list!r}, or "
                    "use the label as written."
                )
        return hint

    def _word_list_names(self, word_list) -> dict[str, str] | None:
        """``{label: name}`` for the labels of a word list, or None.

        The name is the THINGS or MS-COCO id for those two lists (every
        label with an id belongs to them) and the label itself for the
        others (labels whose ``source`` names the list).
        """
        canonical = _check_word_list(word_list)
        if canonical is None:
            return None
        if canonical not in self._word_lists:
            dictionary = self._load_dictionary()
            column = _ID_COLUMNS.get(canonical)
            if column is not None:
                rows = dictionary[dictionary[column].notna()]
                names = dict(zip(rows["label"], rows[column]))
            else:
                in_list = dictionary["source"].map(
                    lambda s: canonical in [x.strip() for x in s.split(";")]
                )
                names = {
                    label: label for label in dictionary.loc[in_list, "label"]
                }
            self._word_lists[canonical] = names
        return self._word_lists[canonical]

    def _search_labels(self, label, category, word_list=None,
                       caller="images_with") -> set[str]:
        """The labels a search for ``label`` or ``category`` matches.

        Called by :meth:`_find_images`; its warnings use stacklevel 4,
        the line that called ``images_with`` or ``trial_mask``.
        """
        if (label is None) == (category is None):
            raise TypeError(
                "Give label or category, not both, e.g. "
                f"{caller}('dog') or {caller}(category='dog')."
            )
        names = self._word_list_names(word_list)
        if category is not None:
            found = self._labels_under(category)
            if names is not None:
                found = {lab for lab in found if lab in names}
            return found
        if not isinstance(label, str):
            raise TypeError(
                f"label must be one label (a string); got {label!r}."
            )
        if names is None:
            matched = {label}
        else:
            # A THINGS or MS-COCO name can stand for several labels.
            matched = {lab for lab, name in names.items() if name == label}
        carried = self.metadata["label"].isin(matched).any()
        if not carried and not self._in_dictionary(matched):
            raise KeyError(self._unknown_label_message(label, word_list))
        if self._is_category(label):
            under = self._labels_under(label)
            if names is not None:
                under = {lab for lab in under if lab in names}
            n_under = len(under - matched)
            warnings.warn(
                f"{label!r} is also a category with {n_under} label(s) "
                f"under it. This search uses the label {label!r} only. "
                f"Use category={label!r} to include the labels under it.",
                UserWarning,
                stacklevel=4,  # the caller of images_with / trial_mask
            )
        twins = self._spelled_out(label) if names is None else []
        if twins:
            rows = self.metadata[self.metadata["label"] == label]
            author = (
                f" {label!r} is an author label of the abstract images."
                if not rows.empty and (rows["source"] == "author").all()
                else ""
            )
            warnings.warn(
                f"This search uses the label {label!r} as written.{author} "
                f"Other labels spell the word with a meaning in brackets: "
                f"{twins}. If you meant one of them, spell it in full, "
                f"e.g. {caller}({twins[0]!r}).",
                UserWarning,
                stacklevel=4,  # the caller of images_with / trial_mask
            )
        return matched

    def _in_dictionary(self, labels) -> bool:
        """True if one of ``labels`` is in the dictionary (file present)."""
        if not self._dict_path.exists():
            return False
        return bool(set(labels) & set(self._load_dictionary()["label"]))

    def _spelled_out(self, label) -> list[str]:
        """Labels on images that spell ``label`` with a meaning in
        brackets: ``"orange"`` → ``["orange (fruit)"]``. Sorted."""
        if self._twins is None:
            twins: dict[str, list[str]] = {}
            for name in pd.unique(self.metadata["label"]):
                if name.endswith(")") and " (" in name:
                    twins.setdefault(name.split(" (", 1)[0], []).append(name)
            self._twins = {k: sorted(v) for k, v in twins.items()}
        return self._twins.get(label, [])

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
