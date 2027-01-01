"""Contract tests (shared by all workstreams). Synthetic data only."""

import json
from pathlib import Path

import jsonschema
import pytest
import yaml

import contracts
from contracts import (
    CATEGORIES, SAFE_HARBOR_IDENTIFIERS, TOKENIZED_CATEGORIES, CanonicalDocument, ContentUnit,
    DocumentAdapter, ExportWriter, Finding, GateState, JobState, Locator, PrivacyEngine,
    TokenVault, can_transition,
)

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "contracts/schemas/report.schema.json").read_text())
EXAMPLE = json.loads((ROOT / "contracts/examples/report.summary.example.json").read_text())
SHA = "0" * 64


def _doc():
    return CanonicalDocument(
        job_id="job-1", source_type="docx", sha256=SHA,
        units=[ContentUnit("u0001", "Patient: Maria Gonzalez", Locator("docx_part", part="body", paragraph=0)),
               ContentUnit("u0002", "Dr. Sample", Locator("metadata", field="author"), hidden=True),
               ContentUnit("u0003", "4482913", Locator("csv_cell", row=1, col=0), column_category="MRN")])


def test_contract_version_is_semver():
    parts = contracts.CONTRACT_VERSION.split(".")
    assert len(parts) == 3 and all(p.isdigit() for p in parts)


def test_canonical_document_round_trip_and_valid():
    doc = _doc()
    assert doc.validate() == []
    again = CanonicalDocument.from_dict(json.loads(json.dumps(doc.to_dict())))
    assert again == doc


@pytest.mark.parametrize("unit, problem", [
    (ContentUnit("x", "t", Locator("csv_cell", row=1)), "csv_cell locator needs row and col"),
    (ContentUnit("x", "t", Locator("page_block")), "page_block locator needs page"),
    (ContentUnit("x", "t", Locator("metadata", field="author"), hidden=False), "metadata units must be hidden"),
])
def test_canonical_document_validation_catches_bad_locators(unit, problem):
    doc = CanonicalDocument("j", "pdf", SHA, [unit])
    assert any(problem in p for p in doc.validate())


def test_duplicate_unit_ids_rejected():
    u = ContentUnit("u1", "a", Locator("text"))
    assert "duplicate unit_id" in CanonicalDocument("j", "txt", SHA, [u, u]).validate()


def test_safe_harbor_list_has_18_identifiers():
    assert list(SAFE_HARBOR_IDENTIFIERS) == [chr(c) for c in range(ord("A"), ord("S"))]


def test_categories_map_to_valid_refs_and_tokenized_subset():
    assert all(ref is None or ref in SAFE_HARBOR_IDENTIFIERS for ref in CATEGORIES.values())
    assert TOKENIZED_CATEGORIES <= set(CATEGORIES)
    assert not {"DATE", "AGE", "ZIP"} & TOKENIZED_CATEGORIES      # generalized, never tokenized (SEC-6)


def test_engine_taxonomy_matches_contract_categories():
    """Dev 1's taxonomy must use exactly the contract's categories and Safe Harbor letters."""
    from deid.taxonomy import SAFE_HARBOR_CATEGORY
    assert set(SAFE_HARBOR_CATEGORY) == set(CATEGORIES)
    assert SAFE_HARBOR_CATEGORY == CATEGORIES


def test_finding_validates_category_and_offsets():
    f = Finding("f1", "u0001", 9, 23, "PATIENT", 0.9, ["rules"], "auto", "[PATIENT-7K3Q9F]")
    assert f.safe_harbor_ref == "A"
    with pytest.raises(ValueError):
        Finding("f2", "u0001", 5, 5, "PATIENT", 0.9, ["rules"], "auto", "x")
    with pytest.raises(ValueError):
        Finding("f3", "u0001", 0, 3, "NOT_A_CATEGORY", 0.9, ["rules"], "auto", "x")


