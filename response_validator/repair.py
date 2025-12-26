"""Attempt to fix common LLM response issues."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from response_validator.validator import ValidationResult, validate_response


@dataclass
class RepairResult:
    """Result of a repair operation."""

    success: bool
    original: Any
    repaired: Any
    repairs_applied: List[str] = field(default_factory=list)
    validation: Optional[ValidationResult] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "success": self.success,
            "repairs_applied": self.repairs_applied,
            "validation": self.validation.to_dict() if self.validation else None,
        }


class ResponseRepairer:
    """Attempts to repair common issues in LLM responses."""

    def __init__(
        self,
        schema: Optional[Dict[str, Any]] = None,
        rules: Optional[List[Any]] = None,
        max_attempts: int = 3,
    ):
        """
        Initialize the repairer.

        Args:
            schema: JSON Schema for validation after repair
            rules: Additional validation rules
            max_attempts: Maximum repair attempts before giving up
        """
        self.schema = schema
        self.rules = rules or []
        self.max_attempts = max_attempts
        self._repair_functions: List[Tuple[str, Callable[[Any], Tuple[Any, bool]]]] = [
            ("extract_json_from_markdown", self._extract_json_from_markdown),
            ("fix_trailing_commas", self._fix_trailing_commas),
            ("fix_single_quotes", self._fix_single_quotes),
            ("fix_unquoted_keys", self._fix_unquoted_keys),
            ("fix_missing_quotes", self._fix_missing_quotes),
            ("fix_boolean_literals", self._fix_boolean_literals),
            ("fix_null_literals", self._fix_null_literals),
            ("fix_escape_sequences", self._fix_escape_sequences),
            ("strip_comments", self._strip_comments),
            ("add_missing_braces", self._add_missing_braces),
        ]

    def repair(self, data: Any) -> RepairResult:
        """
        Attempt to repair data to pass validation.

        Args:
            data: The data to repair (string or parsed JSON)

        Returns:
            RepairResult with repair status and fixed data
        """
        original = data
        repairs_applied: List[str] = []
        current = data

        # First, try to parse if it's a string
        if isinstance(current, str):
            # Try direct parse first
            try:
                current = json.loads(current)
            except json.JSONDecodeError:
                # Apply string repairs
                for name, repair_func in self._repair_functions:
                    try:
                        repaired, applied = repair_func(current)
                        if applied:
                            repairs_applied.append(name)
                            current = repaired
                            # Try parsing after each repair
                            try:
                                current = json.loads(current)
                                break
                            except json.JSONDecodeError:
                                continue
                    except Exception:
                        continue

        # If still a string, we couldn't parse it
        if isinstance(current, str):
            return RepairResult(
                success=False,
                original=original,
                repaired=current,
                repairs_applied=repairs_applied,
                validation=ValidationResult(
                    valid=False,
                    errors=[],
                ),
            )

        # Now validate and try schema-based repairs
        validation = validate_response(current, self.schema, self.rules)

        if validation.valid:
            return RepairResult(
                success=True,
                original=original,
                repaired=current,
                repairs_applied=repairs_applied,
                validation=validation,
            )

        # Try to fix based on validation errors
        for attempt in range(self.max_attempts):
            current, fixed = self._fix_validation_errors(current, validation)
            if fixed:
                repairs_applied.append(f"schema_fix_attempt_{attempt + 1}")

            validation = validate_response(current, self.schema, self.rules)
            if validation.valid:
                return RepairResult(
                    success=True,
                    original=original,
                    repaired=current,
                    repairs_applied=repairs_applied,
                    validation=validation,
                )

        return RepairResult(
            success=False,
            original=original,
            repaired=current,
            repairs_applied=repairs_applied,
            validation=validation,
        )

    def _extract_json_from_markdown(self, text: str) -> Tuple[str, bool]:
        """Extract JSON from markdown code blocks."""
        # Try to find JSON in code blocks
        patterns = [
            r"```json\s*([\s\S]*?)\s*```",
            r"```\s*([\s\S]*?)\s*```",
            r"`([\s\S]*?)`",
        ]

        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                extracted = match.group(1).strip()
                # Verify it looks like JSON
                if extracted.startswith(("{", "[")) or extracted in ("true", "false", "null"):
                    return extracted, True

        # Try to find JSON object or array directly
        for start, end in [("{", "}"), ("[", "]")]:
            first = text.find(start)
            if first != -1:
                # Find matching bracket
                depth = 0
                for i, c in enumerate(text[first:]):
                    if c == start:
                        depth += 1
                    elif c == end:
                        depth -= 1
                        if depth == 0:
                            return text[first : first + i + 1], True
                break

        return text, False

    def _fix_trailing_commas(self, text: str) -> Tuple[str, bool]:
        """Remove trailing commas before closing brackets."""
        original = text
        # Remove trailing commas before } or ]
        text = re.sub(r",\s*([}\]])", r"\1", text)
        return text, text != original

    def _fix_single_quotes(self, text: str) -> Tuple[str, bool]:
        """Replace single quotes with double quotes."""
        original = text
        # Simple replacement - may not handle all edge cases
        in_string = False
        result = []
        i = 0
        while i < len(text):
            c = text[i]
            if c == "\\" and i + 1 < len(text):
                result.append(c)
                result.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_string = not in_string
                result.append(c)
            elif c == "'" and not in_string:
                result.append('"')
            else:
                result.append(c)
            i += 1
        text = "".join(result)
        return text, text != original

    def _fix_unquoted_keys(self, text: str) -> Tuple[str, bool]:
        """Add quotes to unquoted object keys."""
        original = text
        # Match unquoted keys (word characters followed by :)
        text = re.sub(r"(?<=[{,\s])(\w+)\s*:", r'"\1":', text)
        return text, text != original

    def _fix_missing_quotes(self, text: str) -> Tuple[str, bool]:
        """Fix common missing quote issues."""
        original = text
        # Fix unquoted string values (simple cases)
        # This is tricky and might break valid JSON, so we're conservative
        text = re.sub(r':\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*([,}\]])', r': "\1"\2', text)
        return text, text != original

    def _fix_boolean_literals(self, text: str) -> Tuple[str, bool]:
        """Fix Python-style boolean literals (True/False -> true/false)."""
        original = text
        text = re.sub(r"\bTrue\b", "true", text)
        text = re.sub(r"\bFalse\b", "false", text)
        return text, text != original

    def _fix_null_literals(self, text: str) -> Tuple[str, bool]:
        """Fix Python-style None literal (None -> null)."""
        original = text
        text = re.sub(r"\bNone\b", "null", text)
        return text, text != original

    def _fix_escape_sequences(self, text: str) -> Tuple[str, bool]:
        """Fix invalid escape sequences."""
        original = text
        # Fix common invalid escapes
        invalid_escapes = [
            (r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16))),
        ]
        for pattern, replacement in invalid_escapes:
            text = re.sub(pattern, replacement, text)
        return text, text != original

    def _strip_comments(self, text: str) -> Tuple[str, bool]:
        """Remove JavaScript-style comments from JSON."""
        original = text
        # Remove single-line comments
        text = re.sub(r"//[^\n]*", "", text)
        # Remove multi-line comments
        text = re.sub(r"/\*[\s\S]*?\*/", "", text)
        return text, text != original

    def _add_missing_braces(self, text: str) -> Tuple[str, bool]:
        """Add missing opening/closing braces."""
        original = text.strip()
        text = original

        # Count braces
        open_braces = text.count("{") - text.count("}")
        open_brackets = text.count("[") - text.count("]")

        if open_braces > 0:
            text = text + "}" * open_braces
        elif open_braces < 0:
            text = "{" * abs(open_braces) + text

        if open_brackets > 0:
            text = text + "]" * open_brackets
        elif open_brackets < 0:
            text = "[" * abs(open_brackets) + text

        return text, text != original

    def _fix_validation_errors(
        self, data: Any, validation: ValidationResult
    ) -> Tuple[Any, bool]:
        """Attempt to fix data based on validation errors."""
        if not validation.errors:
            return data, False

        fixed = False
        result = data

        for error in validation.errors:
            # Try to fix based on error type
            if "required" in error.message.lower():
                # Try to add missing required field with default value
                result, was_fixed = self._add_missing_field(result, error)
                fixed = fixed or was_fixed

            elif "type" in error.message.lower():
                # Try to coerce type
                result, was_fixed = self._coerce_type(result, error)
                fixed = fixed or was_fixed

        return result, fixed

    def _add_missing_field(self, data: Any, error: Any) -> Tuple[Any, bool]:
        """Try to add a missing required field with a default value."""
        # Extract field name from error
        match = re.search(r"'([^']+)' is a required property", error.message)
        if not match:
            return data, False

        field_name = match.group(1)

        # Navigate to the parent object and add the field
        if isinstance(data, dict) and error.path == "$":
            data[field_name] = self._get_default_value(field_name)
            return data, True

        return data, False

    def _coerce_type(self, data: Any, error: Any) -> Tuple[Any, bool]:
        """Try to coerce a value to the expected type."""
        # This is a simple implementation - in practice you'd want to
        # navigate to the path and coerce the specific value
        return data, False

    def _get_default_value(self, field_name: str) -> Any:
        """Get a sensible default value for a field."""
        # Try to infer from field name
        lower_name = field_name.lower()
        if any(x in lower_name for x in ["count", "num", "total", "id"]):
            return 0
        if any(x in lower_name for x in ["is_", "has_", "can_", "should_", "enabled"]):
            return False
        if any(x in lower_name for x in ["list", "items", "array"]):
            return []
        if any(x in lower_name for x in ["config", "options", "settings", "data"]):
            return {}
        return ""


def repair_response(
    data: Any,
    schema: Optional[Dict[str, Any]] = None,
    rules: Optional[List[Any]] = None,
    max_attempts: int = 3,
) -> RepairResult:
    """
    Convenience function to repair a response.

    Args:
        data: The data to repair
        schema: JSON Schema for validation
        rules: Additional validation rules
        max_attempts: Maximum repair attempts

    Returns:
        RepairResult with repair status and fixed data
    """
    repairer = ResponseRepairer(schema=schema, rules=rules, max_attempts=max_attempts)
    return repairer.repair(data)
