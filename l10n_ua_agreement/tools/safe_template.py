# Part of l10n_ua. See LICENSE file for full copyright and licensing details.
"""Whitelist check for QWeb templates that users store in the database.

Agreement templates and clauses are kept as text and rendered with
ir.qweb. QWeb expressions are Python: without a check, whoever can edit a
template can call any method of any record in the render context (``sudo()``,
``env[...]``, ``write()``, ...). Editing is limited to base.group_system, and
on top of that every template is checked here before it is rendered.

Allowed: the QWeb directives below; names; attribute access to fields
(no ``_private`` attributes except ``_fields``, no ``env``/``sudo``-like
attributes); subscripts with constants; boolean, comparison and arithmetic
operators; ``x if c else y``; calls only to the helper functions passed in
``allowed_calls`` and to the record methods in ``allowed_methods``.
``t-set``/``t-as`` may not rebind those helpers or reserved names: a helper
rebound to a bound method (``employee.action_archive``) would make
``helper()`` call it.

The same file lives in l10n_ua_hr_documents/tools/ and
l10n_ua_hr_documents_certificates/tools/ (the modules do not depend on each
other); keep them identical apart from this paragraph and the first one.
"""
import ast
import re

from lxml import etree

ALLOWED_DIRECTIVES = {
    'esc', 'out', 'if', 'elif', 'else', 'foreach', 'as', 'set', 'value',
    'field',
}
# directives whose value is not an expression
_NON_EXPR_DIRECTIVES = {'as', 'set', 'else'}
_FORBIDDEN_ATTRS = {
    'env', 'sudo', 'with_user', 'with_env', 'with_context', 'with_company',
    'pool', 'registry', 'cr', 'uid', 'user', 'context',
    'mro', 'gi_frame', 'f_globals', 'func_globals', 'f_locals',
    # str.format('{0.env...}') reads attributes without going through ast
    'format', 'format_map',
}
# names t-foreach defines next to t-as="x": x_value, x_index, ...
_FOREACH_SUFFIXES = (
    '', '_value', '_index', '_size', '_first', '_last', '_odd', '_even',
    '_parity', '_all',
)
_ALLOWED_PRIVATE_ATTRS = {'_fields'}
# ir.qweb adds its own values to every render (env, request, time, ...);
# a template must not reach the ORM through them.
_FORBIDDEN_NAMES = {
    'env', 'self', 'request', 'user_id', 'res_company', 'website', 'json',
    'time', 'datetime', 'relativedelta', 'keep_query', 'url_for',
    'image_data_uri', 'quote_plus', 'slug', 'unslug', 'debug',
    'html2plaintext', 'floor', 'ceil', 'values', 'qweb', 'ir_qweb',
}
_ALLOWED_NODES = (
    ast.Expression, ast.Load,
    ast.BoolOp, ast.And, ast.Or,
    ast.UnaryOp, ast.Not, ast.USub, ast.UAdd,
    ast.BinOp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod,
    ast.Compare, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
    ast.In, ast.NotIn, ast.Is, ast.IsNot,
    ast.IfExp, ast.Constant, ast.Name, ast.Attribute, ast.Subscript,
    ast.Call, ast.Tuple, ast.List,
)
_ATTF_RE = re.compile(r'\{\{(.+?)\}\}|#\{(.+?)\}')


class UnsafeTemplateError(ValueError):
    """The template uses a directive or an expression that is not allowed."""


def check_expression(expr, allowed_calls=(), allowed_methods=()):
    """Raise UnsafeTemplateError if ``expr`` is not on the whitelist."""
    try:
        tree = ast.parse(expr.strip(), mode='eval')
    except SyntaxError as e:
        raise UnsafeTemplateError(f'syntax error in "{expr}": {e.msg}') from e
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise UnsafeTemplateError(
                f'"{expr}": {type(node).__name__} is not allowed')
        if isinstance(node, ast.Name):
            if node.id.startswith('_') or node.id in _FORBIDDEN_NAMES:
                raise UnsafeTemplateError(f'"{expr}": name {node.id} is not allowed')
        elif isinstance(node, ast.Attribute):
            attr = node.attr
            if attr in _FORBIDDEN_ATTRS or (
                    attr.startswith('_') and attr not in _ALLOWED_PRIVATE_ATTRS):
                raise UnsafeTemplateError(f'"{expr}": attribute {attr} is not allowed')
        elif isinstance(node, ast.Subscript):
            if not isinstance(node.slice, ast.Constant):
                raise UnsafeTemplateError(
                    f'"{expr}": only constant keys are allowed in [...]')
        elif isinstance(node, ast.Call):
            if node.keywords:
                raise UnsafeTemplateError(f'"{expr}": keyword arguments are not allowed')
            func = node.func
            if isinstance(func, ast.Name):
                ok = func.id in allowed_calls
            elif isinstance(func, ast.Attribute):
                ok = func.attr in allowed_methods
            else:
                ok = False
            if not ok:
                raise UnsafeTemplateError(f'"{expr}": this call is not allowed')
        elif isinstance(node, ast.Constant):
            if not isinstance(node.value, (str, int, float, bool, type(None))):
                raise UnsafeTemplateError(f'"{expr}": constant is not allowed')


def _check_variable_name(directive, value, allowed_calls):
    """A template may not rebind a helper or a reserved name.

    Otherwise ``<t t-set="format_date" t-value="employee.action_archive"/>``
    followed by ``format_date()`` calls any record method.
    """
    if not re.fullmatch(r'[A-Za-z]\w*', value):
        raise UnsafeTemplateError(f'{directive}="{value}": invalid variable name')
    suffixes = _FOREACH_SUFFIXES if directive == 't-as' else ('',)
    for suffix in suffixes:
        var = value + suffix
        if var in allowed_calls or var in _FORBIDDEN_NAMES:
            raise UnsafeTemplateError(
                f'{directive}="{value}": name {var} is reserved')


def check_template(template, allowed_calls=(), allowed_methods=()):
    """Parse ``template`` (wrapped in <t>) and check every QWeb directive.

    Returns the parsed lxml element, ready for ir.qweb._render().
    """
    try:
        element = etree.fromstring(f'<t>{template}</t>'.encode('utf-8'))
    except etree.XMLSyntaxError as e:
        raise UnsafeTemplateError(f'template is not valid XML: {e}') from e
    for node in element.iter():
        if not isinstance(node.tag, str):
            # comments and processing instructions carry no directives
            continue
        for name, value in node.attrib.items():
            if not name.startswith('t-'):
                continue
            directive = name[2:]
            if directive.startswith('attf-'):
                for m in _ATTF_RE.finditer(value):
                    check_expression(m.group(1) or m.group(2),
                                     allowed_calls, allowed_methods)
                continue
            if directive == 'att' or directive.startswith('att-'):
                check_expression(value, allowed_calls, allowed_methods)
                continue
            if directive not in ALLOWED_DIRECTIVES:
                raise UnsafeTemplateError(f'directive {name} is not allowed')
            if directive in _NON_EXPR_DIRECTIVES:
                if directive in ('as', 'set'):
                    _check_variable_name(name, value, allowed_calls)
                continue
            # t-field takes record.field: the same rules as an expression
            check_expression(value, allowed_calls, allowed_methods)
    return element
