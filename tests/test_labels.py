"""Tests for the per-stimulus labels reader (laion_fmri.labels)."""

from pathlib import Path

import numpy as np
import pytest

from laion_fmri._paths import labels_path
from laion_fmri.labels import Labels
from laion_fmri.stimuli import Stimuli
from laion_fmri.subject import load_subject
from tests.conftest import N_REPS_PER_STIMULUS, N_STIMULI

# Tiny labels file. Image names match the synthetic stimuli of conftest
# (stim_000, ...). It holds the tricky cases on purpose:
# * labels that pandas would read as numbers or missing ("2", "nan",
#   "NA", "none"),
# * stim_001's rows are not in rank order in the file,
# * stim_002 has author labels with empty rating fields.
HEADER = (
    "image_name,label_idx,label,source,category,share,"
    "clicks_good,clicks_bad,noclicks_good,noclicks_bad\n"
)
LABELS_CSV = HEADER + """\
stim_000,1,dog,model,seen by most,100,3,1,0,0
stim_000,2,grass,human,seen by half,50,1,1,2,0
stim_000,3,2,recovered,seen by few,25,1,0,3,0
stim_001,2,nan,model,seen by none,0,0,0,4,0
stim_001,1,person,model,seen by most,75,2,1,1,0
stim_001,3,NA,filler,seen by half,67,2,0,1,0
stim_001,4,none,human,seen by few,33,1,0,2,0
stim_002,1,circle,author,,,,,,
stim_002,2,red,author,,,,,,
"""


def _write_labels(data_dir, text=LABELS_CSV):
    path = labels_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.fixture
def labels(tmp_path):
    _write_labels(tmp_path)
    return Labels(data_dir=tmp_path)


# ── file and path ─────────────────────────────────────────────


def test_labels_path():
    assert labels_path("/data") == Path(
        "/data/stimuli/task-images_desc-labels.csv"
    )


def test_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError, match="download-labels"):
        Labels(data_dir=tmp_path)


def test_missing_required_column_raises(tmp_path):
    _write_labels(tmp_path, "image_name,label\nstim_000,dog\n")
    with pytest.raises(ValueError, match="label_idx"):
        _ = Labels(data_dir=tmp_path).metadata


# ── metadata and types ────────────────────────────────────────


def test_len_and_contains(labels):
    assert len(labels) == 9
    assert "stim_000" in labels
    assert "stim_999" not in labels


def test_images_in_file_order(labels):
    assert labels.images() == ["stim_000", "stim_001", "stim_002"]


def test_tricky_labels_stay_text(labels):
    values = labels.metadata["label"].tolist()
    for word in ("2", "nan", "NA", "none"):
        assert word in values
    assert not labels.metadata["label"].isna().any()
    assert all(isinstance(v, str) for v in values)


def test_rating_columns_are_nullable_integers(labels):
    meta = labels.metadata
    assert meta["label_idx"].dtype == "int64"
    assert meta["share"].dtype == "Int64"
    author = meta[meta["source"] == "author"]
    assert author["share"].isna().all()
    assert author["category"].isna().all()
    assert author["clicks_good"].isna().all()
    rated = meta[meta["source"] != "author"]
    assert not rated["share"].isna().any()
    assert not rated["category"].isna().any()
    first = meta.iloc[0]
    assert first["share"] == 100
    assert first["category"] == "seen by most"


# ── per-image access ──────────────────────────────────────────


def test_list_in_rank_order(labels):
    assert labels.list("stim_000") == ["dog", "grass", "2"]
    # The file holds stim_001's rank 2 before rank 1.
    assert labels.list("stim_001") == ["person", "nan", "NA", "none"]
    assert labels.list("stim_002") == ["circle", "red"]


def test_get_returns_sorted_rows(labels):
    rows = labels.get("stim_001")
    assert rows["label_idx"].tolist() == [1, 2, 3, 4]
    assert rows.index.tolist() == [0, 1, 2, 3]
    assert set(rows["image_name"]) == {"stim_001"}


def test_unknown_image_raises(labels):
    with pytest.raises(KeyError, match="stim_999"):
        labels.list("stim_999")
    with pytest.raises(KeyError, match="stim_999"):
        labels.get("stim_999")


# ── filters on one image ──────────────────────────────────────


