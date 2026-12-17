# codesim — specification

Find functions, methods and classes in a Python codebase that are similar in structure, even when they are not identical and their local names differ. Report each similar pair with a distance and a short, readable list of the differences. Parameters are configured with Hydra, with overrides from the local directory and the command line.

This document is the implementation brief for an AI agent. It fixes the behavior, interfaces and algorithms; ordinary coding choices (private helpers, internal names) are left to the implementer.

## 1. Scope

**Version 1 covers Python only.** The design keeps language-specific code behind one interface (section 13) so TypeScript can be added later without touching the rest.

In scope:

- a standalone command-line tool, `codesim`, packaged with `uv`, configured with Hydra;
- read-only analysis: the tool never modifies the scanned project;
- the pipeline: discovery → parsing → unit extraction → normalization → candidate search → exact distance → explanation → report;
- an optional learned-embedding stage, installed as an extra;
- a calibration command.

Out of scope for version 1:

- TypeScript and other languages;
- integration with OpenCode commands, `oc_guard` or `opencode.json`;
- deciding whether a pair should be merged. The tool reports evidence; humans or a reviewing agent decide.

## 2. Terms

| Term | Meaning |
|---|---|
| Unit | A function, a method or a class extracted from a source file. |
| Normalized tree | The unit's syntax tree after the normalization in section 6. Every node keeps its source line range. |
| Local identifier | A name bound inside the unit: parameters, assignment targets, loop targets, `with ... as`, `except ... as` and comprehension variables. Names declared `global` or `nonlocal` are not local, because they refer outside the unit. |
| External identifier | Any other name: called functions, attribute names, imported modules, builtins, class names, names bound outside the unit. |
| λ (`name_weight`) | Weight, between 0 and 1, of the original spelling of local identifiers in the distance. The configuration key is `name_weight`, because `lambda` is a Python keyword. |
| Candidate pair | A pair of units selected by the fast search for exact measurement. |
| Distance | Normalized tree edit distance between two units, between 0 (identical) and 1 (nothing in common). |

## 3. Command-line interface and configuration

```
codesim scan PATH [OVERRIDE ...]
codesim compare FILE:LINE FILE:LINE [OVERRIDE ...]
codesim calibrate REPORT.json LABELS.jsonl [OVERRIDE ...]
codesim show-config [OVERRIDE ...]
```

