from enum import Enum


class WorkspaceType(str, Enum):

    AVIATION = "AVIATION"
    LEGAL = "LEGAL"
    TECHNICAL = "TECHNICAL"
    CUSTOM = "CUSTOM"