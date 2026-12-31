"""Subject class for accessing per-subject data files.

Every accessor maps to exactly one file in the bucket layout: no
averaging, concatenation, or rebinning across sessions, with one
exception -- :attr:`Subject.metadata` aggregates the per-session trial
TSVs into one trial table for convenience.
"""

import weakref
from pathlib import Path

import numpy as np
import pandas as pd

from laion_fmri._constants import resolve_subject_id
from laion_fmri._errors import (
    DataNotDownloadedError,
    StimuliNotDownloadedError,
    SubjectNotFoundError,
)
from laion_fmri._paths import (
    anatomical_file_path,
    anatomical_subject_dir,
    betas_path,
    freesurfer_subject_dir,
    glmsingle_subject_dir,
    LOCALIZER_SESSIONS,
    localizer_fitted_mask_path,
    localizer_statmap_path,
    parse_roi_label,
    PRF_WINNER_LEVELS,
    VOLUME_RESOLUTIONS,
    prf_map_path,
    prf_winner_path,
    r2mean_path,
    raw_bold_path,
    raw_events_path,
    raw_func_dir,
    raw_sbref_path,
    raw_session_dir,
    raw_subject_dir,
    retinotopy_subject_dir,
    roi_freesurfer_label_path,
    roi_mask_path,
    ROI_CONTRASTS,
    roi_surface_path,
    rois_subject_dir,
    session_noise_ceiling_path,
    stimuli_h5_path,
    stimuli_metadata_path,
    subject_noise_ceiling_path,
    trialinfo_path,
)
from laion_fmri import _selection
from laion_fmri._sources import DATASET_SUBJECTS
from laion_fmri.config import get_data_dir
from laion_fmri.io import (
    load_freesurfer_label,
    load_gifti_mask,
    load_nifti_4d,
    load_nifti_data,
    load_nifti_mask,
    load_nifti_with_affine,
    load_tsv,
)


_VALID_FORMATS = {
    "all", "volume", "nii.gz", "gii", "func.gii", "label",
}
_VALID_HEMIS = {"all", "L", "R"}


def _run_token_from_filename(name):
    """Extract the ``run-XX`` token from a raw BIDS filename."""
    for part in name.split("_"):
        if part.startswith("run-"):
            return part
    raise ValueError(
        f"No BIDS run token found in filename {name!r}."
    )


def load_subject(subject):
    """Load a subject by BIDS ID.

    Parameters
    ----------
    subject : str
        BIDS subject ID (``"sub-01"``) or its value (``"01"``).

    Returns
    -------
    Subject

    Raises
    ------
    SubjectNotFoundError
        If the subject identifier is invalid or names no subject of
        the main or the precision-mapping dataset.
    DataNotDownloadedError
        If none of the subject's data has been downloaded: neither the
        betas (:func:`laion_fmri.download.download`), nor the
        precision-mapping maps
        (:func:`laion_fmri.download.download_mapping`), nor raw files
        (:func:`laion_fmri.download.download_raw`).
    """
    subject_id = resolve_subject_id(subject)
    known = sorted(set().union(*DATASET_SUBJECTS.values()))
    if subject_id not in known:
        raise SubjectNotFoundError(
            f"{subject_id} is not a LAION-fMRI subject "
            f"({', '.join(known)})."
        )
    data_dir = get_data_dir()

    trees = _subject_data_dirs(data_dir, subject_id)
    if not any(d.is_dir() for d in trees):
        if subject_id in DATASET_SUBJECTS["main"]:
            hint = f"download(subject='{subject_id}')"
            func = "download"
        else:
            hint = f"download_mapping(subject='{subject_id}')"
            func = "download_mapping"
        raise DataNotDownloadedError(
            f"No data for {subject_id} found under {data_dir} "
            f"(looked for {', '.join(str(d) for d in trees)}). "
            f"Run: from laion_fmri.download import {func}; {hint}"
        )

    return Subject(subject_id, data_dir)


def _subject_data_dirs(data_dir, subject_id):
    """Per-subject trees, any of which makes a subject loadable.

    The betas come with ``download``; the pRF maps, localizer maps and
    ROIs with ``download_mapping``; the raw files, such as the events,
    with ``download_raw``. The precision-mapping-only subjects
    (``sub-04``, ``sub-08``) have no betas.
    """
    return (
        glmsingle_subject_dir(data_dir, subject_id),
        retinotopy_subject_dir(data_dir, subject_id).parent,
        Path(data_dir) / "derivatives" / "localizers" / subject_id,
        rois_subject_dir(data_dir, subject_id),
        raw_subject_dir(data_dir, subject_id),
    )


def _maps_hint(subject_id, flag):
    """CLI command that fetches a subject's pRF or localizer maps.

    ``download`` refuses the precision-mapping-only subjects;
    ``download-mapping`` fetches both trees without a flag.
    """
    if subject_id in DATASET_SUBJECTS["main"]:
        return f"laion-fmri download --subject {subject_id} --{flag}"
    return f"laion-fmri download-mapping --subject {subject_id}"


def _tree_hint(subject_id, flag):
    """Python call that fetches a subject's anatomy or FreeSurfer tree."""
    func = (
        "download" if subject_id in DATASET_SUBJECTS["main"]
        else "download_mapping"
    )
    return (
        f"from laion_fmri.download import {func}; "
        f"{func}(subject='{subject_id}', {flag}=True)"
    )


def _check_mask_source_res(mask_source, res):
    """The R2mean-derived brain mask exists on the beta grid only."""
    if res not in VOLUME_RESOLUTIONS:
        raise ValueError(
            f"res must be one of {VOLUME_RESOLUTIONS}; got {res!r}.")
    if mask_source == "rsquare" and res != "1pt8":
        raise ValueError(
            "mask_source='rsquare' is defined on the beta grid only; "
            "use res='1pt8' or mask_source='anatomical'.")