def test_job_transitions_fail_closed():
    assert can_transition(JobState.DRAFT, JobState.DETECTED)
    assert can_transition(JobState.APPROVED, JobState.NEEDS_REVIEW)        # failed export re-scan (R5.4)
    assert not can_transition(JobState.DRAFT, JobState.APPROVED)
    assert not can_transition(JobState.NEEDS_REVIEW, JobState.EXPORTED)    # must approve first (R5.1)
    assert all(not can_transition(JobState.BLOCKED, s) for s in JobState)  # blocked is terminal (SEC-10)
    assert {g.value for g in GateState} == {"PASS", "REVIEW", "BLOCK"}


def test_report_schema_is_valid_and_example_validates():
    jsonschema.Draft202012Validator.check_schema(SCHEMA)
    jsonschema.validate(EXAMPLE, SCHEMA)
    assert len(EXAMPLE["hipaa_checks"]) == 18


def test_summary_report_must_not_carry_detailed_findings():
    bad = dict(EXAMPLE, detailed_only={"findings": []})
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, SCHEMA)


def test_report_policy_never_claims_compliance():
    enum = SCHEMA["properties"]["document"]["properties"]["policy"]["enum"]
    assert all("compliant" not in p.lower() and "de-identified" not in p.lower() for p in enum)


def test_openapi_parses_and_covers_spec_endpoints():
    spec = yaml.safe_load((ROOT / "contracts/api/openapi.yaml").read_text())
    assert spec["openapi"].startswith("3.1")
    expected = {"/health", "/jobs", "/jobs/{job_id}", "/jobs/{job_id}/view", "/jobs/{job_id}/findings/{finding_id}",
                "/jobs/{job_id}/findings", "/jobs/{job_id}/approve", "/jobs/{job_id}/export",
                "/jobs/{job_id}/report", "/restore"}
    assert expected <= set(spec["paths"])
    assert spec["paths"]["/jobs/{job_id}/view"]["get"]["x-contains-phi"] is True
    assert spec["paths"]["/restore"]["post"]["x-contains-phi"] is True


def test_protocols_are_runtime_checkable():
    class FakeAdapter:
        source_type = "txt"
        def read(self, data, job_id): ...
    assert isinstance(FakeAdapter(), DocumentAdapter)
    assert not isinstance(object(), PrivacyEngine)
    assert not isinstance(object(), ExportWriter)
    assert not isinstance(object(), TokenVault)


# -- contract 0.2.0: vault access, report.pdf, export re-scan path, export header, whole-unit category --
def _api():
    return yaml.safe_load((ROOT / "contracts/api/openapi.yaml").read_text())


def test_r5_4_failed_export_rescan_returns_any_released_job_to_review():
    assert can_transition(JobState.APPROVED, JobState.NEEDS_REVIEW)
    assert can_transition(JobState.EXPORTED, JobState.NEEDS_REVIEW)        # repeat download that fails the re-scan
    assert not can_transition(JobState.EXPORTED, JobState.APPROVED)        # never straight back to approved
    assert contracts.EXPORT_RESCAN_REASON == "export_rescan"
    export = _api()["paths"]["/jobs/{job_id}/export"]["post"]
    assert "export_rescan" in export["responses"]["409"]["description"]


def test_r5_5_export_writer_takes_an_optional_header_line():
    import inspect
    header = inspect.signature(ExportWriter.write).parameters["header"]
    assert header.default is None
    line = contracts.export_header_text("2026-11-11", "1.2.0")
    assert line == "Safe Harbor candidate, 2026-11-11, engine 1.2.0"
    assert "compliant" not in line.lower() and "de-identified" not in line.lower()
    with pytest.raises(ValueError):
        contracts.export_header_text("11/11/2026", "1.2.0")
    with pytest.raises(ValueError):
        contracts.export_header_text("2026-11-11", "1.2.0\nMaria Gonzalez")


def test_r3_3_whole_unit_category_is_allowed_on_any_unit_and_checked():
    ok = ContentUnit("u1", "Dana Whitfield", Locator("metadata", field="author"), hidden=True, column_category="PERSON")
    assert CanonicalDocument("j", "docx", SHA, [ok]).validate() == []
    bad = ContentUnit("u1", "x", Locator("text"), column_category="NOT_A_CATEGORY")
    assert any("column_category" in p for p in CanonicalDocument("j", "txt", SHA, [bad]).validate())


