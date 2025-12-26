"""JSONPath-based validation rules."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from jsonpath_ng import parse as parse_jsonpath
from jsonpath_ng.exceptions import JsonPathParserError

from response_validator.validator import ValidationError


class Rule(ABC):
    """Base class for validation rules."""

    name: str = "base_rule"

    @abstractmethod
    def validate(self, data: Any) -> Tuple[List[ValidationError], List[ValidationError]]:
        """
        Validate data against this rule.

        Returns:
            Tuple of (errors, warnings)
        """
        pass


@dataclass
class JSONPathRule(Rule):
    """
    Rule that validates values at a JSONPath location.

    Supports conditions like:
    - exists: path must exist
    - not_exists: path must not exist
    - equals: value must equal expected
    - matches: value must match regex pattern
    - predicate: custom function that returns bool
    """

    path: str
    condition: str = "exists"
    expected: Any = None
    message: Optional[str] = None
    is_warning: bool = False
    name: str = "jsonpath_rule"

    _predicate: Optional[Callable[[Any], bool]] = field(default=None, repr=False)

    def __post_init__(self):
        try:
            self._jsonpath = parse_jsonpath(self.path)
        except JsonPathParserError as e:
            raise ValueError(f"Invalid JSONPath '{self.path}': {e}")

    def validate(self, data: Any) -> Tuple[List[ValidationError], List[ValidationError]]:
        """Validate data against this JSONPath rule."""
        errors: List[ValidationError] = []
        warnings: List[ValidationError] = []

        matches = self._jsonpath.find(data)
        values = [m.value for m in matches]
        paths = [str(m.full_path) for m in matches]

        error_list = warnings if self.is_warning else errors

        if self.condition == "exists":
            if not matches:
                error_list.append(
                    ValidationError(
                        path=self.path,
                        message=self.message or f"Required path '{self.path}' not found",
                        rule_name=self.name,
                    )
                )

        elif self.condition == "not_exists":
            if matches:
                error_list.append(
                    ValidationError(
                        path=self.path,
                        message=self.message or f"Path '{self.path}' should not exist",
                        value=values[0] if values else None,
                        rule_name=self.name,
                    )
                )

        elif self.condition == "equals":
            if not matches:
                error_list.append(
                    ValidationError(
                        path=self.path,
                        message=self.message or f"Path '{self.path}' not found",
                        rule_name=self.name,
                    )
                )
            else:
                for path_str, value in zip(paths, values):
                    if value != self.expected:
                        error_list.append(
                            ValidationError(
                                path=path_str,
                                message=self.message
                                or f"Expected {self.expected!r}, got {value!r}",
                                value=value,
                                rule_name=self.name,
                            )
                        )

        elif self.condition == "matches":
            if not matches:
                error_list.append(
                    ValidationError(
                        path=self.path,
                        message=self.message or f"Path '{self.path}' not found",
                        rule_name=self.name,
                    )
                )
            else:
                pattern = re.compile(self.expected) if isinstance(self.expected, str) else self.expected
                for path_str, value in zip(paths, values):
                    if not isinstance(value, str) or not pattern.match(value):
                        error_list.append(
                            ValidationError(
                                path=path_str,
                                message=self.message
                                or f"Value '{value}' does not match pattern '{self.expected}'",
                                value=value,
                                rule_name=self.name,
                            )
                        )

        elif self.condition == "predicate":
            if self._predicate is None:
                raise ValueError("Predicate condition requires a predicate function")
            if not matches:
                error_list.append(
                    ValidationError(
                        path=self.path,
                        message=self.message or f"Path '{self.path}' not found",
                        rule_name=self.name,
                    )
                )
            else:
                for path_str, value in zip(paths, values):
                    if not self._predicate(value):
                        error_list.append(
                            ValidationError(
                                path=path_str,
                                message=self.message or f"Value failed predicate check",
                                value=value,
                                rule_name=self.name,
                            )
                        )

        return errors, warnings

    @classmethod
    def exists(cls, path: str, message: Optional[str] = None, **kwargs) -> "JSONPathRule":
        """Create an 'exists' rule."""
        return cls(path=path, condition="exists", message=message, **kwargs)

    @classmethod
    def equals(
        cls, path: str, expected: Any, message: Optional[str] = None, **kwargs
    ) -> "JSONPathRule":
        """Create an 'equals' rule."""
        return cls(path=path, condition="equals", expected=expected, message=message, **kwargs)

    @classmethod
    def matches(
        cls, path: str, pattern: str, message: Optional[str] = None, **kwargs
    ) -> "JSONPathRule":
        """Create a 'matches' rule."""
        return cls(path=path, condition="matches", expected=pattern, message=message, **kwargs)

    @classmethod
    def predicate(
        cls,
        path: str,
        pred: Callable[[Any], bool],
        message: Optional[str] = None,
        **kwargs,
    ) -> "JSONPathRule":
        """Create a 'predicate' rule."""
        rule = cls(path=path, condition="predicate", message=message, **kwargs)
        rule._predicate = pred
        return rule


@dataclass
class RequiredFieldsRule(Rule):
    """Rule that checks for required fields at a path."""

    fields: List[str]
    path: str = "$"
    message: Optional[str] = None
    name: str = "required_fields"

    def __post_init__(self):
        try:
            self._jsonpath = parse_jsonpath(self.path)
        except JsonPathParserError as e:
            raise ValueError(f"Invalid JSONPath '{self.path}': {e}")

    def validate(self, data: Any) -> Tuple[List[ValidationError], List[ValidationError]]:
        """Validate that all required fields exist."""
        errors: List[ValidationError] = []

        matches = self._jsonpath.find(data)
        if not matches:
            errors.append(
                ValidationError(
                    path=self.path,
                    message=f"Path '{self.path}' not found",
                    rule_name=self.name,
                )
            )
            return errors, []

        for match in matches:
            obj = match.value
            if not isinstance(obj, dict):
                continue

            path_str = str(match.full_path)
            for field in self.fields:
                if field not in obj:
                    errors.append(
                        ValidationError(
                            path=f"{path_str}.{field}",
                            message=self.message or f"Required field '{field}' is missing",
                            rule_name=self.name,
                        )
                    )

        return errors, []


@dataclass
class TypeRule(Rule):
    """Rule that validates value types at a path."""

    path: str
    expected_type: Union[type, Tuple[type, ...], str]
    allow_null: bool = False
    message: Optional[str] = None
    name: str = "type_rule"

    def __post_init__(self):
        try:
            self._jsonpath = parse_jsonpath(self.path)
        except JsonPathParserError as e:
            raise ValueError(f"Invalid JSONPath '{self.path}': {e}")

        # Convert string type names to actual types
        type_map = {
            "string": str,
            "str": str,
            "integer": int,
            "int": int,
            "number": (int, float),
            "float": float,
            "boolean": bool,
            "bool": bool,
            "array": list,
            "list": list,
            "object": dict,
            "dict": dict,
            "null": type(None),
        }

        if isinstance(self.expected_type, str):
            self.expected_type = type_map.get(self.expected_type.lower(), str)

    def validate(self, data: Any) -> Tuple[List[ValidationError], List[ValidationError]]:
        """Validate that values match expected type."""
        errors: List[ValidationError] = []

        matches = self._jsonpath.find(data)
        for match in matches:
            value = match.value
            path_str = str(match.full_path)

            if value is None and self.allow_null:
                continue

            if not isinstance(value, self.expected_type):
                expected_name = (
                    self.expected_type.__name__
                    if isinstance(self.expected_type, type)
                    else str(self.expected_type)
                )
                errors.append(
                    ValidationError(
                        path=path_str,
                        message=self.message
                        or f"Expected type {expected_name}, got {type(value).__name__}",
                        value=value,
                        rule_name=self.name,
                    )
                )

        return errors, []


@dataclass
class RangeRule(Rule):
    """Rule that validates numeric values are within a range."""

    path: str
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    exclusive_min: bool = False
    exclusive_max: bool = False
    message: Optional[str] = None
    name: str = "range_rule"

    def __post_init__(self):
        try:
            self._jsonpath = parse_jsonpath(self.path)
        except JsonPathParserError as e:
            raise ValueError(f"Invalid JSONPath '{self.path}': {e}")

    def validate(self, data: Any) -> Tuple[List[ValidationError], List[ValidationError]]:
        """Validate that numeric values are within range."""
        errors: List[ValidationError] = []

        matches = self._jsonpath.find(data)
        for match in matches:
            value = match.value
            path_str = str(match.full_path)

            if not isinstance(value, (int, float)):
                continue

            if self.min_value is not None:
                if self.exclusive_min:
                    if value <= self.min_value:
                        errors.append(
                            ValidationError(
                                path=path_str,
                                message=self.message
                                or f"Value {value} must be greater than {self.min_value}",
                                value=value,
                                rule_name=self.name,
                            )
                        )
                else:
                    if value < self.min_value:
                        errors.append(
                            ValidationError(
                                path=path_str,
                                message=self.message
                                or f"Value {value} must be at least {self.min_value}",
                                value=value,
                                rule_name=self.name,
                            )
                        )

            if self.max_value is not None:
                if self.exclusive_max:
                    if value >= self.max_value:
                        errors.append(
                            ValidationError(
                                path=path_str,
                                message=self.message
                                or f"Value {value} must be less than {self.max_value}",
                                value=value,
                                rule_name=self.name,
                            )
                        )
                else:
                    if value > self.max_value:
                        errors.append(
                            ValidationError(
                                path=path_str,
                                message=self.message
                                or f"Value {value} must be at most {self.max_value}",
                                value=value,
                                rule_name=self.name,
                            )
                        )

        return errors, []


@dataclass
class PatternRule(Rule):
    """Rule that validates string values match a regex pattern."""

    path: str
    pattern: str
    flags: int = 0
    message: Optional[str] = None
    name: str = "pattern_rule"

    def __post_init__(self):
        try:
            self._jsonpath = parse_jsonpath(self.path)
        except JsonPathParserError as e:
            raise ValueError(f"Invalid JSONPath '{self.path}': {e}")

        self._regex = re.compile(self.pattern, self.flags)

    def validate(self, data: Any) -> Tuple[List[ValidationError], List[ValidationError]]:
        """Validate that string values match pattern."""
        errors: List[ValidationError] = []

        matches = self._jsonpath.find(data)
        for match in matches:
            value = match.value
            path_str = str(match.full_path)

            if not isinstance(value, str):
                continue

            if not self._regex.search(value):
                errors.append(
                    ValidationError(
                        path=path_str,
                        message=self.message
                        or f"Value '{value}' does not match pattern '{self.pattern}'",
                        value=value,
                        rule_name=self.name,
                    )
                )

        return errors, []


@dataclass
class LengthRule(Rule):
    """Rule that validates length of strings or arrays."""

    path: str
    min_length: Optional[int] = None
    max_length: Optional[int] = None
    message: Optional[str] = None
    name: str = "length_rule"

    def __post_init__(self):
        try:
            self._jsonpath = parse_jsonpath(self.path)
        except JsonPathParserError as e:
            raise ValueError(f"Invalid JSONPath '{self.path}': {e}")

    def validate(self, data: Any) -> Tuple[List[ValidationError], List[ValidationError]]:
        """Validate length of strings or arrays."""
        errors: List[ValidationError] = []

        matches = self._jsonpath.find(data)
        for match in matches:
            value = match.value
            path_str = str(match.full_path)

            if not isinstance(value, (str, list)):
                continue

            length = len(value)
            type_name = "string" if isinstance(value, str) else "array"

            if self.min_length is not None and length < self.min_length:
                errors.append(
                    ValidationError(
                        path=path_str,
                        message=self.message
                        or f"{type_name.capitalize()} length {length} is less than minimum {self.min_length}",
                        value=value,
                        rule_name=self.name,
                    )
                )

            if self.max_length is not None and length > self.max_length:
                errors.append(
                    ValidationError(
                        path=path_str,
                        message=self.message
                        or f"{type_name.capitalize()} length {length} exceeds maximum {self.max_length}",
                        value=value,
                        rule_name=self.name,
                    )
                )

        return errors, []


class RuleSet:
    """Collection of rules that can be applied together."""

    def __init__(self, name: str = "ruleset"):
        self.name = name
        self.rules: List[Rule] = []

    def add(self, rule: Rule) -> "RuleSet":
        """Add a rule to the set."""
        self.rules.append(rule)
        return self

    def require(self, path: str, *fields: str) -> "RuleSet":
        """Add a required fields rule."""
        self.rules.append(RequiredFieldsRule(fields=list(fields), path=path))
        return self

    def exists(self, path: str, message: Optional[str] = None) -> "RuleSet":
        """Add an exists rule."""
        self.rules.append(JSONPathRule.exists(path, message))
        return self

    def type_of(
        self, path: str, expected_type: Union[type, str], allow_null: bool = False
    ) -> "RuleSet":
        """Add a type rule."""
        self.rules.append(TypeRule(path=path, expected_type=expected_type, allow_null=allow_null))
        return self

    def in_range(
        self,
        path: str,
        min_value: Optional[float] = None,
        max_value: Optional[float] = None,
    ) -> "RuleSet":
        """Add a range rule."""
        self.rules.append(RangeRule(path=path, min_value=min_value, max_value=max_value))
        return self

    def matches(self, path: str, pattern: str, message: Optional[str] = None) -> "RuleSet":
        """Add a pattern rule."""
        self.rules.append(PatternRule(path=path, pattern=pattern, message=message))
        return self

    def length(
        self,
        path: str,
        min_length: Optional[int] = None,
        max_length: Optional[int] = None,
    ) -> "RuleSet":
        """Add a length rule."""
        self.rules.append(LengthRule(path=path, min_length=min_length, max_length=max_length))
        return self

    def validate(self, data: Any) -> Tuple[List[ValidationError], List[ValidationError]]:
        """Validate data against all rules."""
        all_errors: List[ValidationError] = []
        all_warnings: List[ValidationError] = []

        for rule in self.rules:
            errors, warnings = rule.validate(data)
            all_errors.extend(errors)
            all_warnings.extend(warnings)

        return all_errors, all_warnings
