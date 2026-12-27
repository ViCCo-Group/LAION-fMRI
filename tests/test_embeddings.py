import h5py
import numpy as np

from laion_fmri.embeddings import AVAILABLE_MODELS, Embeddings, load_embeddings


def _touch_embedding_file(data_dir, model):
    path = data_dir / "stimuli" / f"task-images_desc-{model}_embeddings.h5"
    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as h5:
        h5.create_dataset("embedding", data=[[0.0]])
        h5.create_dataset("image_ids", data=[b"example.jpg"])
        h5.create_dataset("valid", data=[True])
    return path


def test_embeddings_accepts_single_model_string(tmp_path):
    _touch_embedding_file(tmp_path, "CLIP")

    emb = Embeddings("CLIP", data_dir=tmp_path)

    assert emb.models == ["CLIP"]


def test_load_embeddings_all_expands_available_models(tmp_path):
    for model in AVAILABLE_MODELS:
        _touch_embedding_file(tmp_path, model)

    emb = load_embeddings(data_dir=tmp_path)

    assert emb.models == list(AVAILABLE_MODELS)


# ── get() with a list of names ──────────────────────────────────

NAMES = [f"img_{i}.jpg" for i in range(6)]
DIM = 4


def _write_embedding_file(data_dir, model, names, dim=DIM):
    """An embeddings file whose row i is distinct from every other row."""
    path = data_dir / "stimuli" / f"task-images_desc-{model}_embeddings.h5"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (
        np.arange(len(names) * dim).reshape(len(names), dim) / 10
    ).astype(np.float16)
    with h5py.File(path, "w") as h5:
        h5.create_dataset("embedding", data=data)
        h5.create_dataset("image_ids", data=[n.encode() for n in names])
        h5.create_dataset("valid", data=np.ones(len(names), dtype=bool))
    return data


def test_get_with_repeated_names_returns_one_row_per_name(tmp_path):
    """Trials repeat images, so the names to look up repeat too."""
    data = _write_embedding_file(tmp_path, "CLIP", NAMES)
    names = ["img_3.jpg", "img_1.jpg", "img_3.jpg", "img_0.jpg", "img_1.jpg"]

    with Embeddings("CLIP", data_dir=tmp_path) as emb:
        rows = emb.get("CLIP", names)
        singles = np.stack([emb.get("CLIP", n) for n in names])

    assert rows.shape == (5, DIM)
    assert rows.dtype == np.float16
    np.testing.assert_array_equal(rows, singles)
    np.testing.assert_array_equal(rows, data[[3, 1, 3, 0, 1]])


def test_get_with_unsorted_names_keeps_the_requested_order(tmp_path):
    data = _write_embedding_file(tmp_path, "CLIP", NAMES)

    with Embeddings("CLIP", data_dir=tmp_path) as emb:
        rows = emb.get("CLIP", ["img_5.jpg", "img_0.jpg", "img_2.jpg"])

    np.testing.assert_array_equal(rows, data[[5, 0, 2]])


def test_get_with_no_names_returns_an_empty_array(tmp_path):
    _write_embedding_file(tmp_path, "CLIP", NAMES)

    with Embeddings("CLIP", data_dir=tmp_path) as emb:
        rows = emb.get("CLIP", [])

    assert rows.shape == (0, DIM)
    assert rows.dtype == np.float16