class Subject:
    """Access loaded data files for a single subject.

    Parameters
    ----------
    subject_id : str
        BIDS subject ID.
    data_dir : str
        Path to the local data directory.
    """

    def __init__(self, subject_id, data_dir):
        self._subject_id = subject_id
        self._data_dir = data_dir
        # Lazily-built handles / caches.
        self._stim_handle = None
        self._stim_metadata_cache = None
        self._trial_table_cache = None
        # Proxy namespaces (instantiated eagerly; their work is lazy).
        self._images_ns = _SubjectImages(self)
        self._embeddings_ns = _SubjectEmbeddings(self)
        self._segmentations_ns = _SubjectSegmentations(self)
        self._captions_ns = _SubjectCaptions(self)
        self._labels_ns = _SubjectLabels(self)

    @property
    def subject_id(self):
        """Return the BIDS subject ID (e.g. ``"sub-03"``)."""
        return self._subject_id

    # ── Discovery ───────────────────────────────────────────────

    def get_sessions(self):
        """Return sorted list of available session IDs.

        These are the sessions with downloaded single-trial betas.

        Raises
        ------
        DataNotDownloadedError
            If no betas are downloaded for this subject.
        """
        glm_dir = glmsingle_subject_dir(
            self._data_dir, self._subject_id,
        )
        if not glm_dir.is_dir():
            if self._subject_id in DATASET_SUBJECTS["main"]:
                hint = (
                    "Run: from laion_fmri.download import download; "
                    f"download(subject='{self._subject_id}')"
                )
            else:
                hint = (
                    f"{self._subject_id} took part in precision mapping "
                    "only and has no image-viewing sessions."
                )
            raise DataNotDownloadedError(
                f"No single-trial betas for {self._subject_id} found at "
                f"{glm_dir}. {hint}"
            )
        sessions = []
        for d in sorted(glm_dir.iterdir()):
            if d.is_dir() and d.name.startswith("ses-"):
                sessions.append(d.name)
        return sessions

    def get_available_rois(self, category=None):
        """Return sorted list of ROI names available on disk.

        Parameters
        ----------
        category : str or None
            Restrict to ROIs in this category subdirectory.

        Returns
        -------
        list[str]
            Sorted ROI names (BIDS-clean form).
        """
        by_cat = self._rois_by_category()
        if category is not None:
            return sorted(by_cat.get(category, []))
        all_rois = set()
        for rois in by_cat.values():
            all_rois.update(rois)
        return sorted(all_rois)

    def get_available_categories(self):
        """Return sorted list of ROI category directory names."""
        return sorted(self._rois_by_category().keys())

    def _rois_by_category(self):
        """Walk local rois tree -> dict[category, list[roi]]."""
        root = rois_subject_dir(self._data_dir, self._subject_id)
        if not root.is_dir():
            return {}
        out = {}
        for cat_dir in sorted(root.iterdir()):
            if not cat_dir.is_dir():
                continue
            rois = sorted({
                roi for f in cat_dir.iterdir() for res in VOLUME_RESOLUTIONS
                if (roi := parse_roi_label(
                    f.name, self._subject_id, res=res,
                )) is not None
            })
            if rois:
                out[cat_dir.name] = rois
        return out

    def _resolve_rois_query(self, query):
        """Expand specific / category / "all" / list into flat ROI names.

        See ``get_roi_mask`` for the user-visible grammar.
        """
        if isinstance(query, str):
            query = [query]

        by_cat = self._rois_by_category()
        all_rois = sorted({r for rs in by_cat.values() for r in rs})
        all_categories = sorted(by_cat.keys())

        resolved = []
        for item in query:
            if item == "all":
                resolved.extend(all_rois)
            elif item in by_cat:
                resolved.extend(by_cat[item])
            elif item in all_rois:
                resolved.append(item)
            else:
                raise ValueError(
                    f"Unknown ROI/category: {item!r}. "
                    f"Available ROIs: {all_rois}. "
                    f"Available categories: {all_categories}."
                )

        seen = set()
        deduped = []
        for r in resolved:
            if r not in seen:
                seen.add(r)
                deduped.append(r)
        return deduped

    def get_n_stimuli(self, stimuli=None):
        """Return number of stimuli described in the metadata CSV.

        Parameters
        ----------
        stimuli : "shared", "unique", or None
        """
        meta = self._stim_metadata()
        if stimuli is None:
            return len(meta)
        if stimuli == "shared":
            return int((meta["unique_or_shared"] == "shared").sum())
        if stimuli == "unique":
            return int((meta["unique_or_shared"] == "unique").sum())
        raise ValueError(
            f"stimuli must be 'shared', 'unique', or None; got {stimuli!r}"
        )

    def get_n_voxels(self, source="anatomical", res="1pt8"):
        """Number of voxels in the subject's brain mask.

        ``source`` and ``res`` mirror :meth:`get_brain_mask`; see
        its docstring for the available values.
        """
        return int(
            self.get_brain_mask(source=source, res=res).sum()
        )

    # ── Brain mask ──────────────────────────────────────────────

    def get_brain_mask(self, source="anatomical", res="1pt8"):
        """Load the subject's brain mask as a flat boolean array.

        Parameters
        ----------
        source : ``"anatomical"`` (default) | ``"rsquare"``
            ``"anatomical"`` uses the brain mask in
            ``derivatives/anatomical/.../desc-brain_mask.nii.gz``
            -- a wider, anatomically-derived mask. Pull it with
            ``download(include_anatomical=True)``.
            ``"rsquare"`` derives the mask from the subject-level
            mean-R^2 map (voxels with any non-zero GLMsingle fit;
            the bucket ships R2mean as
            ``..._stat-rsquare_desc-R2mean_statmap.nii.gz``).
        res : ``"1pt8"`` (default) | ``"1pt5"`` | ``None``
            Anatomical-mask resolution. ``"1pt8"`` matches the
            functional grid, so the returned mask aligns with the
            voxel axis of ``get_betas`` / ``get_noise_ceiling`` and
            with the rsquare-derived mask. ``"1pt5"`` is the grid of
            the volumetric pRF and localizer fits. ``None`` loads the
            full-resolution anatomical mask; the returned 1-D
            array is larger and will not align with the loader
            cascade. Ignored for ``source="rsquare"`` (the
            rsquare-derived mask is published at one resolution
            only).

        Returns
        -------
        np.ndarray
            1-D boolean array over the full image grid.
        """
        return load_nifti_mask(self._brain_mask_path(source, res))

    def _brain_mask_path(self, source, res="1pt8"):
        """Resolve the on-disk file backing ``get_brain_mask(source)``.

        Shared by :meth:`get_brain_mask`, :meth:`get_n_voxels`,
        :meth:`get_betas`, :meth:`get_noise_ceiling`,
        :meth:`to_nifti`, and :meth:`get_voxel_coordinates`. The
        loader cascade (everything but ``get_brain_mask`` and
        ``get_n_voxels``) calls this with the default ``res`` so
        the returned mask aligns with the functional grid.
        """
        if source == "rsquare":
            return r2mean_path(self._data_dir, self._subject_id)
        if source == "anatomical":
            return anatomical_file_path(
                self._data_dir, self._subject_id,
                suffix="mask", res=res, desc="brain",
            )
        raise ValueError(
            f"source must be 'rsquare' or 'anatomical'; "
            f"got {source!r}."
        )

    # ── Betas (single-trial NIfTI per session) ─────────────────

    def get_betas(
        self,
        session,
        roi=None,
        mask=None,
        nc_threshold=None,
        stimuli=None,
        streaming=False,
        mask_source="anatomical",
    ):
        """Load single-trial betas for one or more sessions.

        Parameters
        ----------
        session : str, list of str
            BIDS session ID. A list returns a dict keyed by
            session ID, since trial counts may differ per session.
            Single-trial betas live per session in the bucket, so
            the caller must pick which sessions to load.
        roi : str, list[str], or None
            Named ROI(s) for voxel selection (union if list).
        mask : np.ndarray[bool] or None
            Custom boolean mask over brain-mask voxels.
        nc_threshold : float or None
            Minimum per-session noise ceiling to keep a voxel.
        stimuli : "shared", "unique", or None
            Trial-level filter using the stimulus-metadata
            ``shared`` flag.
        mask_source : ``"anatomical"`` (default) | ``"rsquare"``
            Which brain mask to filter the voxel axis on; see
            :meth:`get_brain_mask` for the difference.
        streaming : bool
            If False (default), the full 4-D NIfTI is
            materialized in RAM and then masked. Decompresses
            any ``.nii.gz`` once; peak memory is the full file
            (~12 GB for a real session) plus the masked output.
            Best when you have plenty of RAM. If True, the file
            is streamed volume-by-volume and the combined
            brain + ROI + NC mask is applied inline: peak
            memory is one volume (~10-50 MB) plus the masked
            output. Use this on memory-constrained machines
            like Colab. Works on both ``.nii`` (nibabel-managed
            per-volume reads) and ``.nii.gz`` (a custom gzip
            pipeline that never re-decompresses).

        Returns
        -------
        np.ndarray or dict[str, np.ndarray]
            ``(n_trials, n_selected_voxels)`` for a single
            session; a ``{session: array}`` dict for a list.
            Values are GLMsingle single-trial β estimates in
            percent-signal-change units. Voxels that GLMsingle
            did not model (failed fit) arrive as ``NaN`` -- that's
            the signal for "no estimate available", distinct
            from "estimate is 0". Handle them at the caller's
            analysis layer.
        """
        if isinstance(session, (list, tuple)):
            return {
                s: self.get_betas(
                    session=s, roi=roi, mask=mask,
                    nc_threshold=nc_threshold, stimuli=stimuli,
                    streaming=streaming, mask_source=mask_source,
                )
                for s in session
            }
        if not session:
            raise ValueError(
                "session is required: only single-trial betas are "
                "available, and they live per session in the bucket."
            )
        if roi is not None and mask is not None:
            raise ValueError(
                "roi and mask are mutually exclusive."
            )

        path = betas_path(
            self._data_dir, self._subject_id, session,
        )
        mask_path = self._brain_mask_path(mask_source)

        # Build a single full-volume voxel mask before reading the
        # betas: the streaming path then applies brain + ROI + NC
        # inline, avoiding a brain-only intermediate (~1 GB on a
        # real session).
        brain_mask = load_nifti_mask(mask_path)
        voxel_filter = self._build_voxel_mask(
            roi, mask, nc_threshold, session, mask_source,
        )
        if voxel_filter is None:
            combined_mask = brain_mask
        else:
            combined_mask = brain_mask.copy()
            combined_mask[brain_mask] = voxel_filter

        betas = load_nifti_4d(
            path, combined_mask, streaming=streaming,
        )

        if stimuli is not None:
            trial_mask = self._stimulus_trial_filter(stimuli, session)
            betas = betas[trial_mask]

        return betas

    def _build_voxel_mask(
        self, roi, mask, nc_threshold, session, mask_source,
    ):
        """Combine ROI/custom-mask/NC-threshold into one boolean mask."""
        combined = None

        if roi is not None:
            combined = self.get_roi_mask(roi, mask_source=mask_source)

        if mask is not None:
            combined = mask

        if nc_threshold is not None:
            nc = self.get_noise_ceiling(
                session=session, mask_source=mask_source,
            )
            nc_mask = nc >= nc_threshold
            combined = (
                nc_mask if combined is None else combined & nc_mask
            )

        return combined

    def _stimulus_trial_filter(self, stimuli, session):
        """Boolean trial mask for ``shared`` / ``unique`` subsets.

        Two events.tsv schemas are supported:

        * Real bucket: a ``label`` column whose values start with
          ``shared_`` or ``unique_``. The prefix is parsed
          directly -- no stimulus-metadata table required.
        * Synthetic / future schema: a ``stimulus_id`` column,
          joined against the stimulus metadata CSV's
          ``unique_or_shared`` column via ``image_name``.
        """
        if stimuli not in ("shared", "unique"):
            raise ValueError(
                f"stimuli must be 'shared' or 'unique', "
                f"got {stimuli!r}"
            )
        trials = self.get_trial_info(session=session)
        if "label" in trials.columns:
            flags = (
                trials["label"].str.startswith("shared_").to_numpy()
            )
        elif "stimulus_id" in trials.columns:
            meta = self._stim_metadata()
            is_shared = dict(zip(
                meta["image_name"],
                meta["unique_or_shared"] == "shared",
            ))
            flags = np.array([
                bool(is_shared[sid]) for sid in trials["stimulus_id"]
            ])
        else:
            raise ValueError(
                "Events TSV has neither 'label' nor "
                "'stimulus_id' -- cannot derive shared/unique."
            )
        return flags if stimuli == "shared" else ~flags

    # ── ROI masks ───────────────────────────────────────────────

    def get_roi_mask(self, query, mask_source="anatomical", z_threshold=None,
                     res="1pt8"):
        """Load one or more ROI masks, restricted to brain-mask voxels.

        ``query`` accepts the multi-level grammar:

        * a specific ROI name (``"FFA1"``);
        * a category name (``"face"``) -- expands to every ROI
          in that category;
        * ``"all"`` -- expands to every ROI on disk;
        * a list mixing any of the above.

        Multi-element resolutions are unioned voxel-wise. Always
        returns one 1-D bool array within the brain mask.

        ``mask_source`` selects which brain mask the result is
        indexed within; see :meth:`get_brain_mask`.

        ``z_threshold`` keeps only the voxels of each ROI whose
        volumetric z exceeds it on the localizer contrast the ROI was
        delineated on (:data:`laion_fmri.derivatives.ROI_CONTRASTS`,
        by category). Only localizer-defined ROIs have one; needs
        ``download(include_localizers=True)``.

        ``res`` selects the volumetric grid: ``"1pt8"`` (default, the
        beta grid) or ``"1pt5"`` (the grid of the pRF and localizer
        fits); see :meth:`get_prf`.
        """
        _check_mask_source_res(mask_source, res)
        rois = self._resolve_rois_query(query)
        union = np.zeros(
            self.get_n_voxels(source=mask_source, res=res), dtype=bool,
        )
        if z_threshold is not None:
            category = {r: c for c, rs in self._rois_by_category().items()
                        for r in rs}
            undefined = sorted({f"{r} ({category[r]})" for r in rois
                                if category[r] not in ROI_CONTRASTS})
            if undefined:
                raise ValueError(
                    "z_threshold needs localizer-defined ROIs; no "
                    f"defining contrast for {', '.join(undefined)}. "
                    f"Categories with one: {sorted(ROI_CONTRASTS)}.")
            above = {}
        for roi in rois:
            keep = self._load_roi_volume_mask(
                roi, mask_source=mask_source, res=res,
            )
            if z_threshold is not None:
                cat = category[roi]
                if cat not in above:
                    z = self.get_localizer(
                        *ROI_CONTRASTS[cat], mask_source=mask_source,
                        res=res)
                    above[cat] = z > z_threshold
                keep &= above[cat]
            union |= keep
        return union

    def get_roi_masks(self, queries, mask_source="anatomical", res="1pt8"):
        """Load several ROI masks at once.

        ``queries`` is a list (or single string). Each element is
        passed verbatim to ``get_roi_mask``; the returned dict is
        keyed by the user's strings, so categories and "all" appear
        as their original keys with a union mask as value.

        ``mask_source`` and ``res`` are forwarded to :meth:`get_roi_mask`.
        """
        if isinstance(queries, str):
            queries = [queries]
        return {
            q: self.get_roi_mask(q, mask_source=mask_source, res=res)
            for q in queries
        }

    def get_roi_data(
        self, query, format=None, hemi=None,
        mask_source="anatomical",
    ):
        """Load multi-format ROI data: volume, surface, FreeSurfer label.

        Parameters
        ----------
        query : str or list[str]
            Multi-level ROI query (see ``get_roi_mask``).
        format : str or None
            One of ``"all"``, ``"volume"`` / ``"nii.gz"`` (synonyms),
            ``"gii"`` (per-hemi func.gii + label), ``"func.gii"``
            (per-hemi surface mask only), ``"label"`` (per-hemi
            FreeSurfer label only). ``None`` means ``"all"``.
        hemi : str or None
            One of ``"L"``, ``"R"``, or ``"all"`` (default).
            Ignored when ``format`` resolves to volume only.

        Returns
        -------
        dict
            Top-level dict keyed by ROI name. Each value is a
            nested dict shaped::

                {
                    "volume": <1-D bool ndarray>,
                    "gii": {
                        "hemi-L": {"func.gii": ..., "label": ...},
                        "hemi-R": {...},
                    },
                }

            Format/hemi filters prune this tree.
        """
        format = format or "all"
        hemi = hemi or "all"
        if format not in _VALID_FORMATS:
            raise ValueError(
                f"format must be one of {sorted(_VALID_FORMATS)}, "
                f"got {format!r}"
            )
        if hemi not in _VALID_HEMIS:
            raise ValueError(
                f"hemi must be one of {sorted(_VALID_HEMIS)}, "
                f"got {hemi!r}"
            )

        rois = self._resolve_rois_query(query)
        return {
            roi: self._build_roi_data(
                roi, format, hemi, mask_source,
            )
            for roi in rois
        }

    def _load_roi_volume_mask(self, roi, mask_source="anatomical", res="1pt8"):
        """Load a single volumetric ROI mask within the brain mask."""
        roi_vol = load_nifti_mask(
            roi_mask_path(self._data_dir, self._subject_id, roi, res=res),
        )
        brain = self.get_brain_mask(source=mask_source, res=res)
        return roi_vol[brain]

    def _build_roi_data(self, roi, format, hemi, mask_source):
        """Assemble the nested per-ROI dict, pruned by format/hemi."""
        out = {}
        want_volume = format in ("all", "volume", "nii.gz")
        want_gii = format in ("all", "gii", "func.gii", "label")

        if want_volume:
            out["volume"] = self._load_roi_volume_mask(
                roi, mask_source=mask_source,
            )

        if want_gii:
            hemis = ("L", "R") if hemi == "all" else (hemi,)
            gii = {}
            for h in hemis:
                hemi_data = {}
                if format in ("all", "gii", "func.gii"):
                    hemi_data["func.gii"] = load_gifti_mask(
                        roi_surface_path(
                            self._data_dir, self._subject_id, roi, h,
                        ),
                    )
                if format in ("all", "gii", "label"):
                    hemi_data["label"] = load_freesurfer_label(
                        roi_freesurfer_label_path(
                            self._data_dir, self._subject_id, roi, h,
                        ),
                    )
                gii[f"hemi-{h}"] = hemi_data
            out["gii"] = gii

        return out

    # ── Noise ceiling ───────────────────────────────────────────

    def get_noise_ceiling(
        self, session=None, desc=None, roi=None, mask=None,
        mask_source="anatomical",
    ):
        """Load a noise-ceiling map.

        Exactly one of ``session`` or ``desc`` must be set:

        * ``session="ses-01"`` -> per-session NC NIfTI.
        * ``desc="noiseceiling33ses"`` -> the subject-level
          aggregate NC NIfTI with the given ``desc-...`` token.

        Either argument also accepts a list, in which case the
        return value is a dict keyed by session ID / desc token.

        Parameters
        ----------
        session : str, list of str, or None
        desc : str, list of str, or None
        roi : str or None
        mask : np.ndarray[bool] or None
        mask_source : ``"anatomical"`` (default) | ``"rsquare"``
            Brain-mask choice; see :meth:`get_brain_mask`.

        Returns
        -------
        np.ndarray or dict[str, np.ndarray]
            Noise ceiling in percent variance explained
            (0-100, GLMsingle convention). Threshold near
            10-20 % keeps reliably driven voxels.
        """
        if roi is not None and mask is not None:
            raise ValueError("roi and mask are mutually exclusive.")
        if isinstance(session, (list, tuple)):
            return {
                s: self.get_noise_ceiling(
                    session=s, roi=roi, mask=mask,
                    mask_source=mask_source,
                )
                for s in session
            }
        if isinstance(desc, (list, tuple)):
            return {
                d: self.get_noise_ceiling(
                    desc=d, roi=roi, mask=mask,
                    mask_source=mask_source,
                )
                for d in desc
            }

        if (session is None) == (desc is None):
            raise ValueError(
                "Exactly one of `session` or `desc` must be set."
            )

        if session is not None:
            nc_file = session_noise_ceiling_path(
                self._data_dir, self._subject_id, session,
            )
        else:
            nc_file = subject_noise_ceiling_path(
                self._data_dir, self._subject_id, desc,
            )

        if not nc_file.exists():
            if session is not None:
                command = (
                    f"laion-fmri download --subject {self._subject_id} "
                    f"--ses {session} --desc Noiseceiling "
                    "--suffix statmap --extension nii.gz"
                )
            else:
                command = (
                    f"laion-fmri download --subject {self._subject_id} "
                    f"--desc {desc} --suffix statmap --extension nii.gz"
                )
            raise DataNotDownloadedError(
                f"Noise-ceiling file not found at {nc_file}. "
                f"Run: {command}"
            )

        mask_file = self._brain_mask_path(mask_source)
        nc = load_nifti_data(nc_file, mask_file)

        if roi is not None:
            nc = nc[self.get_roi_mask(roi, mask_source=mask_source)]
        elif mask is not None:
            nc = nc[mask]

        return nc

    # ── pRF maps ────────────────────────────────────────────────

    def get_prf(
        self, param, paradigm="best", stage="dnhrf", desc=None,
        space="T1w", hemi=None, roi=None, mask=None,
        mask_source="anatomical", res="1pt8",
    ):
        """Load one pRF parameter map.

        In ``space="T1w"`` the map is read on the beta grid
        (``res-1pt8``) and indexed like :meth:`get_betas`: one value
        per brain-mask voxel, or per voxel of ``roi`` / ``mask``, in the
        same order as the betas' voxel axis. In ``space="fsnative"``
        (``hemi`` required) it is one value per vertex, or per vertex of
        ``roi`` on that hemisphere.

        Parameters
        ----------
        param : str
            One of :data:`laion_fmri.derivatives.PRF_PARAMS`, e.g.
            ``"angle"``, ``"ecc"``, ``"x"``, ``"y"``, ``"sd"``, ``"r2"``,
            ``"r2cv"``; or ``"winner"``: which paradigm each
            ``paradigm="best"`` value comes from (``paradigm="best"``,
            ``stage="dnhrf"``, ``desc`` None or ``"filtered"`` only).
        paradigm : ``"best"`` (default) | ``"standard"`` | ``"foveal"`` |
            ``"corners"``
            ``"best"`` exists for ``stage="dnhrf"`` and
            :data:`laion_fmri.derivatives.PRF_BEST_PARAMS`, with ``desc``
            None or ``"filtered"`` (plus ``"half"`` for ``r2cv``); other
            combinations raise ``ValueError``.
        stage : ``"dnhrf"`` (default) | ``"dn"`` | ``"gauss"`` | ``"ols"``
        desc : None | ``"filtered"`` | ``"odd"`` | ``"even"`` | ``"half"``
        space : ``"T1w"`` (default) | ``"fsnative"``
        hemi : ``"L"`` | ``"R"``; required for ``fsnative``.
        roi : str, list[str], or None
            Named ROI(s) (see :meth:`get_roi_mask`).
        mask : np.ndarray[bool] or None
            Custom mask over brain-mask voxels (``T1w``) or vertices
            (``fsnative``). Mutually exclusive with ``roi``.
        mask_source : ``"anatomical"`` (default) | ``"rsquare"``
            Brain-mask choice for ``T1w``; see :meth:`get_brain_mask`.
        res : ``"1pt8"`` (default) | ``"1pt5"``
            ``T1w`` grid. ``"1pt8"`` is the beta grid (a nearest-neighbour
            resampling of the fit); ``"1pt5"`` is the grid the volumetric
            fits were computed on, indexed by the ``res-1pt5`` anatomical
            brain mask, so its values do not align with the betas.
            ``mask_source="rsquare"`` exists on the beta grid only.

        Returns
        -------
        np.ndarray
            float32, ``NaN`` where the fit has no value. For
            ``"winner"``: paradigm names (``"standard"``, ``"foveal"``,
            ``"corners"``, or ``"none"`` where no paradigm has a fit).
        """
        if roi is not None and mask is not None:
            raise ValueError("roi and mask are mutually exclusive.")
        _check_mask_source_res(mask_source, res)
        winner = param == "winner"
        if winner and (paradigm != "best" or stage != "dnhrf"
                       or desc not in (None, "filtered")):
            raise ValueError(
                "param='winner' exists for paradigm='best', stage='dnhrf' "
                "and desc None or 'filtered' only.")
        try:
            if winner:
                path = prf_winner_path(
                    self._data_dir, self._subject_id, stage=stage,
                    space=space, hemi=hemi, res=res, desc=desc,
                )
            else:
                path = prf_map_path(
                    self._data_dir, self._subject_id, param,
                    paradigm=paradigm, stage=stage, space=space, hemi=hemi,
                    res=res, desc=desc,
                )
        except FileNotFoundError as err:
            raise DataNotDownloadedError(
                f"{err}. Run: "
                f"{_maps_hint(self._subject_id, 'include-retinotopy')}"
            ) from None

        values = self._index_map(path, space, hemi, roi, mask, mask_source,
                                 res)
        if winner:
            names = np.array(
                [PRF_WINNER_LEVELS[k] for k in sorted(PRF_WINNER_LEVELS)])
            return names[values.astype(int)]
        return values.astype(np.float32)

    def _index_map(self, path, space, hemi, roi, mask, mask_source,
                   res="1pt8"):
        """One map's values per brain-mask voxel (``T1w``, on grid
        ``res``) or per vertex (``fsnative``), then per voxel/vertex of
        ``roi`` or ``mask``."""
        import nibabel as nib

        img = nib.load(str(path))
        if space == "T1w":
            values = np.asarray(img.dataobj).ravel()[
                self.get_brain_mask(source=mask_source, res=res)]
            if roi is not None:
                keep = self.get_roi_mask(roi, mask_source=mask_source,
                                         res=res)
        else:
            values = np.asarray(img.darrays[0].data)
            if roi is not None:
                keep = np.zeros(values.shape, dtype=bool)
                for name in self._resolve_rois_query(roi):
                    keep |= load_gifti_mask(roi_surface_path(
                        self._data_dir, self._subject_id, name, hemi))
        if roi is not None:
            return values[keep]
        if mask is not None:
            return values[mask]
        return values

    # ── Localizer maps ──────────────────────────────────────────

    def get_localizer(
        self, task, contrast, session=None, space="T1w", hemi=None,
        roi=None, mask=None, mask_source="anatomical", res="1pt8",
    ):
        """Load one localizer contrast z-map.

        Indexed like :meth:`get_prf`: in ``space="T1w"`` one value per
        brain-mask voxel on the beta grid (``res-1pt8``), in the order
        of the betas' voxel axis; in ``space="fsnative"`` (``hemi``
        required) one value per vertex. The ``T1w`` map comes from a
        separate volumetric GLM, not a projection of the surface fit
        the ROIs were drawn on.

        Parameters
        ----------
        task : one of :data:`laion_fmri.derivatives.LOCALIZER_TASKS`
        contrast : str
            camelCase contrast name as released, e.g.
            ``"faceVsOthers"``.
            :data:`laion_fmri.derivatives.ROI_CONTRASTS` lists the one
            each ROI category was delineated on.
        session : str or None
            Defaults to the session the task was acquired in
            (:data:`laion_fmri.derivatives.LOCALIZER_SESSIONS`).
        space : ``"T1w"`` (default) | ``"fsnative"``
        hemi : ``"L"`` | ``"R"``; required for ``fsnative``.
        roi : str, list[str], or None
            Named ROI(s) (see :meth:`get_roi_mask`).
        mask : np.ndarray[bool] or None
            Custom mask over brain-mask voxels (``T1w``) or vertices
            (``fsnative``). Mutually exclusive with ``roi``.
        mask_source : ``"anatomical"`` (default) | ``"rsquare"``
            Brain-mask choice for ``T1w``; see :meth:`get_brain_mask`.
        res : ``"1pt8"`` (default) | ``"1pt5"``
            ``T1w`` grid; see :meth:`get_prf`. All three localizers
            were fitted on ``"1pt5"`` (oLoc after resampling from its
            1.778 mm acquisition); ``"1pt8"`` is a resampling of the
            fit.

        Returns
        -------
        np.ndarray
            float32 z values.
        """
        if roi is not None and mask is not None:
            raise ValueError("roi and mask are mutually exclusive.")
        _check_mask_source_res(mask_source, res)
        if session is None:
            session = LOCALIZER_SESSIONS.get(task)
        try:
            path = localizer_statmap_path(
                self._data_dir, self._subject_id, task, contrast, session,
                space=space, hemi=hemi, res=res,
            )
        except FileNotFoundError as err:
            raise DataNotDownloadedError(
                f"{err}. Run: "
                f"{_maps_hint(self._subject_id, 'include-localizers')}"
            ) from None
        values = self._index_map(path, space, hemi, roi, mask, mask_source,
                                 res)
        return values.astype(np.float32)

    def get_localizer_fitted_mask(
        self, task, session=None, res="1pt8", mask_source="anatomical",
    ):
        """Which brain-mask voxels the localizer GLM was fitted on.

        One mask per localizer session and grid, indexed like
        :meth:`get_localizer`: values of that session's maps outside it
        are not estimates (0, NaN or interpolated from the edge of the
        fitted volume).

        Parameters
        ----------
        task : one of :data:`laion_fmri.derivatives.LOCALIZER_TASKS`
            Selects the session; tasks sharing a session share a mask.
        session : str or None
            Defaults to the session the task was acquired in.
        res : ``"1pt8"`` (default) | ``"1pt5"``
        mask_source : ``"anatomical"`` (default) | ``"rsquare"``

        Returns
        -------
        np.ndarray
            1-D boolean array over the brain mask.
        """
        _check_mask_source_res(mask_source, res)
        if session is None:
            session = LOCALIZER_SESSIONS.get(task)
        try:
            path = localizer_fitted_mask_path(
                self._data_dir, self._subject_id, session, res=res)
        except FileNotFoundError as err:
            raise DataNotDownloadedError(
                f"{err}. Run: "
                f"{_maps_hint(self._subject_id, 'include-localizers')}"
            ) from None
        return load_nifti_mask(path)[
            self.get_brain_mask(source=mask_source, res=res)]

    # ── Trial info (events.tsv per session) ────────────────────

    def get_trial_info(self, session):
        """Load the events TSV for one or more sessions.

        Parameters
        ----------
        session : str or list of str
            Required -- events live per session in the bucket. A
            list returns a dict keyed by session ID.

        Returns
        -------
        pd.DataFrame or dict[str, pd.DataFrame]
        """
        if isinstance(session, (list, tuple)):
            return {
                s: self.get_trial_info(session=s) for s in session
            }
        if not session:
            raise ValueError(
                "session is required: events are stored per session."
            )
        path = trialinfo_path(
            self._data_dir, self._subject_id, session,
        )
        if not path.exists():
            raise DataNotDownloadedError(
                f"Trial-info TSV for {self._subject_id} {session} "
                f"not found at {path}. "
                "Run: "
                f"laion-fmri download --subject {self._subject_id} "
                f"--ses {session} --suffix trials --extension tsv"
            )
        return load_tsv(path)

    # ── Stimulus-side data: images, embeddings, segmentations, captions ──

    def has_stimuli(self):
        """Return True if the stimuli (HDF5 + CSV) are on disk.

        Useful as a guard before touching stimulus-side data
        (:attr:`metadata`, :attr:`images`, :attr:`embeddings`,
        :attr:`segmentations`, :attr:`captions`,
        :meth:`to_torch_dataset`) when the archive hasn't been
        downloaded yet.
        """
        return (
            stimuli_metadata_path(self._data_dir).exists()
            and stimuli_h5_path(self._data_dir).exists()
        )

    def has_freesurfer(self):
        """Return True if the per-subject FreeSurfer recon is on disk.

        The recon ships under
        ``derivatives/freesurfer/{subject}/``; pull it with
        ``download(..., include_freesurfer=True)``. Required by
        :meth:`to_template` to project T1w-volume data onto
        fsaverage / fsLR / MNI templates.
        """
        return freesurfer_subject_dir(
            self._data_dir, self._subject_id,
        ).is_dir()

    def get_freesurfer_dir(self):
        """Return the path to this subject's FreeSurfer recon.

        Raises
        ------
        DataNotDownloadedError
            If the recon directory does not exist on disk.
        """
        fs_dir = freesurfer_subject_dir(
            self._data_dir, self._subject_id,
        )
        if not fs_dir.is_dir():
            raise DataNotDownloadedError(
                f"FreeSurfer recon for {self._subject_id} not "
                f"found at {fs_dir}. Run: "
                f"{_tree_hint(self._subject_id, 'include_freesurfer')}"
            )
        return fs_dir

    def has_anatomical(self):
        """Return True if this subject's anatomical derivatives are on disk.

        Anatomical files live under
        ``derivatives/anatomical/{subject}/ses-PrismaAnat/anat/``
        (``ses-ConnectomAnat`` for sub-04).
        """
        return anatomical_subject_dir(
            self._data_dir, self._subject_id,
        ).is_dir()

    def get_anatomical_dir(self):
        """Return the path to this subject's anatomical derivatives.

        Raises
        ------
        DataNotDownloadedError
            If the anatomical directory does not exist on disk.
        """
        anat_dir = anatomical_subject_dir(
            self._data_dir, self._subject_id,
        )
        if not anat_dir.is_dir():
            raise DataNotDownloadedError(
                f"Anatomical derivatives for {self._subject_id} "
                f"not found at {anat_dir}. Run: "
                f"{_tree_hint(self._subject_id, 'include_anatomical')}"
            )
        return anat_dir

    def get_t1w(self, *, res=None):
        """Return the path to this subject's anatomical T1w volume.

        ``res=None`` returns the full-resolution image,
        ``res="1pt8"`` the variant on the GLMsingle beta grid and
        ``res="1pt5"`` the variant on the pRF / localizer grid.
        """
        return self._anatomical_file(suffix="T1w", res=res)

    def get_t2w(self, *, res=None):
        """Return the path to this subject's anatomical T2w volume."""
        return self._anatomical_file(suffix="T2w", res=res)

    def get_anatomical_brain_mask(self, *, res=None):
        """Return the path to the anatomically-derived brain mask.

        Distinct from :meth:`get_brain_mask`, which returns the
        rsquare-derived mask as a flat boolean array on the
        subject's brain-mask voxels.
        """
        return self._anatomical_file(
            suffix="mask", res=res, desc="brain",
        )

    def get_anatomical_tissue_mask(self, label, *, res=None):
        """Return the path to one anatomical tissue mask.

        ``label`` is ``"CGM"`` (cortical grey matter), ``"SGM"``
        (subcortical grey matter), ``"BS"`` (brainstem), ``"CBM"``
        (cerebellar cortex), ``"WM"`` or ``"CSF"`` (ventricular). ``res`` is
        ``None`` (full resolution), ``"1pt8"`` or ``"1pt5"``.
        """
        return self._anatomical_file(
            suffix="mask", res=res, label=label,
        )

    def get_tissue_mask(self, label, mask_source="anatomical", res="1pt8"):
        """Load one or more tissue masks, restricted to brain-mask voxels.

        ``label`` is a tissue label (see
        :meth:`get_anatomical_tissue_mask`) or a list of them,
        unioned voxel-wise, so ``["CGM", "SGM", "BS", "CBM"]`` is all
        grey matter. Returns a 1-D bool array over the brain mask of
        grid ``res``: ``"1pt8"`` (default) aligns with
        :meth:`get_betas` and the other voxel-axis accessors,
        ``"1pt5"`` with ``get_prf(..., res="1pt5")`` and
        ``get_localizer(..., res="1pt5")``. Pass it as ``mask=`` or
        intersect it with :meth:`get_roi_mask`.

        ``mask_source`` selects which brain mask the result is
        indexed within; see :meth:`get_brain_mask`.
        """
        _check_mask_source_res(mask_source, res)
        labels = [label] if isinstance(label, str) else list(label)
        brain = self.get_brain_mask(source=mask_source, res=res)
        union = np.zeros(int(brain.sum()), dtype=bool)
        for lab in labels:
            union |= load_nifti_mask(
                self.get_anatomical_tissue_mask(lab, res=res),
            )[brain]
        return union

    def _anatomical_file(
        self, *, suffix, res=None, desc=None, label=None,
    ):
        """Resolve one file under this subject's anatomical dir."""
        path = anatomical_file_path(
            self._data_dir, self._subject_id,
            suffix=suffix, res=res, desc=desc, label=label,
        )
        if not path.is_file():
            raise DataNotDownloadedError(
                f"Anatomical file not found at {path}. Run: "
                f"{_tree_hint(self._subject_id, 'include_anatomical')}"
            )
        return path

    # ── Raw BIDS access ────────────────────────────────────────

    def has_raw(self, session=None):
        """Return True if raw BIDS files exist for this subject.

        Parameters
        ----------
        session : str or None
            Optional BIDS session ID to narrow the probe. ``None``
            checks the subject-level ``sub-XX/`` directory.
        """
        if session is None:
            return raw_subject_dir(
                self._data_dir, self._subject_id,
            ).is_dir()
        return raw_session_dir(
            self._data_dir, self._subject_id, session,
        ).is_dir()

    def get_events(self, session, run=None):
        """Load raw BIDS events TSV(s) for a session.

        Parameters
        ----------
        session : str
            BIDS session ID (e.g. ``"ses-01"``).
        run : str, int, or None
            BIDS run identifier. ``None`` concatenates every run
            for the session into a single DataFrame and adds a
            ``run`` column tagging each row.

        Returns
        -------
        pd.DataFrame

        Raises
        ------
        DataNotDownloadedError
            If no matching events TSV is found.
        """
        if not session:
            raise ValueError(
                "session is required: events live per session/run "
                "in the raw BIDS tree."
            )
        if run is not None:
            path = raw_events_path(
                self._data_dir, self._subject_id, session, run,
            )
            if not path.is_file():
                raise DataNotDownloadedError(
                    f"Raw BIDS events TSV for {self._subject_id} "
                    f"{session} run-{run} not found at {path}. "
                    "Run: "
                    f"laion-fmri download-raw --subject "
                    f"{self._subject_id} --ses {session} "
                    f"--suffix events --extension tsv"
                )
            return load_tsv(path)

        func_dir = raw_func_dir(
            self._data_dir, self._subject_id, session,
        )
        pattern = (
            f"{self._subject_id}_{session}_task-*_"
            f"run-*_events.tsv"
        )
        matches = (
            sorted(func_dir.glob(pattern))
            if func_dir.is_dir()
            else []
        )
        if not matches:
            raise DataNotDownloadedError(
                f"No raw BIDS events TSV files found for "
                f"{self._subject_id} {session} under {func_dir}. "
                "Run: "
                f"laion-fmri download-raw --subject "
                f"{self._subject_id} --ses {session} "
                f"--suffix events --extension tsv"
            )
        frames = []
        for path in matches:
            df = load_tsv(path)
            df["run"] = _run_token_from_filename(path.name)
            frames.append(df)
        return pd.concat(frames, ignore_index=True)

    def get_raw_bold(
        self, session, run, echo, part="mag",
        mask_source="anatomical",
    ):
        """Load one raw multi-echo BOLD file, brain-masked.

        Parameters
        ----------
        session : str
        run : int or str
            Run identifier; bare integers are zero-padded.
        echo : int or str
            Echo index (``1``, ``2``, ``3`` for the release
            protocol).
        part : ``"mag"`` (default) | ``"phase"``
            BIDS ``part-`` entity. Magnitude is the standard input
            for analysis; phase is the NORDIC-input companion.
        mask_source : ``"anatomical"`` (default) | ``"rsquare"``
            Which brain mask to apply on the voxel axis.

        Returns
        -------
        np.ndarray
            Shape ``(n_volumes, n_mask_voxels)``, dtype float32.

        Raises
        ------
        DataNotDownloadedError
            If the requested raw BOLD file is not on disk.
        """
        path = raw_bold_path(
            self._data_dir, self._subject_id, session,
            run=run, echo=echo, part=part,
        )
        if not path.is_file():
            raise DataNotDownloadedError(
                f"Raw BOLD file for {self._subject_id} {session} "
                f"run-{run} echo-{echo} part-{part} not found at "
                f"{path}. Run: "
                f"laion-fmri download-raw --subject "
                f"{self._subject_id} --ses {session}"
            )
        mask = load_nifti_mask(self._brain_mask_path(mask_source))
        return load_nifti_4d(path, mask)

    def get_sbref(
        self, session, run, echo, part="mag",
        mask_source="anatomical",
    ):
        """Load one per-echo raw single-band reference volume.

        Parameters
        ----------
        session, run, echo, part, mask_source :
            See :meth:`get_raw_bold`.

        Returns
        -------
        np.ndarray
            Shape ``(n_mask_voxels,)``, dtype float32.

        Raises
        ------
        DataNotDownloadedError
            If the requested sbref file is not on disk.
        """
        path = raw_sbref_path(
            self._data_dir, self._subject_id, session,
            run=run, echo=echo, part=part,
        )
        if not path.is_file():
            raise DataNotDownloadedError(
                f"Raw sbref file for {self._subject_id} {session} "
                f"run-{run} echo-{echo} part-{part} not found at "
                f"{path}. Run: "
                f"laion-fmri download-raw --subject "
                f"{self._subject_id} --ses {session}"
            )
        return load_nifti_data(path, self._brain_mask_path(mask_source))

    @property
    def metadata(self):
        """Trial table for this subject, concatenated across all sessions.

        One row per single-trial beta. Columns include everything from
        the per-session events TSV plus the derived columns
        ``session``, ``session_trial``, ``image_name``, ``stim_idx``,
        ``unique_or_shared``, and ``dataset``.

        Returns
        -------
        pandas.DataFrame
            Indexed 0..n_total_trials-1. Each row's index is the
            "global trial index" used by :attr:`images`,
            :attr:`embeddings`, :attr:`segmentations`,
            :attr:`captions`, and :attr:`labels`.
        """
        if self._trial_table_cache is None:
            self._trial_table_cache = self._build_trial_table()
        return self._trial_table_cache

    @property
    def images(self):
        """Per-trial stimulus images (PIL + raw bytes)."""
        return self._images_ns

    @property
    def embeddings(self):
        """Per-trial pretrained embeddings (CLIP, DINOv2, ...)."""
        return self._embeddings_ns

    @property
    def segmentations(self):
        """Per-trial object-segmentation masks (shared images only)."""
        return self._segmentations_ns

    @property
    def captions(self):
        """Per-trial human captions, plus shared non-OOD AI captions."""
        return self._captions_ns

    @property
    def labels(self):
        """Per-trial image labels, and trial masks to select betas by label."""
        return self._labels_ns

    # ── Stimulus-side internals ─────────────────────────────────

    def _stim(self):
        """Cached :class:`Stimuli` handle.

        Built on first access; reused for all stimulus-side reads.
        """
        if self._stim_handle is None:
            from laion_fmri.stimuli import Stimuli
            self._stim_handle = Stimuli(data_dir=self._data_dir)
        return self._stim_handle

    def _stim_metadata(self):
        """Dataset-wide stimulus metadata CSV (cached)."""
        if self._stim_metadata_cache is None:
            path = stimuli_metadata_path(self._data_dir)
            if not path.exists():
                raise StimuliNotDownloadedError(
                    f"Stimulus metadata not found at {path}. Run "
                    "`laion-fmri download-stimuli` "
                    "(or check has_stimuli() first)."
                )
            self._stim_metadata_cache = pd.read_csv(path)
        return self._stim_metadata_cache

    def _build_trial_table(self):
        """Concatenate every session's events TSV into one trial table."""
        stim_meta = self._stim_metadata()
        name_to_stim_idx = {
            n: i for i, n in enumerate(stim_meta["image_name"])
        }
        name_to_us = dict(zip(
            stim_meta["image_name"], stim_meta["unique_or_shared"],
        ))
        name_to_dataset = dict(zip(
            stim_meta["image_name"], stim_meta["dataset"],
        ))

        parts = []
        for ses in self.get_sessions():
            trials = self.get_trial_info(session=ses).copy()
            if "label" in trials.columns:
                names = trials["label"].astype(str)
            elif "stimulus_id" in trials.columns:
                names = trials["stimulus_id"].astype(str)
            else:
                raise ValueError(
                    f"Trial info for {ses} has neither 'label' nor "
                    "'stimulus_id'; cannot map trials to stimuli."
                )
            trials["session"] = ses
            trials["session_trial"] = np.arange(len(trials))
            trials["image_name"] = names.values
            trials["stim_idx"] = names.map(name_to_stim_idx).values
            trials["unique_or_shared"] = names.map(name_to_us).values
            trials["dataset"] = names.map(name_to_dataset).values
            parts.append(trials)

        if not parts:
            return pd.DataFrame(
                columns=[
                    "session", "session_trial", "image_name", "stim_idx",
                    "unique_or_shared", "dataset",
                ]
            )
        return pd.concat(parts, ignore_index=True)

    # ── Brain space ─────────────────────────────────────────────

    def to_nifti(
        self, values, output_path, roi=None, mask=None,
        mask_source="anatomical",
    ):
        """Write a per-voxel array to a 3-D NIfTI volume.

        ``values`` is sized to the brain mask selected by
        ``mask_source`` (default anatomical-derived).
        """
        from laion_fmri.brain import to_nifti

        mask_file = self._brain_mask_path(mask_source)
        _, affine = load_nifti_with_affine(mask_file)

        roi_mask_arr = (
            self.get_roi_mask(roi, mask_source=mask_source)
            if roi is not None else None
        )

        to_nifti(
            values,
            output_path,
            str(mask_file),
            affine,
            roi_mask=roi_mask_arr,
            custom_mask=mask,
        )

    def to_template(self, values, target, **kwargs):
        """Project T1w-space values into a template / reference space.

        Forwards to :func:`laion_fmri.templates.to_template`; see
        that function's docstring for the full kwargs surface
        (``hemi``, ``route``, ``surface``, ``fsaverage_density``,
        ``interpolation``, ``output_dir``, ``desc``, ``session``).

        Requires the optional ``[template]`` extra; ``ImportError``
        is raised at call time if any of nilearn / nitransforms /
        templateflow is missing.
        """
        from laion_fmri.templates import to_template
        return to_template(self, values, target, **kwargs)

    def volume_to_surface(self, values, target="fsaverage", **kwargs):
        """Volume input → surface target (currently ``"fsaverage"``)."""
        from laion_fmri.templates import volume_to_surface
        return volume_to_surface(self, values, target, **kwargs)

    def volume_to_template(self, values, target, **kwargs):
        """Volume input → volume target (MNI variants)."""
        from laion_fmri.templates import volume_to_template
        return volume_to_template(self, values, target, **kwargs)

    def surface_to_template(self, values, target="fsaverage", **kwargs):
        """fsnative-surface input → surface target.

        Accepts a single hemi array (with ``hemi="L"``/``"R"``) or
        a ``{"L": ..., "R": ...}`` dict; returns the same shape.
        """
        from laion_fmri.templates import surface_to_template
        return surface_to_template(self, values, target, **kwargs)

    def get_voxel_coordinates(
        self, roi=None, mask=None, mask_source="anatomical",
    ):
        """Return MNI/T1w coordinates for the selected voxels.

        ``mask_source`` picks which brain mask defines "selected
        voxels"; see :meth:`get_brain_mask`.
        """
        from laion_fmri.brain import get_voxel_coordinates

        mask_file = self._brain_mask_path(mask_source)
        _, affine = load_nifti_with_affine(mask_file)

        roi_mask_arr = (
            self.get_roi_mask(roi, mask_source=mask_source)
            if roi is not None else None
        )
        return get_voxel_coordinates(
            str(mask_file),
            affine,
            roi_mask=roi_mask_arr,
            custom_mask=mask,
        )

    # ── PyTorch ─────────────────────────────────────────────────

    def to_torch_dataset(self, **kwargs):
        """Wrap this subject as a ``torch.utils.data.Dataset``."""
        from laion_fmri.torch_data import LaionFMRIDataset
        return LaionFMRIDataset(self, **kwargs)


