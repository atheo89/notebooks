"""Unit tests for scripts/sync_rhoai_disconnected_images.py."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.sync_rhoai_disconnected_images import (
    image_pull_prefix,
    notebook_branch_to_additional_branch,
    stream_suffix_from_param_key,
    update_disconnected_yaml,
    workbench_refs_from_params,
)
from scripts.sync_rhoai_disconnected_images import parse_stream_sections, load_map

_FIXTURE_YAML = """\
additional-images:
# Notebooks N-1 images. Addidtional list:
# 3.5: images
- registry.redhat.io/rhoai/odh-workbench-jupyter-minimal-cpu-py312-rhel9@sha256:4e0c3457dc3d9fd552a367f0d17f838e7021f0b479a0a1f4bfeacb7fda6375e0
# 2025-2: their inclusion
- registry.redhat.io/rhoai/odh-workbench-jupyter-minimal-cpu-py312-rhel9@sha256:792c7c809440655e19da5d50e4b7568f39b403e61eeacd9e0fa095fc01a5e167
"""


def test_notebook_branch_map():
    map_doc = load_map(Path(__file__).resolve().parents[3] / "ci" / "rhoai_disconnected_sync_map.yaml")
    assert notebook_branch_to_additional_branch(map_doc, "rhoai-3.6") == "rhoai-3.6"


def test_stream_suffix_from_key():
    assert stream_suffix_from_param_key("odh-workbench-jupyter-minimal-cpu-py312-ubi9-3-6") == "3-6"
    assert stream_suffix_from_param_key("odh-workbench-jupyter-minimal-cpu-py312-ubi9-2025-2") == "2025-2"


def test_image_pull_prefix_tag_digest():
    spec = (
        "registry.redhat.io/rhoai/odh-workbench-jupyter-minimal-cpu-py312-rhel9:"
        "v3.6.0-1793421266@sha256:11007a43ea33ab646e5a0be9bd63dafb2f0ac81d464b808d021305dc8acd38d9"
    )
    assert image_pull_prefix(spec) == "registry.redhat.io/rhoai/odh-workbench-jupyter-minimal-cpu-py312-rhel9"


def test_update_digest_and_tag(tmp_path: Path):
    params = tmp_path / "params.env"
    params.write_text(
        "odh-workbench-jupyter-minimal-cpu-py312-ubi9-3-5="
        "registry.redhat.io/rhoai/odh-workbench-jupyter-minimal-cpu-py312-rhel9:"
        "v3.5.0-1786514915@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n",
        encoding="utf-8",
    )
    desired = workbench_refs_from_params(params, key_prefix="odh-workbench-")
    map_doc = load_map(Path(__file__).resolve().parents[3] / "ci" / "rhoai_disconnected_sync_map.yaml")
    sections = parse_stream_sections(map_doc)
    lines = _FIXTURE_YAML.splitlines()
    new_lines, changes = update_disconnected_yaml(lines, desired, sections, add_missing=False)
    assert changes == 1  # 3.5 section only; 2025-2 line unchanged
    assert (
        new_lines[3]
        == "- registry.redhat.io/rhoai/odh-workbench-jupyter-minimal-cpu-py312-rhel9:"
        "v3.5.0-1786514915@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    )


def test_add_missing_3_6_section(tmp_path: Path):
    params = tmp_path / "params.env"
    params.write_text(
        "odh-workbench-jupyter-minimal-cpu-py312-ubi9-3-6="
        "registry.redhat.io/rhoai/odh-workbench-jupyter-minimal-cpu-py312-rhel9:"
        "v3.6.0-1@sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\n",
        encoding="utf-8",
    )
    desired = workbench_refs_from_params(params, key_prefix="odh-workbench-")
    map_doc = load_map(Path(__file__).resolve().parents[3] / "ci" / "rhoai_disconnected_sync_map.yaml")
    sections = parse_stream_sections(map_doc)
    lines = _FIXTURE_YAML.splitlines()
    new_lines, changes = update_disconnected_yaml(lines, desired, sections, add_missing=True)
    assert changes >= 2
    blob = "\n".join(new_lines)
    assert "# 3.6: images" in blob
    assert "v3.6.0-1@sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb" in blob