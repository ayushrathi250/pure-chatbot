"""Local, free LangChain Embeddings wrapper powered by FastEmbed (ONNX, zero API key needed)."""

from __future__ import annotations

from typing import List

from langchain_core.embeddings import Embeddings

DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"


class LocalFastEmbedEmbeddings(Embeddings):
    """Lightweight CPU ONNX embedding model compatible with LangChain FAISS."""

    def __init__(self, model_name: str = DEFAULT_MODEL) -> None:
        from fastembed import TextEmbedding

        self.model_name = model_name
        self._model = TextEmbedding(model_name=model_name)

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return [vec.tolist() for vec in self._model.embed(texts)]

    def embed_query(self, text: str) -> List[float]:
        # FastEmbed returns a generator of 1D numpy arrays
        return next(iter(self._model.embed([text]))).tolist()
