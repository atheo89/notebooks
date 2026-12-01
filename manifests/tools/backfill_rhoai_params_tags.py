#!/usr/bin/env python3
"""Backfill tag@digest refs on supported RHOAI stream keys in manifests/rhoai/base/params.env."""

from __future__ import annotations

import argparse
import json
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import certifi

from manifests.tools import skopeo_inspect
from manifests.tools.commit_env_refs import parse_env_file

API_BASE = "https://catalog.redhat.com/api/containers/v1"
REGISTRY = "registry.access.redhat.com"
PULL_PREFIX = "registry.redhat.io/"

_MANAGED_KEY_RE = re.compile(r"-ubi9-3-(?:5|6|7)$")
_PINNED_TAG_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)-(\d+)$")

_DIGEST_ONLY_RE = re.compile(r"^(?P<prefix>registry\.redhat\.io/rhoai/[^:]+)@(?P<digest>sha256:[a-f0-9]{64})$")
_TAG_DIGEST_RE = re.compile(
    r"^(?P<prefix>registry\.redhat\.io/rhoai/[^:]+):(?P<tag>[^@\s]+)@(?P<digest>sha256:[a-f0-9]{64})$"
)


def is_managed_param_key(key: str) -> bool:
    return _MANAGED_KEY_RE.search(key) is not None


def stream_prefix_from_param_key(key: str) -> str:
    match = re.search(r"-ubi9-3-(\d+)$", key)
    if match is None:
        msg = f"cannot derive release stream from param key: {key!r}"
        raise ValueError(msg)
    return f"3.{match.group(1)}"


def parse_rhoai_params_value(value: str) -> tuple[str, str | None, str]:
    """Return (repo path under rhoai/, tag or None, digest)."""
    tagged = _TAG_DIGEST_RE.match(value)
    if tagged:
        repo_path = tagged.group("prefix").removeprefix(PULL_PREFIX)
        return repo_path, tagged.group("tag"), tagged.group("digest")
    bare = _DIGEST_ONLY_RE.match(value)
    if bare:
        repo_path = bare.group("prefix").removeprefix(PULL_PREFIX)
        return repo_path, None, bare.group("digest")
    msg = f"unsupported RHOAI image reference: {value!r}"
    raise ValueError(msg)


def format_rhoai_params_value(repo_path: str, tag: str, digest: str) -> str:
    return f"{PULL_PREFIX}{repo_path}:{tag}@{digest}"


def choose_pinned_tag(tag_names: list[str], stream_prefix: str) -> str | None:
    """Pick the fully pinned tag (semver-build) for the release stream."""
    candidates: list[str] = []
    for name in tag_names:
        match = _PINNED_TAG_RE.match(name)
        if match is None:
            continue
        major, minor, _patch, _build = match.groups()
        if f"{major}.{minor}" != stream_prefix:
            continue
        candidates.append(name)

    if not candidates:
        return None

    numeric_builds = {name for name in tag_names if name.isdigit()}
    for tag in candidates:
        build = _PINNED_TAG_RE.match(tag)
        if build and build.group(4) in numeric_builds:
            return tag if tag.startswith("v") else f"v{tag}"

    def sort_key(tag: str) -> tuple[int, str, str]:
        build = _PINNED_TAG_RE.match(tag)
        build_id = build.group(4) if build else ""
        normalized = tag if tag.startswith("v") else f"v{tag}"
        return (0 if tag.startswith("v") else 1, build_id, normalized)

    chosen = sorted(candidates, key=sort_key)[-1]
    return chosen if chosen.startswith("v") else f"v{chosen}"


def get_json(url: str) -> dict[str, Any]:
    ctx = ssl.create_default_context(cafile=certifi.where())
    req = urllib.request.Request(url)  # ruff: ignore[S310]
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=60) as response:  # ruff: ignore[suspicious-url-open-usage]
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError, TimeoutError, json.JSONDecodeError:
        return {"data": []}


