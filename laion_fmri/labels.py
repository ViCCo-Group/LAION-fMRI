"""Access the per-stimulus labels for the LAION-fMRI images.

Every stimulus image carries 5 to 15 labels: words or short phrases
naming what is in the image. Each label was rated in an online study in
which several raters saw the image and clicked it if the label fit. The
labels of an image are ranked: label ``1`` is the one raters saw most
surely.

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

You normally reach :class:`Labels` through the :class:`~laion_fmri.Stimuli`
hub:

>>> import laion_fmri
>>> stim = laion_fmri.load_stimuli()
>>> stim.labels.list("shared_12rep_LAION_cluster_1003_i0.jpg")
['nail art', 'hand', 'finger', 'nail polish', 'sweater']

For every row of one image, with the ratings:

>>> stim.labels.get("shared_12rep_LAION_cluster_1003_i0.jpg")

Images that carry a label, the surest first (label 1 before label 2,
and so on), keeping only labels that most raters saw:

>>> stim.labels.images_with("dog", seen_by="most")

For the trials of one participant, see ``sub.labels``
(:meth:`~laion_fmri.subject.Subject.labels`).
"""

from __future__ import annotations

import difflib
from pathlib import Path

import numpy as np
import pandas as pd

from laion_fmri._paths import labels_path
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

        Raises
        ------
        KeyError
            If the image has no labels (every stimulus image has some,
            so this usually means a misspelled name).
        ValueError, TypeError
            If ``seen_by`` or ``max_rank`` is not a valid value.
        """
        positions = self._positions(image_name)
        rows = self.metadata.iloc[positions]
        rows = _filter_rows(rows, seen_by=seen_by, max_rank=max_rank)
        return rows.sort_values("label_idx", kind="stable").reset_index(
            drop=True,
        )

    def list(
        self,
        image_name: str,
        *,
        seen_by: str | None = None,
        max_rank: int | None = None,
    ) -> list[str]:
        """Labels of ``image_name`` as a list of strings, rank 1 first.

        ``seen_by`` and ``max_rank`` filter as in :meth:`get`.

        >>> stim.labels.list(name, seen_by="most")   # surest labels only
        >>> stim.labels.list(name, max_rank=3)       # the first three

        Raises
        ------
        KeyError
            If the image has no labels.
        """
        return self.get(
            image_name, seen_by=seen_by, max_rank=max_rank,
        )["label"].tolist()

    # ── search ────────────────────────────────────────────────

    def images_with(
        self,
        label: str,
        *,
        seen_by: str | None = None,
        max_rank: int | None = None,
    ) -> list[str]:
        """Images that carry ``label``, the surest ones first.

        Images where ``label`` is label 1 come first, then those where it
        is label 2, and so on. Images with the same rank keep dataset
        order (the order of ``task-images_metadata.csv``).

        Parameters
        ----------
        label : str
            One label, matched exactly (labels are lowercase, e.g.
            ``"dog"`` or ``"bat (animal)"``).
        seen_by : {"most", "half", "few", "none"}, optional
            Count the image only if ``label`` is rated at least this
            surely on it; see :meth:`get`. Author labels always count.
        max_rank : int, optional
            Count the image only if ``label`` has ``label_idx <=
            max_rank`` on it, e.g. ``max_rank=1`` for images whose first
            label it is.

        Returns
        -------
        list of str
            Image names. Empty if the filters leave no image.

        Raises
        ------
        KeyError
            If no image carries ``label`` at all. The message names
            close matches.

        Examples
        --------
        >>> stim.labels.images_with("dog")
        >>> stim.labels.images_with("dog", seen_by="most", max_rank=3)
        """
        if not isinstance(label, str):
            raise TypeError(
                f"label must be one label (a string); got {label!r}."
            )
        meta = self.metadata
        rows = meta[meta["label"] == label]
        if rows.empty:
            known = pd.unique(meta["label"]).tolist()
            query = label.strip().lower()
            # "bat" -> "bat (animal)", "bat (baseball)" first, then
            # similar spellings.
            qualified = sorted(k for k in known if k.startswith(query + " ("))
            similar = difflib.get_close_matches(query, known, n=5)
            close = qualified + [s for s in similar if s not in qualified]
            hint = (
                f" Close matches: {close}." if close
                else " Labels are lowercase and matched exactly."
            )
            raise KeyError(f"No image carries the label {label!r}.{hint}")
        rows = _filter_rows(rows, seen_by=seen_by, max_rank=max_rank)
        order = rows["image_name"].map(self._image_pos)
        rows = rows.assign(_order=order).sort_values(
            ["label_idx", "_order"], kind="stable",
        )
        return rows["image_name"].drop_duplicates().tolist()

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
