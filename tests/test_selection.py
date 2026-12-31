"""Tests for image selection by duplicates and repetitions."""

import json
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

import laion_fmri
from laion_fmri._errors import (
    DataNotDownloadedError,
    MetadataOutdatedError,
    StimuliNotDownloadedError,
)
from laion_fmri.config import dataset_initialize
from laion_fmri.download import download_extended_metadata, download_stimuli
from laion_fmri.stimuli import Stimuli
from laion_fmri.subject import load_subject

ALL = "sub-01;sub-03;sub-05;sub-06;sub-07"
# name, dataset, participant, shared/unique, planned, real, twins, types,
# drop for models, drop for humans, original name or ID
ROWS = [
    ("shared_a", "LAION", ALL, "shared", "4rep", "4;4;4;4;4",
     "unique_a", "exact_double", 0, 0, ""),
    ("unique_a", "LAION", "sub-01", "unique", "4rep", "4",
     "shared_a", "exact_double", 1, 1, ""),
    ("unique_b", "THINGS", "sub-01", "unique", "4rep", "3", "", "", 0, 0,
     "acorn_01b.jpg"),
    ("unique_c", "NSD", "sub-01", "unique", "4rep", "4",
     "unique_d", "crop_major", 0, 0, "0"),
    ("unique_d", "NSD", "sub-03", "unique", "4rep", "4",
     "unique_c", "crop_major", 2, 0, "3078"),
    ("shared_crop", "OOD", ALL, "shared", "12rep", "12;11;12;12;12",
     "shared_gaudy;shared_plus", "designed_gaudy;designed_crop", 0, 0, ""),
    ("shared_gaudy", "OOD", ALL, "shared", "4rep", "4;4;4;4;4",
     "shared_crop;shared_plus", "designed_gaudy;designed_gaudy", 1, 0, ""),
    ("shared_plus", "THINGSplus", ALL, "shared", "4rep", "4;4;4;4;4",
     "shared_crop;shared_gaudy", "designed_crop;designed_gaudy", 1, 0,
     "balloon.jpg"),
]
COLUMNS = [
    "image_name", "dataset", "participant", "unique_or_shared", "n_reps",
    "n_reps_actual", "duplicate_of", "duplicate_type",
    "drop_duplicates_model", "drop_duplicates_human", "things_nsd_id",
]
SIDECAR = {
    "image_name": {"LongName": "Image name", "Description": "The name."},
    "duplicate_type": {
        "LongName": "Duplicate type", "Description": "The type.",
        "Delimiter": ";",
        "Levels": {"exact_double": "the same photo",
                   "crop_major": "another crop"},
    },
    "drop_duplicates_model": {
        "LongName": "For models", "Description": "MODEL TEXT",
        "Levels": {"0": "keep", "1": "drop", "2": "drop for dataset"},
    },
    "drop_duplicates_human": {"Description": "HUMAN TEXT"},
    "things_nsd_id": {"LongName": "Original name", "Description": "ID TEXT"},
}


@pytest.fixture
def stim_dir(tmp_path):
    """Data folder with both tables, the sidecar and an empty image file."""
    import h5py

    folder = tmp_path / "data" / "stimuli"
    folder.mkdir(parents=True)
    table = pd.DataFrame(ROWS, columns=COLUMNS)
    # As in the release: the old table has no n_reps for unique images.
    old = table[COLUMNS[:5]].copy()
    old.loc[old["unique_or_shared"] == "unique", "n_reps"] = None
    old.to_csv(folder / "task-images_metadata.csv", index=False)
    table.to_csv(
        folder / "task-images_desc-extended_metadata.csv", index=False)
    (folder / "task-images_desc-extended_metadata.json").write_text(
        json.dumps(SIDECAR), encoding="utf-8")
    with h5py.File(folder / "task-images_stimuli.h5", "w") as f:
        f.create_dataset("images", (len(ROWS),),
                         dtype=h5py.vlen_dtype(np.uint8))
    return tmp_path / "data"


@pytest.fixture
def stim(stim_dir):
    with Stimuli(data_dir=stim_dir) as handle:
        yield handle


def names(rows):
    return rows["image_name"].tolist()


EVERY = [r[0] for r in ROWS]


# ── table ───────────────────────────────────────────────────────


