"""Tests for the S3 engine wrapping the AWS CLI."""

import json
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from laion_fmri._s3_engine import (
    download_key,
    list_common_prefixes,
    list_prefix_keys,
    list_prefix_objects,
    sync_prefix,
)


@pytest.fixture(autouse=True)
def _awscli_present(monkeypatch):
    """These tests mock the AWS CLI call; run them with or without awscli."""
    monkeypatch.setattr(
        "laion_fmri._s3_engine._awscli_installed", lambda: True,
        raising=False,
    )


def _completed(stdout="", stderr="", returncode=0):
    """Build a CompletedProcess-like object for mocks."""
    return SimpleNamespace(
        stdout=stdout, stderr=stderr, returncode=returncode,
    )


# ── _aws subprocess shape ───────────────────────────────────────


@patch("laion_fmri._s3_engine.subprocess.run")
def test_cli_always_includes_region_and_no_sign_request(mock_run):
    """The bucket is public; every aws call goes anonymous."""
    mock_run.return_value = _completed(stdout='{"Contents":[]}')

    list_prefix_keys("laion-fmri", "x/")

    cmd = mock_run.call_args.args[0]
    assert cmd[:3] == [sys.executable, "-m", "awscli"]
    assert "--region" in cmd
    assert "us-west-2" in cmd
    assert "--no-sign-request" in cmd


# ── list_prefix_keys ────────────────────────────────────────────


@patch("laion_fmri._s3_engine.subprocess.run")
def test_list_prefix_keys_parses_contents(mock_run):
    payload = {
        "Contents": [
            {"Key": "a/1.txt"},
            {"Key": "a/2.txt"},
        ],
    }
    mock_run.return_value = _completed(stdout=json.dumps(payload))

    assert list_prefix_keys("laion-fmri", "a/") == [
        "a/1.txt",
        "a/2.txt",
    ]


@patch("laion_fmri._s3_engine.subprocess.run")
def test_list_prefix_keys_empty_response(mock_run):
    mock_run.return_value = _completed(stdout="")
    assert list_prefix_keys("laion-fmri", "x/") == []


@patch("laion_fmri._s3_engine.subprocess.run")
def test_list_prefix_keys_uses_list_objects_v2(mock_run):
    mock_run.return_value = _completed(stdout="")
    list_prefix_keys("laion-fmri", "a/")
    cmd = mock_run.call_args.args[0]
    assert cmd[:5] == [
        sys.executable, "-m", "awscli", "s3api", "list-objects-v2",
    ]
    assert "--bucket" in cmd
    assert "laion-fmri" in cmd
    assert "--prefix" in cmd
    assert "a/" in cmd


# ── list_prefix_objects (key + size) ────────────────────────────


@patch("laion_fmri._s3_engine.subprocess.run")
def test_list_prefix_objects_parses_size(mock_run):
    payload = {
        "Contents": [
            {"Key": "a/1.txt", "Size": 100},
            {"Key": "a/2.txt", "Size": 250},
        ],
    }
    mock_run.return_value = _completed(stdout=json.dumps(payload))

    objs = list_prefix_objects("laion-fmri", "a/")
    assert objs == [
        {"Key": "a/1.txt", "Size": 100},
        {"Key": "a/2.txt", "Size": 250},
    ]


@patch("laion_fmri._s3_engine.subprocess.run")
def test_list_prefix_objects_empty(mock_run):
    mock_run.return_value = _completed(stdout="")
    assert list_prefix_objects("laion-fmri", "x/") == []


# ── list_common_prefixes ────────────────────────────────────────


@patch("laion_fmri._s3_engine.subprocess.run")
def test_list_common_prefixes_parses_names(mock_run):
    payload = {
        "CommonPrefixes": [
            {"Prefix": "derivatives/glmsingle-tedana/sub-01/"},
            {"Prefix": "derivatives/glmsingle-tedana/sub-03/"},
        ],
    }
    mock_run.return_value = _completed(stdout=json.dumps(payload))

    names = list_common_prefixes(
        "laion-fmri", "derivatives/glmsingle-tedana/",
    )
    assert names == ["sub-01", "sub-03"]


