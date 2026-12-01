# RHOAI disconnected additional images sync

When `manifests/rhoai/base/params.env` changes on a RHDS release branch, workbench image
references for disconnected installs should track the same digests (and tags) in
[red-hat-data-services/rhoai-additional-images](https://github.com/red-hat-data-services/rhoai-additional-images)
`rhoai-disconnected-images.yaml` on the **matching train branch**.

## Branch map

| Notebooks (`red-hat-data-services/notebooks`) | Additional images repo branch |
|-----------------------------------------------|--------------------------------|
| `rhoai-3.3` | `rhoai-3.3` |
| `rhoai-3.4` | `rhoai-3.4` |
| `rhoai-3.5` | `rhoai-3.5` |
| `rhoai-3.6` | `rhoai-3.6` |
| `rhoai-3.7` | `rhoai-3.7` |

Authoritative machine-readable map: [`ci/rhoai_disconnected_sync_map.yaml`](../ci/rhoai_disconnected_sync_map.yaml).

## Params key → YAML section

Only keys starting with `odh-workbench-` in `params.env` are synced. The stream suffix after
`-ubi9-` selects the comment section in the disconnected file:

| Params suffix (`-ubi9-…`) | YAML section marker |
|---------------------------|---------------------|
| `3-7` | `# 3.7:` |
| `3-6` | `# 3.6:` |
| `3-5` | `# 3.5:` |
| `3-4` | `# 3.4:` |
| `2025-2` | `# 2025-2:` |
| `2025-1` | `# 2025-1:` |

Lines are matched and updated by **image repository name**
(`registry.redhat.io/rhoai/odh-workbench-…-rhel9`), not by section. New images for a stream
are inserted into (or before) the section configured in the map when absent from the list.

Disconnected list entries use the same pull spec as `params.env` when possible
(`tag@sha256:…`).

## Automation

Workflow: [`.github/workflows/sync-rhoai-disconnected-images.yaml`](../.github/workflows/sync-rhoai-disconnected-images.yaml)

- **Trigger:** push to `rhoai-3.*` that touches `params.env`, or manual `workflow_dispatch`.
- **Runs on:** `red-hat-data-services/notebooks` only.
- **Effect:** opens (or refreshes) a PR on `rhoai-additional-images` with branch
  `ci/sync-disconnected-from-notebooks-<train>` → base `rhoai-X.Y`.

### Repository secret

Create a fine-grained or classic PAT stored as **`RHOAI_ADDITIONAL_IMAGES_SYNC_TOKEN`** on
`red-hat-data-services/notebooks` with **contents** and **pull requests** write access to
`red-hat-data-services/rhoai-additional-images`. `GITHUB_TOKEN` cannot push cross-repo.

## Local dry-run

```bash
git clone https://github.com/red-hat-data-services/rhoai-additional-images.git /tmp/rhoai-additional-images
git -C /tmp/rhoai-additional-images checkout rhoai-3.6

uv run scripts/sync_rhoai_disconnected_images.py \
  --notebook-branch rhoai-3.6 \
  --params manifests/rhoai/base/params.env \
  --disconnected-yaml /tmp/rhoai-additional-images/rhoai-disconnected-images.yaml \
  --dry-run
```

## Scope limits

- Does **not** update training runtime, Ray, or pipeline runtime lines in the disconnected file.
- Does **not** replace operator `additional-images-patch.yaml` (separate Konflux/operator flow).
- Older trains (`rhoai-2.x`) are out of scope until added to `ci/rhoai_disconnected_sync_map.yaml`.

When a new train branch is onboarded, add it to the map and to the Renovate RHDS branch list in
[`.github/renovate.json5`](../.github/renovate.json5).