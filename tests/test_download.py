import hashlib
import warnings
from unittest.mock import call, patch

import pytest

from laion_fmri._constants import LICENSE_AGREEMENT_TEXT
from laion_fmri._errors import LicenseNotAcceptedError, SubjectNotFoundError
from laion_fmri.download import (
    _check_license_accepted,
    _prompt_stimulus_form,
    _write_license_marker,
    accept_license,
    accept_licenses,
    download,
    download_captions,
    download_embeddings,
    download_labels,
    download_mapping,
    download_raw,
    download_segmentations,
)


@pytest.fixture(autouse=True)
def stub_bucket_root(monkeypatch):
    """Keep the dataset-level listing of the fetchers off the network."""
    monkeypatch.setattr(
        "laion_fmri._laion_fmri_fetch.list_top_level_objects",
        lambda bucket, prefix: [],
    )


@pytest.fixture(autouse=True)
def reset_data_dir_drift_tracker(monkeypatch):
    """Reset the cross-call data_dir tracker before every test."""
    monkeypatch.setattr(
        "laion_fmri.download._LAST_DATA_DIR", None, raising=False,
    )


@pytest.fixture
def configured_env(tmp_path, monkeypatch):
    """A configured data dir with the CC0 license pre-accepted."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    meta_dir = data_dir / ".laion_fmri"
    meta_dir.mkdir()
    (meta_dir / "license_accepted").touch()

    config_home = tmp_path / "config_home"
    config_home.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))

    from laion_fmri.config import dataset_initialize
    dataset_initialize(str(data_dir))
    return data_dir


@pytest.fixture
def configured_env_no_license(tmp_path, monkeypatch):
    """A configured data dir WITHOUT license acceptance."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / ".laion_fmri").mkdir()

    config_home = tmp_path / "config_home"
    config_home.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))

    from laion_fmri.config import dataset_initialize
    dataset_initialize(str(data_dir))
    return data_dir


# ── subject argument handling ──────────────────────────────────


def test_download_rejects_non_string_subject(configured_env):
    with pytest.raises(TypeError):
        download(subject=1)


def test_download_rejects_empty_subject(configured_env):
    with pytest.raises(SubjectNotFoundError):
        download(subject="")


# fetch_laion_fmri no longer accepts an ``include_stimuli`` flag —
# stimuli are downloaded via the access service in a separate call.
DEFAULT_FETCH_KWARGS = dict(
    ses=None, task=None, space=None, desc=None, stat=None,
    suffix=None, extension=None, n_jobs=1,
    include_freesurfer=False, include_anatomical=False,
    include_raw=False,
    include_localizers=False, include_retinotopy=False,
)


def test_download_dispatches_to_laion_fmri_for_string_subject(configured_env):
    with patch("laion_fmri.download.fetch_laion_fmri") as mock_fetch:
        download(subject="sub-01")
    mock_fetch.assert_called_once_with(
        str(configured_env), subject="sub-01", **DEFAULT_FETCH_KWARGS,
    )


def test_download_dispatches_for_bare_value_subject(configured_env):
    with patch("laion_fmri.download.fetch_laion_fmri") as mock_fetch:
        download(subject="01")
    mock_fetch.assert_called_once_with(
        str(configured_env), subject="sub-01", **DEFAULT_FETCH_KWARGS,
    )


def test_download_dispatches_for_all_subjects(configured_env):
    with patch("laion_fmri.download.fetch_laion_fmri") as mock_fetch, patch(
        "laion_fmri.download.get_subjects", return_value=["sub-01", "sub-03"],
    ):
        download(subject="all")
    mock_fetch.assert_has_calls(
        [
            call(str(configured_env), subject=sub_id, **DEFAULT_FETCH_KWARGS)
            for sub_id in ("sub-01", "sub-03")
        ],
        any_order=False,
    )
    assert mock_fetch.call_count == 2


def test_download_all_is_the_main_experiment(configured_env):
    with patch("laion_fmri.download.fetch_laion_fmri") as mock_fetch:
        download(subject="all")
    assert [c.kwargs["subject"] for c in mock_fetch.call_args_list] == [
        "sub-01", "sub-03", "sub-05", "sub-06", "sub-07",
    ]


@pytest.mark.parametrize("subject", ["sub-04", "08"])
def test_download_points_mapping_only_subjects_to_download_mapping(
    configured_env, subject,
):
    with patch("laion_fmri.download.fetch_laion_fmri") as mock_fetch:
        with pytest.raises(SubjectNotFoundError, match="download_mapping"):
            download(subject=subject)
    mock_fetch.assert_not_called()


