import json

import pytest

from laion_fmri._cli import main


@pytest.fixture(autouse=True)
def _awscli_present(monkeypatch):
    """Tests that mock the AWS CLI call run with or without awscli."""
    monkeypatch.setattr(
        "laion_fmri._s3_engine._awscli_installed", lambda: True,
        raising=False,
    )


def test_cli_config_sets_data_dir(tmp_path, monkeypatch):
    data_dir = tmp_path / "cli_data"
    data_dir.mkdir()

    config_home = tmp_path / "cli_config"
    config_home.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))

    main(["config", "--data-dir", str(data_dir)])

    config_file = config_home / "laion_fmri" / "config.json"
    assert config_file.exists()
    config = json.loads(config_file.read_text())
    assert config["data_dir"] == str(data_dir)


def test_cli_no_args_shows_help(capsys):
    main([])
    captured = capsys.readouterr()
    out = captured.out.lower()
    assert "usage" in out or "laion-fmri" in out


def test_cli_help_shows_usage(capsys):
    import pytest
    with pytest.raises(SystemExit, match="0"):
        main(["--help"])


def test_cli_help_does_not_expose_login_logout(capsys):
    import pytest
    with pytest.raises(SystemExit, match="0"):
        main(["--help"])
    out = capsys.readouterr().out
    assert "login" not in out
    assert "logout" not in out


# ── download subcommand: BIDS-entity filter forwarding ──────────


def _capture_download(monkeypatch):
    """Replace download() with a recorder; return the captured-kwargs dict."""
    captured = {}

    def fake_download(**kwargs):
        captured.update(kwargs)

    monkeypatch.setattr(
        "laion_fmri.download.download", fake_download,
    )
    return captured


def test_cli_download_passes_subject_only(monkeypatch):
    captured = _capture_download(monkeypatch)
    main(["download", "--subject", "sub-03"])
    assert captured["subject"] == "sub-03"
    assert captured.get("ses") is None
    assert captured.get("task") is None
    assert captured.get("space") is None
    assert captured.get("desc") is None
    assert captured.get("stat") is None
    assert captured.get("suffix") is None
    assert captured.get("extension") is None
    assert captured["include_stimuli"] is False
    assert captured["n_jobs"] == 1


def test_cli_download_passes_ses_single_value(monkeypatch):
    captured = _capture_download(monkeypatch)
    main(["download", "--subject", "sub-03", "--ses", "ses-01"])
    assert captured["ses"] == ["ses-01"]


def test_cli_download_passes_ses_multiple_values(monkeypatch):
    captured = _capture_download(monkeypatch)
    main([
        "download", "--subject", "sub-03",
        "--ses", "ses-01", "ses-02",
    ])
    assert captured["ses"] == ["ses-01", "ses-02"]


def test_cli_download_passes_ses_averages(monkeypatch):
    captured = _capture_download(monkeypatch)
    main([
        "download", "--subject", "sub-03",
        "--ses", "averages",
    ])
    assert captured["ses"] == ["averages"]


def test_cli_download_passes_task(monkeypatch):
    captured = _capture_download(monkeypatch)
    main(["download", "--subject", "sub-03", "--task", "images"])
    assert captured["task"] == ["images"]


def test_cli_download_passes_space(monkeypatch):
    captured = _capture_download(monkeypatch)
    main(["download", "--subject", "sub-03", "--space", "T1w"])
    assert captured["space"] == ["T1w"]


def test_cli_download_passes_desc(monkeypatch):
    captured = _capture_download(monkeypatch)
    main([
        "download", "--subject", "sub-03",
        "--desc", "singletrial",
    ])
    assert captured["desc"] == ["singletrial"]


def test_cli_download_passes_stat(monkeypatch):
    captured = _capture_download(monkeypatch)
    main(["download", "--subject", "sub-03", "--stat", "effect"])
    assert captured["stat"] == ["effect"]


def test_cli_download_passes_suffix(monkeypatch):
    captured = _capture_download(monkeypatch)
    main([
        "download", "--subject", "sub-03",
        "--suffix", "statmap",
    ])
    assert captured["suffix"] == ["statmap"]


def test_cli_download_passes_extension(monkeypatch):
    captured = _capture_download(monkeypatch)
    main([
        "download", "--subject", "sub-03",
        "--extension", "nii.gz",
    ])
    assert captured["extension"] == ["nii.gz"]