# ── Per-trial namespace proxies on Subject ───────────────────────


def _check_session(subject, session):
    """Raise ``ValueError`` unless ``session`` is on disk for ``subject``.

    The sessions on disk are the ones the trial table is built from
    (:meth:`Subject.get_sessions`), so a session with data always passes.
    """
    sessions = subject.get_sessions()
    if session not in sessions:
        raise ValueError(
            f"Unknown session {session!r} for "
            f"{subject.subject_id}; available: {sessions}."
        )


def _filter_metadata(meta, session):
    """Filter the trial table by session, preserving the global index."""
    if session is None:
        return meta
    return meta[meta["session"] == session]


class _SubjectImages:
    """``sub.images`` namespace: per-trial image access.

    Trial indices are global (rows of :attr:`Subject.metadata`).
    """

    def __init__(self, subject):
        self._subject = subject
        self._table_cache = None

    def __len__(self):
        return len(self._subject.metadata)

    def __getitem__(self, trial_idx):
        """Raw encoded bytes for the image shown on ``trial_idx``."""
        name = self._subject.metadata.iloc[int(trial_idx)]["image_name"]
        return self._subject._stim().images[name]

    def get(self, trial_idx, *, as_displayed=True):
        """Decoded :class:`PIL.Image.Image` for trial ``trial_idx``.

        By default, RGBA stimuli are alpha-composited over the middle-grey
        presentation background and returned as RGB. Set
        ``as_displayed=False`` to preserve the encoded image mode.
        """
        name = self._subject.metadata.iloc[int(trial_idx)]["image_name"]
        return self._subject._stim().images.get(
            name,
            as_displayed=as_displayed,
        )

    def all(self, session=None, *, as_displayed=True):
        """Iterator yielding PIL images in trial order.

        Parameters
        ----------
        session : str, optional
            Restrict to one session ID (e.g. ``"ses-01"``).
        as_displayed : bool, default=True
            Return three-channel presentation-faithful RGB images.

        Raises
        ------
        ValueError
            If ``session`` is not one of the sessions on disk; raised
            by the call itself, before any image is read.
        """
        if session is not None:
            _check_session(self._subject, session)
        return self._iter_images(session, as_displayed)

    def _iter_images(self, session, as_displayed):
        meta = _filter_metadata(self._subject.metadata, session)
        stim_images = self._subject._stim().images
        for name in meta["image_name"]:
            yield stim_images.get(name, as_displayed=as_displayed)

    def array(self, session=None):
        """Presentation-faithful ``(n_trials, H, W, 3)`` uint8 stack.

        Raises ``ValueError`` for a session that is not on disk, like
        :meth:`all`.
        """
        return np.stack(
            [
                np.array(img)
                for img in self.all(session=session, as_displayed=True)
            ],
        ).astype(np.uint8)

    def trial_mask(self, session=None, *, dataset=None, stimuli=None,
                   n_reps=None, drop_duplicates=None, level=None,
                   min_reps=None, complete_reps=False):
        """Boolean mask of the trials whose image passes the options.

        The options are those of ``stim.images.select``, for this
        participant; ``stim.images.select_help()`` explains them. Needs
        the stimulus tables and the trial TSVs, not the image file.

        The mask has one entry per row of
        ``sub.get_betas(session, stimuli=stimuli)``, so ``betas[mask]``
        keeps the matching trials. ``stimuli`` is the only option that
        shortens the mask. A mask of :attr:`Subject.labels` for the same
        ``session`` and ``stimuli`` can be combined with it by ``&``.

        Parameters
        ----------
        session : str or list of str, optional
            Session ID such as ``"ses-01"``. A list gives a ``{session:
            mask}`` dict. Without it the mask covers every trial, in
            :meth:`Subject.get_sessions` order.
        dataset, stimuli, n_reps, drop_duplicates, level, min_reps, \
complete_reps
            As in ``stim.images.select``.

        Returns
        -------
        numpy.ndarray of bool, or dict of str to numpy.ndarray

        Examples
        --------
        >>> betas = sub.get_betas("ses-01")
        >>> keep = sub.images.trial_mask(
        ...     "ses-01", drop_duplicates="model", level="participant",
        ...     min_reps=4)
        >>> betas = betas[keep]
        """
        subject = self._subject
        several = isinstance(session, (list, tuple))
        sessions = list(session) if several else [session]
        for ses in sessions:
            if ses is not None:
                _check_session(subject, ses)
        rows = _selection.select_rows(
            self._table(), subject=subject.subject_id, dataset=dataset,
            stimuli=stimuli, n_reps=n_reps, drop_duplicates=drop_duplicates,
            level=level, min_reps=min_reps,
            complete_reps=complete_reps,
        )
        images = set(rows["image_name"])
        mask_of = subject.labels._session_mask
        if several:
            return {ses: mask_of(images, ses, stimuli) for ses in sessions}
        if session is not None:
            return mask_of(images, session, stimuli)
        parts = [mask_of(images, ses, stimuli)
                 for ses in subject.get_sessions()]
        return np.concatenate(parts) if parts else np.array([], dtype=bool)

    def _table(self):
        """Stimulus table for :meth:`trial_mask` (cached once it has the
        columns of the extended metadata file)."""
        if self._table_cache is None:
            table = _selection.read_stimulus_table(self._subject._data_dir)
            if not _selection.has_added_columns(table):
                return table
            self._table_cache = table
        return self._table_cache


