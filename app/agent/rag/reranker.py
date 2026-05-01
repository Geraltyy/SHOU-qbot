import requests
from typing import List
from langchain_core.documents import Document
from app.config import config

class DocumentReranker:
    def __init__(self):
        self.base_url = config.SILICONFLOW_BASE_URL.rstrip("/")
        self.api_key = config.SILICONFLOW_API_KEY_EMBEDDING # usually same key
        self.model = config.RERANKING_MODEL

    def rerank(self, query: str, documents: List[Document], top_k: int = 3) -> List[Document]:
        if not documents:
            return []
            
        texts = [doc.page_content for doc in documents]
        
        response = requests.post(
            f"{self.base_url}/rerank",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "query": query,
                "documents": texts,
                "top_n": top_k,
                "return_documents": False
            },
            timeout=60,
        )
        response.raise_for_status()
        payload = response.json()
        
        results = payload.get("results", [])
        # results are usually sorted by relevance score
        
        reranked_docs = []
        for res in results[:top_k]:
            idx = res.get("index")
            if idx is not None and idx < len(documents):
                doc = documents[idx]
                # Optionally add score to metadata
                doc.metadata["rerank_score"] = res.get("relevance_score")
                reranked_docs.append(doc)
                
        return reranked_docs
