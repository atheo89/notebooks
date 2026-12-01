"""Unit tests for manifests.tools.backfill_rhoai_params_tags (no network)."""

from __future__ import annotations

import pytest

from manifests.tools import backfill_rhoai_params_tags as mod

_SAMPLE_DIGEST = "sha256:4e0c3457dc3d9fd552a367f0d17f838e7021f0b479a0a1f4bfeacb7fda6375e0"
_REPO = "rhoai/odh-workbench-jupyter-minimal-cpu-py312-rhel9"


def test_is_managed_param_key():
    assert mod.is_managed_param_key("odh-workbench-jupyter-minimal-cpu-py312-ubi9-3-5")
    assert mod.is_managed_param_key("odh-workbench-jupyter-minimal-cpu-py312-ubi9-3-7")
    assert not mod.is_managed_param_key("odh-workbench-jupyter-minimal-cpu-py312-ubi9-3-4")
    assert not mod.is_managed_param_key("odh-workbench-jupyter-minimal-cpu-py312-ubi9-2025-2")


def test_stream_prefix_from_param_key():
    assert mod.stream_prefix_from_param_key("odh-workbench-jupyter-minimal-cpu-py312-ubi9-3-6") == "3.6"


def test_parse_and_format_rhoai_params_value():
    digest_only = f"registry.redhat.io/{_REPO}@{_SAMPLE_DIGEST}"
    repo, tag, digest = mod.parse_rhoai_params_value(digest_only)
    assert repo == _REPO
    assert tag is None
    assert digest == _SAMPLE_DIGEST

    tagged = f"registry.redhat.io/{_REPO}:v3.5.0-1786514915@{_SAMPLE_DIGEST}"
    repo2, tag2, digest2 = mod.parse_rhoai_params_value(tagged)
    assert repo2 == _REPO
    assert tag2 == "v3.5.0-1786514915"
    assert digest2 == _SAMPLE_DIGEST
    assert mod.format_rhoai_params_value(_REPO, "v3.5.0-1786514915", _SAMPLE_DIGEST) == tagged


def test_choose_pinned_tag_prefers_stream_and_v_prefix():
    tags = ["1786515678", "v3.5.0", "v3.5.0-1786514915", "v3.6.0-999"]
    assert mod.choose_pinned_tag(tags, "3.5") == "v3.5.0-1786514915"


def test_backfill_line_skips_when_already_pinned():
    key = "odh-workbench-jupyter-minimal-cpu-py312-ubi9-3-5"
    value = f"registry.redhat.io/{_REPO}:v3.5.0-1786514915@{_SAMPLE_DIGEST}"
    new_value, err = mod.backfill_line(key, value, dry_run=True)
    assert err is None
    assert new_value == value


def test_backfill_line_rejects_unsupported_ref():
    with pytest.raises(ValueError, match="unsupported"):
        mod.parse_rhoai_params_value("quay.io/foo/bar@sha256:" + "a" * 64)
