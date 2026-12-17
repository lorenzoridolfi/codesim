"""Check tree costs and mappings against hand-calculated results."""

from pathlib import Path

import pytest

from codesim.classes import compare
from codesim.costs import Costs
from codesim.normalize import analyze
from codesim.ted import edit, grouped, measure
from codesim.units import Node, Unit

FIXTURES = Path(__file__).parent / "fixtures"
ECMA = FIXTURES / "ecmascript"


def implementations(source: str, extension: str = "ts") -> list[Unit]:
    """Analyze a small source example through the selected grammar.

    Args:
        source: Complete contents of the example.
        extension: Language variant.

    Returns:
        Extracted definitions in source order.
    """
    units, error = analyze(ECMA, Path(f"example.{extension}"), source=source.encode())
    assert error is None
    return units


def pair(name: str) -> tuple[Unit, Unit]:
    """Load two functions without applying search filters.

    Args:
        name: Fixture path relative to the test data.

    Returns:
        The two functions in source order.
    """
    units, error = analyze(FIXTURES, Path(name))
    assert error is None
    first, second = (unit for unit in units if unit.kind == "function")
    return first, second


def test_fractional_cost() -> None:
    """Charge one quarter for spelling alone and match both nodes."""
    x = Node("local", (1, 1), value="$v0", spelling="x")
    y = Node("local", (1, 1), value="$v0", spelling="y")
    a = Node("root", (1, 1), (x,))
    b = Node("root", (1, 1), (y,))
    cost, mapping = edit(a, b, 0.25)
    assert cost == Costs(0.25).mapping_cost(mapping) == 0.25
    assert set(mapping) == {(a, b), (x, y)}


def test_insertion_and_deletion() -> None:
    """Leave the additional child unmatched in both directions."""
    left = Node("external", (1, 1), value="a")
    right = Node("external", (1, 1), value="a")
    extra = Node("external", (2, 2), value="b")
    a = Node("root", (1, 1), (left,))
    b = Node("root", (1, 2), (right, extra))
    insertion, forward = edit(a, b, 0.25)
    deletion, reverse = edit(b, a, 0.25)
    assert insertion == Costs(0.25).mapping_cost(forward) == 1
    assert deletion == Costs(0.25).mapping_cost(reverse) == 1
    assert set(forward) == {(a, b), (left, right), (None, extra)}
    assert set(reverse) == {(b, a), (right, left), (extra, None)}


@pytest.mark.parametrize("name", ["renaming.py", "documentation.py", "literals.py"])
def test_equivalence(name: str) -> None:
    """Ignore consistent renaming, comments and changes to literal values.

    Args:
        name: Fixture isolating the variation under test.
    """
    a, b = pair(name)
    assert measure(a, b, 0).distance == 0
    if name == "renaming.py":
        assert measure(a, b, 1).distance > 0


def test_shadowing() -> None:
    """Reuse a spelling's placeholder across scopes within one unit."""
    a, b = pair("shadowing.py")
    assert "[$v0 for $v0 in $v0]" in a.text
    assert "[$v1 for $v1 in $v0]" in b.text
    assert measure(a, b, 0).distance > 0


def test_extra_statement() -> None:
    """Locate the insertion on the line of the additional call."""
    result = measure(*pair("statement.py"), 0)
    assert 0 < result.distance < 0.3
    assert any(d.change == "inserted" and d.b_lines == (27, 27) for d in grouped(result.differences))


def test_external_calls() -> None:
    """Include both complete call targets in the substitution summary."""
    result = measure(*pair("calls.py"), 0)
    assert result.distance > 0
    summary = grouped(result.differences)[0].summary
    assert "repository.save" in summary and "cache.delete" in summary


def test_reordered_methods() -> None:
    """Keep the assignment cost unchanged when methods move."""
    a = analyze(FIXTURES, Path("order/before.py"))[0][0]
    b = analyze(FIXTURES, Path("order/after.py"))[0][0]
    result = compare(a, b, 0)
    assert result.distance == 0
    assert len(result.members) == 2
    assert all(member.distance == 0 for member in result.members)
    assert not result.differences


def test_added_method() -> None:
    """Charge precisely the size of the unmatched method."""
    a = analyze(FIXTURES, Path("member/small.py"))[0][0]
    b = analyze(FIXTURES, Path("member/large.py"))[0][0]
    result = compare(a, b, 0)
    assert 0 < result.distance == b.members[-1].nodes / (a.nodes + b.nodes) < 0.3
    unmatched = [m for m in result.members if m.a is None]
    assert len(unmatched) == 1
    assert unmatched[0].b == "member/large.py:27:large.Store.reset"
    assert unmatched[0].distance is None


def test_js_ts_equivalence() -> None:
    """Ignore only static typing and local spelling across the two grammars."""
    js, = analyze(ECMA, Path("pricing.js"))[0]
    ts, = analyze(ECMA, Path("cart.ts"))[0]
    assert measure(js, ts, 0).distance == 0
    assert measure(js, ts, 1).distance > 0
    assert "Product" not in ts.text and "number" not in ts.text
    changed, = implementations((ECMA / "cart.ts").read_text().replace(".price", ".cost"))
    result = measure(js, changed, 0)
    assert result.distance > 0
    difference, = result.differences
    assert difference.a_lines == (2, 2) and difference.b_lines == (4, 4)