def test_download_rejects_unknown_subject(configured_env):
    with pytest.raises(SubjectNotFoundError, match="main"):
        download(subject="sub-02")


def test_download_passes_bids_entity_filters(configured_env):
    with patch("laion_fmri.download.fetch_laion_fmri") as mock_fetch:
        download(
            subject="sub-01",
            ses="04",
            task="images",
            desc="singletrial",
            stat="effect",
            extension="nii.gz",
        )
    kwargs = mock_fetch.call_args.kwargs
    assert kwargs["ses"] == "04"
    assert kwargs["task"] == "images"
    assert kwargs["desc"] == "singletrial"
    assert kwargs["stat"] == "effect"
    assert kwargs["extension"] == "nii.gz"


# ── include_stimuli routes through the access service ─────────


def test_download_include_stimuli_calls_access_service(configured_env):
    """``include_stimuli=True`` triggers ``download_stimuli`` after the
    fMRI fetch. ``fetch_laion_fmri`` itself no longer knows about
    ``include_stimuli``."""
    with patch("laion_fmri.download.fetch_laion_fmri") as mock_fetch, patch(
        "laion_fmri.download.download_stimuli"
    ) as mock_stim:
        download(subject="sub-01", include_stimuli=True)

    mock_fetch.assert_called_once()
    assert "include_stimuli" not in mock_fetch.call_args.kwargs
    mock_stim.assert_called_once_with(data_dir=str(configured_env))


def test_download_without_stimuli_does_not_call_access_service(configured_env):
    with patch("laion_fmri.download.fetch_laion_fmri"), patch(
        "laion_fmri.download.download_stimuli"
    ) as mock_stim:
        download(subject="sub-01")
    mock_stim.assert_not_called()


# ── include_freesurfer forwards to fetch_laion_fmri ────────────


def test_download_passes_include_freesurfer_to_fetch(configured_env):
    """``include_freesurfer=True`` flows through to the per-subject
    fetch call so the recon prefix gets pulled.
    """
    with patch("laion_fmri.download.fetch_laion_fmri") as mock_fetch:
        download(subject="sub-01", include_freesurfer=True)
    kwargs = mock_fetch.call_args.kwargs
    assert kwargs["include_freesurfer"] is True


def test_download_include_freesurfer_default_false(configured_env):
    """Default is to skip the recon -- it's hundreds of MB per subject."""
    with patch("laion_fmri.download.fetch_laion_fmri") as mock_fetch:
        download(subject="sub-01")
    kwargs = mock_fetch.call_args.kwargs
    assert kwargs.get("include_freesurfer", False) is False


# ── include_anatomical forwards to fetch_laion_fmri ────────────


def test_download_passes_include_anatomical_to_fetch(configured_env):
    """``include_anatomical=True`` flows through to the per-subject
    fetch call so the anat prefix gets pulled.
    """
    with patch("laion_fmri.download.fetch_laion_fmri") as mock_fetch:
        download(subject="sub-01", include_anatomical=True)
    kwargs = mock_fetch.call_args.kwargs
    assert kwargs["include_anatomical"] is True


def test_download_include_anatomical_default_false(configured_env):
    """Default skips the anat tree -- it's tens of MB per subject."""
    with patch("laion_fmri.download.fetch_laion_fmri") as mock_fetch:
        download(subject="sub-01")
    kwargs = mock_fetch.call_args.kwargs
    assert kwargs.get("include_anatomical", False) is False


# ── include_raw forwards to fetch_laion_fmri ───────────────────


def test_download_passes_include_raw_to_fetch(configured_env):
    """``include_raw=True`` flows through so the raw BIDS prefix is pulled."""
    with patch("laion_fmri.download.fetch_laion_fmri") as mock_fetch:
        download(subject="sub-01", include_raw=True)
    kwargs = mock_fetch.call_args.kwargs
    assert kwargs["include_raw"] is True


def test_download_include_raw_default_false(configured_env):
    """Default skips raw BIDS -- it's hundreds of GB across the dataset."""
    with patch("laion_fmri.download.fetch_laion_fmri") as mock_fetch:
        download(subject="sub-01")
    kwargs = mock_fetch.call_args.kwargs
    assert kwargs.get("include_raw", False) is False


