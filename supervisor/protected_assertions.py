"""Interpret generated blackbox checks as data without executing Python source."""
import ast
import unittest


COMPARISONS = {ast.Eq: "assertEqual", ast.NotEq: "assertNotEqual", ast.In: "assertIn",
               ast.NotIn: "assertNotIn", ast.Gt: "assertGreater", ast.GtE: "assertGreaterEqual",
               ast.Lt: "assertLess", ast.LtE: "assertLessEqual"}
ASSERTIONS = set(COMPARISONS.values())


def _validate_test_class(require, cls, classname):
    require(
        isinstance(cls, ast.ClassDef)
        and cls.name == classname
        and not cls.keywords
        and not cls.decorator_list
        and len(cls.bases) == 1
        and len(cls.body) == 1
        and ast.dump(cls.bases[0]) == ast.dump(ast.parse("unittest.TestCase", mode="eval").body)
    )


def _parse_assignment(require, statement, commands, literal, steps):
    require(len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name))
    name = statement.targets[0].id
    call = statement.value
    require(
        name not in commands
        and isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "check"
        and len(call.args) == 1
        and not call.keywords
    )
    argv = literal(call.args[0])
    require(isinstance(argv, list) and bool(argv) and all(isinstance(arg, str) for arg in argv))
    commands[name] = argv
    steps.append(("check", name, argv))
    return call


def _validate_call(require, call):
    require(
        isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == "self"
        and call.func.attr in ASSERTIONS
        and len(call.args) == 2
        and not call.keywords
    )


def parse(source, classname, method):
    """Accept only literal candidate commands and assertions of their results."""
    def require(condition):
        if not condition:
            raise ValueError("Generated protected checks require literal commands and restricted assertions")

    require(isinstance(source, str) and len(source) <= 65536)
    try:
        tree = ast.parse(source)
    except (SyntaxError, RecursionError) as exc:
        raise ValueError("Invalid generated protected check") from exc
    # These imports and definitions are recognized as syntax only.
    require(len(tree.body) == 3)
    first, second, cls = tree.body
    require(isinstance(first, ast.Import) and [(n.name, n.asname) for n in first.names] == [("unittest", None)])
    require(isinstance(second, ast.ImportFrom) and second.level == 0 and second.module == "supervisor_blackbox"
            and [(n.name, n.asname) for n in second.names] == [("check", None)])
    _validate_test_class(require, cls, classname)
    test = cls.body[0]
    require(isinstance(test, ast.FunctionDef) and test.name == method and not test.decorator_list
            and not test.returns and ast.dump(test.args) == ast.dump(ast.parse("def f(self): pass").body[0].args))
    commands = {}
    observed = set()

    def literal(node):
        try:
            return ast.literal_eval(node)
        except (ValueError, TypeError, SyntaxError, RecursionError) as exc:
            raise ValueError("Protected assertion requires a literal value") from exc

    def operand(node):
        strip = isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "strip"
        if strip:
            require(not node.args and not node.keywords)
            node = node.func.value
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in commands:
            require(node.attr in ("output", "exit_code") and (not strip or node.attr == "output"))
            observed.add(node.value.id)
            return ("result", node.value.id, node.attr, strip)
        require(not strip)
        return ("literal", literal(node))

    steps = []
    for statement in test.body:
        if isinstance(statement, ast.Assign):
            call = _parse_assignment(require, statement, commands, literal, steps)
            continue
        if isinstance(statement, ast.Assert):
            comparison = statement.test
            require(isinstance(comparison, ast.Compare) and len(comparison.ops) == 1
                    and type(comparison.ops[0]) in COMPARISONS and statement.msg is None)
            assertion = COMPARISONS[type(comparison.ops[0])]
            args = [comparison.left, comparison.comparators[0]]
        else:
            require(isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call))
            call = statement.value
            _validate_call(require, call)
            assertion, args = call.func.attr, call.args
        left, right = map(operand, args)
        require({left[0], right[0]} == {"literal", "result"})
        steps.append((assertion, left, right))
    require(bool(commands) and observed == commands.keys())
    return steps


def describe(value):
    """Bound diagnostic values; the trusted unittest verdict records success."""
    text = repr(value)
    return {"type": type(value).__name__, "preview": text[:512], "truncated": len(text) > 512}


def run(steps, check, observations=None):
    """Use fixed host operations and the isolated candidate callback."""
    results = {}
    calls = {}
    assertions = unittest.TestCase()

    def value(operand):
        if operand[0] == "literal":
            return operand[1]
        _, name, field, strip = operand
        result = results[name]
        observed = result.output if field == "output" else result.exit_code
        return observed.strip() if strip else observed

    def operand(spec):
        if spec[0] == "literal":
            return {"literal": describe(spec[1])}
        _, name, field, strip = spec
        return {"call": calls[name], "field": field, "strip": strip, "value": describe(value(spec))}

    for index, (operation, left, right) in enumerate(steps):
        if operation == "check":
            calls[left] = len(calls)
            results[left] = check(right)
        else:
            record = None
            if observations is not None:
                record = {"step": index, "operation": operation, "left": operand(left),
                          "right": operand(right), "passed": False}
                observations.append(record)
            getattr(assertions, operation)(value(left), value(right))
            if record is not None:
                record["passed"] = True

