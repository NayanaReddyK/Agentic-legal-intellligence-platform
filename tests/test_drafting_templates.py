"""Every drafting template loads, fills all of its placeholders, and exports to DOCX."""

from __future__ import annotations

import io
import re

import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.agents import drafting
from app.auth.security import hash_password
from app.db.models import User
from app.db.session import Base, get_db
from app.main import app

LIBRARY = drafting.load_drafting_library()
TEMPLATE_IDS = sorted(LIBRARY["templates"])
PLACEHOLDER = re.compile(r"\{\{([a-zA-Z0-9_]+)\}\}")


def _filled_slots(template_id: str) -> dict[str, str]:
    return {slot: f"value-{slot}" for slot in LIBRARY["templates"][template_id]["slots"]}


def _docx_text(data: bytes) -> str:
    return "\n".join(p.text for p in Document(io.BytesIO(data)).paragraphs)


def test_report_contract_types_are_available() -> None:
    assert {"NDA-MUTUAL-01", "SERVICE-AGREEMENT-01", "LEAVE-LICENCE-01", "EMPLOYMENT-01"} <= set(TEMPLATE_IDS)


@pytest.mark.parametrize("template_id", TEMPLATE_IDS)
def test_template_clauses_exist_and_use_declared_slots(template_id: str) -> None:
    tpl = LIBRARY["templates"][template_id]
    declared = set(tpl["slots"])
    for ref in tpl["clauses"]:
        assert ref["id"] in LIBRARY["clauses"], f"{template_id} references missing clause {ref['id']}"
        for position in ("preferred", "fallback"):
            text = LIBRARY["clauses"][ref["id"]]["positions"][position]
            assert set(PLACEHOLDER.findall(text)) <= declared, f"{ref['id']} uses an undeclared slot"


@pytest.mark.parametrize("position", ["preferred", "fallback"])
@pytest.mark.parametrize("template_id", TEMPLATE_IDS)
def test_template_fills_every_placeholder_and_exports(template_id: str, position: str) -> None:
    slots = _filled_slots(template_id)
    res = drafting.generate_document_draft(template_id, slots, position=position)

    assert res["unfilled_slots"] == []
    assert res["consistency_passed"] is True
    assert "{{" not in res["draft_md"]
    assert "DRAFT: for lawyer review" in res["draft_md"]
    assert "lawyer approval" in res["draft_md"]
    if position == "preferred":
        for value in slots.values():
            assert value in res["draft_md"], f"{value} is declared but never rendered"

    text = _docx_text(drafting.export_draft_docx(LIBRARY["templates"][template_id]["title"], res["draft_md"]))
    assert "DRAFT: for lawyer review" in text
    assert slots[LIBRARY["templates"][template_id]["slots"][0]] in text


@pytest.mark.parametrize("template_id", TEMPLATE_IDS)
def test_template_marks_missing_facts(template_id: str) -> None:
    res = drafting.generate_document_draft(template_id, {})
    assert res["consistency_passed"] is False
    assert set(res["unfilled_slots"]) == set(LIBRARY["templates"][template_id]["slots"])
    assert "{{" not in res["draft_md"]


@pytest.mark.parametrize("template_id", ["LEAVE-LICENCE-01", "EMPLOYMENT-01"])
def test_new_templates_have_indian_law_and_stamp_duty_note(template_id: str) -> None:
    draft = drafting.generate_document_draft(template_id, _filled_slots(template_id))["draft_md"]
    assert "Arbitration and Conciliation Act, 1996" in draft
    assert "Governing Law and Jurisdiction" in draft
    assert "Stamp Duty and Registration" in draft
    assert "No duty amount is stated here" in draft
    assert not re.search(r"(?:INR|Rs\.?|₹)\s*\d", draft), "stamp-duty note must not state an amount"


def test_employment_template_has_no_post_employment_non_compete() -> None:
    draft = drafting.generate_document_draft("EMPLOYMENT-01", _filled_slots("EMPLOYMENT-01"))["draft_md"]
    assert "section 27 of the Indian Contract Act, 1872" in draft
    assert "no such restraint is imposed" in draft


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PRIVATE_UPLOAD_DIR", str(tmp_path / "private_uploads"))
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test_drafting.db'}", connect_args={"check_same_thread": False}, future=True
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    with TestingSession() as db:
        db.add(User(name="Lawyer A", email="lawyera@test.local", password_hash=hash_password("LawyerA123!"), role="lawyer"))
        db.commit()

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()


def test_drafting_endpoints_list_generate_and_export_every_template(client: TestClient) -> None:
    tok = client.post("/auth/login", json={"email": "lawyera@test.local", "password": "LawyerA123!"}).json()
    headers = {"Authorization": f"Bearer {tok['access_token']}"}

    listed = client.get("/drafting/templates", headers=headers)
    assert listed.status_code == 200
    by_id = {t["template_id"]: t for t in listed.json()}
    assert set(by_id) == set(TEMPLATE_IDS)

    for template_id in TEMPLATE_IDS:
        gen = client.post(
            "/drafting/generate",
            json={
                "template_id": template_id,
                "slots": {s: f"value-{s}" for s in by_id[template_id]["slots"]},
                "position": "preferred",
                "include_optional": [],
            },
            headers=headers,
        )
        assert gen.status_code == 200, gen.text
        assert gen.json()["consistency_passed"] is True

        exp = client.post(
            "/drafting/export",
            json={"title": template_id, "draft_md": gen.json()["draft_md"]},
            headers=headers,
        )
        assert exp.status_code == 200
        assert exp.headers["content-type"].startswith(
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        assert f"{template_id}_DRAFT.docx" in exp.headers["content-disposition"]
        assert "DRAFT: for lawyer review" in _docx_text(exp.content)