# ── download_raw (raw-only entry point) ────────────────────────


def test_download_raw_dispatches_to_fetch_raw(configured_env):
    """``download_raw`` calls ``fetch_laion_fmri_raw`` and skips the
    derivative-tree walk entirely."""
    with patch(
        "laion_fmri.download.fetch_laion_fmri_raw",
    ) as mock_raw, patch(
        "laion_fmri.download.fetch_laion_fmri",
    ) as mock_deriv:
        download_raw(subject="sub-01")
    mock_raw.assert_called_once()
    mock_deriv.assert_not_called()


def test_download_raw_normalizes_bare_value_subject(configured_env):
    """``download_raw("01")`` normalizes to the full BIDS ID."""
    with patch(
        "laion_fmri.download.fetch_laion_fmri_raw",
    ) as mock_raw:
        download_raw(subject="01")
    kwargs = mock_raw.call_args.kwargs
    assert kwargs["subject"] == "sub-01"


def test_download_raw_subject_all_iterates_get_subjects(configured_env):
    """``subject="all"`` fans out to every subject discovered."""
    with patch(
        "laion_fmri.download.fetch_laion_fmri_raw",
    ) as mock_raw, patch(
        "laion_fmri.download.get_subjects",
        return_value=["sub-01", "sub-03"],
    ):
        download_raw(subject="all")
    called_subjects = [
        c.kwargs["subject"] for c in mock_raw.call_args_list
    ]
    assert called_subjects == ["sub-01", "sub-03"]


def test_download_raw_points_mapping_only_subjects_to_download_mapping(
    configured_env,
):
    with pytest.raises(SubjectNotFoundError, match="download_mapping"):
        download_raw(subject="sub-08")


def test_download_raw_forwards_run_echo_part_filters(configured_env):
    """Raw-specific filters (``run``, ``echo``, ``part``) forward."""
    with patch(
        "laion_fmri.download.fetch_laion_fmri_raw",
    ) as mock_raw:
        download_raw(
            subject="sub-01",
            ses="ses-01",
            run="01",
            echo="1",
            part="mag",
        )
    kwargs = mock_raw.call_args.kwargs
    assert kwargs["ses"] == "ses-01"
    assert kwargs["run"] == "01"
    assert kwargs["echo"] == "1"
    assert kwargs["part"] == "mag"


def test_download_raw_forwards_bids_filters(configured_env):
    """``task``, ``suffix``, ``extension`` also forward to the raw fetch."""
    with patch(
        "laion_fmri.download.fetch_laion_fmri_raw",
    ) as mock_raw:
        download_raw(
            subject="sub-01",
            task="images",
            suffix="events",
            extension="tsv",
            n_jobs=2,
        )
    kwargs = mock_raw.call_args.kwargs
    assert kwargs["task"] == "images"
    assert kwargs["suffix"] == "events"
    assert kwargs["extension"] == "tsv"
    assert kwargs["n_jobs"] == 2


# ── include_localizers forwards to fetch_laion_fmri ────────────

def test_download_passes_include_localizers_to_fetch(configured_env):
    with patch("laion_fmri.download.fetch_laion_fmri") as mock_fetch:
        download(subject="sub-01", include_localizers=True)
    kwargs = mock_fetch.call_args.kwargs
    assert kwargs["include_localizers"] is True


def test_download_include_localizers_default_false(configured_env):
    """Default skips the localizer tree -- a few hundred MB per subject."""
    with patch("laion_fmri.download.fetch_laion_fmri") as mock_fetch:
        download(subject="sub-01")
    kwargs = mock_fetch.call_args.kwargs
    assert kwargs.get("include_localizers", False) is False


# ── include_retinotopy forwards to fetch_laion_fmri ────────────

def test_download_passes_include_retinotopy_to_fetch(configured_env):
    with patch("laion_fmri.download.fetch_laion_fmri") as mock_fetch:
        download(subject="sub-01", include_retinotopy=True)
    kwargs = mock_fetch.call_args.kwargs
    assert kwargs["include_retinotopy"] is True


def test_download_include_retinotopy_default_false(configured_env):
    with patch("laion_fmri.download.fetch_laion_fmri") as mock_fetch:
        download(subject="sub-01")
    kwargs = mock_fetch.call_args.kwargs
    assert kwargs.get("include_retinotopy", False) is False


# ── download_mapping ───────────────────────────────────────────