def test_r7_vault_states_errors_and_protocol():
    from contracts import VAULT_ERROR_CODES, VaultAccess, VaultError, VaultState
    assert {s.value for s in VaultState} == {"not_set_up", "locked", "unlocked"}
    err = VaultError("pin_locked", retry_after_seconds=300)
    assert err.code == "pin_locked" and err.retry_after_seconds == 300
    assert str(err) == "pin_locked"                       # never carries a PIN, passphrase or value
    with pytest.raises(ValueError):
        VaultError("something_else")
    assert VAULT_ERROR_CODES == {"vault_not_set_up", "vault_exists", "vault_locked", "wrong_pin", "pin_locked",
                                 "recovery_failed", "recovery_locked", "invalid_pin", "invalid_retention",
                                 "invalid_token", "recovery_needed", "wrong_password", "password_locked", "password_needed",
                                 "invalid_password", "no_pin", "vault_other_version", "vault_damaged",
                                 "key_store_unavailable"}
    assert not isinstance(object(), VaultAccess)
    names = {"state", "setup", "unlock", "lock", "close", "check_pin", "change_pin", "sign_in", "choose_password", "change_password", "recover", "retention_days",
             "set_retention_days", "delete_patient", "purge_if_due"}
    assert names <= set(dir(VaultAccess))


def test_r7_openapi_vault_endpoints_and_secret_marks():
    from contracts import VAULT_ERROR_CODES, VaultState
    spec = _api()
    paths = spec["paths"]
    expected = {"/vault", "/vault/setup", "/vault/sign-in", "/vault/password", "/vault/unlock", "/vault/lock", "/vault/pin", "/vault/recover",
                "/vault/retention", "/vault/patients/delete"}
    assert expected <= set(paths)
    schemas = spec["components"]["schemas"]
    assert set(schemas["VaultState"]["enum"]) == {s.value for s in VaultState}
    assert VAULT_ERROR_CODES <= set(schemas["Problem"]["properties"]["code"]["x-vault-codes"])
    assert "retry_after_seconds" in schemas["Problem"]["properties"]
    # every call that carries a PIN, a recovery passphrase or a token in its body or response is marked
    for path in ("/vault/setup", "/vault/sign-in", "/vault/password", "/vault/unlock", "/vault/pin", "/vault/recover", "/vault/patients/delete", "/restore"):
        assert paths[path]["post"]["x-contains-secret"] is True, path
    # the retention period has no default (D-8) and setup returns the recovery passphrase once (R7.5)
    setup = paths["/vault/setup"]["post"]
    body = setup["requestBody"]["content"]["application/json"]["schema"]
    assert set(body["required"]) == {"password", "pin", "retention_days"} and "default" not in body["properties"]["retention_days"]
    assert "recovery_passphrase" in setup["responses"]["201"]["content"]["application/json"]["schema"]["required"]
    # a patient token never travels in a URL
    assert not any("{token}" in p for p in paths)
    # without an unlocked vault there are no tokens, so uploads and restore are refused
    assert "423" in paths["/jobs"]["post"]["responses"] and "423" in paths["/restore"]["post"]["responses"]


def test_r6_openapi_report_json_and_pdf():
    paths = _api()["paths"]
    report = paths["/jobs/{job_id}/report"]["get"]
    assert report["responses"]["200"]["content"]["application/json"]["schema"]["$ref"] == "../schemas/report.schema.json"
    assert report["x-contains-phi-when"] == "variant=detailed"
    pdf = paths["/jobs/{job_id}/report.pdf"]["get"]
    assert "application/pdf" in pdf["responses"]["200"]["content"]
    assert not pdf.get("parameters")                                   # summary only: no variant choice (R6.2)
    assert "x-contains-phi" not in pdf