def test_metadata_has_the_added_columns(stim):
    assert list(stim.metadata.columns) == COLUMNS
    assert stim.metadata["duplicate_of"].iloc[2] == ""
    assert stim.metadata["drop_duplicates_model"].dtype == np.int64


def test_original_names_are_text(stim, capsys):
    ids = stim.metadata.set_index("image_name")["things_nsd_id"]
    assert ids["unique_c"] == "0" and ids["unique_d"] == "3078"
    assert ids["shared_plus"] == "balloon.jpg" and ids["shared_a"] == ""
    stim.describe("things_nsd_id")
    assert "ID TEXT" in capsys.readouterr().out
    stim.images.describe("unique_c")
    assert "things_nsd_id: 0" in capsys.readouterr().out


def test_old_columns_are_unchanged(stim, stim_dir):
    old = pd.read_csv(stim_dir / "stimuli" / "task-images_metadata.csv")
    assert old["n_reps"].isna().sum() == 4
    # The unique images' empty n_reps cells are filled, as in the new file.
    old["n_reps"] = old["n_reps"].fillna("4rep")
    pd.testing.assert_frame_equal(stim.metadata[COLUMNS[:5]], old)


def test_without_the_file_only_the_new_options_fail(stim_dir):
    (stim_dir / "stimuli" / "task-images_desc-extended_metadata.csv").unlink()
    stim = Stimuli(data_dir=stim_dir)
    assert list(stim.metadata.columns) == COLUMNS[:5]
    assert names(stim.images.select()) == EVERY
    assert names(stim.images.select(subject="sub-03", dataset="NSD")) == [
        "unique_d"]
    for call in (
        lambda: stim.images.select(drop_duplicates="model", level="participant"),
        lambda: stim.images.select(subject="sub-01", min_reps=4),
        lambda: stim.images.select(subject="sub-01", complete_reps=True),
        lambda: stim.images.duplicates_of("shared_a"),
        lambda: stim.images.with_duplicates(),
        lambda: stim.images.incomplete_reps("sub-01"),
        lambda: stim.images.describe("shared_a"),
    ):
        with pytest.raises(MetadataOutdatedError,
                           match="download-extended-metadata"):
            call()
    assert issubclass(MetadataOutdatedError, StimuliNotDownloadedError)


def test_file_downloaded_later_is_picked_up(stim_dir):
    path = stim_dir / "stimuli" / "task-images_desc-extended_metadata.csv"
    content = path.read_bytes()
    path.unlink()
    stim = Stimuli(data_dir=stim_dir)
    assert len(stim.metadata.columns) == 5
    path.write_bytes(content)
    assert "unique_a" not in names(stim.images.select(drop_duplicates="human", level="participant"))


def test_other_row_order_is_an_error(stim_dir):
    path = stim_dir / "stimuli" / "task-images_desc-extended_metadata.csv"
    pd.DataFrame(ROWS[::-1], columns=COLUMNS).to_csv(path, index=False)
    with pytest.raises(MetadataOutdatedError, match="same order"):
        Stimuli(data_dir=stim_dir).metadata


def test_missing_column_is_an_error(stim_dir):
    path = stim_dir / "stimuli" / "task-images_desc-extended_metadata.csv"
    pd.read_csv(path).drop(columns="duplicate_type").to_csv(path, index=False)
    with pytest.raises(MetadataOutdatedError, match="duplicate_type"):
        Stimuli(data_dir=stim_dir).metadata


# ── select ──────────────────────────────────────────────────────


@pytest.mark.parametrize("options, dropped", [
    ({}, set()),
    ({"drop_duplicates": "model", "level": "participant"},
     {"unique_a", "shared_gaudy", "shared_plus"}),
    ({"drop_duplicates": "model", "level": "dataset"},
     {"unique_a", "unique_d", "shared_gaudy", "shared_plus"}),
    ({"drop_duplicates": "human", "level": "participant"}, {"unique_a"}),
])
def test_drop_duplicates(stim, options, dropped):
    assert names(stim.images.select(**options)) == [
        n for n in EVERY if n not in dropped]


def test_missing_choice_is_explained(stim):
    with pytest.raises(ValueError, match="'participant'.*'dataset'"):
        stim.images.select(drop_duplicates="model")
    with pytest.raises(ValueError, match="'model'.*'human'"):
        stim.images.select(level="dataset")


