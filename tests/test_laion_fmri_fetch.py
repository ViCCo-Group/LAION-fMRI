"""Tests for laion_fmri S3 fetch with BIDS-entity filters."""

import subprocess
import warnings
from pathlib import Path
from unittest.mock import patch

import pytest

from laion_fmri._laion_fmri_fetch import (
    _clamp_n_jobs,
    _is_held_out,
    _matches_filters,
    fetch_laion_fmri,
    fetch_laion_fmri_raw,
    fetch_mapping,
    fetch_mapping_dataset_files,
    fetch_retinotopy_stimuli,
)
from laion_fmri._errors import NoMatchingDataError


#: The bucket root as ``list_top_level_objects`` reports it. The
#: fetchers list it for the dataset-level files; tests that care patch
#: it themselves.
ROOT_OBJECTS = [
    {"Key": key, "Size": 1}
    for key in ("dataset_description.json", "participants.tsv",
                "participants.json", "README", "CHANGES")
]


@pytest.fixture(autouse=True)
def stub_bucket_root(monkeypatch):
    """Keep the dataset-level listing off the network."""
    monkeypatch.setattr(
        "laion_fmri._laion_fmri_fetch.list_top_level_objects",
        lambda bucket, prefix: list(ROOT_OBJECTS),
    )


# ── _clamp_n_jobs ───────────────────────────────────────────────


def test_clamp_n_jobs_passes_valid():
    assert _clamp_n_jobs(4) == 4


def test_clamp_n_jobs_default_one():
    assert _clamp_n_jobs(1) == 1


def test_clamp_n_jobs_zero_falls_back_with_warning():
    with pytest.warns(UserWarning, match="positive int"):
        assert _clamp_n_jobs(0) == 1


def test_clamp_n_jobs_negative_falls_back_with_warning():
    with pytest.warns(UserWarning, match="positive int"):
        assert _clamp_n_jobs(-1) == 1


def test_clamp_n_jobs_non_int_falls_back_with_warning():
    with pytest.warns(UserWarning, match="positive int"):
        assert _clamp_n_jobs("four") == 1


def test_clamp_n_jobs_huge_value_clamped_with_warning():
    with pytest.warns(UserWarning, match="higher than"):
        result = _clamp_n_jobs(10000)
    assert result < 10000
    assert result >= 1


# ── _matches_filters ────────────────────────────────────────────


SES_KEY = (
    "derivatives/glmsingle-tedana/sub-03/ses-04/func/"
    "sub-03_ses-04_task-images_space-T1w_stat-effect_"
    "desc-SingletrialBetas_statmap.nii.gz"
)
SES_JSON_KEY = (
    "derivatives/glmsingle-tedana/sub-03/ses-04/func/"
    "sub-03_ses-04_task-images_space-T1w_stat-effect_"
    "desc-SingletrialBetas_statmap.json"
)
SUBJECT_LEVEL_KEY = (
    "derivatives/glmsingle-tedana/sub-03/"
    "sub-03_task-images_space-T1w_"
    "stat-rsquare_desc-R2mean_statmap.nii.gz"
)


def test_matches_filters_no_filters():
    assert _matches_filters(SES_KEY, {}) is True


def test_matches_filters_ses_value():
    assert _matches_filters(SES_KEY, {"ses": "04"}) is True
    assert _matches_filters(SES_KEY, {"ses": "05"}) is False


def test_matches_filters_ses_full_token():
    """User can pass either the bare value or the full BIDS token."""
    assert _matches_filters(SES_KEY, {"ses": "ses-04"}) is True
    assert _matches_filters(SES_KEY, {"ses": "ses-05"}) is False


def test_matches_filters_ses_list():
    assert _matches_filters(SES_KEY, {"ses": ["04", "05"]}) is True
    assert (
        _matches_filters(SES_KEY, {"ses": ["02", "03"]}) is False
    )


def test_matches_filters_ses_strict_excludes_subject_level():
    """A specific ses filter excludes files without a ses entity.

    This is the strict ses semantic: subject-level summaries are
    NOT pulled along when the caller asks for one or more sessions.
    """
    assert (
        _matches_filters(SUBJECT_LEVEL_KEY, {"ses": "04"}) is False
    )


def test_matches_filters_ses_averages_keeps_subject_level():
    """The literal "averages" matches files without a ses entity."""
    assert (
        _matches_filters(
            SUBJECT_LEVEL_KEY, {"ses": "averages"},
        ) is True
    )


def test_matches_filters_ses_averages_excludes_session_files():
    """``ses="averages"`` matches only subject-level files."""
    assert (
        _matches_filters(SES_KEY, {"ses": "averages"}) is False
    )


def test_matches_filters_ses_list_with_averages_keeps_both():
    """List combining session IDs and 'averages' yields both."""
    assert (
        _matches_filters(
            SES_KEY, {"ses": ["04", "averages"]},
        ) is True
    )
    assert (
        _matches_filters(
            SUBJECT_LEVEL_KEY, {"ses": ["04", "averages"]},
        ) is True
    )


def test_matches_filters_other_entities_remain_permissive():
    """Strict logic only applies to ``ses``; other entities still
    let through files that don't carry the entity at all."""
    no_task_key = (
        "derivatives/glmsingle-tedana/sub-03/"
        "sub-03_space-T1w_desc-prfR2paradigmStandardOls_"
        "statmap.nii.gz"
    )
    assert (
        _matches_filters(no_task_key, {"task": "images"}) is True
    )


def test_matches_filters_task():
    assert (
        _matches_filters(SES_KEY, {"task": "images"}) is True
    )
    assert (
        _matches_filters(SES_KEY, {"task": "other"}) is False
    )


def test_matches_filters_space():
    assert (
        _matches_filters(
            SUBJECT_LEVEL_KEY, {"space": "T1w"},
        )
        is True
    )
    assert (
        _matches_filters(
            SUBJECT_LEVEL_KEY, {"space": "fsnative"},
        )
        is False
    )


def test_matches_filters_desc():
    assert (
        _matches_filters(SES_KEY, {"desc": "SingletrialBetas"})
        is True
    )
    assert (
        _matches_filters(SES_KEY, {"desc": "Noiseceiling"}) is False
    )


def test_matches_filters_stat():
    assert _matches_filters(SES_KEY, {"stat": "effect"}) is True
    assert (
        _matches_filters(SES_KEY, {"stat": "noiseceiling"}) is False
    )


def test_matches_filters_suffix():
    assert (
        _matches_filters(SES_KEY, {"suffix": "statmap"}) is True
    )
    assert (
        _matches_filters(SES_KEY, {"suffix": "events"}) is False
    )


def test_matches_filters_extension():
    assert (
        _matches_filters(SES_KEY, {"extension": "nii.gz"}) is True
    )
    assert (
        _matches_filters(SES_KEY, {"extension": "tsv"}) is False
    )


def test_matches_filters_combined():
    """All active filters must match (AND semantics)."""
    assert _matches_filters(
        SES_KEY,
        {"ses": "04", "stat": "effect", "extension": "nii.gz"},
    ) is True
    assert _matches_filters(
        SES_KEY,
        {"ses": "04", "stat": "noiseceiling"},
    ) is False


