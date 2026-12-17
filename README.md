# codesim

Find similar Python functions, methods, and classes, even after someone renames local variables or reorders methods. `codesim` points to the lines that differ without running or modifying your code.

[Quick start](#quick-start) · [Usage](#usage) · [Reading the results](#reading-the-results) · [Configuration](#configuration) · [Advanced usage](#advanced-usage)

[`Calculator.double`](tests/fixtures/readonly/definitions.py#L19-L29) and [`calculate`](tests/fixtures/readonly/definitions.py#L4-L13) both return `2 * x`. Here's what `codesim` finds when you compare them:

```sh
codesim compare tests/fixtures/readonly/definitions.py:20 tests/fixtures/readonly/definitions.py:4
```

```text
0.0638298  tests/fixtures/readonly/definitions.py:20-29  definitions.Calculator.double
       tests/fixtures/readonly/definitions.py:4-13  definitions.calculate
  - lines 19 in A, 4 in B: deleted — `@staticmethod` only in A
```

**Lower distances mean closer matches.** Here, removing `@staticmethod` from the method (A) gives it the same structure as the function (B).

## Quick start

### Install with pipx

You'll need Python 3.12 or later, [Rust](https://www.rust-lang.org/tools/install) 1.85 or later, and [pipx](https://pipx.pypa.io/stable/installation/) with support for `--backend pip`. Run this from the root of the `codesim` repository:

```sh
CARGO_BUILD_JOBS=1 pipx install --backend pip --python python3.12 '.[embedding]'
```

The `[embedding]` extra installs PyTorch and Transformers for UniXcoder. To install only the structural search tools, replace `'.[embedding]'` with `.`.

`pipx` puts the command in `~/.local/bin` by default. If your shell can't find `codesim`, run `pipx ensurepath` and open a new terminal.

### Scan a Python project

From the root of the project you want to analyze, check its [configuration](#configuration) and run a scan:

```sh
codesim show-config
codesim scan . jobs=1
```

`show-config` tells you which searches will run. With `embedding: {}`, the scan uses structural search alone. With `model: microsoft/unixcoder-base`, it also uses UniXcoder. The first UniXcoder run downloads the model and tokenizer. Inference runs locally.

`jobs=1` keeps one comparison worker active. The default `jobs=0` can use all CPU cores. To reduce memory use during encoding, lower `embedding.batch_size`.

> [!NOTE]
> Exit code **1** means `codesim` found a match at or below the threshold. See [Exit codes](#exit-codes) for CI behavior.

## Usage

### Find similar definitions

```sh
codesim scan .
codesim scan src name_weight=0.25 threshold=0.2
codesim scan src kind=class
```

`scan` lists the closest pairs first. Lower `threshold` for a shorter list. Increase `name_weight` if you want local variable names to count toward the distance.

In a Git checkout, `codesim` reads tracked and untracked `.py` and `.pyi` files under the scan root, respecting Git's standard exclusions. Outside Git, it skips `.git`, `.venv`, `venv`, `node_modules`, `__pycache__`, `build`, and `dist`. If a file has a syntax error, the scan records the first affected line in `skipped_files` and continues.

### Review changes against the rest of the project

```sh
codesim scan . 'changed=[src/orders/pricing.py,src/reports/sums.py:40-80]' output.format=json
```

This keeps pairs where either definition overlaps `pricing.py` or lines 40 through 80 of `sums.py`. The other definition can be anywhere in the project. `changed` filters the report after measurement, so the index and measurement counts still cover the full scan. Paths are relative to the scan root.

### Compare two definitions directly

```sh
codesim compare src/pricing.py:12 src/summary.py:35
codesim compare previous/pricing.py:12 current/pricing.py:18
codesim compare ../project-a/pricing.py:12 ../project-b/totals.py:18
```

Each `FILE:LINE` selects the innermost definition containing that line. Both files must be on disk. You can compare two definitions in the same file, across projects, or across checkouts of different versions.

`compare` preserves argument order, bypasses candidate search and `min_nodes`, and shows the distance even above `threshold`. The `max_nodes` limit still applies. You can compare functions with methods. Classes pair only with classes, and neither definition can contain the other.

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | No reported pair met the threshold, or `show-config` or `calibrate` succeeded. |
| `1` | At least one reported pair had a distance at or below the threshold. |
| `2` | The command, input, or configuration was invalid. |

## Reading the results

| Score | How to read it | What it controls |
| --- | --- | --- |
| `wl_cosine`, `embedding_cosine` | Higher means more similar. | Which pairs the search selects for comparison. |
| `distance` | Lower means closer. Zero means no edits under the current cost rules. | Which measured pairs a scan reports. The default cutoff is `0.3`. |

The Weisfeiler–Lehman (WL) search compares syntax tree features. UniXcoder adds a second search based on code embeddings. `codesim` combines the candidates from both searches and measures each eligible pair once. A scan can miss a pair. If you already know which definitions to check, use `compare`.

**Functions and methods.** `codesim` divides the minimum tree edit cost by the total number of nodes in both normalized syntax trees. By default, consistent local renames and changes to the declared function name cost nothing. External names and attributes still matter. Two definitions can have distance zero and behave differently.

**Classes.** `codesim` finds the lowest-cost pairing of members regardless of method order. It compares the rest of the class body as a separate member.

**Groups.** If A matches B and B matches C, all three appear together even if A and C don't match.

### Save a JSON report

```sh
codesim scan . jobs=1 output.format=json > ../report.json
```

The report goes to standard output. This example saves it outside the scanned project.

<details>
<summary>JSON fields</summary>

| Field | Contents |
| --- | --- |
| `parameters`, `config_sources` | Effective settings and their sources. |
| `pairs` | Source ranges, scores, and line-level differences. `found_by` identifies the searches that selected each pair (`wl`, `embedding`, or both). It is empty for `compare`. |
| `pairs[].members` | Method matches and distances for classes. An unmatched method has `null` on the missing side and for its distance. For functions and methods, this list contains the pair itself. |
| `pairs[].more_differences` | Number of edit groups omitted from this pair's explanation. |
| `groups` | Definitions connected by reported pairs. |
| `not_measured` | Candidates that exceeded `max_nodes`, with their cosine scores. The `changed` filter also applies here. |
| `skipped_files` | Files with syntax errors and the first affected line in each. |
| `stats` | File, definition, candidate, and measurement counts, plus elapsed time in `seconds`. |

</details>

## Configuration

**Local settings override the [package defaults](src/codesim/conf/config.yaml).** `codesim` looks for `.codesim/config.yaml` in the directory where you run the command. Running `codesim scan src` from the repository root uses the root's `.codesim/config.yaml`.

Include only the settings you want to change. For example, to use UniXcoder on every scan of this project and report distances up to `0.2`:

```yaml
defaults:
  - override embedding: unixcoder

threshold: 0.2
exclude: ["migrations/**"]
```

Command-line arguments take precedence for a single invocation. With the file above, `codesim show-config` prints `threshold: 0.2` in place of the package default `0.3`. To try `0.1` without editing the file:

```sh
codesim show-config threshold=0.1
codesim scan . threshold=0.1 jobs=1
```

<details>
<summary>Settings and package defaults</summary>

| Setting | Package default | Effect |
| --- | --- | --- |
| `threshold` | `0.3` | Maximum distance to report in a scan. |
| `name_weight` | `0.0` | Compare local names by placeholder at `0`, by spelling at `1`, or weight both in between. |
| `kind` | `all` | Restrict the index to `function`, `method`, or `class`. |
| `min_nodes` | `30` | Minimum normalized tree size for indexing. |
| `max_nodes` | `3000` | Maximum number of nodes in either definition for exact comparison. |
| `embedding` | `none` | Set to `unixcoder` to add a second candidate search. |
| `exclude` | `[]` | Skip files matching these glob patterns relative to the scan root. |
| `changed` | `[]` | Report only pairs touching the listed files or line ranges. |
| `jobs` | `0` | Use available CPU cores, or set a positive worker count. |
| `output.format` | `text` | Choose `text` or `json`. |
| `output.max_differences` | `10` | Limit the number of edit groups shown **per pair**. |

</details>

## Advanced usage

<details>
<summary>Search settings, UniXcoder, and the cache</summary>

Each search keeps up to `candidates.top_k=10` neighbors per definition with cosine similarity of at least `candidates.min_cosine=0.5`. WL uses `wl.iterations=3` rounds and `wl.dimensions_log2=20` for a sparse vector with 2²⁰ columns.

UniXcoder sees local placeholders and external names, with comments and docstrings removed. The [model card](https://huggingface.co/microsoft/unixcoder-base) lists the Apache-2.0 license.

| [Encoder setting](src/codesim/conf/embedding/unixcoder.yaml) | Default | Effect |
| --- | --- | --- |
| `embedding.model` | `microsoft/unixcoder-base` | Select the model and tokenizer. |
| `embedding.device` | `auto` | Use Apple `mps` when available, otherwise `cpu`. You can select either device explicitly. |
| `embedding.batch_size` | `16` | Set how many definitions the encoder processes at once. |
| `embedding.max_tokens` | `512` | Limit input length, including four special tokens. |

When the encoder shortens an input, `truncated` is true for that definition and its pair. The exact comparison still uses the full syntax trees.

`cache_dir` defaults to `codesim` under your user cache directory. Keep it outside the working directory and the scanned project. For example, running `compare` from your home directory fails if it contains the cache. The cache reuses WL features and embeddings for unchanged inputs. Each scan recalculates WL weights for the current set of definitions.

</details>

<details>
<summary>Tree edit distance engines and numerical precision</summary>

`ted.engine=rust` uses the MIT-licensed [`apted` 0.1.1](https://docs.rs/apted/0.1.1/apted/) crate for exact distance and edit recovery. Python assigns integer IDs to labels and encodes each tree in postorder. Rust releases the Python interpreter lock during comparison and returns node indices for the explanation.

The crate stores costs in `f32`. To preserve decimal weights, `codesim` scales costs to integers and divides the result by the scale. For example, with `name_weight=0.33`, an insertion costs 100 and a spelling change costs 33. The reduced denominator times the combined node count must fit within 2²⁴.

If the precision limit is exceeded, the extension is unavailable, or the computation fails, `codesim` stops with an error. Set `ted.engine=python` to use the reference implementation, `apted` 1.0.3. Its fractional costs and edit mappings were verified on Python 3.12. The engines can differ in the last decimal places or choose different edits when several mappings have the same minimum cost.

</details>

<details>
<summary>Profile a scan or comparison</summary>

Add `profile=true jobs=1` to `scan` or `compare` to print progress and timings to standard error. Profiling is off by default. It keeps the same workload, so use a smaller directory if you want a shorter run.

| Field | What it measures |
| --- | --- |
| `wall` | Elapsed time in the coordinating process. |
| `index` | Reading files, parsing, extracting definitions, classifying names, and normalizing trees. `analysis` breaks out parsing and normalization. |
| `worker` | Time summed across comparisons. With multiple workers it can exceed wall time. |
| `indexing` | Input preparation in the worker. Rust input encoding happens in the coordinating process. |
| `apted` | Distance computation, including native tree construction and result conversion for Rust. |
| `mapping` | Recovering the edits that explain the distance. |
| `assignment` | Finding the minimum-cost pairing of class members. |

The breakdown groups pairs by kind and the larger tree's node count. Two fields overlap other timings: `of_which_repeated` counts time in `apted` spent recomputing matched member distances, and `matrix_inclusive` includes distances used to build the class matrix.

The profile identifies the slowest pair. On macOS and Linux, peak RSS is the highest memory usage recorded for any single measuring process. It excludes aggregate memory and swap usage.

</details>

<details>
<summary>Calibrate thresholds with labeled examples</summary>

Scans require no labels. If your team has a consistent rule for deciding when to merge two definitions, you can use reviewed examples to choose a threshold. Start with a [JSON report](#save-a-json-report) from `codesim scan .`.

Copy `file` and `start` from each endpoint into `../labels.jsonl`. Set `same` to `true` if the pair should become one definition or `false` if the two should remain separate. Write one JSON object per line:

```json
{"a":{"file":"src/pricing.py","start":12},"b":{"file":"src/summary.py","start":35},"same":true}
```

From the original scan root, with the same source revision, run:

```sh
codesim calibrate ../report.json ../labels.jsonl
```

The command prints precision and recall for five spelling weights from 0 to 1 and ten thresholds from 0.05 to 0.50. Among combinations with defined metrics and precision of at least 0.8, it prints the settings with the highest recall as two YAML lines. It writes no files. The metrics describe only the labeled sample and cannot estimate how many useful pairs the search missed.

</details>
