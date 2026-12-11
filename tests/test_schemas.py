"""Tests proving the base's JSON Schemas are valid and compose correctly.

These are the executable half of the contracts in docs/CONTRACTS.md. A schema
that does not validate what it claims to is worse than no schema: it looks
like enforcement and enforces nothing -- the exact failure mode ADR-009
documents for the pre-split C4 contract, now happening one layer up if these
tests are not the ones actually run.
"""

from __future__ import annotations

from typing import Any

import pytest
from jsonschema import Draft202012Validator, ValidationError
from referencing import Registry

from schemas.validate import build_registry, load_all_schemas, unchecked_formats, validator_for

# Imported, not reimplemented: this repository is schemas/validate.py's own
# first consumer, and duplicating its loader here to test it would be the
# same defect the module's own docstring warns sibling repositories against.


@pytest.fixture(scope="module")
def schemas() -> dict[str, dict[str, Any]]:
    return load_all_schemas()


@pytest.fixture(scope="module")
def registry(schemas: dict[str, dict[str, Any]]) -> Registry:
    return build_registry(schemas)


def _validator(schema: dict[str, Any], registry: Registry) -> Draft202012Validator:
    return Draft202012Validator(schema, registry=registry)


# ── Every schema file is well-formed ─────────────────────────────────────


def test_at_least_the_eight_expected_schemas_exist(schemas: dict[str, Any]) -> None:
    expected = {
        "https://schemas.base.internal/envelope.schema.json",
        "https://schemas.base.internal/classification.schema.json",
        "https://schemas.base.internal/c1_evidence.schema.json",
        "https://schemas.base.internal/c5_identity.schema.json",
        "https://schemas.base.internal/c6_provenance.schema.json",
        "https://schemas.base.internal/c3_envelope.schema.json",
        "https://schemas.base.internal/c8_record.schema.json",
        "https://schemas.base.internal/c6_query.schema.json",
        "https://schemas.base.internal/ix_event.schema.json",
    }
    missing = expected - schemas.keys()
    assert not missing, f"schema(s) missing from schemas/: {missing}"


def test_every_schema_is_valid_draft_2020_12(schemas: dict[str, Any]) -> None:
    for schema in schemas.values():
        Draft202012Validator.check_schema(schema)  # raises SchemaError if invalid


# ── envelope.schema.json ─────────────────────────────────────────────────


def test_envelope_accepts_a_minimal_valid_instance(
    schemas: dict[str, Any], registry: Registry
) -> None:
    instance = {
        "request_id": "3fae9c9e-0e34-4e0a-9f9d-6c9f6a0a2b11",
        "emitted_at": "2026-09-11T10:00:00Z",
        "emitted_by": "agents",
    }
    envelope_schema = schemas["https://schemas.base.internal/envelope.schema.json"]
    _validator(envelope_schema, registry).validate(instance)


def test_envelope_rejects_an_unknown_layer_name(
    schemas: dict[str, Any], registry: Registry
) -> None:
    instance = {
        "request_id": "3fae9c9e-0e34-4e0a-9f9d-6c9f6a0a2b11",
        "emitted_at": "2026-09-11T10:00:00Z",
        "emitted_by": "not-a-real-layer",
    }
    envelope_schema = schemas["https://schemas.base.internal/envelope.schema.json"]
    with pytest.raises(Exception):
        _validator(envelope_schema, registry).validate(instance)


# ── classification.schema.json — the security-relevant invariant ────────


def test_classification_accepts_the_two_allowed_key_policies(
    schemas: dict[str, Any], registry: Registry
) -> None:
    validator = _validator(
        schemas["https://schemas.base.internal/classification.schema.json"], registry
    )
    for policy in ("local-only", "external"):
        validator.validate({"name": "anything", "key_policy": policy})


def test_classification_rejects_a_third_key_policy(
    schemas: dict[str, Any], registry: Registry
) -> None:
    """This is the test that matters most in this file.

    C2's whole guarantee is that a request can only ever run under one of two
    key families. A schema that quietly accepted a third value would not
    break anything visibly -- it would just stop being the thing that makes
    the guarantee enforceable.
    """
    validator = _validator(
        schemas["https://schemas.base.internal/classification.schema.json"], registry
    )
    with pytest.raises(Exception):
        validator.validate({"name": "anything", "key_policy": "trust-me"})


# ── c1_evidence.schema.json ──────────────────────────────────────────────


def _valid_c1_instance() -> dict[str, Any]:
    return {
        "request_id": "3fae9c9e-0e34-4e0a-9f9d-6c9f6a0a2b11",
        "passages": [
            {
                "content": "the sky is blue",
                "classification": {"name": "public", "key_policy": "external"},
                "provenance": {
                    "source": "doc://example/1",
                    "locator": "page 3",
                    "retrieved_at": "2026-09-11T10:00:00Z",
                },
            }
        ],
    }


def test_c1_evidence_accepts_a_valid_instance(schemas: dict[str, Any], registry: Registry) -> None:
    _validator(schemas["https://schemas.base.internal/c1_evidence.schema.json"], registry).validate(
        _valid_c1_instance()
    )