def test_matches_filters_suffix_pulls_json_sidecar():
    """Sidecar JSON tags along with its NIfTI under a ``suffix`` filter."""
    assert (
        _matches_filters(SES_JSON_KEY, {"suffix": "statmap"}) is True
    )


def test_matches_filters_suffix_pulls_json_despite_extension():
    """JSON sidecar bypasses the ``extension`` filter when suffix matched.

    Without this guarantee, a caller passing ``suffix=["statmap"]`` and
    ``extension=["nii.gz"]`` would silently lose the BIDS metadata
    sidecar that belongs with the data file -- forcing them to
    duplicate the call with ``extension=["json"]`` to get them back.
    """
    assert _matches_filters(
        SES_JSON_KEY,
        {"suffix": "statmap", "extension": "nii.gz"},
    ) is True


def test_matches_filters_unmatched_json_still_rejected():
    """A JSON whose suffix doesn't match the filter is still rejected."""
    assert (
        _matches_filters(SES_JSON_KEY, {"suffix": "events"}) is False
    )


def test_matches_filters_json_without_suffix_filter_uses_extension():
    """No suffix filter: extension filter applies to JSON normally."""
    assert (
        _matches_filters(SES_JSON_KEY, {"extension": "json"}) is True
    )
    assert (
        _matches_filters(SES_JSON_KEY, {"extension": "nii.gz"}) is False
    )


