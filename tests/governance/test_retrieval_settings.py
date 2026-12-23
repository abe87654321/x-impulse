"""FR-04-11 / FR-04-13：权威文档标记与检索参数在线调优的持久化服务。"""

from __future__ import annotations

import pytest

from kb.governance.retrieval_settings import (
    AUTHORITATIVE_DOCS_KEY,
    GLOSSARY_KEY,
    RetrievalSettingsError,
    RetrievalSettingsService,
    apply_retrieval_overrides,
)
from kb.governance.settings_service import (
    ROLE_EMPLOYEE,
    ROLE_SYSTEM_ADMIN,
    SettingsWriteDenied,
)
from kb.governance.settings_store import InMemorySettingsStore
from kb.retrieval.models import RetrievalConfig
from kb.retrieval.query_expansion import Glossary, expand_query


def _base() -> RetrievalConfig:
    return RetrievalConfig(audience_allowlist=frozenset({"internal_only"}))


def test_apply_authoritative_doc_ids_override() -> None:
    config = apply_retrieval_overrides(
        _base(), {AUTHORITATIVE_DOCS_KEY: ["doc_b", "doc_a", "doc_a"]}
    )

    assert config.authoritative_doc_ids == frozenset({"doc_a", "doc_b"})


def test_apply_overrides_rejects_unknown_key_and_bad_value() -> None:
    with pytest.raises(RetrievalSettingsError):
        apply_retrieval_overrides(_base(), {"retrieval.unknown": 1})
    with pytest.raises(RetrievalSettingsError):
        apply_retrieval_overrides(_base(), {AUTHORITATIVE_DOCS_KEY: "doc_a"})


async def test_settings_service_role_gate_and_config_for() -> None:
    store = InMemorySettingsStore()
    service = RetrievalSettingsService(store)

    with pytest.raises(SettingsWriteDenied):
        await service.update(
            [ROLE_EMPLOYEE], "t1", {AUTHORITATIVE_DOCS_KEY: ["doc_a"]}, updated_by="u"
        )

    values = await service.update(
        [ROLE_SYSTEM_ADMIN], "t1", {AUTHORITATIVE_DOCS_KEY: ["doc_a"]}, updated_by="alice"
    )
    assert values == {AUTHORITATIVE_DOCS_KEY: ["doc_a"]}
    assert await service.overrides_for([ROLE_SYSTEM_ADMIN], "t1") == values

    config = await service.config_for("t1", _base())
    assert config.authoritative_doc_ids == frozenset({"doc_a"})
    assert (await service.config_for("other", _base())).authoritative_doc_ids == frozenset()


def test_apply_tuning_overrides() -> None:
    config = apply_retrieval_overrides(
        _base(),
        {
            "retrieval.fusion": "rrf",
            "retrieval.bm25_weight": 0.7,
            "retrieval.vector_weight": 0.3,
            "retrieval.top_k": 5,
            "retrieval.min_score": 0.1,
        },
    )

    assert config.fusion == "rrf"
    assert config.bm25_weight == 0.7
    assert config.vector_weight == 0.3
    assert config.top_k == 5
    assert config.min_score == 0.1


def test_apply_tuning_overrides_rejects_invalid_values() -> None:
    for overrides in (
        {"retrieval.fusion": "magic"},
        {"retrieval.top_k": 0},
        {"retrieval.top_k": 1.5},
        {"retrieval.top_k": True},
        {"retrieval.bm25_weight": -0.1},
        {"retrieval.vector_weight": "0.3"},
        {"retrieval.min_score": -1},
        {"retrieval.bm25_weight": 0.0, "retrieval.vector_weight": 0.0},
    ):
        with pytest.raises(RetrievalSettingsError):
            apply_retrieval_overrides(_base(), overrides)


def test_glossary_override_is_not_part_of_retrieval_config() -> None:
    assert apply_retrieval_overrides(_base(), {GLOSSARY_KEY: {"报销": ["费用报销"]}}) == _base()