def test_d65_openapi_says_where_the_server_is_and_what_became_of_names_brought_over():
    schemas = _api()["components"]["schemas"]
    assert {"here", "names_here", "names_open_with", "address", "clinic", "lost", "mode"} == set(schemas["Connection"]["properties"])
    assert schemas["NamesBrought"]["required"] == list(schemas["NamesBrought"]["properties"]) == ["added", "already", "left", "deleted", "clashes"]


def test_openapi_version_matches_contract_version():
    assert _api()["info"]["version"] == contracts.CONTRACT_VERSION == "0.19.0"   # 0.19.0: a password opens the vault, the PIN opens it again after a lock (F-08). 0.18.0: the server set up from the app, names brought over (D-65). 0.17.0: what the dashboard is given (D-64)


# -- contract 0.3.0: same file type out, the reviewer's Keep is final (D-25) --
def test_r5_2_d25_default_download_is_the_same_type_as_the_source():
    assert set(contracts.EXPORT_FORMATS) == {"txt", "docx", "pdf", "csv", "xlsx", "json", "image"}
    for source_type, formats in contracts.EXPORT_FORMATS.items():
        if source_type != "image":                                        # a picture: its own type, png, jpg or tiff
            assert formats[0] == source_type                              # default: same type in, same type out
        assert len(set(formats)) == len(formats)
    assert contracts.EXPORT_FORMATS["image"][:3] == ("png", "jpg", "tiff")
    assert contracts.EXPORT_FORMATS["csv"] == ("csv",)                     # CSV keeps exactly the source columns
    for source_type in ("txt", "docx", "pdf", "xlsx", "json", "image"):
        assert "csv" not in contracts.EXPORT_FORMATS[source_type]


def test_d40_the_engine_service_offers_only_formats_the_contract_lists():
    from app.engine import registry
    assert set(registry.EXPORT_FORMATS) == set(contracts.EXPORT_FORMATS)
    for source_type, formats in registry.EXPORT_FORMATS.items():
        assert set(formats) == set(contracts.EXPORT_FORMATS[source_type]), source_type
    for kind, formats in registry.FORMATS_BY_KIND.items():
        assert formats[0] == kind                                         # D-33: the file's own type first
        assert set(formats) <= set(contracts.EXPORT_FORMATS[registry.SOURCE_TYPES[kind]])


def test_r5_2_d25_api_lists_every_download_format_and_its_media_type():
    export = _api()["paths"]["/jobs/{job_id}/export"]["post"]
    enum = export["requestBody"]["content"]["application/json"]["schema"]["properties"]["format"]["enum"]
    assert set(enum) == {f for formats in contracts.EXPORT_FORMATS.values() for f in formats}
    media = export["responses"]["200"]["content"]
    assert "application/pdf" in media
    assert "application/vnd.openxmlformats-officedocument.wordprocessingml.document" in media


def test_r5_4_d25_rescan_takes_the_result_so_kept_text_is_permitted():
    import inspect
    params = inspect.signature(PrivacyEngine.rescan_export).parameters
    assert list(params) == ["self", "data", "result", "table"]            # table: a sheet read back as CSV (D-27)
    assert params["result"].default is None and params["table"].default is None


def test_r5_2_d25_export_not_possible_is_a_value_error_the_service_can_tell_apart():
    assert issubclass(contracts.ExportNotPossible, ValueError)
    assert contracts.ExportNotPossible is not ValueError


# -- contract 0.4.0: Excel files, task history, preferences, Test lab (D-35, D-37) --
def _record(**changes):
    record = {"task_id": "T-7K3Q9FA2", "created_at": "2026-11-25T22:00:00+00:00",
              "updated_at": "2026-11-25T22:05:00+00:00", "source": "xlsx", "state": "EXPORTED", "gate": "PASS",
              "entities": 12, "by_category": {"PATIENT": 3, "DATE": 9}, "review_open": 0, "kept": 1, "removed": 2,
              "added": 1, "residual": 0, "downloads": 1, "last_format": "xlsx", "approved": True,
              "engine_version": "1.2.0"}
    record.update(changes)
    return record


def test_xlsx_is_a_source_type_with_an_xlsx_download_first():
    assert contracts.EXPORT_FORMATS["xlsx"][0] == "xlsx"
    media = _api()["paths"]["/jobs/{job_id}/export"]["post"]["responses"]["200"]["content"]
    assert "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" in media


