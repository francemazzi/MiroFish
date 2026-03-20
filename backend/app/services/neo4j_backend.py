"""
Neo4j 图谱后端实现
使用 Neo4j Community Edition 作为本地知识图谱存储

特性：
- 本地部署，无需云API
- 内置向量索引（Neo4j 5.11+）支持语义搜索
- 全文索引支持关键词搜索
- 通过 _graph_id 属性隔离不同图谱
- LLM驱动的实体/关系提取
"""

import uuid
import time
import json
from datetime import datetime
from typing import Dict, Any, List, Optional

from neo4j import GraphDatabase

from ..config import Config
from ..utils.logger import get_logger
from ..utils.llm_client import LLMClient
from .graph_backend import GraphBackend, GraphNode, GraphEdge, GraphSearchResult
from .embedding_service import EmbeddingService
from .entity_extractor import EntityExtractor

logger = get_logger('mirofish.neo4j_backend')


class Neo4jBackend(GraphBackend):
    """
    Neo4j 图谱后端

    使用 Neo4j 5.x Community Edition 实现 GraphBackend 接口。
    所有图谱通过 _graph_id 属性隔离，共享同一个 Neo4j 数据库。
    """

    # 已完成的 episode 跟踪（本地处理是同步的，所以总是完成）
    _completed_episodes: set = set()

    # 存储各图谱的本体定义
    _ontologies: Dict[str, Dict[str, Any]] = {}

    def __init__(
        self,
        uri: Optional[str] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
        llm_client: Optional[LLMClient] = None,
        embedding_service: Optional[EmbeddingService] = None,
    ):
        self.uri = uri or getattr(Config, 'NEO4J_URI', 'bolt://localhost:7687')
        self.user = user or getattr(Config, 'NEO4J_USER', 'neo4j')
        self.password = password or getattr(Config, 'NEO4J_PASSWORD', 'mirofish_password')

        self._driver = GraphDatabase.driver(self.uri, auth=(self.user, self.password))
        self._embedding = embedding_service or EmbeddingService.get_instance()
        self._extractor = EntityExtractor(llm_client)

        # 初始化数据库约束和索引
        self._ensure_indexes()

        logger.info(f"Neo4jBackend 初始化完成: uri={self.uri}")

    def _ensure_indexes(self):
        """确保必要的索引和约束存在"""
        with self._driver.session() as session:
            # 唯一性约束
            try:
                session.run(
                    "CREATE CONSTRAINT entity_uuid IF NOT EXISTS "
                    "FOR (n:Entity) REQUIRE n.uuid IS UNIQUE"
                )
            except Exception:
                pass  # 可能已存在

            # _graph_id 索引
            try:
                session.run(
                    "CREATE INDEX entity_graph_id IF NOT EXISTS "
                    "FOR (n:Entity) ON (n._graph_id)"
                )
            except Exception:
                pass

            # 全文索引（用于关键词搜索）
            try:
                session.run(
                    "CREATE FULLTEXT INDEX entity_fulltext IF NOT EXISTS "
                    "FOR (n:Entity) ON EACH [n.name, n.summary]"
                )
            except Exception:
                pass

            # 向量索引（用于语义搜索）
            try:
                dimensions = self._embedding.dimensions
                session.run(
                    f"CREATE VECTOR INDEX entity_vector IF NOT EXISTS "
                    f"FOR (n:Entity) ON (n.embedding) "
                    f"OPTIONS {{indexConfig: {{"
                    f"`vector.dimensions`: {dimensions}, "
                    f"`vector.similarity_function`: 'cosine'"
                    f"}}}}"
                )
            except Exception as e:
                logger.warning(f"创建向量索引失败（可能Neo4j版本不支持）: {e}")

        logger.info("Neo4j 索引初始化完成")

    # ========== 图谱生命周期 ==========

    def create_graph(self, graph_id: str, name: str, description: str) -> str:
        """创建图谱（在Neo4j中通过元数据节点标记）"""
        with self._driver.session() as session:
            session.run(
                "MERGE (g:_Graph {graph_id: $graph_id}) "
                "SET g.name = $name, g.description = $description, "
                "g.created_at = datetime()",
                graph_id=graph_id, name=name, description=description
            )
        logger.info(f"图谱已创建: {graph_id} ({name})")
        return graph_id

    def delete_graph(self, graph_id: str) -> None:
        """删除图谱及其所有节点和边"""
        with self._driver.session() as session:
            # 删除所有属于该图谱的边和节点
            session.run(
                "MATCH (n {_graph_id: $graph_id}) DETACH DELETE n",
                graph_id=graph_id
            )
            # 删除图谱元数据
            session.run(
                "MATCH (g:_Graph {graph_id: $graph_id}) DELETE g",
                graph_id=graph_id
            )
        # 清理本体缓存
        self._ontologies.pop(graph_id, None)
        logger.info(f"图谱已删除: {graph_id}")

    def set_ontology(self, graph_id: str, ontology: Dict[str, Any]) -> None:
        """存储本体定义（用于后续实体提取）"""
        self._ontologies[graph_id] = ontology

        # 也持久化到图谱元数据中
        with self._driver.session() as session:
            session.run(
                "MERGE (g:_Graph {graph_id: $graph_id}) "
                "SET g.ontology = $ontology_json",
                graph_id=graph_id,
                ontology_json=json.dumps(ontology, ensure_ascii=False)
            )
        logger.info(f"本体已设置: graph_id={graph_id}, "
                     f"entity_types={len(ontology.get('entity_types', []))}, "
                     f"edge_types={len(ontology.get('edge_types', []))}")

    def _get_ontology(self, graph_id: str) -> Dict[str, Any]:
        """获取图谱的本体定义"""
        if graph_id in self._ontologies:
            return self._ontologies[graph_id]

        # 从数据库加载
        with self._driver.session() as session:
            result = session.run(
                "MATCH (g:_Graph {graph_id: $graph_id}) RETURN g.ontology AS ontology",
                graph_id=graph_id
            )
            record = result.single()
            if record and record["ontology"]:
                ontology = json.loads(record["ontology"])
                self._ontologies[graph_id] = ontology
                return ontology

        return {"entity_types": [], "edge_types": []}

    # ========== 文本摄入 ==========

    def ingest_text(self, graph_id: str, text: str) -> str:
        """摄入文本：提取实体和关系，存入Neo4j"""
        episode_id = str(uuid.uuid4())

        ontology = self._get_ontology(graph_id)
        extraction = self._extractor.extract_from_text(text, ontology)

        self._store_extraction(graph_id, extraction)

        self._completed_episodes.add(episode_id)
        return episode_id

    def ingest_text_batch(self, graph_id: str, texts: List[str]) -> List[str]:
        """批量摄入文本"""
        ontology = self._get_ontology(graph_id)

        # 使用并行提取
        extraction = self._extractor.extract_from_texts(texts, ontology)

        self._store_extraction(graph_id, extraction)

        # 生成 episode IDs
        episode_ids = [str(uuid.uuid4()) for _ in texts]
        self._completed_episodes.update(episode_ids)

        logger.info(f"批量摄入完成: {len(texts)} 个文本块, "
                     f"{len(extraction.entities)} 个实体, {len(extraction.relations)} 条关系")
        return episode_ids

    def get_episode_status(self, episode_id: str) -> bool:
        """本地处理是同步的，episode 总是已完成"""
        return episode_id in self._completed_episodes

    def _store_extraction(self, graph_id: str, extraction):
        """将提取结果存储到 Neo4j"""
        from .entity_extractor import ExtractionResult

        with self._driver.session() as session:
            # 存储实体
            for entity in extraction.entities:
                node_uuid = str(uuid.uuid4())

                # 生成嵌入
                embed_text = f"{entity.name}: {entity.summary}"
                try:
                    embedding = self._embedding.embed_single(embed_text)
                except Exception as e:
                    logger.warning(f"生成嵌入失败: {e}")
                    embedding = []

                # 创建或合并节点
                # 使用 MERGE on (name + _graph_id) 来去重
                query = (
                    "MERGE (n:Entity {name: $name, _graph_id: $graph_id}) "
                    "ON CREATE SET "
                    "  n.uuid = $uuid, "
                    "  n.summary = $summary, "
                    "  n.attributes = $attributes, "
                    "  n.entity_type = $entity_type, "
                    "  n.created_at = datetime(), "
                    "  n.embedding = $embedding "
                    "ON MATCH SET "
                    "  n.summary = CASE WHEN n.summary IS NULL OR n.summary = '' "
                    "    THEN $summary "
                    "    ELSE n.summary + '; ' + $summary END, "
                    "  n.embedding = $embedding "
                )

                session.run(
                    query,
                    uuid=node_uuid,
                    name=entity.name,
                    graph_id=graph_id,
                    summary=entity.summary,
                    attributes=json.dumps(entity.attributes, ensure_ascii=False),
                    entity_type=entity.entity_type,
                    embedding=embedding,
                )

                # 添加实体类型作为额外标签
                if entity.entity_type and entity.entity_type != "Entity":
                    safe_label = ''.join(c for c in entity.entity_type if c.isalnum() or c == '_')
                    if safe_label:
                        try:
                            session.run(
                                f"MATCH (n:Entity {{name: $name, _graph_id: $graph_id}}) "
                                f"SET n:{safe_label}",
                                name=entity.name,
                                graph_id=graph_id,
                            )
                        except Exception as e:
                            logger.debug(f"设置标签 {safe_label} 失败: {e}")

            # 存储关系
            for relation in extraction.relations:
                edge_uuid = str(uuid.uuid4())
                safe_rel_type = ''.join(
                    c for c in relation.relation_type.upper().replace(' ', '_')
                    if c.isalnum() or c == '_'
                ) or "RELATES_TO"

                try:
                    session.run(
                        f"MATCH (s:Entity {{name: $source, _graph_id: $graph_id}}) "
                        f"MATCH (t:Entity {{name: $target, _graph_id: $graph_id}}) "
                        f"CREATE (s)-[r:{safe_rel_type} {{"
                        f"  uuid: $uuid, "
                        f"  name: $rel_name, "
                        f"  fact: $fact, "
                        f"  _graph_id: $graph_id, "
                        f"  created_at: datetime()"
                        f"}}]->(t)",
                        source=relation.source,
                        target=relation.target,
                        graph_id=graph_id,
                        uuid=edge_uuid,
                        rel_name=relation.relation_type,
                        fact=relation.fact,
                    )
                except Exception as e:
                    logger.debug(f"创建关系失败 ({relation.source} -> {relation.target}): {e}")

    # ========== 节点操作 ==========

    def get_all_nodes(self, graph_id: str) -> List[GraphNode]:
        """获取图谱的所有节点"""
        with self._driver.session() as session:
            result = session.run(
                "MATCH (n:Entity {_graph_id: $graph_id}) "
                "RETURN n, labels(n) AS labels "
                "ORDER BY n.name",
                graph_id=graph_id
            )

            nodes = []
            for record in result:
                n = record["n"]
                labels = [l for l in record["labels"] if l != "_Graph"]

                attrs_str = n.get("attributes", "{}")
                try:
                    attributes = json.loads(attrs_str) if isinstance(attrs_str, str) else {}
                except (json.JSONDecodeError, TypeError):
                    attributes = {}

                created_at = n.get("created_at")
                nodes.append(GraphNode(
                    uuid=n.get("uuid", ""),
                    name=n.get("name", ""),
                    labels=labels,
                    summary=n.get("summary", ""),
                    attributes=attributes,
                    created_at=str(created_at) if created_at else None,
                ))

            return nodes

    def get_node(self, node_uuid: str) -> Optional[GraphNode]:
        """获取单个节点"""
        with self._driver.session() as session:
            result = session.run(
                "MATCH (n:Entity {uuid: $uuid}) "
                "RETURN n, labels(n) AS labels",
                uuid=node_uuid
            )
            record = result.single()
            if not record:
                return None

            n = record["n"]
            labels = [l for l in record["labels"] if l != "_Graph"]

            attrs_str = n.get("attributes", "{}")
            try:
                attributes = json.loads(attrs_str) if isinstance(attrs_str, str) else {}
            except (json.JSONDecodeError, TypeError):
                attributes = {}

            created_at = n.get("created_at")
            return GraphNode(
                uuid=n.get("uuid", ""),
                name=n.get("name", ""),
                labels=labels,
                summary=n.get("summary", ""),
                attributes=attributes,
                created_at=str(created_at) if created_at else None,
            )

    def get_node_edges(self, node_uuid: str) -> List[GraphEdge]:
        """获取节点相关的所有边"""
        with self._driver.session() as session:
            result = session.run(
                "MATCH (s:Entity)-[r]->(t:Entity) "
                "WHERE s.uuid = $uuid OR t.uuid = $uuid "
                "RETURN r, s.uuid AS source_uuid, t.uuid AS target_uuid, "
                "type(r) AS rel_type",
                uuid=node_uuid
            )
            return self._parse_edges(result)

    # ========== 边操作 ==========

    def get_all_edges(self, graph_id: str) -> List[GraphEdge]:
        """获取图谱的所有边"""
        with self._driver.session() as session:
            result = session.run(
                "MATCH (s:Entity {_graph_id: $graph_id})-[r]->(t:Entity {_graph_id: $graph_id}) "
                "RETURN r, s.uuid AS source_uuid, t.uuid AS target_uuid, "
                "type(r) AS rel_type "
                "ORDER BY r.created_at",
                graph_id=graph_id
            )
            return self._parse_edges(result)

    def _parse_edges(self, result) -> List[GraphEdge]:
        """解析边查询结果"""
        edges = []
        for record in result:
            r = record["r"]
            created_at = r.get("created_at")
            valid_at = r.get("valid_at")
            invalid_at = r.get("invalid_at")
            expired_at = r.get("expired_at")

            edges.append(GraphEdge(
                uuid=r.get("uuid", ""),
                name=r.get("name", record.get("rel_type", "")),
                fact=r.get("fact", ""),
                source_node_uuid=record["source_uuid"] or "",
                target_node_uuid=record["target_uuid"] or "",
                attributes={},
                created_at=str(created_at) if created_at else None,
                valid_at=str(valid_at) if valid_at else None,
                invalid_at=str(invalid_at) if invalid_at else None,
                expired_at=str(expired_at) if expired_at else None,
            ))
        return edges

    # ========== 搜索 ==========

    def search(
        self,
        graph_id: str,
        query: str,
        limit: int = 10,
        scope: str = "edges",
    ) -> GraphSearchResult:
        """
        混合搜索（向量 + 全文 + 关键词）

        策略：
        1. 向量搜索（语义）
        2. 全文索引搜索（BM25-like）
        3. RRF合并结果
        """
        result = GraphSearchResult()

        if scope in ("nodes", "both"):
            result.nodes = self._search_nodes(graph_id, query, limit)
            for node in result.nodes:
                if node.summary:
                    result.facts.append(f"[{node.name}]: {node.summary}")

        if scope in ("edges", "both"):
            result.edges = self._search_edges(graph_id, query, limit)
            for edge in result.edges:
                if edge.fact:
                    result.facts.append(edge.fact)

        return result

    def _search_nodes(self, graph_id: str, query: str, limit: int) -> List[GraphNode]:
        """搜索节点（向量 + 全文混合）"""
        vector_results = self._vector_search_nodes(graph_id, query, limit * 2)
        fulltext_results = self._fulltext_search_nodes(graph_id, query, limit * 2)

        # RRF 合并
        merged = self._rrf_merge_nodes(vector_results, fulltext_results, limit)
        return merged

    def _search_edges(self, graph_id: str, query: str, limit: int) -> List[GraphEdge]:
        """搜索边（关键词匹配 + 相关节点的向量搜索）"""
        # 策略：找到与query语义相关的节点，然后获取它们的边
        related_nodes = self._vector_search_nodes(graph_id, query, limit)
        node_uuids = {n.uuid for n in related_nodes}

        with self._driver.session() as session:
            if node_uuids:
                result = session.run(
                    "MATCH (s:Entity {_graph_id: $graph_id})-[r]->(t:Entity {_graph_id: $graph_id}) "
                    "WHERE s.uuid IN $uuids OR t.uuid IN $uuids "
                    "RETURN r, s.uuid AS source_uuid, t.uuid AS target_uuid, "
                    "type(r) AS rel_type "
                    "LIMIT $limit",
                    graph_id=graph_id,
                    uuids=list(node_uuids),
                    limit=limit * 2,
                )
                edges = self._parse_edges(result)
            else:
                edges = []

        # 也做关键词匹配
        keyword_edges = self._keyword_search_edges(graph_id, query, limit)

        # 合并去重
        seen_uuids = {e.uuid for e in edges}
        for e in keyword_edges:
            if e.uuid not in seen_uuids:
                edges.append(e)
                seen_uuids.add(e.uuid)

        # 按相关性排序
        query_lower = query.lower()
        keywords = [w.strip() for w in query_lower.replace(',', ' ').replace('，', ' ').split()
                     if len(w.strip()) > 1]

        def score(edge: GraphEdge) -> int:
            s = 0
            text = f"{edge.fact} {edge.name}".lower()
            if query_lower in text:
                s += 100
            for kw in keywords:
                if kw in text:
                    s += 10
            return s

        edges.sort(key=score, reverse=True)
        return edges[:limit]

    def _vector_search_nodes(self, graph_id: str, query: str, limit: int) -> List[GraphNode]:
        """向量搜索节点"""
        try:
            query_embedding = self._embedding.embed_single(query)

            with self._driver.session() as session:
                result = session.run(
                    "CALL db.index.vector.queryNodes('entity_vector', $limit, $embedding) "
                    "YIELD node, score "
                    "WHERE node._graph_id = $graph_id "
                    "RETURN node, labels(node) AS labels, score "
                    "ORDER BY score DESC",
                    limit=limit,
                    embedding=query_embedding,
                    graph_id=graph_id,
                )

                nodes = []
                for record in result:
                    n = record["node"]
                    labels = [l for l in record["labels"] if l != "_Graph"]
                    attrs_str = n.get("attributes", "{}")
                    try:
                        attributes = json.loads(attrs_str) if isinstance(attrs_str, str) else {}
                    except (json.JSONDecodeError, TypeError):
                        attributes = {}

                    nodes.append(GraphNode(
                        uuid=n.get("uuid", ""),
                        name=n.get("name", ""),
                        labels=labels,
                        summary=n.get("summary", ""),
                        attributes=attributes,
                    ))
                return nodes

        except Exception as e:
            logger.debug(f"向量搜索失败，降级为关键词搜索: {e}")
            return []

    def _fulltext_search_nodes(self, graph_id: str, query: str, limit: int) -> List[GraphNode]:
        """全文索引搜索节点"""
        try:
            with self._driver.session() as session:
                # 转义 Lucene 特殊字符
                safe_query = self._escape_lucene(query)

                result = session.run(
                    "CALL db.index.fulltext.queryNodes('entity_fulltext', $query) "
                    "YIELD node, score "
                    "WHERE node._graph_id = $graph_id "
                    "RETURN node, labels(node) AS labels, score "
                    "ORDER BY score DESC "
                    "LIMIT $limit",
                    query=safe_query,
                    graph_id=graph_id,
                    limit=limit,
                )

                nodes = []
                for record in result:
                    n = record["node"]
                    labels = [l for l in record["labels"] if l != "_Graph"]
                    attrs_str = n.get("attributes", "{}")
                    try:
                        attributes = json.loads(attrs_str) if isinstance(attrs_str, str) else {}
                    except (json.JSONDecodeError, TypeError):
                        attributes = {}

                    nodes.append(GraphNode(
                        uuid=n.get("uuid", ""),
                        name=n.get("name", ""),
                        labels=labels,
                        summary=n.get("summary", ""),
                        attributes=attributes,
                    ))
                return nodes

        except Exception as e:
            logger.debug(f"全文搜索失败: {e}")
            return []

    def _keyword_search_edges(self, graph_id: str, query: str, limit: int) -> List[GraphEdge]:
        """关键词搜索边"""
        with self._driver.session() as session:
            result = session.run(
                "MATCH (s:Entity {_graph_id: $graph_id})-[r]->(t:Entity {_graph_id: $graph_id}) "
                "WHERE toLower(r.fact) CONTAINS toLower($search_query) "
                "   OR toLower(r.name) CONTAINS toLower($search_query) "
                "RETURN r, s.uuid AS source_uuid, t.uuid AS target_uuid, "
                "type(r) AS rel_type "
                "LIMIT $limit",
                graph_id=graph_id,
                search_query=query,
                limit=limit,
            )
            return self._parse_edges(result)

    def _rrf_merge_nodes(
        self,
        vector_results: List[GraphNode],
        fulltext_results: List[GraphNode],
        limit: int,
        k: int = 60,
    ) -> List[GraphNode]:
        """Reciprocal Rank Fusion 合并两组搜索结果"""
        scores: Dict[str, float] = {}
        node_map: Dict[str, GraphNode] = {}

        for rank, node in enumerate(vector_results):
            scores[node.uuid] = scores.get(node.uuid, 0) + 1.0 / (k + rank + 1)
            node_map[node.uuid] = node

        for rank, node in enumerate(fulltext_results):
            scores[node.uuid] = scores.get(node.uuid, 0) + 1.0 / (k + rank + 1)
            if node.uuid not in node_map:
                node_map[node.uuid] = node

        sorted_uuids = sorted(scores.keys(), key=lambda u: scores[u], reverse=True)
        return [node_map[u] for u in sorted_uuids[:limit]]

    @staticmethod
    def _escape_lucene(query: str) -> str:
        """转义 Lucene 查询中的特殊字符"""
        special_chars = r'+-&|!(){}[]^"~*?:\/'
        result = []
        for ch in query:
            if ch in special_chars:
                result.append('\\')
            result.append(ch)
        return ''.join(result)

    # ========== 连接管理 ==========

    def close(self) -> None:
        """关闭 Neo4j 驱动"""
        if self._driver:
            self._driver.close()
            logger.info("Neo4j 连接已关闭")