def test_c1_evidence_rejects_a_passage_with_no_classification(
    schemas: dict[str, Any], registry: Registry
) -> None:
    """The invariant CONTRACTS.md states in words: there is no read path
    without a classification. This is that sentence, executable."""
    instance = _valid_c1_instance()
    del instance["passages"][0]["classification"]
    with pytest.raises(Exception):
        _validator(
            schemas["https://schemas.base.internal/c1_evidence.schema.json"], registry
        ).validate(instance)


def test_c1_evidence_rejects_a_passage_with_no_provenance(
    schemas: dict[str, Any], registry: Registry
) -> None:
    instance = _valid_c1_instance()
    del instance["passages"][0]["provenance"]
    with pytest.raises(Exception):
        _validator(
            schemas["https://schemas.base.internal/c1_evidence.schema.json"], registry
        ).validate(instance)


@pytest.mark.parametrize("locator", [None, ""], ids=["absent", "empty"])
def test_c1_evidence_rejects_a_passage_that_cannot_say_where_in_its_source(
    schemas: dict[str, Any], registry: Registry, locator: str | None
) -> None:
    """A passage the consumer cannot cite. Optional would be the same as
    absent (CONTRACTS.md §C1), so the locator is required and not empty."""
    instance = _valid_c1_instance()
    provenance = instance["passages"][0]["provenance"]
    if locator is None:
        del provenance["locator"]
    else:
        provenance["locator"] = locator
    with pytest.raises(Exception):
        _validator(
            schemas["https://schemas.base.internal/c1_evidence.schema.json"], registry
        ).validate(instance)


# ── c6_provenance.schema.json — proves the allOf composition works ──────


def _valid_c6_instance() -> dict[str, Any]:
    return {
        "request_id": "3fae9c9e-0e34-4e0a-9f9d-6c9f6a0a2b11",
        "emitted_at": "2026-09-11T10:00:05Z",
        "emitted_by": "agents",
        "classification": {"name": "client-confidential", "key_policy": "local-only"},
        "payload": {"model_addressed": "local-mistral-7b", "evidence_ids": ["doc://example/1"]},
    }


def test_c6_provenance_accepts_a_valid_instance(
    schemas: dict[str, Any], registry: Registry
) -> None:
    """If this fails, the allOf composition with envelope.schema.json is
    broken -- most likely because envelope grew additionalProperties:false
    again. See the note in envelope.schema.json for why that trap exists."""
    _validator(
        schemas["https://schemas.base.internal/c6_provenance.schema.json"], registry
    ).validate(_valid_c6_instance())


def test_c6_provenance_rejects_missing_classification(
    schemas: dict[str, Any], registry: Registry
) -> None:
    """ADR-009 exists because a provenance record without a classification is
    exactly how a trace store quietly becomes an unclassified data store."""
    instance = _valid_c6_instance()
    del instance["classification"]
    with pytest.raises(Exception):
        _validator(
            schemas["https://schemas.base.internal/c6_provenance.schema.json"], registry
        ).validate(instance)


def test_c6_provenance_rejects_missing_payload(schemas: dict[str, Any], registry: Registry) -> None:
    instance = _valid_c6_instance()
    del instance["payload"]
    with pytest.raises(Exception):
        _validator(
            schemas["https://schemas.base.internal/c6_provenance.schema.json"], registry
        ).validate(instance)


# ── c5_identity.schema.json — $defs, resolved individually ──────────────


@pytest.mark.parametrize(
    ("def_name", "valid_instance"),
    [
        (
            "issue_credential_request",
            {
                "principal_id": "user-42",
                "budget": 2.0,
                "rate_limit_rpm": 60,
                "allowed_key_policies": ["local-only"],
            },
        ),
        (
            "create_account_request",
            {"principal_id": "user-42", "display_name": "Jane Researcher"},
        ),
        (
            "create_account_request",
            {
                "principal_id": "user-42",
                "display_name": "Jane Researcher",
                "password": "correct-horse-battery",
                "role": "admin",
            },
        ),
        (
            "create_account_response",
            {
                "account_id": "acct-1",
                "principal_id": "user-42",
                "created_at": "2026-09-14T10:00:00Z",
                "password": "generated-or-echoed",
            },
        ),
        (
            "get_account_response",
            {
                "account_id": "acct-1",
                "principal_id": "user-42",
                "display_name": "Jane Researcher",
                "role": "user",
            },
        ),
    ],
)
def test_c5_definition_accepts_its_valid_instance(
    def_name: str,
    valid_instance: dict[str, Any],
    registry: Registry,
) -> None:
    schema = {"$ref": f"https://schemas.base.internal/c5_identity.schema.json#/$defs/{def_name}"}
    Draft202012Validator(schema, registry=registry).validate(valid_instance)


