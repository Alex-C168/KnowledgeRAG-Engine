"""基础 RAG 服务：文档分块、向量索引、检索和受证据约束的回答生成。"""

from __future__ import annotations

import json
import logging
import math
import re
import threading
from pathlib import Path
from uuid import uuid4

import httpx
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, FieldCondition, Filter, MatchValue, PointStruct, VectorParams

from backend.app.core import llm_client
from backend.app.core.config import Settings
from backend.app.core.http_guard import llm_chat_endpoint, validate_outbound_url
from backend.app.core.prompts import (
    HYDE_PROMPT_VERSION,
    HYDE_SYSTEM_PROMPT,
    RAG_ANSWER_PROMPT_VERSION,
    RAG_ANSWER_SYSTEM_PROMPT,
    build_rag_answer_prompt,
)
from backend.app.models.financial import DocumentChunkInfo, DocumentRAGResponse, EvidenceItem

logger = logging.getLogger(__name__)


class DocumentRAGService:
    """为已上传投研文档维护独立 RAG 索引，不依赖金融关系图谱。"""

    def __init__(self, settings: Settings) -> None:
        """初始化本地索引文件；Qdrant 仅在连接和 Embedding 可用时作为优先后端。"""
        self.settings = settings
        self.index_path = settings.data_dir / "document_rag_index.json"
        self._lock = threading.RLock()
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.index_path.exists():
            self._write_local_index({"chunks": []})

    def sync_document(self, document_path: Path, display_name: str) -> tuple[int, str]:
        """用最新 Markdown 重建单个文档的分块索引，并返回分块数量及实际后端。"""
        chunks = self._split_document(document_path.read_text(encoding="utf-8", errors="replace"))
        knowledge_base_id = self._document_knowledge_base(document_path)
        records = [
            {
                "id": str(uuid4()),
                "document_name": display_name,
                "path": str(document_path),
                "chunk_index": index,
                "text": text,
                "knowledge_base_id": knowledge_base_id,
            }
            for index, text in enumerate(chunks)
        ]
        self._replace_local_document(display_name, records)
        if not records:
            self._delete_qdrant_document(display_name)
            return 0, "local"
        if not self.settings.qdrant_url:
            return len(records), "local"

        try:
            vectors = self._embed([item["text"] for item in records])
            self._upsert_qdrant(display_name, records, vectors)
            return len(records), "qdrant"
        except Exception:
            # 向量服务暂不可用时仍保留本地分块，让文档问答可以确定性降级运行。
            logger.warning("Qdrant 向量索引失败 document=%s，保留本地分块降级运行", display_name, exc_info=True)
            return len(records), "local"

    def remove_document(self, document_name: str) -> None:
        """删除指定文档在本地索引和 Qdrant 中的全部分块。"""
        self._replace_local_document(document_name, [])
        self._delete_qdrant_document(document_name)

    def document_chunks(self, document_name: str) -> list[DocumentChunkInfo]:
        """返回当前本地索引中的真实分块，供用户核对解析质量。"""
        self._bootstrap_existing_documents()
        records = [
            item for item in self._read_local_index()["chunks"]
            if item.get("document_name") == document_name
        ]
        return [
            DocumentChunkInfo(
                id=str(item["id"]),
                document_name=str(item["document_name"]),
                chunk_index=int(item.get("chunk_index") or 0),
                text=str(item["text"]),
                knowledge_base_id=str(item.get("knowledge_base_id") or "default"),
            )
            for item in sorted(records, key=lambda row: int(row.get("chunk_index") or 0))
        ]

    def answer(
        self,
        question: str,
        knowledge_base_id: str = "default",
        document_names: list[str] | None = None,
    ) -> DocumentRAGResponse:
        """先检索真实文档片段，再要求模型只根据片段回答；模型不可用时返回抽取式结果。"""
        question = question.strip()
        if not question:
            return DocumentRAGResponse(answer="请输入需要检索的文档问题。")

        self._bootstrap_existing_documents()
        records, backend = self._retrieve(question, knowledge_base_id, document_names)
        records = self._limit_to_mentioned_documents(question, records, knowledge_base_id, document_names)
        if not records:
            return DocumentRAGResponse(
                answer="当前没有可检索的文档内容。请先在“文档管理”上传并解析投研文档。",
                trace=["RAG 检索：索引为空"],
                retrieval_backend=backend,
            )

        structural_answer = self._answer_mode_inventory(question, knowledge_base_id, document_names)
        if structural_answer is not None:
            answer, sources = structural_answer
            return DocumentRAGResponse(
                answer=answer,
                sources=sources,
                trace=[
                    "文档结构解析：统计 Markdown 模式标题",
                    f"检索后端：{backend}",
                    "回答方式：确定性结构统计",
                ],
                retrieval_backend=backend,
                generation_backend="确定性结构统计",
            )

        sources = [
            EvidenceItem(
                document_id=item["id"],
                title=item["document_name"],
                path=item.get("path"),
                excerpt=item["text"],
                index=position + 1,
            )
            for position, item in enumerate(records)
        ]
        answer, generation_backend = self._generate_answer(question, sources)
        trace = [
            f"RAG 检索：命中 {len(sources)} 个文档片段",
            f"检索后端：{backend}",
            f"回答方式：{generation_backend}",
        ]
        cited = self._citation_numbers(answer)
        if cited:
            trace.append(f"行内引用：{sorted(set(cited))}，均已对齐来源序号")
        return DocumentRAGResponse(
            answer=answer,
            sources=sources,
            trace=trace,
            retrieval_backend=backend,
            generation_backend=generation_backend,
        )

    def answer_stream(
        self,
        question: str,
        knowledge_base_id: str = "default",
        document_names: list[str] | None = None,
    ):
        """answer() 的流式版本：逐 token 推送回答，最后一个事件携带完整权威结果。

        事件协议：{"type": "token", "value": str} 与
        {"type": "final", "result": DocumentRAGResponse}。引用越界或模型失败时，
        最终结果会替换已流出的内容，保证前端展示的始终是可信答案。
        """
        question = question.strip()
        if not question:
            yield {"type": "final", "result": DocumentRAGResponse(answer="请输入需要检索的文档问题。").model_dump(mode="json")}
            return

        self._bootstrap_existing_documents()
        records, backend = self._retrieve(question, knowledge_base_id, document_names)
        records = self._limit_to_mentioned_documents(question, records, knowledge_base_id, document_names)
        if not records:
            yield {"type": "final", "result": DocumentRAGResponse(
                answer="当前没有可检索的文档内容。请先在“文档管理”上传并解析投研文档。",
                trace=["RAG 检索：索引为空"],
                retrieval_backend=backend,
            ).model_dump(mode="json")}
            return

        structural_answer = self._answer_mode_inventory(question, knowledge_base_id, document_names)
        if structural_answer is not None:
            answer, sources = structural_answer
            yield {"type": "final", "result": DocumentRAGResponse(
                answer=answer,
                sources=sources,
                trace=[
                    "文档结构解析：统计 Markdown 模式标题",
                    f"检索后端：{backend}",
                    "回答方式：确定性结构统计",
                ],
                retrieval_backend=backend,
                generation_backend="确定性结构统计",
            ).model_dump(mode="json")}
            return

        sources = [
            EvidenceItem(
                document_id=item["id"],
                title=item["document_name"],
                path=item.get("path"),
                excerpt=item["text"],
                index=position + 1,
            )
            for position, item in enumerate(records)
        ]
        answer = ""
        generation_backend = "抽取式降级"
        for event in self._generate_answer_stream(question, sources):
            if event["type"] == "token":
                yield event
            else:
                answer, generation_backend = event["answer"], event["backend"]

        trace = [
            f"RAG 检索：命中 {len(sources)} 个文档片段",
            f"检索后端：{backend}",
            f"回答方式：{generation_backend}",
        ]
        cited = self._citation_numbers(answer)
        if cited:
            trace.append(f"行内引用：{sorted(set(cited))}，均已对齐来源序号")
        yield {"type": "final", "result": DocumentRAGResponse(
            answer=answer,
            sources=sources,
            trace=trace,
            retrieval_backend=backend,
            generation_backend=generation_backend,
        ).model_dump(mode="json")}

    def retrieval_preview(
        self,
        question: str,
        knowledge_base_id: str = "default",
        document_names: list[str] | None = None,
    ) -> dict:
        """命中测试：只运行双路召回与 RRF 融合，不调用回答模型，用于调参时核对检索质量。"""
        question = question.strip()
        if not question:
            return {"backend": "-", "results": []}
        self._bootstrap_existing_documents()
        records, backend = self._retrieve(question, knowledge_base_id, document_names)
        records = self._limit_to_mentioned_documents(question, records, knowledge_base_id, document_names)
        return {
            "backend": backend,
            "results": [
                {
                    "document_name": item["document_name"],
                    "text": item["text"],
                    "path": item.get("path"),
                }
                for item in records[: self.settings.rag_top_k]
            ],
        }

    def _answer_mode_inventory(
        self,
        question: str,
        knowledge_base_id: str,
        document_names: list[str] | None = None,
    ) -> tuple[str, list[EvidenceItem]] | None:
        """确定性回答模式数量/清单，避免标题跨分块时由模型漏数或补写。"""
        compact_question = re.sub(r"\s+", "", question)
        asks_for_modes = bool(re.search(r"(?:有|共|包含)?(?:几|多少)种模式|有哪些模式|模式(?:有|共)(?:几|多少)种", compact_question))
        if not asks_for_modes:
            return None

        all_records = [
            item for item in self._read_local_index()["chunks"]
            if str(item.get("knowledge_base_id") or "default") == knowledge_base_id
        ]
        selected_names = {name.casefold() for name in document_names or []}
        if selected_names:
            all_records = [
                item for item in all_records
                if str(item.get("document_name") or "").casefold() in selected_names
            ]
        mentioned = self._mentioned_document_names(question)
        if mentioned:
            all_records = [item for item in all_records if item.get("document_name") in mentioned]

        document_names = sorted({str(item.get("document_name") or "") for item in all_records if item.get("document_name")})
        # 多文档且未指定文件时，“文档中”语义不明确，继续走常规 RAG 生成。
        if not mentioned and not selected_names and len(document_names) != 1:
            return None

        mode_rows: list[tuple[str, list[str], dict[str, str]]] = []
        for document_name in document_names:
            document_records = sorted(
                (item for item in all_records if item.get("document_name") == document_name),
                key=lambda item: int(item.get("chunk_index") or 0),
            )
            modes: list[str] = []
            seen: set[str] = set()
            for item in document_records:
                for title in re.findall(r"(?m)^#{1,6}\s*([^\n#]*?模式)\s*$", str(item.get("text") or "")):
                    normalized = title.strip()
                    if normalized and normalized not in seen:
                        seen.add(normalized)
                        modes.append(normalized)
            if modes and document_records:
                mode_rows.append((document_name, modes, document_records[0]))

        if not mode_rows:
            return None

        total = sum(len(modes) for _, modes, _ in mode_rows)
        if len(mode_rows) == 1:
            document_name, modes, first_record = mode_rows[0]
            answer = f"文档中共有 {len(modes)} 种模式：\n" + "\n".join(
                f"{index}. {mode}" for index, mode in enumerate(modes, start=1)
            )
            sources = [self._mode_evidence(document_name, modes, first_record, index=1)]
            return answer, sources

        answer_lines = [f"指定文档中共识别到 {total} 种模式："]
        sources: list[EvidenceItem] = []
        for source_position, (document_name, modes, first_record) in enumerate(mode_rows, start=1):
            answer_lines.append(f"\n《{document_name}》（{len(modes)} 种）：" + "、".join(modes))
            sources.append(self._mode_evidence(document_name, modes, first_record, index=source_position))
        return "\n".join(answer_lines), sources

    @staticmethod
    def _mode_evidence(document_name: str, modes: list[str], record: dict[str, str], index: int | None = None) -> EvidenceItem:
        """把结构统计证据压缩为原始标题清单，而不是返回整段无关正文。"""
        return EvidenceItem(
            document_id=str(record.get("id") or document_name),
            title=document_name,
            path=str(record.get("path") or "") or None,
            excerpt="\n".join(f"###### {mode}" for mode in modes),
            index=index,
        )

    def _limit_to_mentioned_documents(
        self,
        question: str,
        records: list[dict[str, str]],
        knowledge_base_id: str = "default",
        document_names: list[str] | None = None,
    ) -> list[dict[str, str]]:
        """问题明确写出文件名时，只保留该文件证据，防止跨文档片段污染答案。"""
        selected_names = {name.casefold() for name in document_names or []}
        records = [
            item for item in records
            if not selected_names or str(item.get("document_name") or "").casefold() in selected_names
        ]
        mentioned = self._mentioned_document_names(question)
        if not mentioned:
            return records
        limited = [item for item in records if item.get("document_name") in mentioned]
        if limited:
            return limited
        return [
            item for item in self._read_local_index()["chunks"]
            if item.get("document_name") in mentioned
            and item.get("knowledge_base_id", "default") == knowledge_base_id
            and (not selected_names or str(item.get("document_name") or "").casefold() in selected_names)
        ][: self.settings.rag_top_k]

    def _split_document(self, text: str) -> list[str]:
        """按段落优先切分 Markdown，并保留少量重叠以避免语义在边界处断裂。"""
        normalized = re.sub(r"\r\n?", "\n", text).strip()
        if not normalized:
            return []
        chunks: list[str] = []
        current = ""
        for paragraph in re.split(r"\n\s*\n", normalized):
            paragraph = paragraph.strip()
            if not paragraph:
                continue
            candidate = f"{current}\n\n{paragraph}".strip()
            if current and len(candidate) > self.settings.rag_chunk_size:
                chunks.append(current)
                overlap = current[-self.settings.rag_chunk_overlap:]
                current = f"{overlap}\n\n{paragraph}".strip()
            else:
                current = candidate
        if current:
            chunks.append(current)

        # 单段超长文本继续按固定窗口拆分，避免单个向量超过模型上下文限制。
        result: list[str] = []
        for chunk in chunks:
            if len(chunk) <= self.settings.rag_chunk_size:
                result.append(chunk)
                continue
            step = max(1, self.settings.rag_chunk_size - self.settings.rag_chunk_overlap)
            result.extend(chunk[start:start + self.settings.rag_chunk_size] for start in range(0, len(chunk), step))
        return [chunk for chunk in result if chunk.strip()]

    def _retrieve(
        self,
        question: str,
        knowledge_base_id: str = "default",
        document_names: list[str] | None = None,
    ) -> tuple[list[dict[str, str]], str]:
        """词法与向量两路召回后做 RRF 重排融合；向量路可用 HyDE 改写提升语义召回。"""
        search_question = self._strip_mentioned_document_names(question)
        top_k = self.settings.rag_top_k
        lexical_records = self._lexical_search(
            search_question, knowledge_base_id, document_names, limit=top_k * 3,
        )
        try:
            if self.settings.qdrant_url:
                embed_text = search_question
                hyde_used = False
                if self.settings.rag_hyde_enabled:
                    hypothetical = self._hypothetical_answer(search_question)
                    if hypothetical:
                        embed_text, hyde_used = hypothetical, True
                vector = self._embed([embed_text])[0]
                vector_records = self._query_qdrant(
                    vector, knowledge_base_id, document_names, limit=top_k * 3,
                )
                if vector_records:
                    merged = self._reciprocal_rank_fusion(lexical_records, vector_records)
                    backend = "Qdrant + 本地混合检索（RRF 重排）" + (" · HyDE 改写" if hyde_used else "")
                    return merged[:top_k], backend
        except Exception:
            pass
        return lexical_records[:top_k], "本地词法检索"

    @staticmethod
    def _reciprocal_rank_fusion(*ranked_lists: list[dict[str, str]], k: int = 60) -> list[dict[str, str]]:
        """按倒数排名融合多路召回结果：命中越多、排名越靠前的分块得分越高。"""
        scores: dict[tuple[str, str], list] = {}
        for records in ranked_lists:
            for rank, item in enumerate(records):
                key = (item["document_name"], item["text"])
                entry = scores.setdefault(key, [0.0, item])
                entry[0] += 1.0 / (k + rank + 1)
        return [item for _, item in sorted(scores.values(), key=lambda pair: pair[0], reverse=True)]

    def _hypothetical_answer(self, question: str) -> str | None:
        """HyDE：让对话模型生成一段假设性原文用于向量召回；失败时静默回退原问题。"""
        try:
            endpoint = llm_chat_endpoint(self.settings.llm_api_base, self.settings.llm_allow_private_endpoints)
            # HyDE 处在检索关键路径上，延迟敏感：不重试，失败立即回退原问题。
            response = llm_client.post_json(
                url=endpoint,
                headers=self._llm_headers(),
                payload={
                    "model": self.settings.chat_model,
                    "messages": [
                        {"role": "system", "content": HYDE_SYSTEM_PROMPT},
                        {"role": "user", "content": question},
                    ],
                    "temperature": 0,
                    "max_tokens": 200,
                },
                timeout=20,
                allow_private=self.settings.llm_allow_private_endpoints,
                breaker_threshold=0,
                label="HyDE 改写",
                model=self.settings.chat_model,
                prompt_version=HYDE_PROMPT_VERSION,
            )
            text = response.json()["choices"][0]["message"]["content"].strip()
            return text if len(text) >= 8 else None
        except (llm_client.LLMError, ValueError) as exc:
            logger.info("HyDE 改写失败，回退原问题检索：%s", getattr(exc, "error_type", exc))
            return None

    def _llm_headers(self) -> dict[str, str]:
        """构造 OpenAI 兼容接口的公共请求头。"""
        headers = {"Content-Type": "application/json"}
        if self.settings.llm_api_key:
            headers["Authorization"] = f"Bearer {self.settings.llm_api_key}"
        return headers

    def _mentioned_document_names(self, question: str) -> set[str]:
        """识别问题中明确写出的已上传文件名或不带扩展名的文件名。"""
        normalized_question = re.sub(r"\s+", "", question).lower()
        document_names = {
            str(item.get("document_name") or "")
            for item in self._read_local_index()["chunks"]
            if item.get("document_name")
        }
        return {
            name
            for name in document_names
            if re.sub(r"\s+", "", name).lower() in normalized_question
            or re.sub(r"\s+", "", Path(name).stem).lower() in normalized_question
        }

    def _strip_mentioned_document_names(self, question: str) -> str:
        """文件名只用于限定来源，不参与正文相关性评分。"""
        stripped = question
        for name in self._mentioned_document_names(question):
            stripped = re.sub(re.escape(name), " ", stripped, flags=re.IGNORECASE)
            stripped = re.sub(re.escape(Path(name).stem), " ", stripped, flags=re.IGNORECASE)
        return stripped.strip() or question

    def _bootstrap_existing_documents(self) -> None:
        """索引为空时快速接管升级前已有的 Markdown，确保无需重新上传即可问答。"""
        if self._read_local_index()["chunks"]:
            return
        for document_path in sorted(self.settings.upload_dir.glob("*.md")):
            metadata_path = document_path.with_name(f"{document_path.stem}.metadata.json")
            display_name = document_path.name
            if metadata_path.exists():
                try:
                    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                    display_name = str(metadata.get("source_name") or display_name)
                except Exception:
                    pass
            chunks = self._split_document(document_path.read_text(encoding="utf-8", errors="replace"))
            records = [
                {
                    "id": str(uuid4()),
                    "document_name": display_name,
                    "path": str(document_path),
                    "chunk_index": index,
                    "text": text,
                    "knowledge_base_id": self._document_knowledge_base(document_path),
                }
                for index, text in enumerate(chunks)
            ]
            self._replace_local_document(display_name, records)

    def _embed(self, texts: list[str]) -> list[list[float]]:
        """始终调用本地 Ollama Embedding，第三方服务只负责对话生成。"""
        endpoint = validate_outbound_url(
            f"{self.settings.ollama_api_base.rstrip('/')}/embeddings",
            allow_private=self.settings.llm_allow_private_endpoints,
        )
        headers = {"Content-Type": "application/json"}
        response = httpx.post(
            endpoint,
            headers=headers,
            json={"model": self.settings.ollama_embedding_model, "input": texts},
            timeout=120,
        )
        response.raise_for_status()
        data = response.json().get("data", [])
        vectors = [item.get("embedding") for item in sorted(data, key=lambda item: item.get("index", 0))]
        if len(vectors) != len(texts) or not all(isinstance(vector, list) and vector for vector in vectors):
            raise ValueError("Embedding 服务未返回完整向量")
        return vectors

    def _qdrant_client(self) -> QdrantClient:
        """创建 Qdrant 客户端；未配置地址时直接触发本地检索降级。"""
        if not self.settings.qdrant_url:
            raise ValueError("未配置 Qdrant")
        return QdrantClient(
            url=self.settings.qdrant_url,
            api_key=self.settings.qdrant_api_key or None,
            timeout=15,
        )

    def _collection_name(self) -> str:
        """第三方切换不改变本地向量模型，因此始终复用同一集合。"""
        return self.settings.rag_collection_name

    def _upsert_qdrant(self, document_name: str, records: list[dict[str, str]], vectors: list[list[float]]) -> None:
        """替换某文档全部旧向量，防止重新抽取留下过期分块。"""
        client = self._qdrant_client()
        collection_name = self._collection_name()
        if not client.collection_exists(collection_name):
            client.create_collection(
                collection_name=collection_name,
                vectors_config=VectorParams(size=len(vectors[0]), distance=Distance.COSINE),
            )
        self._delete_qdrant_document(document_name, client)
        client.upsert(
            collection_name=collection_name,
            points=[
                PointStruct(
                    id=record["id"],
                    vector=vector,
                    payload=record,
                )
                for record, vector in zip(records, vectors, strict=True)
            ],
            wait=True,
        )

    def _delete_qdrant_document(self, document_name: str, client: QdrantClient | None = None) -> None:
        """删除 Qdrant 文档分块；无集合或连接异常时不影响本地索引。"""
        try:
            client = client or self._qdrant_client()
            collection_name = self._collection_name()
            if not client.collection_exists(collection_name):
                return
            client.delete(
                collection_name=collection_name,
                points_selector=Filter(
                    must=[FieldCondition(key="document_name", match=MatchValue(value=document_name))]
                ),
                wait=True,
            )
        except Exception:
            return

    def _query_qdrant(
        self,
        vector: list[float],
        knowledge_base_id: str = "default",
        document_names: list[str] | None = None,
        limit: int | None = None,
    ) -> list[dict[str, str]]:
        """从 Qdrant 读取评分最高的文档分块和原始元数据。"""
        fetch_count = limit or self.settings.rag_top_k
        client = self._qdrant_client()
        collection_name = self._collection_name()
        if not client.collection_exists(collection_name):
            return []
        result = client.query_points(
            collection_name=collection_name,
            query=vector,
            query_filter=None if knowledge_base_id == "default" else Filter(
                must=[FieldCondition(key="knowledge_base_id", match=MatchValue(value=knowledge_base_id))]
            ),
            limit=max(fetch_count * 10, 50) if document_names else fetch_count * 3,
            with_payload=True,
        )
        local_records = self._read_local_index()["chunks"]
        valid_chunks = {
            (
                str(item.get("document_name") or ""),
                str(item.get("text") or ""),
                str(item.get("knowledge_base_id") or "default"),
            )
            for item in local_records
        }
        rows: list[dict[str, str]] = []
        selected_names = {name.casefold() for name in document_names or []}
        for point in result.points:
            payload = point.payload or {}
            if not payload.get("text") or not payload.get("document_name"):
                continue
            if str(payload.get("knowledge_base_id") or "default") != knowledge_base_id:
                continue
            if selected_names and str(payload.get("document_name") or "").casefold() not in selected_names:
                continue
            chunk_key = (
                str(payload["document_name"]),
                str(payload["text"]),
                str(payload.get("knowledge_base_id") or "default"),
            )
            if chunk_key not in valid_chunks:
                continue
            rows.append({
                "id": str(point.id),
                "document_name": str(payload["document_name"]),
                "path": str(payload.get("path") or ""),
                "chunk_index": str(payload.get("chunk_index") or 0),
                "text": str(payload["text"]),
                "knowledge_base_id": str(payload.get("knowledge_base_id") or "default"),
            })
        return rows[:fetch_count]

    def _lexical_search(
        self,
        question: str,
        knowledge_base_id: str = "default",
        document_names: list[str] | None = None,
        limit: int | None = None,
    ) -> list[dict[str, str]]:
        """无向量服务时用 CJK 双字片段与英文词的重叠度进行稳定降级检索。"""
        fetch_count = limit or self.settings.rag_top_k
        tokens = self._tokens(question)
        intent_terms = {
            term for term in (
                "供应商", "供应链", "客户", "股权", "担保", "关键人物",
                "项目名称", "技术栈", "方案", "依赖", "结论", "风险",
            ) if term in question
        }
        scored: list[tuple[float, dict[str, str]]] = []
        selected_names = {name.casefold() for name in document_names or []}
        for item in self._read_local_index()["chunks"]:
            if item.get("knowledge_base_id", "default") != knowledge_base_id:
                continue
            if selected_names and str(item.get("document_name") or "").casefold() not in selected_names:
                continue
            text_tokens = self._tokens(item["text"])
            if not text_tokens:
                continue
            overlap = tokens & text_tokens
            score = len(overlap) / math.sqrt(max(1, len(tokens)) * max(1, len(text_tokens)))
            score += sum(1.0 for term in intent_terms if term in item["text"])
            if score > 0:
                scored.append((score, item))
        return [item for _, item in sorted(scored, key=lambda pair: pair[0], reverse=True)[:fetch_count]]

    @staticmethod
    def _document_knowledge_base(document_path: Path) -> str:
        """从文档伴随元数据读取知识库归属，旧文档归入默认知识库。"""
        metadata_path = document_path.with_name(f"{document_path.stem}.metadata.json")
        if metadata_path.exists():
            try:
                return str(json.loads(metadata_path.read_text(encoding="utf-8")).get("knowledge_base_id") or "default")
            except Exception:
                pass
        return "default"

    @staticmethod
    def _tokens(text: str) -> set[str]:
        """生成适合中文和英文混合文档的轻量检索 token。"""
        normalized = re.sub(r"\s+", "", text.lower())
        chinese = re.findall(r"[\u4e00-\u9fff]{2,}", normalized)
        chinese_bigrams = {segment[index:index + 2] for segment in chinese for index in range(len(segment) - 1)}
        terms = set(re.findall(r"[a-z0-9_+#.-]{2,}", normalized))
        return chinese_bigrams | terms

    def _answer_prompt(self, question: str, sources: list[EvidenceItem]) -> tuple[str, int]:
        """构建证据约束提示词（正文与版本集中在 core.prompts），返回 (提示词, 有效来源数)。"""
        source_count = min(len(sources), self.settings.rag_top_k)
        context = "\n\n".join(
            f"[来源 {index + 1}: {source.title}]\n{source.excerpt[:900]}"
            for index, source in enumerate(sources[: self.settings.rag_top_k])
        )
        return build_rag_answer_prompt(question, context, source_count), source_count

    def _generate_answer(self, question: str, sources: list[EvidenceItem]) -> tuple[str, str]:
        """让模型仅根据检索证据组织答案，并用 [N] 标注来源序号；引用越界或失败时返回原文摘录。"""
        prompt, source_count = self._answer_prompt(question, sources)
        try:
            endpoint = llm_chat_endpoint(self.settings.llm_api_base, self.settings.llm_allow_private_endpoints)
        except ValueError as exc:
            logger.error("RAG 回答 LLM 地址不合法：%s", exc)
            return self._extractive_answer(sources), "抽取式降级"
        try:
            # 传输细节（SSRF 复核、重试退避、熔断、用量日志）统一由 llm_client 承担。
            response = llm_client.post_json(
                url=endpoint,
                headers=self._llm_headers(),
                payload={
                    "model": self.settings.chat_model,
                    "messages": [
                        {"role": "system", "content": RAG_ANSWER_SYSTEM_PROMPT},
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0,
                    # 推理模型会先消耗 reasoning token；预算过小会得到 HTTP 200 但正文为空。
                    "max_tokens": 1200,
                },
                timeout=90,
                retry_delays=llm_client.parse_retry_delays(self.settings.llm_retry_delays),
                allow_private=self.settings.llm_allow_private_endpoints,
                breaker_threshold=self.settings.llm_breaker_threshold,
                breaker_cooldown=self.settings.llm_breaker_cooldown_seconds,
                label="RAG 回答",
                model=self.settings.chat_model,
                prompt_version=RAG_ANSWER_PROMPT_VERSION,
            )
            answer = response.json()["choices"][0]["message"]["content"].strip()
        except llm_client.LLMError as exc:
            if exc.status_code in (401, 403):
                logger.error("RAG 回答鉴权失败，请检查 llm_api_key 配置")
            else:
                logger.warning("RAG 回答降级为抽取式答案 error_type=%s", exc.error_type)
            return self._extractive_answer(sources), f"抽取式降级（{exc.error_type}）"
        # 某些推理模型会返回 HTTP 200，但正文只剩一个未完成的开头。
        incomplete = len(answer) < 12 or answer.rstrip().endswith(("：", ":", "共有", "包括"))
        if answer and not incomplete:
            if self._citations_out_of_range(answer, source_count):
                # 模型编造了不存在的来源序号，证据链不可信，回退为可核对的原文罗列。
                logger.warning("RAG 回答引用越界 answer=%r", answer[:80])
                return self._extractive_answer(sources), "抽取式降级（引用越界）"
            return answer, f"已配置 LLM（{self.settings.chat_model}）"
        logger.warning("RAG 回答疑似截断或不完整 answer=%r，降级为抽取式答案", answer[:80])
        return self._extractive_answer(sources), "抽取式降级"

    def _generate_answer_stream(self, question: str, sources: list[EvidenceItem]):
        """流式生成回答：逐 token 产出；结束后执行与同步版一致的引用校验和降级。"""
        prompt, source_count = self._answer_prompt(question, sources)
        try:
            endpoint = llm_chat_endpoint(self.settings.llm_api_base, self.settings.llm_allow_private_endpoints)
        except ValueError as exc:
            logger.error("RAG 流式回答 LLM 地址不合法：%s", exc)
            yield {"type": "done", "answer": self._extractive_answer(sources), "backend": "抽取式降级"}
            return
        # 流式请求不做中途重试（已产出的增量无法撤回），但发起前同样检查熔断快速失败。
        llm_client.breaker_check(
            endpoint, self.settings.llm_breaker_threshold, self.settings.llm_breaker_cooldown_seconds
        )
        chunks: list[str] = []
        try:
            with httpx.stream(
                "POST",
                endpoint,
                headers=self._llm_headers(),
                json={
                    "model": self.settings.chat_model,
                    "messages": [
                        {"role": "system", "content": RAG_ANSWER_SYSTEM_PROMPT},
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0,
                    "max_tokens": 1200,
                    "stream": True,
                },
                timeout=90,
            ) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    line = line.strip()
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    delta = json.loads(payload)["choices"][0].get("delta", {}).get("content")
                    if delta:
                        chunks.append(delta)
                        yield {"type": "token", "value": delta}
        except httpx.TimeoutException:
            llm_client.breaker_record_failure(
                endpoint, self.settings.llm_breaker_threshold, self.settings.llm_breaker_cooldown_seconds
            )
            logger.warning("RAG 流式回答请求超时，已输出的部分内容将参与降级校验")
        except httpx.HTTPStatusError as exc:
            llm_client.breaker_record_failure(
                endpoint, self.settings.llm_breaker_threshold, self.settings.llm_breaker_cooldown_seconds
            )
            status = exc.response.status_code
            if status in (401, 403):
                logger.error("RAG 流式回答鉴权失败 status=%s，请检查 llm_api_key 配置", status)
            elif status == 429:
                logger.warning("RAG 流式回答触发限流 status=429，降级为抽取式答案")
            else:
                logger.warning("RAG 流式回答返回错误状态 status=%s，降级为抽取式答案", status)
        except Exception:
            llm_client.breaker_record_failure(
                endpoint, self.settings.llm_breaker_threshold, self.settings.llm_breaker_cooldown_seconds
            )
            logger.exception("RAG 流式回答出现未分类异常，降级为抽取式答案")
        else:
            llm_client.breaker_record_success(endpoint)
        answer = "".join(chunks).strip()
        # 与同步版一致：正文过短、疑似未完成或引用越界时降级为可核对的原文摘录。
        incomplete = len(answer) < 12 or answer.rstrip().endswith(("：", ":", "共有", "包括"))
        if answer and not incomplete and not self._citations_out_of_range(answer, source_count):
            yield {"type": "done", "answer": answer, "backend": f"已配置 LLM（{self.settings.chat_model}）"}
            return
        if answer and self._citations_out_of_range(answer, source_count):
            yield {"type": "done", "answer": self._extractive_answer(sources), "backend": "抽取式降级（引用越界）"}
            return
        yield {"type": "done", "answer": self._extractive_answer(sources), "backend": "抽取式降级"}

    def _extractive_answer(self, sources: list[EvidenceItem]) -> str:
        """生成带来源序号的原文罗列，作为模型不可用或引用越界时的确定性兜底。"""
        excerpts = "\n\n".join(
            f"[{index + 1}] 《{source.title}》：{source.excerpt[:500]}"
            for index, source in enumerate(sources[: self.settings.rag_top_k])
        )
        return f"未能连接回答模型，以下是与问题最相关的原文片段，请据此核对：\n\n{excerpts}"

    @staticmethod
    def _citation_numbers(text: str) -> list[int]:
        """提取回答正文中的行内引用序号，兼容 [1] 与模型仿写的 [来源 1]。"""
        numbers = [int(value) for value in re.findall(r"\[(\d{1,2})\]", text)]
        numbers.extend(int(value) for value in re.findall(r"\[来源\s*(\d{1,2})\]", text))
        return numbers

    @classmethod
    def _citations_out_of_range(cls, answer: str, source_count: int) -> bool:
        """校验所有行内引用序号都落在真实来源范围内。"""
        return any(number < 1 or number > source_count for number in cls._citation_numbers(answer))

    def _read_local_index(self) -> dict[str, list[dict[str, str]]]:
        """在线程锁保护下读取本地 RAG 分块索引。"""
        with self._lock:
            try:
                payload = json.loads(self.index_path.read_text(encoding="utf-8"))
                return {"chunks": list(payload.get("chunks", []))}
            except Exception:
                return {"chunks": []}

    def _replace_local_document(self, document_name: str, records: list[dict[str, str]]) -> None:
        """用新分块替换同名文档旧分块，再原子写回本地索引。"""
        payload = self._read_local_index()
        payload["chunks"] = [item for item in payload["chunks"] if item.get("document_name") != document_name]
        payload["chunks"].extend(records)
        self._write_local_index(payload)

    def _write_local_index(self, payload: dict[str, list[dict[str, str]]]) -> None:
        """以临时文件原子替换本地 RAG 索引。"""
        with self._lock:
            temporary = self.index_path.with_suffix(".tmp")
            temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            temporary.replace(self.index_path)
