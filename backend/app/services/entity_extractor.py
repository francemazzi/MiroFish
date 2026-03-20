"""
LLM实体提取服务
从文本中提取实体和关系，替代Zep内置的NLP提取功能
"""

import json
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field
from concurrent.futures import ThreadPoolExecutor, as_completed

from ..utils.logger import get_logger
from ..utils.llm_client import LLMClient

logger = get_logger('mirofish.entity_extractor')


@dataclass
class ExtractedEntity:
    """提取的实体"""
    name: str
    entity_type: str
    summary: str
    attributes: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ExtractedRelation:
    """提取的关系"""
    source: str         # 源实体名称
    target: str         # 目标实体名称
    relation_type: str  # 关系类型
    fact: str           # 关系事实描述


@dataclass
class ExtractionResult:
    """提取结果"""
    entities: List[ExtractedEntity]
    relations: List[ExtractedRelation]


class EntityExtractor:
    """
    使用LLM从文本中提取实体和关系

    利用项目已有的 LLMClient（OpenAI兼容格式），
    结合用户定义的本体（entity_types + edge_types）进行结构化提取。
    """

    def __init__(self, llm_client: Optional[LLMClient] = None):
        self.llm = llm_client or LLMClient()

    def extract_from_text(
        self,
        text: str,
        ontology: Dict[str, Any],
    ) -> ExtractionResult:
        """
        从单个文本块中提取实体和关系

        Args:
            text: 文本块
            ontology: 本体定义 {"entity_types": [...], "edge_types": [...]}

        Returns:
            ExtractionResult
        """
        entity_types_desc = self._format_entity_types(ontology)
        edge_types_desc = self._format_edge_types(ontology)

        system_prompt = """你是一个专业的知识图谱实体和关系提取专家。
你的任务是从给定的文本中，根据预定义的本体（实体类型和关系类型），提取所有实体和关系。

要求：
1. 只提取符合预定义类型的实体和关系
2. 实体名称应该是具体的名称（人名、组织名等），不是泛化的描述
3. 每个实体需要一个简短的摘要描述
4. 每条关系需要一个事实描述（fact），用自然语言描述这个关系
5. 如果文本中没有找到符合类型的实体或关系，返回空列表

返回严格的JSON格式：
{
  "entities": [
    {"name": "实体名称", "type": "实体类型", "summary": "简短描述", "attributes": {}}
  ],
  "relations": [
    {"source": "源实体名称", "target": "目标实体名称", "type": "关系类型", "fact": "事实描述"}
  ]
}"""

        user_prompt = f"""预定义的实体类型：
{entity_types_desc}

预定义的关系类型：
{edge_types_desc}

请从以下文本中提取实体和关系：

{text}"""

        try:
            response = self.llm.chat_json(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=0.1,
                max_tokens=4096
            )

            entities = []
            for e in response.get("entities", []):
                entities.append(ExtractedEntity(
                    name=e.get("name", ""),
                    entity_type=e.get("type", "Entity"),
                    summary=e.get("summary", ""),
                    attributes=e.get("attributes", {}),
                ))

            relations = []
            for r in response.get("relations", []):
                relations.append(ExtractedRelation(
                    source=r.get("source", ""),
                    target=r.get("target", ""),
                    relation_type=r.get("type", "RELATES_TO"),
                    fact=r.get("fact", ""),
                ))

            logger.debug(f"提取到 {len(entities)} 个实体, {len(relations)} 条关系")
            return ExtractionResult(entities=entities, relations=relations)

        except Exception as e:
            logger.warning(f"实体提取失败: {e}")
            return ExtractionResult(entities=[], relations=[])

    def extract_from_texts(
        self,
        texts: List[str],
        ontology: Dict[str, Any],
        max_workers: int = 3,
    ) -> ExtractionResult:
        """
        从多个文本块中并行提取实体和关系，并合并去重

        Args:
            texts: 文本块列表
            ontology: 本体定义
            max_workers: 并行工作线程数

        Returns:
            合并后的 ExtractionResult
        """
        all_entities: Dict[str, ExtractedEntity] = {}
        all_relations: List[ExtractedRelation] = []
        seen_relations = set()

        def extract_one(text: str) -> ExtractionResult:
            return self.extract_from_text(text, ontology)

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {executor.submit(extract_one, t): i for i, t in enumerate(texts)}
            for future in as_completed(futures):
                idx = futures[future]
                try:
                    result = future.result()
                    # 合并实体（按名称去重，合并summary）
                    for entity in result.entities:
                        key = entity.name.lower()
                        if key in all_entities:
                            existing = all_entities[key]
                            if entity.summary and entity.summary not in existing.summary:
                                existing.summary = f"{existing.summary}; {entity.summary}"
                            existing.attributes.update(entity.attributes)
                        else:
                            all_entities[key] = entity

                    # 合并关系（去重）
                    for rel in result.relations:
                        rel_key = (rel.source.lower(), rel.target.lower(), rel.relation_type)
                        if rel_key not in seen_relations:
                            seen_relations.add(rel_key)
                            all_relations.append(rel)

                except Exception as e:
                    logger.warning(f"文本块 {idx} 提取失败: {e}")

        logger.info(f"批量提取完成: {len(all_entities)} 个实体, {len(all_relations)} 条关系 (共 {len(texts)} 个文本块)")
        return ExtractionResult(
            entities=list(all_entities.values()),
            relations=all_relations,
        )

    def _format_entity_types(self, ontology: Dict[str, Any]) -> str:
        """格式化实体类型描述"""
        lines = []
        for et in ontology.get("entity_types", []):
            name = et.get("name", "")
            desc = et.get("description", "")
            attrs = [a.get("name", "") for a in et.get("attributes", [])]
            attrs_str = f" (属性: {', '.join(attrs)})" if attrs else ""
            lines.append(f"- {name}: {desc}{attrs_str}")
        return "\n".join(lines) if lines else "（未定义）"

    def _format_edge_types(self, ontology: Dict[str, Any]) -> str:
        """格式化关系类型描述"""
        lines = []
        for et in ontology.get("edge_types", []):
            name = et.get("name", "")
            desc = et.get("description", "")
            source_targets = et.get("source_targets", [])
            st_str = ""
            if source_targets:
                pairs = [f"{st.get('source', '?')} → {st.get('target', '?')}" for st in source_targets]
                st_str = f" ({', '.join(pairs)})"
            lines.append(f"- {name}: {desc}{st_str}")
        return "\n".join(lines) if lines else "（未定义）"