@pytest.mark.parametrize(("plain", "typed"), [
    ("function double(x) { return x * 2; }", "const twice = y => y * 2;"),
    ("const id = x => x", "const copy: Copy = (<T>(y: T) => (y! as T) satisfies T) as Copy"),
    ("function f(x=1,...xs){return g(x,...xs)}",
     "function f<T>(x: T=1,...xs: T[]): T {return g<T>(x,...xs)}"),
    ("function f({items:p}) {return p[0]}", "function f({items:q}: Cart) {return <Product>q[0]}"),
    ("function f(x){return x?.v}", "function g(x?: Item){return x?.v}"),
    ("function f({items}){return {items}}", "function f({items:x}: Cart){return {items:x}}"),
])
def test_callable_forms(plain: str, typed: str) -> None:
    """Compare parameter patterns, return forms and expressions after type erasure.

    Args:
        plain: JavaScript reference.
        typed: Equivalent TypeScript implementation.
    """
    a, = implementations(plain, "js")
    b, = implementations(typed)
    assert measure(a, b, 0).distance == 0
    assert "Copy" not in b.text


def test_local_identity() -> None:
    """Number shadowed bindings independently and retain outer captures."""
    a, b = pair("ecmascript/scopes.mjs")
    assert "$v0.map($v1 => $v1.price)" in a.text
    assert measure(a, b, 0).distance == 0
    outer, inner = implementations("""
        function outer(list) {
            { let list = 1; var total = list; }
            function inner(i) { return list[i] + total; }
            return inner(0);
        }
    """)
    assert "let $v1 = 1; var $v2 = $v1" in outer.text
    assert "return $v0[$v3] + $v2" in outer.text
    assert "return list[$v0] + total" in inner.text
    assert inner.name == "example.outer.inner" and not outer.compatible(inner)
    shorthand, = implementations("function f({items}) { return {items}; }")
    assert shorthand.text == "function f({items: $v0}) { return {items: $v0}; }"


@pytest.mark.parametrize("value", ["this.price", "arguments[0]", "new.target", "() => this.price"])
def test_arrow_capture(value: str) -> None:
    """Preserve implicit bindings through nested arrows.

    Args:
        value: Expression whose binding depends on the function form.
    """
    _, normal, arrow = implementations(
        f"function enclosing() {{ function f() {{return {value};}} const g = () => {value}; }}"
    )
    assert measure(normal, arrow, 0).distance > 0


def test_new_target_requires_a_function_context() -> None:
    """Reject new.target when a top-level arrow has no enclosing function."""
    units, error = analyze(ECMA, Path("example.ts"), source=b"const g = () => new.target;")
    assert error == 1 and not units


def test_import_types_and_dynamic_imports() -> None:
    """Erase type imports while retaining actual asynchronous calls."""
    typed, = implementations("""
        interface Props<T> { column: import("example").Column<T>; }
        async function load<T>(column: import("example").Column<T>) {
            const actual = await importOriginal<typeof import("react-router")>();
            return actual.read(column);
        }
    """)
    plain, = implementations("""
        async function load(key) {
            const module = await importOriginal();
            return module.read(key);
        }
    """, "js")
    assert measure(plain, typed, 0).distance == 0
    assert "importOriginal()" in typed.text and "import(" not in typed.text
    runtime, = implementations('async function load() { return await import("example"); }')
    assert "ImportExpression" in {node.kind for node in runtime.tree.walk()}


def test_jsx_query_string() -> None:
    """Accept raw ampersands in JSX attribute strings in both grammars."""
    source = 'const View = () => <Sonda url="/app/workspaces?page=1&limit=20&_v=0" />;'
    jsx, = implementations(source, "jsx")
    tsx, = implementations(source.replace("()", "(): JSX.Element"), "tsx")
    assert measure(jsx, tsx, 0).distance == 0
    assert "page=1&limit=20&_v=0" in tsx.text


def test_erased_modifiers_and_shorthand_defaults() -> None:
    """Remove static markers without damaging keys, decorators or runtime flags."""
    cls, method = implementations("""
        abstract class C<T> implements Readable<T>, Writable<T> {
            public static readonly count: number = 0;
            private value!: T;
            @log("private") override read({items = []}: Cart, limit?: number) {
                return items.slice(0, limit);
            }
        }
    """)
    assert "static" in cls.text and '@log("private")' in method.text
    assert all(marker not in cls.text for marker in (
        "abstract", "implements", "readonly", "public", "private value", "!", "override", "?",
    ))
    assert "{items: $v0 = []}" in method.text


@pytest.mark.parametrize("default", ["", " = 1"])
def test_shorthand_assignment(default: str) -> None:
    """Keep the public key in reassignment patterns after renaming a local.

    Args:
        default: Optional initializer in the destructuring assignment.
    """
    short, explicit, other = implementations(f"""
        function f(a) {{ ({{a{default}}} = obj); return a; }}
        function g(y) {{ ({{a: y{default}}} = obj); return y; }}
        function h(y) {{ ({{y{default}}} = obj); return y; }}
    """)
    assert f"{{a: $v0{default}}}" in short.text
    assert measure(short, explicit, 0).distance == 0
    assert measure(short, other, 0).distance > 0


