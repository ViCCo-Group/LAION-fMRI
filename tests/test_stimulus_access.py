"""Tests for the stimulus access client (laion_fmri._stimulus_access)."""

import hashlib
import io
import ssl
import urllib.error

import certifi
import pytest

from laion_fmri import _stimulus_access as access


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def contexts(monkeypatch):
    """Record the CA file of every TLS context the client builds."""
    made = []
    create = ssl.create_default_context

    def spy(*args, **kwargs):
        context = create(*args, **kwargs)
        made.append((kwargs.get("cafile"), context))
        return context

    monkeypatch.setattr(ssl, "create_default_context", spy)
    return made


def _fake_urlopen(body, seen):
    def urlopen(request, timeout=None, context=None):
        seen.append(context)
        return _Response(body)
    return urlopen


def test_requests_verify_with_the_certifi_bundle(monkeypatch, contexts):
    seen = []
    monkeypatch.setattr(access.urllib.request, "urlopen",
                        _fake_urlopen(b'{"current_terms_version": "1"}', seen))
    assert access.current_terms_version("https://service.test") == "1"
    assert [cafile for cafile, _ in contexts] == [certifi.where()]
    assert seen == [contexts[0][1]]
    assert seen[0].verify_mode == ssl.CERT_REQUIRED
    assert seen[0].check_hostname


def test_downloads_verify_with_the_certifi_bundle(
        monkeypatch, contexts, tmp_path):
    body = b"stimulus bytes"
    seen = []
    monkeypatch.setattr(access.urllib.request, "urlopen",
                        _fake_urlopen(body, seen))
    access.download_file(
        "https://bucket.test/file", tmp_path / "file.bin", len(body),
        hashlib.sha256(body).hexdigest(), show_progress=False,
    )
    assert (tmp_path / "file.bin").read_bytes() == body
    assert [cafile for cafile, _ in contexts] == [certifi.where()]
    assert seen == [contexts[0][1]]


def test_certificate_failure_names_the_service_and_the_reason(monkeypatch):
    reason = ssl.SSLCertVerificationError(
        1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: "
           "unable to get local issuer certificate")

    def urlopen(request, timeout=None, context=None):
        raise urllib.error.URLError(reason)

    monkeypatch.setattr(access.urllib.request, "urlopen", urlopen)
    with pytest.raises(access.AccessServiceError) as caught:
        access.fetch_manifest("https://service.test")
    message = str(caught.value)
    assert message.startswith(
        "Could not reach the access service at "
        "https://service.test/api/v1/manifest: ")
    assert "CERTIFICATE_VERIFY_FAILED" in message
    assert caught.value.__suppress_context__
