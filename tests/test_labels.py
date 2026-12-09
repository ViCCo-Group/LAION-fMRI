"""Tests for the per-stimulus labels reader (laion_fmri.labels)."""

import re
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from laion_fmri._errors import DataNotDownloadedError
from laion_fmri._paths import (
    label_dictionary_path,
    labels_path,
    stimuli_h5_path,
    stimuli_metadata_path,
    trialinfo_path,
)
from laion_fmri.labels import Labels
from laion_fmri.stimuli import Stimuli
from laion_fmri.subject import load_subject
from tests.conftest import N_REPS_PER_STIMULUS, N_SHARED, N_STIMULI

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


def test_label_dictionary_path():
    assert label_dictionary_path("/data") == Path(
        "/data/stimuli/task-images_desc-labeldictionary.csv"
    )


def test_package_exports():
    import laion_fmri
    from laion_fmri.download import download_labels

    assert laion_fmri.Labels is Labels
    assert laion_fmri.download_labels is download_labels
    assert {"Labels", "download_labels"} <= set(laion_fmri.__all__)


def test_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError, match="download-labels"):
        Labels(data_dir=tmp_path)


def test_data_dir_expands_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # "~" on Windows
    _write_labels(tmp_path / "data")
    labels = Labels(data_dir="~/data")
    assert labels.data_dir == tmp_path / "data"
    assert labels.list("stim_000") == ["dog", "grass", "2"]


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
    assert search_labels.images_with("dog", abstract="include") == [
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
    assert search_labels.images_with(
        "dog", seen_by=seen_by, abstract="include",
    ) == expected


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


# ── search by category ────────────────────────────────────────

# Labels for the category tests. File (= dataset) order starts with
# stim_003 on purpose.
#   stim_003  grass r1 most, beagle r2 most
#   stim_000  dog r1 most, cat r2 half
#   stim_001  tree r1 most, man r2 few
#   stim_002  crowd r1 most, beagle r2 none
#   stim_004  cat r1 most, woman r2 half
#   stim_005  circle r1 author, dog r2 author
CATEGORY_CSV = HEADER + """\
stim_003,1,grass,model,seen by most,100,4,0,0,0
stim_003,2,beagle,model,seen by most,75,3,0,1,0
stim_000,1,dog,model,seen by most,100,4,0,0,0
stim_000,2,cat,model,seen by half,50,2,0,2,0
stim_001,1,tree,model,seen by most,100,4,0,0,0
stim_001,2,man,model,seen by few,25,1,0,3,0
stim_002,1,crowd,model,seen by most,100,4,0,0,0
stim_002,2,beagle,filler,seen by none,0,0,0,4,0
stim_004,1,cat,model,seen by most,100,4,0,0,0
stim_004,2,woman,human,seen by half,50,2,0,2,0
stim_005,1,circle,author,,,,,,
stim_005,2,dog,author,,,,,,
"""

# Dictionary for CATEGORY_CSV. The nesting:
#   animal -> dog, cat, gopher, pet      (animal is also a label)
#   pet    -> dog, cat, animal           (loop: animal <-> pet)
#   dog    -> beagle                     (dog is a label and a category)
#   human  -> man, woman;  group of people -> crowd   ("people" alias)
#   plant  -> grass, tree
# gopher is on no image. "none" and "NA" check that labels stay text.
DICTIONARY_CSV = """\
label,source,things_id,mscoco_id,things_category,laion_category,n_images
NA,human,,,,,0
animal,THINGS,animal,,pet,,0
beagle,THINGS,beagle,,dog,,2
cat,THINGS;MSCOCO,cat,cat,animal;pet,,2
circle,author,,,,,1
crowd,LAION,,,,group of people,1
dog,THINGS;MSCOCO,dog,dog,animal;pet,,2
gopher,human,,,,animal,0
grass,THINGS,grass,,plant,,1
man,THINGS,man,,human,,1
none,human,,,,,0
pet,LAION,,,,animal,0
tree,THINGS,tree,,plant,,1
woman,THINGS,woman,,human;female,,1
"""


def _write_dictionary(data_dir, text=DICTIONARY_CSV):
    path = label_dictionary_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.fixture
def cat_labels(tmp_path):
    _write_labels(tmp_path, CATEGORY_CSV)
    _write_dictionary(tmp_path)
    return Labels(data_dir=tmp_path)


def test_category_includes_the_word_and_the_labels_under_it(cat_labels):
    # dog itself (stim_000 r1, stim_005 r2) + beagle (stim_003, stim_002)
    assert cat_labels.images_with(category="dog", abstract="include") == [
        "stim_000",                          # rank 1
        "stim_003", "stim_002", "stim_005",  # rank 2, file order
    ]


def test_category_follows_the_nesting_down_and_survives_loops(cat_labels):
    # animal -> dog -> beagle, and animal <-> pet loop.
    expected = ["stim_000", "stim_004", "stim_003", "stim_002", "stim_005"]
    assert cat_labels.images_with(category="animal",
                                  abstract="include") == expected
    assert cat_labels.images_with(category="pet",
                                  abstract="include") == expected


def test_category_counts_each_image_once_at_its_best_rank(cat_labels):
    # stim_000 carries dog (r1) and cat (r2): listed once, as rank 1.
    images = cat_labels.images_with(category="animal")
    assert images.count("stim_000") == 1
    assert images.index("stim_000") == 0


def test_category_people_alias(cat_labels):
    # human (man, woman) + group of people (crowd)
    assert cat_labels.images_with(category="people") == [
        "stim_002", "stim_001", "stim_004",
    ]
    assert cat_labels.images_with(category="human") == [
        "stim_001", "stim_004",
    ]


@pytest.mark.parametrize("kwargs, expected", [
    ({"category": "people", "seen_by": "half"}, ["stim_002", "stim_004"]),
    ({"category": "people", "max_rank": 1}, ["stim_002"]),
    ({"category": "dog", "seen_by": "most"},
     ["stim_000", "stim_003", "stim_005"]),
    ({"category": "animal", "max_rank": 1}, ["stim_000", "stim_004"]),
])
def test_category_with_filters(cat_labels, kwargs, expected):
    assert cat_labels.images_with(**kwargs, abstract="include") == expected


def test_category_filters_apply_per_label_row(tmp_path):
    # stim_000: dog r1 seen by few, beagle r2 seen by most. With
    # seen_by="most" only beagle counts, so stim_000 moves to rank 2.
    _write_labels(tmp_path, HEADER + """\
stim_000,1,dog,model,seen by few,25,1,0,3,0
stim_000,2,beagle,model,seen by most,100,4,0,0,0
stim_001,1,beagle,model,seen by most,100,4,0,0,0
""")
    _write_dictionary(tmp_path)
    labels = Labels(data_dir=tmp_path)
    assert labels.images_with(category="dog") == ["stim_000", "stim_001"]
    assert labels.images_with(category="dog", seen_by="most") == [
        "stim_001", "stim_000",
    ]


def test_label_search_stays_exact_and_warns_for_category_words(cat_labels):
    with pytest.warns(UserWarning, match=r"category='dog'.*") as record:
        assert cat_labels.images_with("dog", abstract="include") == [
            "stim_000", "stim_005"]
    assert "1 label(s) under it" in str(record[0].message)


def test_numpy_strings_work_and_read_as_plain_text(cat_labels):
    # Names taken from a numpy array are numpy.str_; messages show them
    # as plain strings ('dog', not np.str_('dog')).
    word = np.array(["dog"])[0]
    with pytest.warns(UserWarning, match="^'dog' is also") as record:
        assert cat_labels.images_with(word, abstract="include") == [
            "stim_000", "stim_005"]
    assert "np.str_" not in str(record[0].message)
    assert cat_labels.images_with(category=word, abstract="include") == (
        cat_labels.images_with(category="dog", abstract="include"))
    for call in (
        lambda: cat_labels.images_with(np.str_("Dog")),
        lambda: cat_labels.images_with(category=np.str_("Dog")),
        lambda: cat_labels.members(np.str_("Dog")),
        lambda: cat_labels.categories_of(np.str_("Dog")),
        lambda: cat_labels.list(np.str_("stim_999")),
    ):
        with pytest.raises(KeyError) as info:
            call()
        assert "np.str_" not in str(info.value)
    assert cat_labels.list(np.str_("stim_000")) == cat_labels.list(
        "stim_000")
    assert cat_labels.find(np.str_("beag")) == ["beagle"]


def test_label_search_does_not_warn_for_plain_labels(cat_labels):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert cat_labels.images_with("cat") == ["stim_004", "stim_000"]
        assert cat_labels.images_with("grass") == ["stim_003"]


@pytest.mark.parametrize("word", ["people", "human"])
def test_label_search_for_a_category_word_points_to_category(
    cat_labels, word,
):
    # "people" and "human" are no labels. ("animal" is a label on no
    # image: it gives an empty result and warns, see further down.)
    with pytest.raises(KeyError, match=f"use category='{word}'"):
        cat_labels.images_with(word)


def test_unknown_category_raises_with_close_matches(cat_labels):
    with pytest.raises(KeyError, match=r"No category 'anmal'.*'animal'"):
        cat_labels.images_with(category="anmal")
    with pytest.raises(KeyError, match=r"Close categories: \['people'"):
        cat_labels.images_with(category="peple")


def test_category_that_is_only_a_label_points_to_label_search(cat_labels):
    with pytest.raises(KeyError, match=r"'grass' is a label, not a categ"):
        cat_labels.images_with(category="grass")


def test_search_takes_label_or_category_not_both(cat_labels):
    with pytest.raises(TypeError, match="label or category, not both"):
        cat_labels.images_with(label="dog", category="dog")
    # neither: every image of the subset (abstract images left out)
    assert cat_labels.images_with() == [
        "stim_003", "stim_000", "stim_001", "stim_002", "stim_004"]


def test_category_must_be_a_string(cat_labels):
    with pytest.raises(TypeError, match="one category name"):
        cat_labels.images_with(category=["dog", "cat"])


def test_category_needs_the_dictionary_but_labels_do_not(search_labels):
    # No dictionary file: label search works (and cannot warn), category
    # search says how to get the file.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert search_labels.images_with("dog", max_rank=1) == [
            "stim_001", "stim_003",
        ]
    with pytest.raises(FileNotFoundError, match="download-labels"):
        search_labels.images_with(category="dog")
    # The alias is known without the file and still asks for it.
    with pytest.raises(FileNotFoundError, match="download-labels"):
        search_labels.images_with(category="people")


