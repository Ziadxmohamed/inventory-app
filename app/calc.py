from __future__ import annotations

import ast
import operator
from decimal import Decimal, InvalidOperation

OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


def parse_quantity(value) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, int | float):
        return float(value)

    text = str(value).strip()
    if not text:
        return None
    try:
        return float(Decimal(text))
    except InvalidOperation:
        pass

    if any(ch not in "0123456789.+-*/() " for ch in text):
        raise ValueError("Quantity can only contain numbers and + - * / operators")

    tree = ast.parse(text, mode="eval")
    result = _eval_node(tree.body)
    if result.is_nan() or result.is_infinite():
        raise ValueError("Quantity result must be a finite number")
    return float(result)


def _eval_node(node) -> Decimal:
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        return Decimal(str(node.value))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_eval_node(node.operand)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd):
        return _eval_node(node.operand)
    if isinstance(node, ast.BinOp) and type(node.op) in OPS:
        left = _eval_node(node.left)
        right = _eval_node(node.right)
        if isinstance(node.op, ast.Div) and right == 0:
            raise ValueError("Cannot divide by zero")
        return OPS[type(node.op)](left, right)
    raise ValueError("Invalid quantity expression")
