"""CLI for response-validator using click."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import List, Optional

import click

from response_validator.repair import repair_response
from response_validator.validator import ValidationResult, infer_schema, validate_response


def output_result(result: dict, output_format: str, output_file: Optional[str] = None) -> None:
    """Output result in the specified format."""
    if output_format == "json":
        output = json.dumps(result, indent=2, default=str)
    else:
        # Human-readable format
        lines = []
        if "valid" in result:
            status = "VALID" if result["valid"] else "INVALID"
            lines.append(f"Status: {status}")

            if result.get("errors"):
                lines.append(f"\nErrors ({len(result['errors'])}):")
                for error in result["errors"]:
                    lines.append(f"  - [{error.get('path', '$')}] {error.get('message', 'Unknown error')}")

            if result.get("warnings"):
                lines.append(f"\nWarnings ({len(result['warnings'])}):")
                for warning in result["warnings"]:
                    lines.append(f"  - [{warning.get('path', '$')}] {warning.get('message', 'Unknown warning')}")

        elif "success" in result:
            status = "SUCCESS" if result["success"] else "FAILED"
            lines.append(f"Repair Status: {status}")

            if result.get("repairs_applied"):
                lines.append(f"\nRepairs Applied ({len(result['repairs_applied'])}):")
                for repair in result["repairs_applied"]:
                    lines.append(f"  - {repair}")

            if result.get("validation"):
                val = result["validation"]
                lines.append(f"\nValidation: {'VALID' if val.get('valid') else 'INVALID'}")
                if val.get("errors"):
                    lines.append(f"Remaining Errors ({len(val['errors'])}):")
                    for error in val["errors"]:
                        lines.append(f"  - [{error.get('path', '$')}] {error.get('message', 'Unknown error')}")

        else:
            # Schema output
            output = json.dumps(result, indent=2)
            if output_file:
                Path(output_file).write_text(output)
                click.echo(f"Schema written to {output_file}")
            else:
                click.echo(output)
            return

        output = "\n".join(lines)

    if output_file:
        Path(output_file).write_text(output)
        click.echo(f"Output written to {output_file}")
    else:
        click.echo(output)


@click.group()
@click.version_option(version="0.1.0", prog_name="response-validator")
def cli():
    """Validate LLM outputs against JSON schemas and constraints."""
    pass


@cli.command()
@click.argument("response", type=click.Path(exists=True), required=False)
@click.option(
    "--schema", "-s",
    type=click.Path(exists=True),
    help="JSON Schema file to validate against",
)
@click.option(
    "--stdin", "-i",
    is_flag=True,
    help="Read response from stdin",
)
@click.option(
    "--strict",
    is_flag=True,
    help="Treat warnings as errors",
)
@click.option(
    "--repair", "-r",
    is_flag=True,
    help="Attempt to repair invalid responses",
)
@click.option(
    "--output", "-o",
    type=click.Path(),
    help="Output file (default: stdout)",
)
@click.option(
    "--format", "-f",
    type=click.Choice(["json", "text"]),
    default="text",
    help="Output format (default: text)",
)
def check(
    response: Optional[str],
    schema: Optional[str],
    stdin: bool,
    strict: bool,
    repair: bool,
    output: Optional[str],
    format: str,
):
    """
    Validate a response against a schema.

    RESPONSE is the path to a JSON file containing the response to validate.
    Use --stdin to read from standard input instead.

    Examples:

        response-validator check response.json --schema schema.json

        echo '{"name": "test"}' | response-validator check --stdin --schema schema.json

        response-validator check response.json --schema schema.json --repair
    """
    # Get response data
    if stdin:
        data = sys.stdin.read()
    elif response:
        data = Path(response).read_text()
    else:
        raise click.UsageError("Either RESPONSE file or --stdin is required")

    # Load schema if provided
    schema_dict = None
    if schema:
        schema_dict = json.loads(Path(schema).read_text())

    # Validate or repair
    if repair:
        result = repair_response(data, schema=schema_dict)
        output_result(result.to_dict(), format, output)

        # Exit with appropriate code
        if not result.success:
            sys.exit(1)
    else:
        result = validate_response(data, schema=schema_dict, strict=strict)
        output_result(result.to_dict(), format, output)

        # Exit with appropriate code
        if not result.valid:
            sys.exit(1)


@cli.command()
@click.argument("examples", type=click.Path(exists=True), nargs=-1, required=True)
@click.option(
    "--output", "-o",
    type=click.Path(),
    help="Output file for generated schema (default: stdout)",
)
@click.option(
    "--require-all/--no-require-all",
    default=True,
    help="Make all fields required (default: true)",
)
@click.option(
    "--additional-properties/--no-additional-properties",
    default=True,
    help="Allow additional properties (default: true)",
)
@click.option(
    "--format", "-f",
    type=click.Choice(["json", "text"]),
    default="json",
    help="Output format (default: json)",
)
def infer(
    examples: tuple,
    output: Optional[str],
    require_all: bool,
    additional_properties: bool,
    format: str,
):
    """
    Generate a JSON schema from example responses.

    EXAMPLES are paths to JSON files containing example responses.

    Examples:

        response-validator infer example1.json example2.json -o schema.json

        response-validator infer examples/*.json --no-require-all
    """
    # Load all examples
    example_data = []
    for example_path in examples:
        try:
            data = json.loads(Path(example_path).read_text())
            example_data.append(data)
        except json.JSONDecodeError as e:
            click.echo(f"Warning: Could not parse {example_path}: {e}", err=True)

    if not example_data:
        raise click.UsageError("No valid examples found")

    # Infer schema
    schema = infer_schema(
        example_data,
        require_all_fields=require_all,
        allow_additional_properties=additional_properties,
    )

    # Add schema metadata
    schema["$schema"] = "http://json-schema.org/draft-07/schema#"
    schema["title"] = "Inferred Schema"
    schema["description"] = f"Schema inferred from {len(example_data)} example(s)"

    output_result(schema, format, output)


@cli.command()
@click.argument("responses", type=click.Path(exists=True), nargs=-1, required=True)
@click.option(
    "--schema", "-s",
    type=click.Path(exists=True),
    help="JSON Schema file to validate against",
)
@click.option(
    "--strict",
    is_flag=True,
    help="Treat warnings as errors",
)
@click.option(
    "--repair", "-r",
    is_flag=True,
    help="Attempt to repair invalid responses",
)
@click.option(
    "--output", "-o",
    type=click.Path(),
    help="Output file for results (default: stdout)",
)
@click.option(
    "--format", "-f",
    type=click.Choice(["json", "text"]),
    default="text",
    help="Output format (default: text)",
)
@click.option(
    "--fail-fast",
    is_flag=True,
    help="Stop on first invalid response",
)
@click.option(
    "--summary-only",
    is_flag=True,
    help="Only show summary, not individual results",
)
def batch(
    responses: tuple,
    schema: Optional[str],
    strict: bool,
    repair: bool,
    output: Optional[str],
    format: str,
    fail_fast: bool,
    summary_only: bool,
):
    """
    Validate multiple response files.

    RESPONSES are paths to JSON files to validate.

    Examples:

        response-validator batch *.json --schema schema.json

        response-validator batch responses/*.json -s schema.json --fail-fast

        response-validator batch responses/*.json -s schema.json --summary-only
    """
    # Load schema if provided
    schema_dict = None
    if schema:
        schema_dict = json.loads(Path(schema).read_text())

    results = []
    valid_count = 0
    invalid_count = 0
    repaired_count = 0

    for response_path in responses:
        try:
            data = Path(response_path).read_text()
        except Exception as e:
            results.append({
                "file": str(response_path),
                "valid": False,
                "error": f"Could not read file: {e}",
            })
            invalid_count += 1
            if fail_fast:
                break
            continue

        if repair:
            result = repair_response(data, schema=schema_dict)
            file_result = {
                "file": str(response_path),
                "valid": result.success,
                "repaired": result.success and len(result.repairs_applied) > 0,
                "repairs_applied": result.repairs_applied,
            }
            if result.success:
                if result.repairs_applied:
                    repaired_count += 1
                valid_count += 1
            else:
                invalid_count += 1
                if result.validation:
                    file_result["errors"] = [e.to_dict() for e in result.validation.errors]
        else:
            result = validate_response(data, schema=schema_dict, strict=strict)
            file_result = {
                "file": str(response_path),
                "valid": result.valid,
            }
            if result.valid:
                valid_count += 1
            else:
                invalid_count += 1
                file_result["errors"] = [e.to_dict() for e in result.errors]

            if result.warnings:
                file_result["warnings"] = [w.to_dict() for w in result.warnings]

        results.append(file_result)

        if fail_fast and not file_result["valid"]:
            break

    # Build output
    summary = {
        "total": len(responses),
        "processed": len(results),
        "valid": valid_count,
        "invalid": invalid_count,
    }
    if repair:
        summary["repaired"] = repaired_count

    if format == "json":
        output_data = {
            "summary": summary,
        }
        if not summary_only:
            output_data["results"] = results
        output_text = json.dumps(output_data, indent=2)
    else:
        lines = [
            f"Batch Validation Results",
            f"========================",
            f"Total files: {summary['total']}",
            f"Processed: {summary['processed']}",
            f"Valid: {summary['valid']}",
            f"Invalid: {summary['invalid']}",
        ]
        if repair:
            lines.append(f"Repaired: {summary['repaired']}")

        if not summary_only:
            lines.append("")
            lines.append("Individual Results:")
            for result in results:
                status = "VALID" if result["valid"] else "INVALID"
                if result.get("repaired"):
                    status = "REPAIRED"
                lines.append(f"  [{status}] {result['file']}")
                if result.get("errors") and not result["valid"]:
                    for error in result["errors"][:3]:  # Show first 3 errors
                        lines.append(f"    - {error.get('message', 'Unknown error')}")
                    if len(result.get("errors", [])) > 3:
                        lines.append(f"    ... and {len(result['errors']) - 3} more errors")

        output_text = "\n".join(lines)

    if output:
        Path(output).write_text(output_text)
        click.echo(f"Results written to {output}")
    else:
        click.echo(output_text)

    # Exit with appropriate code
    if invalid_count > 0:
        sys.exit(1)


def main():
    """Main entry point."""
    cli()


if __name__ == "__main__":
    main()
