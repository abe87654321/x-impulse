"""FR-14-01/02 生成式 AI 备案适用性判定辅助与备案材料输出。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from kb.governance.ai_filing import (
    AiFilingError,
    AiFilingService,
    FilingProfile,
    FilingSourceRecord,
    InMemoryFilingSourceRepository,
)
from kb.governance.settings_service import (
    ROLE_EMPLOYEE,
    ROLE_SYSTEM_ADMIN,
    SettingsWriteDenied,
)
from kb.governance.settings_store import InMemorySettingsStore


def _service() -> tuple[AiFilingService, InMemoryFilingSourceRepository]:
    repo = InMemoryFilingSourceRepository()
    repo.add(
        FilingSourceRecord(
            source_id="src_1",
            display_name="制度库",
            authorization_basis="2026 授权书",
            usage_scope="内部问答",
            audience="internal_only",
            status="active",
        )
    )
    return (
        AiFilingService(
            InMemorySettingsStore(),
            repo,
            clock=lambda: datetime(2026, 12, 23, tzinfo=UTC),
        ),
        repo,
    )


async def test_filing_assessment_follows_two_conditions():
    service, _ = _service()
    default = await service.profile_for("t1")
    assert default.public_facing is False
    first = await service.assess("t1")
    assert first.applicability == "likely_not_applicable"
    assert first.to_dict()["disclaimer"]

    await service.update_profile(
        [ROLE_SYSTEM_ADMIN],
        "t1",
        {"deployment_form": "public_service", "public_facing": True},
        updated_by="admin",
    )
    second = await service.assess("t1")
    assert second.applicability == "likely_not_applicable"
    assert any("舆论" in reason for reason in second.reasons)

    await service.update_profile(
        [ROLE_SYSTEM_ADMIN],
        "t1",
        {"public_opinion_attributes": True},
        updated_by="admin",
    )
    third = await service.assess("t1")
    assert third.applicability == "likely_applicable"
    assert len(third.checklist) >= 2


async def test_filing_materials_include_sources_models_and_security_measures():
    service, _ = _service()
    with pytest.raises(SettingsWriteDenied):
        await service.update_profile(
            [ROLE_EMPLOYEE], "t1", {"public_facing": True}, updated_by="e"
        )
    await service.update_profile(
        [ROLE_SYSTEM_ADMIN],
        "t1",
        {"model_names": ["local-llm-v1"], "corpus_statement": "内部制度文档"},
        updated_by="admin",
    )
    materials = await service.materials_for([ROLE_SYSTEM_ADMIN], "t1")
    payload = materials.to_dict()
    assert payload["models"] == ["local-llm-v1"]
    assert payload["corpus_statement"] == "内部制度文档"
    assert payload["sources"][0]["source_id"] == "src_1"
    assert payload["sources"][0]["authorization_basis"] == "2026 授权书"
    assert payload["security_measures"]
    assert payload["generated_at"] == "2026-12-23T00:00:00+00:00"

    with pytest.raises(SettingsWriteDenied):
        await service.materials_for([ROLE_EMPLOYEE], "t1")
    with pytest.raises(AiFilingError):
        await service.update_profile(
            [ROLE_SYSTEM_ADMIN], "t1", {"bogus": 1}, updated_by="admin"
        )
    with pytest.raises(AiFilingError):
        await service.update_profile(
            [ROLE_SYSTEM_ADMIN], "t1", {"public_facing": "yes"}, updated_by="admin"
        )
    assert isinstance(await service.profile_for("t1"), FilingProfile)