def test_c5_issue_credential_rejects_an_unknown_key_policy(registry: Registry) -> None:
    """A principal cannot be issued a credential scoped to a policy that does
    not exist -- same invariant as classification, checked at the point
    where a credential is actually minted."""
    schema = {
        "$ref": "https://schemas.base.internal/c5_identity.schema.json#/$defs/issue_credential_request"
    }
    instance = {
        "principal_id": "user-42",
        "budget": 2.0,
        "rate_limit_rpm": 60,
        "allowed_key_policies": ["anything-goes"],
    }
    with pytest.raises(Exception):
        Draft202012Validator(schema, registry=registry).validate(instance)


def test_c5_issue_credential_accepts_an_embedding_credential(registry: Registry) -> None:
    """C7's credential is issued through C5, local-only, with purpose 'embed'."""
    schema = {
        "$ref": "https://schemas.base.internal/c5_identity.schema.json#/$defs/issue_credential_request"
    }
    instance = {
        "principal_id": "knowledge",
        "budget": 1.0,
        "rate_limit_rpm": 600,
        "allowed_key_policies": ["local-only"],
        "purpose": "embed",
    }
    Draft202012Validator(schema, registry=registry).validate(instance)


@pytest.mark.parametrize("policies", [["external"], ["local-only", "external"]])
def test_c5_issue_credential_refuses_an_embedding_credential_that_can_leave(
    registry: Registry, policies: list[str]
) -> None:
    """An embedding credential reaches every document and every query in the
    index, so it can never be one that reaches a third-party provider (C7)."""
    schema = {
        "$ref": "https://schemas.base.internal/c5_identity.schema.json#/$defs/issue_credential_request"
    }
    instance = {
        "principal_id": "knowledge",
        "budget": 1.0,
        "rate_limit_rpm": 600,
        "allowed_key_policies": policies,
        "purpose": "embed",
    }
    with pytest.raises(Exception):
        Draft202012Validator(schema, registry=registry).validate(instance)


def test_c5_issue_credential_rejects_an_unknown_purpose(registry: Registry) -> None:
    schema = {
        "$ref": "https://schemas.base.internal/c5_identity.schema.json#/$defs/issue_credential_request"
    }
    instance = {
        "principal_id": "user-42",
        "budget": 2.0,
        "rate_limit_rpm": 60,
        "allowed_key_policies": ["local-only"],
        "purpose": "anything",
    }
    with pytest.raises(Exception):
        Draft202012Validator(schema, registry=registry).validate(instance)


def test_c5_create_account_rejects_a_too_short_password(registry: Registry) -> None:
    """A password short enough to type by accident is not a smaller version
    of a real one -- see the minLength this shares with nothing else in the
    schema by coincidence."""
    schema = {
        "$ref": "https://schemas.base.internal/c5_identity.schema.json#/$defs/create_account_request"
    }
    with pytest.raises(Exception):
        Draft202012Validator(schema, registry=registry).validate(
            {"principal_id": "user-42", "display_name": "Jane", "password": "short"}
        )


def test_c5_create_account_rejects_an_unknown_role(registry: Registry) -> None:
    schema = {
        "$ref": "https://schemas.base.internal/c5_identity.schema.json#/$defs/create_account_request"
    }
    with pytest.raises(Exception):
        Draft202012Validator(schema, registry=registry).validate(
            {"principal_id": "user-42", "display_name": "Jane", "role": "superadmin"}
        )


def test_c5_get_account_rejects_any_trace_of_a_model_credential(registry: Registry) -> None:
    """Since ADR-013 the interface calls no model, so an account carries no
    credential and no model list. A response that still reports one means a
    secret, or a second copy of inference's scope, lives in the interface."""
    schema = {
        "$ref": "https://schemas.base.internal/c5_identity.schema.json#/$defs/get_account_response"
    }
    base = {
        "account_id": "acct-1",
        "principal_id": "user-42",
        "display_name": "Jane",
        "role": "user",
    }
    for extra in ({"has_credential": True}, {"model_ids": ["local-mistral-7b"]}):
        with pytest.raises(ValidationError):
            Draft202012Validator(schema, registry=registry).validate({**base, **extra})


def test_c5_no_longer_defines_the_interface_model_operations(schemas: dict[str, Any]) -> None:
    defs = schemas["https://schemas.base.internal/c5_identity.schema.json"]["$defs"]
    gone = {
        "grant_access_request",
        "revoke_access_request",
        "link_credential_request",
        "ensure_model_catalog_entry_request",
        "configure_upstream_request",
    }
    assert not gone & defs.keys()


# ── c3_envelope.schema.json — what every product call shares ─────────────

_RID = "3fae9c9e-0e34-4e0a-9f9d-6c9f6a0a2b11"
_CLASS = {"name": "client-confidential", "key_policy": "local-only"}


def _c3(def_name: str, registry: Registry) -> Draft202012Validator:
    schema = {"$ref": f"https://schemas.base.internal/c3_envelope.schema.json#/$defs/{def_name}"}
    return Draft202012Validator(schema, registry=registry)


