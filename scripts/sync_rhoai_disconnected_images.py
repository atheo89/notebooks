#!/usr/bin/env python3
"""Sync workbench image refs from manifests/rhoai/base/params.env into rhoai-disconnected-images.yaml."""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

from manifests.tools.commit_env_refs import parse_env_file

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_MAP = _REPO_ROOT / "ci" / "rhoai_disconnected_sync_map.yaml"
_DEFAULT_PARAMS = _REPO_ROOT / "manifests" / "rhoai" / "base" / "params.env"

_PARAM_STREAM_RE = re.compile(r"-ubi9-(.+)$")
_RHOAI_LINE_RE = re.compile(
    r"^(- )(registry\.redhat\.io/rhoai/[^:]+)(?::[^@\s]+)?(@sha256:[a-f0-9]{64})\s*$"
)
_IMAGE_PREFIX_RE = re.compile(r"^(registry\.redhat\.io/rhoai/[^:]+)")


@dataclass(frozen=True)
class StreamSection:
    suffix: str
    section_marker: str
    header_if_missing: str
    insert_before_marker: str


def load_map(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def notebook_branch_to_additional_branch(map_doc: dict, notebook_branch: str) -> str:
    branches = map_doc.get("notebook_branches") or {}
    entry = branches.get(notebook_branch)
    if entry is None:
        msg = f"unsupported notebooks branch for disconnected sync: {notebook_branch!r}"
        raise ValueError(msg)
    return entry["additional_images_branch"]


def stream_suffix_from_param_key(key: str) -> str | None:
    match = _PARAM_STREAM_RE.search(key)
    if match is None:
        return None
    return match.group(1)


def image_pull_prefix(pull_spec: str) -> str:
    head = pull_spec.strip().split("@", 1)[0]
    match = _IMAGE_PREFIX_RE.match(head)
    if match is None:
        msg = f"not a registry.redhat.io/rhoai workbench reference: {pull_spec!r}"
        raise ValueError(msg)
    return match.group(1)


def normalize_list_ref(pull_spec: str) -> str:
    """Use params.env pull spec as disconnected list entry (tag@digest when present)."""
    return pull_spec.strip()


def workbench_refs_from_params(
    params_path: Path,
    *,
    key_prefix: str,
) -> dict[tuple[str, str], str]:
    """Map (image repo prefix, stream suffix) → full pull spec."""
    env = parse_env_file(params_path)
    out: dict[tuple[str, str], str] = {}
    for key, value in env.items():
        if not key.startswith(key_prefix):
            continue
        if not value.startswith("registry.redhat.io/rhoai/"):
            continue
        suffix = stream_suffix_from_param_key(key)
        if suffix is None:
            continue
        prefix = image_pull_prefix(value)
        out[(prefix, suffix)] = normalize_list_ref(value)
    return out


def parse_stream_sections(map_doc: dict) -> dict[str, StreamSection]:
    raw = map_doc.get("stream_sections") or {}
    sections: dict[str, StreamSection] = {}
    for suffix, cfg in raw.items():
        sections[suffix] = StreamSection(
            suffix=suffix,
            section_marker=cfg["section_marker"],
            header_if_missing=cfg["header_if_missing"],
            insert_before_marker=cfg["insert_before_marker"],
        )
    return sections


def find_insert_index(lines: list[str], marker: str) -> int:
    for idx, line in enumerate(lines):
        if marker in line:
            return idx
    msg = f"marker not found in disconnected file: {marker!r}"
    raise ValueError(msg)


def section_has_marker(lines: list[str], marker: str) -> bool:
    return any(marker in line and line.lstrip().startswith("#") for line in lines)


def marker_to_stream(stream_sections: dict[str, StreamSection]) -> dict[str, str]:
    return {cfg.section_marker: suffix for suffix, cfg in stream_sections.items()}


def stream_for_line_index(lines: list[str], index: int, marker_to_stream: dict[str, str]) -> str | None:
    for line in reversed(lines[: index + 1]):
        stripped = line.strip()
        if not stripped.startswith("#"):
            continue
        for marker, stream in marker_to_stream.items():
            if marker in stripped:
                return stream
    return None


def existing_repo_stream_pairs(
    lines: list[str],
    marker_to_stream: dict[str, str],
) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for idx, line in enumerate(lines):
        match = _RHOAI_LINE_RE.match(line)
        if match is None:
            continue
        stream = stream_for_line_index(lines, idx, marker_to_stream)
        if stream is None:
            continue
        found.add((match.group(2), stream))
    return found


def update_disconnected_yaml(
    lines: list[str],
    desired: dict[tuple[str, str], str],
    stream_sections: dict[str, StreamSection],
    *,
    add_missing: bool,
) -> tuple[list[str], int]:
    marker_map = marker_to_stream(stream_sections)
    changes = 0
    updated: list[str] = []
    for idx, line in enumerate(lines):
        match = _RHOAI_LINE_RE.match(line)
        if match is None:
            updated.append(line)
            continue
        repo = match.group(2)
        stream = stream_for_line_index(lines, idx, marker_map)
        if stream is None:
            updated.append(line)
            continue
        lookup = (repo, stream)
        if lookup not in desired:
            updated.append(line)
            continue
        new_spec = desired[lookup]
        new_line = f"- {new_spec}"
        if new_line != line.rstrip():
            changes += 1
            updated.append(new_line)
        else:
            updated.append(line)

    if not add_missing:
        return updated, changes

    present = existing_repo_stream_pairs(updated, marker_map)
    missing_by_stream: dict[str, list[str]] = {}
    for (repo, stream), spec in sorted(desired.items()):
        if (repo, stream) in present:
            continue
        missing_by_stream.setdefault(stream, []).append(f"- {spec}")

    for stream, new_lines in missing_by_stream.items():
        section = stream_sections.get(stream)
        if section is None:
            continue
        if section_has_marker(updated, section.section_marker):
            insert_at = find_insert_index(updated, section.section_marker)
            for offset in range(insert_at + 1, len(updated)):
                if updated[offset].strip().startswith("#"):
                    insert_at = offset
                    break
            else:
                insert_at = len(updated)
            updated[insert_at:insert_at] = new_lines
            changes += len(new_lines)
            continue

        insert_at = find_insert_index(updated, section.insert_before_marker)
        block = [section.header_if_missing, *new_lines, ""]
        updated[insert_at:insert_at] = block
        changes += len(new_lines) + (1 if section.header_if_missing else 0)

    return updated, changes


def sync_file(
    *,
    params_path: Path,
    disconnected_path: Path,
    map_path: Path,
    add_missing: bool,
    dry_run: bool = False,
) -> int:
    map_doc = load_map(map_path)
    key_prefix = map_doc.get("param_key_prefix", "odh-workbench-")
    desired = workbench_refs_from_params(params_path, key_prefix=key_prefix)
    stream_sections = parse_stream_sections(map_doc)

    text = disconnected_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    new_lines, changes = update_disconnected_yaml(
        lines,
        desired,
        stream_sections,
        add_missing=add_missing,
    )
    if changes == 0:
        return 0
    if dry_run:
        return changes
    disconnected_path.write_text("\n".join(new_lines) + ("\n" if text.endswith("\n") else ""), encoding="utf-8")
    return changes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--notebook-branch",
        help="Notebooks git branch (e.g. rhoai-3.6); used with --map to resolve target branch name",
    )
    parser.add_argument(
        "--params",
        type=Path,
        default=_DEFAULT_PARAMS,
        help="Path to manifests/rhoai/base/params.env",
    )
    parser.add_argument(
        "--disconnected-yaml",
        type=Path,
        required=True,
        help="Path to rhoai-disconnected-images.yaml (checkout of rhoai-additional-images)",
    )
    parser.add_argument(
        "--map",
        type=Path,
        default=_DEFAULT_MAP,
        help="Path to ci/rhoai_disconnected_sync_map.yaml",
    )
    parser.add_argument(
        "--no-add-missing",
        action="store_true",
        help="Only update existing list entries; do not insert new sections/lines",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print number of changes without writing",
    )
    args = parser.parse_args(argv)

    if args.notebook_branch:
        map_doc = load_map(args.map)
        target = notebook_branch_to_additional_branch(map_doc, args.notebook_branch)
        print(f"notebooks branch {args.notebook_branch!r} → additional-images branch {target!r}", file=sys.stderr)

    changes = sync_file(
        params_path=args.params,
        disconnected_path=args.disconnected_yaml,
        map_path=args.map,
        add_missing=not args.no_add_missing,
        dry_run=args.dry_run,
    )
    verb = "would apply" if args.dry_run else "applied"
    print(f"{verb} {changes} change(s)")
    return 0 if changes >= 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())