def test_dictionary_not_read_for_per_image_access(cat_labels):
    cat_labels.list("stim_000")
    cat_labels.get("stim_004", seen_by="most")
    assert cat_labels._dictionary is None
    cat_labels.images_with(category="dog")
    assert cat_labels._dictionary is not None


# ── dictionary helpers ────────────────────────────────────────


def test_dictionary_table(cat_labels):
    d = cat_labels.dictionary
    assert d is cat_labels.dictionary          # cached
    assert list(d.columns) == [
        "label", "source", "things_id", "mscoco_id", "things_category",
        "laion_category", "n_images",
    ]
    assert len(d) == 14
    assert d["n_images"].dtype == "Int64"
    # Labels stay text; empty ids and categories are missing.
    assert {"NA", "none"} <= set(d["label"])
    crowd = d.set_index("label").loc["crowd"]
    assert pd.isna(crowd["things_id"]) and pd.isna(crowd["things_category"])
    assert crowd["laion_category"] == "group of people"
    assert d.loc[d["things_id"].notna(), "label"].tolist() == [
        "animal", "beagle", "cat", "dog", "grass", "man", "tree", "woman",
    ]


def test_categories(cat_labels):
    assert cat_labels.categories() == [
        "animal", "dog", "female", "group of people", "human", "people",
        "pet", "plant",
    ]


@pytest.mark.parametrize("label, expected", [
    ("cat", ["animal", "pet"]),
    ("woman", ["human", "female"]),
    ("crowd", ["group of people"]),
    ("beagle", ["dog"]),                  # direct only, not "animal"
    ("gopher", ["animal"]),               # in the dictionary, on no image
    ("circle", []),                       # author label, no category
])
def test_categories_of(cat_labels, label, expected):
    assert cat_labels.categories_of(label) == expected


def test_categories_of_unknown_label(cat_labels):
    with pytest.raises(KeyError, match=r"No label 'dgo'.*'dog'"):
        cat_labels.categories_of("dgo")
    with pytest.raises(TypeError, match="one label"):
        cat_labels.categories_of(["dog"])


@pytest.mark.parametrize("category, expected", [
    ("dog", ["beagle", "dog"]),
    ("animal", ["animal", "beagle", "cat", "dog", "gopher", "pet"]),
    ("pet", ["animal", "beagle", "cat", "dog", "gopher", "pet"]),
    ("people", ["crowd", "man", "woman"]),
    ("female", ["woman"]),
])
def test_members(cat_labels, category, expected):
    assert cat_labels.members(category) == expected


def test_members_matches_category_search(cat_labels):
    for category in cat_labels.categories():
        expected = set()
        for label in cat_labels.members(category):
            if label in cat_labels.metadata["label"].values:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    expected |= set(cat_labels.images_with(label))
        assert set(cat_labels.images_with(category=category)) == expected


def test_members_errors(cat_labels):
    with pytest.raises(KeyError, match="'grass' is a label, not a categ"):
        cat_labels.members("grass")
    with pytest.raises(KeyError, match=r"Close categories: \['animal'"):
        cat_labels.members("animl")


# ── word lists ────────────────────────────────────────────────

# Real cases in small: THINGS names differ from labels ("walker2"), two
# labels share one THINGS name ("cooker"), a THINGS name is spelled like
# another label of ours ("arrow" is THINGS for "arrow (weapon)", while
# the label "arrow" is a sign), MS-COCO renames "bike" to "bicycle".
WORDLIST_CSV = HEADER + """\
stim_000,1,baby walker,model,seen by most,100,4,0,0,0
stim_000,2,cooker,model,seen by half,50,2,0,2,0
stim_000,3,crock pot,human,seen by few,25,1,0,3,0
stim_000,4,arrow,model,seen by most,75,3,0,1,0
stim_001,1,arrow (weapon),model,seen by most,100,4,0,0,0
stim_001,2,bike,model,seen by most,75,3,0,1,0
stim_002,1,crock pot,model,seen by most,100,4,0,0,0
stim_002,2,nail art,model,seen by half,50,2,0,2,0
stim_002,3,selfie,recovered,seen by few,25,1,0,3,0
stim_003,1,circle,author,,,,,,
stim_003,2,red,author,,,,,,
"""

WORDLIST_DICTIONARY_CSV = """\
label,source,things_id,mscoco_id,things_category,laion_category,n_images
arrow,LAION,,,,sign,1
arrow (weapon),THINGS,arrow,,weapon,,1
baby walker,THINGS,walker2,,baby equipment,,1
bike,THINGS;MSCOCO,bike,bicycle,vehicle,,1
circle,author,,,,,1
cooker,THINGS,cooker,,kitchen appliance,,1
crock pot,LAION,cooker,,,kitchen appliance;brand,2
nail art,LAION,,,,artwork,1
red,author,,,,,1
selfie,human,,,,photo,1
"""


@pytest.fixture
def wl_labels(tmp_path):
    _write_labels(tmp_path, WORDLIST_CSV)
    _write_dictionary(tmp_path, WORDLIST_DICTIONARY_CSV)
    return Labels(data_dir=tmp_path)


@pytest.mark.parametrize("image, word_list, expected", [
    ("stim_000", None, ["baby walker", "cooker", "crock pot", "arrow"]),
    ("stim_000", "THINGS", ["walker2", "cooker"]),   # cooker once
    ("stim_000", "things", ["walker2", "cooker"]),   # any case
    ("stim_000", "LAION", ["crock pot", "arrow"]),
    ("stim_001", "THINGS", ["arrow", "bike"]),
    ("stim_001", "MSCOCO", ["bicycle"]),
    ("stim_002", "human", ["selfie"]),
    ("stim_003", "author", ["circle", "red"]),
    ("stim_003", "THINGS", []),
])
def test_list_with_word_list(wl_labels, image, word_list, expected):
    assert wl_labels.list(image, word_list=word_list) == expected


def test_list_word_list_combines_with_filters(wl_labels):
    assert wl_labels.list("stim_000", word_list="THINGS", seen_by="most") \
        == ["walker2"]
    assert wl_labels.list("stim_000", word_list="LAION", max_rank=3) \
        == ["crock pot"]


