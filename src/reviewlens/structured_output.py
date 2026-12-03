"""Strict JSON extraction, recursive JSON Schema validation, and auto-repair loop."""

from __future__ import annotations

import json
import re
from typing import Any, Callable

from reviewlens.prompts import build_repair_prompt


class StructuredOutputError(Exception):
    """Raised when structured output fails validation even after repair retries."""

    def __init__(self, message: str, errors: list[str] | None = None) -> None:
        super().__init__(message)
        self.errors = errors or [message]


def extract_json_payload(raw_text: str) -> Any:
    """Parse JSON from raw text, tolerating fenced markdown blocks or surrounding prose."""
    stripped = raw_text.strip()
    if not stripped:
        raise ValueError("Empty model response; expected JSON object.")

    # Direct parse first
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass

    # Strip ```json ... ``` or ``` ... ``` fences
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", stripped, flags=re.IGNORECASE)
    if fence_match:
        candidate = fence_match.group(1).strip()
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass

    # Fallback: locate first balanced JSON object
    start = stripped.find("{")
    if start == -1:
        raise ValueError("No JSON object opening brace '{' found in response.")

    depth = 0
    in_string = False
    escape = False
    for idx in range(start, len(stripped)):
        ch = stripped[idx]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
        else:
            if ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = stripped[start : idx + 1]
                    return json.loads(candidate)

    raise ValueError("Could not locate a balanced JSON object in response.")


def _check_type(value: Any, expected_type: str) -> bool:
    if expected_type == "object":
        return isinstance(value, dict)
    if expected_type == "array":
        return isinstance(value, list)
    if expected_type == "string":
        return isinstance(value, str)
    if expected_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected_type == "boolean":
        return isinstance(value, bool)
    return True


def validate_against_schema(
    data: Any,
    schema: dict[str, Any],
    path: str = "$",
) -> list[str]:
    """Validate arbitrary parsed JSON data against a strict JSON Schema subset."""
    errors: list[str] = []

    expected_type = schema.get("type")
    if expected_type and not _check_type(data, expected_type):
        errors.append(f"{path}: expected type '{expected_type}', got '{type(data).__name__}'")
        return errors

    if "enum" in schema and data not in schema["enum"]:
        errors.append(f"{path}: value {data!r} is not in allowed enum {schema['enum']}")

    if expected_type == "string":
        min_len = schema.get("minLength")
        if min_len is not None and len(data.strip()) < min_len:
            errors.append(f"{path}: string length {len(data.strip())} < minLength {min_len}")

    if expected_type in ("number", "integer"):
        minimum = schema.get("minimum")
        maximum = schema.get("maximum")
        if minimum is not None and data < minimum:
            errors.append(f"{path}: value {data} < minimum {minimum}")
        if maximum is not None and data > maximum:
            errors.append(f"{path}: value {data} > maximum {maximum}")

    if expected_type == "object":
        props: dict[str, Any] = schema.get("properties", {})
        for req_key in schema.get("required", []):
            if req_key not in data:
                errors.append(f"{path}: missing required field '{req_key}'")

        if schema.get("additionalProperties") is False:
            extra_keys = sorted(set(data.keys()) - set(props.keys()))
            if extra_keys:
                errors.append(f"{path}: unexpected additional properties {extra_keys}")

        for key, prop_schema in props.items():
            if key in data:
                errors.extend(validate_against_schema(data[key], prop_schema, f"{path}.{key}"))

    if expected_type == "array":
        min_items = schema.get("minItems")
        max_items = schema.get("maxItems")
        if min_items is not None and len(data) < min_items:
            errors.append(f"{path}: array length {len(data)} < minItems {min_items}")
        if max_items is not None and len(data) > max_items:
            errors.append(f"{path}: array length {len(data)} > maxItems {max_items}")
        item_schema = schema.get("items")
        if item_schema:
            for idx, item in enumerate(data):
                errors.extend(validate_against_schema(item, item_schema, f"{path}[{idx}]"))

    return errors


def validate_classification_invariants(data: dict[str, Any]) -> list[str]:
    """Verify domain-level invariants beyond basic JSON schema types."""
    errors: list[str] = []
    seen_themes: set[str] = set()
    for idx, item in enumerate(data.get("theme_classifications", [])):
        theme = item.get("theme")
        if theme in seen_themes:
            errors.append(
                f"$.theme_classifications[{idx}].theme: duplicate theme '{theme}' in same review"
            )
        seen_themes.add(theme)

        sentiment = item.get("sentiment")
        polarity = item.get("polarity", 0.0)
        if sentiment == "positive" and polarity < -0.15:
            errors.append(
                f"$.theme_classifications[{idx}]: sentiment 'positive' conflicts with negative polarity {polarity}"
            )
        elif sentiment == "negative" and polarity > 0.15:
            errors.append(
                f"$.theme_classifications[{idx}]: sentiment 'negative' conflicts with positive polarity {polarity}"
            )
    return errors


def parse_and_validate_with_repair(
    initial_raw: str,
    schema: dict[str, Any],
    repair_caller: Callable[[str, str], str] | None = None,
    max_repair_retries: int = 2,
    extra_validator: Callable[[dict[str, Any]], list[str]] | None = None,
) -> tuple[dict[str, Any], bool, int]:
    """Extract JSON, validate against schema + domain invariants, and auto-repair if needed."""
    current_raw = initial_raw
    attempts = 0
    was_repaired = False

    while True:
        errors: list[str] = []
        parsed: Any = None
        try:
            parsed = extract_json_payload(current_raw)
        except Exception as exc:
            errors.append(f"JSON parsing failed: {exc}")

        if parsed is not None:
            errors.extend(validate_against_schema(parsed, schema))
            if not errors and extra_validator and isinstance(parsed, dict):
                errors.extend(extra_validator(parsed))

        if not errors and isinstance(parsed, dict):
            return parsed, was_repaired, attempts

        if repair_caller is None or attempts >= max_repair_retries:
            raise StructuredOutputError(
                f"Structured output validation failed after {attempts} repair attempt(s): {errors}",
                errors=errors,
            )

        attempts += 1
        was_repaired = True
        repair_sys, repair_usr = build_repair_prompt(current_raw, errors, schema)
        current_raw = repair_caller(repair_sys, repair_usr)