def test_download_mapping_all_is_the_mapping_dataset(configured_env):
    with patch("laion_fmri.download.fetch_mapping") as mock_fetch, patch(
        "laion_fmri.download.fetch_mapping_dataset_files",
    ) as mock_dataset:
        download_mapping(subject="all")
    assert [c.kwargs["subject"] for c in mock_fetch.call_args_list] == [
        "sub-01", "sub-03", "sub-04", "sub-05", "sub-06", "sub-07",
        "sub-08",
    ]
    mock_dataset.assert_called_once()


def test_download_mapping_forwards_filters_and_flags(configured_env):
    with patch("laion_fmri.download.fetch_mapping") as mock_fetch, patch(
        "laion_fmri.download.fetch_mapping_dataset_files",
    ) as mock_dataset:
        download_mapping(
            subject="04", ses="Foveal", space="fsnative",
            include_preproc=True, include_raw=True, n_jobs=2,
        )
    kwargs = mock_fetch.call_args.kwargs
    assert kwargs["subject"] == "sub-04"
    assert kwargs["ses"] == "Foveal"
    assert kwargs["space"] == "fsnative"
    assert kwargs["include_preproc"] is True
    assert kwargs["include_raw"] is True
    assert kwargs["include_anatomical"] is False
    assert mock_dataset.call_args.kwargs["include_preproc"] is True


def test_download_mapping_rejects_unknown_subject(configured_env):
    with patch("laion_fmri.download.fetch_mapping") as mock_fetch:
        with pytest.raises(SubjectNotFoundError, match="mapping"):
            download_mapping(subject="sub-02")
    mock_fetch.assert_not_called()


def test_download_captions_fetches_public_csv(configured_env):
    with patch("laion_fmri.download.accept_license") as mock_accept, patch(
        "laion_fmri.download.list_prefix_objects",
        return_value=[
            {
                "Key": "stimuli/task-images_desc-captions.csv",
                "Size": 123,
            }
        ],
    ), patch("laion_fmri.download.download_key") as mock_download:
        path = download_captions(data_dir=str(configured_env))

    mock_accept.assert_called_once()
    mock_download.assert_called_once_with(
        "laion-fmri",
        "stimuli/task-images_desc-captions.csv",
        path,
    )


_LABEL_KEYS = (
    "stimuli/task-images_desc-labels.csv",
    "stimuli/task-images_desc-labels.json",
    "stimuli/task-images_desc-labeldictionary.csv",
    "stimuli/task-images_desc-labeldictionary.json",
)


def _label_listing(sizes=None, etags=None):
    """Fake S3 listing of the four label files (size 10 by default,
    no ETag unless given)."""
    sizes = sizes or {}
    etags = etags or {}
    return [
        {"Key": k, "Size": sizes.get(k, 10), "ETag": etags.get(k, "")}
        for k in _LABEL_KEYS
    ]


def _md5(data):
    return hashlib.md5(data).hexdigest()


def test_download_labels_fetches_all_four_files(configured_env):
    with patch("laion_fmri.download.accept_license") as mock_accept, patch(
        "laion_fmri.download._list_label_objects",
        return_value=_label_listing(),
    ), patch("laion_fmri.download.download_key") as mock_download:
        paths = download_labels(data_dir=str(configured_env))

    mock_accept.assert_not_called()   # labels need no license step
    stimuli = configured_env / "stimuli"
    assert paths == {
        "labels": stimuli / "task-images_desc-labels.csv",
        "labels_json": stimuli / "task-images_desc-labels.json",
        "dictionary": stimuli / "task-images_desc-labeldictionary.csv",
        "dictionary_json": stimuli / "task-images_desc-labeldictionary.json",
    }
    calls = mock_download.call_args_list
    assert sorted(c.args[1] for c in calls) == sorted(_LABEL_KEYS)
    for c in calls:
        bucket, key, local = c.args
        assert bucket == "laion-fmri"
        assert local == stimuli / key.split("/")[-1]


def test_download_labels_skips_files_already_up_to_date(configured_env):
    stimuli = configured_env / "stimuli"
    stimuli.mkdir()
    # Right size: skipped. Wrong size: fetched again.
    (stimuli / "task-images_desc-labels.csv").write_bytes(b"x" * 10)
    (stimuli / "task-images_desc-labels.json").write_bytes(b"x" * 3)
    with patch(
        "laion_fmri.download._list_label_objects",
        return_value=_label_listing(),
    ), patch("laion_fmri.download.download_key") as mock_download:
        download_labels(data_dir=str(configured_env))

    fetched = sorted(c.args[1] for c in mock_download.call_args_list)
    assert fetched == sorted(_LABEL_KEYS[1:])