def test_get_with_word_list_adds_the_id_column(wl_labels):
    rows = wl_labels.get("stim_000", word_list="THINGS")
    assert rows["label"].tolist() == ["baby walker", "cooker", "crock pot"]
    assert rows["things_id"].tolist() == ["walker2", "cooker", "cooker"]
    assert rows["share"].tolist() == [100, 50, 25]      # ratings kept
    coco = wl_labels.get("stim_001", word_list="MSCOCO")
    assert coco["mscoco_id"].tolist() == ["bicycle"]
    laion = wl_labels.get("stim_000", word_list="LAION")
    assert "things_id" not in laion.columns
    assert list(wl_labels.get("stim_000").columns) == list(
        wl_labels.metadata.columns
    )


@pytest.mark.parametrize("label, word_list, expected", [
    ("walker2", "THINGS", ["stim_000"]),
    ("cooker", "THINGS", ["stim_002", "stim_000"]),    # cooker + crock pot
    ("arrow", None, ["stim_000"]),                     # our label (sign)
    ("arrow", "THINGS", ["stim_001"]),                 # THINGS arrow
    ("bicycle", "MSCOCO", ["stim_001"]),
    ("crock pot", "LAION", ["stim_002", "stim_000"]),
    ("selfie", "human", ["stim_002"]),
])
# Plain "arrow" warns that "arrow (weapon)" exists (tested further down).
@pytest.mark.filterwarnings("ignore:This search uses the label")
def test_images_with_word_list(wl_labels, label, word_list, expected):
    assert wl_labels.images_with(label, word_list=word_list) == expected


@pytest.mark.parametrize("label, word_list, message", [
    ("baby walker", "THINGS", "In THINGS the label 'baby walker' is named "
                              "'walker2'"),
    ("bike", "MSCOCO", "In MSCOCO the label 'bike' is named 'bicycle'"),
    ("nail art", "THINGS", "'nail art' is a label, but not in the THINGS"),
    ("cooker", "LAION", "'cooker' is a label, but not in the LAION"),
    ("walker", "THINGS", r"Close matches: \['walker2'"),   # sense first
])
def test_images_with_word_list_errors(wl_labels, label, word_list, message):
    with pytest.raises(KeyError, match=message):
        wl_labels.images_with(label, word_list=word_list)


def test_category_search_with_word_list(wl_labels):
    assert wl_labels.images_with(
        category="kitchen appliance", word_list="LAION",
    ) == ["stim_002", "stim_000"]
    assert wl_labels.images_with(
        category="kitchen appliance", word_list="MSCOCO",
    ) == []
    assert wl_labels.images_with(category="weapon", word_list="THINGS") \
        == ["stim_001"]


@pytest.mark.parametrize("category, word_list, expected", [
    ("kitchen appliance", None, ["cooker", "crock pot"]),
    ("kitchen appliance", "THINGS", ["cooker"]),       # both are "cooker"
    ("kitchen appliance", "LAION", ["crock pot"]),
    ("vehicle", "MSCOCO", ["bicycle"]),
    ("sign", "THINGS", []),
])
def test_members_with_word_list(wl_labels, category, word_list, expected):
    assert wl_labels.members(category, word_list=word_list) == expected


@pytest.mark.parametrize("bad, error", [
    ("COCO", ValueError), ("", ValueError), (3, TypeError),
])
def test_invalid_word_list(wl_labels, bad, error):
    with pytest.raises(error, match="word_list must be"):
        wl_labels.list("stim_000", word_list=bad)
    with pytest.raises(error, match="word_list must be"):
        wl_labels.images_with("cooker", word_list=bad)


def test_word_list_needs_the_dictionary(search_labels):
    with pytest.raises(FileNotFoundError, match="download-labels"):
        search_labels.list("stim_001", word_list="THINGS")
    with pytest.raises(FileNotFoundError, match="download-labels"):
        search_labels.images_with("dog", word_list="THINGS")


def test_helpers_need_the_dictionary_file(search_labels):
    with pytest.raises(FileNotFoundError, match="download-labels"):
        _ = search_labels.dictionary
    for call in (
        search_labels.categories,
        lambda: search_labels.categories_of("dog"),
        lambda: search_labels.members("dog"),
    ):
        with pytest.raises(FileNotFoundError, match="download-labels"):
            call()


# ── find: how is a label spelled? ─────────────────────────────


@pytest.mark.parametrize("text, word_list, expected", [
    ("arrow", None, ["arrow", "arrow (weapon)"]),
    ("ARROW", None, ["arrow", "arrow (weapon)"]),      # case ignored
    ("(weapon)", None, ["arrow (weapon)"]),
    ("walker", None, ["baby walker"]),
    ("cook", None, ["cooker"]),
    (" ", None, ["arrow (weapon)", "baby walker", "crock pot", "nail art"]),
    ("zebra", None, []),
    ("walker", "THINGS", ["walker2"]),                 # THINGS names
    ("baby", "THINGS", []),                            # matched on them
    ("cook", "things", ["cooker"]),                    # one id, once
    ("o", "LAION", ["arrow", "crock pot"]),
    ("bi", "MSCOCO", ["bicycle"]),
    ("e", "author", ["circle", "red"]),
])
def test_find(wl_labels, text, word_list, expected):
    assert wl_labels.find(text, word_list=word_list,
                          abstract="include") == expected


def test_find_only_labels_that_images_carry(cat_labels):
    assert "gopher" in set(cat_labels.dictionary["label"])
    assert cat_labels.find("goph") == []
    assert cat_labels.find("goph", word_list="human") == []


def test_find_errors(search_labels):
    with pytest.raises(TypeError, match="string"):
        search_labels.find(3)
    with pytest.raises(TypeError, match="string"):
        search_labels.find(None)
    with pytest.raises(ValueError, match="empty"):
        search_labels.find("")
    assert search_labels.find("do") == ["dog"]        # no dictionary needed
    with pytest.raises(FileNotFoundError, match="download-labels"):
        search_labels.find("do", word_list="THINGS")


def test_find_invalid_word_list(wl_labels):
    with pytest.raises(ValueError, match="word_list"):
        wl_labels.find("dog", word_list="WordNet")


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


def test_subjects_share_one_labels_reader(labeled_subject):
    other = load_subject("sub-01")
    assert other is not labeled_subject
    assert other.labels._labels() is labeled_subject.labels._labels()


def test_a_new_subject_reads_changed_label_files(labeled_subject,
                                                 synthetic_data_dir):
    old = labeled_subject.labels._labels()
    before = labeled_subject.labels.list(0)
    # A new download replaces the file (here: stim_000 gets a new label).
    _write_labels(synthetic_data_dir, SEARCH_CSV.replace(
        "stim_000,1,cat,", "stim_000,1,zebra,"))
    fresh = load_subject("sub-01")
    assert fresh.labels._labels() is not old
    trials = fresh.metadata
    first = int(np.flatnonzero(trials["image_name"] == "stim_000")[0])
    assert fresh.labels.list(first)[0] == "zebra"
    # A subject made before the download keeps the reader it has.
    assert labeled_subject.labels.list(0) == before
    assert labeled_subject.labels._labels() is old


def test_a_new_subject_reads_a_changed_dictionary(category_subject,
                                                  synthetic_data_dir):
    old = category_subject.labels._labels()
    _ = old.dictionary
    path = label_dictionary_path(synthetic_data_dir)
    path.write_text(path.read_text() + "zebra,LAION,,,,animal,0\n")
    fresh = load_subject("sub-01")
    assert fresh.labels._labels() is not old
    assert "zebra" in fresh.labels._labels().members("animal")


def test_the_shared_reader_goes_with_its_last_subject(labeled_subject):
    import gc
    import weakref
    sub = load_subject("sub-01")
    reader = weakref.ref(sub.labels._labels())
    assert reader() is not None
    del sub
    gc.collect()
    assert reader() is None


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
    mask = sub.labels.trial_mask("dog", session=ses, abstract="include",
                                 **kwargs)
    np.testing.assert_array_equal(mask, _expected_session_mask(images))


def test_trial_mask_selects_the_matching_betas(labeled_subject):
    sub = labeled_subject
    ses = sub.get_sessions()[0]
    betas = sub.get_betas(ses)
    mask = sub.labels.trial_mask("dog", session=ses, seen_by="most",
                                 abstract="include")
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