def test_an_xlsx_cell_locator_needs_its_sheet_row_and_column():
    from contracts import CanonicalDocument, ContentUnit, Locator
    good = CanonicalDocument("j", "xlsx", "0" * 64, [ContentUnit("u1", "x", Locator("xlsx_cell", table=0, row=0, col=0))])
    bad = CanonicalDocument("j", "xlsx", "0" * 64, [ContentUnit("u1", "x", Locator("xlsx_cell", row=0, col=0))])
    assert good.validate() == [] and bad.validate()


def test_invariant_3_a_history_record_has_only_fixed_shape_fields():
    assert contracts.validate_history_record(_record()) == []
    for changes in ({"file_name": "smith.docx"}, {"task_id": "smith-john"}, {"source": "Smith letter"},
                    {"by_category": {"PATIENT": "John Smith"}}, {"by_category": {"Smith": 1}},
                    {"engine_version": "John Smith 1"}, {"entities": -1}, {"approved": "yes"},
                    {"last_format": "exe"}, {"created_at": "yesterday"}):
        assert contracts.validate_history_record(_record(**changes)), changes


def test_history_and_preferences_routes_are_in_the_api():
    api = _api()
    paths, schemas = api["paths"], api["components"]["schemas"]
    for path in ("/history", "/history/{task_id}/audit", "/preferences", "/testlab/runs", "/testlab/runs/{run_id}",
                 "/testlab/sample"):
        assert path in paths
    assert set(schemas["HistoryRecord"]["required"]) == contracts.HISTORY_FIELDS
    assert schemas["HistoryRecord"]["additionalProperties"] is False
    assert set(schemas["Preferences"]["properties"]) == set(contracts.DEFAULT_PREFERENCES)
    assert "x-contains-phi" not in paths["/history"]["get"]
    assert "task_id" in schemas["Job"]["properties"] and "task_id" not in schemas["Job"]["required"]


def test_preferences_are_validated_and_completed():
    prefs = contracts.validate_preferences({"language": "zh-CN", "default_formats": {"docx": "md"}})
    assert prefs["language"] == "zh-CN" and prefs["default_formats"]["docx"] == "md"
    assert prefs["default_formats"]["pdf"] == "same" and prefs["history_retention_days"] == 30   # same: the file's type
    assert contracts.validate_preferences({"default_formats": {"image": "pdf"}})["default_formats"]["image"] == "pdf"
    for bad in ({"language": "fr"}, {"default_formats": {"csv": "docx"}}, {"default_formats": {"gif": "same"}},
                {"history_retention_days": 0},
                {"history_retention_days": True}, {"clipboard_warning": "no"}, {"theme": "dark"}):
        with pytest.raises(ValueError):
            contracts.validate_preferences(bad)


def test_contract_0_6_0_changes():
    """D-44: the wait after five wrong PINs on the status, the count of codes a page download
    cannot show, the recovery wait, and an upper limit for the retention period."""
    assert _api()["components"]["schemas"]["RetentionDays"]["maximum"] == 3650
    schemas = _api()["components"]["schemas"]
    assert schemas["VaultStatus"]["properties"]["wait_seconds"]["type"] == "integer"
    assert "wait_seconds" not in schemas["VaultStatus"]["required"]
    assert schemas["Job"]["properties"]["page_codes_short"]["type"] == "integer"
    assert "page_codes_short" not in schemas["Job"]["required"]
    from contracts import VAULT_ERROR_STATUS
    assert VAULT_ERROR_STATUS["recovery_locked"] == 423