def test_download_labels_does_nothing_when_up_to_date(
    configured_env, capsys,
):
    stimuli = configured_env / "stimuli"
    stimuli.mkdir()
    for key in _LABEL_KEYS:
        (stimuli / key.split("/")[-1]).write_bytes(b"x" * 10)
    etags = {k: _md5(b"x" * 10) for k in _LABEL_KEYS}
    with patch(
        "laion_fmri.download._list_label_objects",
        return_value=_label_listing(etags=etags),
    ), patch("laion_fmri.download.download_key") as mock_download:
        paths = download_labels(data_dir=str(configured_env))

    mock_download.assert_not_called()
    assert "labels already up to date" in capsys.readouterr().out
    assert len(paths) == 4


def test_download_labels_refetches_a_changed_file_of_the_same_size(
    configured_env,
):
    # The S3 copy changed but kept its size: its MD5 ETag tells.
    stimuli = configured_env / "stimuli"
    stimuli.mkdir()
    for key in _LABEL_KEYS:
        (stimuli / key.split("/")[-1]).write_bytes(b"x" * 10)
    etags = {k: _md5(b"x" * 10) for k in _LABEL_KEYS}
    etags[_LABEL_KEYS[2]] = _md5(b"x" * 9 + b"y")
    with patch(
        "laion_fmri.download._list_label_objects",
        return_value=_label_listing(etags=etags),
    ), patch("laion_fmri.download.download_key") as mock_download:
        download_labels(data_dir=str(configured_env))

    fetched = [c.args[1] for c in mock_download.call_args_list]
    assert fetched == [_LABEL_KEYS[2]]


@pytest.mark.parametrize("etag", [
    "0123456789abcdef0123456789abcdef-2",  # multipart upload
    "",                                    # no ETag in the listing
])
def test_download_labels_falls_back_to_size_without_an_md5_etag(
    configured_env, etag,
):
    stimuli = configured_env / "stimuli"
    stimuli.mkdir()
    for key in _LABEL_KEYS:
        (stimuli / key.split("/")[-1]).write_bytes(b"x" * 10)
    etags = {k: etag for k in _LABEL_KEYS}
    with patch(
        "laion_fmri.download._list_label_objects",
        return_value=_label_listing(etags=etags),
    ), patch("laion_fmri.download.download_key") as mock_download:
        download_labels(data_dir=str(configured_env))

    mock_download.assert_not_called()


def test_download_labels_raises_when_a_file_is_missing_on_s3(
    configured_env,
):
    listing = [o for o in _label_listing() if "labeldictionary.json"
               not in o["Key"]]
    with patch(
        "laion_fmri.download._list_label_objects", return_value=listing,
    ), patch("laion_fmri.download.download_key") as mock_download:
        with pytest.raises(RuntimeError, match="labeldictionary.json"):
            download_labels(data_dir=str(configured_env))

    mock_download.assert_not_called()


def test_download_labels_expands_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # "~" on Windows
    with patch(
        "laion_fmri.download._list_label_objects",
        return_value=_label_listing(),
    ), patch("laion_fmri.download.download_key") as mock_download:
        paths = download_labels(data_dir="~/data")

    stimuli = tmp_path / "data" / "stimuli"
    assert paths["labels"] == stimuli / "task-images_desc-labels.csv"
    assert all(c.args[2].parent == stimuli
               for c in mock_download.call_args_list)


def test_download_labels_needs_no_license_and_no_configured_folder(
    tmp_path, monkeypatch,
):
    # Labels are public: no prompt, no marker, no configured data folder.
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "empty_config"))

    def no_prompt(*args):
        raise AssertionError("download_labels asked for input")

    monkeypatch.setattr("builtins.input", no_prompt)
    with patch(
        "laion_fmri.download._list_label_objects",
        return_value=_label_listing(),
    ), patch("laion_fmri.download.download_key") as mock_download:
        paths = download_labels(data_dir=str(tmp_path / "labels"))

    stimuli = tmp_path / "labels" / "stimuli"
    assert paths["dictionary"] == (
        stimuli / "task-images_desc-labeldictionary.csv")
    assert mock_download.call_count == 4
    assert not (tmp_path / "labels" / ".laion_fmri").exists()


