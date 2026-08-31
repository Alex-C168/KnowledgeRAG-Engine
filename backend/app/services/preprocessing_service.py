"""把文本、PDF、Office、网页和图片等上传内容统一转换为可索引 Markdown。"""

import re
from dataclasses import dataclass
from pathlib import Path


SUPPORTED_EXTENSIONS = {
    ".md",
    ".txt",
    ".pdf",
    ".docx",
    ".pptx",
    ".html",
    ".htm",
    ".csv",
    ".json",
    ".png",
    ".jpg",
    ".jpeg",
    ".tif",
    ".tiff",
    ".bmp",
}


@dataclass(frozen=True)
class ProcessedDocument:
    """预处理后的 Markdown 文本及实际使用的解析器名称。"""
    text: str
    parser: str


class DocumentPreprocessor:
    """按文件类型选择内置读取、Unstructured 或 PDF 兜底解析。"""

    def preprocess(self, path: Path, source_name: str) -> ProcessedDocument:
        """执行解析主流程，无法可靠提取文本时返回中文错误。"""
        suffix = path.suffix.lower()
        if suffix in {".md", ".txt", ".csv", ".json"}:
            text = path.read_text(encoding="utf-8", errors="replace")
            return ProcessedDocument(self._to_markdown(path.stem, text), "builtin-text")

        unstructured_text = self._extract_with_unstructured(path)
        if unstructured_text:
            return ProcessedDocument(self._to_markdown(path.stem, unstructured_text), "unstructured")

        if suffix == ".pdf":
            fallback_text = self._extract_pdf_fallback(path)
            return ProcessedDocument(self._to_markdown(path.stem, fallback_text), "pdfplumber-fallback")

        raise ValueError(
            f"{source_name} 需要安装 Unstructured 才能解析。请执行：pip install -r requirements.txt"
        )

    def _extract_with_unstructured(self, path: Path) -> str | None:
        """尝试使用 Unstructured 自动分区；未安装时让调用方选择兜底方案。"""
        try:
            from unstructured.partition.auto import partition
        except Exception:
            return None

        elements = partition(filename=str(path))
        return "\n\n".join(str(element).strip() for element in elements if str(element).strip())

    def _extract_pdf_fallback(self, path: Path) -> str:
        """使用 pdfplumber 提取文本型 PDF，并保留页码标题。"""
        try:
            import pdfplumber
        except Exception as exc:
            raise ValueError(
                "PDF 解析需要 Unstructured。当前环境也没有可用的 PDF 兜底解析库。"
            ) from exc

        pages: list[str] = []
        with pdfplumber.open(path) as pdf:
            for index, page in enumerate(pdf.pages, start=1):
                text = (page.extract_text() or "").strip()
                if text:
                    pages.append(f"## Page {index}\n\n{text}")

        if not pages:
            raise ValueError("PDF 未提取到可索引文本，可能是扫描版图片 PDF。")
        return "\n\n".join(pages)

    def _to_markdown(self, title: str, text: str) -> str:
        """清洗、去重文本并保证文档具有一级标题。"""
        normalized = self._dedupe_blocks(self._clean_text(text))
        if normalized.startswith("# "):
            return normalized.rstrip() + "\n"
        return f"# {title}\n\n{normalized.rstrip()}\n"

    def _clean_text(self, text: str) -> str:
        """移除不可见字符并规范空格和连续空行。"""
        text = text.replace("\x00", "")
        text = re.sub(r"[\u200b-\u200f\ufeff]", "", text)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    def _dedupe_blocks(self, text: str) -> str:
        """按段落去重，减少页眉页脚重复造成的索引噪声。"""
        seen: set[str] = set()
        blocks: list[str] = []
        for block in re.split(r"\n\s*\n", text):
            normalized = " ".join(block.split())
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            blocks.append(block.strip())
        return "\n\n".join(blocks)