@pytest.mark.parametrize(
    ("def_name", "valid_instance"),
    [
        ("identity", {"account_id": "acct-1", "roles": ["user"]}),
        (
            "response",
            {"request_id": _RID, "classification": _CLASS, "outcome": "answered", "body": {}},
        ),
        (
            "response",
            {
                "request_id": _RID,
                "classification": _CLASS,
                "outcome": "declined",
                "declined_code": "insufficient_evidence",
                "body": {},
            },
        ),
        ("job_accepted", {"request_id": _RID, "job_id": "job-1"}),
        (
            "job_status",
            {
                "request_id": _RID,
                "job_id": "job-1",
                "state": "running",
                "steps": [
                    {"name": "read sources", "state": "done"},
                    {"name": "draft", "state": "running"},
                ],
            },
        ),
        (
            "job_status",
            {
                "request_id": _RID,
                "job_id": "job-1",
                "state": "succeeded",
                "steps": [{"name": "draft", "state": "done"}],
                "result": {
                    "request_id": _RID,
                    "classification": _CLASS,
                    "outcome": "answered",
                    "body": {"drafted": 3},
                },
            },
        ),
        (
            "job_status",
            {
                "request_id": _RID,
                "job_id": "job-1",
                "state": "failed",
                "steps": [{"name": "draft", "state": "failed"}],
                "error": {
                    "request_id": _RID,
                    "code": "model_unavailable",
                    "message": "no local model",
                },
            },
        ),
        ("error", {"request_id": _RID, "code": "not_found", "message": "no such record"}),
    ],
)
def test_c3_definition_accepts_its_valid_instance(
    def_name: str, valid_instance: dict[str, Any], registry: Registry
) -> None:
    _c3(def_name, registry).validate(valid_instance)


def test_c3_response_rejects_a_missing_classification(registry: Registry) -> None:
    """A screen must know what it is showing; C1 closes the same gap on reads."""
    with pytest.raises(ValidationError):
        _c3("response", registry).validate({"request_id": _RID, "outcome": "answered", "body": {}})


def test_c3_response_rejects_a_missing_request_id(registry: Registry) -> None:
    with pytest.raises(ValidationError):
        _c3("response", registry).validate(
            {"classification": _CLASS, "outcome": "answered", "body": {}}
        )


def test_c3_response_rejects_a_missing_outcome(registry: Registry) -> None:
    """A screen must tell an answer from a decline without reading the
    instance-defined body."""
    with pytest.raises(ValidationError):
        _c3("response", registry).validate(
            {"request_id": _RID, "classification": _CLASS, "body": {}}
        )


@pytest.mark.parametrize(
    "fields",
    [
        {"outcome": "declined"},
        {"outcome": "answered", "declined_code": "insufficient_evidence"},
        {"outcome": "declined", "declined_code": "Not Enough!"},
        {"outcome": "refused"},
    ],
    ids=["declined-without-code", "answered-with-code", "code-not-machine-readable", "unknown"],
)
def test_c3_response_rejects_an_inconsistent_outcome(
    fields: dict[str, str], registry: Registry
) -> None:
    with pytest.raises(ValidationError):
        _c3("response", registry).validate(
            {"request_id": _RID, "classification": _CLASS, "body": {}, **fields}
        )


def test_c3_job_status_rejects_an_unknown_state(registry: Registry) -> None:
    with pytest.raises(ValidationError):
        _c3("job_status", registry).validate(
            {"request_id": _RID, "job_id": "job-1", "state": "streaming", "steps": []}
        )


def test_c3_job_status_rejects_success_without_a_result(registry: Registry) -> None:
    with pytest.raises(ValidationError):
        _c3("job_status", registry).validate(
            {"request_id": _RID, "job_id": "job-1", "state": "succeeded", "steps": []}
        )


def test_c3_job_status_rejects_a_result_while_running(registry: Registry) -> None:
    with pytest.raises(ValidationError):
        _c3("job_status", registry).validate(
            {
                "request_id": _RID,
                "job_id": "job-1",
                "state": "running",
                "steps": [],
                "result": {
                    "request_id": _RID,
                    "classification": _CLASS,
                    "outcome": "answered",
                    "body": {},
                },
            }
        )


def test_c3_identity_rejects_an_empty_account(registry: Registry) -> None:
    with pytest.raises(ValidationError):
        _c3("identity", registry).validate({"account_id": "", "roles": []})


def test_c3_error_rejects_a_code_that_is_not_machine_readable(registry: Registry) -> None:
    with pytest.raises(ValidationError):
        _c3("error", registry).validate({"request_id": _RID, "code": "Not Found!", "message": "x"})


# ── c3_envelope: the engine-defined bodies of decisions and C6 reads ──────


