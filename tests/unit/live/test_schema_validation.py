"""Local schema fixtures prove reuse without skipping argument checks."""

import jsonschema
import pytest

from dodaios.live.schema_validation import MAX_CACHED_SCHEMAS, _compiled, validate_arguments


@pytest.fixture(autouse=True)
def clear_cache():
    _compiled.cache_clear()
    yield
    _compiled.cache_clear()


def test_repeated_schema_compiles_once_but_validates_every_call():
    schema = {"type": "integer", "minimum": 2}
    for _ in range(10):
        validate_arguments(3, schema)
        with pytest.raises(jsonschema.ValidationError):
            validate_arguments(1, schema)
    assert _compiled.cache_info().misses == 1
    assert _compiled.cache_info().hits == 19


def test_in_place_schema_mutation_is_seen_immediately():
    schema = {"type": "integer", "minimum": 2}
    validate_arguments(3, schema)
    schema["minimum"] = 4
    with pytest.raises(jsonschema.ValidationError):
        validate_arguments(3, schema)
    assert _compiled.cache_info().misses == 2


def test_malformed_schema_preserves_schema_error():
    schema = {"type": "nonexistent"}
    with pytest.raises(jsonschema.SchemaError) as baseline:
        jsonschema.validate({}, schema)
    with pytest.raises(jsonschema.SchemaError) as cached:
        validate_arguments({}, schema)
    assert cached.value.message == baseline.value.message
    assert _compiled.cache_info().currsize == 0


def test_cache_is_bounded():
    for minimum in range(MAX_CACHED_SCHEMAS + 10):
        validate_arguments(minimum, {"type": "integer", "minimum": minimum})
    assert _compiled.cache_info().currsize == MAX_CACHED_SCHEMAS


def test_nonfinite_schema_uses_original_validator_and_logs_cache_bypass(caplog):
    schema = {"const": float("inf")}
    jsonschema.validate(float("inf"), schema)
    with caplog.at_level("DEBUG", logger="dodaios.live.schema_validation"):
        validate_arguments(float("inf"), schema)
    assert _compiled.cache_info().currsize == 0
    assert "schema has no lossless JSON encoding" in caplog.text


def test_reference_schema_keeps_original_resolution_lifecycle():
    schema = {"$defs": {"n": {"type": "integer"}}, "$ref": "#/$defs/n"}
    validate_arguments(1, schema)
    with pytest.raises(jsonschema.ValidationError):
        validate_arguments("one", schema)
    assert _compiled.cache_info().currsize == 0


def test_error_selection_matches_original():
    schema = {"anyOf": [{"type": "integer"}, {"type": "array", "items": {"type": "number"}}]}
    with pytest.raises(jsonschema.ValidationError) as baseline:
        jsonschema.validate(["invalid"], schema)
    with pytest.raises(jsonschema.ValidationError) as cached:
        validate_arguments(["invalid"], schema)
    assert cached.value.message == baseline.value.message
    assert list(cached.value.path) == list(baseline.value.path)


@pytest.mark.parametrize(
    "schema,argument",
    [
        ({"const": {1: "x"}}, {1: "x"}),
        ({"enum": [{1: "x"}]}, {1: "x"}),
        ({"const": (1, 2)}, (1, 2)),
    ],
)
def test_non_json_native_const_and_enum_preserve_original_semantics(schema, argument):
    jsonschema.validate(argument, schema)
    validate_arguments(argument, schema)
    assert _compiled.cache_info().currsize == 0