@patch("laion_fmri._s3_engine.subprocess.run")
def test_list_common_prefixes_uses_delimiter(mock_run):
    mock_run.return_value = _completed(stdout="")
    list_common_prefixes("laion-fmri", "a/")
    cmd = mock_run.call_args.args[0]
    assert "--delimiter" in cmd
    idx = cmd.index("--delimiter")
    assert cmd[idx + 1] == "/"


# ── download_key ────────────────────────────────────────────────


@patch("laion_fmri._s3_engine.subprocess.run")
def test_download_key_runs_s3_cp(mock_run, tmp_path):
    mock_run.return_value = _completed()
    dest = tmp_path / "out" / "file.bin"

    download_key("laion-fmri", "a/file.bin", dest)

    cmd = mock_run.call_args.args[0]
    assert cmd[:5] == [sys.executable, "-m", "awscli", "s3", "cp"]
    assert "s3://laion-fmri/a/file.bin" in cmd
    assert str(dest) in cmd


@patch("laion_fmri._s3_engine.subprocess.run")
def test_download_key_creates_parent_dirs(mock_run, tmp_path):
    mock_run.return_value = _completed()
    dest = tmp_path / "deep" / "nested" / "x.bin"

    download_key("bucket", "key", dest)

    assert dest.parent.exists()


# ── sync_prefix ─────────────────────────────────────────────────


@patch("laion_fmri._s3_engine.subprocess.run")
def test_sync_prefix_runs_s3_sync(mock_run, tmp_path):
    mock_run.return_value = _completed(stdout="")
    sync_prefix("laion-fmri", "a/", tmp_path)

    cmd = mock_run.call_args.args[0]
    assert cmd[:5] == [sys.executable, "-m", "awscli", "s3", "sync"]
    assert "s3://laion-fmri/a/" in cmd
    assert str(tmp_path / "a") in cmd


@patch("laion_fmri._s3_engine.subprocess.run")
def test_sync_prefix_parses_downloaded_keys(mock_run, tmp_path):
    stdout = (
        "download: s3://laion-fmri/a/1.txt to /tmp/a/1.txt\n"
        "download: s3://laion-fmri/a/2.txt to /tmp/a/2.txt\n"
    )
    mock_run.return_value = _completed(stdout=stdout)

    downloaded = sync_prefix("laion-fmri", "a/", tmp_path)
    assert downloaded == ["a/1.txt", "a/2.txt"]


@patch("laion_fmri._s3_engine.subprocess.run")
def test_sync_prefix_returns_empty_when_nothing_to_download(
    mock_run, tmp_path,
):
    mock_run.return_value = _completed(stdout="")
    assert sync_prefix("laion-fmri", "a/", tmp_path) == []


@patch("laion_fmri._s3_engine.subprocess.run")
def test_sync_prefix_ignores_non_download_lines(mock_run, tmp_path):
    stdout = (
        "Completed 1.0 MiB/1.0 MiB (500 KiB/s)\n"
        "download: s3://laion-fmri/a/1.txt to /tmp/a/1.txt\n"
        "upload: x (should never happen but guard against it)\n"
    )
    mock_run.return_value = _completed(stdout=stdout)

    downloaded = sync_prefix("laion-fmri", "a/", tmp_path)
    assert downloaded == ["a/1.txt"]


# ── error propagation ───────────────────────────────────────────


@patch("laion_fmri._s3_engine.subprocess.run")
def test_cli_failure_propagates_as_called_process_error(mock_run):
    mock_run.side_effect = subprocess.CalledProcessError(
        returncode=1, cmd=["aws"], stderr="denied",
    )
    with pytest.raises(subprocess.CalledProcessError):
        list_prefix_keys("laion-fmri", "x/")


#: The AWS CLI's last stderr line when it cannot reach S3.
CONNECTION_FAILURES = [
    'Could not connect to the endpoint URL: "https://laion-fmri.s3.'
    'us-west-2.amazonaws.com/?list-type=2&prefix=x%2F"',
    'Failed to connect to proxy URL: "http://127.0.0.1:9"',
    'Connect timeout on endpoint URL: "https://laion-fmri.s3.'
    'us-west-2.amazonaws.com/x"',
]