def test_cli_download_passes_n_jobs(monkeypatch):
    captured = _capture_download(monkeypatch)
    main([
        "download", "--subject", "sub-03",
        "--n-jobs", "4",
    ])
    assert captured["n_jobs"] == 4


def test_cli_download_passes_include_stimuli(monkeypatch):
    captured = _capture_download(monkeypatch)
    main([
        "download", "--subject", "sub-03",
        "--include-stimuli",
    ])
    assert captured["include_stimuli"] is True


def test_cli_download_passes_include_localizers(monkeypatch):
    captured = _capture_download(monkeypatch)
    main([
        "download", "--subject", "sub-03",
        "--include-localizers",
    ])
    assert captured["include_localizers"] is True


def test_cli_download_passes_include_retinotopy(monkeypatch):
    captured = _capture_download(monkeypatch)
    main([
        "download", "--subject", "sub-03",
        "--include-retinotopy",
    ])
    assert captured["include_retinotopy"] is True


def test_cli_download_mapping(monkeypatch):
    captured = {}
    monkeypatch.setattr(
        "laion_fmri.download.download_mapping",
        lambda **kwargs: captured.update(kwargs),
    )
    main([
        "download-mapping", "--subject", "all", "--ses", "Foveal",
        "--include-raw",
    ])
    assert captured["subject"] == "all"
    assert captured["ses"] == ["Foveal"]
    assert captured["include_raw"] is True
    assert captured["include_preproc"] is False


def test_cli_download_captions(monkeypatch):
    called = {}

    def fake_download_captions():
        called["ok"] = True

    monkeypatch.setattr(
        "laion_fmri.download.download_captions", fake_download_captions,
    )
    main(["download-captions"])
    assert called["ok"] is True


def test_cli_download_labels(monkeypatch):
    called = {}

    def fake_download_labels():
        called["ok"] = True

    monkeypatch.setattr(
        "laion_fmri.download.download_labels", fake_download_labels,
    )
    main(["download-labels"])
    assert called["ok"] is True


def test_cli_download_passes_all_filters_combined(monkeypatch):
    captured = _capture_download(monkeypatch)
    main([
        "download", "--subject", "sub-03",
        "--ses", "ses-01", "ses-02",
        "--task", "images",
        "--space", "T1w",
        "--desc", "singletrial",
        "--stat", "effect",
        "--suffix", "statmap",
        "--extension", "nii.gz",
        "--n-jobs", "2",
        "--include-stimuli",
    ])
    assert captured["subject"] == "sub-03"
    assert captured["ses"] == ["ses-01", "ses-02"]
    assert captured["task"] == ["images"]
    assert captured["space"] == ["T1w"]
    assert captured["desc"] == ["singletrial"]
    assert captured["stat"] == ["effect"]
    assert captured["suffix"] == ["statmap"]
    assert captured["extension"] == ["nii.gz"]
    assert captured["n_jobs"] == 2
    assert captured["include_stimuli"] is True


# ── include_* opt-in flags on the download subcommand ─────────


def test_cli_download_forwards_include_freesurfer(monkeypatch):
    """``--include-freesurfer`` reaches the Python download() call."""
    captured = _capture_download(monkeypatch)
    main([
        "download", "--subject", "sub-03",
        "--include-freesurfer",
    ])
    assert captured["include_freesurfer"] is True


def test_cli_download_include_freesurfer_default_false(monkeypatch):
    """Absent flag leaves ``include_freesurfer`` at False."""
    captured = _capture_download(monkeypatch)
    main(["download", "--subject", "sub-03"])
    assert captured.get("include_freesurfer", False) is False


def test_cli_download_forwards_include_anatomical(monkeypatch):
    """``--include-anatomical`` reaches the Python download() call."""
    captured = _capture_download(monkeypatch)
    main([
        "download", "--subject", "sub-03",
        "--include-anatomical",
    ])
    assert captured["include_anatomical"] is True


def test_cli_download_include_anatomical_default_false(monkeypatch):
    """Absent flag leaves ``include_anatomical`` at False."""
    captured = _capture_download(monkeypatch)
    main(["download", "--subject", "sub-03"])
    assert captured.get("include_anatomical", False) is False


