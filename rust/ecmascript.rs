//! Project Oxc's scoped AST into source-ordered rows without serializing an ESTree.

use oxc_allocator::Allocator;
use oxc_ast::{
    AstKind,
    ast::{AccessorPropertyType, PropertyDefinitionType},
};
use oxc_parser::{Kind, Parser, Token, config::TokensParserConfig};
use oxc_semantic::{AstNode, AstNodes, Scoping, Semantic, SemanticBuilder};
use oxc_span::{GetSpan, SourceType, Span};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

type Range = (u32, u32);
// Parent row, syntax kind, source bytes, declaration offset, runtime modifier.
type Row = (usize, String, Range, Option<u32>, String);
type Parsed = (Vec<Row>, Vec<Range>, Option<usize>);

/// Identify whole subtrees that have no executable representation.
fn erased(kind: AstKind<'_>) -> bool {
    match kind {
        AstKind::TSTypeAnnotation(_)
        | AstKind::TSTypeParameterDeclaration(_)
        | AstKind::TSTypeParameterInstantiation(_)
        | AstKind::TSTypeAliasDeclaration(_)
        | AstKind::TSInterfaceDeclaration(_)
        | AstKind::TSClassImplements(_)
        | AstKind::TSIndexSignature(_)
        | AstKind::TSExternalModuleDeclaration(_)
        | AstKind::TSGlobalDeclaration(_)
        | AstKind::TSThisParameter(_) => true,
        AstKind::Function(f) => f.body.is_none(),
        AstKind::MethodDefinition(m) => m.value.body.is_none(),
        AstKind::PropertyDefinition(p) => {
            p.declare || p.r#type == PropertyDefinitionType::TSAbstractPropertyDefinition
        }
        AstKind::AccessorProperty(p) => {
            p.r#type == AccessorPropertyType::TSAbstractAccessorProperty
        }
        AstKind::VariableDeclaration(v) => v.declare,
        AstKind::Class(c) => c.declare,
        AstKind::TSEnumDeclaration(e) => e.declare,
        AstKind::TSNamespaceDeclaration(n) => n.declare,
        _ => false,
    }
}

/// Remove the separator together with a type-only `this` parameter.
fn erased_range(kind: AstKind<'_>, tokens: &[Token]) -> Range {
    let span = kind.span();
    if matches!(kind, AstKind::TSThisParameter(_))
        && let Some(next) = tokens.get(tokens.partition_point(|t| t.start() < span.end))
        && next.kind() == Kind::Comma
    {
        return (span.start, next.end());
    }
    (span.start, span.end)
}

/// The `implements` keyword and commas lie outside the individual interface spans.
fn implements_range(class: &oxc_ast::ast::Class<'_>, tokens: &[Token]) -> Option<Range> {
    let first = class.implements.first()?;
    let before = tokens.partition_point(|t| t.start() < first.span.start);
    Some((
        tokens[..before].last()?.start(),
        class.implements.last()?.span.end,
    ))
}

/// Remove type-only tokens omitted from the AST, leaving decorators and keys intact.
fn type_markers(kind: AstKind<'_>, tokens: &[Token], drops: &mut Vec<Range>) {
    let (decorators, key) = match kind {
        AstKind::FormalParameter(p) => (&p.decorators, p.pattern.span()),
        AstKind::MethodDefinition(m) => (&m.decorators, m.key.span()),
        AstKind::PropertyDefinition(p) => (&p.decorators, p.key.span()),
        AstKind::AccessorProperty(p) => (&p.decorators, p.key.span()),
        AstKind::Class(c) => {
            drops.extend(implements_range(c, tokens));
            if !c.r#abstract {
                return;
            }
            (
                &c.decorators,
                c.id.as_ref().map_or(c.body.span, |name| name.span),
            )
        }
        AstKind::VariableDeclarator(v) if v.definite => {
            drop_marker(v.id.span(), tokens, drops);
            return;
        }
        _ => return,
    };
    let start = decorators.last().map_or(kind.span().start, |d| d.span.end);
    let prefix = tokens.partition_point(|t| t.start() < start);
    for token in tokens[prefix..]
        .iter()
        .take_while(|t| t.start() < key.start)
    {
        if matches!(
            token.kind(),
            Kind::Public
                | Kind::Protected
                | Kind::Private
                | Kind::Readonly
                | Kind::Override
                | Kind::Abstract
        ) {
            drops.push((token.start(), token.end()));
        }
    }
    drop_marker(key, tokens, drops);
}

