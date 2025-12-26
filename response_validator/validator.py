"""Core validation logic using jsonschema."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Type, Union

import jsonschema
from jsonschema import Draft7Validator, ValidationError as JsonSchemaError
from jsonschema.validators import validator_for


@dataclass
class ValidationError:
    """Represents a single validation error."""

    path: str
    message: str
    value: Any = None
    schema_path: Optional[str] = None
    rule_name: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "path": self.path,
            "message": self.message,
            "value": self.value,
            "schema_path": self.schema_path,
            "rule_name": self.rule_name,
        }


@dataclass
class ValidationResult:
    """Result of a validation operation."""

    valid: bool
    errors: List[ValidationError] = field(default_factory=list)
    warnings: List[ValidationError] = field(default_factory=list)
    data: Any = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary representation."""
        return {
            "valid": self.valid,
            "errors": [e.to_dict() for e in self.errors],
            "warnings": [w.to_dict() for w in self.warnings],
        }

    def __bool__(self) -> bool:
        """Allow using result in boolean context."""
        return self.valid


class ResponseValidator:
    """Validates LLM responses against JSON schemas and rules."""

    def __init__(
        self,
        schema: Optional[Dict[str, Any]] = None,
        rules: Optional[List[Any]] = None,
        strict: bool = False,
    ):
        """
        Initialize the validator.

        Args:
            schema: JSON Schema to validate against
            rules: Additional validation rules
            strict: If True, treat warnings as errors
        """
        self.schema = schema
        self.rules = rules or []
        self.strict = strict
        self._validator: Optional[Draft7Validator] = None

        if schema:
            self._setup_validator(schema)

    def _setup_validator(self, schema: Dict[str, Any]) -> None:
        """Set up the JSON Schema validator."""
        validator_cls = validator_for(schema)
        validator_cls.check_schema(schema)
        self._validator = validator_cls(schema)

    def validate(
        self,
        data: Any,
        schema: Optional[Dict[str, Any]] = None,
    ) -> ValidationResult:
        """
        Validate data against schema and rules.

        Args:
            data: The data to validate (can be string or parsed JSON)
            schema: Optional schema override

        Returns:
            ValidationResult with validation status and any errors
        """
        errors: List[ValidationError] = []
        warnings: List[ValidationError] = []

        # Parse JSON string if needed
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except json.JSONDecodeError as e:
                return ValidationResult(
                    valid=False,
                    errors=[
                        ValidationError(
                            path="$",
                            message=f"Invalid JSON: {e}",
                            value=data[:100] if len(data) > 100 else data,
                        )
                    ],
                    data=None,
                )

        # Use provided schema or instance schema
        active_schema = schema or self.schema
        if active_schema:
            if schema and schema != self.schema:
                self._setup_validator(schema)
            errors.extend(self._validate_schema(data))

        # Apply additional rules
        for rule in self.rules:
            rule_errors, rule_warnings = rule.validate(data)
            errors.extend(rule_errors)
            warnings.extend(rule_warnings)

        # In strict mode, warnings become errors
        if self.strict:
            errors.extend(warnings)
            warnings = []

        return ValidationResult(
            valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            data=data,
        )

    def _validate_schema(self, data: Any) -> List[ValidationError]:
        """Validate data against the JSON schema."""
        if not self._validator:
            return []

        errors = []
        for error in self._validator.iter_errors(data):
            path = "$." + ".".join(str(p) for p in error.absolute_path) if error.absolute_path else "$"
            schema_path = ".".join(str(p) for p in error.schema_path)

            errors.append(
                ValidationError(
                    path=path,
                    message=error.message,
                    value=error.instance,
                    schema_path=schema_path,
                )
            )

        return errors

    def add_rule(self, rule: Any) -> "ResponseValidator":
        """Add a validation rule."""
        self.rules.append(rule)
        return self

    def set_schema(self, schema: Dict[str, Any]) -> "ResponseValidator":
        """Set or update the schema."""
        self.schema = schema
        self._setup_validator(schema)
        return self