def test_list_label_objects_keeps_size_and_etag():
    from laion_fmri.download import _list_label_objects

    stdout = (
        '{"Contents": ['
        '{"Key": "stimuli/task-images_desc-labels.csv", "Size": 16,'
        ' "ETag": "\\"0123456789abcdef0123456789abcdef\\""},'
        '{"Key": "stimuli/task-images_desc-labeldictionary.csv",'
        ' "Size": 7, "ETag": "\\"abc-2\\""}]}'
    )
    with patch("laion_fmri.download._aws") as mock_aws:
        mock_aws.return_value.stdout = stdout
        listing = _list_label_objects()

    args = mock_aws.call_args.args[0]
    assert args[:2] == ["s3api", "list-objects-v2"]
    assert args[args.index("--bucket") + 1] == "laion-fmri"
    assert args[args.index("--prefix") + 1] == (
        "stimuli/task-images_desc-label")
    assert listing == [
        {"Key": "stimuli/task-images_desc-labels.csv", "Size": 16,
         "ETag": "0123456789abcdef0123456789abcdef"},
        {"Key": "stimuli/task-images_desc-labeldictionary.csv", "Size": 7,
         "ETag": "abc-2"},
    ]


# ── CC0 license prompt ────────────────────────────────────────


def test_license_agreement_text_is_defined():
    assert isinstance(LICENSE_AGREEMENT_TEXT, str)
    assert len(LICENSE_AGREEMENT_TEXT) > 0


def test_check_license_accepted_false_when_no_marker(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / ".laion_fmri").mkdir()
    assert _check_license_accepted(str(data_dir)) is False


def test_check_license_accepted_true_when_marker_exists(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    meta_dir = data_dir / ".laion_fmri"
    meta_dir.mkdir()
    (meta_dir / "license_accepted").touch()
    assert _check_license_accepted(str(data_dir)) is True


def test_write_license_marker_creates_file(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / ".laion_fmri").mkdir()
    _write_license_marker(str(data_dir))
    assert (data_dir / ".laion_fmri" / "license_accepted").exists()


def test_write_license_marker_creates_parent_dirs(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    _write_license_marker(str(data_dir))
    assert (data_dir / ".laion_fmri" / "license_accepted").exists()


def test_download_prompts_license_on_first_download(configured_env_no_license):
    with patch(
        "laion_fmri.download._prompt_license", return_value=True
    ) as mock_prompt, patch("laion_fmri.download.fetch_laion_fmri"):
        download(subject="sub-01")
    mock_prompt.assert_called_once()
    assert (
        configured_env_no_license / ".laion_fmri" / "license_accepted"
    ).exists()


def test_download_raises_when_license_declined(configured_env_no_license):
    with patch("laion_fmri.download._prompt_license", return_value=False):
        with pytest.raises(LicenseNotAcceptedError, match="license"):
            download(subject="sub-01")


def test_download_skips_license_prompt_when_already_accepted(configured_env):
    with patch(
        "laion_fmri.download._prompt_license"
    ) as mock_prompt, patch("laion_fmri.download.fetch_laion_fmri"):
        download(subject="sub-01")
    mock_prompt.assert_not_called()


# ── accept_license / accept_licenses helpers ──────────────────


def test_accept_license_prompts_when_needed(configured_env_no_license):
    with patch(
        "laion_fmri.download._prompt_license", return_value=True
    ) as mock_lic:
        accept_license()
    mock_lic.assert_called_once()
    assert (
        configured_env_no_license / ".laion_fmri" / "license_accepted"
    ).exists()


def test_accept_license_skips_when_already_accepted(configured_env):
    with patch("laion_fmri.download._prompt_license") as mock_lic:
        accept_license()
    mock_lic.assert_not_called()


def test_accept_license_raises_when_declined(configured_env_no_license):
    with patch("laion_fmri.download._prompt_license", return_value=False):
        with pytest.raises(LicenseNotAcceptedError, match="license"):
            accept_license()


def _type_i_agree(monkeypatch):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO("I AGREE\n"))


def _fake_captions_listing():
    return patch(
        "laion_fmri.download.list_prefix_objects",
        return_value=[{"Key": "stimuli/task-images_desc-captions.csv",
                       "Size": 123}],
    )


def test_accept_license_marks_the_given_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "no_config"))
    _type_i_agree(monkeypatch)
    accept_license(data_dir=tmp_path / "data")
    assert (tmp_path / "data" / ".laion_fmri" / "license_accepted").exists()


