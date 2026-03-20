"""
本地嵌入服务
使用 sentence-transformers 生成文本嵌入向量，用于语义搜索
"""

from typing import List, Optional

from ..utils.logger import get_logger
from ..config import Config

logger = get_logger('mirofish.embedding')


class EmbeddingService:
    """
    本地嵌入服务

    使用 sentence-transformers 模型生成嵌入向量。
    默认使用 all-MiniLM-L6-v2（384维，速度快，效果好）。
    支持 cross-encoder 重排序。
    """

    _instance: Optional['EmbeddingService'] = None

    def __init__(
        self,
        model_name: Optional[str] = None,
        device: Optional[str] = None,
    ):
        self.model_name = model_name or getattr(Config, 'EMBEDDING_MODEL', 'all-MiniLM-L6-v2')
        self.device = device or getattr(Config, 'EMBEDDING_DEVICE', 'cpu')
        self._model = None
        self._cross_encoder = None
        logger.info(f"EmbeddingService 配置: model={self.model_name}, device={self.device}")

    @classmethod
    def get_instance(cls) -> 'EmbeddingService':
        """获取单例实例（延迟初始化模型）"""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @property
    def model(self):
        """延迟加载嵌入模型"""
        if self._model is None:
            from sentence_transformers import SentenceTransformer
            logger.info(f"加载嵌入模型: {self.model_name} (device={self.device})")
            self._model = SentenceTransformer(self.model_name, device=self.device)
            logger.info(f"嵌入模型加载完成，维度: {self._model.get_sentence_embedding_dimension()}")
        return self._model

    @property
    def dimensions(self) -> int:
        """获取嵌入维度"""
        return self.model.get_sentence_embedding_dimension()

    def embed(self, texts: List[str]) -> List[List[float]]:
        """
        批量生成嵌入向量

        Args:
            texts: 文本列表

        Returns:
            嵌入向量列表
        """
        if not texts:
            return []
        embeddings = self.model.encode(texts, show_progress_bar=False)
        return embeddings.tolist()

    def embed_single(self, text: str) -> List[float]:
        """生成单个文本的嵌入向量"""
        return self.embed([text])[0]

    def rerank(self, query: str, documents: List[str], top_k: int = 10) -> List[tuple]:
        """
        使用 cross-encoder 重排序

        Args:
            query: 查询文本
            documents: 候选文档列表
            top_k: 返回前 k 个结果

        Returns:
            [(document, score), ...] 按相关性降序排列
        """
        if not documents:
            return []

        if self._cross_encoder is None:
            from sentence_transformers import CrossEncoder
            reranker_model = getattr(Config, 'RERANKER_MODEL', 'cross-encoder/ms-marco-MiniLM-L-6-v2')
            logger.info(f"加载 cross-encoder 重排序模型: {reranker_model}")
            self._cross_encoder = CrossEncoder(reranker_model, device=self.device)

        pairs = [(query, doc) for doc in documents]
        scores = self._cross_encoder.predict(pairs)

        scored_docs = list(zip(documents, scores))
        scored_docs.sort(key=lambda x: x[1], reverse=True)

        return scored_docs[:top_k]
