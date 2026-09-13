from __future__ import annotations

import hashlib
import re
from pathlib import Path

from ..domain.models import Category, ChecklistItem, ChecklistVersion, FactCheckPolicy


DIMENSION_RE = re.compile(r"^###\s+(\d+)[.、]\s+(.+?)\s*$")
SCORE_RE = re.compile(r"^\|\s*([0-4])\s*\|\s*(.*?)\s*\|\s*$")


def _category(value: Category | str) -> Category:
    if isinstance(value, Category):
        return value
    aliases = {
        "知识问答": Category.KNOWLEDGE_QA,
        "knowledge_qa": Category.KNOWLEDGE_QA,
        "文化创作": Category.CULTURAL_CREATION,
        "cultural_creation": Category.CULTURAL_CREATION,
        "文档理解": Category.DOCUMENT_UNDERSTANDING,
        "document_understanding": Category.DOCUMENT_UNDERSTANDING,
    }
    try:
        return aliases[value.strip()]
    except KeyError as exc:
        raise ValueError("category 必须是知识问答/文化创作/文档理解或对应英文值") from exc


def parse_checklist(markdown: str, *, category: Category | str, source_filename: str = "checklist.md") -> ChecklistVersion:
    """解析项目规则 Markdown，保留原文；不能识别的自由文本仍保留在 criterion 中。"""
    category = _category(category)
    lines = markdown.splitlines()
    sections: list[tuple[str, list[str]]] = []
    current: tuple[str, list[str]] | None = None
    for line in lines:
        match = DIMENSION_RE.match(line.strip())
        if match:
            current = (f"{match.group(1)}", [match.group(2).strip()])
            sections.append(current)
        elif current is not None:
            current[1].append(line)
    if not sections:
        raise ValueError("未找到形如 '### 1. 维度名' 的检查项标题")

    items: list[ChecklistItem] = []
    for number, section in sections:
        title = section[0]
        body = "\n".join(section[1:]).strip()
        score_rules = {match.group(1): match.group(2) for line in section for match in [SCORE_RE.match(line.strip())] if match}
        # Pydantic 会把 JSON 键转换为 int；这里显式转换以便直接使用。
        score_rules = {int(key): value for key, value in score_rules.items()}
        fact_policy = FactCheckPolicy.REQUIRED if number == "17" or "事实" in title else FactCheckPolicy.AS_NEEDED
        if number == "4" and "内容质量" in title:
            items.extend(
                [
                    ChecklistItem(
                        id="D04-TYPO",
                        dimension="4",
                        label="内容质量-错别字",
                        criterion="仅检查错别字、明显文字错误及其对理解的影响。\n" + body,
                        score_rules=score_rules,
                        fact_check_policy=FactCheckPolicy.NOT_REQUIRED,
                    ),
                    ChecklistItem(
                        id="D04-CONTINUITY",
                        dimension="4",
                        label="内容质量-回复中断",
                        criterion="仅检查有具体未完成迹象的回复中断；自然留白、诗歌结尾和开放结局不自动视为中断。\n" + body,
                        score_rules=score_rules,
                        fact_check_policy=FactCheckPolicy.NOT_REQUIRED,
                    ),
                ]
            )
        else:
            items.append(
                ChecklistItem(
                    id=f"D{int(number):02d}",
                    dimension=number,
                    label=title,
                    criterion=body,
                    score_rules=score_rules,
                    fact_check_policy=fact_policy,
                )
            )
    seen_ids: set[str] = set()
    duplicate_ids: list[str] = []
    for item in items:
        if item.id in seen_ids:
            duplicate_ids.append(item.id)
        seen_ids.add(item.id)
    if duplicate_ids:
        raise ValueError(f"规则维度号重复，生成了重复检查项 ID: {', '.join(sorted(set(duplicate_ids)))}")
    return ChecklistVersion(
        category=category,
        source_filename=source_filename,
        source_markdown=markdown,
        normalized_items=items,
        content_hash=hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
    )


def parse_checklist_file(path: str | Path, *, category: Category | str) -> ChecklistVersion:
    path = Path(path)
    return parse_checklist(path.read_text(encoding="utf-8"), category=category, source_filename=path.name)
