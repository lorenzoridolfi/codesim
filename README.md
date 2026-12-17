# codesim

Find structurally similar Python functions, methods and classes in a single checkout. Each measured pair includes a distance and a short list of differences with source lines. Similar structures can serve different purposes. Use the evidence to decide which pairs deserve a closer look.

## Install with pipx

Building from source requires Python 3.12 or later, Rust 1.85 or later and a version of `pipx` that supports `--backend pip`. From the root of this checkout, run:

```sh
CARGO_BUILD_JOBS=1 pipx install --backend pip --python python3.12 .
codesim show-config
```

`pipx` installs codesim in an isolated environment and exposes the command at `~/.local/bin/codesim` by default. If your shell cannot find it, run `pipx ensurepath` and open a new terminal. The maturin build backend compiles `codesim._ted` with Cargo and PyO3. `CARGO_BUILD_JOBS=1` limits compilation to one job at a time.

After changing the Python or Rust source, rebuild from the original checkout with `CARGO_BUILD_JOBS=1 pipx reinstall --backend pip --python python3.12 codesim`.

## Usage

Run `codesim` from the project you want to analyze. Keep the cache outside both the working directory and the scanned project. For example, running `compare` from your home directory fails if it contains the default cache.

To keep the machine responsive during a scan, start with `codesim scan . jobs=1`. The default `jobs=0` uses all available CPU cores for exact comparisons. Each worker needs memory for its own tree distance calculation. `jobs` does not limit the encoder's batch size.

```sh
codesim scan .
codesim scan src name_weight=0.25 threshold=0.2
codesim compare src/pricing.py:12 src/summary.py:35
codesim compare previous/pricing.py:12 current/pricing.py:18
codesim compare ../project-a/pricing.py:12 ../project-b/totals.py:18
codesim show-config threshold=0.1
```

`scan PATH` reads tracked and untracked `.py` and `.pyi` files under `PATH`, respecting Git's standard exclusions. Outside Git it skips `.git`, `.venv`, `venv`, `node_modules`, `__pycache__`, `build` and `dist`. Files with syntax errors appear in `skipped_files` with the first affected line. The scan continues.

`compare FILE:LINE FILE:LINE` measures the innermost definition containing each line. Both sources must be available on disk. Direct comparison bypasses search filters, preserves the argument order and prints measured distances above the threshold too. Functions and methods can pair with each other. Classes pair only with classes. A definition cannot pair with its ancestor.

Exit status `1` means at least one reported distance is at or below the threshold. `0` covers all other successful runs, including `show-config` and `calibrate`. Usage, input and configuration errors return `2`.

## Configuration

Hydra applies package defaults, then `.codesim/config.yaml` in the working directory if present, then overrides after the positional arguments. `show-config` prints the effective settings and their sources. Example local file:

```yaml
threshold: 0.2
exclude: ["migrations/**"]
```

| Parameter | Default and effect |
| --- | --- |
| `name_weight` | `0.0` compares local placeholders. `1.0` compares original spelling. Intermediate values weight both. |
| `threshold` | `0.3`, the maximum normalized distance published by a scan. |
| `kind` | `all`, or restrict indexing to `function`, `method` or `class`. |
| `min_nodes`, `max_nodes` | `30` to enter the index, `3000` to measure. Larger candidates appear in `not_measured` with cosine scores. |
| `ted.engine` | `rust` uses the native APTED extension. Select `python` explicitly to run the reference implementation. |
| `wl.iterations`, `wl.dimensions_log2` | `3` Weisfeiler–Lehman rounds and `20` for a vector with 2²⁰ columns. |
| `candidates.top_k`, `candidates.min_cosine` | Up to `10` neighbors per unit per search with cosine similarity of at least `0.5`. |
| `exclude` | `[]`, extra glob patterns relative to the scan root. |
| `jobs` | `0` uses all CPU cores. A positive integer sets the number of worker processes for measurement. |
| `profile` | `false`. Set to `true` to print timings and measurement progress to standard error. |
| `output.max_differences` | `10` groups of edits per pair. |

The Weisfeiler–Lehman (WL) search can miss pairs. For selected pairs, distance is the minimum tree edit cost divided by the combined node count. A function or method's declared name is metadata. External names and attributes remain significant. Static analysis treats dynamically created names as external.

## Tree edit distance