def validate_response(
    data: Any,
    schema: Optional[Dict[str, Any]] = None,
    rules: Optional[List[Any]] = None,
    strict: bool = False,
) -> ValidationResult:
    """
    Convenience function to validate a response.

    Args:
        data: The data to validate
        schema: JSON Schema to validate against
        rules: Additional validation rules
        strict: If True, treat warnings as errors

    Returns:
        ValidationResult with validation status and any errors
    """
    validator = ResponseValidator(schema=schema, rules=rules, strict=strict)
    return validator.validate(data)


def infer_schema(
    examples: List[Any],
    require_all_fields: bool = True,
    allow_additional_properties: bool = True,
) -> Dict[str, Any]:
    """
    Infer a JSON schema from example responses.

    Args:
        examples: List of example data to infer schema from
        require_all_fields: If True, all fields found become required
        allow_additional_properties: If True, allow extra properties

    Returns:
        Inferred JSON Schema
    """
    if not examples:
        return {"type": "object"}

    # Parse any JSON strings
    parsed_examples = []
    for ex in examples:
        if isinstance(ex, str):
            try:
                parsed_examples.append(json.loads(ex))
            except json.JSONDecodeError:
                continue
        else:
            parsed_examples.append(ex)

    if not parsed_examples:
        return {"type": "object"}

    # Infer schema from first example, then merge with others
    schema = _infer_type_schema(parsed_examples[0])

    for example in parsed_examples[1:]:
        schema = _merge_schemas(schema, _infer_type_schema(example))

    # Handle required fields
    if isinstance(schema.get("type"), str) and schema["type"] == "object":
        if require_all_fields and "properties" in schema:
            schema["required"] = list(schema["properties"].keys())
        schema["additionalProperties"] = allow_additional_properties

    return schema


def _infer_type_schema(value: Any) -> Dict[str, Any]:
    """Infer schema for a single value."""
    if value is None:
        return {"type": "null"}
    elif isinstance(value, bool):
        return {"type": "boolean"}
    elif isinstance(value, int):
        return {"type": "integer"}
    elif isinstance(value, float):
        return {"type": "number"}
    elif isinstance(value, str):
        return {"type": "string"}
    elif isinstance(value, list):
        if not value:
            return {"type": "array", "items": {}}
        # Infer item schema from all items
        item_schema = _infer_type_schema(value[0])
        for item in value[1:]:
            item_schema = _merge_schemas(item_schema, _infer_type_schema(item))
        return {"type": "array", "items": item_schema}
    elif isinstance(value, dict):
        properties = {}
        for k, v in value.items():
            properties[k] = _infer_type_schema(v)
        return {
            "type": "object",
            "properties": properties,
        }
    else:
        return {}


def _merge_schemas(schema1: Dict[str, Any], schema2: Dict[str, Any]) -> Dict[str, Any]:
    """Merge two schemas, creating unions where they differ."""
    if not schema1:
        return schema2
    if not schema2:
        return schema1

    type1 = schema1.get("type")
    type2 = schema2.get("type")

    # Same type, merge properties if object
    if type1 == type2:
        if type1 == "object":
            props1 = schema1.get("properties", {})
            props2 = schema2.get("properties", {})
            merged_props = {**props1}
            for k, v in props2.items():
                if k in merged_props:
                    merged_props[k] = _merge_schemas(merged_props[k], v)
                else:
                    merged_props[k] = v
            return {"type": "object", "properties": merged_props}
        elif type1 == "array":
            items1 = schema1.get("items", {})
            items2 = schema2.get("items", {})
            return {"type": "array", "items": _merge_schemas(items1, items2)}
        else:
            return schema1

    # Different types, create anyOf
    types = []
    if isinstance(type1, list):
        types.extend(type1)
    else:
        types.append(type1)
    if isinstance(type2, list):
        types.extend(type2)
    else:
        types.append(type2)

    unique_types = list(set(types))
    if len(unique_types) == 1:
        return {"type": unique_types[0]}
    return {"type": unique_types}