async def test_glossary_setting_round_trip_and_default() -> None:
    service = RetrievalSettingsService(InMemorySettingsStore())
    default = Glossary(entries=(("默认", ("默认同义",)),))

    assert await service.glossary_for("t1", default) is default

    await service.update(
        [ROLE_SYSTEM_ADMIN],
        "t1",
        {GLOSSARY_KEY: {"报销": ["费用报销"]}},
        updated_by="admin",
    )
    glossary = await service.glossary_for("t1", default)
    assert expand_query("报销标准", glossary).expanded == "报销标准 费用报销"
    assert glossary is not default

    for bad in ({"报销": "费用报销"}, {"": ["x"]}, {"报销": [""]}, ["报销"]):
        with pytest.raises(RetrievalSettingsError):
            await service.update([ROLE_SYSTEM_ADMIN], "t1", {GLOSSARY_KEY: bad}, updated_by="admin")


async def test_staged_rollout_cohort_promote_and_discard() -> None:
    service = RetrievalSettingsService(InMemorySettingsStore())
    await service.update(
        [ROLE_SYSTEM_ADMIN], "t1", {"retrieval.top_k": 5}, updated_by="a"
    )
    staged_result = await service.update(
        [ROLE_SYSTEM_ADMIN],
        "t1",
        {"retrieval.top_k": 20},
        updated_by="b",
        rollout_percent=50,
    )

    assert staged_result == {"retrieval.top_k": 5}
    assert await service.overrides_for([ROLE_SYSTEM_ADMIN], "t1") == {"retrieval.top_k": 5}
    assert await service.staged_for([ROLE_SYSTEM_ADMIN], "t1") == {
        "percent": 50,
        "values": {"retrieval.top_k": 20},
    }
    assert (await service.config_for("t1", _base())).top_k == 5
    tops = {
        (await service.config_for("t1", _base(), cohort_key=f"user{i}")).top_k
        for i in range(100)
    }
    assert tops == {5, 20}

    promoted = await service.promote([ROLE_SYSTEM_ADMIN], "t1", updated_by="b")
    assert promoted["retrieval.top_k"] == 20
    assert await service.staged_for([ROLE_SYSTEM_ADMIN], "t1") is None
    assert (await service.config_for("t1", _base(), cohort_key="user1")).top_k == 20

    await service.update(
        [ROLE_SYSTEM_ADMIN],
        "t1",
        {"retrieval.top_k": 30},
        updated_by="c",
        rollout_percent=10,
    )
    await service.discard([ROLE_SYSTEM_ADMIN], "t1")
    assert await service.staged_for([ROLE_SYSTEM_ADMIN], "t1") is None
    assert (await service.config_for("t1", _base(), cohort_key="user1")).top_k == 20

    with pytest.raises(RetrievalSettingsError):
        await service.update(
            [ROLE_SYSTEM_ADMIN],
            "t1",
            {"retrieval.top_k": 30},
            updated_by="c",
            rollout_percent=0,
        )


async def test_staged_glossary_rollout_respects_cohort() -> None:
    service = RetrievalSettingsService(InMemorySettingsStore())
    await service.update(
        [ROLE_SYSTEM_ADMIN],
        "t1",
        {GLOSSARY_KEY: {"报销": ["费用报销"]}},
        updated_by="a",
        rollout_percent=100,
    )
    await service.update(
        [ROLE_SYSTEM_ADMIN],
        "t1",
        {GLOSSARY_KEY: {"报销": ["新同义词"]}},
        updated_by="b",
        rollout_percent=50,
    )
    seen = {
        (await service.glossary_for("t1", cohort_key=f"user{i}")).entries[0][1]
        for i in range(100)
    }
    assert seen == {("费用报销",), ("新同义词",)}


async def test_partial_updates_merge_with_existing_overrides() -> None:
    store = InMemorySettingsStore()
    service = RetrievalSettingsService(store)
    await service.update([ROLE_SYSTEM_ADMIN], "t1", {"retrieval.top_k": 5}, updated_by="a")
    values = await service.update(
        [ROLE_SYSTEM_ADMIN], "t1", {"retrieval.fusion": "rrf"}, updated_by="b"
    )

    assert values == {"retrieval.top_k": 5, "retrieval.fusion": "rrf"}
    config = await service.config_for("t1", _base())
    assert config.top_k == 5
    assert config.fusion == "rrf"
    assert config.bm25_weight == _base().bm25_weight
