"""Parse Python with Tree-sitter and resolve lexical scopes in two passes."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import tree_sitter_python
from tree_sitter import Language, Node, Parser

from codesim.units import Definition, Kind, Parsed, Role, Span, Syntax

DEFINITIONS = {"function_definition", "class_definition"}
COMPREHENSIONS = {
    "list_comprehension", "set_comprehension", "dictionary_comprehension", "generator_expression"
}
LITERALS: dict[str, Role] = {
    "integer": "num", "float": "num", "true": "bool", "false": "bool", "none": "none"
}


def _walk(node: Node) -> Iterator[Node]:
    """Visit named and anonymous tokens, including missing ones.

    Args:
        node: Grammar subtree root.

    Yields:
        Nodes in source order, starting at the root.
    """
    yield node
    for child in node.children:
        yield from _walk(child)


def _field(node: Node, key: str) -> Node:
    """Read a required field from a valid syntax tree.

    Args:
        node: Grammar construct to inspect.
        key: Required field name.

    Returns:
        Child assigned to the field.

    Raises:
        ValueError: The grammar did not supply the expected field.
    """
    child = node.child_by_field_name(key)
    if child is None:
        raise ValueError(f"{node.type} missing {key} at line {node.start_point.row + 1}")
    return child


def _kind(node: Node, root: Node) -> Kind:
    """Identify functions directly owned by the surrounding class block.

    Args:
        node: Inner declaration without decorators.
        root: Declaration including any decorators.

    Returns:
        Unit category for comparison.
    """
    if node.type == "class_definition":
        return "class"
    block = root.parent
    owner = block.parent if block and block.type == "block" else None
    return "method" if owner and owner.type == "class_definition" else "function"


def _target(node: Node) -> Iterator[Node]:
    """Unpack binding targets while leaving subscripts and attributes intact.

    Args:
        node: Parameter or assignment target.

    Yields:
        Identifiers receiving a binding.
    """
    if node.type == "identifier":
        yield node
    elif node.type in {"default_parameter", "typed_default_parameter"}:
        yield from _target(_field(node, "name"))
    elif node.type == "typed_parameter":
        yield from _target(node.named_children[0])
    elif node.type in {
        "pattern_list", "tuple_pattern", "list_pattern", "list_splat_pattern",
        "dictionary_splat_pattern", "as_pattern_target", "tuple", "list",
        "parenthesized_expression", "parameters", "lambda_parameters",
    }:
        for child in node.named_children:
            yield from _target(child)


@dataclass
class Scope:
    """Track bindings and their enclosing scopes.

    Attributes:
        parent: Enclosing scope visible within the unit.
        is_class: Whether nested functions must skip this namespace.
        comprehension: Whether named expressions bind in an enclosing scope.
        local: Names bound in this scope.
        external: Names that must keep their spelling.
    """

    parent: Scope | None = None
    is_class: bool = False
    comprehension: bool = False
    local: set[bytes] = field(default_factory=set)
    external: set[bytes] = field(default_factory=set)

    def binds(self, name: bytes) -> bool:
        """Resolve an occurrence after collecting all declarations.

        Args:
            name: Original spelling in bytes.

        Returns:
            True if the name resolves to a local binding in the unit.
        """
        if name in self.external:
            return False
        if name in self.local:
            return True
        return self.parent is not None and self.parent.binds(name)

    def nested(self, node: Node) -> Scope:
        """Open a scope without closing over a class namespace.

        Args:
            node: Construct introducing the new scope.

        Returns:
            Inner scope with its lexical parent.
        """
        return Scope(
            self.parent if self.is_class else self,
            is_class=node.type == "class_definition",
            comprehension=node.type in COMPREHENSIONS,
        )


class Classifier:
    """Resolve each unit in isolation so free names remain external.

    Attributes:
        source: Original file bytes.
        scopes: Resolution scope by occurrence.
        roles: Syntactic roles such as attributes and declarations.
        calls: Full call target by occurrence.
    """

    def __init__(self, source: bytes) -> None:
        """Prepare the lookup tables for a single definition.

        Args:
            source: Bytes corresponding to parser offsets.
        """
        self.source = source
        self.scopes: dict[int, Scope] = {}
        self.roles: dict[int, Role] = {}
        self.calls: dict[int, str] = {}

    def _bind(self, node: Node, scope: Scope) -> None:
        """Register assignment targets in the receiving scope.

        Args:
            node: Target pattern.
            scope: Scope in which the target names become local.
        """
        for target in _target(node):
            scope.local.add(self.source[slice(*target.byte_range)])
            self.scopes[target.id] = scope

    def _definition(self, node: Node, outer: Scope) -> None:
        """Separate the body from defaults and annotations evaluated outside it.

        Args:
            node: Function, lambda or class definition.
            outer: Scope where the definition is evaluated.
        """
        inner = outer.nested(node)
        name = node.child_by_field_name("name")
        if name:
            outer.external.add(self.source[slice(*name.byte_range)])
            self.roles[name.id] = "declaration" if node.type == "function_definition" else "external"
        params = node.child_by_field_name("parameters")
        if params:
            self._bind(params, inner)
        body = _field(node, "body")
        if node.type != "lambda":
            self._docstring(body)
        for child in node.named_children:
            self.collect(child, inner if child == body else outer)

    def _docstring(self, body: Node) -> None:
        """Mark a leading bare string expression for removal.

        Args:
            body: Definition block, possibly starting with comments.
        """
        first = next((n for n in body.named_children if n.type != "comment"), None)
        if not first or first.type != "expression_statement":
            return
        expr = first.named_children[0]
        while expr.type == "parenthesized_expression":
            expr = expr.named_children[0]
        if expr.type not in {"string", "concatenated_string"}:
            return
        for token in _walk(expr):
            if token.type == "string_start":
                prefix = self.source[slice(*token.byte_range)].lower()
                if not set(prefix).isdisjoint(b"fb"):
                    return
        self.roles[first.id] = "drop"

    def _comprehension(self, node: Node, outer: Scope) -> None:
        """Evaluate the first iterable in the outer scope and the rest inside.

        Args:
            node: Comprehension or generator expression.
            outer: Scope where iteration begins.
        """
        inner = outer.nested(node)
        first = next(n for n in node.named_children if n.type == "for_in_clause")
        for child in node.named_children:
            if child == first:
                self._bind(_field(child, "left"), inner)
                for part in child.named_children:
                    self.collect(part, outer if part in child.children_by_field_name("right") else inner)
            else:
                self.collect(child, inner)

    def _external(self, node: Node, scope: Scope) -> None:
        """Keep imported and explicitly nonlocal names outside the local bindings.

        Args:
            node: Import, global or nonlocal declaration.
            scope: Scope in which the names are visible.
        """
        for name in _walk(node):
            if name.type == "identifier":
                self.roles[name.id] = "external"
                if node.type in {"global_statement", "nonlocal_statement"}:
                    scope.external.add(self.source[slice(*name.byte_range)])
        for item in node.children_by_field_name("name"):
            binding = item.child_by_field_name("alias") or item.named_children[0]
            scope.external.add(self.source[slice(*binding.byte_range)])

    def _names(self, node: Node, scope: Scope) -> None:
        """Collect assignments and names exempt from renaming.

        Args:
            node: Construct whose fields may introduce bindings.
            scope: Scope receiving the bindings.
        """
        if node.type in {"assignment", "augmented_assignment", "for_statement", "for_in_clause"}:
            self._bind(_field(node, "left"), scope)
        elif node.type == "named_expression":
            while scope.comprehension and scope.parent is not None:
                scope = scope.parent
            self._bind(_field(node, "name"), scope)
        elif node.type == "as_pattern" and (alias := node.child_by_field_name("alias")):
            self._bind(alias, scope)
        elif node.type in {"global_statement", "nonlocal_statement", "import_statement", "import_from_statement"}:
            self._external(node, scope)
        elif node.type == "attribute":
            self.roles[_field(node, "attribute").id] = "external"
        elif node.type == "keyword_argument":
            self.roles[_field(node, "name").id] = "external"

    def collect(self, node: Node, scope: Scope) -> None:
        """Associate occurrences with scopes before classifying local names.

        Args:
            node: Subtree to classify.
            scope: Scope visible on entry to this subtree.
        """
        if node.type in DEFINITIONS or node.type == "lambda":
            self._definition(node, scope)
            return
        if node.type in COMPREHENSIONS:
            self._comprehension(node, scope)
            return
        if node.type == "identifier":
            self.scopes.setdefault(node.id, scope)
        if node.type == "call":
            target = _field(node, "function")
            text = self.source[slice(*target.byte_range)].decode()
            for part in _walk(target):
                self.calls[part.id] = text
        self._names(node, scope)
        for child in node.named_children:
            self.collect(child, scope)

    def _role(self, node: Node) -> Role:
        """Distinguish abstract values, removed fragments and significant names.

        Args:
            node: Occurrence after collecting bindings.

        Returns:
            Role used to normalize this occurrence.
        """
        if node.id in self.roles:
            return self.roles[node.id]
        if node.type == "comment":
            return "drop"
        if node.type == "identifier":
            name = self.source[slice(*node.byte_range)]
            return "local" if self.scopes[node.id].binds(name) else "external"
        if node.type == "string":
            prefix = node.children[0]
            return "fstr" if b"f" in self.source[slice(*prefix.byte_range)].lower() else "str"
        return LITERALS.get(node.type, "plain")

    def syntax(self, node: Node) -> Syntax:
        """Attach decorators to the inner definition during conversion.

        Args:
            node: Grammar node after scope analysis.

        Returns:
            Classified subtree with positions and call targets.
        """
        role = self._role(node)
        kind = node.type
        children = node.children
        if node.type == "decorated_definition":
            inner = _field(node, "definition")
            kind = inner.type
            children = [n for n in children if n != inner] + inner.children
        elif role == "fstr":
            children = [n for n in children if n.type == "interpolation"]
        elif role != "plain":
            children = []
        return Syntax(
            kind, (node.start_point.row + 1, node.end_point.row + 1), node.byte_range,
            role, tuple(self.syntax(n) for n in children), self.calls.get(node.id, ""),
        )


def _extract(node: Node, source: bytes, prefix: str, parents: tuple[Span, ...]) -> Iterator[Definition]:
    """Extract each definition even when it also belongs to an enclosing tree.

    Args:
        node: Root of the current source fragment.
        source: Original file bytes.
        prefix: Qualified name of the enclosing scope.
        parents: Byte ranges of enclosing definitions.

    Yields:
        Independently classified definitions in source order.
    """
    if node.type in DEFINITIONS:
        root = node.parent if node.parent and node.parent.type == "decorated_definition" else node
        kind = _kind(node, root)
        name = source[slice(*_field(node, "name").byte_range)].decode()
        qualified = f"{prefix}.{name}"
        start = node.start_point.row + 1
        classifier = Classifier(source)
        classifier.collect(root, Scope())
        yield Definition(kind, qualified, start, parents, classifier.syntax(root), node.start_byte)
        parents = (*parents, root.byte_range)
        prefix = qualified if kind == "class" else f"{qualified}.<locals>"
    for child in node.named_children:
        yield from _extract(child, source, prefix, parents)


class Python:
    """Adapt Python source and stub files to the shared unit representation."""

    name = family = "python"

    def accepts(self, path: Path) -> bool:
        """Recognize Python files.

        Args:
            path: Candidate file path.

        Returns:
            True for .py and .pyi extensions.
        """
        return path.suffix in {".py", ".pyi"}

    def parse(self, path: Path, source: bytes) -> Parsed:
        """Parse an entire file using the Python grammar.

        Args:
            path: Path relative to the analysis root.
            source: Original file bytes.

        Returns:
            Definitions in source order or the first line with an error.
        """
        root = Parser(Language(tree_sitter_python.language())).parse(source).root_node
        if root.has_error:
            first = next(n for n in _walk(root) if n.is_error or n.is_missing)
            return Parsed(source, [], first.start_point.row + 1)
        return Parsed(source, list(_extract(root, source, path.stem, ())))