# ── fetch_laion_fmri ────────────────────────────────────────────


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_downloads_root_metadata(
    mock_download_key, mock_list_objects, tmp_path,
):
    """All four root-level metadata files are fetched."""
    mock_list_objects.return_value = []

    with pytest.raises(NoMatchingDataError):
        fetch_laion_fmri(str(tmp_path), subject="sub-03")

    keys = [c.args[1] for c in mock_download_key.call_args_list]
    for expected in (
        "dataset_description.json",
        "participants.tsv",
        "participants.json",
        "README",
    ):
        assert expected in keys


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_lists_glmsingle_and_rois_prefixes(
    mock_download_key, mock_list_objects, tmp_path,
):
    mock_list_objects.return_value = []

    with pytest.raises(NoMatchingDataError):
        fetch_laion_fmri(str(tmp_path), subject="sub-03")

    listed = [c.args[1] for c in mock_list_objects.call_args_list]
    assert "derivatives/glmsingle-tedana/sub-03/" in listed
    assert "derivatives/rois/sub-03/" in listed


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_skips_stimuli_by_default(
    mock_download_key, mock_list_objects, tmp_path,
):
    mock_list_objects.return_value = []

    with pytest.raises(NoMatchingDataError):
        fetch_laion_fmri(str(tmp_path), subject="sub-03")

    listed = [c.args[1] for c in mock_list_objects.call_args_list]
    assert "stimuli/" not in listed


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_does_not_list_stimuli_prefix(
    mock_download_key, mock_list_objects, tmp_path,
):
    """``fetch_laion_fmri`` no longer touches the ``stimuli/`` S3
    prefix — stimuli are handled separately by the access service."""
    mock_list_objects.return_value = []

    with pytest.raises(NoMatchingDataError):
        fetch_laion_fmri(str(tmp_path), subject="sub-03")

    listed = [c.args[1] for c in mock_list_objects.call_args_list]
    assert "stimuli/" not in listed


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_lists_freesurfer_when_include_set(
    mock_download_key, mock_list_objects, tmp_path,
):
    """``include_freesurfer=True`` lists the per-subject recon prefix."""
    mock_list_objects.return_value = []

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri(
            str(tmp_path), subject="sub-03",
            include_freesurfer=True,
        )

    listed = [c.args[1] for c in mock_list_objects.call_args_list]
    assert "derivatives/freesurfer/sub-03/" in listed


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_skips_freesurfer_by_default(
    mock_download_key, mock_list_objects, tmp_path,
):
    """No ``include_freesurfer`` flag → recon prefix is not touched."""
    mock_list_objects.return_value = []

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with pytest.raises(NoMatchingDataError):
            fetch_laion_fmri(str(tmp_path), subject="sub-03")

    listed = [c.args[1] for c in mock_list_objects.call_args_list]
    assert "derivatives/freesurfer/sub-03/" not in listed


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_lists_anatomical_when_include_set(
    mock_download_key, mock_list_objects, tmp_path,
):
    """``include_anatomical=True`` lists the per-subject anat prefix."""
    mock_list_objects.return_value = []

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri(
            str(tmp_path), subject="sub-03",
            include_anatomical=True,
        )

    listed = [c.args[1] for c in mock_list_objects.call_args_list]
    assert "derivatives/anatomical/sub-03/" in listed


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_skips_anatomical_by_default(
    mock_download_key, mock_list_objects, tmp_path,
):
    """No ``include_anatomical`` flag → anat prefix is not touched."""
    mock_list_objects.return_value = []

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with pytest.raises(NoMatchingDataError):
            fetch_laion_fmri(str(tmp_path), subject="sub-03")

    listed = [c.args[1] for c in mock_list_objects.call_args_list]
    assert "derivatives/anatomical/sub-03/" not in listed


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_lists_localizers_when_include_set(
    mock_download_key, mock_list_objects, tmp_path,
):
    mock_list_objects.return_value = []

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri(
            str(tmp_path), subject="sub-03", include_localizers=True,
        )

    listed = [c.args[1] for c in mock_list_objects.call_args_list]
    assert "derivatives/localizers/sub-03/" in listed


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_skips_localizers_by_default(
    mock_download_key, mock_list_objects, tmp_path,
):
    """No ``include_localizers`` flag -> localizer prefix is not touched,
    so a plain download does not grow by a few hundred MB per subject."""
    mock_list_objects.return_value = []

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with pytest.raises(NoMatchingDataError):
            fetch_laion_fmri(str(tmp_path), subject="sub-03")

    listed = [c.args[1] for c in mock_list_objects.call_args_list]
    assert "derivatives/localizers/sub-03/" not in listed


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_lists_retinotopy_when_include_set(
    mock_download_key, mock_list_objects, tmp_path,
):
    mock_list_objects.return_value = []

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri(
            str(tmp_path), subject="sub-03", include_retinotopy=True,
        )

    listed = [c.args[1] for c in mock_list_objects.call_args_list]
    assert "derivatives/retinotopy/sub-03/" in listed


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_retinotopy_stimuli_lists_aperture_prefix(
    mock_download_key, mock_list_objects, tmp_path,
):
    mock_list_objects.return_value = [
        {"Key": "stimuli/retinotopy/task-BARM_apertures.h5", "Size": 3},
    ]
    result = fetch_retinotopy_stimuli(str(tmp_path))
    listed = [c.args[1] for c in mock_list_objects.call_args_list]
    assert listed == ["stimuli/retinotopy/"]
    assert result["matched"] == ["stimuli/retinotopy/task-BARM_apertures.h5"]


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_laion_raw_leaves_out_mapping_sessions_keeps_prismaanat(
    mock_download_key, mock_list_objects, tmp_path,
):
    laion = "sub-03/ses-01/func/sub-03_ses-01_task-images_run-01_bold.nii.gz"
    anat = (
        "sub-03/ses-PrismaAnat/anat/sub-03_ses-PrismaAnat_run-01_T1w.nii.gz"
    )
    mapping = (
        "sub-03/ses-Foveal/func/sub-03_ses-Foveal_task-BAR_run-01_bold.nii.gz",
        "sub-03/ses-Corners1/func/"
        "sub-03_ses-Corners1_task-UpperLeft_run-01_bold.nii.gz",
    )
    mock_list_objects.return_value = [
        {"Key": key, "Size": 1} for key in (laion, anat) + mapping
    ]
    result = fetch_laion_fmri_raw(str(tmp_path), subject="sub-03")
    assert sorted(result["raw"]["matched"]) == [laion, anat]


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_mapping_default_trees(
    mock_download_key, mock_list_objects, tmp_path,
):
    mock_list_objects.return_value = [{"Key": "x/a_mask.nii.gz", "Size": 1}]
    fetch_mapping(str(tmp_path), subject="sub-04")
    listed = [c.args[1] for c in mock_list_objects.call_args_list]
    assert listed == [
        "derivatives/retinotopy/sub-04/",
        "derivatives/localizers/sub-04/",
        "derivatives/rois/sub-04/",
    ]


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_mapping_raw_is_mapping_sessions_and_prismaanat_only(
    mock_download_key, mock_list_objects, tmp_path,
):
    mock_list_objects.return_value = [{"Key": "x/a_mask.nii.gz", "Size": 1}]
    fetch_mapping(str(tmp_path), subject="sub-03", include_raw=True)
    raw = [
        c.args[1] for c in mock_list_objects.call_args_list
        if c.args[1].startswith("sub-03/")
    ]
    assert raw == [
        "sub-03/ses-4BarScreenfLoc/", "sub-03/ses-BarsLMSEyeCalib/",
        "sub-03/ses-Corners1/", "sub-03/ses-Corners2/",
        "sub-03/ses-Foveal/", "sub-03/ses-MotionLocBarsSML/",
        "sub-03/ses-PrismaAnat/",
    ]
    assert "sub-03/ses-31/" not in raw


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_mapping_ses_filter_spares_subject_level_maps(
    mock_download_key, mock_list_objects, tmp_path,
):
    """pRF maps and ROIs carry no ses entity; ses must not drop them."""
    def listing(bucket, prefix):
        name = {
            "derivatives/retinotopy/sub-03/": (
                "sub-03_paradigm-foveal_hemi-L_space-fsnative_param-ecc_"
                "model-dnhrf_statmap.func.gii"
            ),
            "derivatives/localizers/sub-03/": (
                "ses-4BarScreenfLoc/func/sub-03_ses-4BarScreenfLoc_"
                "task-floc_space-T1w_res-1pt5_desc-fitted_mask.nii.gz"
            ),
            "derivatives/rois/sub-03/": (
                "face/sub-03_space-T1w_res-1pt5_label-OFA_mask.nii.gz"
            ),
        }[prefix]
        return [{"Key": prefix + name, "Size": 1}]
    mock_list_objects.side_effect = listing
    result = fetch_mapping(str(tmp_path), subject="sub-03", ses="Foveal")
    assert result["derivatives/retinotopy/"]["matched"]
    assert result["derivatives/rois/"]["matched"]
    assert not result["derivatives/localizers/"]["matched"]


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.list_top_level_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_mapping_dataset_files_lists_tree_roots_and_apertures(
    mock_download_key, mock_top, mock_list_objects, tmp_path,
):
    mock_top.return_value = []
    mock_list_objects.return_value = []
    fetch_mapping_dataset_files(str(tmp_path), include_preproc=True)
    roots = [c.args[1] for c in mock_top.call_args_list]
    assert roots == [
        "derivatives/retinotopy/", "derivatives/localizers/",
        "derivatives/rois/", "derivatives/preproc-mapping/",
    ]
    listed = [c.args[1] for c in mock_list_objects.call_args_list]
    assert listed == ["stimuli/retinotopy/"]


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_skips_retinotopy_by_default(
    mock_download_key, mock_list_objects, tmp_path,
):
    mock_list_objects.return_value = []

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with pytest.raises(NoMatchingDataError):
            fetch_laion_fmri(str(tmp_path), subject="sub-03")

    listed = [c.args[1] for c in mock_list_objects.call_args_list]
    assert "derivatives/retinotopy/sub-03/" not in listed


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_localizers_pulled_regardless_of_functional_filters(
    mock_download_key, mock_list_objects, tmp_path,
):
    """Localizer keys carry ``contrast-`` / ``hemi-`` entities and sit in
    their own sessions; ``include_localizers=True`` pulls the tree
    unfiltered, and the ses-31 object localizer is not embargoed."""
    floc_key = (
        "derivatives/localizers/sub-03/ses-4BarScreenfLoc/func/"
        "sub-03_ses-4BarScreenfLoc_task-floc_hemi-L_space-fsnative_"
        "contrast-faceVsOthers_stat-z_statmap.func.gii"
    )
    oloc_key = (
        "derivatives/localizers/sub-03/ses-31/func/"
        "sub-03_ses-31_task-oloc_hemi-L_space-fsnative_"
        "contrast-objectVsScrambled_stat-z_statmap.func.gii"
    )

    def list_side_effect(bucket, prefix):
        if prefix == "derivatives/localizers/sub-03/":
            return [{"Key": floc_key, "Size": 100},
                    {"Key": oloc_key, "Size": 100}]
        return []

    mock_list_objects.side_effect = list_side_effect

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri(
            str(tmp_path), subject="sub-03", ses="01",
            suffix="statmap", extension="nii.gz",
            include_localizers=True,
        )

    downloaded = [c.args[1] for c in mock_download_key.call_args_list]
    assert floc_key in downloaded
    assert oloc_key in downloaded


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_anatomical_pulled_even_with_ses_filter(
    mock_download_key, mock_list_objects, tmp_path,
):
    """Anatomical files use ``ses-PrismaAnat``; a functional
    ``ses="01"`` filter would otherwise drop them, but
    ``include_anatomical=True`` pulls the anat tree regardless of
    BIDS filters.
    """
    anat_key = (
        "derivatives/anatomical/sub-03/ses-PrismaAnat/anat/"
        "sub-03_ses-PrismaAnat_space-T1w_res-1pt8_T1w.nii.gz"
    )

    def list_side_effect(bucket, prefix):
        if prefix == "derivatives/anatomical/sub-03/":
            return [{"Key": anat_key, "Size": 100}]
        return []

    mock_list_objects.side_effect = list_side_effect

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri(
            str(tmp_path), subject="sub-03",
            include_anatomical=True, ses="01",
        )

    downloaded = [
        c.args[1] for c in mock_download_key.call_args_list
    ]
    assert anat_key in downloaded


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_anatomical_pulled_under_functional_suffix_filter(
    mock_download_key, mock_list_objects, tmp_path,
):
    """A ``suffix=["statmap", "trials", "mask"]`` filter (common
    for keeping the functional pull lightweight) must NOT drop
    the anatomical T1w / T2w files -- the anat tree is pulled
    whole, irrespective of BIDS filters.
    """
    t1w_key = (
        "derivatives/anatomical/sub-03/ses-PrismaAnat/anat/"
        "sub-03_ses-PrismaAnat_space-T1w_T1w.nii.gz"
    )
    t2w_key = (
        "derivatives/anatomical/sub-03/ses-PrismaAnat/anat/"
        "sub-03_ses-PrismaAnat_space-T1w_T2w.nii.gz"
    )
    mask_key = (
        "derivatives/anatomical/sub-03/ses-PrismaAnat/anat/"
        "sub-03_ses-PrismaAnat_space-T1w_desc-brain_mask.nii.gz"
    )

    def list_side_effect(bucket, prefix):
        if prefix == "derivatives/anatomical/sub-03/":
            return [
                {"Key": t1w_key, "Size": 100},
                {"Key": t2w_key, "Size": 100},
                {"Key": mask_key, "Size": 100},
            ]
        return []

    mock_list_objects.side_effect = list_side_effect

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri(
            str(tmp_path), subject="sub-03",
            include_anatomical=True,
            suffix=["statmap", "trials", "mask"],
        )

    downloaded = [
        c.args[1] for c in mock_download_key.call_args_list
    ]
    assert t1w_key in downloaded
    assert t2w_key in downloaded
    assert mask_key in downloaded


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_freesurfer_pulled_even_with_ses_filter(
    mock_download_key, mock_list_objects, tmp_path,
):
    """Recon files lack BIDS entity tokens; a strict ``ses=`` filter
    would otherwise drop them. ``include_freesurfer`` pulls the
    recon unconditionally regardless of BIDS filters.
    """
    fs_key = "derivatives/freesurfer/sub-03/surf/lh.white"

    def list_side_effect(bucket, prefix):
        if prefix == "derivatives/freesurfer/sub-03/":
            return [{"Key": fs_key, "Size": 100}]
        return []

    mock_list_objects.side_effect = list_side_effect

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri(
            str(tmp_path), subject="sub-03",
            include_freesurfer=True, ses="01",
        )

    downloaded = [
        c.args[1] for c in mock_download_key.call_args_list
    ]
    assert fs_key in downloaded


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_ses_filter_narrows_downloads(
    mock_download_key, mock_list_objects, tmp_path,
):
    """``ses="04"`` keeps the requested session and the brain mask;
    other sessions and other subject-level summaries are excluded."""
    ses04 = (
        "derivatives/glmsingle-tedana/sub-03/ses-04/func/"
        "sub-03_ses-04_task-images_space-T1w_stat-effect_"
        "desc-SingletrialBetas_statmap.nii.gz"
    )
    ses05 = (
        "derivatives/glmsingle-tedana/sub-03/ses-05/func/"
        "sub-03_ses-05_task-images_space-T1w_stat-effect_"
        "desc-SingletrialBetas_statmap.nii.gz"
    )
    brain_mask = (
        "derivatives/glmsingle-tedana/sub-03/"
        "sub-03_task-images_space-T1w_"
        "stat-rsquare_desc-R2mean_statmap.nii.gz"
    )
    other_summary = (
        "derivatives/glmsingle-tedana/sub-03/"
        "sub-03_task-images_space-T1w_"
        "desc-Noiseceiling12rep_statmap.nii.gz"
    )

    def listing(_bucket, prefix):
        if prefix.endswith("glmsingle-tedana/sub-03/"):
            return [
                {"Key": ses04, "Size": 100},
                {"Key": ses05, "Size": 100},
                {"Key": brain_mask, "Size": 100},
                {"Key": other_summary, "Size": 100},
            ]
        return []

    mock_list_objects.side_effect = listing

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri(
            str(tmp_path), subject="sub-03", ses="04",
        )

    downloaded = [
        c.args[1] for c in mock_download_key.call_args_list
    ]
    assert ses04 in downloaded
    assert ses05 not in downloaded
    assert brain_mask in downloaded  # pinned by force_keys
    assert other_summary not in downloaded  # strict ses excludes