The default engine uses the MIT-licensed Rust crate [`apted` 0.1.1](https://docs.rs/apted/0.1.1/apted/). Each scan assigns integer IDs to labels and encodes each measured tree in postorder. Rust releases the Python interpreter lock during comparison and returns node indices for the explanation. The Python reference uses `apted` 1.0.3, verified on Python 3.12 with fractional relabeling, insertion and deletion mappings. Both engines can choose different edits when several mappings have the same minimum cost.

The Rust crate stores costs in `f32`. To preserve decimal weights, codesim scales costs to integers and divides the result by the scale. For example, `name_weight=0.33` makes an insertion cost 100 and a spelling change cost 33. The reduced denominator times the combined node count must fit within 2²⁴. The final digits can differ from Python's floating-point sums. If the requested precision exceeds this limit, codesim reports an error. To run the same comparison with Python, add `ted.engine=python`. An unavailable extension or a computation error also stops the Rust run.

## Finding bottlenecks

Use `profile=true jobs=1` with `scan` or `compare` to see where time goes. Profiling leaves the selected pairs, distances and explanations unchanged. It does not limit memory or select a smaller sample.

`wall` measures elapsed time in the coordinator. The `index` stage includes file reads, parsing, extraction, classification and normalization. The `analysis` line separates the parser and language adapter from normalization. WL vector creation includes cache access and corpus weighting. Candidate search includes both searches when the encoder is enabled.

During measurement, progress shows completed pairs. The final breakdown groups pairs by kind and the larger tree's node count. `worker` sums elapsed time across comparisons and can exceed wall time with multiple workers. `indexing` measures input preparation in the worker, `apted` measures distance computation, `mapping` measures edit recovery and `assignment` measures the class assignment solver. With Rust, scan encoding runs in the coordinator. The worker's `apted` time includes native tree construction and converting the result back to Python.

Two fields overlap other timings: `of_which_repeated` is the part of `apted` spent recomputing matched member distances for explanations, and `matrix_inclusive` includes the distance calls used to build the class matrix. The slowest pair includes both source locations and sizes. On macOS and Linux, peak RSS is the largest observed high-water mark for a single measuring process. It does not measure total memory across workers or swap usage.

## Reports

```sh
codesim scan . 'changed=[src/orders/pricing.py,src/reports/sums.py:40-80]' output.format=json
codesim scan src kind=class
```

`changed` defaults to `[]`. Supply paths relative to the scan root or inclusive line ranges to keep pairs with at least one overlapping definition, including unmeasured pairs. The full codebase stays in the index. `output.format=text` lists pairs by distance and then groups connected by reported pairs. `json` also includes parameters, configuration sources, counts and elapsed time in `stats.seconds`. To keep a report, redirect standard output to a file outside the scanned project.

Class comparison finds a minimum-cost assignment of methods regardless of their order. The remaining class tree forms a separate member. `members` lists matched methods and distances. For an unmatched method, the missing side and distance are `null`. For function and method comparisons, the list contains the pair itself. `more_differences` counts omitted groups of edits.

`cache_dir` defaults to `codesim` under the user cache directory. Keep it outside the working directory and the scanned project. The cache reuses WL features by content and parameters. Corpus weights are recalculated for each scan.

## Optional learned search

To include the optional encoder, use `CARGO_BUILD_JOBS=1 pipx install --backend pip --python python3.12 '.[embedding]'` from the checkout root in place of the base install command. `embedding=none` is the default. Use `codesim scan . embedding=unixcoder` to add a second search, or select it locally:

```yaml
defaults:
  - override embedding: unixcoder
```

The first run downloads the tokenizer and model for local inference. The default `embedding.model` is [`microsoft/unixcoder-base`](https://huggingface.co/microsoft/unixcoder-base), licensed under Apache-2.0 according to its model card. The encoder sees local placeholders and external names, with comments and docstrings removed. `embedding.batch_size` defaults to `16`. `embedding.device=auto` selects Apple `mps` when available and `cpu` otherwise. Both devices can also be selected explicitly.

`embedding.max_tokens` defaults to `512`, including four special tokens. A shortened input sets `truncated` on its unit and pair. The cache stores the vector and flag by prepared content, token limit and model. `found_by` identifies which searches selected the pair (`wl`, `embedding` or both). Each candidate still goes through the same size and exact distance rules.

## Optional calibration

Finding similar structures requires no labels. Use calibration only if the reviewers have a consistent criterion for deciding whether two definitions should become one. From the original scan root, with the same source revision, run:

```sh
codesim scan . output.format=json > ../report.json
codesim calibrate ../report.json ../labels.jsonl
```

For each reviewed pair, copy `file` and `start` from the JSON endpoints. Add `same: true` for a pair that should become one unit or `false` for a pair that should remain separate. Use one JSON object per line, for example:

```json
{"a":{"file":"src/pricing.py","start":12},"b":{"file":"src/summary.py","start":35},"same":true}
```

The command recomputes the labeled distances at five spelling weights from 0 to 1 and prints precision and recall for ten thresholds from 0.05 to 0.50. It prints two YAML lines for the highest recall with precision of at least 0.8, if available. Undefined metrics are ineligible. The command writes no files. These metrics describe only the labeled sample. They cannot estimate how many useful pairs the search missed.
