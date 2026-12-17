"""Extract comparable JavaScript and TypeScript definitions from scoped Oxc syntax."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from codesim import _ted
from codesim.units import Definition, Kind, Lines, Parsed, Role, Span, Syntax

FUNCTIONS = {"FunctionDeclaration", "Function", "ArrowFunctionExpression"}
CLASSES = {"ClassDeclaration", "Class"}
NAMES = {"IdentifierReference", "BindingIdentifier"}
KEYS = {"IdentifierName", "PrivateIdentifier", "JSXIdentifier", "LabelIdentifier"}
PROPERTIES = {"ObjectProperty", "ObjectMethodProperty", "BindingProperty",
              "PropertyDefinition", "MethodDefinition", "AccessorProperty",
              "ComputedMemberExpression", "AssignmentTargetPropertyProperty"}
LABELS = {
    **dict.fromkeys(FUNCTIONS, "function"),
    **dict.fromkeys(CLASSES, "class"),
    "PropertyDefinition": "field_definition",
}
LITERALS: dict[str, Role] = {
    "NumericLiteral": "num", "BigIntLiteral": "num", "BooleanLiteral": "bool",
    "NullLiteral": "none", "StringLiteral": "str", "JSXText": "str", "TemplateLiteral": "fstr",
}


@dataclass(slots=True)
class Node:
    """Keep the Oxc projection for the duration of one file.

    Attributes:
        kind: Executable syntax label.
        span: Original byte positions.
        binding: Byte offset of the resolved symbol, if any.
        modifier: Operator or runtime flag carried by the node.
        children: Direct children in source order.
    """

    kind: str
    span: Span
    binding: int | None
    modifier: str
    children: list[Node] = field(default_factory=list)

    def key(self) -> Node:
        """Locate the property name.

        Returns:
            The index expression or the key after any leading decorators.
        """
        if self.kind == "ComputedMemberExpression":
            return self.children[1]
        return next(c for c in self.children if c.kind != "Decorator")

    def expand_assignment(self) -> None:
        """Give a shorthand assignment the same children as an explicit key and target."""
        target = self.children[0]
        key = Node("IdentifierName", target.span, None, "")
        if len(self.children) > 1:
            target = Node("AssignmentTargetWithDefault", self.span, None, "", self.children)
        self.kind = "AssignmentTargetPropertyProperty"
        self.children = [key, target]


@dataclass(slots=True)
class Implementation:
    """Locate an independently comparable implementation.

    Attributes:
        kind: Comparison category.
        name: Unqualified display name.
        root: Full source range including the receiving variable, if present.
        value: Implementation without the assignment wrapper.
    """

    kind: Kind
    name: str
    root: Node
    value: Node


class ECMAScript:
    """Share Oxc parsing and the comparison family across both adapters.

    Attributes:
        family: Corpus for candidate selection.
        extensions: File suffixes recognized by this adapter.
    """

    family = "ecmascript"
    extensions: tuple[str, ...]

    def accepts(self, path: Path) -> bool:
        """Check the file extension.

        Args:
            path: Candidate file.

        Returns:
            Whether the adapter recognizes this suffix.
        """
        return path.suffix in self.extensions

    def parse(self, path: Path, source: bytes) -> Parsed:
        """Read one Oxc tree and extract its independently comparable definitions.

        Args:
            path: File supplying the module name and grammar.
            source: Original file bytes.

        Returns:
            Classified definitions or the first invalid line.
        """
        rows, drops, error = _ted.parse_ecmascript(source.decode(), path.suffix[1:])
        if error is not None:
            return Parsed(source, [], error)
        nodes: list[Node] = []
        for parent, kind, span, binding, modifier in rows:
            node = Node(kind, span, binding, modifier)
            if nodes:
                nodes[parent].children.append(node)
            nodes.append(node)
        for node in nodes:
            if node.kind == "AssignmentTargetPropertyIdentifier":
                node.expand_assignment()
        file = Source(source, drops)
        return Parsed(source, list(file.extract(nodes[0], path.stem, ())))


class Source:
    """Map Oxc byte offsets to original source and public positions.

    Attributes:
        data: Original UTF-8 bytes.
        breaks: Line feed offsets.
        drops: Disjoint type and comment ranges for encoder input.
    """

    def __init__(self, data: bytes, drops: list[Span]) -> None:
        """Merge overlapping removals, including comments inside types.

        Args:
            data: Original file.
            drops: Sorted byte ranges supplied by Oxc.
        """
        self.data = data
        self.breaks = [i for i, byte in enumerate(data) if byte == 10]
        self.drops: list[Span] = []
        for start, end in drops:
            if self.drops and start < self.drops[-1][1]:
                previous = self.drops.pop()
                start, end = previous[0], max(end, previous[1])
            self.drops.append((start, end))

    def text(self, node: Node) -> str:
        """Read an original spelling.

        Args:
            node: Source fragment.

        Returns:
            Text at the node's UTF-8 byte range.
        """
        return self.data[slice(*node.span)].decode()

    def lines(self, span: Span) -> Lines:
        """Convert a byte range to an inclusive line pair.

        Args:
            span: Half-open byte range.

        Returns:
            One-based source lines.
        """
        return bisect_left(self.breaks, span[0]) + 1, bisect_left(self.breaks, span[1]) + 1

    def _owner(self, node: Node, value: Node) -> tuple[Node, str] | None:
        """Anchor assignments at variables and direct exports at their values.

        Args:
            node: Variable, assignment or default export.
            value: Assigned function or class.

        Returns:
            Selection range and display name for a supported target.
        """
        if node.kind == "ExportDefaultDeclaration":
            return value, self._declared_name(value)
        target = node.children[0]
        path = "".join(self.text(target).split())
        if target.kind in NAMES:
            return node, path
        if path == "module.exports":
            return value, self._declared_name(value)
        if path.startswith(("exports.", "module.exports.")):
            return value, path.rsplit(".", 1)[1]
        return None

    def _assigned(self, node: Node) -> Implementation | None:
        """Find an implementation assigned to a variable or export.

        Args:
            node: Variable, assignment or default export.

        Returns:
            Named implementation if the assignment defines one.
        """
        if not node.children:
            return None
        value = node.children[-1]
        if value.kind not in FUNCTIONS | CLASSES:
            return None
        owner = self._owner(node, value)
        if owner is None:
            return None
        root, name = owner
        return Implementation("class" if value.kind in CLASSES else "function", name, root, value)

    def _declared_name(self, node: Node) -> str:
        """Find a declared name, including a named default export.

        Args:
            node: Function or class.

        Returns:
            Original name or the anonymous export name.
        """
        return next((self.text(c) for c in node.children if c.kind == "BindingIdentifier"), "default")

    def _implementation(self, node: Node, member: bool) -> Implementation | None:
        """Select one extraction site for each implementation.

        Args:
            node: Executable syntax under consideration.
            member: Whether the direct parent is an extracted class body.

        Returns:
            An isolated definition or None for embedded syntax.
        """
        if node.kind in {"VariableDeclarator", "AssignmentExpression", "ExportDefaultDeclaration"}:
            return self._assigned(node)
        if node.kind in {"ClassDeclaration", "FunctionDeclaration"}:
            kind: Kind = "class" if node.kind == "ClassDeclaration" else "function"
            return Implementation(kind, self._declared_name(node), node, node)
        if member and (node.kind == "MethodDefinition" or
                       (node.kind == "PropertyDefinition" and node.children[-1].kind in FUNCTIONS)):
            return Implementation("method", self.text(node.key()), node, node)
        return None

    def extract(
        self, node: Node, prefix: str, parents: tuple[Span, ...], member: bool = False
    ) -> Iterator[Definition]:
        """Extract definitions in source order with their enclosing ranges.

        Args:
            node: Subtree to visit.
            prefix: Module and enclosing definition names.
            parents: Byte ranges of enclosing definitions.
            member: Whether the node belongs directly to an extracted class.

        Yields:
            Definitions with per-unit scope and encoder edits.
        """
        impl = self._implementation(node, member)
        if impl:
            prefix = f"{prefix}.{impl.name}"
            root = Classifier(self, impl).definition(impl.value)
            offset = impl.root.span[0]
            yield Definition(impl.kind, prefix, self.lines(impl.root.span)[0], parents,
                             root, offset, node.kind == "PropertyDefinition")
            parents = (*parents, root.span)
            node = impl.value
        for child in node.children:
            if child.kind != "ClassBody" or impl is None:
                yield from self.extract(child, prefix, parents)
                continue
            for item in child.children:
                yield from self.extract(item, prefix, parents, member=True)


class Classifier:
    """Restrict file-wide symbols and erasures to a single comparison.

    Attributes:
        file: Text and byte ranges shared across definitions.
        span: Original selection, including any class decorators.
        target: Symbol assigned by the enclosing assignment, if present.
        drop: Next source range to remove from encoder input.
    """

    def __init__(self, file: Source, impl: Implementation) -> None:
        """Open an independent comparison at the declaration's source range.

        Args:
            file: Parsed file.
            impl: Selected implementation.
        """
        self.file = file
        start, end = impl.root.span
        if impl.value.children and impl.value.children[0].kind == "Decorator":
            start = min(start, impl.value.children[0].span[0])
        self.span = start, end
        self.target = impl.root.children[0].binding if impl.root is not impl.value else None
        self.drop = bisect_left(file.drops, (start, 0))

    def _removals(self, before: int) -> Iterator[Syntax]:
        """Interleave removals with replacements in original byte order.

        Args:
            before: First byte of the next retained node.

        Yields:
            Nonoverlapping edits inside the selected definition.
        """
        while self.drop < len(self.file.drops):
            span = self.file.drops[self.drop]
            if span[1] > before:
                break
            self.drop += 1
            yield Syntax("erased", self.file.lines(span), span, "drop", ())

    def definition(self, value: Node) -> Syntax:
        """Retain the full selection while comparing only the implementation.

        Args:
            value: Function, class or member.

        Returns:
            Comparable syntax with the original source coordinates.
        """
        tree = self._node(value, "outer", "")
        tree.span = self.span
        tree.lines = self.file.lines(self.span)
        tree.children += tuple(self._removals(self.span[1]))
        return tree

    def _name(self, node: Node, receiver: str, call: str) -> Syntax:
        """Resolve a scoped name relative to the current definition.

        Args:
            node: Binding or reference.
            receiver: Origin of implicit function values.
            call: Enclosing call target.

        Returns:
            Classified identifier or implicit arguments reference.
        """
        binding = node.binding
        lines = self.file.lines(node.span)
        if binding is not None and (binding == self.target or self.span[0] <= binding < self.span[1]):
            return Syntax("identifier", lines, node.span, "local", (), call, binding)
        if binding is None and self.file.text(node) == "arguments":
            return Syntax(f"arguments:{receiver}", lines, node.span, "plain", (), call)
        return Syntax("identifier", lines, node.span, "external", (), call)

    @staticmethod
    def _property(node: Node, child: Node, part: Syntax) -> None:
        """Retain static keys and expand shared key and value spellings once.

        Args:
            node: Property, method or computed access.
            child: Original property component.
            part: Its classified representation.
        """
        key = node.key()
        if child is not key:
            if child.kind in {"AssignmentPattern", "AssignmentTargetWithDefault"}:
                part = part.children[0]
            part.shorthand = part.span == key.span
            return
        textual = child.kind in {"StringLiteral", "TemplateLiteral"}
        number = child.kind == "NumericLiteral" and node.kind != "ComputedMemberExpression"
        if (textual or number) and not child.children:
            part.role = "external"

    def _children(self, node: Node, receiver: str, call: str) -> Iterator[Syntax]:
        """Preserve runtime order, static property keys and full call targets.

        Args:
            node: Enclosing syntax.
            receiver: Origin of implicit function values.
            call: Inherited target for explanations.

        Yields:
            Classified children and source removals.
        """
        callee = node.children[0] if node.kind == "CallExpression" else None
        for child in node.children:
            yield from self._removals(child.span[0])
            if child.kind == "BindingIdentifier" and node.kind in FUNCTIONS | CLASSES:
                continue
            target = self.file.text(child) if child is callee else call
            part = self._node(child, receiver, target)
            if node.kind in PROPERTIES:
                self._property(node, child, part)
            if node.modifier == "property" and child.kind == "BindingIdentifier":
                yield Syntax("key", part.lines, part.span, "external", ())
            yield part

    @staticmethod
    def _implicit_return(expression: Syntax) -> Syntax:
        """Give a concise arrow the same body as an explicit return.

        Args:
            expression: Classified arrow body.

        Returns:
            Function block and return statement at the expression's position.
        """
        lines, span = expression.lines, expression.span
        result = Syntax("ReturnStatement", lines, span, "plain", (expression,))
        return Syntax("FunctionBody", lines, span, "plain", (result,))

    def _node(self, node: Node, receiver: str, call: str) -> Syntax:
        """Unify function forms while keeping runtime operations distinct.

        Args:
            node: Projected Oxc node.
            receiver: Implicit binding inherited through arrows.
            call: Enclosing call target for display.

        Returns:
            Syntax accepted by the shared normalizer.
        """
        kind = LABELS.get(node.kind, node.kind)
        if kind in NAMES:
            return self._name(node, receiver, call)
        lines = self.file.lines(node.span)
        parts: list[Syntax] = []
        if kind in {"function", "class"}:
            parts.append(Syntax("declaration", lines, node.span, "declaration", ()))
        if kind == "function":
            receiver = f"{receiver}.arrow" if node.kind == "ArrowFunctionExpression" else "own"
        elif kind in {"ThisExpression", "Super", "NewTarget"}:
            kind = f"{kind}:{receiver}"
        if node.modifier:
            parts.append(Syntax(node.modifier, lines, node.span, "plain", ()))
        parts.extend(self._children(node, receiver, call))
        if node.kind == "ArrowFunctionExpression" and parts[-1].kind != "FunctionBody":
            parts[-1] = self._implicit_return(parts[-1])
        role: Role = "external" if kind in KEYS else LITERALS.get(kind, "plain")
        return Syntax(kind, lines, node.span, role, tuple(parts), call)
