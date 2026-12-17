# codesim

**Find Python code you can reuse.**

You just wrote a function to add up the charges on a statement. Then you remember there's already a similar function somewhere in the project. You could reuse it, but you can't remember its name or which file it's in.

Run `codesim` from your terminal. It searches your Python project for functions, methods, and classes with a similar structure, even when the names differ. It shows you where to find each match without running or changing your code.

## What a match looks like

In [this example](tests/fixtures/renaming.py#L4-L31), your new function is `sum_rows`. The closest match is `total_price`, a function originally written to add up item prices:

```text
0  tests/fixtures/renaming.py:4-16  renaming.total_price
       tests/fixtures/renaming.py:19-31  renaming.sum_rows
```

The first number is the **distance**. The closer it is to zero, the more alike the functions are. Here it's `0`: the variables have different names, but both functions follow the same steps.

A quick look at the code confirms that both functions take a list of amounts in cents and return the sum. You can call `total_price(rows)` and drop the new `sum_rows` function.

## Install

You'll need three tools:

- [Python](https://www.python.org/downloads/) 3.12 or later to run `codesim`.
- [Rust](https://rustup.rs/) 1.85 or later to build the comparison engine.
- [pipx](https://pipx.pypa.io/stable/installation/) with support for `--backend pip` to install `codesim` separately from your project's dependencies.

Download or clone this repository. Open a terminal in the folder that contains `pyproject.toml` and run:

```sh
CARGO_BUILD_JOBS=1 pipx install --backend pip --python python3.12 '.[embedding]'
```

The command uses Python 3.12. If you have a newer version, replace `python3.12` with its command name. The `.[embedding]` option includes support for [UniXcoder](#use-unixcoder), a model that helps find additional matches. For a smaller installation with structural search alone, replace `'.[embedding]'` with `.`.

`codesim` has been tested on macOS with Apple Silicon. If your terminal can't find the command, run `pipx ensurepath` and open a new terminal.

## Scan your project

Open a terminal in the Python project you want to check:

```sh
codesim scan . jobs=1
```

The `.` means the current directory. `jobs=1` runs one comparison at a time to keep memory use down. Without that setting, `codesim` can use all available CPU cores.

The closest matches appear first. By default, a scan reports pairs with a distance of `0.3` or less. If the list is too long, try a lower limit.

| Task | Command |
| --- | --- |
| Show only closer matches | `codesim scan . jobs=1 threshold=0.1` |
| Search just the `src` folder | `codesim scan src jobs=1` |
| Compare classes only | `codesim scan . jobs=1 kind=class` |
| Save a report for another tool | `codesim scan . jobs=1 output.format=json > ../report.json` |

### Find matches for a function you just wrote

If your new function spans lines 40–80 of `src/orders.py`, run:

```sh
codesim scan . jobs=1 'changed=[src/orders.py:40-80]'
```

`codesim` still searches the whole project. It shows only pairs where at least one function, method, or class overlaps those lines. Omit `:40-80` to check the entire file.

### Compare two pieces of code directly

If you already know which two functions to check, give `codesim` a file and line number for each. To reproduce the example above, run this from the `codesim` repository:

```sh
codesim compare tests/fixtures/renaming.py:4 tests/fixtures/renaming.py:19
```

The two locations can be in different files, projects, or versions you have on disk. `compare` shows the distance even when it exceeds the scan limit.

## Reading the report

- **Distance:** `0` means the code has the same structure under the current settings. Behavior can still differ. For instance, `return 1` and `return 2` have the same structure.
- **Groups:** If A matches B and B matches C, all three appear together. A and C can still be quite different.
- **Missing results:** A scan can miss a match, especially for short functions. Use `compare` to check a specific pair. The report lists files with syntax errors under `skipped_files` and pairs too large to compare under `not_measured`.

For scripts and automated checks, `codesim` returns **1** when it finds a pair within the distance limit, **0** when it finds none, and **2** for a command, input, or configuration error.

## Use UniXcoder

The built-in search looks for patterns in the way code uses loops, conditions, and function calls. [UniXcoder](https://huggingface.co/microsoft/unixcoder-base) is a model trained on code. It suggests additional pairs for `codesim` to compare. The same distance calculation applies to both searches.

Run `codesim show-config` to check which searches are active:

- `model: microsoft/unixcoder-base` means UniXcoder is active. The first run downloads the model. It runs on your computer, so your source code stays local.
- `embedding: {}` means only the built-in search is active. If you installed UniXcoder support, you can turn it on in your project settings.

## Project settings

To use the same options on every scan, create a file named `.codesim/config.yaml` in the directory where you run `codesim`. This example enables UniXcoder, runs one comparison at a time, and shows pairs with a distance of `0.2` or less:

```yaml
defaults:
  - override embedding: unixcoder

jobs: 1
threshold: 0.2
```

Keep only the settings you want to change. They override the [built-in settings](src/codesim/conf/config.yaml). A value on the command line, such as `threshold=0.1`, takes precedence for that run only.

## Further reading

The [project overview](docs/code-similarity.md) (in Portuguese) explains the design. The [original specification](docs/code-similarity-spec.md) covers the comparison rules, report format, and how to choose a distance limit using examples you've reviewed.

## License

[MIT](LICENSE). The comparison engine uses [APTED](https://docs.rs/apted/0.1.1/apted/) to calculate the cost of turning one code structure into another. See the [APTED license](src/codesim/APTED-LICENSE.txt) for attribution.
