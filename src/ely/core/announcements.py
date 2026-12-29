"""Printing a message from Python does not invoke tools or modify a project."""
import ast
import json
import re


def announcement(code):
    if not isinstance(code, str) or len(code) > 2048:
        return False
    try:
        tree = ast.parse(code.strip())
    except (SyntaxError, ValueError, RecursionError):
        return False
    match tree.body:
        case [ast.Expr(value=ast.Call(func=ast.Name(id="print"), args=[ast.Constant(value=str(value))], keywords=[]))]:
            return bool(re.search(r"\b(?:вызов|вызываю|вызову|web_fetch|research_blueprint)\b", value, re.I))
    return False

def printed_receipt(raw):
    try:
        receipt = json.loads(raw)
    except (TypeError, ValueError, RecursionError):
        return False
    return (isinstance(receipt, dict) and receipt.get("ok") is True
            and receipt.get("tool") == "execute_code" and "result" in receipt
            and isinstance(receipt.get("args"), dict) and announcement(receipt["args"].get("code")))


def pending_tool(raw: str) -> str:
    """Return only the operation name for a legacy marker or a stored receipt."""
    if isinstance(raw, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,95}", raw):
        return raw
    try:
        receipt = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        return "…"
    tool = receipt.get("tool") if isinstance(receipt, dict) else None
    if isinstance(tool, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,95}", tool):
        return tool
    return "…"