def test_static_keys_and_dynamic_indices() -> None:
    """Keep the full indexed call target while abstracting data strings."""
    a, b = implementations('function a(data){data["save"]()} function b(data){data["delete"]()}')
    result = measure(a, b, 0)
    assert result.distance > 0
    summary = grouped(result.differences)[0].summary
    assert 'data["save"]' in summary and 'data["delete"]' in summary
    x, y = implementations('function x(k){data[k]("save")} function y(key){data[key]("delete")}')
    assert measure(x, y, 0).distance == 0
    assert "$str" in {n.value for n in x.tree.walk()}
    first, second = implementations("function x(){store.save()} function y(){store.delete()}")
    assert measure(first, second, 0).distance > 0


def test_wrapped_keys() -> None:
    """Keep static keys through assertions, parentheses and untagged templates."""
    plain, typed, save, delete = implementations("""
        function f(data) { return data["save"](); }
        function g(this: Api, data: Data) { return data[("save" as keyof Data)](); }
        function a(data) { return data[`save`](); }
        function b(data) { return data[`delete`](); }
    """)
    assert measure(plain, typed, 0).distance == 0
    assert "( $v0)" in typed.text
    assert measure(save, delete, 0).distance > 0


def test_intrinsic_jsx_tags() -> None:
    """Keep HTML names distinct from local values with the same spelling."""
    a, b, c = implementations("""
        function A(div) { return <div>{div}</div> }
        function B(span) { return <div>{span}</div> }
        function C(span) { return <span>{span}</span> }
    """, "tsx")
    assert measure(a, b, 0).distance == 0
    assert measure(b, c, 0).distance > 0
    assert "<div>{$v0}</div>" in a.text


def test_component_members() -> None:
    """Pair declared methods separately while counting each field exactly once."""
    card, before, field, getter, render = analyze(ECMA, Path("card.jsx"))[0]
    typed, after, *_ = analyze(ECMA, Path("card.tsx"))[0]
    assert measure(card, typed, 0).distance == 0
    assert compare(before, after, 0).distance == 0
    assert before.members == (getter, render)
    assert (field.kind, field.ancestors) == ("method", (before.span,))


@pytest.mark.parametrize("name", ["card.jsx", "card.tsx"])
def test_class_partition(name: str) -> None:
    """Check that both initializers remain intact outside the method list.

    Args:
        name: Component fixture to partition.
    """
    unit = analyze(ECMA, Path(name))[0][1]
    assert unit.body is not None
    body = list(unit.body.walk())
    assert sum(n.kind == "field_definition" for n in body) == 2
    assert len(body) + sum(m.nodes for m in unit.members) == unit.nodes


def test_ordered_initializers() -> None:
    """Changing the initialization order changes the class distance."""
    left, _, right, _ = implementations("""
        class C { a = () => 1; b = this.a(); }
        class D { b = this.a(); a = () => 1; }
    """)
    result = compare(left, right, 0)
    assert result.distance > 0 and result.differences


def test_class_members() -> None:
    """Extract only implemented members and preserve runtime modifiers."""
    source = """
        class C {
            constructor(public x: number) {}
            get size(): number { return this.x; }
            set size(n: number) { this.x = n; }
            static #read(n: number): number;
            static #read(n: number) { return n; }
        }
    """
    cls, *members = implementations(source)
    assert [m.name for m in members] == ["example.C.constructor", "example.C.size",
                                         "example.C.size", "example.C.#read"]
    assert tuple(members) == cls.members
    plain = implementations(source.replace("public ", ""))[0]
    assert compare(cls, plain, 0).distance > 0
    extra = implementations(source.replace("get size", "reset() { this.x = 0; } get size"))[0]
    assert any(m.a is None and m.b and m.b.endswith(".reset") for m in compare(cls, extra, 0).members)


def test_decorated_members() -> None:
    """Attach decorators to the same member in both grammars, including its range."""
    js = "@logged export class C { @trace /* detail */ @cache(1) read(x) {return x;} }"
    ts = js.replace("read(x)", "read(x: number)")
    plain, read = implementations(js, "js")
    typed, method = implementations(ts)
    assert compare(plain, typed, 0).distance == 0
    assert method.text == read.text and method.text.startswith("@trace")
    assert method.column == ts.index("@trace") + 1
    changed, _ = implementations(ts.replace("@trace", "@other"))
    assert compare(typed, changed, 0).distance > 0


def test_assigned_expressions() -> None:
    """Anchor reassignments at the variable, keeping named default exports."""
    assigned, exported = implementations(
        "let f; f = async x => f(x); export default (async function run(y){ return run(y); });"
    )
    assert (assigned.name, assigned.column) == ("example.f", 8)
    assert exported.name == "example.run"
    assert measure(assigned, exported, 0).distance == 0
