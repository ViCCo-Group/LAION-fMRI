"""Tests for the bundled train/test splits subpackage.

These tests don't need any downloaded data — the splits ship as package
data under ``laion_fmri/splits/data/``.
"""

import json
import warnings
from importlib.resources import files
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from laion_fmri.splits import (
    Split,
    SplitHint,
    SplitVariant,
    get_split_masks,
    get_train_test_ids,
    list_ood_types,
    list_pools,
    list_splits,
    load_all_splits,
    load_split,
)


_POOL_SIZE_PER_SUBJECT = 5833      # 1121 shared + 4712 unique
_POOL_SIZE_SHARED = 1121           # cross-subject shared (non-OOD)
_N_OOD = 371                        # OOD-shared images (re:vision Method 3)


def _repository_path(relative):
    """A path of the repository that the package does not ship
    (``scripts/``, ``archive/``). Skips the test when it is missing, as
    when the tests run against an installed package."""
    path = Path(__file__).resolve().parents[1] / relative
    if not path.exists():
        pytest.skip(f"{relative} is only in the repository, not here")
    return path


# ── Catalogue ──────────────────────────────────────────────────


def test_list_pools_includes_shared_and_five_subjects():
    pools = list_pools()
    assert pools[0] == "shared"
    assert set(pools[1:]) == {
        "sub-01", "sub-03", "sub-05", "sub-06", "sub-07", "pooled",
    }


def test_list_splits_returns_twelve_names():
    names = list_splits()
    assert len(names) == 12
    assert sum(n.startswith("random_") for n in names) == 5
    assert sum(n.startswith("cluster_k5_") for n in names) == 5
    assert "tau" in names
    assert "ood" in names


# ── Loading single splits ──────────────────────────────────────


@pytest.mark.parametrize("pool", list_pools())
def test_every_split_loads_for_every_pool(pool):
    for name in list_splits(pool):
        sp = load_split(name, pool=pool)
        assert sp.name == name
        assert sp.pool == pool


@pytest.mark.parametrize("name", ["random_0", "tau"])
def test_random_0_and_tau_sizes(name):
    sp = load_split(name, pool="sub-01")
    assert sp.n_train == 4666
    assert sp.n_test == 1167
    assert sp.n_train + sp.n_test == _POOL_SIZE_PER_SUBJECT
    sp_shared = load_split(name, pool="shared")
    assert sp_shared.n_train + sp_shared.n_test == _POOL_SIZE_SHARED


@pytest.mark.parametrize("k", range(5))
def test_cluster_k5_sums_to_pool_size(k):
    sp = load_split(f"cluster_k5_{k}", pool="sub-01")
    assert sp.n_train + sp.n_test == _POOL_SIZE_PER_SUBJECT
    sp_shared = load_split(f"cluster_k5_{k}", pool="shared")
    assert sp_shared.n_train + sp_shared.n_test == _POOL_SIZE_SHARED


def test_split_family():
    assert load_split("random_0", pool="sub-01").split_family == "random"
    assert (
        load_split("cluster_k5_2", pool="sub-01").split_family
        == "cluster_k5"
    )
    assert load_split("tau", pool="sub-01").split_family == "tau"


def test_split_metadata_matches_split_family():
    random = load_split("random_0", pool="shared")
    assert random.splitter == "random_kfold"
    assert random.params == {
        "method": "shuffled_5fold_cv",
        "k": 5,
        "seed": 42,
        "fold": 0,
    }

    cluster = load_split("cluster_k5_2", pool="sub-05")
    assert cluster.splitter == "kmeans_cluster_holdout"
    assert cluster.params == {
        "method": "kmeans_clip_k5_holdout",
        "feature_space": "CLIP",
        "n_clusters": 5,
        "seed": 2026,
        "n_init": 5,
        "held_out_cluster": 2,
    }

    tau = load_split("tau", pool="shared")
    assert tau.splitter == "min_nn_stochastic"
    assert tau.params["method"] == "min_nn_filter + stochastic_mmd_swap"

    ood = load_split("ood", pool="shared")
    assert ood.splitter == "ood_holdout"
    assert ood.params == {
        "method": "ood_dataset_holdout",
        "ood_types": list_ood_types(),
    }