def test_hint_about_pairs_across_participants(stim, capsys):
    def hint(**options):
        stim.images.select(**options)
        return capsys.readouterr().out

    model = {"drop_duplicates": "model", "level": "participant"}
    assert "Hint: 1 duplicate pair stays in" in hint(
        subject=["sub-01", "sub-03"], **model)
    assert "Hint: 1 duplicate pair stays in" in hint(**model)
    assert hint(subject="sub-01", **model) == ""
    assert hint(drop_duplicates="model", level="dataset") == ""
    assert hint(drop_duplicates="human", level="participant") == ""


def test_repetitions_count_for_the_given_participant(stim):
    def left_out(subject, **options):
        seen = names(stim.images.select(subject=subject))
        kept = names(stim.images.select(subject=subject, **options))
        return set(seen) - set(kept)

    assert left_out("sub-01", min_reps=4) == {"unique_b"}
    assert left_out("sub-01", complete_reps=True) == {"unique_b"}
    assert left_out("sub-03", min_reps=4) == set()
    assert left_out("sub-03", complete_reps=True) == {"shared_crop"}
    assert names(stim.images.incomplete_reps("sub-03")) == ["shared_crop"]
    assert names(stim.images.incomplete_reps("01")) == ["unique_b"]


def test_other_options_and_row_labels(stim):
    assert names(stim.images.select(n_reps="12rep")) == ["shared_crop"]
    assert names(stim.images.select(n_reps="4rep")) == [
        n for n in EVERY if n != "shared_crop"]
    assert names(stim.images.select(stimuli="unique", dataset=["nsd"])) == [
        "unique_c", "unique_d"]
    rows = stim.images.select(drop_duplicates="model", level="participant", subject="sub-01")
    assert [EVERY[i] for i in rows.index] == names(rows)
    rows["dataset"] = "changed"
    assert "changed" not in set(stim.metadata["dataset"])


@pytest.mark.parametrize("options, error", [
    ({"drop_duplicates": True}, ValueError),
    ({"drop_duplicates": "model"}, ValueError),
    ({"subject": ["sub-01", "sub-03"], "min_reps": 4}, ValueError),
    ({"subject": []}, ValueError),
    ({"drop_duplicates": "models"}, ValueError),
    ({"level": "dataset"}, ValueError),
    ({"drop_duplicates": "model", "level": "all"}, ValueError),
    ({"min_reps": 4}, ValueError),
    ({"complete_reps": True}, ValueError),
    ({"subject": "sub-01", "min_reps": 0}, ValueError),
    ({"subject": "sub-01", "min_reps": 4.0}, TypeError),
    ({"subject": "sub-01", "min_reps": True}, TypeError),
    ({"subject": "sub-01", "complete_reps": 1}, TypeError),
    ({"n_reps": 4}, ValueError),
    ({"stimuli": "both"}, ValueError),
    ({"dataset": "COCO"}, ValueError),
    ({"subject": "sub-04"}, ValueError),
])
def test_wrong_options_raise(stim, options, error):
    with pytest.raises(error):
        stim.images.select(**options)


# ── helpers and help texts ──────────────────────────────────────


@pytest.mark.parametrize("options, stays", [
    # shared_a stays in, unless another option already left it out.
    ({"stimuli": "unique", "drop_duplicates": "human"}, "unique_a"),
    # shared_crop has 12 repetitions; one of the other two stays in.
    ({"n_reps": "4rep", "drop_duplicates": "model"}, "shared_gaudy"),
    ({"dataset": "THINGSplus", "drop_duplicates": "model"}, "shared_plus"),
    # sub-03 saw shared_crop only 11 times.
    ({"subject": "sub-03", "complete_reps": True,
      "drop_duplicates": "model"}, "shared_gaudy"),
])
@pytest.mark.parametrize("level", ["participant", "dataset"])
def test_duplicates_are_left_out_last(stim, options, stays, level):
    kept = names(stim.images.select(level=level, **options))
    assert stays in kept
    for photo in ({"shared_a", "unique_a"},
                  {"shared_crop", "shared_gaudy", "shared_plus"}):
        assert len(photo & set(kept)) <= 1


def test_dataset_level_counts_duplicates_of_other_participants(stim):
    # unique_c (sub-01) stays in for the dataset, so unique_d (sub-03) not.
    options = {"drop_duplicates": "model", "level": "dataset"}
    assert "unique_d" not in names(
        stim.images.select(subject="sub-03", **options))
    assert "unique_d" in names(stim.images.select(
        subject="sub-03", drop_duplicates="model", level="participant"))


