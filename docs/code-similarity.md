# Finding similar code in a project

## The problem

An agent working on one task at a time tends to write new code instead of reusing what's already there. Over time, the project accumulates nearly identical functions, classes that differ in a single detail, and several versions of the same idea scattered across modules. Each copy evolves independently. A bug fix in one copy can easily miss the others.

Our current checks can miss these similarities. Ruff, our ast-grep rules, and scb-check look for patterns within a function or blocks with identical structures. An extra line, a statement in a different position, or a change in how a class is organized can hide the connection.

We need a way to measure **how similar** two pieces of code are, even when they differ in places or use different variable names.

## The idea

Compare the **structure** of the code. An abstract syntax tree (AST) shows how the parts of a program fit together. A function has parameters and a body. The body contains statements. An `if` statement has a condition and branches. Two similar functions have similar trees, even when the names differ.

The comparison has two stages:

1. **Find likely matches quickly.** Represent each function as a list of numbers, called a vector, that summarizes its structure. Functions with similar vectors are likely matches. This search can cover a whole repository in seconds.
2. **Measure the distance between each pair of candidates.** An algorithm called APTED calculates the exact distance between the two trees. It tells us how much the functions differ and **where**.

## Step 1: Read the code as a tree

The tree-sitter parser turns each source file into a tree. It supports both Python and TypeScript. From that tree, we extract the units we want to compare: functions, methods, and classes. We leave out comments and docstrings so that documentation changes don't affect the comparison.

## Step 2: Decide how much names matter

The key decision is which names to keep:

- **Local names** are the names the author chooses for variables, parameters, and loop variables. Consistently renaming `item` to `row` leaves the logic intact. We give each distinct local name a placeholder in the order it first appears: `v0`, `v1`, and so on. Every occurrence of the same name gets the same placeholder. That makes `for item in items: total += item.price` and `for row in rows: acc += row.price` identical.
- **External names** tell us which functions or methods the code calls and which attributes or types it uses. We keep these names because `repository.save(order)` and `cache.delete(order)` have the same structure but do different things.
- **Literal values** keep only their type. Every string becomes “string” and every number becomes “number.”

A setting called **λ** controls how much the original spelling of local names counts. At λ = 0, spelling has no effect. At λ = 1, a spelling difference carries as much weight as a structural difference. The [calibration process](#calibration) below helps choose a value.

## Step 3: Find candidates

The **Weisfeiler–Lehman** method turns each function into a vector. Each node in the tree starts with a label that identifies its type and, for external names, its spelling. Over several rounds, the method combines each node's label with those of its children. The vector counts how often each label appears. Functions that share many parts of their trees end up with similar vectors.

For each function, a nearest-neighbor search finds the other functions in the project with the closest vectors. A quick size check rules out pairs whose trees differ too much in size to meet the distance threshold.

An optional second search uses a model trained to represent code as vectors, also called embeddings. UniXcoder, for example, runs locally. It can find cases the structural search misses, such as **two functions that do the same job in different ways**. These models rely heavily on names, so we use them to supplement the structural search.

## Step 4: Measure and explain the differences

For each candidate pair, APTED calculates the **tree edit distance**. It finds the least costly way to turn one tree into the other by inserting nodes, deleting nodes, or changing their labels. Dividing the distance by the total number of nodes in both trees gives a score between 0 (identical) and 1 (nothing in common).

APTED also gives us the list of edits. We can turn those edits into a short explanation: “These functions are identical except for the check on the `status` field on line 14 and the final `return` statement.” That helps a reviewer quickly decide whether the two functions should become one.

### Classes

The order of methods in a class is often arbitrary. We compare each method in one class with each method in the other, then find the pairing with the lowest total cost. The class distance accounts for both the matched pairs and any methods left unmatched. Two classes that differ in just one method score as a close match, and the report shows which method differs.

## What the report shows

The report lists the closest matches first. For each pair, it shows:

- where to find both functions, methods, or classes;
- the distance between them, from 0 to 1;
- a few lines explaining the differences.

## How this fits into the development workflow

- **Before writing new code:** `/implement-plan` looks for functions similar to the one it needs to create. If an existing function fits, the agent reuses or extends it.
- **After writing code:** the implementation report lists pairs that include new code.
- **During `/validate-code`:** pairs that meet the similarity threshold go to review under the same rule the `simplify` skill uses. If both pieces of code need to change together, combine them. If they follow independent rules, keep them separate and record why.
- **Periodically:** a full project scan gives `/improve-codebase-architecture` groups of similar code to consider for consolidation.

## Calibration

Use examples from your own projects to choose λ and the distance threshold. Run the tool and review the first few dozen pairs it reports. Mark which pairs you would combine and which you would keep separate. Then adjust both settings until the results reflect your judgment.

## Limitations

- **The reviewer decides whether to combine code.** The tool shows similarities and differences. Two nearly identical functions may follow different business rules and need to stay separate.
- **The search can miss equivalent solutions.** Even a trained model can overlook two very different ways of solving the same problem.
- **You still need to read the code.** The report points you to the places worth checking first.

## Next step

Build a small Python prototype that parses code with tree-sitter, normalizes names, searches for nearest neighbors using Weisfeiler–Lehman vectors, and measures candidate pairs with APTED. Make λ and the distance threshold adjustable. Run the prototype on `synthetic_dsl` and `web-search` without modifying either project. Review the pairs it finds to see whether they matter before integrating the tool with OpenCode.
