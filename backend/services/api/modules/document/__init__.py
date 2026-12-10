"""document module (schema `document`): A2 group Tài liệu."""

from services.api.modules.document.ports import vector_search
from services.api.modules.document.routes import router, search_passages
from services.api.modules.document.schemas import SearchRequest

__all__ = ["SearchRequest", "router", "search_passages", "vector_search"]
