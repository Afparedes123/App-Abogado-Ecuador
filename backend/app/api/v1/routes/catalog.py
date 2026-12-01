from typing import List
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.domain.legal_catalog import LEGAL_MATTERS, MATTERS_BY_ID

router = APIRouter(prefix="/api/v1/materias", tags=["Catálogo Jurídico"])


class LegalMatterOut(BaseModel):
    id: str
    nombre: str
    descripcion: str
    normativa_principal: List[str]
    normativa_supletoria: List[str]
    vias_procedimentales: List[str]
    organos_competentes: List[str]


@router.get("", response_model=List[LegalMatterOut])
def list_materias() -> List[LegalMatterOut]:
    return [
        LegalMatterOut(
            id=m.id,
            nombre=m.nombre,
            descripcion=m.descripcion,
            normativa_principal=list(m.normativa_principal),
            normativa_supletoria=list(m.normativa_supletoria),
            vias_procedimentales=list(m.vias_procedimentales),
            organos_competentes=list(m.organos_competentes),
        )
        for m in LEGAL_MATTERS
    ]


@router.get("/{materia_id}", response_model=LegalMatterOut)
def get_materia(materia_id: str) -> LegalMatterOut:
    m = MATTERS_BY_ID.get(materia_id)
    if not m:
        raise HTTPException(status_code=404, detail=f"Materia '{materia_id}' no encontrada.")
    return LegalMatterOut(
        id=m.id,
        nombre=m.nombre,
        descripcion=m.descripcion,
        normativa_principal=list(m.normativa_principal),
        normativa_supletoria=list(m.normativa_supletoria),
        vias_procedimentales=list(m.vias_procedimentales),
        organos_competentes=list(m.organos_competentes),
    )