/// Optional and definite assignment markers immediately follow the declared name.
fn drop_marker(key: Span, tokens: &[Token], drops: &mut Vec<Range>) {
    let after = tokens.partition_point(|t| t.start() < key.end);
    if let Some(token) = tokens.get(after)
        && matches!(token.kind(), Kind::Question | Kind::Bang)
    {
        drops.push((token.start(), token.end()));
    }
}

/// Preserve the runtime operand when removing assertions and instantiations.
fn operand(kind: AstKind<'_>) -> Option<Span> {
    match kind {
        AstKind::TSAsExpression(e) => Some(e.expression.span()),
        AstKind::TSSatisfiesExpression(e) => Some(e.expression.span()),
        AstKind::TSInstantiationExpression(e) => Some(e.expression.span()),
        AstKind::TSNonNullExpression(e) => Some(e.expression.span()),
        AstKind::TSTypeAssertion(e) => Some(e.expression.span()),
        _ => None,
    }
}

/// Keep operators and execution flags that are fields rather than child nodes.
fn modifier(kind: AstKind<'_>) -> String {
    match kind {
        AstKind::BinaryExpression(e) => e.operator.as_str().into(),
        AstKind::LogicalExpression(e) => e.operator.as_str().into(),
        AstKind::UnaryExpression(e) => e.operator.as_str().into(),
        AstKind::AssignmentExpression(e) => e.operator.as_str().into(),
        AstKind::UpdateExpression(e) => format!("{}:{}", e.operator.as_str(), e.prefix),
        AstKind::VariableDeclaration(v) => v.kind.as_str().into(),
        AstKind::ForOfStatement(s) if s.r#await => "await".into(),
        AstKind::YieldExpression(e) if e.delegate => "*".into(),
        AstKind::CallExpression(c) if c.optional => "?.".into(),
        AstKind::StaticMemberExpression(m) if m.optional => "?.".into(),
        AstKind::ComputedMemberExpression(m) if m.optional => "?.".into(),
        AstKind::PrivateFieldExpression(m) if m.optional => "?.".into(),
        AstKind::Function(f) if f.generator && f.r#async => "async*".into(),
        AstKind::Function(f) if f.generator => "*".into(),
        AstKind::Function(f) if f.r#async => "async".into(),
        AstKind::ArrowFunctionExpression(f) if f.r#async => "async".into(),
        AstKind::FormalParameter(p) if p.accessibility.is_some() || p.readonly || p.r#override => {
            "property".into()
        }
        AstKind::MethodDefinition(m) => format!("{:?}:{}", m.kind, m.r#static),
        AstKind::ObjectMethodProperty(m) => format!("{:?}", m.kind),
        AstKind::PropertyDefinition(p) if p.r#static => "static".into(),
        AstKind::AccessorProperty(p) if p.r#static => "static".into(),
        _ => String::new(),
    }
}

/// Resolve references once per file. Each comparison later restricts locals to its own span.
fn binding(kind: AstKind<'_>, scopes: &Scoping) -> Option<u32> {
    let symbol = match kind {
        AstKind::IdentifierReference(r) => scopes.get_reference(r.reference_id.get()?).symbol_id(),
        AstKind::BindingIdentifier(b) => b.symbol_id.get(),
        _ => None,
    }?;
    Some(scopes.symbol_span(symbol).start)
}

/// Distinguish declarations from expressions before Python selects independent definitions.
fn label(kind: AstKind<'_>) -> String {
    match kind {
        AstKind::Function(f) if f.is_declaration() => "FunctionDeclaration".into(),
        AstKind::Class(c) if c.is_declaration() => "ClassDeclaration".into(),
        _ => format!("{:?}", kind.ty()),
    }
}