def _sessions_listing(prefix):
    """GLMsingle tree of sub-03 with ses-04, ses-05, the held-out ses-31
    and the subject-level brain mask; ROIs under their own prefix."""
    if prefix == "derivatives/glmsingle-tedana/sub-03/":
        return [
            {"Key": "derivatives/glmsingle-tedana/sub-03/"
                    f"ses-{ses}/func/sub-03_ses-{ses}_task-images_"
                    "space-T1w_stat-effect_desc-SingletrialBetas_"
                    "statmap.nii.gz", "Size": 100}
            for ses in ("04", "05", "31")
        ] + [{"Key": "derivatives/glmsingle-tedana/sub-03/"
                     "sub-03_task-images_space-T1w_"
                     "stat-rsquare_desc-R2mean_statmap.nii.gz",
              "Size": 100}]
    if prefix == "derivatives/rois/sub-03/":
        return [{"Key": "derivatives/rois/sub-03/"
                        "sub-03_space-T1w_desc-FFA1_mask.nii.gz",
                 "Size": 100}]
    return []


@pytest.mark.parametrize("ses", [
    "99", "ses-99", ["04", "ses-99"], ["averages", "99"],
], ids=["bare", "token", "with-existing", "with-averages"])
@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_unknown_session_raises_before_any_download(
    mock_download_key, mock_list_objects, tmp_path, ses,
):
    """The pinned brain mask and the ROIs match any ``ses=``; a session
    the subject does not have still raises, and nothing is fetched."""
    mock_list_objects.side_effect = lambda _bucket, prefix: (
        _sessions_listing(prefix))

    with pytest.raises(NoMatchingDataError) as caught:
        fetch_laion_fmri(str(tmp_path), subject="sub-03", ses=ses)

    assert str(caught.value) == (
        "No files of ses-99 for subject='sub-03' under "
        "s3://laion-fmri/derivatives/glmsingle-tedana/sub-03/. "
        "Available sessions: ses-04, ses-05."
    )
    mock_download_key.assert_not_called()


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_unknown_sessions_are_all_named(
    mock_download_key, mock_list_objects, tmp_path,
):
    mock_list_objects.side_effect = lambda _bucket, prefix: (
        _sessions_listing(prefix))

    with pytest.raises(NoMatchingDataError, match=(
        r"^No files of ses-98, ses-99 for subject='sub-03' "
    )):
        fetch_laion_fmri(str(tmp_path), subject="sub-03",
                         ses=["98", "04", "ses-99", "98"])


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_pinned_mask_alone_is_no_match(
    mock_download_key, mock_list_objects, tmp_path,
):
    """With ``ses=`` the brain mask is pinned; when it is the only file
    that "matches", the other filters matched nothing, as without
    ``ses=``."""
    mock_list_objects.side_effect = lambda _bucket, prefix: (
        _sessions_listing(prefix))

    with pytest.raises(NoMatchingDataError, match=(
        r"^No LAION-fMRI files matched subject='sub-03' with filters "
        r"\(ses='04', suffix='nosuchsuffix'\)"
    )):
        fetch_laion_fmri(str(tmp_path), subject="sub-03", ses="04",
                         suffix="nosuchsuffix")

    # A filter that matches the ROIs still downloads them and the mask.
    mock_download_key.reset_mock()
    fetch_laion_fmri(str(tmp_path), subject="sub-03", ses="04",
                     suffix="mask")
    downloaded = [c.args[1] for c in mock_download_key.call_args_list]
    assert any("desc-R2mean" in k for k in downloaded)
    assert any(k.startswith("derivatives/rois/") for k in downloaded)


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_known_and_held_out_sessions_list_the_tree_once(
    mock_download_key, mock_list_objects, tmp_path,
):
    """An existing session downloads as before; a held-out session is
    listed on the bucket, so it raises nothing and is not fetched."""
    mock_list_objects.side_effect = lambda _bucket, prefix: (
        _sessions_listing(prefix))

    fetch_laion_fmri(str(tmp_path), subject="sub-03", ses=["04", "31"])

    listed = [c.args[1] for c in mock_list_objects.call_args_list]
    assert listed.count("derivatives/glmsingle-tedana/sub-03/") == 1
    downloaded = [c.args[1] for c in mock_download_key.call_args_list]
    assert [k for k in downloaded if "/ses-" in k] == [
        "derivatives/glmsingle-tedana/sub-03/ses-04/func/sub-03_ses-04_"
        "task-images_space-T1w_stat-effect_desc-SingletrialBetas_"
        "statmap.nii.gz"
    ]
    assert ("derivatives/glmsingle-tedana/sub-03/sub-03_task-images_"
            "space-T1w_stat-rsquare_desc-R2mean_statmap.nii.gz"
            in downloaded)
    assert ("derivatives/rois/sub-03/sub-03_space-T1w_desc-FFA1_"
            "mask.nii.gz" in downloaded)


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_ses_averages_keeps_all_subject_level(
    mock_download_key, mock_list_objects, tmp_path,
):
    """``ses="averages"`` keeps every subject-level file."""
    brain_mask = (
        "derivatives/glmsingle-tedana/sub-03/"
        "sub-03_task-images_space-T1w_"
        "stat-rsquare_desc-R2mean_statmap.nii.gz"
    )
    other_summary = (
        "derivatives/glmsingle-tedana/sub-03/"
        "sub-03_task-images_space-T1w_"
        "desc-Noiseceiling12rep_statmap.nii.gz"
    )
    ses04 = (
        "derivatives/glmsingle-tedana/sub-03/ses-04/func/"
        "sub-03_ses-04_task-images_space-T1w_stat-effect_"
        "desc-SingletrialBetas_statmap.nii.gz"
    )

    def listing(_bucket, prefix):
        if prefix.endswith("glmsingle-tedana/sub-03/"):
            return [
                {"Key": ses04, "Size": 100},
                {"Key": brain_mask, "Size": 100},
                {"Key": other_summary, "Size": 100},
            ]
        return []

    mock_list_objects.side_effect = listing

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri(
            str(tmp_path), subject="sub-03", ses="averages",
        )

    downloaded = [
        c.args[1] for c in mock_download_key.call_args_list
    ]
    assert brain_mask in downloaded
    assert other_summary in downloaded
    assert ses04 not in downloaded  # session files excluded


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_raises_when_no_match(
    mock_download_key, mock_list_objects, tmp_path,
):
    """An empty match exits through a package error."""
    mock_list_objects.return_value = []

    with pytest.raises(NoMatchingDataError, match="No LAION-fMRI files"):
        fetch_laion_fmri(str(tmp_path), subject="sub-03")


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_local_cache_does_not_mask_empty_source(
    mock_download_key, mock_list_objects, tmp_path,
):
    mock_list_objects.return_value = []

    for prefix in (
        "derivatives/rois/sub-03",
        "derivatives/glmsingle-tedana/sub-03",
    ):
        d = tmp_path / prefix
        d.mkdir(parents=True)
        (d / "existing.txt").write_text("hi")

    with pytest.raises(NoMatchingDataError):
        fetch_laion_fmri(str(tmp_path), subject="sub-03")


