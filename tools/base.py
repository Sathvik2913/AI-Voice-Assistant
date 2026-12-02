"""Declarative tools: each tool states its parameters once (a small JSON schema)
and validate() enforces them for every call, before the tool runs.

Supported schema features (deliberately small): object with properties and
required; string (enum, minLength, maxLength), integer and number (minimum,
maximum), boolean. Unknown arguments are always rejected.
"""

from dataclasses import dataclass, field
from typing import Callable


@dataclass
class Tool:
    name: str
    description: str
    handler: Callable[..., dict]
    properties: dict = field(default_factory=dict)
    required: tuple = ()

    @property
    def schema(self):
        return {"type": "object", "properties": self.properties, "required": list(self.required)}


def s(description, **rules):
    return {"type": "string", "description": description, **rules}


def i(description, **rules):
    return {"type": "integer", "description": description, **rules}


def b(description):
    return {"type": "boolean", "description": description}


def validate(tool: Tool, arguments) -> str | None:
    """Return an error message, or None if the arguments are acceptable."""
    if not isinstance(arguments, dict):
        return "Arguments must be an object."
    unknown = set(arguments) - set(tool.properties)
    if unknown:
        return f"Unknown argument(s) for {tool.name}: {', '.join(sorted(unknown))}."
    missing = [name for name in tool.required if name not in arguments]
    if missing:
        return f"Missing argument(s) for {tool.name}: {', '.join(missing)}."
    for name, value in arguments.items():
        error = _check(name, value, tool.properties[name])
        if error:
            return error
    return None


def _check(name, value, rule):
    kind = rule.get("type")
    if kind == "string":
        if not isinstance(value, str):
            return f"{name} must be text."
        if "enum" in rule and value not in rule["enum"]:
            return f"{name} must be one of: {', '.join(rule['enum'])}."
        if len(value) < rule.get("minLength", 0):
            return f"{name} is too short."
        if len(value) > rule.get("maxLength", 2000):
            return f"{name} is too long."
    elif kind in ("integer", "number"):
        # bool is a subclass of int in Python; Gemini may also send 5.0 for 5
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return f"{name} must be a number."
        if kind == "integer" and value != int(value):
            return f"{name} must be a whole number."
        if "minimum" in rule and value < rule["minimum"]:
            return f"{name} must be at least {rule['minimum']}."
        if "maximum" in rule and value > rule["maximum"]:
            return f"{name} must be at most {rule['maximum']}."
    elif kind == "boolean":
        if not isinstance(value, bool):
            return f"{name} must be true or false."
    return None


def normalize(tool: Tool, arguments: dict) -> dict:
    """Convert whole-number floats (5.0) to int for integer parameters."""
    return {k: int(v) if tool.properties[k].get("type") == "integer" else v
            for k, v in arguments.items()}
