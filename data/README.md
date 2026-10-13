# Datasets and derived data

Nothing in this directory is committed. Datasets are large, licensed per
source, and reproducible from a pinned download.

| Directory | Contents | Phase |
| --- | --- | --- |
| `raw/` | Untouched copies of the public log datasets, as downloaded. | 3 |
| `processed/` | Parsed, normalized, feature-engineered tensors and frames. | 4 |
| `external/` | Third-party artifacts pulled in by the lab environment. | 9 |

`.gitkeep` files keep the directory structure in version control. Everything
else here is ignored, so a clone gives you the empty layout and nothing else.

Populate `raw/` with `make download-data`, then run `make prepare` to build
`processed/`. Both targets are stubs until Phase 3, because no dataset has been
selected or pinned yet.