# ── size-aware skip (resume support) ────────────────────────────


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_skips_already_complete_file(
    mock_download_key, mock_list_objects, tmp_path,
):
    """A local file matching the S3 size is not re-downloaded."""
    key = (
        "derivatives/glmsingle-tedana/sub-03/"
        "sub-03_task-images_space-T1w_"
        "stat-rsquare_desc-R2mean_statmap.nii.gz"
    )
    local = tmp_path / key
    local.parent.mkdir(parents=True)
    local.write_bytes(b"x" * 42)

    def listing(_bucket, prefix):
        if prefix.endswith("glmsingle-tedana/sub-03/"):
            return [{"Key": key, "Size": 42}]
        return []

    mock_list_objects.side_effect = listing

    fetch_laion_fmri(str(tmp_path), subject="sub-03")

    keys_called = [
        c.args[1] for c in mock_download_key.call_args_list
    ]
    assert key not in keys_called  # skipped


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_redownloads_when_size_mismatch(
    mock_download_key, mock_list_objects, tmp_path,
):
    """A local file with wrong size is re-downloaded."""
    key = (
        "derivatives/glmsingle-tedana/sub-03/"
        "sub-03_task-images_space-T1w_"
        "stat-rsquare_desc-R2mean_statmap.nii.gz"
    )
    local = tmp_path / key
    local.parent.mkdir(parents=True)
    local.write_bytes(b"x" * 10)  # too short

    def listing(_bucket, prefix):
        if prefix.endswith("glmsingle-tedana/sub-03/"):
            return [{"Key": key, "Size": 100}]
        return []

    mock_list_objects.side_effect = listing

    fetch_laion_fmri(str(tmp_path), subject="sub-03")

    keys_called = [
        c.args[1] for c in mock_download_key.call_args_list
    ]
    assert key in keys_called  # re-downloaded


# ── BIDS-compliant local rename ─────────────────────────────────


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_local_path_is_bidsified(
    mock_download_key, mock_list_objects, tmp_path,
):
    """Hyphenated S3 label values land at a BIDS-clean local path.

    The bucket ships ``label-FFA-1`` (BIDS-non-conformant). The
    download wrapper must rewrite the destination to
    ``label-FFA1`` while leaving the S3 key argument verbatim.
    """
    hyphenated_key = (
        "derivatives/rois/sub-03/face/"
        "sub-03_space-T1w_res-1pt8_label-FFA-1_mask.nii.gz"
    )

    def listing(_bucket, prefix):
        if prefix.endswith("derivatives/rois/sub-03/"):
            return [{"Key": hyphenated_key, "Size": 1}]
        return []

    mock_list_objects.side_effect = listing

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri(str(tmp_path), subject="sub-03")

    # find the call that downloaded the ROI key
    roi_calls = [
        c for c in mock_download_key.call_args_list
        if c.args[1] == hyphenated_key
    ]
    assert len(roi_calls) == 1, (
        f"Expected one ROI download, got {roi_calls}"
    )
    dest = str(roi_calls[0].args[2])

    # S3 key was passed verbatim
    assert roi_calls[0].args[1] == hyphenated_key
    # Local destination is bidsified
    assert "label-FFA1" in dest
    assert "label-FFA-1" not in dest


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_local_path_unchanged_when_label_value_is_clean(
    mock_download_key, mock_list_objects, tmp_path,
):
    """A label value without hyphens must not be touched."""
    clean_key = (
        "derivatives/rois/sub-03/face/"
        "sub-03_space-T1w_res-1pt8_label-OFA_mask.nii.gz"
    )

    def listing(_bucket, prefix):
        if prefix.endswith("derivatives/rois/sub-03/"):
            return [{"Key": clean_key, "Size": 1}]
        return []

    mock_list_objects.side_effect = listing

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri(str(tmp_path), subject="sub-03")

    roi_calls = [
        c for c in mock_download_key.call_args_list
        if c.args[1] == clean_key
    ]
    assert len(roi_calls) == 1
    dest = str(roi_calls[0].args[2])
    assert "label-OFA" in dest


