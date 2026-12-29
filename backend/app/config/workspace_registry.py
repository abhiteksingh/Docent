from pydantic import BaseModel
from typing import Optional, Dict, Union
from backend.app.workspaces.types import WorkspaceType

class IngestionConfig(BaseModel):
    parent_chunk_size: int
    parent_chunk_overlap: int
    child_chunk_size: int
    child_chunk_overlap: int

class RetrievalConfig(BaseModel):
    top_k: int
    retrieval_granularity: str
    rrf_k: int = 60
    similarity_threshold: float = 0.45
    enable_overview_fallback: bool = False
    weight_override: Optional[float] = None

class WorkspaceConfig(BaseModel):
    ingestion: IngestionConfig
    retrieval: RetrievalConfig

WORKSPACE_CONFIGS: Dict[str, WorkspaceConfig] = {
    WorkspaceType.GENERAL_WORKSPACE.value: WorkspaceConfig(
        ingestion=IngestionConfig(
            parent_chunk_size=1200,
            parent_chunk_overlap=200,
            child_chunk_size=300,
            child_chunk_overlap=50
        ),
        retrieval=RetrievalConfig(
            top_k=3,
            retrieval_granularity="PARENT",
            rrf_k=60,
            similarity_threshold=0.35,
            enable_overview_fallback=True
        )
    ),
    WorkspaceType.CONTRACT_AUDITOR.value: WorkspaceConfig(
        ingestion=IngestionConfig(
            parent_chunk_size=1000,
            parent_chunk_overlap=150,
            child_chunk_size=200,
            child_chunk_overlap=30
        ),
        retrieval=RetrievalConfig(
            top_k=20,
            retrieval_granularity="PARENT",
            rrf_k=60,
            weight_override=0.20
        )
    ),
    WorkspaceType.SPACED_LEARNING.value: WorkspaceConfig(
        ingestion=IngestionConfig(
            parent_chunk_size=1500,
            parent_chunk_overlap=250,
            child_chunk_size=500,
            child_chunk_overlap=100
        ),
        retrieval=RetrievalConfig(
            top_k=20,
            retrieval_granularity="PARENT",
            rrf_k=60
        )
    ),
    WorkspaceType.INTERVIEW_SIMULATOR.value: WorkspaceConfig(
        ingestion=IngestionConfig(
            parent_chunk_size=3000,
            parent_chunk_overlap=500,
            child_chunk_size=3000,
            child_chunk_overlap=500
        ),
        retrieval=RetrievalConfig(
            top_k=1,
            retrieval_granularity="DOCUMENT",
            rrf_k=60
        )
    ),
    WorkspaceType.SPREADSHEET_ANALYTICS.value: WorkspaceConfig(
        ingestion=IngestionConfig(
            parent_chunk_size=1000,
            parent_chunk_overlap=150,
            child_chunk_size=300,
            child_chunk_overlap=50
        ),
        retrieval=RetrievalConfig(
            top_k=4,
            retrieval_granularity="PARENT",
            rrf_k=60,
            weight_override=0.30
        )
    )
}


def get_workspace_config(workspace_type: Optional[Union[str, WorkspaceType]]) -> WorkspaceConfig:
    if isinstance(workspace_type, WorkspaceType):
        wt = workspace_type
    else:
        wt = WorkspaceType.from_str(workspace_type)
    return WORKSPACE_CONFIGS[wt.value]
