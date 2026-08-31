"""管理上传文件、Markdown 转换产物及其来源元数据。"""

from datetime import datetime
import json
from pathlib import Path

from fastapi import UploadFile

from backend.app.models.documents import DocumentInfo
from backend.app.services.preprocessing_service import DocumentPreprocessor, SUPPORTED_EXTENSIONS


INDEXED_EXTENSIONS = {".md"}
METADATA_SUFFIX = ".metadata.json"


class DocumentService:
    """文档生命周期服务，负责保存、列举和安全删除索引输入文件。"""

    def __init__(self, upload_dir: Path) -> None:
        """绑定上传目录并初始化统一预处理器。"""
        self.upload_dir = upload_dir
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.preprocessor = DocumentPreprocessor()

    def list_documents(self) -> list[DocumentInfo]:
        """扫描 Markdown 输入文件，并还原原始文件名、格式和解析器信息。"""
        documents: list[DocumentInfo] = []
        for path in sorted(self.upload_dir.glob("*")):
            if not path.is_file() or path.suffix.lower() not in INDEXED_EXTENSIONS:
                continue
            stat = path.stat()
            metadata = self._read_metadata(path)
            source_name = metadata.get("source_name", path.name)
            source_extension = metadata.get("source_extension", path.suffix.lower())
            pdf_companion = self.upload_dir / f"{path.stem}.pdf"
            if not metadata and pdf_companion.exists():
                source_name = pdf_companion.name
                source_extension = ".pdf"
            documents.append(
                DocumentInfo(
                    name=path.name,
                    size_bytes=stat.st_size,
                    modified_at=datetime.fromtimestamp(stat.st_mtime),
                    extension=path.suffix.lower(),
                    source_name=source_name,
                    source_extension=source_extension,
                    parser=metadata.get("parser"),
                    knowledge_base_id=metadata.get("knowledge_base_id", "default"),
                )
            )
        return documents

    async def save_upload(self, file: UploadFile, knowledge_base_id: str = "default") -> DocumentInfo:
        """校验扩展名，保存原文件，转换为 Markdown 并写入伴随元数据。"""
        filename = Path(file.filename or "document.txt").name
        source_name = Path(filename)
        suffix = source_name.suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            supported = ", ".join(sorted(SUPPORTED_EXTENSIONS))
            raise ValueError(f"暂不支持该文件格式。当前支持：{supported}")

        content = await file.read()
        source_target = self._resolve_upload_path(filename)
        source_target.write_bytes(content)

        processed = self.preprocessor.preprocess(source_target, filename)
        target = self._resolve_upload_path(f"{source_name.stem}.md")
        target.write_text(processed.text, encoding="utf-8")
        self._write_metadata(
            target,
            {
                "source_name": filename,
                "source_extension": suffix,
                "parser": processed.parser,
                "knowledge_base_id": knowledge_base_id,
            },
        )
        stat = target.stat()
        return DocumentInfo(
            name=target.name,
            size_bytes=stat.st_size,
            modified_at=datetime.fromtimestamp(stat.st_mtime),
            extension=target.suffix.lower(),
            source_name=filename,
            source_extension=suffix,
            parser=processed.parser,
            knowledge_base_id=knowledge_base_id,
        )

    def delete_document(self, name: str) -> list[str]:
        """删除 Markdown、元数据和对应原文件，返回实际删除的文件名。"""
        filename = Path(name).name
        target = self._resolve_upload_path(filename)
        if target.suffix.lower() not in INDEXED_EXTENSIONS:
            raise ValueError("只能删除已进入索引输入的 Markdown 文档。")
        if not target.exists() or not target.is_file():
            raise FileNotFoundError(f"文档不存在：{filename}")

        deleted: list[str] = []
        target.unlink()
        deleted.append(target.name)
        metadata_path = self._metadata_path(target)
        metadata = self._read_metadata(target)
        if metadata_path.exists():
            metadata_path.unlink()
            deleted.append(metadata_path.name)

        source_name = metadata.get("source_name")
        if source_name and source_name != target.name:
            source_path = self._resolve_upload_path(Path(source_name).name)
            if source_path.exists() and source_path.is_file():
                source_path.unlink()
                deleted.append(source_path.name)

        return deleted

    def _resolve_upload_path(self, filename: str) -> Path:
        """解析目标路径并阻止通过文件名跳出上传目录。"""
        root = self.upload_dir.resolve()
        target = (self.upload_dir / filename).resolve()
        if target.parent != root:
            raise ValueError("非法文件名。")
        return target

    def _metadata_path(self, document_path: Path) -> Path:
        """计算某个 Markdown 文档的伴随元数据路径。"""
        return document_path.with_name(f"{document_path.stem}{METADATA_SUFFIX}")

    def _read_metadata(self, document_path: Path) -> dict[str, str]:
        """读取来源元数据；缺失或损坏时返回空字典以兼容旧文件。"""
        metadata_path = self._metadata_path(document_path)
        if not metadata_path.exists():
            return {}
        try:
            payload = json.loads(metadata_path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        return {key: str(value) for key, value in payload.items() if value is not None}

    def _write_metadata(self, document_path: Path, metadata: dict[str, str]) -> None:
        """以 UTF-8 JSON 保存来源文件名、格式和解析器。"""
        self._metadata_path(document_path).write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