def test_data_dir_argument_needs_no_configured_folder(
    tmp_path, monkeypatch,
):
    """``download_captions(data_dir=...)`` asks for the license there,
    with no data directory configured."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "no_config"))
    _type_i_agree(monkeypatch)
    data_dir = tmp_path / "data"
    with _fake_captions_listing(), patch("laion_fmri.download.download_key"):
        download_captions(data_dir=str(data_dir))
    assert (data_dir / ".laion_fmri" / "license_accepted").exists()


def test_data_dir_argument_leaves_the_configured_folder_alone(
    configured_env_no_license, tmp_path, monkeypatch,
):
    _type_i_agree(monkeypatch)
    other = tmp_path / "other"
    with _fake_captions_listing(), patch("laion_fmri.download.download_key"):
        download_captions(data_dir=str(other))
    assert (other / ".laion_fmri" / "license_accepted").exists()
    assert not (
        configured_env_no_license / ".laion_fmri" / "license_accepted"
    ).exists()


def test_accept_licenses_deprecated_alias_still_works(
    configured_env_no_license,
):
    """``accept_licenses`` is a back-compat wrapper around
    ``accept_license``; it should still prompt for the CC0 license."""
    with patch(
        "laion_fmri.download._prompt_license", return_value=True
    ) as mock_lic:
        accept_licenses()
    mock_lic.assert_called_once()


def test_accept_licenses_with_include_stimuli_is_no_op_for_stimuli(
    configured_env_no_license, capsys,
):
    """The ``include_stimuli=True`` flag on the deprecated alias just
    prints a hint pointing the user at the access service. It does NOT
    write any stimulus marker (those are gone)."""
    with patch("laion_fmri.download._prompt_license", return_value=True):
        accept_licenses(include_stimuli=True)
    captured = capsys.readouterr()
    assert "access service" in captured.err
    assert not (
        configured_env_no_license / ".laion_fmri" / "stimuli_terms_accepted"
    ).exists()


def test_prompt_stimulus_form_acknowledges_terms_and_privacy(capsys):
    responses = iter([
        "Ada Lovelace",
        "ada@example.edu",
        "Analytical Engine Institute",
        "",
        "Benchmarking visual encoding models on LAION-fMRI stimuli.",
        "yes",
    ])

    with patch(
        "laion_fmri.download.current_terms_version",
        return_value="2026-05-12",
    ), patch(
        "builtins.input",
        side_effect=lambda prompt="": next(responses),
    ) as mock_input:
        payload, email = _prompt_stimulus_form("https://example.test")

    captured = capsys.readouterr()
    assert "https://example.test/terms" in captured.out
    assert "https://example.test/privacy" in captured.out
    assert "Terms of Use" in mock_input.call_args_list[-1].args[0]
    assert "Privacy notice" in mock_input.call_args_list[-1].args[0]
    assert payload["accepted_terms"] is True
    assert payload["acknowledged_privacy"] is True
    assert payload["terms_version"] == "2026-05-12"
    assert payload["source"] == "cli"
    assert email == "ada@example.edu"


def test_download_stimuli_skips_auth_when_local_files_match(configured_env):
    """If local stimuli match the public manifest, the loader must NOT
    contact the access service. This is what lets a cluster job just
    rsync the data dir and call ``download_stimuli()`` without copying
    any auth state."""
    import hashlib
    from laion_fmri.download import download_stimuli

    stim_dir = configured_env / "stimuli"
    stim_dir.mkdir(exist_ok=True)
    h5_bytes = b"FAKEH5"
    csv_bytes = b"image_name\nx\n"
    (stim_dir / "task-images_stimuli.h5").write_bytes(h5_bytes)
    (stim_dir / "task-images_metadata.csv").write_bytes(csv_bytes)

    fake_manifest = {
        "dataset": "laion-fmri",
        "current_terms_version": "2026-05-11",
        "versions": ["v1"],
        "files": [
            {"name": "task-images_stimuli.h5",
             "size": len(h5_bytes),
             "sha256": hashlib.sha256(h5_bytes).hexdigest()},
            {"name": "task-images_metadata.csv",
             "size": len(csv_bytes),
             "sha256": hashlib.sha256(csv_bytes).hexdigest()},
        ],
    }

    with patch(
        "laion_fmri.download.fetch_manifest", return_value=fake_manifest,
    ) as mock_manifest, patch(
        "laion_fmri.download._resolve_stimulus_access"
    ) as mock_resolve, patch(
        "laion_fmri.download.download_file"
    ) as mock_download, patch(
        "laion_fmri.download._extended_metadata_with_stimuli", return_value={},
    ):
        download_stimuli()

    mock_manifest.assert_called_once()
    mock_resolve.assert_not_called()
    mock_download.assert_not_called()


# ── data_dir drift warning ─────────────────────────────────────


def _make_data_dir(parent, name):
    """Create a data dir with the .laion_fmri marker + license accepted."""
    d = parent / name
    d.mkdir()
    meta = d / ".laion_fmri"
    meta.mkdir()
    (meta / "license_accepted").touch()
    return d


def test_download_does_not_warn_on_first_call(configured_env):
    """The very first download() call in a process has no prior
    data_dir to compare against -- it must not warn."""
    with patch("laion_fmri.download.fetch_laion_fmri"):
        with warnings.catch_warnings():
            warnings.simplefilter("error", UserWarning)
            download(subject="sub-01")


def test_download_does_not_warn_on_same_data_dir(configured_env):
    """Two successive download() calls against the same data_dir
    don't warn."""
    with patch("laion_fmri.download.fetch_laion_fmri"):
        download(subject="sub-01")
        with warnings.catch_warnings():
            warnings.simplefilter("error", UserWarning)
            download(subject="sub-03")