@pytest.mark.parametrize("seen_by, expected", [
    (None, ["dog", "grass", "2"]),
    ("most", ["dog"]),
    ("half", ["dog", "grass"]),
    ("few", ["dog", "grass", "2"]),
    ("none", ["dog", "grass", "2"]),
])
def test_seen_by_keeps_that_level_and_above(labels, seen_by, expected):
    assert labels.list("stim_000", seen_by=seen_by) == expected


def test_seen_by_skips_lower_levels_between_higher_ones(labels):
    # stim_001: person (most), nan (none), NA (half), none (few).
    assert labels.list("stim_001", seen_by="most") == ["person"]
    assert labels.list("stim_001", seen_by="half") == ["person", "NA"]
    assert labels.list("stim_001", seen_by="few") == [
        "person", "NA", "none",
    ]


def test_seen_by_full_text_and_case(labels):
    assert labels.list("stim_000", seen_by="seen by half") == [
        "dog", "grass",
    ]
    assert labels.list("stim_000", seen_by=" Half ") == ["dog", "grass"]


def test_author_labels_pass_seen_by(labels):
    assert labels.list("stim_002", seen_by="most") == ["circle", "red"]


@pytest.mark.parametrize("max_rank, expected", [
    (1, ["dog"]),
    (2, ["dog", "grass"]),
    (15, ["dog", "grass", "2"]),
])
def test_max_rank(labels, max_rank, expected):
    assert labels.list("stim_000", max_rank=max_rank) == expected


def test_max_rank_uses_file_rank_with_seen_by(labels):
    # "NA" is seen by half but has rank 3, so max_rank=2 drops it.
    assert labels.list("stim_001", seen_by="half", max_rank=2) == ["person"]
    assert labels.list("stim_002", seen_by="most", max_rank=1) == ["circle"]


def test_get_with_filters_returns_filtered_rows(labels):
    rows = labels.get("stim_001", seen_by="half")
    assert rows["label"].tolist() == ["person", "NA"]
    assert rows["category"].tolist() == ["seen by most", "seen by half"]
    assert rows.index.tolist() == [0, 1]


@pytest.mark.parametrize("bad", ["all", "seen by all", "present", ""])
def test_invalid_seen_by_raises(labels, bad):
    with pytest.raises(ValueError, match="seen_by must be"):
        labels.list("stim_000", seen_by=bad)


def test_seen_by_wrong_type_raises(labels):
    with pytest.raises(TypeError, match="seen_by"):
        labels.list("stim_000", seen_by=3)


@pytest.mark.parametrize("bad, error", [
    (0, ValueError), (-1, ValueError), ("2", TypeError),
    (1.5, TypeError), (True, TypeError),
])
def test_invalid_max_rank_raises(labels, bad, error):
    with pytest.raises(error, match="max_rank"):
        labels.list("stim_000", max_rank=bad)


# ── search: images_with ───────────────────────────────────────

# "dog" sits on six images at different ranks and levels. The file
# order is NOT alphabetical (stim_004 first), so ties must follow the
# file (= dataset) order, not the names.
#   stim_004  rank 2, seen by most
#   stim_001  rank 1, seen by most
#   stim_000  rank 2, seen by half
#   stim_003  rank 1, seen by few   (+ fence, seen by none)
#   stim_002  rank 3, seen by none
#   stim_005  rank 2, author (not rated)
SEARCH_CSV = HEADER + """\
stim_004,1,grass,model,seen by most,100,4,0,0,0
stim_004,2,dog,human,seen by most,75,3,0,1,0
stim_001,1,dog,model,seen by most,100,4,0,0,0
stim_001,2,ball,model,seen by half,50,2,0,2,0
stim_000,1,cat,model,seen by most,100,4,0,0,0
stim_000,2,dog,model,seen by half,50,2,0,2,0
stim_003,1,dog,model,seen by few,25,1,0,3,0
stim_003,2,fence,model,seen by none,0,0,0,4,0
stim_002,1,tree,model,seen by most,100,4,0,0,0
stim_002,2,grass,model,seen by most,75,3,0,1,0
stim_002,3,dog,filler,seen by none,0,0,0,4,0
stim_005,1,circle,author,,,,,,
stim_005,2,dog,author,,,,,,
"""