# ── ROI prefix ignores the ses filter ───────────────────────────


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_rois_pulled_even_with_ses_filter(
    mock_download_key, mock_list_objects, tmp_path,
):
    """ROIs are subject-level (no ses entity); the strict ses filter
    must not drop them when the caller asks for a specific session."""
    roi_key = (
        "derivatives/rois/sub-03/face/"
        "sub-03_space-T1w_res-1pt8_label-FFA1_mask.nii.gz"
    )

    def listing(_bucket, prefix):
        if prefix.endswith("derivatives/rois/sub-03/"):
            return [{"Key": roi_key, "Size": 1}]
        return []

    mock_list_objects.side_effect = listing

    with warnings.catch_warnings(record=True) as record:
        warnings.simplefilter("always")
        fetch_laion_fmri(
            str(tmp_path), subject="sub-03", ses="ses-01",
        )

    # The ROI file was downloaded even though ses was specified.
    keys = [c.args[1] for c in mock_download_key.call_args_list]
    assert roi_key in keys

    # No "no objects matching" warning for the ROI prefix.
    relevant = [
        w for w in record
        if "derivatives/rois/sub-03" in str(w.message)
    ]
    assert relevant == []


# ── n_jobs (parallel downloads) ─────────────────────────────────


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_n_jobs_downloads_all_keys(
    mock_download_key, mock_list_objects, tmp_path,
):
    """With n_jobs > 1, every matching key is still downloaded."""
    keys = [
        f"derivatives/glmsingle-tedana/sub-03/file-{i}.bin"
        for i in range(8)
    ]

    def listing(_bucket, prefix):
        if prefix.endswith("glmsingle-tedana/sub-03/"):
            return [{"Key": k, "Size": 1} for k in keys]
        return []

    mock_list_objects.side_effect = listing

    fetch_laion_fmri(str(tmp_path), subject="sub-03", n_jobs=4)

    called = {
        c.args[1] for c in mock_download_key.call_args_list
    }
    for k in keys:
        assert k in called


# ── held-out session exclusion ──────────────────────────────────


@pytest.mark.parametrize(
    "ses_token", ["ses-31", "ses-32", "ses-33", "ses-34"],
)
def test_is_held_out_true_for_protected_session_keys(ses_token):
    key = (
        f"derivatives/glmsingle-tedana/sub-01/{ses_token}/func/"
        f"sub-01_{ses_token}_task-images_desc-singletrial_"
        "stat-effect_statmap.nii.gz"
    )
    assert _is_held_out(key) is True


@pytest.mark.parametrize(
    "ses_token", ["ses-01", "ses-30", "ses-35"],
)
def test_is_held_out_false_for_public_session_keys(ses_token):
    key = (
        f"derivatives/glmsingle-tedana/sub-01/{ses_token}/func/"
        f"sub-01_{ses_token}_task-images_desc-singletrial_"
        "stat-effect_statmap.nii.gz"
    )
    assert _is_held_out(key) is False


@pytest.mark.parametrize("suffix", [
    "_hemi-L_space-fsnative_contrast-objectVsScrambled_stat-z_"
    "statmap.func.gii",
    ".json",
])
def test_is_held_out_exempts_object_localizer_in_ses31(suffix):
    """``task-oloc`` was acquired in the held-out ses-31 but its derived
    statistics are released; the exemption is keyed on the task entity."""
    key = (
        "derivatives/localizers/sub-03/ses-31/func/"
        f"sub-03_ses-31_task-oloc{suffix}"
    )
    assert _is_held_out(key) is False


def test_is_held_out_keeps_ses31_files_without_exempt_task():
    """The exemption never reaches image-viewing BOLD or task-less files."""
    bold = (
        "derivatives/glmsingle-tedana/sub-03/ses-31/func/"
        "sub-03_ses-31_task-images_desc-singletrial_stat-effect_"
        "statmap.nii.gz"
    )
    anat = "sub-03/ses-31/anat/sub-03_ses-31_T1w.nii.gz"
    assert _is_held_out(bold) is True
    assert _is_held_out(anat) is True


def test_is_held_out_exemption_limited_to_localizer_derivatives():
    """Raw and preprocessed ses-31 oLoc files are not released; only the
    localizer derivatives are."""
    raw = (
        "sub-03/ses-31/func/"
        "sub-03_ses-31_task-oloc_run-01_echo-1_part-mag_bold.nii.gz"
    )
    preproc = (
        "derivatives/tedana/sub-03/ses-31/func/"
        "sub-03_ses-31_task-oloc_run-01_space-T1w_desc-optcom_bold.nii.gz"
    )
    assert _is_held_out(raw) is True
    assert _is_held_out(preproc) is True


def test_is_held_out_false_for_subject_level_key():
    """Subject-level files (no ses entity) are never held out."""
    key = (
        "derivatives/glmsingle-tedana/sub-01/"
        "sub-01_task-images_space-T1w_"
        "stat-rsquare_desc-R2mean_statmap.nii.gz"
    )
    assert _is_held_out(key) is False


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_excludes_held_out_keys_with_no_filter(
    mock_download_key, mock_list_objects, tmp_path,
):
    """Default download must not request keys under HELD_OUT_SESSIONS,
    even when the listing happens to include them."""
    public = (
        "derivatives/glmsingle-tedana/sub-01/ses-01/func/"
        "sub-01_ses-01_task-images_desc-singletrial_"
        "stat-effect_statmap.nii.gz"
    )
    held_out = (
        "derivatives/glmsingle-tedana/sub-01/ses-31/func/"
        "sub-01_ses-31_task-images_desc-singletrial_"
        "stat-effect_statmap.nii.gz"
    )

    def listing(_bucket, prefix):
        if prefix.endswith("glmsingle-tedana/sub-01/"):
            return [
                {"Key": public, "Size": 100},
                {"Key": held_out, "Size": 100},
            ]
        return []

    mock_list_objects.side_effect = listing

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri(str(tmp_path), subject="sub-01")

    downloaded = [c.args[1] for c in mock_download_key.call_args_list]
    assert public in downloaded
    assert held_out not in downloaded


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_excludes_held_out_when_explicitly_named_in_ses(
    mock_download_key, mock_list_objects, tmp_path,
):
    """Even when a caller names a held-out session via ``ses=``,
    the package refuses to request it -- the bucket would 403 anyway."""
    held_out = (
        "derivatives/glmsingle-tedana/sub-01/ses-31/func/"
        "sub-01_ses-31_task-images_desc-singletrial_"
        "stat-effect_statmap.nii.gz"
    )

    def listing(_bucket, prefix):
        if prefix.endswith("glmsingle-tedana/sub-01/"):
            return [{"Key": held_out, "Size": 100}]
        return []

    mock_list_objects.side_effect = listing

    with pytest.raises(NoMatchingDataError):
        fetch_laion_fmri(str(tmp_path), subject="sub-01", ses="31")
    downloaded = [c.args[1] for c in mock_download_key.call_args_list]
    assert held_out not in downloaded