@pytest.mark.parametrize("line", CONNECTION_FAILURES,
                         ids=["endpoint", "proxy", "timeout"])
@patch("laion_fmri._s3_engine.subprocess.run")
def test_unreachable_bucket_gives_a_readable_error(mock_run, line):
    from laion_fmri import BucketNotReachableError

    cmd = [sys.executable, "-m", "awscli", "s3api", "list-objects-v2"]
    mock_run.side_effect = subprocess.CalledProcessError(
        returncode=255, cmd=cmd, stderr=f"\n{line}\n",
    )
    with pytest.raises(BucketNotReachableError) as caught:
        list_prefix_keys("laion-fmri", "x/")

    assert isinstance(caught.value, subprocess.CalledProcessError)
    assert str(caught.value) == (
        "Could not reach the LAION-fMRI bucket on S3. Check the internet "
        "connection (and any proxy settings), then try again. "
        f"AWS CLI: {line}"
    )
    assert "awscli" not in str(caught.value)
    assert caught.value.__suppress_context__
    assert (caught.value.returncode, caught.value.cmd) == (255, cmd)


@patch("laion_fmri._s3_engine.subprocess.run")
def test_unreachable_bucket_on_copy_keeps_the_called_process_error(
    mock_run, tmp_path,
):
    """``s3 cp`` prefixes its message with ``fatal error:``."""
    from laion_fmri import BucketNotReachableError

    mock_run.side_effect = subprocess.CalledProcessError(
        returncode=1, cmd=["aws"],
        stderr=f"fatal error: {CONNECTION_FAILURES[1]}\n",
    )
    with pytest.raises(BucketNotReachableError, match=(
        r"AWS CLI: fatal error: Failed to connect to proxy URL"
    )):
        download_key("laion-fmri", "a/1.txt", tmp_path / "1.txt")


@patch("laion_fmri._s3_engine.subprocess.run")
def test_access_denied_stays_a_plain_called_process_error(mock_run):
    """Callers tell AccessDenied apart by the stderr of the error."""
    stderr = ("fatal error: An error occurred (AccessDenied) when "
              "calling the GetObject operation: Access Denied")
    mock_run.side_effect = subprocess.CalledProcessError(
        returncode=1, cmd=["aws"], stderr=stderr,
    )
    with pytest.raises(subprocess.CalledProcessError) as caught:
        list_prefix_keys("laion-fmri", "x/")
    assert type(caught.value) is subprocess.CalledProcessError
    assert caught.value.stderr == stderr


# ── awscli not installed ────────────────────────────────────────

AWSCLI_MISSING = (
    "LAION-fMRI requires the Python package 'awscli' for S3 access, "
    "but it is not installed in the current environment. Install it "
    "with: python -m pip install awscli"
)


@patch("laion_fmri._s3_engine.subprocess.run")
def test_missing_awscli_gives_a_readable_error(
    mock_run, monkeypatch, tmp_path,
):
    """No AWS CLI process is started when the module is missing."""
    from laion_fmri import AwsCliNotInstalledError

    monkeypatch.setattr(
        "laion_fmri._s3_engine._awscli_installed", lambda: False,
    )
    with pytest.raises(AwsCliNotInstalledError) as caught:
        list_prefix_keys("laion-fmri", "x/")
    assert str(caught.value) == AWSCLI_MISSING
    assert isinstance(caught.value, RuntimeError)
    assert not isinstance(caught.value, subprocess.CalledProcessError)

    with pytest.raises(AwsCliNotInstalledError):
        download_key("laion-fmri", "a/1.txt", tmp_path / "1.txt")
    mock_run.assert_not_called()


def test_awscli_installed_asks_for_the_awscli_module(monkeypatch):
    from laion_fmri import _s3_engine

    monkeypatch.undo()  # the real check, not the autouse stand-in
    asked = []

    def find_spec(name):
        asked.append(name)
        return None

    monkeypatch.setattr(_s3_engine, "find_spec", find_spec)
    assert _s3_engine._awscli_installed() is False
    monkeypatch.setattr(_s3_engine, "find_spec", lambda name: object())
    assert _s3_engine._awscli_installed() is True
    assert asked == ["awscli"]