@pytest.fixture
def search_labels(tmp_path):
    _write_labels(tmp_path, SEARCH_CSV)
    return Labels(data_dir=tmp_path)


def test_images_with_orders_by_rank_then_dataset_order(search_labels):
    assert search_labels.images_with("dog") == [
        "stim_001", "stim_003",              # rank 1, file order
        "stim_004", "stim_000", "stim_005",  # rank 2, file order
        "stim_002",                          # rank 3
    ]


@pytest.mark.parametrize("seen_by, expected", [
    ("most", ["stim_001", "stim_004", "stim_005"]),
    ("half", ["stim_001", "stim_004", "stim_000", "stim_005"]),
    ("few", ["stim_001", "stim_003", "stim_004", "stim_000", "stim_005"]),
    ("none", ["stim_001", "stim_003", "stim_004", "stim_000", "stim_005",
              "stim_002"]),
])
def test_images_with_seen_by(search_labels, seen_by, expected):
    assert search_labels.images_with("dog", seen_by=seen_by) == expected


def test_images_with_max_rank(search_labels):
    assert search_labels.images_with("dog", max_rank=1) == [
        "stim_001", "stim_003",
    ]
    assert search_labels.images_with(
        "dog", seen_by="most", max_rank=1,
    ) == ["stim_001"]


def test_images_with_other_label_and_ties(search_labels):
    # grass: rank 1 on stim_004, rank 2 on stim_002.
    assert search_labels.images_with("grass") == ["stim_004", "stim_002"]


def test_images_with_filters_can_leave_nothing(search_labels):
    assert search_labels.images_with("fence") == ["stim_003"]
    assert search_labels.images_with("fence", seen_by="few") == []


def test_images_with_matches_exactly(search_labels):
    with pytest.raises(KeyError, match="Close matches.*'dog'"):
        search_labels.images_with("Dog")
    with pytest.raises(KeyError, match="Close matches.*'dog'"):
        search_labels.images_with("dgo")
    with pytest.raises(KeyError, match="No image carries the label 'dogs"):
        search_labels.images_with("dogs ")


def test_images_with_hint_lists_qualified_labels_first(tmp_path):
    _write_labels(tmp_path, SEARCH_CSV.replace(
        "stim_001,2,ball,", "stim_001,2,bat (animal),",
    ).replace("stim_000,1,cat,", "stim_000,1,bat (baseball),"))
    labels = Labels(data_dir=tmp_path)
    with pytest.raises(KeyError) as info:
        labels.images_with("bat")
    message = str(info.value)
    assert "Close matches: ['bat (animal)', 'bat (baseball)'" in message


def test_images_with_unknown_label_without_matches(search_labels):
    with pytest.raises(KeyError, match="lowercase and matched exactly"):
        search_labels.images_with("xylophone")


def test_images_with_needs_one_string(search_labels):
    with pytest.raises(TypeError, match="one label"):
        search_labels.images_with(["dog", "cat"])


def test_images_with_invalid_filters_raise(search_labels):
    with pytest.raises(ValueError, match="seen_by must be"):
        search_labels.images_with("dog", seen_by="all")
    with pytest.raises(ValueError, match="max_rank"):
        search_labels.images_with("dog", max_rank=0)


def test_images_with_tricky_label_text(labels):
    assert labels.images_with("2") == ["stim_000"]
    assert labels.images_with("nan") == ["stim_001"]
    assert labels.images_with("NA") == ["stim_001"]


# ── Stimuli hub ───────────────────────────────────────────────


def test_stim_labels_hub(synthetic_data_dir):
    _write_labels(synthetic_data_dir)
    stim = Stimuli(data_dir=synthetic_data_dir)
    assert stim.labels.list("stim_000") == ["dog", "grass", "2"]
    assert stim.labels is stim.labels  # cached
    known = set(stim.metadata["image_name"])
    assert set(stim.labels.images()) <= known


# ── Subject: sub.labels ───────────────────────────────────────