class _SubjectEmbeddings:
    """``sub.embeddings`` namespace: per-trial pretrained features."""

    def __init__(self, subject):
        self._subject = subject

    @property
    def models(self):
        """Models available on disk for this subject's data dir."""
        return self._subject._stim().embeddings.models

    def get(self, model, trial_idx):
        """Embedding row ``(D,)`` for one trial."""
        name = self._subject.metadata.iloc[int(trial_idx)]["image_name"]
        return self._subject._stim().embeddings.get(model, name)

    def all(self, model, session=None):
        """``(n_trials, D)`` array in trial order.

        Parameters
        ----------
        model : str
            One of :data:`laion_fmri.embeddings.AVAILABLE_MODELS`.
        session : str, optional
            Restrict to one session ID.

        Raises
        ------
        ValueError
            If ``session`` is not one of the sessions on disk.
        """
        if session is not None:
            _check_session(self._subject, session)
        meta = _filter_metadata(self._subject.metadata, session)
        names = meta["image_name"].tolist()
        return self._subject._stim().embeddings.get(model, names)


class _SubjectSegmentations:
    """``sub.segmentations`` namespace: per-trial object masks.

    Note that masks ship only for the **shared** stimulus set; for
    unique-image trials all methods behave as if no masks exist
    (``nouns`` returns ``[]``, ``has_image`` returns ``False``, ``get``
    raises :class:`KeyError`).
    """

    def __init__(self, subject):
        self._subject = subject

    def has_image(self, trial_idx):
        """True if the image shown on this trial has any masks."""
        name = self._subject.metadata.iloc[int(trial_idx)]["image_name"]
        return self._subject._stim().segmentations.has_image(name)

    def nouns(self, trial_idx, localized_only=True):
        """Nouns present in the image shown on this trial.

        Returns ``[]`` (not an error) when the trial showed a
        subject-unique image, since masks ship only for the shared set.
        """
        name = self._subject.metadata.iloc[int(trial_idx)]["image_name"]
        return self._subject._stim().segmentations.nouns(
            name, localized_only=localized_only,
        )

    def for_image(self, trial_idx):
        """Metadata slice for the image shown on this trial (may be empty)."""
        name = self._subject.metadata.iloc[int(trial_idx)]["image_name"]
        return self._subject._stim().segmentations.for_image(name)

    def get(self, trial_idx, noun, instance=0):
        """Mask for ``(this trial's image, noun, instance)``.

        Raises
        ------
        KeyError
            If the trial's image is uncovered (unique stimulus) or the
            requested ``(noun, instance)`` doesn't exist.
        """
        name = self._subject.metadata.iloc[int(trial_idx)]["image_name"]
        return self._subject._stim().segmentations.get(name, noun, instance)