/// Skip descendants of erased nodes and type branches of transparent wrappers.
fn parent_row(
    nodes: &AstNodes<'_>,
    node: &AstNode<'_>,
    retained: &[Option<usize>],
) -> Option<usize> {
    if matches!(node.kind(), AstKind::Program(_)) {
        return Some(0);
    }
    let parent = nodes.parent_id(node.id());
    let row = retained[parent.index()]?;
    if operand(nodes.kind(parent)).is_some_and(|inner| inner != node.span()) {
        return None;
    }
    Some(row)
}

/// Map dense semantic IDs to their nearest retained parent, pruning type-only descendants.
fn project(semantic: &Semantic<'_>, tokens: &[Token]) -> Parsed {
    let nodes = semantic.nodes();
    let mut rows = Vec::with_capacity(nodes.len());
    let mut retained = vec![None; nodes.len()];
    let mut drops: Vec<Range> = semantic
        .comments()
        .iter()
        .map(|c| (c.span.start, c.span.end))
        .collect();
    for (id, node) in nodes.iter_enumerated() {
        let kind = node.kind();
        let span = kind.span();
        let Some(parent) = parent_row(nodes, node, &retained) else {
            continue;
        };
        if matches!(kind, AstKind::TemplateElement(_)) {
            continue;
        }
        if erased(kind) {
            drops.push(erased_range(kind, tokens));
            continue;
        }
        if let Some(inner) = operand(kind) {
            drops.extend([(span.start, inner.start), (inner.end, span.end)]);
            retained[id.index()] = Some(parent);
            continue;
        }
        if matches!(kind, AstKind::ParenthesizedExpression(_)) {
            retained[id.index()] = Some(parent);
            continue;
        }
        if semantic.source_type().is_typescript() {
            type_markers(kind, tokens, &mut drops);
        }
        retained[id.index()] = Some(rows.len());
        rows.push((
            parent,
            label(kind),
            (span.start, span.end),
            binding(kind, semantic.scoping()),
            modifier(kind),
        ));
    }
    drops.retain(|(start, end)| start < end);
    drops.sort_unstable();
    (rows, drops, None)
}

/// Parse a UTF-8 file with Oxc. Report the first syntax error instead of a recovered tree.
fn parse(source: &str, language: SourceType) -> Parsed {
    let allocator = Allocator::default();
    let result = Parser::new(
        &allocator,
        source,
        language.with_jsx(language.is_javascript()),
    )
    .with_config(TokensParserConfig)
    .parse();
    if !result.diagnostics.is_empty() {
        let offset = result
            .diagnostics
            .iter()
            .flat_map(|d| &d.labels)
            .map(|label| label.offset())
            .min()
            .unwrap_or(0);
        let line = source
            .bytes()
            .take(offset as usize)
            .filter(|&b| b == b'\n')
            .count()
            + 1;
        return (Vec::new(), Vec::new(), Some(line));
    }
    let analysis = SemanticBuilder::new()
        .with_build_nodes(true)
        .build(&result.program);
    project(&analysis.semantic, &result.tokens)
}

/// Return scoped executable nodes, erased byte ranges and an optional error line.
///
/// # Errors
/// Returns a value error if the extension has no Oxc source type.
#[pyfunction]
pub(crate) fn parse_ecmascript(py: Python<'_>, source: &str, extension: &str) -> PyResult<Parsed> {
    let language = SourceType::from_extension(extension)
        .map_err(|error| PyValueError::new_err(error.to_string()))?;
    Ok(py.detach(|| parse(source, language)))
}

#[cfg(test)]
mod tests {
    use super::{SourceType, parse};

    #[test]
    fn rejects_recovered_syntax_at_its_original_line() {
        let (rows, _, error) = parse("const f = () => 1;\nconst x = ;", SourceType::ts());
        assert_eq!(error, Some(2));
        assert!(rows.is_empty());
    }

    #[test]
    fn separates_import_types_from_runtime_and_keeps_utf8_offsets() {
        let source = "const π = (v: import('pkg').Value<number>) => v;";
        let (rows, _, error) = parse(source, SourceType::ts());
        assert_eq!(error, None);
        let references: Vec<_> = rows
            .iter()
            .filter(|r| r.1 == "IdentifierReference")
            .collect();
        assert_eq!(references.len(), 1);
        assert_eq!(references[0].2.0 as usize, source.rfind('v').unwrap());
        assert_eq!(references[0].3.unwrap() as usize, source.find('v').unwrap());
    }
}