@pytest.mark.parametrize("names, wanted", [
    (["a", "b", "a", "c"], {"a", "c"}),
    (["a", "b"], set()),
    ([], {"a"}),
    (np.array(["x", "y"], dtype=object), {"y", "z"}),
])
def test_in_set_matches_isin(names, wanted):
    from laion_fmri.subject import _in_set
    got = _in_set(names, wanted)
    assert got.dtype == bool
    np.testing.assert_array_equal(
        got, np.isin(np.asarray(names, dtype=object), list(wanted)),
    )


def test_trial_mask_errors(labeled_subject):
    sub = labeled_subject
    with pytest.raises(ValueError, match="Unknown session 'ses-99'"):
        sub.labels.trial_mask("dog", session="ses-99")
    with pytest.raises(KeyError, match="Close matches"):
        sub.labels.trial_mask("dgo", session=sub.get_sessions()[0])
    with pytest.raises(ValueError, match="seen_by must be"):
        sub.labels.trial_mask("dog", seen_by="all")


@pytest.fixture
def category_subject(synthetic_data_dir, monkeypatch):
    """Synthetic sub-01 with CATEGORY_CSV and its dictionary."""
    _write_labels(synthetic_data_dir, CATEGORY_CSV)
    _write_dictionary(synthetic_data_dir)
    config_home = synthetic_data_dir / ".." / "category_cfg"
    config_home.mkdir(exist_ok=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    from laion_fmri.config import dataset_initialize
    dataset_initialize(str(synthetic_data_dir))
    return load_subject("sub-01")


@pytest.mark.parametrize("kwargs, images", [
    ({"category": "people"}, {"stim_001", "stim_002", "stim_004"}),
    ({"category": "people", "seen_by": "half"}, {"stim_002", "stim_004"}),
    ({"category": "dog"}, {"stim_000", "stim_002", "stim_003", "stim_005"}),
    ({"label": "dog"}, {"stim_000", "stim_005"}),
])
def test_trial_mask_by_category(category_subject, kwargs, images):
    sub = category_subject
    ses = sub.get_sessions()[0]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")   # label "dog" warns
        mask = sub.labels.trial_mask(session=ses, abstract="include",
                                     **kwargs)
    assert mask.shape == (sub.get_betas(ses).shape[0],)
    np.testing.assert_array_equal(mask, _expected_session_mask(images))


def test_trial_mask_category_errors(category_subject):
    sub = category_subject
    with pytest.raises(TypeError, match="not both"):
        sub.labels.trial_mask("dog", category="dog",
                              session=sub.get_sessions()[0])
    with pytest.raises(KeyError, match="use category='people'"):
        sub.labels.trial_mask("people")


def test_sub_labels_with_word_list(synthetic_data_dir, monkeypatch):
    _write_labels(synthetic_data_dir, WORDLIST_CSV)
    _write_dictionary(synthetic_data_dir, WORDLIST_DICTIONARY_CSV)
    config_home = synthetic_data_dir / ".." / "wordlist_cfg"
    config_home.mkdir(exist_ok=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    from laion_fmri.config import dataset_initialize
    dataset_initialize(str(synthetic_data_dir))
    sub = load_subject("sub-01")
    assert sub.metadata.iloc[0]["image_name"] == "stim_000"
    assert sub.labels.list(0, word_list="THINGS") == ["walker2", "cooker"]
    rows = sub.labels.for_image(0, word_list="THINGS")
    assert rows["things_id"].tolist() == ["walker2", "cooker", "cooker"]
    ses = sub.get_sessions()[0]
    mask = sub.labels.trial_mask("cooker", session=ses, word_list="THINGS")
    np.testing.assert_array_equal(
        mask, _expected_session_mask({"stim_000", "stim_002"}),
    )
    mask = sub.labels.trial_mask("arrow", session=ses, word_list="THINGS")
    np.testing.assert_array_equal(mask, _expected_session_mask({"stim_001"}))


def test_sub_labels_work_without_the_stimulus_images(
    category_subject, monkeypatch,
):
    """Labels are public: trial masks must not need the image HDF5."""
    sub = category_subject

    def no_images(*args, **kwargs):
        raise FileNotFoundError("stimuli not found (no image HDF5)")

    monkeypatch.setattr("laion_fmri.stimuli.Stimuli.__init__", no_images)
    ses = sub.get_sessions()[0]
    mask = sub.labels.trial_mask(category="people", session=ses)
    np.testing.assert_array_equal(
        mask, _expected_session_mask({"stim_001", "stim_002", "stim_004"}),
    )
    assert sub.labels.list(1) == ["tree", "man"]
    assert sub._stim_handle is None            # stimuli never opened


def test_sub_labels_reuse_built_stim_labels(category_subject):
    sub = category_subject
    stim = sub._stim()                         # images are available here
    _ = stim.labels
    sub.labels.list(0)
    assert sub.labels._labels() is stim.labels


def test_open_stimulus_handle_keeps_the_shared_reader(category_subject):
    sub = category_subject
    sub._stim()                                # e.g. after sub.images
    other = load_subject("sub-01")
    assert sub.labels._labels() is other.labels._labels()
    assert "labels" not in vars(sub._stim_handle)  # no second reader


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


# ── sub.labels with and without the stimulus files ────────────

# What a user may have downloaded besides the labels and trial TSVs:
#   tsv_only        no stimulus metadata CSV, no image HDF5
#   csv_no_h5       the metadata CSV, no image HDF5
#   full            both
#   built_metadata  both, and sub.metadata was already built
SETUPS = ["tsv_only", "csv_no_h5", "full", "built_metadata"]


def _setup_subject(data_dir, setup, monkeypatch, with_labels=True):
    """sub-01 with the labels files and only the stimulus files of
    ``setup``."""
    if with_labels:
        _write_labels(data_dir, CATEGORY_CSV)
        _write_dictionary(data_dir)
    if setup in ("tsv_only", "csv_no_h5"):
        stimuli_h5_path(data_dir).unlink()
    if setup == "tsv_only":
        stimuli_metadata_path(data_dir).unlink()
    config_home = data_dir / ".." / f"{setup}_cfg"
    config_home.mkdir(exist_ok=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    from laion_fmri.config import dataset_initialize
    dataset_initialize(str(data_dir))
    sub = load_subject("sub-01")
    if setup == "built_metadata":
        assert len(sub.metadata) > 0

        def no_tsv(*args, **kwargs):
            raise AssertionError("trial TSV read although sub.metadata "
                                 "is built")

        monkeypatch.setattr(sub, "get_trial_info", no_tsv)
    return sub


PEOPLE = {"stim_001", "stim_002", "stim_004"}
N_SESSION_TRIALS = N_STIMULI * N_REPS_PER_STIMULUS


@pytest.mark.parametrize("setup", SETUPS)
def test_sub_labels_give_the_same_result_in_every_setup(
    synthetic_data_dir, monkeypatch, setup,
):
    sub = _setup_subject(synthetic_data_dir, setup, monkeypatch)
    sessions = sub.get_sessions()
    assert len(sessions) == 2
    expected = _expected_session_mask(PEOPLE)
    for ses in sessions:
        mask = sub.labels.trial_mask(category="people", session=ses)
        assert mask.dtype == bool
        np.testing.assert_array_equal(mask, expected)
    np.testing.assert_array_equal(
        sub.labels.trial_mask(category="people"),
        np.tile(expected, len(sessions)),
    )
    np.testing.assert_array_equal(
        sub.labels.trial_mask("cat", session=sessions[1], seen_by="most"),
        _expected_session_mask({"stim_004"}),
    )
    nothing = sub.labels.trial_mask("man", session=sessions[0],
                                    seen_by="most")
    assert nothing.dtype == bool and nothing.shape == (N_SESSION_TRIALS,)
    assert not nothing.any()
    assert sub.labels.list(1) == ["tree", "man"]
    assert sub.labels.list(N_SESSION_TRIALS + 1) == ["tree", "man"]
    assert sub.labels.list(np.int64(3), max_rank=1) == ["grass"]
    rows = sub.labels.for_image(N_SESSION_TRIALS + 4)
    assert rows["label"].tolist() == ["cat", "woman"]
    with pytest.raises(IndexError):
        sub.labels.list(len(sessions) * N_SESSION_TRIALS)
    if setup != "built_metadata":
        # the trial table and the stimulus files were never touched
        assert sub._trial_table_cache is None
        assert sub._stim_metadata_cache is None
        assert sub._stim_handle is None


@pytest.mark.parametrize("setup", SETUPS)
def test_sub_labels_match_the_trial_table(
    synthetic_data_dir, monkeypatch, setup,
):
    """Trial i of sub.labels is row i of sub.metadata (where it exists)."""
    sub = _setup_subject(synthetic_data_dir, setup, monkeypatch)
    if setup == "tsv_only":
        with pytest.raises(FileNotFoundError, match="download-stimuli"):
            _ = sub.metadata
        return
    meta = sub.metadata
    labelled = meta["image_name"].isin(sub.labels._labels().images())
    for i in np.flatnonzero(labelled.to_numpy()):
        assert sub.labels.list(i) == sub.labels._labels().list(
            meta["image_name"].iloc[i]
        )


@pytest.mark.parametrize("setup", ["tsv_only", "csv_no_h5"])
def test_labels_reader_needs_no_images_but_stim_does(
    synthetic_data_dir, monkeypatch, setup,
):
    _setup_subject(synthetic_data_dir, setup, monkeypatch)
    assert Labels(data_dir=synthetic_data_dir).list("stim_001") == [
        "tree", "man"]
    with pytest.raises(FileNotFoundError):
        Stimuli(data_dir=synthetic_data_dir)


def test_sub_labels_read_the_real_bucket_schema(
    synthetic_data_dir, monkeypatch,
):
    """Real events TSVs name the image in a ``label`` column."""
    sub = _setup_subject(synthetic_data_dir, "tsv_only", monkeypatch)
    for ses in sub.get_sessions():
        path = trialinfo_path(synthetic_data_dir, "sub-01", ses)
        trials = pd.read_csv(path, sep="\t")
        trials = trials.rename(columns={"stimulus_id": "label"})
        trials.to_csv(path, sep="\t", index=False)
    sub = load_subject("sub-01")
    np.testing.assert_array_equal(
        sub.labels.trial_mask(category="people", session="ses-02"),
        _expected_session_mask(PEOPLE),
    )
    assert sub.labels.list(N_SESSION_TRIALS + 1) == ["tree", "man"]


def test_sub_labels_session_is_checked_first(
    synthetic_data_dir, monkeypatch,
):
    """A wrong session is named even when nothing else is on disk."""
    sub = _setup_subject(synthetic_data_dir, "tsv_only", monkeypatch,
                         with_labels=False)
    with pytest.raises(ValueError, match="Unknown session 'ses-99'"):
        sub.labels.trial_mask("dog", session="ses-99")


def test_sub_labels_without_labels_files_and_images(
    synthetic_data_dir, monkeypatch,
):
    sub = _setup_subject(synthetic_data_dir, "tsv_only", monkeypatch,
                         with_labels=False)
    for call in (
        lambda: sub.labels.trial_mask("dog", session="ses-01"),
        lambda: sub.labels.trial_mask("dog"),
        lambda: sub.labels.list(0),
        lambda: sub.labels.for_image(0),
    ):
        with pytest.raises(FileNotFoundError, match="download-labels"):
            call()


def test_sub_labels_missing_or_unreadable_trial_tsv(
    synthetic_data_dir, monkeypatch,
):
    sub = _setup_subject(synthetic_data_dir, "tsv_only", monkeypatch)
    trialinfo_path(synthetic_data_dir, "sub-01", "ses-02").unlink()
    np.testing.assert_array_equal(        # the other session still works
        sub.labels.trial_mask(category="people", session="ses-01"),
        _expected_session_mask(PEOPLE),
    )
    with pytest.raises(DataNotDownloadedError, match="--suffix trials"):
        sub.labels.trial_mask(category="people", session="ses-02")
    with pytest.raises(DataNotDownloadedError, match="--suffix trials"):
        sub.labels.trial_mask(category="people")
    path = trialinfo_path(synthetic_data_dir, "sub-01", "ses-01")
    trials = pd.read_csv(path, sep="\t").drop(columns="stimulus_id")
    trials.to_csv(path, sep="\t", index=False)
    sub = load_subject("sub-01")
    with pytest.raises(ValueError, match="neither 'label' nor"):
        sub.labels.trial_mask(category="people", session="ses-01")


# ── trial_mask: stimuli subsets and several sessions ──────────

# Each synthetic session shows stim_000..stim_019 N_REPS_PER_STIMULUS
# times; the first N_SHARED stimuli are shared.
SHARED_TRIALS = np.array([
    i < N_SHARED
    for _ in range(N_REPS_PER_STIMULUS)
    for i in range(N_STIMULI)
])


@pytest.mark.parametrize("stimuli", ["shared", "unique"])
def test_trial_mask_with_stimuli_matches_get_betas(
    synthetic_data_dir, monkeypatch, stimuli,
):
    sub = _setup_subject(synthetic_data_dir, "full", monkeypatch)
    keep = SHARED_TRIALS if stimuli == "shared" else ~SHARED_TRIALS
    whole = _expected_session_mask(PEOPLE)
    for ses in sub.get_sessions():
        betas = sub.get_betas(ses, stimuli=stimuli)
        mask = sub.labels.trial_mask(category="people", session=ses,
                                     stimuli=stimuli)
        assert mask.dtype == bool
        assert mask.shape == (betas.shape[0],)
        np.testing.assert_array_equal(mask, whole[keep])
        assert betas[mask].shape[0] == whole[keep].sum()
    np.testing.assert_array_equal(
        sub.labels.trial_mask(category="people", stimuli=stimuli),
        np.tile(whole[keep], len(sub.get_sessions())),
    )


def test_trial_mask_shared_picks_the_right_betas(
    synthetic_data_dir, monkeypatch,
):
    """betas(stimuli="shared")[mask] == betas()[full mask & shared]."""
    sub = _setup_subject(synthetic_data_dir, "full", monkeypatch)
    ses = sub.get_sessions()[0]
    full_mask = sub.labels.trial_mask("cat", session=ses)
    shared_mask = sub.labels.trial_mask("cat", session=ses,
                                        stimuli="shared")
    np.testing.assert_array_equal(
        sub.get_betas(ses, stimuli="shared")[shared_mask],
        sub.get_betas(ses)[full_mask & SHARED_TRIALS],
    )


def test_trial_mask_for_a_list_of_sessions(synthetic_data_dir, monkeypatch):
    sub = _setup_subject(synthetic_data_dir, "full", monkeypatch)
    sessions = sub.get_sessions()
    masks = sub.labels.trial_mask("cat", session=sessions[::-1])
    assert list(masks) == sessions[::-1]               # order as given
    for ses in sessions:
        np.testing.assert_array_equal(
            masks[ses], sub.labels.trial_mask("cat", session=ses),
        )
    subsets = sub.labels.trial_mask("cat", session=tuple(sessions),
                                    stimuli="shared")
    betas = sub.get_betas(sessions, stimuli="shared")
    assert set(subsets) == set(betas)
    for ses in sessions:
        assert subsets[ses].shape == (betas[ses].shape[0],)
        np.testing.assert_array_equal(
            subsets[ses],
            sub.labels.trial_mask("cat", session=ses, stimuli="shared"),
        )
    assert sub.labels.trial_mask("cat", session=[]) == {}


def test_trial_mask_checks_sessions_and_stimuli_first(
    synthetic_data_dir, monkeypatch,
):
    """Bad sessions or stimuli are named before any file is read."""
    sub = _setup_subject(synthetic_data_dir, "tsv_only", monkeypatch,
                         with_labels=False)
    with pytest.raises(ValueError, match="Unknown session 'ses-99'"):
        sub.labels.trial_mask("dog", session=["ses-01", "ses-99"])
    for session in ("ses-01", ["ses-01"], None):
        with pytest.raises(ValueError,
                           match="stimuli must be 'shared' or 'unique'"):
            sub.labels.trial_mask("dog", session=session, stimuli="all")


# ── hand exclusions, unused labels, spelled-out labels ────────


def test_category_exclusions_leave_labels_out(cat_labels, monkeypatch):
    # Searching "pet" leaves out "cat"; other searches keep it.
    monkeypatch.setattr(
        "laion_fmri.labels.CATEGORY_EXCLUSIONS", {"pet": frozenset({"cat"})},
    )
    assert cat_labels.members("pet") == [
        "animal", "beagle", "dog", "gopher", "pet",
    ]
    # stim_004 carries cat only; stim_000 stays through dog.
    assert cat_labels.images_with(category="pet", abstract="include") == [
        "stim_000", "stim_003", "stim_002", "stim_005",
    ]
    assert "cat" in cat_labels.members("animal")
    assert "stim_004" in cat_labels.images_with(category="animal")
    assert cat_labels.images_with("cat") == ["stim_004", "stim_000"]
    assert cat_labels.categories_of("cat") == ["animal"]


def test_category_exclusions_also_cut_labels_from_the_chain(
    cat_labels, monkeypatch,
):
    # beagle reaches "animal" only through "dog".
    monkeypatch.setattr(
        "laion_fmri.labels.CATEGORY_EXCLUSIONS",
        {"animal": frozenset({"beagle"})},
    )
    assert "beagle" not in cat_labels.members("animal")
    assert "dog" in cat_labels.members("animal")
    assert "beagle" in cat_labels.members("dog")
    assert cat_labels.categories_of("beagle") == ["dog"]
    assert "stim_003" not in cat_labels.images_with(category="animal")


def test_category_exclusions_table_is_well_formed():
    from laion_fmri.labels import CATEGORY_EXCLUSIONS
    assert CATEGORY_EXCLUSIONS
    for category, left_out in CATEGORY_EXCLUSIONS.items():
        assert isinstance(category, str)
        assert isinstance(left_out, frozenset) and left_out
        assert all(isinstance(label, str) for label in left_out)
        assert category not in left_out


def test_dictionary_label_on_no_image_gives_an_empty_result(cat_labels):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert cat_labels.images_with("gopher") == []
        assert cat_labels.images_with("gopher", seen_by="most") == []
    # A loop over members() no longer stops at gopher.
    for label in cat_labels.members("animal"):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            cat_labels.images_with(label)


def test_dictionary_label_on_no_image_that_is_a_category_warns(cat_labels):
    with pytest.warns(UserWarning, match="category='animal'"):
        assert cat_labels.images_with("animal") == []


def test_unknown_label_still_raises(cat_labels):
    with pytest.raises(KeyError, match="No image carries the label 'gophr'"):
        cat_labels.images_with("gophr")


def test_label_on_no_image_raises_without_the_dictionary(tmp_path):
    _write_labels(tmp_path, CATEGORY_CSV)
    with pytest.raises(KeyError, match="No image carries the label"):
        Labels(data_dir=tmp_path).images_with("gopher")


# "orange" (author label) and "orange (fruit)" are two labels; so are
# "star" and "star (sky)". "kiwi (fruit)" has no plain twin.
SIBLING_CSV = HEADER + """\
stim_000,1,orange,author,,,,,,
stim_000,2,star,author,,,,,,
stim_001,1,orange (fruit),model,seen by most,100,4,0,0,0
stim_001,2,kiwi (fruit),model,seen by most,100,4,0,0,0
stim_002,1,star (sky),model,seen by most,100,4,0,0,0
"""

SIBLING_DICTIONARY_CSV = """\
label,source,things_id,mscoco_id,things_category,laion_category,n_images
kiwi (fruit),THINGS,kiwi,,fruit,,1
orange,author,,,,,1
orange (fruit),THINGS;MSCOCO,orange,orange,fruit,,1
star,author,,,,,1
star (sky),LAION,,,,sky,1
"""


@pytest.fixture
def sibling_labels(tmp_path):
    _write_labels(tmp_path, SIBLING_CSV)
    _write_dictionary(tmp_path, SIBLING_DICTIONARY_CSV)
    return Labels(data_dir=tmp_path)


def test_plain_label_with_spelled_out_twins_warns(sibling_labels):
    with pytest.warns(UserWarning, match=r"'orange \(fruit\)'") as record:
        assert sibling_labels.images_with("orange",
                                          abstract="include") == ["stim_000"]
    message = str(record[0].message)
    assert "author label" in message
    assert Path(record[0].filename).name == "test_labels.py"
    with pytest.warns(UserWarning, match=r"'star \(sky\)'"):
        sibling_labels.images_with("star", abstract="include")


def test_spelled_out_labels_and_other_searches_do_not_warn(sibling_labels):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert sibling_labels.images_with("orange (fruit)") == ["stim_001"]
        assert sibling_labels.images_with("kiwi (fruit)") == ["stim_001"]
        assert sibling_labels.images_with(category="fruit") == ["stim_001"]
        # THINGS mode: "orange" is the THINGS name of "orange (fruit)".
        assert sibling_labels.images_with(
            "orange", word_list="THINGS",
        ) == ["stim_001"]


def test_trial_mask_messages_name_trial_mask(category_subject):
    sub = category_subject
    ses = sub.get_sessions()[0]
    with pytest.raises(TypeError, match=r"trial_mask\('dog'\)"):
        sub.labels.trial_mask("dog", category="dog", session=ses)
    with pytest.warns(UserWarning, match="category='dog'") as record:
        sub.labels.trial_mask("dog", session=ses)
    assert Path(record[0].filename).name == "test_labels.py"


def test_images_with_warning_points_at_the_caller(cat_labels):
    with pytest.warns(UserWarning) as record:
        cat_labels.images_with("dog")
    assert Path(record[0].filename).name == "test_labels.py"


# ── subsets: stimuli, dataset, abstract images ────────────────

# Release-style image names: shared_/unique_, then the dataset (LAION,
# THINGS, THINGS+ = THINGSplus, NSD, OOD). The two OOD shape/gabor images
# carry author labels: they are the abstract images. Dataset order is the
# order below.
A = "shared_4rep_LAION_a.jpg"
B = "unique_LAION_b.jpg"
TP_S = "shared_12rep_THINGS+_kmeans_3_dog.jpg"
T_U = "unique_THINGS_dog_p01.jpg"
TP_U = "unique_THINGS+_cat_p02.jpg"
NSD = "shared_4rep_NSD_c.jpg"
OOD_D = "shared_4rep_OOD_relations_d.jpg"
ABS_E = "shared_4rep_OOD_shape_e.png"
ABS_F = "shared_4rep_OOD_gabor_f.jpg"
NATURAL = [A, B, TP_S, T_U, TP_U, NSD, OOD_D]

SUBSET_CSV = HEADER + f"""\
{A},1,dog,model,seen by most,100,4,0,0,0
{A},2,grass,model,seen by most,75,3,0,1,0
{B},1,cat,model,seen by most,100,4,0,0,0
{B},2,dog,model,seen by half,50,2,0,2,0
{B},3,pie,model,seen by few,25,1,0,3,0
{TP_S},1,dog,model,seen by most,100,4,0,0,0
{T_U},1,dog,model,seen by few,25,1,0,3,0
{TP_U},1,cat,model,seen by most,100,4,0,0,0
{NSD},1,cat,model,seen by most,100,4,0,0,0
{NSD},2,dog,model,seen by none,0,0,0,4,0
{OOD_D},1,dog,model,seen by most,100,4,0,0,0
{ABS_E},1,circle,author,,,,,,
{ABS_E},2,dog,author,,,,,,
{ABS_E},3,pie,author,,,,,,
{ABS_F},1,gabor,author,,,,,,
{ABS_F},2,red,author,,,,,,
"""

SUBSET_DICTIONARY_CSV = """\
label,source,things_id,mscoco_id,things_category,laion_category,n_images
cat,THINGS,cat,,animal,,3
circle,LAION,,,,shape,1
dog,THINGS,dog,,animal,,7
gabor,author,,,,pattern,1
grass,THINGS,grass,,plant,,1
pie,THINGS,pie,,food,,2
red,author,,,,color,1
"""


@pytest.fixture
def subset_labels(tmp_path):
    _write_labels(tmp_path, SUBSET_CSV)
    _write_dictionary(tmp_path, SUBSET_DICTIONARY_CSV)
    return Labels(data_dir=tmp_path)


def test_abstract_images_are_left_out_by_default(subset_labels):
    lab = subset_labels
    assert lab.images_with("dog") == [A, TP_S, T_U, OOD_D, B, NSD]
    assert lab.images_with("dog", abstract="include") == [
        A, TP_S, T_U, OOD_D, B, NSD, ABS_E]
    assert lab.images_with("dog", abstract="only") == [ABS_E]
    assert lab.images_with("dog", abstract="ONLY") == [ABS_E]


def test_subset_filters_alone_give_the_subset_in_dataset_order(
    subset_labels,
):
    lab = subset_labels
    assert lab.images_with() == NATURAL
    assert lab.images_with(abstract="only") == [ABS_E, ABS_F]
    assert lab.images_with(abstract="include") == NATURAL + [ABS_E, ABS_F]
    assert lab.images_with(dataset="OOD") == [OOD_D]
    assert lab.images_with(dataset="OOD", abstract="include") == [
        OOD_D, ABS_E, ABS_F]
    assert lab.images_with(stimuli="shared", dataset="OOD",
                           abstract="only") == [ABS_E, ABS_F]
    assert lab.images_with(stimuli="unique") == [B, T_U, TP_U]


def test_stimuli_filter(subset_labels):
    lab = subset_labels
    assert lab.images_with("dog", stimuli="shared") == [A, TP_S, OOD_D, NSD]
    assert lab.images_with("dog", stimuli="unique") == [T_U, B]


@pytest.mark.parametrize("dataset, expected", [
    ("THINGS", [T_U]),
    ("things", [T_U]),
    ("THINGSplus", [TP_S]),
    ("THINGS+", [TP_S]),
    ("NSD", [NSD]),
    (["LAION", "NSD"], [A, B, NSD]),
    (("THINGS", "THINGSplus"), [TP_S, T_U]),
])
def test_dataset_filter(subset_labels, dataset, expected):
    assert subset_labels.images_with("dog", dataset=dataset) == expected


def test_category_with_subset_filters(subset_labels):
    # "from the shared set, all images with animals"
    assert subset_labels.images_with(category="animal",
                                     stimuli="shared") == [
        A, TP_S, NSD, OOD_D]
    assert subset_labels.images_with(category="animal",
                                     abstract="only") == [ABS_E]


def test_category_search_skips_shape_sense_author_words(subset_labels):
    lab = subset_labels
    # pie on the abstract image is a Kanizsa wedge, not food
    assert lab.images_with(category="food", abstract="include") == [B]
    assert lab.images_with(category="food", abstract="only") == []
    # an exact label search still finds it
    assert lab.images_with("pie", abstract="include") == [B, ABS_E]


def test_empty_only_because_of_the_default_warns(subset_labels):
    lab = subset_labels
    with pytest.warns(UserWarning, match="abstract='include'") as record:
        assert lab.images_with("red") == []
    assert Path(record[0].filename).name == "test_labels.py"
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert lab.images_with("red", abstract="include") == [ABS_F]
        assert lab.images_with("red", abstract="only") == [ABS_F]
        # empty for another reason: no warning
        assert lab.images_with("cat", dataset="OOD") == []
        assert lab.images_with("dog", seen_by="most",
                               abstract="only") == [ABS_E]


def test_find_leaves_abstract_images_out_by_default(subset_labels):
    lab = subset_labels
    assert lab.find("a") == ["cat", "grass"]
    assert lab.find("a", abstract="only") == ["gabor"]
    assert lab.find("a", abstract="include") == ["cat", "gabor", "grass"]
    with pytest.warns(UserWarning, match="abstract='include'"):
        assert lab.find("red") == []


def test_subset_filter_errors(subset_labels):
    lab = subset_labels
    with pytest.raises(ValueError, match="stimuli must be 'shared' or"):
        lab.images_with("dog", stimuli="all")
    with pytest.raises(ValueError, match="dataset must be one of"):
        lab.images_with("dog", dataset="COCO")
    with pytest.raises(TypeError, match="dataset"):
        lab.images_with("dog", dataset=3)
    with pytest.raises(TypeError, match="dataset"):
        lab.images_with("dog", dataset=["LAION", 3])
    with pytest.raises(ValueError, match="abstract must be one of"):
        lab.images_with("dog", abstract="yes")
    with pytest.raises(ValueError, match="abstract must be one of"):
        lab.images_with("dog", abstract=True)
    with pytest.raises(ValueError, match="abstract must be one of"):
        lab.find("dog", abstract=False)
    with pytest.raises(TypeError, match="label or category"):
        lab.images_with(seen_by="most")
    with pytest.raises(TypeError, match="not both"):
        lab.images_with("dog", category="animal")


def test_dataset_and_stimuli_need_release_image_names(labels):
    with pytest.raises(ValueError, match="release image names"):
        labels.images_with("dog", dataset="LAION")
    with pytest.raises(ValueError, match="release image names"):
        labels.images_with("dog", stimuli="shared")
    # the abstract switch needs no names: stim_002 has author labels
    assert labels.images_with(abstract="only") == ["stim_002"]


def test_label_search_counts_match_dictionary_n_images(subset_labels):
    # Built from the CSV text, not through the loader.
    carried, abstract = {}, set()
    for line in SUBSET_CSV.splitlines()[1:]:
        image, _, label, source = line.split(",")[:4]
        carried.setdefault(label, set()).add(image)
        if source == "author":
            abstract.add(image)
    lab = subset_labels
    counts = lab.dictionary.set_index("label")["n_images"]
    assert set(counts.index) == set(carried)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for label, n_images in counts.items():
            found = lab.images_with(label, abstract="include")
            assert len(found) == len(set(found)) == n_images, label
            assert set(found) == carried[label], label
            assert set(lab.images_with(label)) == (
                carried[label] - abstract), label


# trial_mask on a subject whose trial TSVs use release image names
# (as the released events TSVs do, in their ``label`` column).
def _release_name(i):
    if i < 6:
        return f"shared_4rep_LAION_s{i:02d}.jpg"
    if i < 9:
        return f"shared_4rep_OOD_relations_s{i:02d}.jpg"
    if i < 12:
        return f"shared_4rep_OOD_shape_s{i:02d}.png"      # abstract
    if i < 16:
        return f"unique_THINGS_s{i:02d}_p01.jpg"
    return f"unique_LAION_s{i:02d}.jpg"


def _release_labels_csv():
    lines = []
    for i in range(N_STIMULI):
        name = _release_name(i)
        if 9 <= i < 12:
            lines.append(f"{name},1,red,author,,,,,,")
            if i == 9:
                lines.append(f"{name},2,dog,author,,,,,,")
        else:
            lines.append(f"{name},1,dog,model,seen by most,100,4,0,0,0")
    return HEADER + "\n".join(lines) + "\n"


@pytest.fixture
def release_subject(synthetic_data_dir, monkeypatch):
    sub = _setup_subject(synthetic_data_dir, "tsv_only", monkeypatch,
                         with_labels=False)
    _write_labels(synthetic_data_dir, _release_labels_csv())
    names = {f"stim_{i:03d}": _release_name(i) for i in range(N_STIMULI)}
    for ses in sub.get_sessions():
        path = trialinfo_path(synthetic_data_dir, "sub-01", ses)
        trials = pd.read_csv(path, sep="\t")
        trials["stimulus_id"] = trials["stimulus_id"].map(names)
        trials = trials.rename(columns={"stimulus_id": "label"})
        trials.to_csv(path, sep="\t", index=False)
    return load_subject("sub-01")


def _release_mask(keep):
    return np.array([
        keep(i) for _ in range(N_REPS_PER_STIMULUS) for i in range(N_STIMULI)
    ])


def test_trial_mask_subsets(release_subject):
    sub = release_subject
    ses = sub.get_sessions()[0]
    natural = _release_mask(lambda i: not 9 <= i < 12)
    np.testing.assert_array_equal(
        sub.labels.trial_mask("dog", session=ses), natural)
    np.testing.assert_array_equal(
        sub.labels.trial_mask("dog", session=ses, abstract="include"),
        _release_mask(lambda i: not 10 <= i < 12))
    np.testing.assert_array_equal(
        sub.labels.trial_mask(dataset="OOD", session=ses),
        _release_mask(lambda i: 6 <= i < 9))
    np.testing.assert_array_equal(
        sub.labels.trial_mask(dataset="OOD", session=ses,
                              abstract="include"),
        _release_mask(lambda i: 6 <= i < 12))
    only = sub.labels.trial_mask(abstract="only", session=ses)
    assert only.shape == (N_SESSION_TRIALS,)
    np.testing.assert_array_equal(only, _release_mask(lambda i: 9 <= i < 12))
    # stimuli= still cuts the mask to the rows get_betas(stimuli=) keeps
    shared = sub.labels.trial_mask("dog", session=ses, stimuli="shared",
                                   dataset="LAION")
    np.testing.assert_array_equal(
        shared, _release_mask(lambda i: i < 6)[SHARED_TRIALS])
    # whole subject: sessions joined
    np.testing.assert_array_equal(
        sub.labels.trial_mask(abstract="only"),
        np.tile(_release_mask(lambda i: 9 <= i < 12),
                len(sub.get_sessions())))


def test_trial_mask_subset_errors_and_warning(release_subject):
    sub = release_subject
    ses = sub.get_sessions()[0]
    with pytest.raises(ValueError, match="dataset must be one of"):
        sub.labels.trial_mask("dog", session=ses, dataset="COCO")
    with pytest.raises(ValueError, match="abstract must be one of"):
        sub.labels.trial_mask("dog", session=ses, abstract=True)
    with pytest.raises(TypeError, match="not both"):
        sub.labels.trial_mask("dog", category="animal", session=ses)
    with pytest.warns(UserWarning, match="abstract='include'") as record:
        mask = sub.labels.trial_mask("red", session=ses)
    assert not mask.any() and mask.shape == (N_SESSION_TRIALS,)
    assert Path(record[0].filename).name == "test_labels.py"


# ── checks first, missing columns, empty cells, id hints ──────


def test_filters_are_checked_before_the_label_lookup(cat_labels):
    # No category warning and no "unknown label" error first: the bad
    # filter value is named.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with pytest.raises(ValueError, match="max_rank"):
            cat_labels.images_with("dog", max_rank=0)
        with pytest.raises(ValueError, match="seen_by must be"):
            cat_labels.images_with("dgo", seen_by="bogus")
        with pytest.raises(ValueError, match="word_list must be"):
            cat_labels.images_with("dgo", word_list="COCO")
        with pytest.raises(ValueError, match="seen_by must be"):
            cat_labels.list("stim_999", seen_by="bogus")
        with pytest.raises(ValueError, match="max_rank"):
            cat_labels.get("stim_999", max_rank=0)


def test_filters_are_checked_before_the_dictionary_is_needed(search_labels):
    with pytest.raises(ValueError, match="seen_by must be"):
        search_labels.list("stim_001", seen_by="all", word_list="THINGS")


def test_trial_mask_checks_filters_before_reading_files(
    synthetic_data_dir, monkeypatch,
):
    sub = _setup_subject(synthetic_data_dir, "tsv_only", monkeypatch,
                         with_labels=False)
    with pytest.raises(ValueError, match="seen_by must be"):
        sub.labels.trial_mask("dog", seen_by="all")
    with pytest.raises(ValueError, match="max_rank"):
        sub.labels.trial_mask("dog", session="ses-01", max_rank=0)
    with pytest.raises(ValueError, match="word_list must be"):
        sub.labels.trial_mask("dog", session=["ses-01"], word_list="COCO")


def _drop_column(text, column):
    """CSV text without one column (the test CSVs hold no quoted
    commas)."""
    lines = text.splitlines()
    i = lines[0].split(",").index(column)
    return "".join(
        ",".join(f for j, f in enumerate(line.split(",")) if j != i) + "\n"
        for line in lines
    )


@pytest.mark.parametrize("column", ["source", "category"])
def test_labels_file_without_a_used_column_raises(tmp_path, column):
    _write_labels(tmp_path, _drop_column(LABELS_CSV, column))
    with pytest.raises(ValueError, match=rf"lacks the column\(s\) "
                                         rf"\['{column}'\]"):
        _ = Labels(data_dir=tmp_path).metadata


def test_dictionary_without_source_raises(tmp_path):
    _write_labels(tmp_path, CATEGORY_CSV)
    _write_dictionary(tmp_path, _drop_column(DICTIONARY_CSV, "source"))
    with pytest.raises(ValueError, match=r"lacks the column\(s\) "
                                         r"\['source'\]"):
        _ = Labels(data_dir=tmp_path).dictionary


def test_empty_n_images_cell_does_not_break_category_search(tmp_path):
    _write_labels(tmp_path, CATEGORY_CSV)
    _write_dictionary(tmp_path, DICTIONARY_CSV.replace(
        "gopher,human,,,,animal,0", "gopher,human,,,,animal,"))
    labels = Labels(data_dir=tmp_path)
    counts = labels.dictionary.set_index("label")["n_images"]
    assert pd.isna(counts["gopher"]) and counts["dog"] == 2
    assert labels.images_with(category="animal") == [
        "stim_000", "stim_004", "stim_003", "stim_002"]


@pytest.mark.parametrize("name, word_list, owners", [
    ("walker2", "THINGS", ["baby walker"]),
    ("bicycle", "MSCOCO", ["bike"]),
])
def test_unknown_label_that_is_a_word_list_name_gets_a_hint(
    wl_labels, name, word_list, owners,
):
    hint = re.escape(f"'{name}' is the {word_list} name of the label(s) "
                     f"{owners!r}: search with word_list='{word_list}'")
    with pytest.raises(KeyError, match=hint):
        wl_labels.images_with(name)
    assert wl_labels.images_with(name, word_list=word_list)


def test_word_list_name_hint_needs_no_dictionary(search_labels):
    with pytest.raises(KeyError) as info:
        search_labels.images_with("walker2")
    assert "No image carries the label 'walker2'" in str(info.value)
    assert "name of the label" not in str(info.value)


# ── Drift guard against the released files (network) ─────────


@pytest.mark.network
def test_released_label_files_fit_the_loader(tmp_path, monkeypatch):
    """The loader's hand-made tables still fit the files on S3.

    Downloads the four label files into a temp folder (own config; no
    license step) and checks what the code assumes about them: the
    exclusion table, the shape words of the abstract images, the image
    names and the known column values.
    """
    from laion_fmri import download as download_module
    from laion_fmri.labels import (
        _AUTHOR_SHAPE_WORDS, _IMAGE_NAME, CATEGORY_EXCLUSIONS, DATASETS,
        SEEN_BY_LEVELS, WORD_LISTS,
    )

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    data_dir = tmp_path / "data"
    download_module.download_labels(data_dir=str(data_dir))
    labels = Labels(data_dir=data_dir)
    meta = labels.metadata
    dictionary = labels.dictionary

    # Every entry of the exclusion table names a category and a label.
    categories = set(labels.categories())
    known_labels = set(dictionary["label"])
    for category, excluded in CATEGORY_EXCLUSIONS.items():
        assert category in categories, category
        assert excluded <= known_labels, (category, excluded - known_labels)

    # The abstract images: 113 shared OOD images, the ones with author
    # labels; the shape words are author labels there.
    abstract = labels.images_with(abstract="only")
    assert len(abstract) == 113
    assert all(_IMAGE_NAME.match(name).groups() == ("shared", "OOD")
               for name in abstract)
    author = meta[meta["source"] == "author"]
    assert set(author["image_name"]) == set(abstract)
    assert _AUTHOR_SHAPE_WORDS <= set(author["label"])

    # Every image name gives its subset and dataset.
    names = {"THINGS+": "THINGSplus"}
    for name in labels.images():
        match = _IMAGE_NAME.match(name)
        assert match is not None, name
        assert names.get(match.group(2), match.group(2)) in DATASETS

    # Known column values.
    assert set(meta["source"]) <= {
        "model", "human", "recovered", "filler", "author"}
    assert set(meta["category"].dropna()) <= set(SEEN_BY_LEVELS)
    assert meta.loc[meta["category"].isna(), "source"].eq("author").all()
    sources = {part for value in dictionary["source"]
               for part in value.split(";")}
    assert sources <= set(WORD_LISTS)
    assert set(meta["label"]) <= known_labels

    # n_images == what a label search finds (abstract images included).
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for label, n_images in dictionary.set_index("label")[
            "n_images"
        ].items():
            found = labels.images_with(label, abstract="include")
            assert len(found) == len(set(found)) == n_images, label

    # A second run finds every file up to date (MD5 or size).
    fetched = []
    monkeypatch.setattr(download_module, "download_key",
                        lambda *args: fetched.append(args))
    download_module.download_labels(data_dir=str(data_dir))
    assert fetched == []