def test_order_in_which_images_of_a_photo_stay():
    from laion_fmri._selection import _keep_rank

    rows = pd.DataFrame([
        ("unique_THINGS+_kite_p01.jpg", "unique", "4rep"),
        ("shared_4rep_LAION_kite.jpg", "shared", "4rep"),
        ("shared_4rep_OOD_gaudy_kite.jpg", "shared", "4rep"),
        ("shared_4rep_OOD_cropped_kite.png", "shared", "4rep"),
        ("shared_12rep_THINGS+_kite.jpg", "shared", "12rep"),
    ], columns=["image_name", "unique_or_shared", "n_reps"])
    ranked = sorted(rows.itertuples(), key=_keep_rank)
    assert [r.image_name for r in ranked] == names(rows)[::-1]


def test_selection_without_any_image(stim):
    rows = stim.images.select(subject="sub-01", dataset="NSD", n_reps="12rep",
                              drop_duplicates="model", level="dataset")
    assert len(rows) == 0 and list(rows.columns) == COLUMNS


def test_duplicate_helpers(stim):
    assert stim.images.duplicates_of("shared_crop") == [
        "shared_gaudy", "shared_plus"]
    assert stim.images.duplicates_of(2) == []
    assert "unique_b" not in names(stim.images.with_duplicates())
    assert names(stim.images.with_duplicates("exact_double")) == [
        "shared_a", "unique_a"]
    with pytest.raises(ValueError, match="crop_major"):
        stim.images.with_duplicates("double")
    with pytest.raises(KeyError):
        stim.images.duplicates_of("nope")


def test_help_texts_come_from_the_sidecar(stim, capsys):
    assert stim.describe() is None
    out = capsys.readouterr().out
    assert all(column in out for column in SIDECAR)
    stim.describe("duplicate_type")
    out = capsys.readouterr().out
    assert "crop_major = another crop" in out and "MODEL TEXT" not in out
    with pytest.raises(KeyError, match="duplicate_type"):
        stim.describe("nope")
    stim.images.describe("unique_a")
    out = capsys.readouterr().out
    assert "exact_double = the same photo" in out
    assert "drop_duplicates_model: 1" in out and "1 = drop" in out
    assert "n_reps: 4rep" in out


def test_select_help_works_without_the_extended_metadata(stim_dir, capsys):
    for file in (stim_dir / "stimuli").glob("*extended_metadata*"):
        file.unlink()
    laion_fmri.load_stimuli(data_dir=stim_dir).images.select_help()
    out = capsys.readouterr().out
    assert "'model' = " in out and "'human' = " in out
    assert "Images left out" not in out


def test_select_help_counts_the_images(stim, capsys):
    stim.images.select_help()
    out = capsys.readouterr().out
    for purpose in ("model", "human"):
        n = (stim.metadata[f"drop_duplicates_{purpose}"] > 0).sum()
        assert f"'{purpose}', 'dataset': {n}\n" in out
    for option in ("subject", "dataset", "stimuli", "n_reps", "min_reps",
                   "drop_duplicates", "level", "complete_reps"):
        assert f"\n{option}\n" in out


# ── trial masks ─────────────────────────────────────────────────


@pytest.fixture
def subject(synthetic_data_dir, config_dir):
    """Synthetic subject whose first image is a duplicate of the second."""
    folder = synthetic_data_dir / "stimuli"
    table = pd.read_csv(folder / "task-images_metadata.csv")
    table["participant"] = ALL
    table["n_reps"] = "4rep"
    table.to_csv(folder / "task-images_metadata.csv", index=False)
    table["n_reps_actual"] = "4;4;4;4;4"
    table.loc[5, "n_reps_actual"] = "3;4;4;4;4"
    for column in ("duplicate_of", "duplicate_type"):
        table[column] = ""
    table["things_nsd_id"] = ""
    table["drop_duplicates_model"] = 0
    table["drop_duplicates_human"] = 0
    # Images 15 and 16: seen by different participants.
    table.loc[16, "participant"] = "sub-03"
    table.loc[16, "n_reps_actual"] = "4"
    table.loc[15, "participant"] = "sub-01"
    table.loc[15, "n_reps_actual"] = "4"
    for dropped, stays, value in ((0, 1, 1), (15, 16, 2)):
        table.loc[dropped, "drop_duplicates_model"] = value
        for one, other in ((dropped, stays), (stays, dropped)):
            table.loc[one, "duplicate_of"] = table["image_name"][other]
            table.loc[one, "duplicate_type"] = "crop_major"
    table.to_csv(
        folder / "task-images_desc-extended_metadata.csv", index=False)
    dataset_initialize(str(synthetic_data_dir))
    return load_subject("sub-01")