@pytest.mark.parametrize(
    ("def_name", "valid_instance"),
    [
        (
            "decision",
            {"about_request_id": _RID, "decision": "accept", "target": {"proposal": "p-1"}},
        ),
        (
            "decision",
            {
                "about_request_id": _RID,
                "decision": "override",
                "target": {"proposal": "p-1"},
                "detail": {"value": 3},
            },
        ),
        ("provenance_query", {"filter": {"about_request_id": _RID}, "limit": 50}),
        (
            "provenance_query",
            {"filter": {"collection": "answers", "record_id": "a-1"}, "limit": 1, "cursor": "7"},
        ),
        ("file", {"name": "report.pdf", "media_type": "application/pdf", "size": 2048}),
        ("file", {"name": "empty.txt", "media_type": "text/plain", "size": 0}),
    ],
)
def test_c3_engine_body_accepts_its_valid_instance(
    def_name: str, valid_instance: dict[str, Any], registry: Registry
) -> None:
    _c3(def_name, registry).validate(valid_instance)


@pytest.mark.parametrize(
    ("def_name", "invalid_instance"),
    [
        ("decision", {"about_request_id": _RID, "decision": "maybe", "target": {"p": 1}}),
        ("decision", {"about_request_id": _RID, "decision": "accept", "target": {}}),
        ("decision", {"about_request_id": 7, "decision": "accept", "target": {"p": 1}}),
        ("decision", {"decision": "accept", "target": {"p": 1}}),
        (
            "decision",
            {
                "about_request_id": _RID,
                "decision": "accept",
                "target": {"p": 1},
                "classification": _CLASS,
            },
        ),
        ("provenance_query", {"filter": {}, "limit": 10}),
        ("provenance_query", {"filter": {"record_id": "a-1"}, "limit": 10}),
        ("provenance_query", {"filter": {"about_request_id": _RID}, "limit": 501}),
        (
            "provenance_query",
            {"request_id": _RID, "filter": {"about_request_id": _RID}, "limit": 1},
        ),
        (
            "file",
            {"name": "a.pdf", "media_type": "application/pdf", "size": 3, "content": "JVBE"},
        ),
        ("file", {"name": "a.pdf", "media_type": "application/pdf"}),
        ("file", {"name": "a.pdf", "media_type": "application/pdf", "size": -1}),
        ("file", {"name": "", "media_type": "application/pdf", "size": 3}),
        ("file", {"name": "a.pdf", "media_type": "pdf", "size": 3}),
    ],
    ids=[
        "unknown-decision",
        "empty-target",
        "about-not-a-string",
        "no-about",
        "screen-picks-a-class",
        "no-filter",
        "record-without-collection",
        "limit-too-large",
        "reader-id-in-body",
        "file-with-its-bytes",
        "file-without-size",
        "file-negative-size",
        "file-without-name",
        "file-media-type-not-type-slash-subtype",
    ],
)
def test_c3_engine_body_rejects(
    def_name: str, invalid_instance: dict[str, Any], registry: Registry
) -> None:
    with pytest.raises(ValidationError):
        _c3(def_name, registry).validate(invalid_instance)


# ── c8_record.schema.json — domain records, agents -> knowledge ─────────


def _c8(def_name: str, registry: Registry) -> Draft202012Validator:
    schema = {"$ref": f"https://schemas.base.internal/c8_record.schema.json#/$defs/{def_name}"}
    return Draft202012Validator(schema, registry=registry)


@pytest.mark.parametrize(
    ("def_name", "valid_instance"),
    [
        ("write_request", {"request_id": _RID, "collection": "assessments", "body": {}}),
        (
            "write_request",
            {
                "request_id": _RID,
                "collection": "assessments",
                "record_id": "rec-1",
                "expected_revision": 3,
                "body": {"title": "x"},
            },
        ),
        (
            "write_response",
            {"request_id": _RID, "record_id": "rec-1", "revision": 1, "classification": _CLASS},
        ),
        (
            "read_response",
            {
                "request_id": _RID,
                "records": [
                    {
                        "collection": "assessments",
                        "record_id": "rec-1",
                        "revision": 2,
                        "updated_at": "2026-10-19T10:00:00Z",
                        "classification": _CLASS,
                        "body": {},
                    }
                ],
            },
        ),
        (
            "delete_request",
            {
                "request_id": _RID,
                "collection": "assessments",
                "record_id": "rec-1",
                "expected_revision": 2,
            },
        ),
        (
            "source_upload",
            {
                "request_id": _RID,
                "collection": "sources",
                "filename": "memo.pdf",
                "media_type": "application/pdf",
                "size_bytes": 1024,
            },
        ),
        (
            "source_upload_response",
            {"request_id": _RID, "source_id": "src-1", "classification": _CLASS},
        ),
    ],
)
def test_c8_definition_accepts_its_valid_instance(
    def_name: str, valid_instance: dict[str, Any], registry: Registry
) -> None:
    _c8(def_name, registry).validate(valid_instance)


def test_c8_write_request_rejects_a_caller_supplied_classification(registry: Registry) -> None:
    """The engine stamps; a caller that sends its own classification is refused outright."""
    with pytest.raises(ValidationError):
        _c8("write_request", registry).validate(
            {"request_id": _RID, "collection": "assessments", "body": {}, "classification": _CLASS}
        )


def test_c8_write_request_rejects_a_replace_without_a_revision(registry: Registry) -> None:
    """A replace without expected_revision would let two people overwrite each other silently."""
    with pytest.raises(ValidationError):
        _c8("write_request", registry).validate(
            {"request_id": _RID, "collection": "assessments", "record_id": "rec-1", "body": {}}
        )