def test_load_all_splits_returns_twelve():
    all_sp = load_all_splits(pool="sub-01")
    assert len(all_sp) == 12
    assert all(isinstance(sp, Split) for sp in all_sp.values())


# ── OOD split (re:vision Method 3) ─────────────────────────────


def test_list_ood_types_returns_nine_categories():
    types = list_ood_types()
    assert len(types) == 9
    assert types == sorted(types)
    assert "shape" in types and "illusion-classic" in types


@pytest.mark.parametrize("pool,expected_train", [
    ("shared", _POOL_SIZE_SHARED),
    ("sub-01", _POOL_SIZE_PER_SUBJECT),
    ("sub-07", _POOL_SIZE_PER_SUBJECT),
])
def test_ood_split_sizes(pool, expected_train):
    train, test = get_train_test_ids("ood", pool=pool)
    assert len(train) == expected_train
    assert len(test) == _N_OOD
    assert all(iid.startswith("shared_4rep_OOD_") for iid in test)
    assert load_split("ood", pool=pool).split_family == "ood"


def test_ood_test_set_is_identical_across_pools():
    """OOD images are shared-block — same 371 across every pool."""
    _, test_shared = get_train_test_ids("ood", pool="shared")
    for sub in ("sub-01", "sub-03", "sub-05", "sub-06", "sub-07"):
        _, test_sub = get_train_test_ids("ood", pool=sub)
        assert test_sub == test_shared


def test_ood_types_filter_keeps_only_requested_categories():
    train, test_shape = get_train_test_ids(
        "ood", pool="shared", ood_types=["shape"],
    )
    assert len(train) == _POOL_SIZE_SHARED
    assert len(test_shape) == 82
    assert all("_OOD_shape_" in iid for iid in test_shape)

    _, test_two = get_train_test_ids(
        "ood", pool="shared", ood_types=["shape", "unusual"],
    )
    assert len(test_two) == 82 + 64


def test_ood_types_filter_accepts_string():
    _, test = get_train_test_ids("ood", pool="shared", ood_types="gabor")
    assert len(test) == 10


def test_ood_types_rejects_unknown():
    with pytest.raises(ValueError, match="Unknown ood_types"):
        get_train_test_ids("ood", pool="shared", ood_types=["nonsense"])


def test_ood_types_only_for_ood_split():
    with pytest.raises(ValueError, match="only valid for the 'ood' split"):
        get_train_test_ids("tau", pool="shared", ood_types=["shape"])


def test_get_split_masks_with_ood_types():
    _, test_shape = get_train_test_ids(
        "ood", pool="shared", ood_types=["shape"],
    )
    trials = pd.DataFrame({"label": test_shape + ["unrelated.jpg"] * 5})
    train_mask, test_mask = get_split_masks(
        trials, "ood", pool="shared", ood_types=["shape"],
    )
    assert test_mask.sum() == 82
    # none of the OOD test ids are in the train pool
    assert train_mask.sum() == 0


# ── Variants ───────────────────────────────────────────────────


def test_variant_train_test_disjoint_for_random_split():
    sp = load_split("random_0", pool="sub-01")
    v = sp.variants[0]
    assert isinstance(v, SplitVariant)
    assert len(v.train_ids) == sp.n_train
    assert len(v.test_ids) == sp.n_test
    assert not (set(v.train_ids) & set(v.test_ids))


