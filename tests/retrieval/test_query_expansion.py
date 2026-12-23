"""FR-04-03 查询扩展：同义词 / 缩写 / 企业黑话（可配置企业术语表）。"""

from __future__ import annotations

import pytest

from kb.retrieval.query_expansion import (
    Glossary,
    build_glossary_from_env,
    expand_query,
    parse_glossary_json,
)


def test_expand_query_appends_glossary_synonyms() -> None:
    glossary = parse_glossary_json(
        '{"报销": ["费用报销", "reimbursement"], "VPN": ["虚拟专用网络"]}'
    )

    result = expand_query("差旅报销流程", glossary)

    assert result.expanded == "差旅报销流程 费用报销 reimbursement"
    assert result.matched_terms == ("报销",)
    assert result.added_terms == ("费用报销", "reimbursement")


def test_expand_query_skips_synonyms_already_present() -> None:
    glossary = parse_glossary_json('{"报销": ["费用报销", "报销"]}')

    result = expand_query("费用报销怎么报销", glossary)

    assert result.expanded == "费用报销怎么报销"
    assert result.added_terms == ()


def test_expand_query_matches_latin_terms_case_insensitively() -> None:
    glossary = parse_glossary_json('{"vpn": ["virtual private network"]}')

    result = expand_query("如何配置 VPN？", glossary)

    assert result.expanded == "如何配置 VPN？ virtual private network"
    assert result.matched_terms == ("vpn",)


def test_expand_query_without_matches_keeps_question() -> None:
    result = expand_query("报销标准是什么？", Glossary(entries=()))

    assert result.expanded == "报销标准是什么？"
    assert result.matched_terms == ()
    assert result.added_terms == ()


def test_parse_glossary_rejects_invalid_shapes() -> None:
    with pytest.raises(ValueError):
        parse_glossary_json("[]")
    with pytest.raises(ValueError):
        parse_glossary_json('{"a": "b"}')
    with pytest.raises(ValueError):
        parse_glossary_json('{"": ["b"]}')


def test_build_glossary_from_env_inline_file_and_empty(tmp_path) -> None:
    assert build_glossary_from_env({}).entries == ()

    inline = build_glossary_from_env({"KB_TERM_GLOSSARY": '{"黑话": ["术语"]}'})
    assert expand_query("公司的黑话", inline).expanded == "公司的黑话 术语"

    path = tmp_path / "glossary.json"
    path.write_text('{"黑话": ["术语"]}', encoding="utf-8")
    from_file = build_glossary_from_env({"KB_TERM_GLOSSARY_FILE": str(path)})
    assert expand_query("公司的黑话", from_file).expanded == "公司的黑话 术语"

    with pytest.raises(ValueError):
        build_glossary_from_env({"KB_TERM_GLOSSARY": "not json"})