def test_c8_record_rejects_a_missing_classification(registry: Registry) -> None:
    with pytest.raises(ValidationError):
        _c8("record", registry).validate(
            {
                "collection": "assessments",
                "record_id": "rec-1",
                "revision": 1,
                "updated_at": "2026-10-19T10:00:00Z",
                "body": {},
            }
        )


def test_c8_rejects_a_collection_name_that_is_not_an_identifier(registry: Registry) -> None:
    with pytest.raises(ValidationError):
        _c8("write_request", registry).validate(
            {"request_id": _RID, "collection": "../assessments", "body": {}}
        )


# ── c6_query.schema.json — reading provenance back ────────────────────


def _c6q(def_name: str, registry: Registry) -> Draft202012Validator:
    schema = {"$ref": f"https://schemas.base.internal/c6_query.schema.json#/$defs/{def_name}"}
    return Draft202012Validator(schema, registry=registry)


def test_c6_query_accepts_a_query_about_one_record(registry: Registry) -> None:
    _c6q("query", registry).validate(
        {
            "request_id": _RID,
            "filter": {"collection": "assessments", "record_id": "rec-1"},
            "limit": 50,
        }
    )


def test_c6_query_rejects_a_query_with_no_filter(registry: Registry) -> None:
    """An unfiltered read would make the provenance store the widest read path."""
    with pytest.raises(ValidationError):
        _c6q("query", registry).validate({"request_id": _RID, "filter": {}, "limit": 50})


def test_c6_query_rejects_an_unbounded_limit(registry: Registry) -> None:
    with pytest.raises(ValidationError):
        _c6q("query", registry).validate(
            {"request_id": _RID, "filter": {"about_request_id": _RID}, "limit": 100000}
        )


def test_c6_query_rejects_a_record_id_without_its_collection(registry: Registry) -> None:
    with pytest.raises(ValidationError):
        _c6q("query", registry).validate(
            {"request_id": _RID, "filter": {"record_id": "rec-1"}, "limit": 10}
        )


def test_c6_query_response_accepts_records_and_rejects_an_unclassified_one(
    registry: Registry,
) -> None:
    good = _valid_c6_instance()
    _c6q("response", registry).validate({"request_id": _RID, "records": [good]})
    bad = {k: v for k, v in good.items() if k != "classification"}
    with pytest.raises(ValidationError):
        _c6q("response", registry).validate({"request_id": _RID, "records": [bad]})


# ── validator_for checks "format", or refuses to build ──────────────────

_C6_ID = "https://schemas.base.internal/c6_provenance.schema.json"


def test_validator_for_rejects_a_request_id_that_is_not_a_uuid() -> None:
    """base-platform#21: "format" was an annotation, so X-Request-Id: trace-1
    reached the C6 store, whose audit trail is keyed on it."""
    instance = {**_valid_c6_instance(), "request_id": "trace-1"}
    with pytest.raises(ValidationError, match="uuid"):
        validator_for(_C6_ID).validate(instance)


def test_validator_for_rejects_a_timestamp_that_is_not_a_date_time() -> None:
    instance = {**_valid_c6_instance(), "emitted_at": "yesterday"}
    with pytest.raises(ValidationError, match="date-time"):
        validator_for(_C6_ID).validate(instance)


def test_validator_for_accepts_a_valid_instance() -> None:
    validator_for(_C6_ID).validate(_valid_c6_instance())


def test_every_format_the_schemas_use_has_a_checker_here(schemas: dict[str, Any]) -> None:
    """Without jsonschema's format-nongpl extra, date-time and uri have no
    checker and pass anything. build_registry refuses that; this proves the
    environment running the tests is not the one that would."""
    assert unchecked_formats(schemas) == set()


