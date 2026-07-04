"""
Document types.

Содержит перечень поддерживаемых типов документов.
Используется для классификации документов в системе.
"""

from enum import Enum


class DocumentType(str, Enum):

    FCOM = "FCOM"
    FCTM = "FCTM"
    QRH = "QRH"

    OM = "OM"

    MEL = "MEL"
    NEF = "NEF"

    CDL = "CDL"

    REGULATION = "REGULATION"

    TECHNICAL = "TECHNICAL"

    CUSTOM = "CUSTOM"