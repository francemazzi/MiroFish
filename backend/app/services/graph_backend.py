"""
图谱后端抽象接口
定义所有图谱操作的统一接口，支持多种后端实现（Neo4j、Zep等）
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field


@dataclass
class GraphNode:
    """图谱节点"""
    uuid: str
    name: str
    labels: List[str]
    summary: str
    attributes: Dict[str, Any]
    created_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "uuid": self.uuid,
            "name": self.name,
            "labels": self.labels,
            "summary": self.summary,
            "attributes": self.attributes,
            "created_at": self.created_at,
        }


@dataclass
class GraphEdge:
    """图谱边"""
    uuid: str
    name: str
    fact: str
    source_node_uuid: str
    target_node_uuid: str
    attributes: Dict[str, Any] = field(default_factory=dict)
    created_at: Optional[str] = None
    valid_at: Optional[str] = None
    invalid_at: Optional[str] = None
    expired_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "uuid": self.uuid,
            "name": self.name,
            "fact": self.fact,
            "source_node_uuid": self.source_node_uuid,
            "target_node_uuid": self.target_node_uuid,
            "attributes": self.attributes,
            "created_at": self.created_at,
            "valid_at": self.valid_at,
            "invalid_at": self.invalid_at,
            "expired_at": self.expired_at,
        }


@dataclass
class GraphSearchResult:
    """图谱搜索结果"""
    nodes: List[GraphNode] = field(default_factory=list)
    edges: List[GraphEdge] = field(default_factory=list)
    facts: List[str] = field(default_factory=list)


class GraphBackend(ABC):
    """
    图谱后端抽象接口

    所有图谱操作的统一接口，支持不同的后端实现。
    """

    # --- 图谱生命周期 ---

    @abstractmethod
    def create_graph(self, graph_id: str, name: str, description: str) -> str:
        """创建图谱，返回 graph_id"""
        ...

    @abstractmethod
    def delete_graph(self, graph_id: str) -> None:
        """删除图谱"""
        ...

    @abstractmethod
    def set_ontology(self, graph_id: str, ontology: Dict[str, Any]) -> None:
        """
        设置图谱本体（实体类型和边类型定义）

        Args:
            graph_id: 图谱ID
            ontology: 本体定义，包含 entity_types 和 edge_types
        """
        ...

    # --- 文本摄入（自动提取实体/关系） ---

    @abstractmethod
    def ingest_text(self, graph_id: str, text: str) -> str:
        """
        摄入文本，自动提取实体和关系并存入图谱

        Args:
            graph_id: 图谱ID
            text: 要摄入的文本

        Returns:
            episode_id: 用于跟踪处理状态
        """
        ...

    @abstractmethod
    def ingest_text_batch(self, graph_id: str, texts: List[str]) -> List[str]:
        """
        批量摄入文本

        Returns:
            episode_ids 列表
        """
        ...

    @abstractmethod
    def get_episode_status(self, episode_id: str) -> bool:
        """检查 episode 是否处理完成"""
        ...

    # --- 节点操作 ---

    @abstractmethod
    def get_all_nodes(self, graph_id: str) -> List[GraphNode]:
        """获取图谱的所有节点"""
        ...

    @abstractmethod
    def get_node(self, node_uuid: str) -> Optional[GraphNode]:
        """获取单个节点"""
        ...

    @abstractmethod
    def get_node_edges(self, node_uuid: str) -> List[GraphEdge]:
        """获取节点相关的所有边"""
        ...

    # --- 边操作 ---

    @abstractmethod
    def get_all_edges(self, graph_id: str) -> List[GraphEdge]:
        """获取图谱的所有边"""
        ...

    # --- 搜索 ---

    @abstractmethod
    def search(
        self,
        graph_id: str,
        query: str,
        limit: int = 10,
        scope: str = "edges",
    ) -> GraphSearchResult:
        """
        图谱语义搜索

        Args:
            graph_id: 图谱ID
            query: 搜索查询
            limit: 返回结果数量
            scope: 搜索范围 ("edges", "nodes", "both")

        Returns:
            GraphSearchResult
        """
        ...

    # --- 连接管理 ---

    def close(self) -> None:
        """关闭后端连接（可选实现）"""
        pass