class _SubjectCaptions:
    """``sub.captions`` namespace: per-trial stimulus captions.

    Human captions are present for every stimulus image. AI captions
    are present for shared non-OOD images only.
    """

    def __init__(self, subject):
        self._subject = subject

    def list(self, trial_idx, source=None):
        """Captions for the image shown on ``trial_idx``.

        Parameters
        ----------
        trial_idx : int
            Global trial index (row of :attr:`Subject.metadata`).
        source : {"human", "ai"}, optional
            Restrict to one source. ``None`` returns all available
            captions in ``caption_idx`` order.
        """
        name = self._subject.metadata.iloc[int(trial_idx)]["image_name"]
        return self._subject._stim().captions.list(name, source=source)

    def human(self, trial_idx, limit=None):
        """Human captions for the image shown on ``trial_idx``."""
        name = self._subject.metadata.iloc[int(trial_idx)]["image_name"]
        return self._subject._stim().captions.human(name, limit=limit)

    def ai(self, trial_idx):
        """AI caption for this trial's image, or ``None`` if absent."""
        name = self._subject.metadata.iloc[int(trial_idx)]["image_name"]
        return self._subject._stim().captions.ai(name)

    def for_image(self, trial_idx):
        """Caption table slice for the image shown on ``trial_idx``."""
        name = self._subject.metadata.iloc[int(trial_idx)]["image_name"]
        return self._subject._stim().captions.get(name)