def test_trial_mask_fits_the_betas(subject):
    ses = subject.get_sessions()[0]
    shown = subject.metadata.query("session == @ses")["image_name"]
    mask = subject.images.trial_mask(ses, drop_duplicates="model", level="participant", min_reps=4)
    assert mask.tolist() == (~shown.isin(["stim_000", "stim_005"])).tolist()
    assert len(mask) == len(subject.get_betas(ses))
    shared = subject.images.trial_mask(
        ses, stimuli="shared", drop_duplicates="model", level="participant")
    assert len(shared) == len(subject.get_betas(ses, stimuli="shared"))
    assert (~shared).sum() == (shown == "stim_000").sum()
    whole = subject.images.trial_mask(
        ses, drop_duplicates="model", level="dataset")
    assert set(shown[~whole]) == {"stim_000", "stim_015"}


def test_trial_mask_sessions(subject):
    sessions = subject.get_sessions()
    by_session = subject.images.trial_mask(sessions, min_reps=4)
    assert list(by_session) == sessions
    np.testing.assert_array_equal(
        subject.images.trial_mask(min_reps=4),
        np.concatenate(list(by_session.values())))
    assert subject.images.trial_mask().all()
    with pytest.raises(ValueError, match="ses-99"):
        subject.images.trial_mask("ses-99")


# ── download ────────────────────────────────────────────────────

KEYS = ["stimuli/task-images_desc-extended_metadata.csv",
        "stimuli/task-images_desc-extended_metadata.json"]
LISTING = [{"Key": k, "Size": 10, "ETag": ""} for k in KEYS]


def test_download_extended_metadata(tmp_path, capsys):
    with patch("laion_fmri.download._list_objects_with_etag",
               return_value=LISTING) as listing, patch(
            "laion_fmri.download.accept_license") as license_step, patch(
            "laion_fmri.download.download_key") as fetch:
        paths = download_extended_metadata(data_dir=tmp_path)
    listing.assert_called_once_with(
        "stimuli/task-images_desc-extended_metadata")
    license_step.assert_not_called()
    assert [c.args[1] for c in fetch.call_args_list] == KEYS
    assert paths["extended_metadata"] == tmp_path / KEYS[0]
    assert laion_fmri.download_extended_metadata is download_extended_metadata
    out = capsys.readouterr().out
    assert "Downloading 2 extended metadata file(s)" in out


@pytest.mark.parametrize("listing", [LISTING, []])
def test_download_stimuli_also_gets_the_extended_metadata(tmp_path, listing, capsys):
    import hashlib

    folder = tmp_path / "stimuli"
    folder.mkdir()
    files = []
    for name in ("task-images_stimuli.h5", "task-images_metadata.csv"):
        (folder / name).write_bytes(b"x")
        files.append({"name": name, "size": 1,
                      "sha256": hashlib.sha256(b"x").hexdigest()})
    with patch("laion_fmri.download.fetch_manifest",
               return_value={"files": files}), patch(
            "laion_fmri.download._list_objects_with_etag",
            return_value=listing), patch(
            "laion_fmri.download.download_key") as fetch:
        paths = download_stimuli(data_dir=tmp_path)
    assert fetch.call_count == len(listing)
    assert len(paths) == 2 + len(listing)
    # Not on S3 (or not reachable): a hint, the images stay usable.
    assert ("Hint" in capsys.readouterr().out) == (not listing)


# ── issue 10: only raw files downloaded ─────────────────────────


def test_subject_with_raw_files_only(tmp_path, config_dir):
    func = tmp_path / "data" / "sub-01" / "ses-01" / "func"
    func.mkdir(parents=True)
    (func / "sub-01_ses-01_task-images_run-01_events.tsv").write_text(
        "onset\tduration\n1.0\t2.5\n")
    dataset_initialize(str(tmp_path / "data"))
    sub = load_subject("sub-01")
    assert len(sub.get_events("ses-01", run=1)) == 1
    with pytest.raises(DataNotDownloadedError, match=r"download\(subject="):
        sub.get_sessions()
