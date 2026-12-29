from typing import Optional, Union, Dict
from backend.app.workspaces.types import WorkspaceType
from backend.app.workspaces.base import BaseWorkspace
from backend.app.workspaces.general_chat import GeneralChatWorkspace
from backend.app.workspaces.spaced_learning import SpacedLearningWorkspace
from backend.app.workspaces.contract_auditor import ContractAuditorWorkspace
from backend.app.workspaces.interview_simulator import InterviewSimulatorWorkspace
from backend.app.workspaces.spreadsheet_analytics import SpreadsheetAnalyticsWorkspace

_WORKSPACE_REGISTRY: Dict[WorkspaceType, BaseWorkspace] = {
    WorkspaceType.GENERAL_WORKSPACE: GeneralChatWorkspace(),
    WorkspaceType.CONTRACT_AUDITOR: ContractAuditorWorkspace(),
    WorkspaceType.SPACED_LEARNING: SpacedLearningWorkspace(),
    WorkspaceType.SPREADSHEET_ANALYTICS: SpreadsheetAnalyticsWorkspace(),
    WorkspaceType.INTERVIEW_SIMULATOR: InterviewSimulatorWorkspace(),
}

def get_workspace(workspace_type: Optional[Union[str, WorkspaceType]]) -> Optional[BaseWorkspace]:
    if isinstance(workspace_type, WorkspaceType):
        resolved_type = workspace_type
    else:
        resolved_type = WorkspaceType.from_str(workspace_type)

    return _WORKSPACE_REGISTRY.get(resolved_type)