def tag_from_skopeo_labels(repo_path: str, digest: str, stream_prefix: str) -> str | None:
    """Build vX.Y.Z-<build> from image labels when Pyxis has no digest match."""
    for image_ref in (f"quay.io/{repo_path}@{digest}", f"{PULL_PREFIX}{repo_path}@{digest}"):
        try:
            inspected = skopeo_inspect.inspect_image(image_ref)
        except ValueError:
            continue
        labels = inspected.payload.get("Labels")
        if not isinstance(labels, dict):
            continue
        version = labels.get("version")
        release = labels.get("release")
        if not isinstance(version, str) or not isinstance(release, str):
            continue
        ver = version if version.startswith("v") else f"v{version}"
        pinned = ver if ver.endswith(f"-{release}") else f"{ver}-{release}"
        if re.match(rf"^v{re.escape(stream_prefix)}\.", pinned):
            return pinned
    return None


def lookup_tag_for_digest(repo_path: str, digest: str) -> list[str]:
    encoded_filter = urllib.parse.quote(f"repositories.manifest_list_digest=={digest}")
    include = urllib.parse.quote("data.repositories.tags.name")
    img_url = (
        f"{API_BASE}/repositories/registry/{REGISTRY}/repository/{repo_path}/images"
        f"?page_size=1&page=0&filter={encoded_filter}&include={include}"
    )
    img_resp = get_json(img_url)
    data = img_resp.get("data", [])
    if not data:
        return []
    tags: list[str] = []
    for repo_block in data[0].get("repositories", []):
        for tag in repo_block.get("tags", []):
            name = tag.get("name")
            if isinstance(name, str):
                tags.append(name)
    return tags


def backfill_line(key: str, value: str, *, dry_run: bool) -> tuple[str, str | None]:
    """Return (new_value, error_message). Skips when tag already present."""
    if not is_managed_param_key(key):
        return value, None

    repo_path, _existing_tag, digest = parse_rhoai_params_value(value)
    stream = stream_prefix_from_param_key(key)
    tag_names = lookup_tag_for_digest(repo_path, digest)
    chosen = choose_pinned_tag(tag_names, stream)
    if chosen is None:
        chosen = tag_from_skopeo_labels(repo_path, digest, stream)
    if chosen is None:
        return value, f"{key}: no pinned tag for digest {digest} (tags: {tag_names!r})"

    return format_rhoai_params_value(repo_path, chosen, digest), None


def backfill_params_env(
    path: Path,
    *,
    dry_run: bool,
    urlopen: Any | None = None,
) -> tuple[int, list[str]]:
    del urlopen  # reserved for tests; live path uses get_json
    lines = path.read_text(encoding="utf-8").splitlines()
    out_lines: list[str] = []
    errors: list[str] = []
    changed = 0

    entries = parse_env_file(path)
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            out_lines.append(line)
            continue
        if "=" not in stripped:
            out_lines.append(line)
            continue
        key, _, old_value = stripped.partition("=")
        key = key.strip()
        old_value = old_value.strip()
        if key not in entries:
            out_lines.append(line)
            continue

        new_value, err = backfill_line(key, old_value, dry_run=dry_run)
        if err:
            errors.append(err)
            out_lines.append(line)
            continue
        if new_value != old_value:
            changed += 1
        out_lines.append(f"{key}={new_value}")

    new_text = "\n".join(out_lines)
    if not errors and not dry_run:
        original = path.read_text(encoding="utf-8")
        if original != new_text:
            path.write_text(new_text + ("\n" if not new_text.endswith("\n") else ""), encoding="utf-8")

    return changed, errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--params-env",
        type=Path,
        default=Path("manifests/rhoai/base/params.env"),
        help="Path to RHOAI params.env",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print changes without writing")
    args = parser.parse_args()

    if not args.params_env.is_file():
        print(f"error: {args.params_env} not found", file=sys.stderr)
        return 1

    changed, errors = backfill_params_env(args.params_env, dry_run=args.dry_run)
    for err in errors:
        print(f"error: {err}", file=sys.stderr)
    if errors:
        return 1

    mode = "would update" if args.dry_run else "updated"
    print(f"{mode} {changed} line(s) in {args.params_env}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
