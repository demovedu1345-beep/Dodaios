"""Bounded schema compilation reuse; authorization and argument checks stay live."""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from typing import Any

MAX_CACHED_SCHEMAS = 128
MAX_SCHEMA_CHARS = 64 * 1024
log = logging.getLogger(__name__)


@lru_cache(maxsize=MAX_CACHED_SCHEMAS)
def _compiled(schema_json: str) -> Any:
    from jsonschema.validators import validator_for

    schema = json.loads(schema_json)
    validator = validator_for(schema)
    validator.check_schema(schema)
    return validator(schema)


def _has_reference(value: Any) -> bool:
    if isinstance(value, dict):
        return any(
            key in {"$ref", "$dynamicRef", "$recursiveRef"} or _has_reference(child)
            for key, child in value.items()
        )
    return isinstance(value, list) and any(_has_reference(child) for child in value)


def _json_native(value: Any) -> bool:
    """Roundtripping must preserve const/enum values and custom Python types."""
    if type(value) is dict:
        return all(type(key) is str and _json_native(child) for key, child in value.items())
    if type(value) is list:
        return all(_json_native(child) for child in value)
    return value is None or type(value) in {str, int, float, bool}


def validate_arguments(arguments: Any, schema: Any) -> None:
    """Match jsonschema.validate error selection while checking each fresh input.

    Reference schemas keep the original resolution lifecycle. Unserializable and
    unusually large schemas use the original validator without retaining data.
    Schema content, including in-place changes, is the cache identity.
    """
    import jsonschema

    if not _json_native(schema):
        jsonschema.validate(arguments, schema)
        return
    try:
        encoded = json.dumps(schema, allow_nan=False)
    except (TypeError, ValueError):
        log.debug("Voice schema cache bypassed: schema has no lossless JSON encoding")
        jsonschema.validate(arguments, schema)
        return
    if len(encoded) > MAX_SCHEMA_CHARS or _has_reference(schema):
        jsonschema.validate(arguments, schema)
        return
    validator = _compiled(encoded)
    error = jsonschema.exceptions.best_match(validator.iter_errors(arguments))
    if error is not None:
        raise error