def test_build_registry_refuses_a_format_nothing_checks(
    schemas: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    checkers = dict(Draft202012Validator.FORMAT_CHECKER.checkers)
    del checkers["date-time"]
    monkeypatch.setattr(Draft202012Validator.FORMAT_CHECKER, "checkers", checkers)
    with pytest.raises(RuntimeError, match="date-time"):
        build_registry(schemas)


# ── c5_identity.schema.json — the admin operations (ADR-018, #119) ───────

_C5 = "https://schemas.base.internal/c5_identity.schema.json#/$defs/"
_SUMMARY = {
    "account_id": "acct-1",
    "principal_id": "user-42",
    "display_name": "Jane Researcher",
    "role": "admin",
    "created_at": "2026-12-08T10:00:00Z",
    "disabled": False,
}


def _c5(def_name: str, registry: Registry) -> Draft202012Validator:
    return validator_for(_C5 + def_name, registry)


@pytest.mark.parametrize(
    ("def_name", "valid_instance"),
    [
        ("account_summary", _SUMMARY),
        ("account_summary", {**_SUMMARY, "last_login_at": "2026-12-08T11:00:00Z"}),
        ("account_summary", {**_SUMMARY, "last_login_at": None}),
        ("list_accounts_request", {"limit": 100}),
        ("list_accounts_request", {"limit": 500, "cursor": "opaque", "role": "admin"}),
        ("list_accounts_response", {"items": [_SUMMARY], "next_cursor": None}),
        ("list_accounts_response", {"items": [], "next_cursor": "opaque"}),
        ("set_role_request", {"role": "user"}),
        ("set_disabled_request", {"disabled": True}),
        ("end_sessions_response", {"principal_id": "user-42", "sessions_ended": 0}),
    ],
)
def test_c5_admin_operation_accepts_its_valid_instance(
    def_name: str, valid_instance: dict[str, Any], registry: Registry
) -> None:
    _c5(def_name, registry).validate(valid_instance)


@pytest.mark.parametrize("secret", ["password", "password_hash", "token"])
def test_c5_account_summary_never_carries_a_credential(secret: str, registry: Registry) -> None:
    """A list is read far more often than an account changes; one leaked page
    must not be a leaked password or hash."""
    with pytest.raises(ValidationError):
        _c5("account_summary", registry).validate({**_SUMMARY, secret: "x" * 12})


@pytest.mark.parametrize("limit", [0, 501])
def test_c5_list_accounts_bounds_the_page(limit: int, registry: Registry) -> None:
    with pytest.raises(ValidationError):
        _c5("list_accounts_request", registry).validate({"limit": limit})


def test_c5_set_role_rejects_an_unknown_role(registry: Registry) -> None:
    with pytest.raises(ValidationError):
        _c5("set_role_request", registry).validate({"role": "superadmin"})


def test_c5_set_disabled_takes_a_boolean_only(registry: Registry) -> None:
    for bad in ({"disabled": "yes"}, {}, {"disabled": True, "role": "user"}):
        with pytest.raises(ValidationError):
            _c5("set_disabled_request", registry).validate(bad)


# ── ix_event.schema.json — no free text, no account, n2 kept apart ──────

_IX = "https://schemas.base.internal/ix_event.schema.json#/$defs/"
_EVENT: dict[str, Any] = {
    "v": 1,
    "id": "3fae9c9e-0e34-4e0a-9f9d-6c9f6a0a2b11",
    "at": 1765190400000,
    "session": "0b7d5a3e-1c2f-4a5b-8c9d-0e1f2a3b4c5d",
    "seq": 0,
    "surface": "main",
    "screen": "list",
    "build": "1.4.0",
    "level": "n1",
    "kind": "click",
    "target": "row.open",
    "object_type": "item",
    "object_id": "it-42",
    "x": 0.25,
    "y": 1,
    "vw": 1440,
    "vh": 900,
}
_STRING_FIELDS = (
    "surface",
    "screen",
    "build",
    "kind",
    "target",
    "object_type",
    "object_id",
    "value",
)


def _ix(def_name: str, registry: Registry) -> Draft202012Validator:
    return validator_for(_IX + def_name, registry)


def test_ix_event_accepts_an_n1_event_and_a_domain_kind(registry: Registry) -> None:
    _ix("event", registry).validate(_EVENT)
    _ix("event", registry).validate({**_EVENT, "kind": "proposal.accepted", "value": 3, "ms": 1200})


def test_ix_event_accepts_an_n2_cursor_path(registry: Registry) -> None:
    event = {
        **_EVENT,
        "level": "n2",
        "kind": "cursor",
        "points": [[0, 0.1, 0.2, "row.open"], [100, 0.11, 0.2, "row.open"]],
    }
    _ix("event", registry).validate(event)


def test_ix_batch_accepts_events_and_refuses_an_empty_one(registry: Registry) -> None:
    _ix("batch", registry).validate({"events": [_EVENT]})
    with pytest.raises(ValidationError):
        _ix("batch", registry).validate({"events": []})


@pytest.mark.parametrize("field", _STRING_FIELDS)
@pytest.mark.parametrize(
    "text",
    [
        "what the person typed",  # spaces: prose
        "Row.Open",  # upper case
        "rua das flores, 12",  # punctuation outside the id set
        "https://host/path?q=secret",  # a URL with its query
        "-leading-dash",
        "a" * 81,  # longer than an id may be
        "",
    ],
)
def test_ix_event_refuses_free_text_in_every_string_field(
    field: str, text: str, registry: Registry
) -> None:
    """The rule that keeps interaction data behavioural: no string field can
    carry text a person entered, read or saw."""
    with pytest.raises(ValidationError):
        _ix("event", registry).validate({**_EVENT, field: text})


def test_ix_event_refuses_free_text_in_a_cursor_point(registry: Registry) -> None:
    event = {**_EVENT, "level": "n2", "kind": "cursor", "points": [[0, 0.1, 0.2, "Hello world"]]}
    with pytest.raises(ValidationError):
        _ix("event", registry).validate(event)


@pytest.mark.parametrize("extra", ["account_id", "text", "label", "url", "html"])
def test_ix_event_refuses_any_field_it_does_not_list(extra: str, registry: Registry) -> None:
    """No account from the browser (the receiver adds it from the session),
    and no field an emitter adds on its own."""
    with pytest.raises(ValidationError):
        _ix("event", registry).validate({**_EVENT, extra: "x"})


def test_ix_event_keeps_the_cursor_path_out_of_n1(registry: Registry) -> None:
    with pytest.raises(ValidationError):
        _ix("event", registry).validate({**_EVENT, "points": [[0, 0.1, 0.2, "row.open"]]})


@pytest.mark.parametrize(
    "point",
    [
        [0, 0.1, 0.2],  # no element
        [0, 0.1, 0.2, "row.open", "extra"],
        [-1, 0.1, 0.2, "row.open"],
        [0, 1.5, 0.2, "row.open"],  # outside the window
    ],
)
def test_ix_event_refuses_a_malformed_point(point: list[Any], registry: Registry) -> None:
    with pytest.raises(ValidationError):
        _ix("event", registry).validate(
            {**_EVENT, "level": "n2", "kind": "cursor", "points": [point]}
        )


@pytest.mark.parametrize(
    "change",
    [
        {"v": 2},
        {"level": "n3"},
        {"x": 1.01},
        {"id": "not-a-uuid"},
        {"session": "3FAE9C9E-0E34-4E0A-9F9D-6C9F6A0A2B11"},
    ],
)
def test_ix_event_refuses_a_bad_value(change: dict[str, Any], registry: Registry) -> None:
    with pytest.raises(ValidationError):
        _ix("event", registry).validate({**_EVENT, **change})


@pytest.mark.parametrize(
    "missing",
    ["v", "id", "at", "session", "seq", "surface", "screen", "build", "level", "kind", "vw", "vh"],
)
def test_ix_event_requires_its_fields(missing: str, registry: Registry) -> None:
    event = {k: v for k, v in _EVENT.items() if k != missing}
    with pytest.raises(ValidationError):
        _ix("event", registry).validate(event)


def test_ix_event_accepts_an_unmarked_target(registry: Registry) -> None:
    """'unmarked': over no data-ix element; x and y are then within the window."""
    _ix("event", registry).validate({**_EVENT, "target": "unmarked", "x": 0.9, "y": 0.1})
    event = {**_EVENT, "level": "n2", "kind": "cursor", "points": [[0, 0.5, 0.5, "unmarked"]]}
    _ix("event", registry).validate(event)


@pytest.mark.parametrize(
    "change",
    [
        {"level": "n1", "kind": "cursor"},  # cursor is n2 only
        {
            "level": "n2",
            "kind": "click",
            "points": [[0, 0.1, 0.2, "row.open"]],
        },  # n2 is cursor only
        {"level": "n2", "kind": "hover", "points": [[0, 0.1, 0.2, "row.open"]]},
        {"level": "n2", "kind": "cursor"},  # a cursor event carries points
    ],
)
def test_ix_event_keeps_n2_to_the_cursor_kind(change: dict[str, Any], registry: Registry) -> None:
    with pytest.raises(ValidationError):
        _ix("event", registry).validate({**_EVENT, **change})


# ── The login session (ADR-019, 0.19.0): optional everywhere ───────────

_SID = "6f1c2b8e-4a3d-4e9b-9c1a-2d7e5f0a8b44"


def test_c3_identity_takes_an_optional_login_session(registry: Registry) -> None:
    _c3("identity", registry).validate({"account_id": "acct-1", "roles": ["user"]})
    _c3("identity", registry).validate(
        {"account_id": "acct-1", "roles": ["user"], "session_id": _SID}
    )
    with pytest.raises(ValidationError):
        _c3("identity", registry).validate(
            # formats are annotations here (no format checker), so the type is what binds
            {"account_id": "acct-1", "roles": ["user"], "session_id": 42}
        )


def test_c6_provenance_takes_an_optional_actor(
    schemas: dict[str, Any], registry: Registry
) -> None:
    v = _validator(schemas["https://schemas.base.internal/c6_provenance.schema.json"], registry)
    v.validate(_valid_c6_instance())  # a record from before 0.19.0, or a system job
    v.validate({**_valid_c6_instance(), "actor": {"account_id": "acct-1"}})
    v.validate({**_valid_c6_instance(), "actor": {"account_id": "acct-1", "session_id": _SID}})


def test_c6_provenance_refuses_an_actor_without_its_account_or_with_more(
    schemas: dict[str, Any], registry: Registry
) -> None:
    v = _validator(schemas["https://schemas.base.internal/c6_provenance.schema.json"], registry)
    for actor in ({"session_id": _SID}, {"account_id": "acct-1", "name": "A Person"}):
        with pytest.raises(ValidationError):
            v.validate({**_valid_c6_instance(), "actor": actor})


def test_c6_query_reads_by_account_or_by_login_session_alone(registry: Registry) -> None:
    for f in ({"account_id": "acct-1"}, {"session_id": _SID}):
        _c6q("query", registry).validate({"request_id": _RID, "filter": f, "limit": 50})