def test_download_warns_on_data_dir_drift(tmp_path, monkeypatch):
    """A second download() with a different data_dir than the first
    emits a UserWarning naming both paths."""
    config_home = tmp_path / "config_home"
    config_home.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))

    data_dir_a = _make_data_dir(tmp_path, "data_a")
    data_dir_b = _make_data_dir(tmp_path, "data_b")

    from laion_fmri.config import dataset_initialize

    dataset_initialize(str(data_dir_a))
    with patch("laion_fmri.download.fetch_laion_fmri"):
        download(subject="sub-01")

    dataset_initialize(str(data_dir_b))
    with patch("laion_fmri.download.fetch_laion_fmri"):
        with pytest.warns(UserWarning, match="data directory changed"):
            download(subject="sub-01")


def test_drift_warning_names_both_paths(tmp_path, monkeypatch):
    """The drift warning includes the old and new data_dir so users
    can spot which call wrote where."""
    config_home = tmp_path / "config_home"
    config_home.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))

    data_dir_a = _make_data_dir(tmp_path, "data_a")
    data_dir_b = _make_data_dir(tmp_path, "data_b")

    from laion_fmri.config import dataset_initialize

    dataset_initialize(str(data_dir_a))
    with patch("laion_fmri.download.fetch_laion_fmri"):
        download(subject="sub-01")

    dataset_initialize(str(data_dir_b))
    with patch("laion_fmri.download.fetch_laion_fmri"):
        with pytest.warns(UserWarning) as records:
            download(subject="sub-01")

    msg = str(records[0].message)
    assert str(data_dir_a) in msg
    assert str(data_dir_b) in msg


@pytest.mark.parametrize("fetch", [
    lambda: download_captions(data_dir="~/data"),
    lambda: download_segmentations(data_dir="~/data"),
    lambda: download_embeddings(models="CLIP", data_dir="~/data"),
], ids=["captions", "segmentations", "embeddings"])
def test_data_dir_with_tilde_lands_in_the_home_folder(
    tmp_path, monkeypatch, fetch,
):
    """``data_dir="~/data"`` means the home folder, not a folder named
    ``~`` in the current folder."""
    home, cwd = tmp_path / "home", tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "no_config"))
    monkeypatch.chdir(cwd)
    _type_i_agree(monkeypatch)
    listing = [{"Key": f"stimuli/{name}", "Size": 1} for name in (
        "task-images_desc-captions.csv",
        "task-images_desc-segmentations.h5",
        "task-images_desc-segmentations_metadata.csv",
        "task-images_desc-CLIP_embeddings.h5",
    )]
    with patch("laion_fmri.download.list_prefix_objects",
               return_value=listing), \
            patch("laion_fmri.download.download_key") as mock_download:
        fetch()
    assert (home / "data" / ".laion_fmri" / "license_accepted").exists()
    targets = [str(c.args[2]) for c in mock_download.call_args_list]
    assert targets
    assert all(t.startswith(str(home / "data" / "stimuli") + "/")
               for t in targets), targets
    assert list(cwd.iterdir()) == []
