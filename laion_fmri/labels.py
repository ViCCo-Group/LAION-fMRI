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
_REQUIRED_COLUMNS = ("image_name", "label_idx", "label")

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
    categories become missing values. ``n_images`` is a whole number.
    """
    df = pd.read_csv(
        path,
        dtype=str,
        keep_default_na=False,
        na_values={c: [""] for c in _DICTIONARY_OPTIONAL},
    )
    missing = [
        c for c in ("label", *_CATEGORY_COLUMNS) if c not in df.columns
    ]
    if missing:
        raise ValueError(
            f"{path.name} lacks the column(s) {missing}; "
            f"found {list(df.columns)}."
        )
    if "n_images" in df.columns:
        df["n_images"] = df["n_images"].astype("int64")
    return df


class Labels:
    """Lazy reader for the per-stimulus labels CSV.

    Reads the CSV on first access and keeps a per-image lookup.

    Parameters
    ----------
    data_dir : str or Path, optional
        Override the configured data directory. Defaults to
        :func:`laion_fmri.config.get_data_dir`.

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
        )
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
        seen_by: str | None = None,
        max_rank: int | None = None,
        word_list: str | None = None,
    ) -> list[str]:
        """Images that carry a label, or any label of a category.

        Give exactly one of ``label`` and ``category``. Images where a
        matching label is label 1 come first, then those where it is
        label 2, and so on. Images with the same rank keep dataset
        order (the order of ``task-images_metadata.csv``). An image
        with several matching labels counts once, at its best rank.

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
            finds ``"apple"`` through ``"fruit"``. Needs the label
            dictionary file.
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
            Image names. Empty if the filters leave no image.

        Raises
        ------
        KeyError
            If no image carries ``label``, or ``category`` is not a
            category. The message names close matches.
        TypeError
            If neither or both of ``label`` and ``category`` are given,
            or the one given is not a string.
        ValueError
            If ``seen_by``, ``max_rank`` or ``word_list`` is not a valid
            value.
        FileNotFoundError
            If ``category`` or ``word_list`` is used and the label
            dictionary file is missing.

        Warns
        -----
        UserWarning
            If ``label`` is also a category: the search uses the label
            only, and the warning points to ``category=``.

        Examples
        --------
        >>> stim.labels.images_with("dog")
        >>> stim.labels.images_with("dog", seen_by="most", max_rank=3)
        >>> stim.labels.images_with(category="dog")      # dog + breeds
        >>> stim.labels.images_with(category="people", seen_by="most")
        >>> stim.labels.images_with(category="animal", word_list="THINGS")
        """
        wanted = self._search_labels(label, category, word_list)
        meta = self.metadata
        rows = meta[meta["label"].isin(wanted)]
        rows = _filter_rows(rows, seen_by=seen_by, max_rank=max_rank)
        order = rows["image_name"].map(self._image_pos)
        rows = rows.assign(_order=order).sort_values(
            ["label_idx", "_order"], kind="stable",
        )
        # Sorted by rank first, so the first row of an image is its best.
        return rows["image_name"].drop_duplicates().tolist()

    def find(self, text: str, *, word_list: str | None = None) -> list[str]:
        """Labels that contain ``text``, case ignored, sorted.

        A quick way to see how a label is spelled before searching with
        :meth:`images_with`. Only labels that some image carries are
        listed.

        Parameters
        ----------
        text : str
            Part of a label, e.g. ``"walker"`` or ``"(dog)"``.
        word_list : {"THINGS", "MSCOCO", "LAION", "human", "author"}, optional
            Look only at the labels of this word list, as in :meth:`get`.
            With ``"THINGS"`` or ``"MSCOCO"``, ``text`` is matched
            against their THINGS or MS-COCO names, and those names are
            returned, each once.

        Returns
        -------
        list of str
            Empty if no label contains ``text``.

        Raises
        ------
        TypeError
            If ``text`` is not a string.
        ValueError
            If ``text`` is empty or ``word_list`` is not a word list.
        FileNotFoundError
            If ``word_list`` is used and the label dictionary file is
            missing.

        Examples
        --------
        >>> stim.labels.find("walker")
        >>> stim.labels.find("(dog)")                   # the dog breeds
        >>> stim.labels.find("walker", word_list="THINGS")
        """
        if not isinstance(text, str):
            raise TypeError(f"text must be a string; got {text!r}.")
        if text == "":
            raise ValueError("text must not be empty.")
        names = self._word_list_names(word_list)
        carried = pd.unique(self.metadata["label"])
        if names is not None:
            carried = {names[label] for label in carried if label in names}
        needle = text.casefold()
        return sorted({
            label for label in carried if needle in label.casefold()
        })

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
        author labels).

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
        return found

    def members(
        self, category: str, *, word_list: str | None = None,
    ) -> list[str]:
        """Labels a search with ``category=`` matches, sorted.

        The category word itself if it is a label, plus every label
        under it, all the way down the nesting. ``"people"`` gives the
        labels of ``"human"`` and ``"group of people"``. Includes labels
        of the dictionary that no image carries.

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
        return found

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

    def _search_labels(self, label, category, word_list=None) -> set[str]:
        """The labels a search for ``label`` or ``category`` matches."""
        if (label is None) == (category is None):
            raise TypeError(
                "Give exactly one of label or category, e.g. "
                "images_with('dog') or images_with(category='dog')."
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
        if not self.metadata["label"].isin(matched).any():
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
                stacklevel=3,  # the caller of images_with
            )
        return matched

    # ── internals ─────────────────────────────────────────────

    def _positions(self, image_name: str):
        _ = self.metadata
        positions = (self._rows_by_image or {}).get(image_name)
        if positions is None:
            raise KeyError(
                f"No labels for image {image_name!r}: it is not in "
                f"{self._csv_path.name}."
            )
        return positions
