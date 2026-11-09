"""M67H6Q3B — production job scope and source-evidence pass-through.

WHAT THIS PROVES
================
The production composition accepts an explicit, server-validated connection scope:
  * a one-connection scope packages ONLY that connection's recorded, 7AG-verified artifacts;
  * every other known connection is named EXCLUDED in the response scope and the package
    manifest, and is never accepted, packaged or uploaded;
  * a two-connection scope packages both connections' eight recorded artifacts in one
    composition, with no excluded connection;
  * supplied engineering limitations and the source-evidence observations survive into the
    package manifest;
  * empty, duplicate and malformed scopes are refused at the request boundary.

WHAT IS NOT PROVEN
==================
The two-connection package is proven at the COMPOSITION level, not through a second HTTP
resolve. A second resolve replays the persisted chain, which (by design) carries only the
nine-field projection and no 7AD/7AE/7AF/7AG stage objects; 7AQ therefore cannot accept the
first connection in a later request. That is the documented resumption blocker, not a scope
defect. The package is not engineering approval or fabrication readiness.
"""
from __future__ import annotations

import dataclasses
import os
import types

import pytest

os.environ.setdefault("SUPABASE_URL", "https://scope-test.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "test-service-role")
os.environ.setdefault("SUPABASE_ANON_KEY", "test-anon")

from app import production_review_resolution as resolution  # noqa: E402
from app.accuracy.selby_sheet_005_package import UNVERIFIED_ITEMS  # noqa: E402
from app.production_fabrication_artifact import (  # noqa: E402
    connection_artifact_segment,
    durable_object_path,
)
from tests import test_real_world_selby_sheet_005_complete as selby  # noqa: E402
from tests.test_real_world_production_package_composition import (  # noqa: E402
    PROJECT_UUID,
    USER_UUID,
    _ArtifactClient,
    _Storage,
)

# The storage identity is a canonical UUID; the Selby workflow's own project id is a
# human label ("PROJ-7AV-SELBY"), which the artifact path deliberately refuses.
PROJECT = PROJECT_UUID


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return selby._build(tmp_path_factory.mktemp("m67h6q3b-selby"))


def _ids(built):
    return tuple(connection.package_id for connection in built.workflow.connections)


def _compose(built, tmp_path, *, scope, addressed, durable_paths=None,
             source_material_list=None, source_issue=None, general_notes=(),
             project_name=None):
    storage = _Storage()
    client = _ArtifactClient(storage)
    segment = connection_artifact_segment(addressed, None, built.workflow.revision)
    durable = durable_object_path(USER_UUID, PROJECT, segment)
    paths = durable_paths
    if paths is None:
        paths = {}
        for package_id in scope:
            selected_segment = connection_artifact_segment(
                package_id, None, built.workflow.revision)
            paths[package_id] = durable_object_path(
                USER_UUID, PROJECT, selected_segment)
    delivery = resolution.compose_production_package(
        built.workflow,
        project_id=PROJECT,
        user_id=USER_UUID,
        package_id=addressed,
        review_instance_id=None,
        working_root=tmp_path / "package-work",
        artifact_client=client,
        connection_artifact_durable_path=durable,
        connection_artifact_segment=segment,
        pointer_recorded=True,
        engineering_limitations=UNVERIFIED_ITEMS,
        scope_package_ids=scope,
        source_material_list=source_material_list,
        source_issue=source_issue,
        general_notes=general_notes,
        project_name=project_name,
        connection_durable_paths=paths,
        connection_pointer_recorded={package_id: True for package_id in scope},
    )
    return delivery, storage


def _body(**extra):
    body = {
        "expected_revision": 0,
        "resolutions": [{
            "task_id": "task", "task_type": "TYPE", "answer_type": "ANSWER",
            "answer": True, "evidence": "",
        }],
    }
    body.update(extra)
    return body


def test_the_selby_workflow_has_two_connections(built):
    assert len(built.workflow.connections) == 2
    assert len(set(_ids(built))) == 2


def test_one_connection_scope_packages_only_the_selected_connection(built, tmp_path):
    addressed, other = _ids(built)
    delivery, storage = _compose(
        built, tmp_path, scope=(addressed,), addressed=addressed)

    assert delivery.status == "READY"
    assert delivery.delivery_status == "COMPLETE"
    assert delivery.acceptance_status == "ACCEPTED"
    assert delivery.failures == ()
    assert len(delivery.artifacts) == 3
    assert all(artifact.uploaded for artifact in delivery.artifacts)

    manifest = delivery.manifest
    assert manifest["scope"]["package_ids"] == [addressed]
    assert manifest["scope"]["excluded_package_ids"] == [other]
    excluded = manifest["scope"]["excluded_connections"]
    assert [entry["package_id"] for entry in excluded] == [other]
    assert excluded[0]["evaluated"] is False
    assert excluded[0]["reason_code"] == "EXCLUDED_OUT_OF_REQUESTED_SCOPE"
    assert manifest["scope"]["project_wide_acceptance"] is False

    drawings = manifest["drawings"]
    assert len(drawings) == 3
    assert all(drawing["connection_id"] != built.workflow.connections[1].connection_id
               for drawing in drawings)
    assert not any(drawing["drawing_number"].startswith("STEELSPEC-002")
                   for drawing in drawings)
    assert len(storage.uploads) == 3

    # Limitations and the honest readiness flags survive.
    for limitation in UNVERIFIED_ITEMS:
        assert limitation in delivery.limitations
        assert limitation in manifest["readiness"]["engineering_limitations"]
    assert manifest["readiness"]["engineering_approved"] is False
    assert manifest["readiness"]["fabrication_ready"] is False


def test_two_connection_scope_packages_eight_artifacts(built, tmp_path):
    first, second = _ids(built)
    delivery, storage = _compose(
        built, tmp_path, scope=(first, second), addressed=first)

    assert delivery.status == "READY"
    assert delivery.delivery_status == "COMPLETE"
    assert delivery.acceptance_status == "ACCEPTED"
    assert len(delivery.artifacts) == 8
    assert all(artifact.uploaded for artifact in delivery.artifacts)
    assert len(storage.uploads) == 8

    manifest = delivery.manifest
    assert manifest["scope"]["package_ids"] == [first, second]
    assert manifest["scope"]["excluded_package_ids"] == []
    assert manifest["scope"]["excluded_connections"] == []
    assert len(manifest["drawings"]) == 8
    connection_ids = {drawing["connection_id"] for drawing in manifest["drawings"]}
    assert connection_ids == {
        connection.connection_id for connection in built.workflow.connections}

    # The source evidence the Selby offline build supplied is present in the observed
    # title-block facts; nothing was re-derived or invented by the scope path.
    observed = [drawing["observed"] for drawing in manifest["drawings"]]
    assert any(entry.get("source_document_sha256") == selby.SOURCE_DOCUMENT_SHA256
               for entry in observed)
    assert any(entry.get("source_material_list_citation_full")
               == selby.SOURCE_MATERIAL_LIST_CITATION for entry in observed)
    assert any(entry.get("project_name") == selby.SOURCE_PROJECT_NAME
               for entry in observed)


def test_a_scoped_connection_without_its_own_durable_artifact_is_refused(built, tmp_path):
    first, second = _ids(built)
    only_first = {
        first: durable_object_path(
            USER_UUID, PROJECT,
            connection_artifact_segment(first, None, built.workflow.revision))}
    delivery, storage = _compose(
        built, tmp_path, scope=(first, second), addressed=first,
        durable_paths=only_first)
    assert delivery.status == "NOT_ATTEMPTED"
    assert delivery.acceptance_status is None
    assert delivery.artifacts == ()
    assert storage.uploads == []
    assert delivery.reason_code == "PACKAGE_NOT_ATTEMPTED_NO_DURABLE_ARTIFACT"
    assert delivery.failures == ()


def test_supplied_source_evidence_reaches_the_package_and_provenance(built, tmp_path):
    addressed = _ids(built)[0]
    delivery, _storage = _compose(
        built, tmp_path, scope=(addressed,), addressed=addressed,
        source_material_list=selby.SOURCE_MATERIAL_LIST,
        source_issue=selby.SELBY_SHEET_005_REV_A_ISSUE,
        general_notes=selby.GENERAL_NOTES,
        project_name=selby.SOURCE_PROJECT_NAME)
    assert delivery.status == "READY"
    assert delivery.provenance["source_issue_identity"] == "SUPPLIED"
    assert delivery.provenance["source_material_list"] == "SUPPLIED"
    assert delivery.provenance["source_notes"] == "SUPPLIED"
    assert delivery.provenance["project_name"] == "SUPPLIED"
    # The offline Selby collection does not carry a server document hash; the provenance
    # must say so rather than claiming a server binding it does not have.
    assert delivery.provenance["server_document_sha256_bound"] is False


def _workflow_with_extraction(server_sha, *, drawing_number="005", revision="A",
                              page=5, drawing_id="doc-uuid"):
    extraction = types.SimpleNamespace(
        source_drawing_id=drawing_id, source_page=page,
        drawing_number=drawing_number, source_revision=revision)
    candidate = types.SimpleNamespace(
        review_package_id="RP-0001", extraction=extraction)
    return types.SimpleNamespace(collection=types.SimpleNamespace(
        source_document_sha256=server_sha, candidates=(candidate,)))


def _issue(**overrides):
    payload = {
        "document_sha256": "a" * 64,
        "drawing_number": "005",
        "revision": "A",
        "issue_status": "UNKNOWN",
        "citation": "SELBY-C1136 sheet 005 rev A, page 5",
    }
    payload.update(overrides)
    return resolution.parse_resolution_request(_body(source_issue=payload))


def test_source_evidence_is_refused_when_the_server_identity_is_unavailable():
    workflow = types.SimpleNamespace(
        collection=types.SimpleNamespace(source_document_sha256=None))
    request = _issue()
    assert resolution._source_evidence_binding_failure(
        workflow, request, "RP-0001") == "server_source_identity_unavailable"


def test_source_evidence_hash_must_match_the_server_identity():
    workflow = _workflow_with_extraction("a" * 64)
    request = _issue(document_sha256="b" * 64)
    assert resolution._source_evidence_binding_failure(
        workflow, request, "RP-0001") == (
        "source_issue_document_sha256_mismatch")


def test_source_issue_drawing_number_is_bound_to_the_recorded_extraction():
    workflow = _workflow_with_extraction("a" * 64, drawing_number="005")
    request = _issue(drawing_number="006")
    assert resolution._source_evidence_binding_failure(
        workflow, request, "RP-0001") == "source_issue_drawing_number_mismatch"


def test_source_issue_revision_is_bound_to_the_recorded_extraction():
    workflow = _workflow_with_extraction("a" * 64, revision="A")
    request = _issue(revision="2")
    assert resolution._source_evidence_binding_failure(
        workflow, request, "RP-0001") == "source_issue_revision_mismatch"


def test_source_material_list_page_is_bound_to_the_recorded_extraction():
    workflow = _workflow_with_extraction("a" * 64, page=5)
    request = types.SimpleNamespace(
        source_issue=None,
        source_material_list=types.SimpleNamespace(
            source_document_sha256="a" * 64, source_page=6,
            source_drawing_id=None),
    )
    assert resolution._source_evidence_binding_failure(
        workflow, request, "RP-0001") == "source_material_list_page_mismatch"


def test_source_material_list_drawing_id_is_bound_to_the_recorded_extraction():
    workflow = _workflow_with_extraction("a" * 64, drawing_id="doc-uuid")
    request = types.SimpleNamespace(
        source_issue=None,
        source_material_list=types.SimpleNamespace(
            source_document_sha256="a" * 64, source_page=5,
            source_drawing_id="other-doc"),
    )
    assert resolution._source_evidence_binding_failure(
        workflow, request, "RP-0001") == (
        "source_material_list_drawing_id_mismatch")


def test_a_matching_source_identity_is_accepted():
    workflow = _workflow_with_extraction("a" * 64)
    assert resolution._source_evidence_binding_failure(
        workflow, _issue(), "RP-0001") is None


def test_notes_only_provenance_does_not_claim_a_source_hash():
    provenance = resolution.package_provenance((), general_notes=("A NOTE",))
    assert provenance["source_notes"] == "SUPPLIED"
    assert provenance["source_document_sha256"] == "NOT_ASSERTED"
    assert provenance["source_issue_identity"] == "NOT_ASSERTED"
    assert "was compared" not in provenance["statement"]


def test_project_name_only_provenance_does_not_claim_a_source_hash():
    provenance = resolution.package_provenance((), project_name="Selby Square")
    assert provenance["project_name"] == "SUPPLIED"
    assert provenance["source_document_sha256"] == "NOT_ASSERTED"


def test_bound_provenance_reports_the_server_bound_hash():
    provenance = resolution.package_provenance(
        (),
        source_issue=types.SimpleNamespace(
            document_sha256="a" * 64, revision="A"),
        server_document_sha256="a" * 64,
    )
    assert provenance["source_issue_identity"] == (
        "SUPPLIED_REVIEWER_ATTESTED_SERVER_HASH_BOUND")
    assert provenance["source_document_sha256"] == (
        "SUPPLIED_REVIEWER_ATTESTED_SERVER_HASH_BOUND")
    assert provenance["server_document_sha256_bound"] is True


@pytest.mark.parametrize("message", [
    "the source material list does not bind to the connection's recorded source address",
    "the extraction states drawing '005' but the supplied source issue is drawing '006'",
    "the supplied source issue states revision '2' but the recorded revision is 'A'",
    "a source-supported project display name is supported only on a multi-member sheet",
    "a source-stated sheet material list is supported only on a multi-member sheet",
])
def test_real_resolver_source_messages_are_classified_as_source_evidence(message):
    assert resolution._is_source_evidence_stage_failure(ValueError(message)) is True


def test_an_unrelated_stage_failure_is_not_relabelled_as_source_evidence():
    assert resolution._is_source_evidence_stage_failure(
        ValueError("[7AA_PLATE_JOINT] no decision reader was supplied")) is False


def test_scope_parser_accepts_a_declared_scope():
    request = resolution.parse_resolution_request(
        _body(scope_package_ids=["RP-0002", "RP-0001"]))
    assert request.scope_package_ids == ("RP-0002", "RP-0001")


@pytest.mark.parametrize("scope", [[], ["RP-0001", "RP-0001"], "RP-0001", [""], [None]])
def test_scope_parser_refuses_empty_duplicate_or_malformed_scopes(scope):
    with pytest.raises(resolution.ResolutionInputRefused) as refused:
        resolution.parse_resolution_request(_body(scope_package_ids=scope))
    assert refused.value.code == resolution.INPUT_REFUSED_PACKAGE_SCOPE


def test_no_scope_keeps_the_legacy_request_shape():
    request = resolution.parse_resolution_request(_body())
    assert request.scope_package_ids is None
    assert request.source_material_list is None
    assert request.source_issue is None
    assert request.general_notes == ()
    assert request.project_name is None


def test_source_evidence_and_assembly_reference_are_mutually_exclusive():
    with pytest.raises(resolution.ResolutionInputRefused) as refused:
        resolution.parse_resolution_request(_body(
            assembly_reference="ASSY-1",
            general_notes=["ALL WELDS 6 mm FWAR UNO"],
            general_notes_source="sheet 005 notes block",
        ))
    assert refused.value.code == resolution.INPUT_REFUSED_SOURCE_EVIDENCE


def test_general_notes_require_their_source():
    with pytest.raises(resolution.ResolutionInputRefused) as refused:
        resolution.parse_resolution_request(_body(general_notes=["A NOTE"]))
    assert refused.value.code == resolution.INPUT_REFUSED_SOURCE_EVIDENCE