@pytest.mark.parametrize("pool", [p for p in list_pools() if p != "pooled"])
def test_random_splits_are_disjoint_five_fold_cv(pool):
    splits = [load_split(f"random_{k}", pool=pool) for k in range(5)]
    test_sets = [set(sp.variants[0].test_ids) for sp in splits]
    train_sets = [set(sp.variants[0].train_ids) for sp in splits]

    all_test_ids = set().union(*test_sets)
    expected_n = (
        _POOL_SIZE_SHARED if pool == "shared" else _POOL_SIZE_PER_SUBJECT
    )
    assert len(all_test_ids) == expected_n
    assert sum(len(s) for s in test_sets) == expected_n
    assert max(len(s) for s in test_sets) - min(len(s) for s in test_sets) <= 1

    for i, left in enumerate(test_sets):
        assert train_sets[i] == all_test_ids - left
        for right in test_sets[i + 1:]:
            assert not (left & right)


def test_get_train_test_ids_returns_tuple_of_lists():
    train, test = get_train_test_ids("random_0", pool="sub-01")
    assert isinstance(train, list) and isinstance(test, list)
    assert len(train) == 4666
    assert len(test) == 1167


# ── Validation ─────────────────────────────────────────────────


def test_load_split_rejects_unknown_name():
    with pytest.raises(ValueError, match="Unknown split"):
        load_split("nope", pool="sub-01")


def test_load_split_rejects_unknown_pool():
    with pytest.raises(ValueError, match="Unknown pool"):
        load_split("random_0", pool="sub-02")


def test_get_train_test_ids_unknown_variant_errors():
    with pytest.raises(ValueError, match="variant_id"):
        get_train_test_ids("random_0", pool="sub-01", variant_id=999)


# ── Masking helper ─────────────────────────────────────────────


def test_get_split_masks_with_dataframe():
    train_ids, test_ids = get_train_test_ids("random_0", pool="sub-01")
    noise = ["something_else.jpg"] * 5
    mock_labels = train_ids[:50] + test_ids[:50] + noise
    trials = pd.DataFrame({"label": mock_labels})
    train_mask, test_mask = get_split_masks(trials, "random_0", pool="sub-01")
    assert train_mask.dtype == bool and test_mask.dtype == bool
    assert len(train_mask) == len(trials)
    assert train_mask.sum() == 50
    assert test_mask.sum() == 50
    assert (train_mask & test_mask).sum() == 0
    assert not train_mask[-5:].any() and not test_mask[-5:].any()


def test_get_split_masks_with_array_of_labels():
    train_ids, test_ids = get_train_test_ids("tau", pool="shared")
    arr = np.array(train_ids[:10] + test_ids[:10])
    train_mask, test_mask = get_split_masks(arr, "tau", pool="shared")
    assert train_mask.sum() == 10
    assert test_mask.sum() == 10


# ── Pool consistency ───────────────────────────────────────────


def test_shared_pool_ids_are_subset_of_per_subject_pool():
    """Shared images should appear in every subject's pool too."""
    shared_train, shared_test = get_train_test_ids("random_0", pool="shared")
    shared_all = set(shared_train) | set(shared_test)
    for sub in ("sub-01", "sub-03", "sub-05", "sub-06", "sub-07"):
        sub_train, sub_test = get_train_test_ids("random_0", pool=sub)
        sub_all = set(sub_train) | set(sub_test)
        assert shared_all.issubset(sub_all), (
            f"shared pool not a subset of {sub} pool"
        )


@pytest.mark.parametrize("pool", [p for p in list_pools() if p != "pooled"])
def test_random_generator_reproduces_bundled_files(pool, monkeypatch):
    import json

    monkeypatch.syspath_prepend(str(_repository_path("scripts/splits")))
    from create_random import build_random_splits

    folder = files("laion_fmri.splits") / "data" / pool
    universe, _ = get_train_test_ids("ood", pool=pool)
    for name, generated in build_random_splits(pool, image_ids=universe):
        assert generated == json.loads((folder / f"{name}.json").read_text())