# ── AccessDenied warn-skip ──────────────────────────────────────


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_warns_and_continues_on_access_denied(
    mock_download_key, mock_list_objects, tmp_path,
):
    """An AccessDenied on one key emits a warning and the rest still
    download -- the legacy behavior was to crash the whole batch."""
    key_403 = (
        "derivatives/glmsingle-tedana/sub-01/ses-29/func/protected.bin"
    )
    key_ok = (
        "derivatives/glmsingle-tedana/sub-01/ses-29/func/public.bin"
    )

    def listing(_bucket, prefix):
        if prefix.endswith("glmsingle-tedana/sub-01/"):
            return [
                {"Key": key_403, "Size": 100},
                {"Key": key_ok, "Size": 100},
            ]
        return []

    mock_list_objects.side_effect = listing

    def cp(_bucket, key, _dest):
        if key == key_403:
            raise subprocess.CalledProcessError(
                returncode=1, cmd=["aws", "s3", "cp"],
                stderr=(
                    "fatal error: An error occurred (AccessDenied) "
                    "when calling the GetObject operation: Access Denied"
                ),
            )
    mock_download_key.side_effect = cp

    with pytest.warns(UserWarning, match="Access denied"):
        fetch_laion_fmri(str(tmp_path), subject="sub-01")

    attempted = [c.args[1] for c in mock_download_key.call_args_list]
    assert key_403 in attempted  # we tried
    assert key_ok in attempted   # and continued past the 403


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_reraises_non_access_denied_errors(
    mock_download_key, mock_list_objects, tmp_path,
):
    """A non-AccessDenied subprocess failure must not be swallowed."""
    key = "derivatives/glmsingle-tedana/sub-01/ses-29/func/x.bin"

    def listing(_bucket, prefix):
        if prefix.endswith("glmsingle-tedana/sub-01/"):
            return [{"Key": key, "Size": 100}]
        return []

    mock_list_objects.side_effect = listing
    mock_download_key.side_effect = subprocess.CalledProcessError(
        returncode=2, cmd=["aws", "s3", "cp"],
        stderr="fatal error: connection timed out",
    )

    with pytest.raises(subprocess.CalledProcessError):
        fetch_laion_fmri(str(tmp_path), subject="sub-01")


# ── raw BIDS fetch ──────────────────────────────────────────────


RAW_BOLD_KEY = (
    "sub-03/ses-01/func/"
    "sub-03_ses-01_task-images_run-01_echo-1_part-mag_bold.nii.gz"
)
RAW_BOLD_JSON_KEY = (
    "sub-03/ses-01/func/"
    "sub-03_ses-01_task-images_run-01_echo-1_part-mag_bold.json"
)
RAW_EVENTS_KEY = (
    "sub-03/ses-01/func/"
    "sub-03_ses-01_task-images_run-01_events.tsv"
)
RAW_HELD_OUT_KEY = (
    "sub-03/ses-31/func/"
    "sub-03_ses-31_task-images_run-01_echo-1_part-mag_bold.nii.gz"
)
RAW_ECHO2_KEY = (
    "sub-03/ses-01/func/"
    "sub-03_ses-01_task-images_run-01_echo-2_part-mag_bold.nii.gz"
)
RAW_RUN2_KEY = (
    "sub-03/ses-01/func/"
    "sub-03_ses-01_task-images_run-02_echo-1_part-mag_bold.nii.gz"
)
RAW_PHASE_KEY = (
    "sub-03/ses-01/func/"
    "sub-03_ses-01_task-images_run-01_echo-1_part-phase_bold.nii.gz"
)


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_lists_raw_when_include_set(
    mock_download_key, mock_list_objects, tmp_path,
):
    """``include_raw=True`` lists the per-subject raw BIDS prefix."""
    mock_list_objects.return_value = []

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri(
            str(tmp_path), subject="sub-03", include_raw=True,
        )

    listed = [c.args[1] for c in mock_list_objects.call_args_list]
    assert "sub-03/" in listed


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_skips_raw_by_default(
    mock_download_key, mock_list_objects, tmp_path,
):
    """Without ``include_raw`` the raw BIDS prefix is not touched."""
    mock_list_objects.return_value = []

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with pytest.raises(NoMatchingDataError):
            fetch_laion_fmri(str(tmp_path), subject="sub-03")

    listed = [c.args[1] for c in mock_list_objects.call_args_list]
    assert "sub-03/" not in listed


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_laion_fmri_raw_downloads_root_metadata(
    mock_download_key, mock_list_objects, tmp_path,
):
    """``fetch_laion_fmri_raw`` still pulls dataset-level manifests."""
    mock_list_objects.return_value = []

    with pytest.raises(NoMatchingDataError):
        fetch_laion_fmri_raw(str(tmp_path), subject="sub-03")

    keys = [c.args[1] for c in mock_download_key.call_args_list]
    for expected in (
        "dataset_description.json",
        "participants.tsv",
        "participants.json",
        "README",
    ):
        assert expected in keys


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_laion_fmri_raw_lists_raw_prefix_only(
    mock_download_key, mock_list_objects, tmp_path,
):
    """Raw-only fetch touches ``sub-XX/`` and no derivative tree."""
    mock_list_objects.return_value = []

    with pytest.raises(NoMatchingDataError):
        fetch_laion_fmri_raw(str(tmp_path), subject="sub-03")

    listed = [c.args[1] for c in mock_list_objects.call_args_list]
    assert "sub-03/" in listed
    for deriv_prefix in (
        "derivatives/glmsingle-tedana/sub-03/",
        "derivatives/rois/sub-03/",
        "derivatives/freesurfer/sub-03/",
        "derivatives/anatomical/sub-03/",
    ):
        assert deriv_prefix not in listed


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_raw_respects_run_filter(
    mock_download_key, mock_list_objects, tmp_path,
):
    """A ``run="01"`` filter drops other-run raw files."""
    def listing(_bucket, prefix):
        if prefix == "sub-03/":
            return [
                {"Key": RAW_BOLD_KEY, "Size": 100},
                {"Key": RAW_RUN2_KEY, "Size": 100},
            ]
        return []

    mock_list_objects.side_effect = listing

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri_raw(
            str(tmp_path), subject="sub-03", run="01",
        )

    downloaded = [c.args[1] for c in mock_download_key.call_args_list]
    assert RAW_BOLD_KEY in downloaded
    assert RAW_RUN2_KEY not in downloaded


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_raw_respects_echo_filter(
    mock_download_key, mock_list_objects, tmp_path,
):
    """An ``echo="1"`` filter drops other-echo raw files."""
    def listing(_bucket, prefix):
        if prefix == "sub-03/":
            return [
                {"Key": RAW_BOLD_KEY, "Size": 100},
                {"Key": RAW_ECHO2_KEY, "Size": 100},
            ]
        return []

    mock_list_objects.side_effect = listing

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri_raw(
            str(tmp_path), subject="sub-03", echo="1",
        )

    downloaded = [c.args[1] for c in mock_download_key.call_args_list]
    assert RAW_BOLD_KEY in downloaded
    assert RAW_ECHO2_KEY not in downloaded


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_raw_respects_part_filter(
    mock_download_key, mock_list_objects, tmp_path,
):
    """A ``part="mag"`` filter drops phase-encoded companion files."""
    def listing(_bucket, prefix):
        if prefix == "sub-03/":
            return [
                {"Key": RAW_BOLD_KEY, "Size": 100},
                {"Key": RAW_PHASE_KEY, "Size": 100},
            ]
        return []

    mock_list_objects.side_effect = listing

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri_raw(
            str(tmp_path), subject="sub-03", part="mag",
        )

    downloaded = [c.args[1] for c in mock_download_key.call_args_list]
    assert RAW_BOLD_KEY in downloaded
    assert RAW_PHASE_KEY not in downloaded


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_raw_pulls_events_tsv_with_suffix_filter(
    mock_download_key, mock_list_objects, tmp_path,
):
    """``suffix="events"`` pulls the per-run events TSV, skips bold."""
    def listing(_bucket, prefix):
        if prefix == "sub-03/":
            return [
                {"Key": RAW_BOLD_KEY, "Size": 100},
                {"Key": RAW_EVENTS_KEY, "Size": 100},
            ]
        return []

    mock_list_objects.side_effect = listing

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri_raw(
            str(tmp_path), subject="sub-03", suffix="events",
        )

    downloaded = [c.args[1] for c in mock_download_key.call_args_list]
    assert RAW_EVENTS_KEY in downloaded
    assert RAW_BOLD_KEY not in downloaded


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_raw_pulls_json_sidecar_alongside_bold(
    mock_download_key, mock_list_objects, tmp_path,
):
    """A ``suffix=bold`` + ``extension=nii.gz`` filter keeps the
    JSON sidecar so the BIDS metadata travels with the data file.
    """
    def listing(_bucket, prefix):
        if prefix == "sub-03/":
            return [
                {"Key": RAW_BOLD_KEY, "Size": 100},
                {"Key": RAW_BOLD_JSON_KEY, "Size": 100},
            ]
        return []

    mock_list_objects.side_effect = listing

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri_raw(
            str(tmp_path), subject="sub-03",
            suffix="bold", extension="nii.gz",
        )

    downloaded = [c.args[1] for c in mock_download_key.call_args_list]
    assert RAW_BOLD_KEY in downloaded
    assert RAW_BOLD_JSON_KEY in downloaded


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_raw_excludes_held_out_ses31_keys(
    mock_download_key, mock_list_objects, tmp_path,
):
    """Held-out sessions are excluded from the raw walk too."""
    def listing(_bucket, prefix):
        if prefix == "sub-03/":
            return [
                {"Key": RAW_BOLD_KEY, "Size": 100},
                {"Key": RAW_HELD_OUT_KEY, "Size": 100},
            ]
        return []

    mock_list_objects.side_effect = listing

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri_raw(str(tmp_path), subject="sub-03")

    downloaded = [c.args[1] for c in mock_download_key.call_args_list]
    assert RAW_BOLD_KEY in downloaded
    assert RAW_HELD_OUT_KEY not in downloaded


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_raw_bold_extension_filter_excludes_events(
    mock_download_key, mock_list_objects, tmp_path,
):
    """``extension="nii.gz"`` drops the events TSV cleanly."""
    def listing(_bucket, prefix):
        if prefix == "sub-03/":
            return [
                {"Key": RAW_BOLD_KEY, "Size": 100},
                {"Key": RAW_EVENTS_KEY, "Size": 100},
            ]
        return []

    mock_list_objects.side_effect = listing

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fetch_laion_fmri_raw(
            str(tmp_path), subject="sub-03", extension="nii.gz",
        )

    downloaded = [c.args[1] for c in mock_download_key.call_args_list]
    assert RAW_BOLD_KEY in downloaded
    assert RAW_EVENTS_KEY not in downloaded


