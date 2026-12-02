from copy import deepcopy

import pytest

from incident_agent.domain.result_contract import (
    FIXED_STUB_RESULT,
    ResultContractError,
    validate_result,
)


def test_fixed_stub_result_is_valid() -> None:
    validate_result("1.0", "STUB", deepcopy(FIXED_STUB_RESULT))


def test_envelope_payload_version_mismatch_is_rejected() -> None:
    with pytest.raises(ResultContractError, match="versions"):
        validate_result("2.0", "STUB", deepcopy(FIXED_STUB_RESULT))


def test_unknown_evidence_reference_is_rejected() -> None:
    payload = deepcopy(FIXED_STUB_RESULT)
    payload["root_cause_candidates"][0]["supporting_evidence_ids"] = ["missing"]
    with pytest.raises(ResultContractError, match="unknown evidence"):
        validate_result("1.0", "STUB", payload)


def test_stub_without_evidence_cannot_claim_high_strength() -> None:
    payload = deepcopy(FIXED_STUB_RESULT)
    payload["root_cause_candidates"][0]["evidence_strength"] = "HIGH"
    with pytest.raises(ResultContractError, match="UNKNOWN"):
        validate_result("1.0", "STUB", payload)


def test_numeric_confidence_field_is_rejected() -> None:
    payload = deepcopy(FIXED_STUB_RESULT)
    payload["confidence"] = 0.9
    with pytest.raises(ResultContractError, match="fields"):
        validate_result("1.0", "STUB", payload)


@pytest.mark.parametrize(
    "field,value",
    [
        ("recommended_actions", [{"action_id": "x", "description": "", "extra": True}]),
        ("limitations", [42]),
        (
            "evidence_registry",
            [{"evidence_id": "x", "source_type": "INVALID", "source_reference": "x"}],
        ),
        ("root_cause_candidates", [{"candidate_id": "x"}]),
        ("summary", 123),
    ],
)
def test_nested_payload_schema_is_strict(field, value):
    payload = deepcopy(FIXED_STUB_RESULT)
    payload[field] = value
    with pytest.raises(ResultContractError):
        validate_result("1.0", "STUB", payload)