@pytest.mark.parametrize(
    "pool", [p for p in list_pools() if p.startswith("sub-")]
)
def test_random_correction_preserves_size_and_groups(pool):
    import json
    from zipfile import ZipFile

    archive_path = _repository_path("archive/splits/random-v1.zip")
    groups_path = _repository_path("scripts/splits/data/duplicate_groups.json")
    assignments = {}
    old_assignments = {}
    with ZipFile(archive_path) as archive:
        for fold in range(5):
            name = f"random_{fold}"
            old = json.loads(archive.read(f"{pool}/{name}.json"))
            split = load_split(name, pool=pool)
            train, test = get_train_test_ids(name, pool=pool)
            assert split.params["revision"] == 2
            assert len(train) == old["n_train"]
            assert len(test) == old["n_test"]
            assignments.update({image_id: fold for image_id in test})
            old_assignments.update({
                image_id: fold
                for image_id in old["variants"][0]["test_ids"]
            })
    assert assignments.keys() == old_assignments.keys()
    expected_changes = {
        "sub-01": 13, "sub-03": 20, "sub-05": 11,
        "sub-06": 10, "sub-07": 12,
    }
    assert sum(
        assignments[n] != old_assignments[n] for n in assignments
    ) == expected_changes[pool]
    groups = json.loads(groups_path.read_text())[pool]
    for group in groups:
        assert len({assignments[n] for n in group}) == 1


def test_pooled_catalogue_and_unsupported_names():
    assert list_splits("pooled") == ["tau"] + [
        f"cluster_k5_{k}" for k in range(5)
    ]
    assert set(load_all_splits("pooled")) == set(list_splits("pooled"))
    for name in ("random_0", "ood"):
        with pytest.raises(ValueError, match="not available"):
            load_split(name, "pooled")


def test_pooled_splits_cover_union_and_keep_duplicates_together():
    import json

    data = _repository_path("scripts/splits/data")
    subjects = [p for p in list_pools() if p.startswith("sub-")]
    universe = set().union(*[
        set(get_train_test_ids("ood", pool=p)[0]) for p in subjects
    ])
    assert len(universe) == 24681
    groups = json.loads(
        (data / "pooled_duplicate_groups.json").read_text()
    )
    image_groups = json.loads(
        (data / "pooled_image_groups.json").read_text()
    )["groups"]
    grouped_ids = [image_id for group in image_groups for image_id in group]
    assert len(grouped_ids) == len(set(grouped_ids))
    assert set(grouped_ids) <= universe
    folds = []
    for name in list_splits("pooled"):
        train, test = get_train_test_ids(name, pool="pooled")
        assert len(train) == len(set(train))
        assert len(test) == len(set(test))
        assert not set(train) & set(test)
        assert set(train) | set(test) == universe
        for group in groups:
            assert set(group) <= set(train) or set(group) <= set(test)
        if name == "tau":
            assert (len(train), len(test)) == (19745, 4936)
            assert all(set(group) <= set(train) for group in groups)
        else:
            test_set = set(test)
            for group in image_groups:
                assert len({image_id in test_set for image_id in group}) == 1
            folds.append(set(test))
    assert set.union(*folds) == universe
    assert sum(map(len, folds)) == len(universe)


@pytest.mark.parametrize("name", list_splits("pooled"))
def test_pooled_masks_have_consistent_shared_assignments(name):
    shared, _ = get_train_test_ids("ood", pool="shared")
    reference = get_split_masks(shared, name, pool="pooled")
    for subject in [p for p in list_pools() if p.startswith("sub-")]:
        ids, _ = get_train_test_ids("ood", pool=subject)
        # Repeated presentations and concatenation must preserve membership.
        labels = shared + ids + shared
        train, test = get_split_masks(labels, name, pool="pooled")
        assert np.all(train ^ test)
        assert np.array_equal(train[:len(shared)], reference[0])
        assert np.array_equal(test[-len(shared):], reference[1])


# ── duplicate_free ─────────────────────────────────────────────