Every parameter is configured with [Hydra](https://hydra.cc/). The positional arguments above are the only non-Hydra arguments; everything after them is a Hydra override in Hydra's own grammar (`key=value`, `group=option`, `+key=value`).

```
codesim scan src name_weight=0.25 threshold=0.2 embedding=unixcoder
codesim scan . changed=[src/orders/pricing.py,src/reports/sums.py:40-80] output.format=json
```

### Where the values come from

From lowest to highest precedence:

1. **Package defaults:** `src/codesim/conf/config.yaml` and its config groups, shipped with the tool.
2. **Local directory:** `.codesim/config.yaml` in the current working directory, when it exists. It contains only the keys it changes and may select config group options the same way the package defaults do.
3. **Command-line overrides.**

A missing `.codesim/` is normal and silent. A `.codesim/config.yaml` that exists but does not parse, uses an unknown key or has a value of the wrong type is an error (exit code 2) naming the file and the key.

Example of a local file:

```yaml
# .codesim/config.yaml
defaults:
  - override embedding: unixcoder

name_weight: 0.25
threshold: 0.2
exclude:
  - "migrations/**"
```

### How to load it

- Use Hydra's **compose API** (`initialize_config_dir` and `compose`) in the `codesim` entry point. Do **not** use `@hydra.main`: it creates an `outputs/` directory and log files in the working directory and may change the working directory, and the tool must never write into the scanned project.
- Add `<current working directory>/.codesim` to Hydra's config search path at startup, and make the package's primary config end its defaults list with an optional entry that picks up the local `config.yaml` when present, merged at the root of the configuration. Confirm the exact defaults-list syntax against the pinned Hydra version; the tests in section 15 fix the expected precedence.
- Validate the composed configuration against **structured configs**: dataclasses registered in Hydra's `ConfigStore`, so a misspelled key or a wrong type fails at startup.
- Record the full composed configuration in the JSON report (`parameters`) and print it with `codesim show-config`, which accepts the same overrides.

### Parameters

| Key | Default | Meaning |
|---|---|---|
| `name_weight` | `0.0` | λ: weight of local-name spelling (section 7). Between 0 and 1. |
| `threshold` | `0.3` | Report pairs whose distance is at most this value. |
| `kind` | `all` | `function`, `method`, `class` or `all`. Functions and methods are compared with each other; classes only with classes. |
| `min_nodes` | `30` | Ignore units smaller than this many normalized nodes. |
| `max_nodes` | `3000` | Units above this size are listed as `not measured` instead of running the exact distance. |
| `wl.iterations` | `3` | Weisfeiler–Lehman iterations (section 8). |
| `wl.dimensions_log2` | `20` | Hashed vector size, as a power of 2. |
| `candidates.top_k` | `10` | Candidates kept per unit from each search. |
| `candidates.min_cosine` | `0.5` | Minimum cosine similarity for a candidate. |
| `embedding` | `none` | Config group: `none` or `unixcoder` (section 9). |
| `embedding.model` | `microsoft/unixcoder-base` | In the `unixcoder` option. |
| `embedding.batch_size` | `16` | In the `unixcoder` option. |
| `embedding.device` | `auto` | `auto` (Apple `mps` when available, otherwise CPU), `mps` or `cpu`. |
| `embedding.max_tokens` | `512` | Truncation limit. |
| `changed` | `[]` | Files or `file:start-end` ranges. When not empty, report only pairs where at least one unit overlaps them. All units are still indexed, so new code is compared with existing code. |
| `exclude` | `[]` | Extra glob patterns to ignore. |
| `jobs` | `0` | Worker processes for the exact distance; `0` means the number of CPU cores. |
| `cache_dir` | the user cache directory plus `codesim` | Cache for vectors and embeddings. Never inside the scanned project. |
| `output.format` | `text` | `text` or `json`. |
| `output.max_differences` | `10` | Difference groups shown per pair. |

### `codesim scan PATH`

Scan every Python file under `PATH` and report similar pairs.

### `codesim compare A B`

Measure one pair and print the distance and the differences. `A` and `B` are `file:line`, where the line is inside the unit. Uses the same configuration as `scan`. This command exists for debugging and for explaining a single pair.

### `codesim calibrate REPORT LABELS`

Section 12.

### `codesim show-config`

Print the composed configuration as YAML and state, for each layer, whether it was found: package defaults, `.codesim/config.yaml` (with its path), command-line overrides.

### Exit codes

| Code | Meaning |
|---|---|
| `0` | No pair at or below the threshold. |
| `1` | At least one pair reported. |
| `2` | Usage error, unreadable path or invalid configuration. |

## 4. Discovery

- If `PATH` is inside a Git repository, list files with `git ls-files --cached --others --exclude-standard` (read-only), so `.gitignore` is respected.
- Otherwise walk the directory and skip `.git`, `.venv`, `venv`, `node_modules`, `__pycache__`, `build`, `dist`.
- Apply `exclude` after that.
- Keep `.py` and `.pyi` files.

## 5. Parsing and unit extraction

- Parse with `tree-sitter` and the `tree-sitter-python` grammar, using the current Python binding API. Pin the versions in `uv.lock`.
- A file whose tree contains `ERROR` or `MISSING` nodes is skipped and listed in the report under `skipped_files` with the first error line. Parsing failures never stop the scan.
- Extract:
  - **functions:** `function_definition` not directly inside a class body;
  - **methods:** `function_definition` directly inside a class body;
  - **classes:** `class_definition`.
- Unwrap `decorated_definition`: the unit is the inner definition; decorators are kept as children in the normalized tree, so two functions differing only by a decorator are close but not identical.
- Nested functions and classes are units of their own **and** stay inside their parent's tree. Pairs where one unit contains the other are never reported.
- Each unit records: file, start line, end line, kind, qualified name (`module.Class.method`, `module.outer.<locals>.inner`), normalized node count.

## 6. Normalization

Applied to every unit before any comparison. The normalized tree keeps, on every node, its node type, its normalized value (when any) and its source line range.

1. **Drop** comment nodes and the docstring (the first statement of a function, class or module body when it is a bare string expression).
2. **Classify identifiers** as local or external (section 2) by a scope pass over the unit: first collect every name bound in the unit, then classify each identifier occurrence. The identifier in an `attribute` node's `attribute` field is always external.
3. **Rename locals consistently.** In pre-order traversal, the first distinct local name becomes `$v0`, the next `$v1`, and so on. Every occurrence of the same name gets the same placeholder. Keep the original spelling on the node as well; section 7 uses both.
4. **Abstract literals.** Strings and bytes → `$str`; integers and floats → `$num`; `True`/`False` → `$bool`; `None` → `$none`. For f-strings, the node becomes `$fstr` and its interpolated expressions stay as children.
5. **Keep everything else**: node types, operators, keywords and external identifiers with their names.

Example: these two functions produce identical normalized trees, and their distance is 0 when λ = 0.

```python
def total_price(items):
    total = 0
    for item in items:
        total += item.price
    return total

def sum_rows(rows):
    acc = 0
    for row in rows:
        acc += row.price
    return acc
```

Changing `row.price` to `row.cost` changes an external identifier and makes the distance greater than 0.

## 7. Cost model

Tree edit distance with these costs:

- inserting or deleting a node costs 1;
- relabeling a node:

| Pair of nodes | Cost |
|---|---|
| Different node types | 1 |
| Both local identifiers | λ · [original spellings differ] + (1 − λ) · [placeholders differ] |
| Both external identifiers, or both literals | 0 if the normalized values are equal, otherwise 1 |
| Same node type without value (`if_statement`, `return_statement`...) | 0 |

With λ = 0, local spelling is ignored and only consistent renaming matters. With λ = 1, local names are compared as written.

**Normalized distance:** `TED(A, B) / (|A| + |B|)`, where `|T|` is the number of normalized nodes. Because deleting all of `A` and inserting all of `B` costs `|A| + |B|`, the result is in [0, 1].

## 8. Fast candidate search (Weisfeiler–Lehman vectors)

Every unit gets a sparse vector that summarizes its normalized tree.

1. **Initial labels.** Each node starts with a label built from its node type and its normalized value: the placeholder-free `local` marker for local identifiers, the name for external identifiers, the abstract token for literals.
2. **Iterations.** Run `wl.iterations` iterations (3 by default). In each one, a node's new label is the hash of its current label followed by the sorted list of its children's current labels.
3. **Features.** The vector counts every label seen in every iteration, including the initial one.
4. **λ in the vector.** When `name_weight` > 0, also add one feature per local identifier occurrence built from its original spelling, with weight λ.
5. **Hashing.** Map labels to `2^wl.dimensions_log2` dimensions with a stable hash (for example `blake2b` truncated to 8 bytes). Python's built-in `hash()` must not be used, because it changes between runs.
6. **Weighting.** Apply sublinear term frequency (`1 + log(count)`) and inverse document frequency over all units of the scan, then L2-normalize.

**Search.** Compute cosine similarity with sparse matrix products in blocks, so memory stays bounded. For each unit, keep the `candidates.top_k` neighbors with cosine ≥ `candidates.min_cosine`. Before keeping a pair, apply the size filter: skip it when `| |A| − |B| | / (|A| + |B|) > threshold`, because that is a lower bound of the normalized distance.

**Classes.** A class vector is built from the whole class tree. Since it counts labels, it does not depend on method order, which is what candidate search for classes needs.

Vectors are cached by the hash of the unit's normalized tree and the parameters that affect them (`name_weight`, `wl.iterations`, `wl.dimensions_log2`), so later runs recompute only what changed.

## 9. Optional learned embeddings

Installed with the extra `codesim[embedding]`, which adds `torch` and `transformers`. Enabled by selecting `embedding=unixcoder`. Selecting it without the extra installed is an error that names the extra.

- Model: `embedding.model`, by default `microsoft/unixcoder-base`, in its encoder-only mode as described in the model card. Check the model license before first release and record it in the README.
- Input: the unit's source text with **local** names replaced by their placeholders and comments and docstrings removed. External names stay; they carry most of the meaning.
- Truncate to `embedding.max_tokens` (the model's limit is 512) and mark the unit `truncated: true` in the report.
- Pool with the mean of the last hidden state; L2-normalize.
- Device and batch size: `embedding.device` and `embedding.batch_size`.
- Cache by unit content hash and model name.
- Candidates from this search are merged with the Weisfeiler–Lehman candidates. Each pair records which searches found it (`wl`, `embedding`).

## 10. Exact distance and explanation

- Compute the tree edit distance with the `apted` package and a custom configuration implementing the cost model in section 7.
- Run candidate pairs in parallel with `jobs` worker processes.
- Units larger than `max_nodes` are not measured; their candidate pairs appear under `not_measured` with the cosine similarity only.
- Report a pair when its normalized distance is at most `threshold`.

**Explanation.** Obtain the edit mapping from `apted`. Turn it into a short list of differences:

- group consecutive operations by source line;
- for each group, give the line range in `A`, the line range in `B`, the kind of change (`inserted`, `deleted`, `changed`) and a one-line summary such as `` `status` validation only in A `` or `` calls `repository.save` in A, `cache.delete` in B ``;
- keep at most `output.max_differences` groups per pair; mention how many more exist.

**Classes.** Compare two classes by their members instead of one ordered tree:

1. Members are the methods plus one pseudo-member holding the class-level statements (attributes, assignments).
2. Compute the raw tree edit distance between every member of `A` and every member of `B`.
3. Pad the cost matrix so a member can stay unmatched at the cost of its size, and find the optimal assignment with `scipy.optimize.linear_sum_assignment`.
4. Class distance: the sum of matched costs plus the sizes of unmatched members, divided by `|A| + |B|`.
5. The explanation lists the matched methods with their distances and the unmatched ones.

**Groups.** Build a graph whose edges are the reported pairs. Each connected component is a group of similar units; the report lists groups in addition to pairs.

## 11. Report

### Text

Pairs sorted by distance, then groups:

```
0.08  src/orders/pricing.py:12-30  total_price
      src/reports/sums.py:44-61    sum_rows
      - lines 25-26 in A, 57-58 in B: changed — `price` in A, `cost` in B
      found by: wl

Group 1 (3 units): pricing.total_price, sums.sum_rows, export.row_total
```

### JSON

```json
{
  "tool": "codesim",
  "version": "1.0.0",
  "parameters": {"name_weight": 0.0, "threshold": 0.3, "...": "the full composed configuration"},
  "config_sources": {"package": true, "local": ".codesim/config.yaml or null", "overrides": ["threshold=0.2"]},
  "stats": {"files": 0, "units": 0, "candidate_pairs": 0, "measured_pairs": 0,
            "seconds": 0.0},
  "skipped_files": [{"file": "", "line": 0}],
  "pairs": [
    {
      "a": {"file": "", "start": 0, "end": 0, "kind": "function", "name": "", "nodes": 0},
      "b": {"file": "", "start": 0, "end": 0, "kind": "function", "name": "", "nodes": 0},
      "distance": 0.0,
      "wl_cosine": 0.0,
      "embedding_cosine": null,
      "found_by": ["wl"],
      "truncated": false,
      "differences": [
        {"a_lines": [0, 0], "b_lines": [0, 0], "change": "changed", "summary": ""}
      ],
      "more_differences": 0
    }
  ],
  "not_measured": [],
  "groups": [["path:start:name"]]
}
```

Paths are relative to `PATH`. Output is deterministic: the same input and parameters produce the same report, apart from `seconds`.

## 12. Calibration

`codesim calibrate REPORT.json LABELS.jsonl` helps choose λ and the threshold from real judgments.

- `LABELS.jsonl` has one line per labeled pair, identified as in the report (`a` and `b` with file and start line), plus `"same": true` when the pair should become one unit and `false` otherwise.
- The command recomputes the distance of every labeled pair for λ in {0, 0.25, 0.5, 0.75, 1} and prints, for thresholds from 0.05 to 0.5 in steps of 0.05, the precision and recall against the labels.
- It prints a recommendation (the highest recall with precision ≥ 0.8, when one exists) as the two lines to put in `.codesim/config.yaml` (`name_weight` and `threshold`), and writes nothing.

## 13. Project layout

```
codesim/
  pyproject.toml          # uv project; extras: embedding
  uv.lock
  README.md               # usage, parameters, license notes
  src/codesim/
    cli.py                # subcommands, positional arguments, exit codes
    config.py             # structured configs, Hydra compose, local directory, show-config
    conf/
      config.yaml         # package defaults; defaults list ends with the optional local config
      embedding/
        none.yaml
        unixcoder.yaml
    discover.py           # section 4
    languages/
      base.py             # interface: parse, extract units, classify identifiers, literal kinds
      python.py           # the Python implementation
    units.py              # unit model
    normalize.py          # section 6
    costs.py              # section 7
    wl.py                 # section 8
    candidates.py         # search, size filter, merge of searches
    embed.py              # section 9, imported only when enabled
    ted.py                # apted wrapper, edit mapping, explanation
    classes.py            # member matching
    groups.py             # connected components
    report.py             # text and JSON
    calibrate.py          # section 12
    cache.py
  tests/
    fixtures/             # small real Python files, one scenario each
    ...
```

The `languages/base.py` interface is the only place that knows grammar node types. Adding TypeScript later means adding `languages/typescript.py`.

## 14. Engineering rules

- Python 3.12 or newer. Runtime dependencies: `hydra-core`, `omegaconf`, `tree-sitter`, `tree-sitter-python`, `apted`, `numpy`, `scipy`. Code reads the configuration through the typed structured configs, never through ad-hoc dictionary lookups. Extra `embedding`: `torch`, `transformers`.
- Full type hints; `mypy --strict` and Ruff with no suppressions.
- Google-style docstrings on public modules, classes and functions.
- Fail fast with precise errors for invalid input or configuration. No silent fallbacks: a step that cannot run is reported, never replaced by a guess.
- Tests use real files and real objects. No mocks, patches or monkeypatching.

## 15. Tests

Each scenario has its own small fixture files.

| Scenario | Expected |
|---|---|
| Same function, local names renamed consistently | distance 0 with λ = 0; greater than 0 with λ = 1 |
| Same function, renaming inconsistent (one name split into two) | distance greater than 0 with λ = 0 |
| One extra statement | small distance; the explanation names the extra line |
| Same shape, different external call (`repository.save` vs `cache.delete`) | distance greater than 0; the explanation names both calls |
| Same function, different docstring and comments | distance 0 |
| Literals changed (`"a"` → `"b"`, `1` → `2`) | distance 0 |
| Class with methods in a different order | class distance 0 |
| Class with one extra method | small class distance; the extra method listed as unmatched |
| Nested function and its parent | never reported as a pair |
| File with a syntax error | listed in `skipped_files`; the scan continues |
| Unit above `max_nodes` | listed in `not_measured` |
| `changed` | only pairs touching the given lines appear |
| No `.codesim/` in the working directory | package defaults apply; `show-config` reports the local layer as absent |
| `.codesim/config.yaml` sets `threshold: 0.2` | composed `threshold` is 0.2 |
| Same local file plus override `threshold=0.1` | composed `threshold` is 0.1 |
| Local file selects `override embedding: unixcoder` | the `unixcoder` options are composed |
| Local file with an unknown key or a wrong type | exit code 2 naming the file and the key |
| Any run | no file or directory is created in the working directory or the scanned project (no `outputs/`, no logs) |

Properties checked on generated pairs from the fixtures:

- `distance(A, A) == 0`;
- `distance(A, B) == distance(B, A)`;
- `0 <= distance <= 1`;
- two runs give identical JSON apart from `seconds`;
- the Weisfeiler–Lehman vector of a unit is identical across processes.

## 16. Acceptance

1. All tests pass; `mypy --strict` and Ruff are clean.
2. `codesim scan` runs, read-only, on two real Python projects of about 35,000 and 45,000 lines and finishes in under 5 minutes with `embedding=none` on an Apple Silicon laptop. The report records the time.
3. On those projects, the first 30 reported pairs are given to a person for labeling, and `codesim calibrate` runs on the labels.
4. With `embedding=unixcoder`, the first run on the same projects completes on the same laptop and a second run, with no source changes, reuses the cache for every unit.

## 17. Suggested order of work

1. Hydra configuration with the local-directory layer and `show-config`; then parsing, unit extraction, normalization and `codesim compare` with the exact distance. This proves the cost model on single pairs.
2. Weisfeiler–Lehman vectors, candidate search and `codesim scan` with the text report.
3. Class comparison by member matching.
4. JSON report, groups, `changed`, cache.
5. Optional embeddings.
6. Calibration.

## 18. Known risks

- **Speed of `apted`.** It is pure Python. If measured times exceed the acceptance budget, the first remedies are a lower `max_nodes`, a stricter size filter and more workers; a compiled implementation is a later decision.
- **Scope analysis is approximate.** Names created dynamically (`exec`, `globals()`) are treated as external. This only makes some local names count as external, which raises distances slightly; it never hides a difference.
- **Learned embeddings lean on names.** That is why they are a second search, not the main one, and why their input keeps external names.