@pytest.fixture
def labeled_subject(synthetic_data_dir, monkeypatch):
    """Synthetic sub-01 with SEARCH_CSV as the labels file."""
    _write_labels(synthetic_data_dir, SEARCH_CSV)
    config_home = synthetic_data_dir / ".." / "labels_cfg"
    config_home.mkdir(exist_ok=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    from laion_fmri.config import dataset_initialize
    dataset_initialize(str(synthetic_data_dir))
    return load_subject("sub-01")


def _expected_session_mask(images):
    """Hand-built mask: each session shows stim_000..stim_019, in that
    order, N_REPS_PER_STIMULUS times."""
    return np.array([
        f"stim_{i:03d}" in images
        for _ in range(N_REPS_PER_STIMULUS)
        for i in range(N_STIMULI)
    ])


def test_sub_labels_list_and_for_image(labeled_subject):
    sub = labeled_subject
    assert sub.metadata.iloc[1]["image_name"] == "stim_001"
    assert sub.labels.list(1) == ["dog", "ball"]
    assert sub.labels.list(1, seen_by="most") == ["dog"]
    rows = sub.labels.for_image(1)
    assert rows["label"].tolist() == ["dog", "ball"]
    assert set(rows["image_name"]) == {"stim_001"}


def test_trial_mask_has_one_entry_per_beta_row(labeled_subject):
    sub = labeled_subject
    for ses in sub.get_sessions():
        betas = sub.get_betas(ses)
        mask = sub.labels.trial_mask("dog", session=ses)
        assert mask.dtype == bool
        assert mask.shape == (betas.shape[0],)


@pytest.mark.parametrize("kwargs, images", [
    ({}, {"stim_000", "stim_001", "stim_002", "stim_003", "stim_004",
          "stim_005"}),
    ({"seen_by": "most"}, {"stim_001", "stim_004", "stim_005"}),
    ({"max_rank": 1}, {"stim_001", "stim_003"}),
    ({"seen_by": "most", "max_rank": 1}, {"stim_001"}),
])
def test_trial_mask_matches_hand_built_mask(labeled_subject, kwargs, images):
    sub = labeled_subject
    ses = sub.get_sessions()[0]
    mask = sub.labels.trial_mask("dog", session=ses, **kwargs)
    np.testing.assert_array_equal(mask, _expected_session_mask(images))


def test_trial_mask_selects_the_matching_betas(labeled_subject):
    sub = labeled_subject
    ses = sub.get_sessions()[0]
    betas = sub.get_betas(ses)
    mask = sub.labels.trial_mask("dog", session=ses, seen_by="most")
    dog_betas = betas[mask]
    assert dog_betas.shape == (3 * N_REPS_PER_STIMULUS, betas.shape[1])
    trials = sub.metadata[sub.metadata["session"] == ses]
    shown = set(trials["image_name"].to_numpy()[mask])
    assert shown == {"stim_001", "stim_004", "stim_005"}


def test_trial_mask_without_session_covers_all_trials(labeled_subject):
    sub = labeled_subject
    full = sub.labels.trial_mask("dog", seen_by="most")
    assert full.shape == (len(sub.metadata),)
    per_session = np.concatenate([
        sub.labels.trial_mask("dog", session=s, seen_by="most")
        for s in sub.get_sessions()
    ])
    np.testing.assert_array_equal(full, per_session)


def test_trial_mask_errors(labeled_subject):
    sub = labeled_subject
    with pytest.raises(ValueError, match="Unknown session 'ses-99'"):
        sub.labels.trial_mask("dog", session="ses-99")
    with pytest.raises(KeyError, match="Close matches"):
        sub.labels.trial_mask("dgo", session=sub.get_sessions()[0])
    with pytest.raises(ValueError, match="seen_by must be"):
        sub.labels.trial_mask("dog", seen_by="all")


def test_sub_labels_without_labels_file(synthetic_data_dir, monkeypatch):
    config_home = synthetic_data_dir / ".." / "nolabels_cfg"
    config_home.mkdir(exist_ok=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    from laion_fmri.config import dataset_initialize
    dataset_initialize(str(synthetic_data_dir))
    sub = load_subject("sub-01")
    assert len(sub.metadata) > 0          # the rest still works
    with pytest.raises(FileNotFoundError, match="download-labels"):
        sub.labels.trial_mask("dog")


def test_stim_without_labels_file_still_works(synthetic_data_dir):
    """No labels file: everything else works; only .labels raises."""
    stim = Stimuli(data_dir=synthetic_data_dir)
    assert len(stim.metadata) > 0
    assert len(stim.images) == len(stim.metadata)
    with pytest.raises(FileNotFoundError, match="download-labels"):
        _ = stim.labels