def _in_set(names, wanted):
    """Boolean array: which of ``names`` are in the set ``wanted``.

    A hash lookup: ``np.isin`` on arrays of image names is about 300
    times slower (0.8 s for a subject's 31,856 trials).
    """
    return np.fromiter(
        (name in wanted for name in names), dtype=bool, count=len(names),
    )


# The labels reader of each data folder and file version, shared by
# every subject that uses it (about 35 MB in memory each). Weak: a
# reader goes with its last subject. New label files (a new download)
# change the key, so a subject loaded after the download reads them.
_LABEL_READERS = weakref.WeakValueDictionary()


def _label_files_key(data_dir):
    """Data folder plus size, change time and inode of both labels
    files (None for a missing one)."""
    from laion_fmri._paths import label_dictionary_path, labels_path

    data_dir = Path(data_dir).expanduser()
    key = [str(data_dir.resolve())]
    for path in (labels_path(data_dir), label_dictionary_path(data_dir)):
        try:
            st = path.stat()
        except OSError:
            key.append(None)
        else:
            key.append((st.st_size, st.st_mtime_ns, st.st_ino))
    return tuple(key)


class _SubjectLabels:
    """``sub.labels`` namespace: per-trial image labels.

    Trial indices are global (rows of :attr:`Subject.metadata`). The
    ``min_seen_by``, ``max_rank`` and ``word_source`` filters work as in
    :meth:`laion_fmri.labels.Labels.get`.

    Note that the events files have a column named ``label`` that holds
    the image name; it is unrelated to these labels.

    Needs only the public labels files (``laion-fmri download-labels``)
    and the subject's trial TSVs, not the stimulus images or the
    stimulus metadata CSV.
    """

    def __init__(self, subject):
        self._subject = subject
        self._reader = None
        self._images_cache = {}

    def _session_images(self, session):
        """Image name of every trial of ``session``, in beta row order.

        Uses :attr:`Subject.metadata` if it is already built. Otherwise
        reads the session's trial TSV, naming each trial's image by the
        same rule as the trial table.
        """
        if session not in self._images_cache:
            meta = self._subject._trial_table_cache
            if meta is not None:
                names = meta.loc[meta["session"] == session, "image_name"]
            else:
                trials = self._subject.get_trial_info(session=session)
                if "label" in trials.columns:
                    names = trials["label"]
                elif "stimulus_id" in trials.columns:
                    names = trials["stimulus_id"]
                else:
                    raise ValueError(
                        f"Trial info for {session} has neither 'label' "
                        "nor 'stimulus_id'; cannot map trials to stimuli."
                    )
            self._images_cache[session] = names.astype(str).to_numpy()
        return self._images_cache[session]

    def _trial_images(self):
        """Image names of every trial (the rows of
        :attr:`Subject.metadata`), sessions in ``get_sessions()`` order."""
        parts = [self._session_images(s)
                 for s in self._subject.get_sessions()]
        return np.concatenate(parts) if parts else np.array([], dtype=str)

    def _check_session(self, session):
        _check_session(self._subject, session)

    def _labels(self):
        """The :class:`~laion_fmri.labels.Labels` reader (cached).

        Reuses ``stim.labels`` if it is already built. Otherwise reads
        the labels files directly, so labels and trial masks work
        without the stimulus images; that reader is shared with the
        other subjects of the same data folder, until the labels files
        change.
        """
        if self._reader is None:
            stim = self._subject._stim_handle
            if stim is not None and "labels" in vars(stim):
                self._reader = stim.labels
            else:
                key = _label_files_key(self._subject._data_dir)
                reader = _LABEL_READERS.get(key)
                if reader is None:
                    from laion_fmri.labels import Labels
                    reader = Labels(data_dir=self._subject._data_dir)
                    _LABEL_READERS[key] = reader
                self._reader = reader
        return self._reader

    def list(self, trial_idx, *, min_seen_by=None, max_rank=None,
             word_source=None):
        """Labels of the image shown on ``trial_idx``, rank 1 first."""
        name = self._trial_images()[int(trial_idx)]
        return self._labels().list(
            name, min_seen_by=min_seen_by, max_rank=max_rank,
            word_source=word_source,
        )

    def for_image(self, trial_idx, *, min_seen_by=None, max_rank=None,
                  word_source=None):
        """Label rows (with ratings) of the image shown on ``trial_idx``."""
        name = self._trial_images()[int(trial_idx)]
        return self._labels().get(
            name, min_seen_by=min_seen_by, max_rank=max_rank,
            word_source=word_source,
        )

    def trial_mask(self, label=None, *, category=None, session=None,
                   stimuli=None, dataset=None, abstract="exclude",
                   min_seen_by=None, max_rank=None, word_source=None):
        """Boolean mask of the trials whose image carries a label.

        Give ``label`` or ``category`` (not both), as in
        :meth:`laion_fmri.labels.Labels.images_with`. Trials of the
        abstract images are left out unless ``abstract`` asks for them.
        Without ``label`` and ``category`` the mask marks the trials of
        the images ``dataset`` and ``abstract`` select:
        ``trial_mask(abstract="only")`` marks the abstract images.

        The mask fits the betas you load with the same ``session`` and
        ``stimuli``: it has one entry per row of
        ``sub.get_betas(session, stimuli=stimuli)``, so ``betas[mask]``
        keeps the matching trials. A list of sessions gives a
        ``{session: mask}`` dict, as :meth:`Subject.get_betas` gives a
        dict of betas. Without ``session`` the mask covers every trial
        of the subject, sessions in :meth:`Subject.get_sessions` order
        (the rows of :attr:`Subject.metadata`, or of their ``stimuli``
        subset).

        Needs the labels files and the trial TSVs, not the stimulus
        images. With the released trial TSVs (whose ``label`` column
        names each trial's image) it does not need the stimulus metadata
        CSV either; ``stimuli=`` on trial tables that name images by
        ``stimulus_id`` reads it, as ``get_betas`` does.

        Parameters
        ----------
        label : str, optional
            One label, or a word without its meaning in brackets, as in
            :meth:`laion_fmri.labels.Labels.images_with`.
        category : str, optional
            A category such as ``"dog"``, ``"food"`` or ``"people"``:
            matches the category word and every label under it.
        session : str or list of str, optional
            Session ID such as ``"ses-01"``, or a list of them.
        stimuli : {"shared", "unique"}, optional
            Keep only the trials of shared or unique images, the same
            trials ``sub.get_betas(session, stimuli=stimuli)`` keeps.
            This is the only filter that shortens the mask.
        dataset : str or list of str, optional
            Mark only trials of images from these datasets
            (``"LAION"``, ``"THINGS"``, ``"THINGSplus"``, ``"NSD"``,
            ``"OOD"``); the other trials stay in the mask as False.
        abstract : {"exclude", "only", "include"}, default "exclude"
            Leave the abstract images' trials unmarked, mark only them,
            or mark every matching trial.
        min_seen_by : {"most", "half", "few", "none"}, optional
            Count a trial only if ``label`` is rated at least this
            surely on its image. Abstract labels always count.
        max_rank : int, optional
            Count a trial only if ``label`` has ``label_rank <=
            max_rank`` on its image.
        word_source : str, optional
            One of ``"THINGS"``, ``"MSCOCO"``, ``"LAION"``, ``"rater"`` or
            ``"author"`` (:data:`laion_fmri.labels.WORD_SOURCES`). Match
            only labels of this word source; with ``"THINGS"`` or
            ``"MSCOCO"``, ``label`` is a THINGS or MS-COCO name. See
            :meth:`laion_fmri.labels.Labels.images_with`.

        Returns
        -------
        numpy.ndarray of bool, or dict of str to numpy.ndarray
            A dict keyed by session if ``session`` is a list.

        Raises
        ------
        KeyError
            If no image carries ``label``, or ``category`` is not a
            category.
        TypeError
            If both ``label`` and ``category`` are given, the one given
            is not a string, or ``min_seen_by``, ``max_rank`` or
            ``word_source`` is given without either.
        ValueError
            If a session is not a session of this subject, ``stimuli``
            is not ``"shared"`` or ``"unique"``, or a filter value is
            invalid.
        FileNotFoundError
            If the labels files are missing (``laion-fmri
            download-labels``).
        DataNotDownloadedError
            If a needed trial TSV is missing.

        Examples
        --------
        >>> betas = sub.get_betas("ses-01")
        >>> mask = sub.labels.trial_mask("dog", session="ses-01",
        ...                              min_seen_by="most")
        >>> dog_betas = betas[mask]
        >>> shared = sub.get_betas("ses-01", stimuli="shared")
        >>> people = sub.labels.trial_mask(category="people",
        ...                                session="ses-01",
        ...                                stimuli="shared")
        >>> people_betas = shared[people]
        >>> abstract = sub.labels.trial_mask(session="ses-01",
        ...                                  abstract="only")
        """
        from laion_fmri.labels import _check_filters, _check_subset

        several = isinstance(session, (list, tuple))
        sessions = list(session) if several else [session]
        for ses in sessions:
            if ses is not None:
                self._check_session(ses)
        _check_subset(stimuli, dataset, abstract)
        _check_filters(min_seen_by, max_rank, word_source)
        # stimuli= cuts the mask below; dataset= and abstract= pick images
        images = set(self._labels()._find_images(
            label, category, min_seen_by, max_rank, word_source,
            caller="trial_mask", dataset=dataset, abstract=abstract,
        ))
        if several:
            return {
                ses: self._session_mask(images, ses, stimuli)
                for ses in sessions
            }
        if session is not None:
            return self._session_mask(images, session, stimuli)
        parts = [self._session_mask(images, ses, stimuli)
                 for ses in self._subject.get_sessions()]
        return np.concatenate(parts) if parts else np.array([], dtype=bool)

    def _session_mask(self, images, session, stimuli):
        """Mask of one session's trials (or their ``stimuli`` subset)."""
        mask = _in_set(self._session_images(session), images)
        if stimuli is not None:
            mask = mask[self._subject._stimulus_trial_filter(
                stimuli, session,
            )]
        return mask
