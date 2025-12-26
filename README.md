# Response Validator

Validate LLM outputs against JSON schemas and constraints. This tool helps ensure that responses from language models conform to expected formats and business rules.

## Features

- **Schema Validation**: Validate responses against JSON Schema (Draft 7)
- **JSONPath Rules**: Define custom validation rules using JSONPath expressions
- **Auto-Repair**: Attempt to fix common LLM response issues (malformed JSON, wrong quotes, etc.)
- **Schema Inference**: Generate schemas from example responses
- **Batch Processing**: Validate multiple files at once
- **Flexible Output**: JSON or human-readable text output

## Installation

```bash
pip install response-validator
```

Or install from source:

```bash
cd response-validator
pip install -e .
```

## CLI Usage

### Check Command

Validate a response against a schema:

```bash
# Basic validation
response-validator check response.json --schema schema.json

# Read from stdin
echo '{"name": "test", "count": 5}' | response-validator check --stdin --schema schema.json

# With repair attempt
response-validator check response.json --schema schema.json --repair

# JSON output
response-validator check response.json --schema schema.json --format json

# Strict mode (warnings become errors)
response-validator check response.json --schema schema.json --strict
```

### Infer Command

Generate a schema from example responses:

```bash
# From multiple examples
response-validator infer example1.json example2.json -o schema.json

# From a directory of examples
response-validator infer examples/*.json -o schema.json

# With options
response-validator infer examples/*.json --no-require-all --no-additional-properties
```

### Batch Command

Validate multiple files:

```bash
# Basic batch validation
response-validator batch responses/*.json --schema schema.json

# With repair
response-validator batch responses/*.json --schema schema.json --repair

# Stop on first failure
response-validator batch responses/*.json --schema schema.json --fail-fast

# Summary only
response-validator batch responses/*.json --schema schema.json --summary-only

# JSON output
response-validator batch responses/*.json --schema schema.json --format json
```

## Python API

### Basic Validation

```python
from response_validator import validate_response, ResponseValidator

# Simple validation
result = validate_response(
    data='{"name": "test", "count": 5}',
    schema={
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "count": {"type": "integer"}
        },
        "required": ["name", "count"]
    }
)

print(result.valid)  # True
print(result.errors)  # []

# Using the validator class
validator = ResponseValidator(schema=my_schema)
result = validator.validate(response_data)
```

### Using Rules

```python
from response_validator import (
    ResponseValidator,
    JSONPathRule,
    RequiredFieldsRule,
    TypeRule,
    RangeRule,
    PatternRule,
    LengthRule,
    RuleSet,
)

# Individual rules
rules = [
    JSONPathRule.exists("$.user.id"),
    JSONPathRule.matches("$.user.email", r"^[\w.-]+@[\w.-]+\.\w+$"),
    TypeRule(path="$.count", expected_type="integer"),
    RangeRule(path="$.score", min_value=0, max_value=100),
    PatternRule(path="$.status", pattern=r"^(pending|active|completed)$"),
    LengthRule(path="$.items", min_length=1, max_length=100),
]

validator = ResponseValidator(schema=my_schema, rules=rules)
result = validator.validate(data)

# Using RuleSet for fluent API
ruleset = RuleSet("user_validation")
ruleset.exists("$.user.id")
ruleset.type_of("$.user.age", "integer")
ruleset.in_range("$.user.age", min_value=0, max_value=150)
ruleset.matches("$.user.email", r"^[\w.-]+@[\w.-]+\.\w+$")
ruleset.length("$.user.name", min_length=1, max_length=100)

validator = ResponseValidator(rules=[ruleset])
```

### Schema Inference

```python
from response_validator import infer_schema

examples = [
    {"name": "Alice", "age": 30, "active": True},
    {"name": "Bob", "age": 25, "active": False, "score": 95},
]

schema = infer_schema(
    examples,
    require_all_fields=True,
    allow_additional_properties=False
)
```

### Response Repair

```python
from response_validator import repair_response, ResponseRepairer

# Fix common issues
broken_json = """
```json
{name: 'test', count: 5,}
```
"""

result = repair_response(broken_json, schema=my_schema)
if result.success:
    print("Repaired data:", result.repaired)
    print("Repairs applied:", result.repairs_applied)
else:
    print("Could not repair:", result.validation.errors)

# Using the repairer class
repairer = ResponseRepairer(schema=my_schema, max_attempts=5)
result = repairer.repair(broken_json)
```

## Repair Capabilities

The repair module can fix these common issues:

- **Markdown code blocks**: Extracts JSON from ```json...``` blocks
- **Trailing commas**: Removes invalid trailing commas
- **Single quotes**: Converts Python-style single quotes to double quotes
- **Unquoted keys**: Adds quotes to bare object keys
- **Python booleans**: Converts `True`/`False` to `true`/`false`
- **Python None**: Converts `None` to `null`
- **Comments**: Strips JavaScript-style comments
- **Missing braces**: Adds missing opening/closing braces
- **Invalid escapes**: Fixes certain invalid escape sequences

## Rule Types

### JSONPathRule

Validates values at JSONPath locations with various conditions:

- `exists`: Path must exist
- `not_exists`: Path must not exist
- `equals`: Value must equal expected
- `matches`: Value must match regex
- `predicate`: Custom validation function

### RequiredFieldsRule

Checks that specified fields exist at a path:

```python
RequiredFieldsRule(fields=["id", "name", "email"], path="$.user")
```

### TypeRule

Validates value types:

```python
TypeRule(path="$.count", expected_type="integer", allow_null=True)
```

Supported types: `string`, `integer`, `number`, `boolean`, `array`, `object`, `null`

### RangeRule

Validates numeric ranges:

```python
RangeRule(path="$.score", min_value=0, max_value=100, exclusive_max=True)
```

### PatternRule

Validates strings against regex patterns:

```python
PatternRule(path="$.email", pattern=r"^[\w.-]+@[\w.-]+\.\w+$")
```

### LengthRule

Validates string/array lengths:

```python
LengthRule(path="$.items", min_length=1, max_length=50)
```

## Exit Codes

- `0`: Validation passed (or repair succeeded)
- `1`: Validation failed (or repair failed)

## License

MIT
