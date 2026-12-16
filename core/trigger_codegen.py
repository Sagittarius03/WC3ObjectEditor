"""Generate JASS from editable WTG nodes. Keep the original node for every emitted line."""
import re

from core.trigger_blocks import RAW_TYPES
from utils.i18n import tr


class BlockError(ValueError):
    def __init__(self, block, detail):
        super().__init__(f"{block.name} · {detail}")
        self.block = block


class Generator:
    def __init__(self, catalogue, variables, trigger, vjass=False):
        self.cat = catalogue
        self.variables = {v.name: v for v in variables}
        self.trigger = trigger
        self.vjass = vjass
        self.symbol = trigger.symbol
        self.handle = "gg_trg_" + self.symbol
        self.prefix = "Trig_" + self.symbol + "_"
        self.lines = []
        self.mapping = {}
        self.helpers = []
        self.counter = 0
        self.issues = []

    def emit(self, code, node=None, level=0):
        for line in code.split("\n"):
            self.lines.append("    " * level + line)
            if node:
                self.mapping[len(self.lines)] = node

    def definition(self, node):
        spec = self.cat.defs.get((node.kind, node.name))
        if spec is None or len(node.arguments) != len(spec.types):
            raise BlockError(node, tr("Неизвестный блок или неверное число параметров."))
        return spec

    def argument(self, node, i, expected=None):
        t = expected or self.definition(node).types[i]
        arg = node.arguments[i]
        if t == "Null" and node.name == "SetVariable":
            var = self.variables.get(node.arguments[0].value)
            if var:
                t = var.type
        try:
            return self.value(arg, t, node)
        except BlockError:
            raise
        except ValueError as exc:
            raise BlockError(node, tr("Параметр {number} · {error}", number=i + 1, error=exc)) from exc

    def value(self, arg, t, owner):
        if arg.kind < 0:
            raise ValueError(tr("Не заполнен параметр {type}.", type=t))
        if arg.call:
            fn = arg.call
            if t == "code":
                return "function " + self.helper([fn])
            if t == "boolexpr" and owner.name not in ("IfThenElse", "WaitForCondition"):
                return "Condition(function " + self.helper([fn], True) + ")"
            if t == "eventcall":
                return self.call(fn, [self.argument(owner, 0)])
            actual = self.definition(fn).result
            if t not in ("Null", "boolcall", "boolexpr") and not self.compatible(t, actual):
                raise ValueError(tr("Ожидается {expected}, получено {actual}.", expected=t, actual=actual))
            return self.expr(fn)
        if arg.kind == 0:
            if arg.value not in self.cat.params:
                raise ValueError(tr("Неизвестная константа ") + arg.value)
            actual, value, _ = self.cat.params[arg.value]
            if t != "Null" and not self.compatible(t, actual):
                raise ValueError(tr("Ожидается {expected}, получено {actual}.", expected=t, actual=actual))
            return value.replace(chr(96), '"')
        if arg.kind == 1:
            var = self.variables.get(arg.value)
            if var is None and not arg.value.startswith(("gg_", "udg_", "bj_")):
                raise ValueError(tr("Неизвестная переменная ") + arg.value)
            name = "udg_" + arg.value if var else arg.value
            if var:
                if t not in ("AnyGlobal", "Null") and not self.compatible(t, var.type):
                    raise ValueError(tr("Ожидается {expected}, получено {actual}.", expected=t, actual=var.type))
                if bool(var.array) != bool(arg.index):
                    raise ValueError(tr("Проверьте индекс массива {name}.", name=arg.value))
            if arg.index:
                name += "[" + self.value(arg.index, "integer", owner) + "]"
            return name
        if t in ("AnyGlobal", "integervar"):
            raise ValueError(tr("Выберите переменную."))
        return self.cat.literal(arg.value, t)

    def compatible(self, expected, actual):
        a, b = self.cat.base(expected), self.cat.base(actual)
        if expected in RAW_TYPES and actual in RAW_TYPES:
            return expected == actual
        return (a == b or (a == "real" and b == "integer") or
                (expected == "integervar" and b == "integer") or
                (a == "handle" and b not in ("integer", "real", "string", "boolean")))

    def call(self, n, prefix=(), suffix=()):
        args = [*prefix, *(self.argument(n, i) for i in range(len(n.arguments))), *suffix]
        return self.definition(n).script + "(" + ", ".join(args) + ")"

    def expr(self, n):
        self.definition(n)
        if n.name in ("AndMultiple", "OrMultiple"):
            return self.conditions(n.children, n.name == "OrMultiple")
        if n.name in ("GetBooleanAnd", "GetBooleanOr"):
            return self.conditions([a.call for a in n.arguments if a.call], n.name == "GetBooleanOr") if all(
                a.call for a in n.arguments) else self.call(n)
        if n.name.startswith("OperatorCompare") or n.name in ("OperatorInt", "OperatorReal", "OperatorString"):
            args = [self.argument(n, i) for i in range(len(n.arguments))]
            if n.name == "OperatorString":
                return f"({args[0]} + {args[1]})"
            return "(" + " ".join(args) + ")"
        return self.call(n)

    def conditions(self, nodes, any_true=False):
        parts = [self.expr(n) for n in nodes if n.enabled]
        if not parts:
            return "false" if any_true else "true"
        return "(" + (" or " if any_true else " and ").join(parts) + ")"

    def begin(self, name, result="nothing", private=True):
        pre = "private " if self.vjass and private else ""
        self.emit(f"{pre}function {name} takes nothing returns {result}")

    def helper(self, nodes, condition=False):
        self.counter += 1
        name = self.prefix + f"Func{self.counter}"
        old_lines, old_map = self.lines, self.mapping
        self.lines, self.mapping = [], {}
        try:
            self.begin(name, "boolean" if condition else "nothing")
            if condition:
                self.emit("return " + self.conditions(nodes), nodes[0], 1)
            else:
                self.actions(nodes, 1)
            self.emit("endfunction\n")
            self.helpers.append((self.lines, self.mapping))
        finally:
            self.lines, self.mapping = old_lines, old_map
        return name

    def actions(self, nodes, level):
        for n in nodes:
            if not n.enabled:
                continue
            self.definition(n)
            name = n.name
            def out(code):
                self.emit(code, n, level)
            def arg(i):
                return self.argument(n, i)
            if name == "SetVariable":
                out(f"set {arg(0)} = {arg(1)}")
            elif name == "ReturnAction":
                out("return")
            elif name == "CustomScriptCode":
                out(arg(0))
            elif name == "CommentString":
                out("// " + arg(0).replace("\n", "\n// "))
            elif name == "AddTriggerEvent":
                out("call " + arg(1))
            elif name in ("IfThenElse", "IfThenElseMultiple"):
                if name.endswith("Multiple"):
                    cond, yes, no = ([b for b in n.children if b.branch == branch] for branch in range(3))
                    condition = self.conditions(cond)
                else:
                    condition = arg(0)
                    if not all(a.call for a in n.arguments[1:]):
                        raise BlockError(n, tr("Не выбраны действия."))
                    yes, no = [n.arguments[1].call], [n.arguments[2].call]
                out("if " + condition + " then")
                self.actions(yes, level + 1)
                if no:
                    out("else")
                    self.actions(no, level + 1)
                out("endif")
            elif name.startswith("ForLoop"):
                custom = name.startswith("ForLoopVar")
                count = arg(0) if custom else "bj_forLoop" + name[7] + "Index"
                start, end = arg(int(custom)), arg(int(custom) + 1)
                out(f"set {count} = {start}")
                if not custom:
                    out(f"set {count}End = {end}")
                    end = count + "End"
                out("loop")
                out(f"    exitwhen {count} > {end}")
                body = n.children if name.endswith("Multiple") else [n.arguments[-1].call]
                if None in body:
                    raise BlockError(n, tr("Не выбрано действие цикла."))
                self.actions(body, level + 1)
                out(f"    set {count} = {count} + 1")
                out("endloop")
            elif name == "WaitForCondition":
                out("loop")
                out("    exitwhen " + arg(0))
                out("    call TriggerSleepAction(RMaxBJ(bj_WAIT_FOR_COND_MIN_INTERVAL, " + arg(1) + "))")
                out("endloop")
            elif name.endswith("Multiple"):
                out("call " + self.call(n, suffix=["function " + self.helper(n.children)]))
            else:
                out("call " + self.call(n))

    def generate(self, nodes):
        enabled = [n for n in nodes if n.enabled]
        events, conds, actions = ([n for n in enabled if n.kind == kind] for kind in range(3))
        h = self.handle
        if conds:
            self.begin(self.prefix + "Conditions", "boolean")
            for cond in conds:
                self.emit("if not (" + self.expr(cond) + ") then", cond, 1)
                self.emit("    return false\nendif", cond, 1)
            self.emit("return true", level=1)
            self.emit("endfunction\n")
        self.begin(self.prefix + "Actions")
        self.actions(actions, 1)
        self.emit("endfunction\n")
        self.begin("InitTrig_" + self.symbol, private=False)
        if self.vjass:
            self.emit(f"if {h} != null then\n    return\nendif", level=1)
        self.emit(f"set {h} = CreateTrigger()", level=1)
        if self.trigger.initially_off:
            self.emit(f"call DisableTrigger({h})", level=1)
        for event in events:
            if event.name != "MapInitializationEvent":
                self.emit("call " + self.call(event, [h]), event, 1)
        if conds:
            self.emit(f"call TriggerAddCondition({h}, Condition(function {self.prefix}Conditions))", level=1)
        self.emit(f"call TriggerAddAction({h}, function {self.prefix}Actions)", level=1)
        self.emit("endfunction")
        main = self.lines, self.mapping
        self.lines, self.mapping = [], {}
        if self.vjass:
            self.emit(f"scope Gui{self.symbol} initializer InitTrig_{self.symbol}")
        for lines, mapping in [*self.helpers, main]:
            offset = len(self.lines)
            self.lines.extend(lines)
            self.mapping.update({offset + k: n for k, n in mapping.items()})
        if self.vjass:
            self.emit("endscope")
        return "\n".join(self.lines) + "\n"
