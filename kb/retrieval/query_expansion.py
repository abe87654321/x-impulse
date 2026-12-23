"""查询扩展 —— FR-04-03。

用可配置的企业术语表（同义词 / 缩写 / 黑话）在检索前扩展查询词。
术语表从部署环境读取（`KB_TERM_GLOSSARY` 内联 JSON 或 `KB_TERM_GLOSSARY_FILE` 文件），
匹配大小写不敏感；已在问句中的同义词不重复追加。
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Glossary:
    entries: tuple[tuple[str, tuple[str, ...]], ...] = ()


@dataclass(frozen=True)
class QueryExpansion:
    original: str
    expanded: str
    matched_terms: tuple[str, ...]
    added_terms: tuple[str, ...]


def parse_glossary_json(text: str) -> Glossary:
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("术语表不是合法 JSON") from exc
    if not isinstance(raw, dict):
        raise ValueError("术语表必须是「术语 -> 同义词列表」的 JSON 对象")
    return glossary_from_mapping(raw)


def glossary_from_mapping(entries: Mapping[str, object]) -> Glossary:
    """把 术语 -> 同义词列表 的映射校验并转成 `Glossary`。"""
    if not isinstance(entries, Mapping):
        raise ValueError("术语表必须是「术语 -> 同义词列表」的映射")
    normalized: list[tuple[str, tuple[str, ...]]] = []
    for term, synonyms in entries.items():
        if not isinstance(term, str) or not term.strip():
            raise ValueError("术语表的术语必须是非空字符串")
        if (
            isinstance(synonyms, str)
            or not isinstance(synonyms, list)
            or not all(isinstance(item, str) and item.strip() for item in synonyms)
        ):
            raise ValueError(f"术语 {term} 的同义词必须是字符串列表")
        normalized.append((term.strip(), tuple(item.strip() for item in synonyms)))
    return Glossary(entries=tuple(normalized))


def build_glossary_from_env(environ: Mapping[str, str] | None = None) -> Glossary:
    env = os.environ if environ is None else environ
    inline = env.get("KB_TERM_GLOSSARY", "").strip()
    file_path = env.get("KB_TERM_GLOSSARY_FILE", "").strip()
    if inline and file_path:
        raise ValueError("KB_TERM_GLOSSARY 与 KB_TERM_GLOSSARY_FILE 只能配置一个")
    if inline:
        return parse_glossary_json(inline)
    if file_path:
        try:
            text = Path(file_path).read_text(encoding="utf-8")
        except OSError as exc:
            raise ValueError(f"无法读取术语表文件：{file_path}") from exc
        return parse_glossary_json(text)
    return Glossary(entries=())


def expand_query(question: str, glossary: Glossary) -> QueryExpansion:
    lowered = question.lower()
    matched: list[str] = []
    added: list[str] = []
    added_lower: set[str] = set()
    for term, synonyms in glossary.entries:
        term_lower = term.lower()
        if term_lower not in lowered:
            continue
        matched.append(term)
        for synonym in synonyms:
            synonym_lower = synonym.lower()
            if synonym_lower == term_lower or synonym_lower in lowered:
                continue
            if synonym_lower in added_lower:
                continue
            added.append(synonym)
            added_lower.add(synonym_lower)
    if not added:
        return QueryExpansion(question, question, tuple(matched), ())
    expanded = f"{question} {' '.join(added)}"
    return QueryExpansion(question, expanded, tuple(matched), tuple(added))


__all__ = [
    "Glossary",
    "QueryExpansion",
    "build_glossary_from_env",
    "expand_query",
    "glossary_from_mapping",
    "parse_glossary_json",
]