def test_contract_0_7_0_changes():
    """D-45: the shared table vocabulary, shapes apart from pictures, table cells on PDF pages."""
    from contracts import CanonicalDocument, ContentUnit, Locator, Page
    from contracts.tables import clinical_header, find_header_row, header_category, key_value_table, measure_like
    assert header_category("Patient name") == "PATIENT" and header_category("Ordering physician") == "DOCTOR"
    assert clinical_header("BP") and measure_like("128/82") and not measure_like("4482913")
    assert find_header_row({0: {0: "Labs"}, 1: {0: "MRN", 1: "Result"}, 2: {0: "4482913", 1: "18"}}) == 1
    assert key_value_table({0: {0: "MRN", 1: "4482913"}, 1: {0: "Weight", 1: "71 kg"}})
    doc = CanonicalDocument("job-c", "pdf", "0" * 64,
                            [ContentUnit("u1", "Dose", Locator("page_block", page=1, bbox=(1, 1, 2, 2), table=0, row=0, col=1))],
                            pages=[Page(1, 612, 792, pictures=((1, 1, 5, 5),), drawings=((10, 10, 40, 40),))])
    assert doc.validate() == []
    again = CanonicalDocument.from_dict(doc.to_dict())
    assert again.pages[0].drawings == ((10, 10, 40, 40),) and again.units[0].locator.table == 0


