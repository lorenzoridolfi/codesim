# codesim

**Find reusable code in Python, JavaScript, TypeScript, JSX, and TSX.**

Think of `codesim` as embeddings for code structure. A text embedding turns each sentence into a vector and finds sentences with the same meaning even when the words differ. `codesim` does the same for functions, methods, and classes: it finds code with the same structure even when the names differ. You can use it the way you use embeddings, to search, find duplicates, group related code, and check new code against an existing codebase. Unlike an embedding score, each match also shows exactly which lines differ.

`codesim` searches for similar functions, methods, and classes. It can find a Python function you wrote under a different name, locate an existing JavaScript implementation of a TypeScript function, or match a React component in TSX to its JSX counterpart.

Run `codesim scan . jobs=1` from your project directory. **Both `scan` and `compare` use UniXcoder embeddings by default.** You can omit the `embedding` option.

Each match points to both definitions and shows which lines differ. `codesim` reads your code without running or changing it.

## What a Python match looks like

Suppose you just wrote [`sum_rows`](tests/fixtures/renaming.py#L19-L31) to add up the charges on a statement:

```python
def sum_rows(rows: list[int]) -> int:
    acc = 0
    for row in rows:
        acc += row
    return acc
```

A [Python search](#first-run) finds [`total_price`](tests/fixtures/renaming.py#L4-L16), a function originally written to add up item prices:

```python
def total_price(items: list[int]) -> int:
    total = 0
    for item in items:
        total += item
    return total
```

Both snippets omit the docstrings. The report points to the full definitions:

```text
0  renaming.py:4-16  renaming.total_price
       renaming.py:19-31  renaming.sum_rows
```

The first number is the **distance**. The closer it is to zero, the more alike the functions are. Here it's `0`: the local names differ, but both loops add each amount to a running total. Since both functions take amounts in cents and return their sum, you can reuse `total_price(rows)`.

## What a JavaScript and TypeScript match looks like

Suppose you just wrote [`calculateTotal` in `cart.ts`](tests/fixtures/ecmascript/cart.ts):

```ts
type Product = { price: number };

export function calculateTotal(products: Product[]): number {
    return products.reduce((acc, product) => acc + product.price, 0);
}
```

A scan finds [`totalPrice` in `pricing.js`](tests/fixtures/ecmascript/pricing.js):

```js
export function totalPrice(items) {
    return items.reduce((sum, item) => sum + item.price, 0);
}
```

The first two lines of the match show the distance, file locations, and names:

```text
0  cart.ts:3-5  cart.calculateTotal
       pricing.js:1-3  pricing.totalPrice
```

The distance is `0` here too. Both functions use `reduce` to sum the same property. `codesim` ignores static TypeScript annotations and, by default, local variable names. Changing `product.price` to `product.cost` would show up as a difference.

## Supported languages

By default, `codesim scan .` searches all supported files. It compares Python with Python and searches JavaScript and TypeScript together, including JSX and TSX. This keeps Python scores stable in mixed projects. Use `language` to narrow the search:

| Language | File extensions | Scan only these files |
| --- | --- | --- |
| Python | `.py`, `.pyi` | `language=python` |
| JavaScript and JSX | `.js`, `.mjs`, `.cjs`, `.jsx` | `language=javascript` |
| TypeScript and TSX | `.ts`, `.mts`, `.cts`, `.tsx` | `language=typescript` |

### Python

`codesim` finds functions, nested functions, methods, and classes. By default, changing local names or rewriting a docstring leaves the distance unchanged. Changing an external call or an attribute name can affect the distance.

### JavaScript and TypeScript

Keep `language=all` to find matches across JavaScript and TypeScript. `codesim` skips TypeScript declaration files (`.d.ts`, `.d.mts`, `.d.cts`).

- **Functions:** `codesim` recognizes function declarations, async functions, arrows and function expressions assigned to variables, and exports in ES modules and CommonJS. Anonymous callbacks, like the one passed to `reduce` above, stay inside the enclosing function.
- **Classes:** Constructors, getters, setters, and methods can be compared individually. Moving a method within a class preserves the class distance. Reordering field initializers can change it because they run in order.
- **React components:** `codesim` compares function and class components across JSX and TSX. It keeps element names, attributes, and expressions, so changing a prop can affect the distance even when the types are ignored.

## Install

You'll need three tools:

- [Python](https://www.python.org/downloads/) 3.12 or later to run `codesim`.
- [Rust](https://rustup.rs/) 1.98 or later to build the JavaScript and TypeScript parser and the comparison engine.
- [pipx](https://pipx.pypa.io/stable/installation/) with support for `--backend pip` to install `codesim` separately from your project's dependencies.

Download or clone this repository. Open a terminal in the folder that contains `pyproject.toml` and run:

```sh
CARGO_BUILD_JOBS=1 pipx install --backend pip --python python3.12 .
```

If you use a newer Python version, replace `python3.12` with its command name. The standard installation includes PyTorch and Transformers and enables UniXcoder.

`codesim` uses [Oxc](https://oxc.rs/) for JavaScript, TypeScript, JSX, and TSX, and Tree-sitter for Python. You can analyze these files without installing Node.js or a TypeScript compiler.

`codesim` has been tested on macOS with Apple Silicon. If your terminal can't find the command, run `pipx ensurepath` and open a new terminal.

### First run

`scan` combines structural search with [UniXcoder](https://huggingface.co/microsoft/unixcoder-base) to find additional pairs. `compare` scores the two definitions you specify. Both commands calculate the final distance from the code structure.

The first time `scan` or `compare` needs the model, it downloads `microsoft/unixcoder-base` from Hugging Face. UniXcoder runs locally. Your source code stays on your computer.

To reproduce either example, run the corresponding command from the `codesim` repository. The functions are short, so `min_nodes=1` lowers the minimum size from 30 syntax tree nodes to 1.

**Python:** Search the Python files for matches involving `sum_rows` on lines 19–31:

```sh
codesim scan tests/fixtures jobs=1 language=python min_nodes=1 'changed=[renaming.py:19-31]'
```

**JavaScript and TypeScript:** Search both languages for matches involving `cart.ts`:

```sh
codesim scan tests/fixtures/ecmascript jobs=1 min_nodes=1 'changed=[cart.ts]'
```

Each command reports the example pair at distance `0` and returns exit code `1`, which means `codesim` found a match.

## Scan your project

Open a terminal in the project you want to check:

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
| Search Python only | `codesim scan . jobs=1 language=python` |
| Search JavaScript and JSX only | `codesim scan . jobs=1 language=javascript` |
| Search TypeScript and TSX only | `codesim scan . jobs=1 language=typescript` |
| Turn off embeddings for this scan only | `codesim scan . jobs=1 embedding=none` |
| Save a report for another tool | `codesim scan . jobs=1 output.format=json > ../report.json` |

### Find an existing Python function

For a function on lines 40–80 of `src/orders.py` in your own project, run:

```sh
codesim scan . jobs=1 language=python 'changed=[src/orders.py:40-80]'
```

`changed` filters the report. The search still covers all eligible Python files under the scan directory. Use paths relative to that directory and omit `:40-80` to see matches for the entire file.

### Compare two pieces of code directly

If you know both locations, use `compare` to check the pair directly. Try these examples from the `codesim` repository:

```sh
# Inspect the scores for the TypeScript and JavaScript functions above.
codesim compare tests/fixtures/ecmascript/cart.ts:3 tests/fixtures/ecmascript/pricing.js:1 output.format=json

# Compare the same React component in JSX and TSX.
codesim compare tests/fixtures/ecmascript/card.jsx:1 tests/fixtures/ecmascript/card.tsx:3

# Compare two Python functions with different local names.
codesim compare tests/fixtures/renaming.py:4 tests/fixtures/renaming.py:19
```

The two locations can be in different files, projects, or versions you have on disk. `compare` bypasses the minimum size and shows the distance even above `threshold`. The maximum size still applies.

`FILE:LINE` selects the innermost definition covering that line. If several definitions are possible, `codesim` lists the choices. Use `FILE:LINE:COLUMN` to select one. Lines and columns start at 1. Each Unicode character, including a tab, counts as one column.

```sh
codesim compare tests/fixtures/ecmascript/positions/variables.js:1:7 tests/fixtures/ecmascript/positions/variables.js:1:25
```

These positions select `a` and `b` in `const a = x => x; const b = x => x + 1;`. Reports include the column when needed to identify a definition. JSON endpoints then include `column` alongside `file` and `start`.

## Reading the report

- **Distance:** `0` means the code has the same structure under the current settings. Behavior can still differ. For instance, `return 1` and `return 2` have the same structure.
- **Found by:** `wl` means structural search selected the pair. `embedding` means UniXcoder selected it. A pair found by both appears once.
- **Truncated:** UniXcoder reached its input limit (512 tokens by default). The distance calculation still uses the full structure.
- **Groups:** If A matches B and B matches C, all three appear together. A and C can still be quite different.
- **Missing results:** A scan can miss a match, especially for short functions. Use `compare` to check a specific pair. `skipped_files` lists files with syntax errors. A pair goes into `not_measured` if either definition exceeds `max_nodes` (3,000 by default).

In JSON, `wl_cosine` and `embedding_cosine` are similarity scores: **higher means more alike**. For `distance`, **lower means more alike**. Only `distance` determines whether a measured pair meets `threshold`.

In the `cart.ts` and `pricing.js` example, `distance` is `0` even though `embedding_cosine` is about `0.97`. The `found_by` list is empty because you supplied the pair directly. If you turn off embeddings, `embedding_cosine` is `null` and the distance stays the same.

For scripts and automated checks, `codesim` returns **1** when it finds a pair within the distance limit, **0** when it finds none, and **2** for a command, input, or configuration error.

## Project settings

Run `codesim show-config` to see the active settings and where they came from. This command works before you download the model. By default, the `embedding` section shows `model: microsoft/unixcoder-base`. If you see `embedding: {}`, check `.codesim/config.yaml` in your current directory for `override embedding: none`.

`cache_dir` shows where `codesim` stores the model and reuses vectors for unchanged code. Keep the cache outside the working directory and the directory you scan.

To use the same options on every scan, create `.codesim/config.yaml` in the directory where you run `codesim`. This example runs one comparison at a time and shows pairs with a distance of `0.2` or less:

```yaml
jobs: 1
threshold: 0.2
```

Keep only the settings you want to change. They override the [built-in settings](src/codesim/conf/config.yaml). A value on the command line, such as `threshold=0.1`, takes precedence for that run only.

## Further reading

The [project overview](docs/code-similarity.md) and [original specification](docs/code-similarity-spec.md) explain the comparison algorithms and report format. They describe an earlier version with optional embeddings. See the [built-in settings](src/codesim/conf/config.yaml) for current defaults.

## License

[MIT](LICENSE). The comparison engine uses [APTED](https://docs.rs/apted/0.1.1/apted/) to calculate the cost of turning one code structure into another. See the [APTED license](src/codesim/APTED-LICENSE.txt) for attribution.