@patch("laion_fmri._laion_fmri_fetch.list_prefix_objects")
@patch("laion_fmri._laion_fmri_fetch.download_key")
def test_fetch_laion_fmri_raw_no_match_raises(
    mock_download_key, mock_list_objects, tmp_path,
):
    """Empty raw listing raises the package error."""
    mock_list_objects.return_value = []

    with pytest.raises(NoMatchingDataError, match="No LAION-fMRI"):
        fetch_laion_fmri_raw(str(tmp_path), subject="sub-03")


# ── Nothing is downloaded twice ─────────────────────────────────


def _fake_bucket(tree):
    """``list_prefix_objects`` and ``download_key`` stand-ins over
    ``tree`` ({key: size}); downloads write files of the listed size,
    so the local-size check sees them as complete."""
    def list_objects(bucket, prefix):
        return [{"Key": k, "Size": n} for k, n in tree.items()
                if k.startswith(prefix)]

    def download(bucket, key, local):
        local = Path(local)
        local.parent.mkdir(parents=True, exist_ok=True)
        size = tree.get(key, 1)
        local.write_bytes(b"x" * size)
        return local

    return list_objects, download


def test_dataset_level_files_are_skipped_when_complete(tmp_path):
    """A complete local copy is kept; a wrong-sized one is refetched."""
    (tmp_path / "README").write_bytes(b"x")              # size matches
    (tmp_path / "participants.tsv").write_bytes(b"xx")   # stale
    with patch("laion_fmri._laion_fmri_fetch.download_key") as dl, \
            patch("laion_fmri._laion_fmri_fetch.list_prefix_objects",
                  return_value=[]):
        with pytest.raises(NoMatchingDataError):
            fetch_laion_fmri_raw(str(tmp_path), subject="sub-03")
    fetched = sorted(c.args[1] for c in dl.call_args_list)
    assert fetched == [
        "dataset_description.json", "participants.json", "participants.tsv",
    ]


def test_download_then_download_mapping_fetches_each_file_once(tmp_path):
    """The derivative trees both entry points pull, and the
    dataset-level files, come down once across the two calls."""
    tree = {
        "derivatives/glmsingle-tedana/sub-03/"
        "sub-03_ses-01_desc-betas_statmap.h5": 7,
        "derivatives/rois/sub-03/face/"
        "sub-03_space-T1w_res-1pt8_label-FFA-1_mask.nii.gz": 3,
        "derivatives/localizers/sub-03/ses-4BarScreenfLoc/func/"
        "sub-03_ses-4BarScreenfLoc_space-T1w_res-1pt5_"
        "desc-fitted_mask.nii.gz": 4,
        "derivatives/retinotopy/sub-03/func/"
        "sub-03_paradigm-best_space-T1w_res-1pt8_param-ecc_"
        "model-dnhrf_statmap.nii.gz": 5,
    }
    list_objects, download = _fake_bucket(tree)
    with patch("laion_fmri._laion_fmri_fetch.list_prefix_objects",
               side_effect=list_objects), \
            patch("laion_fmri._laion_fmri_fetch.download_key",
                  side_effect=download) as dl:
        fetch_laion_fmri(
            str(tmp_path), subject="sub-03",
            include_localizers=True, include_retinotopy=True,
        )
        first = [c.args[1] for c in dl.call_args_list]
        dl.reset_mock()
        fetch_mapping(str(tmp_path), subject="sub-03")
        second = [c.args[1] for c in dl.call_args_list]

    assert sorted(first) == sorted(
        list(tree) + ["dataset_description.json", "participants.tsv",
                      "participants.json", "README"]
    )
    assert second == []