def test_contract_0_8_0_changes():
    """D-46: editing in the document's own layout, and files checked in the background."""
    from contracts import CATEGORIES, TOKENIZED_CATEGORIES, Cancelled, JobState, WordingRefused, can_transition
    assert CATEGORIES["WORDING"] is None and "WORDING" not in TOKENIZED_CATEGORIES
    assert can_transition(JobState.DRAFT, JobState.PROCESSING) and can_transition(JobState.PROCESSING, JobState.DETECTED)
    assert not can_transition(JobState.PROCESSING, JobState.APPROVED)
    assert WordingRefused("PATIENT").category == "PATIENT" and issubclass(Cancelled, Exception)
    api = _api()
    schemas, paths = api["components"]["schemas"], api["paths"]
    assert "PROCESSING" in schemas["JobState"]["enum"] and "progress" in schemas["Job"]["properties"]
    actions = paths["/jobs/{job_id}/findings/{finding_id}"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    assert {"reopen", "retype"} <= set(actions["properties"]["action"]["enum"])
    add = paths["/jobs/{job_id}/findings"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    assert add["required"] == ["category"] and {"page", "box"} <= set(add["properties"])
    assert "/jobs/{job_id}/edits" in paths
    versions = [p for p in paths["/jobs/{job_id}/pages/{page}"]["parameters"] if p["name"] == "version"][0]
    assert "download" in versions["schema"]["enum"]
    assert any(p["name"] == "wait" for p in paths["/jobs"]["post"]["parameters"])


def test_contract_0_9_0_changes():
    """D-47: picture checks, table risk, the clinic's word lists."""
    from contracts import MARK_KINDS, CanonicalDocument, ContentUnit, Locator, Page
    assert MARK_KINDS == ("face", "barcode", "qr")
    doc = CanonicalDocument("job-m", "pdf", "0" * 64, [ContentUnit("u1", "x", Locator("page_block", page=1))],
                            pages=[Page(1, 612, 792, marks=(("face", (1, 2, 30, 40)),))])
    assert CanonicalDocument.from_dict(doc.to_dict()).pages[0].marks == (("face", (1, 2, 30, 40)),)
    api = _api()
    schemas, paths = api["components"]["schemas"], api["paths"]
    assert "marks" in schemas["PageView"]["properties"]
    assert set(schemas["TableRisk"]["required"]) >= {"applies", "k", "rows", "at_risk", "suggestions"}
    assert {"get", "post"} <= set(paths["/jobs/{job_id}/risk"]) and {"get", "put"} <= set(paths["/wordlists"])
    assert paths["/wordlists"]["get"]["x-contains-phi"] is True



def test_contract_0_10_0_changes():
    """D-49, D-50: labels in any writing; column decisions from the whole table; limits from security testing."""
    from contracts.tables import (column_categories, field_category, field_label_before, header_category, header_words,
                                  name_shaped, names_in_any_case)
    assert header_words("emergencyContactName") == ["emergency", "contact", "name"]
    assert header_category("pt_first_nm") == "PATIENT" and header_category("contact[0]/name/given[0]") == "PERSON"
    assert field_category("Name") == ("PATIENT", False) and field_category("Drug name") == (None, False)
    assert column_categories(["Name", "Dose", "Route"], {0: ["metformin"]}) == {0: None, 1: None, 2: None}
    assert column_categories(["Name", "MRN"], {0: ["will walker", "grace bell"]})[0] == "PATIENT"
    assert name_shaped("MAY STONE") and not name_shaped("breast cancer") and names_in_any_case(["will walker", "may case"])
    assert field_label_before("Emergency contact: ") == "PERSON"
    paths = _api()["paths"]
    assert "413" in paths["/jobs/{job_id}/pages/{page}"]["get"]["responses"]
    assert "413" in paths["/restore"]["post"]["responses"]


def test_contract_0_11_0_changes():
    """D-52: a vault whose key is not on this computer has its own code and a mark on the status, so
    the lock screen can offer the recovery passphrase; so have a vault from another version of the
    app and a key store that does not answer."""
    from contracts import VAULT_ERROR_STATUS, VaultAccess, VaultError
    assert VAULT_ERROR_STATUS["recovery_needed"] == 409
    assert VAULT_ERROR_STATUS["vault_other_version"] == 409
    assert VAULT_ERROR_STATUS["key_store_unavailable"] == 503
    assert str(VaultError("recovery_needed")) == "recovery_needed"
    assert "recovery_needed" in (VaultAccess.sign_in.__doc__ or "")
    api = _api()
    status = api["components"]["schemas"]["VaultStatus"]
    assert status["properties"]["recovery_needed"]["type"] == "boolean"
    assert "recovery_needed" not in status["required"]                   # present only when it is true
    paths = api["paths"]
    assert {"409", "503"} <= set(paths["/vault/unlock"]["post"]["responses"])
    assert {"409", "423", "503"} <= set(paths["/vault/recover"]["post"]["responses"])
    assert "503" in paths["/vault/setup"]["post"]["responses"] and "503" in paths["/vault/pin"]["post"]["responses"]


# -- contract 0.12.0: one decision per distinct value, remembered decisions (D-53) --
def test_d53_finding_carries_a_group_that_defaults_to_none():
    f = Finding("f1", "u0001", 0, 6, "PERSON", 0.5, ["rules"], "review", "[PERSON]")
    assert f.group is None and f.group_size == 1
    g = Finding("f2", "u0002", 0, 6, "PERSON", 0.5, ["rules"], "review", "[PERSON]", group="g1", group_size=10)
    assert (g.group, g.group_size) == ("g1", 10)


def test_d53_apply_decision_takes_a_scope_with_one_as_the_default():
    import inspect
    from contracts.interfaces import PrivacyEngine
    scope = inspect.signature(PrivacyEngine.apply_decision).parameters["scope"]
    assert scope.default == "one"


def test_d53_openapi_decision_scope_and_remember():
    body = _api()["paths"]["/jobs/{job_id}/findings/{finding_id}"]["post"]
    props = body["requestBody"]["content"]["application/json"]["schema"]["properties"]
    assert props["scope"]["enum"] == ["one", "same"] and props["scope"]["default"] == "one"
    assert props["remember"]["type"] == "boolean" and props["remember"]["default"] is False
    assert "409" in body["responses"]
    highlight = _api()["components"]["schemas"]["Highlight"]["properties"]
    assert {"group", "group_size", "ordinary_word"} <= set(highlight)
    remembered = _api()["components"]["schemas"]["WordLists"]["properties"]["remembered"]
    assert remembered["items"]["properties"]["action"]["enum"] == ["replace", "keep"]
    assert "remembered" not in _api()["components"]["schemas"]["WordLists"]["required"]   # optional: older callers work


# -- contract 0.13.0: one record per person (D-54) --
def test_d54_the_report_may_say_that_names_were_joined_across_files():
    import json
    from pathlib import Path
    schema = json.loads((Path(contracts.__file__).parent / "schemas" / "report.schema.json").read_text())
    assert "names_joined_across_files" in schema["properties"]["rules_applied"]["items"]["enum"]