_WITH_DUPLICATES = {
    # (pool, split): (training images left out, test images concerned)
    ("shared", "ood"): (15, 15),
    ("sub-01", "random_0"): (1, 1),
    ("sub-01", "random_4"): (1, 1),
    ("sub-01", "cluster_k5_1"): (1, 1),
    ("sub-01", "cluster_k5_3"): (1, 1),
    ("sub-01", "ood"): (28, 29),
    ("sub-03", "ood"): (28, 28),
    ("sub-05", "cluster_k5_1"): (1, 1),
    ("sub-05", "cluster_k5_4"): (1, 1),
    ("sub-05", "ood"): (25, 26),
    ("sub-06", "ood"): (29, 30),
    ("sub-07", "ood"): (30, 31),
}
_ALL_SPLITS = [(p, n) for p in list_pools() for n in list_splits(p)]


def _hints(function, *args, **kwargs):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result = function(*args, **kwargs)
    return result, [w for w in caught if w.category is SplitHint]


@pytest.mark.parametrize("pool, name", _ALL_SPLITS)
def test_duplicate_free_only_shortens_training(pool, name):
    path = files("laion_fmri.splits") / "data" / pool / f"{name}.json"
    stored = json.loads(path.read_text())["variants"][0]
    (train, test), hints = _hints(get_train_test_ids, name, pool)
    assert train == stored["train_ids"] and test == stored["test_ids"]
    n_out, n_test = _WITH_DUPLICATES.get((pool, name), (0, 0))
    assert len(hints) == (n_test > 0)
    if hints:
        text = str(hints[0].message)
        assert f"{n_test} of the {len(test)} test images" in text
        assert "duplicate_free=True" in text
        assert hints[0].filename == __file__

    (clean, clean_test), hints = _hints(
        get_train_test_ids, name, pool, duplicate_free=True,
    )
    assert not hints
    assert clean_test == test
    assert len(clean) == len(train) - n_out
    kept = set(clean)
    assert clean == [i for i in train if i in kept]
    assert not kept & set(test)


def test_duplicate_free_in_every_function():
    clean, _ = get_train_test_ids("ood", "sub-01", duplicate_free=True)
    train, test = _hints(get_train_test_ids, "ood", "sub-01")[0]
    split, hints = _hints(load_split, "ood", "sub-01")
    assert len(hints) == 1 and hints[0].filename == __file__
    assert split.n_train == 5833
    split, hints = _hints(load_split, "ood", "sub-01", duplicate_free=True)
    assert not hints
    assert split.variants[0].train_ids == clean
    assert split.n_train == len(clean) == 5805

    masks, hints = _hints(get_split_masks, train + test, "ood", "sub-01")
    assert len(hints) == 1 and hints[0].filename == __file__
    assert masks[0].sum() == 5833
    masks, hints = _hints(
        get_split_masks, train + test, "ood", "sub-01", duplicate_free=True,
    )
    assert not hints
    assert masks[0].sum() == 5805 and masks[1].sum() == 371

    _, hints = _hints(load_all_splits, "sub-01")
    assert len(hints) == 5
    assert {w.filename for w in hints} == {__file__}
    splits, hints = _hints(load_all_splits, "sub-01", duplicate_free=True)
    assert not hints and splits["ood"].n_train == 5805


def test_split_hint_counts_only_the_chosen_ood_types():
    _, hints = _hints(get_train_test_ids, "ood", "sub-01", ood_types="gaudy")
    assert "9 of the 24 test images have" in str(hints[0].message)
    _, hints = _hints(get_train_test_ids, "ood", "sub-01", ood_types="gabor")
    assert not hints
    one, _ = get_train_test_ids(
        "ood", "sub-01", ood_types="gabor", duplicate_free=True,
    )
    assert len(one) == 5805


def test_split_hint_singular():
    _, hints = _hints(get_train_test_ids, "random_0", "sub-01")
    text = str(hints[0].message)
    assert "1 of the 1167 test images has a duplicate" in text
    assert "leave this duplicate out" in text