def test_cli_download_forwards_include_raw(monkeypatch):
    """``--include-raw`` reaches the Python download() call."""
    captured = _capture_download(monkeypatch)
    main([
        "download", "--subject", "sub-03",
        "--include-raw",
    ])
    assert captured["include_raw"] is True


def test_cli_download_include_raw_default_false(monkeypatch):
    """Absent flag leaves ``include_raw`` at False."""
    captured = _capture_download(monkeypatch)
    main(["download", "--subject", "sub-03"])
    assert captured.get("include_raw", False) is False


# ── download-raw subcommand ────────────────────────────────────


def _capture_download_raw(monkeypatch):
    """Replace download_raw() with a recorder; return captured kwargs."""
    captured = {}

    def fake_download_raw(**kwargs):
        captured.update(kwargs)

    monkeypatch.setattr(
        "laion_fmri.download.download_raw", fake_download_raw,
    )
    return captured


def test_cli_download_raw_forwards_subject_and_n_jobs(monkeypatch):
    """Bare ``download-raw`` call forwards subject and default n_jobs."""
    captured = _capture_download_raw(monkeypatch)
    main([
        "download-raw", "--subject", "sub-03",
        "--n-jobs", "4",
    ])
    assert captured["subject"] == "sub-03"
    assert captured["n_jobs"] == 4


def test_cli_download_raw_forwards_ses_task(monkeypatch):
    """``--ses`` and ``--task`` forward to ``download_raw``."""
    captured = _capture_download_raw(monkeypatch)
    main([
        "download-raw", "--subject", "sub-03",
        "--ses", "ses-01",
        "--task", "images",
    ])
    assert captured["ses"] == ["ses-01"]
    assert captured["task"] == ["images"]


def test_cli_download_raw_forwards_run_echo_part(monkeypatch):
    """Raw-specific filters ``--run``/``--echo``/``--part`` forward."""
    captured = _capture_download_raw(monkeypatch)
    main([
        "download-raw", "--subject", "sub-03",
        "--run", "01",
        "--echo", "1",
        "--part", "mag",
    ])
    assert captured["run"] == ["01"]
    assert captured["echo"] == ["1"]
    assert captured["part"] == ["mag"]


def test_cli_download_raw_forwards_suffix_extension(monkeypatch):
    """``--suffix events --extension tsv`` forwards to ``download_raw``."""
    captured = _capture_download_raw(monkeypatch)
    main([
        "download-raw", "--subject", "sub-03",
        "--suffix", "events",
        "--extension", "tsv",
    ])
    assert captured["suffix"] == ["events"]
    assert captured["extension"] == ["tsv"]


def test_cli_unreachable_bucket_prints_one_line_and_exits_1(
    monkeypatch, capsys,
):
    import subprocess

    import pytest

    def run(cmd, **kwargs):
        raise subprocess.CalledProcessError(
            returncode=255, cmd=cmd,
            stderr='\nFailed to connect to proxy URL: "http://127.0.0.1:9"\n',
        )

    monkeypatch.setattr("laion_fmri._s3_engine.subprocess.run", run)
    with pytest.raises(SystemExit) as caught:
        main(["info"])
    assert caught.value.code == 1
    err = capsys.readouterr().err
    assert err == (
        "laion-fmri: Could not reach the LAION-fMRI bucket on S3. Check the "
        "internet connection (and any proxy settings), then try again. "
        'AWS CLI: Failed to connect to proxy URL: "http://127.0.0.1:9"\n'
    )


def test_cli_missing_awscli_prints_one_line_and_exits_1(
    monkeypatch, capsys,
):
    def run(cmd, **kwargs):
        raise AssertionError("no AWS CLI process may start")

    monkeypatch.setattr("laion_fmri._s3_engine.subprocess.run", run)
    monkeypatch.setattr(
        "laion_fmri._s3_engine._awscli_installed", lambda: False,
    )
    with pytest.raises(SystemExit) as caught:
        main(["info"])
    assert caught.value.code == 1
    assert capsys.readouterr().err == (
        "laion-fmri: LAION-fMRI requires the Python package 'awscli' for "
        "S3 access, but it is not installed in the current environment. "
        "Install it with: python -m pip install awscli\n"
    )
