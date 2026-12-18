import json
import re
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.domain.legal_catalog import get_matter_or_default
from app.schemas.dossier import (
    AnalisisTecnicoDocumental,
    ConsolidatedDossierData,
    DatosProcesoDossier,
    EventoLineaTiempo,
    ParteAccionadaData,
    ParteProcesalData,
    PruebaCatalogoItem,
)
from app.services.document_processor import (
    HEAVY_DOC_CHUNK_THRESHOLD,
    build_preservative_legal_digest,
)
from app.services.gemini_client import generate_structured_with_gemini


def _parse_date_sort_key(date_str: str) -> Tuple[int, int, int]:
    """Convierte DD/MM/YYYY o YYYY-MM-DD en tupla ordenable."""
    if not date_str:
        return (9999, 12, 31)
    m_iso = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", date_str)
    if m_iso:
        return (int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
    m_dmy = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})", date_str)
    if m_dmy:
        y = int(m_dmy.group(3))
        if y < 100:
            y += 2000
        return (y, int(m_dmy.group(2)), int(m_dmy.group(1)))
    months = {
        "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
        "julio": 7, "agosto": 8, "septiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
    }
    m_es = re.search(
        r"(\d{1,2})\s+de\s+(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)\s+de\s+(\d{4})",
        date_str,
        re.IGNORECASE,
    )
    if m_es:
        return (int(m_es.group(3)), months.get(m_es.group(2).lower(), 1), int(m_es.group(1)))
    return (9999, 12, 31)


def _admissibility_basis(regimen_procesal: str, categoria: str) -> str:
    if regimen_procesal == "COIP":
        return (
            "Arts. 453, 454, 455, 456, 457 y 499-502 del COIP (pertinencia, autenticidad, cadena de custodia e incorporación en audiencia)."
        )
    if regimen_procesal == "LOGJCC_CRE":
        return "Art. 16 de la LOGJCC y Art. 76.7.h de la Constitución (prueba pertinente en garantías jurisdiccionales)."
    if regimen_procesal == "COA":
        return "Arts. 195, 196, 198 y 200 del COA (prueba en sede administrativa)."
    if categoria in ("CONTRATO_O_ESCRITURA", "ACTO_ADMINISTRATIVO"):
        return "Arts. 160, 193, 194, 195, 196 y 205-207 del COGEP (documento público/privado útil, pertinente y conducente)."
    return "Arts. 160, 193, 194, 196 y 202 del COGEP (prueba documental debidamente producida)."


def _first_match(patterns: List[str], text: str) -> Optional[str]:
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE | re.MULTILINE)
        if m:
            val = m.group(1).strip(" .,:;\t\r\n")
            if val:
                return val
    return None


class DossierConsolidator:
    """Capa 11: Ficha Consolidada Auto-Llenada del Expediente y Análisis Técnico-Forense."""

    @property
    def settings(self):
        return get_settings()

    async def consolidate(
        self,
        *,
        materia_id: str,
        canton: str,
        postura: str,
        relato_usuario: str,
        fechas_clave: str,
        docs_data: List[Dict[str, Any]],
        cruce_expediente: Optional[Dict[str, Any]],
        telemetry: CaseTelemetry,
    ) -> ConsolidatedDossierData:
        if not docs_data:
            return ConsolidatedDossierData(
                datos_proceso=DatosProcesoDossier(canton=canton or None),
                model_used="sin_documentos",
            )

        matter = get_matter_or_default(materia_id)
        det = self._deterministic_consolidate(
            materia_id=matter.id,
            regimen_procesal=matter.regimen_procesal,
            canton=canton,
            postura=postura or "ACCIONADO",
            relato_usuario=relato_usuario,
            fechas_clave=fechas_clave,
            docs_data=docs_data,
            cruce_expediente=cruce_expediente,
        )

        if self.settings.use_live_llm:
            llm_data, model_used = await self._gemini_consolidate(
                matter_nombre=matter.nombre,
                regimen_procesal=matter.regimen_procesal,
                canton=canton,
                postura=postura or "ACCIONADO",
                relato_usuario=relato_usuario,
                fechas_clave=fechas_clave,
                docs_data=docs_data,
                cruce_expediente=cruce_expediente,
                telemetry=telemetry,
            )
            merged = self._merge_consolidated(llm_data, det, model_used=model_used)
            return merged

        return det

    async def _gemini_consolidate(
        self,
        *,
        matter_nombre: str,
        regimen_procesal: str,
        canton: str,
        postura: str,
        relato_usuario: str,
        fechas_clave: str,
        docs_data: List[Dict[str, Any]],
        cruce_expediente: Optional[Dict[str, Any]],
        telemetry: CaseTelemetry,
    ) -> Tuple[ConsolidatedDossierData, str]:
        system_instruction = (
            "Eres un Arquitecto LegalTech Senior y Abogado Litigante experto en derecho procesal ecuatoriano. "
            "Consolida EXCLUSIVAMENTE los datos fácticos y procesales reales presentes en los documentos adjuntos y el relato. "
            "REGLA DE PRECISIÓN: Si un dato existe en CUALQUIERA de los documentos (cédula/NUI con o sin guión, RUC, estado civil, edad, profesión, "
            "dirección completa con parroquia/barrio/calles, lugar de citación, correo electrónico, teléfono celular o convencional, "
            "número de proceso SATJE/NDD/boleta, placa vehicular, cuantía, autoridad/juez, fecha, hora), DEBES extraerlo literalmente "
            "y citar el archivo exacto en `fuente_documento`. "
            "IDENTIFICACIÓN CORRECTA DE ROLES: En `datos_accionante_o_actor` coloca al Actor/Demandante/Denunciante; en `datos_accionado_o_demandado` "
            "coloca al Demandado/Accionado/Denunciado/Procesado (aunque los documentos propios como su cédula o IESS hayan sido subidos con origen PROPIO). "
            "Si un dato NO consta en ningún documento ni relato, déjalo en null (JAMÁS inventes datos ni uses placeholders)."
        )

        # Escalabilidad: presupuesto adaptativo por documento preservando fechas, cédulas, montos, pretensiones y parte resolutiva
        per_doc_budget = max(2800, min(8000, 48000 // max(1, len(docs_data))))
        docs_summary = []
        for idx, d in enumerate(docs_data, start=1):
            raw_txt = d.get("texto_extraido") or ""
            digest_txt = build_preservative_legal_digest(
                raw_txt,
                threshold=min(HEAVY_DOC_CHUNK_THRESHOLD, per_doc_budget),
                budget=per_doc_budget,
            )
            docs_summary.append(
                f"=== ANEXO {idx}: {d['nombre_archivo']} | Origen: {d['origen']} | Categoría: {d['categoria_documental']} ===\n"
                f"Nota abogado: {d.get('nota_abogado') or 'Ninguna'}\n"
                f"Resumen probatorio: {d.get('resumen_probatorio') or ''}\n"
                f"Entidades previas: {json.dumps(d.get('entidades_extraidas') or {}, ensure_ascii=False)}\n"
                f"Auditoría adversaria: {json.dumps(d.get('auditoria_adversaria') or {}, ensure_ascii=False)}\n"
                f"Contenido clave extraído ({len(raw_txt)} chars originales):\n{digest_txt}"
            )

        prompt = f"""
Consolida la Ficha Técnica del Expediente (Capa 11) para la materia: {matter_nombre} (Régimen: {regimen_procesal}).
Cantón base: {canton} | Postura del cliente: {postura} | Fechas clave: {fechas_clave or "No especificadas"}
Relato del cliente: {relato_usuario}

MATRIZ CONTRADICTORIA PREVIA (Capa 8):
{json.dumps(cruce_expediente or {}, ensure_ascii=False)[:3000]}

DOCUMENTOS ADJUNTOS AL EXPEDIENTE:
{chr(10).join(docs_summary)}

INSTRUCCIONES:
1. Llena `datos_accionante_o_actor`, `datos_accionado_o_demandado` y `datos_proceso` con todos los datos reales extraídos de TODOS los documentos (incluyendo cédula/NUI normalizada a 10 dígitos, barrio/parroquia/calles, correo electrónico, teléfono, número SATJE, juez, cuantía y fechas), indicando `fuente_documento`.
2. Construye `linea_tiempo_eventos` en estricto orden cronológico.
3. En `catalogo_pruebas_y_anexos` lista del Anexo 1 al {len(docs_data)} detallando `que_prueba_especificamente` y el `fundamento_admisibilidad` exacto bajo el régimen {regimen_procesal}.
4. En `analisis_tecnico_documental` redacta análisis técnico-litigante orientado a la postura {postura}:
   - `fortalezas_probatorias`
   - `debilidades_y_riesgos_detectados` (vacíos en nuestros documentos propios y cómo subsanarlos)
   - `vicios_y_contradicciones_contraparte` (defectos formales, caducidad, falta de motivación, prueba ilícita y discrepancias de fechas/montos sin ocultar ninguno de los valores)
   - `hoja_de_ataque_o_defensa_documental` (instrucciones prácticas de uso en escrito y audiencia).
"""
        return await generate_structured_with_gemini(
            stage="capa_11_dossier_consolidado",
            system_instruction=system_instruction,
            prompt=prompt,
            schema_cls=ConsolidatedDossierData,
            preferred_model=getattr(self.settings, "GEMINI_EXTRACTION_MODEL", None) or self.settings.GEMINI_MODEL_FAST,
            telemetry=telemetry,
            temperature=0.05,
        )

    def _merge_consolidated(
        self,
        llm_data: ConsolidatedDossierData,
        det: ConsolidatedDossierData,
        *,
        model_used: str,
    ) -> ConsolidatedDossierData:
        def _merge_model(primary, fallback):
            merged = {}
            for field in primary.__class__.model_fields:
                v_p = getattr(primary, field)
                v_f = getattr(fallback, field)
                merged[field] = v_p if (v_p is not None and str(v_p).strip() != "") else v_f
            return primary.__class__(**merged)

        actor = _merge_model(llm_data.datos_accionante_o_actor, det.datos_accionante_o_actor)
        demandado = _merge_model(llm_data.datos_accionado_o_demandado, det.datos_accionado_o_demandado)
        proceso = _merge_model(llm_data.datos_proceso, det.datos_proceso)

        linea = llm_data.linea_tiempo_eventos or det.linea_tiempo_eventos
        linea = sorted(linea, key=lambda ev: _parse_date_sort_key(ev.fecha_exacta))

        catalogo = llm_data.catalogo_pruebas_y_anexos
        if len(catalogo) < len(det.catalogo_pruebas_y_anexos):
            catalogo = det.catalogo_pruebas_y_anexos

        def _merge_lists(a: List[str], b: List[str]) -> List[str]:
            seen = set()
            out: List[str] = []
            for item in a + b:
                key = item.strip().lower()
                if key and key not in seen:
                    seen.add(key)
                    out.append(item.strip())
            return out

        analisis = AnalisisTecnicoDocumental(
            fortalezas_probatorias=_merge_lists(
                llm_data.analisis_tecnico_documental.fortalezas_probatorias,
                det.analisis_tecnico_documental.fortalezas_probatorias,
            ),
            debilidades_y_riesgos_detectados=_merge_lists(
                llm_data.analisis_tecnico_documental.debilidades_y_riesgos_detectados,
                det.analisis_tecnico_documental.debilidades_y_riesgos_detectados,
            ),
            vicios_y_contradicciones_contraparte=_merge_lists(
                llm_data.analisis_tecnico_documental.vicios_y_contradicciones_contraparte,
                det.analisis_tecnico_documental.vicios_y_contradicciones_contraparte,
            ),
            hoja_de_ataque_o_defensa_documental=_merge_lists(
                llm_data.analisis_tecnico_documental.hoja_de_ataque_o_defensa_documental,
                det.analisis_tecnico_documental.hoja_de_ataque_o_defensa_documental,
            ),
        )

        return ConsolidatedDossierData(
            datos_accionante_o_actor=actor,
            datos_accionado_o_demandado=demandado,
            datos_proceso=proceso,
            linea_tiempo_eventos=linea,
            catalogo_pruebas_y_anexos=catalogo,
            analisis_tecnico_documental=analisis,
            model_used=model_used,
        )

    def _deterministic_consolidate(
        self,
        *,
        materia_id: str,
        regimen_procesal: str,
        canton: str,
        postura: str,
        relato_usuario: str,
        fechas_clave: str,
        docs_data: List[Dict[str, Any]],
        cruce_expediente: Optional[Dict[str, Any]],
    ) -> ConsolidatedDossierData:
        actor = ParteProcesalData()
        demandado = ParteAccionadaData()
        proceso = DatosProcesoDossier(canton=canton or None)

        eventos: List[EventoLineaTiempo] = []
        catalogo: List[PruebaCatalogoItem] = []

        fortalezas: List[str] = []
        debilidades: List[str] = []
        vicios_contraparte: List[str] = []
        hoja_uso: List[str] = []

        propios = [d for d in docs_data if d.get("origen") == "PROPIO"]
        contrapartes = [d for d in docs_data if d.get("origen") == "CONTRAPARTE"]

        for idx, d in enumerate(docs_data, start=1):
            fname = d["nombre_archivo"]
            origen = d.get("origen", "PROPIO")
            categoria = d.get("categoria_documental", "OTRO")
            text = d.get("texto_extraido", "") or ""
            ent = d.get("entidades_extraidas") or {}
            resumen = (d.get("resumen_probatorio") or "").strip()

            # Extraer datos explícitamente etiquetados de actor / compareciente vs demandado / contraparte
            actor_name = _first_match(
                [
                    r"(?:Actor|Actora|Compareciente|Solicitante|Accionante|Denunciante|Impugnante|Trabajador|Empleado|Conductor|Cliente|Arrendador|Suscriptor)\s*:\s*([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ]+(?:[ \t]+[A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ]+){1,4})",
                ],
                text,
            )
            demandado_name = _first_match(
                [
                    r"(?:Demandado|Demandada|Accionado|Accionada|Contraparte|Denunciado|Empleador|Arrendatario|Entidad(?:\s+Accionada)?|Emitido\s+por)\s*:\s*([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ.,]+(?:[ \t]+[A-ZÁÉÍÓÚÑ0-9][A-Za-zÁÉÍÓÚÑáéíóúñ.,]+){1,5})",
                ],
                text,
            )

            # Segmentar por bloque si el documento separa actor y demandado (incluyendo cédulas con guión ej. 171197546-4)
            hyphen_cc = [f"{a}{b}" for a, b in re.findall(r"\b(\d{9})-(\d)\b", text)]
            plain_cc = re.findall(r"\b\d{10}(?:001)?\b", text)
            cedulas_all = list(dict.fromkeys([*(ent.get("cedulas_ruc") or []), *hyphen_cc, *plain_cc]))
            ced_actor_lbl = _first_match(
                [
                    r"(?:C[eé]dula(?:\s+de\s+ciudadan[ií]a)?|C\.C\.|NUI|RUC)\s*(?:del\s+(?:actor|compareciente|solicitante|conductor))?\s*(?:N[°ºo.]*|#|:)?\s*(\d{9}-?\d(?:001)?)",
                ],
                text,
            )
            if ced_actor_lbl:
                ced_actor_lbl = ced_actor_lbl.replace("-", "")
            ced_dem_lbl = _first_match(
                [
                    r"(?:Demandado|Accionado|Contraparte|Denunciado)[^\n]{0,100}?(?:C[eé]dula|C\.C\.|NUI|RUC)\s*(?:N[°ºo.]*|#|:)?\s*(\d{9}-?\d(?:001)?)",
                ],
                text,
            )
            if ced_dem_lbl:
                ced_dem_lbl = ced_dem_lbl.replace("-", "")

            estado_civil = _first_match([r"Estado\s+civil\s*:?\s*([A-Za-zÁÉÍÓÚÑáéíóúñ/()]+)"], text)
            edad_nac = _first_match(
                [
                    r"(?:Edad|Fecha\s+de\s+nacimiento)\s*:?\s*([^\n,;]{2,40})",
                ],
                text,
            )
            profesion = _first_match(
                [r"(?:Profesi[oó]n|Ocupaci[oó]n|Actividad)\s*:?\s*([^\n,;]{3,60})"],
                text,
            )
            direccion = _first_match(
                [
                    r"(?:Direcci[oó]n(?:\s+domiciliaria)?|Domicilio)\s*:\s*([^\n;]{5,150})",
                    r"domiciliad[oa]\s+en\s+([^\n.;]{8,150})",
                ],
                text,
            )
            citacion = _first_match(
                [r"(?:Lugar\s+de\s+citaci[oó]n|Direcci[oó]n\s+de\s+citaci[oó]n|Citar(?:se)?\s+en|Notificar(?:se)?\s+en)\s*:?\s*([^\n;]{5,150})"],
                text,
            )
            repre = _first_match(
                [r"(?:Representante\s+[Ll]egal|Gerente\s+General)\s*:?\s*([A-ZÁÉÍÓÚÑ][^\n,;]{4,80})"],
                text,
            )
            correo_match = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
            correo = correo_match.group(0) if correo_match else None
            tel_match = re.search(
                r"(?:Tel[eé]fono|Celular|Telf\.?|M[oó]vil)\s*:?\s*((?:\+?593|09|02|04|07)[\d\s-]{6,14})",
                text,
                re.IGNORECASE,
            ) or re.search(r"\b((?:\+593[-\s]?9\d{8}|09\d{2}[-\s]?\d{3}[-\s]?\d{3}|09\d{8}))\b", text)
            telefono = tel_match.group(1).strip() if tel_match else None

            if origen == "PROPIO":
                if not actor.nombres_completos:
                    actor.nombres_completos = actor_name or (ent.get("personas") or [None])[0]
                if not actor.cedula_o_ruc:
                    actor.cedula_o_ruc = ced_actor_lbl or (cedulas_all[0] if cedulas_all else None)
                if not actor.estado_civil and estado_civil:
                    actor.estado_civil = estado_civil
                if not actor.edad_o_fecha_nacimiento and edad_nac:
                    actor.edad_o_fecha_nacimiento = edad_nac
                if not actor.profesion_ocupacion and profesion:
                    actor.profesion_ocupacion = profesion
                if not actor.direccion_domicilio and direccion:
                    actor.direccion_domicilio = direccion
                if not actor.correo_electronico and correo:
                    actor.correo_electronico = correo
                if not actor.telefono and telefono:
                    actor.telefono = telefono
                if not actor.calidad_comparecencia:
                    actor.calidad_comparecencia = (
                        "Por sus propios derechos"
                        if postura == "ACCIONANTE"
                        else "Compareciente / Legitimado pasivo"
                    )
                if not actor.fuente_documento and (actor.nombres_completos or actor.cedula_o_ruc):
                    actor.fuente_documento = fname

                if demandado_name and not demandado.nombres_completos:
                    demandado.nombres_completos = demandado_name
                    demandado.fuente_documento = fname
                if ced_dem_lbl and not demandado.cedula_o_ruc:
                    demandado.cedula_o_ruc = ced_dem_lbl
                if citacion and not demandado.lugar_citacion_o_notificacion:
                    demandado.lugar_citacion_o_notificacion = citacion
                if repre and not demandado.representante_legal:
                    demandado.representante_legal = repre
            else:
                if not demandado.nombres_completos:
                    demandado.nombres_completos = demandado_name or actor_name or (ent.get("personas") or [None])[0]
                if not demandado.cedula_o_ruc:
                    demandado.cedula_o_ruc = ced_dem_lbl or (cedulas_all[0] if cedulas_all else None)
                if not demandado.estado_civil and estado_civil:
                    demandado.estado_civil = estado_civil
                if not demandado.edad_o_fecha_nacimiento and edad_nac:
                    demandado.edad_o_fecha_nacimiento = edad_nac
                if not demandado.profesion_ocupacion and profesion:
                    demandado.profesion_ocupacion = profesion
                if citacion and not demandado.lugar_citacion_o_notificacion:
                    demandado.lugar_citacion_o_notificacion = citacion
                if direccion and not demandado.direccion_domicilio:
                    demandado.direccion_domicilio = direccion
                if correo and not demandado.correo_electronico:
                    demandado.correo_electronico = correo
                if telefono and not demandado.telefono:
                    demandado.telefono = telefono
                if repre and not demandado.representante_legal:
                    demandado.representante_legal = repre
                if not demandado.fuente_documento and (demandado.nombres_completos or demandado.cedula_o_ruc):
                    demandado.fuente_documento = fname

                if actor_name and not actor.nombres_completos:
                    actor.nombres_completos = actor_name
                    actor.fuente_documento = fname
                if ced_actor_lbl and not actor.cedula_o_ruc:
                    actor.cedula_o_ruc = ced_actor_lbl

            # Datos del proceso
            satje = (ent.get("numeros_juicio_satje") or [None])[0] or _first_match(
                [r"(?:Juicio|Proceso|Causa)\s*(?:SATJE|Nro\.?|N[°ºo.]*)?\s*:?\s*(\d{5}-\d{4}-\d{4,6})"], text
            )
            ndd = (ent.get("noticias_del_delito") or [None])[0] or _first_match(
                [r"(?:NDD|Noticia\s+del\s+Delito)\s*(?:N[°ºo.]*)?\s*:?\s*(\d{10,16})"], text
            )
            boleta = (ent.get("numeros_boleta") or [None])[0] or _first_match(
                [r"(?:Boleta|Citaci[oó]n|Resoluci[oó]n|Acta)\s*(?:N[°ºo.]*|#)\s*([A-Z0-9-]{4,24})"], text
            )
            unidad = _first_match(
                [r"(Unidad\s+Judicial[^\n;.-]{6,180}|Fiscal[ií]a[^\n;.-]{6,180}|Tribunal\s+Distrital[^\n;.-]{6,180}|Juzgado[^\n;.-]{6,180})"],
                text,
            )
            juez = _first_match(
                [
                    r"(?:Juez(?:/a)?(?:\s+Ponente)?|Fiscal|Atn\.?)\s*:?\s*((?:Dr\.|Dra\.|Abg\.|Mgs\.)?\s*[A-ZÁÉÍÓÚÑ][^\n;)]{4,70})",
                ],
                text,
            )
            cuantia = _first_match(
                [r"(?:Cuant[ií]a|Monto\s+total|Pensi[oó]n(?:\s+mensual)?|Total)\s*:?\s*((?:USD|\$)\s*\$?\s*\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)"], text
            ) or ((ent.get("montos") or [None])[0])
            prov = _first_match([r"Provincia\s*(?:de)?\s*:?\s*([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ\s]{2,30})"], text)
            cant_doc = _first_match([r"Cant[oó]n\s*:?\s*([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ\s]{2,30})"], text)

            if satje and not proceso.numero_proceso_satje:
                proceso.numero_proceso_satje = satje
                proceso.fuente_documento = proceso.fuente_documento or fname
            if ndd and not proceso.numero_ndd_fiscalia:
                proceso.numero_ndd_fiscalia = ndd
                proceso.fuente_documento = proceso.fuente_documento or fname
            if boleta and not proceso.numero_boleta_o_acto:
                proceso.numero_boleta_o_acto = boleta
                proceso.fuente_documento = proceso.fuente_documento or fname
            if unidad and not proceso.unidad_judicial_o_fiscalia:
                proceso.unidad_judicial_o_fiscalia = unidad
                proceso.fuente_documento = proceso.fuente_documento or fname
            if juez and not proceso.juez_o_fiscal:
                proceso.juez_o_fiscal = juez
            if cuantia and not proceso.cuantia_estimada:
                proceso.cuantia_estimada = cuantia
                proceso.fuente_documento = proceso.fuente_documento or fname
            if prov and not proceso.provincia:
                proceso.provincia = prov
            if cant_doc and not proceso.canton:
                proceso.canton = cant_doc

            # Línea de tiempo por documento
            doc_fechas = ent.get("fechas_exactas") or re.findall(
                r"\b(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})\b",
                text,
            )
            hora_match = re.search(r"\b(\d{1,2}:\d{2}(?:\s*(?:AM|PM|am|pm|h))?)\b", text)
            fecha_doc = doc_fechas[0] if doc_fechas else (fechas_clave or "Fecha por precisar")
            participantes_doc = [p for p in (ent.get("personas") or [])[:4] if p]
            eventos.append(
                EventoLineaTiempo(
                    fecha_exacta=fecha_doc,
                    hora=hora_match.group(1) if hora_match else None,
                    hecho_verificado=resumen or f"Incorporación de {fname} ({categoria}).",
                    participantes=participantes_doc,
                    documento_respaldo=fname,
                    relevancia_juridica=(
                        "Sustento probatorio directo de nuestra parte."
                        if origen == "PROPIO"
                        else "Actuación o pieza de la contraparte sujeta a contradicción y control de legalidad."
                    ),
                )
            )

            # Catálogo de pruebas y anexos
            que_prueba = resumen or (
                f"Acredita los hechos documentados en {fname}"
                + (f" (fecha: {fecha_doc})" if fecha_doc != "Fecha por precisar" else "")
                + (f", cuantía/valor {cuantia}" if cuantia else "")
                + "."
            )
            catalogo.append(
                PruebaCatalogoItem(
                    numero_anexo=idx,
                    nombre_archivo=fname,
                    origen=origen,
                    tipo_prueba=categoria,
                    fecha_documento=doc_fechas[0] if doc_fechas else None,
                    que_prueba_especificamente=que_prueba,
                    fundamento_admisibilidad=_admissibility_basis(regimen_procesal, categoria),
                )
            )

            # Análisis técnico-forense por documento
            if origen == "PROPIO":
                fortalezas.append(
                    f"[Anexo {idx} — {fname}]: {que_prueba} Sustenta directamente la postura {postura}."
                )
                hoja_uso.append(
                    f"Incorporar y reproducir en audiencia el Anexo {idx} ({fname}) citando {_admissibility_basis(regimen_procesal, categoria)}"
                )
            else:
                aud = d.get("auditoria_adversaria") or {}
                for v in (
                    (aud.get("vicios_forma_o_motivacion") or [])
                    + (aud.get("afirmaciones_sin_respaldo") or [])
                    + (aud.get("plazos_vencidos_o_caducidad") or [])
                    + (aud.get("contradicciones_internas") or [])
                ):
                    vicios_contraparte.append(f"[{fname}]: {v}")
                if aud.get("observaciones_clave"):
                    vicios_contraparte.append(f"[{fname}]: {aud['observaciones_clave']}")
                hoja_uso.append(
                    f"Objetar e impugnar en escrito y audiencia el Anexo {idx} ({fname}) evidenciando sus vicios formales/motivacionales y contradicciones frente a la prueba propia."
                )

        # Incorporar contradicciones cruzadas detectadas en Capa 8 sin ocultar fechas ni montos
        if cruce_expediente:
            for c in cruce_expediente.get("contradicciones_detectadas") or []:
                vicios_contraparte.append(
                    f"Discrepancia verificada entre '{c.get('archivo_contraparte', '')}' y '{c.get('archivo_propio_o_relato', '')}' "
                    f"({c.get('fecha_o_parrafo_referencia', '')}): {c.get('afirmacion_contraparte', '')} vs. "
                    f"{c.get('dato_verificado_propio', '')}. Impacto: {c.get('impacto_juridico', '')}"
                )
            for v in cruce_expediente.get("vicios_formales_competencia_caducidad_motivacion") or []:
                if v not in vicios_contraparte:
                    vicios_contraparte.append(v)

        # Detectar vacíos probatorios / riesgos en nuestros documentos propios
        if not propios:
            debilidades.append(
                "Aún no constan documentos de origen PROPIO en la bóveda; incorporar comprobantes, contratos o certificaciones propias para blindar la prueba."
            )
        if not actor.cedula_o_ruc:
            debilidades.append(
                "No se detectó número de cédula/RUC del compareciente en los adjuntos; adjuntar copia de cédula/RUC (requisito habilitante)."
            )
        if not actor.direccion_domicilio:
            debilidades.append(
                "No consta dirección domiciliaria exacta del compareciente en los adjuntos; completar antes de presentar en ventanilla."
            )
        if not propios or all(len((d.get("texto_extraido") or "").strip()) < 80 for d in propios):
            debilidades.append(
                "Alguno de los documentos propios tiene poco texto extraído; verificar legibilidad y copias certificadas/materializadas."
            )

        if not vicios_contraparte and contrapartes:
            vicios_contraparte.append(
                "Verificar legitimidad de personería, competencia, caducidad y estándar de motivación (Art. 76.7.l CRE / Sentencia CCE 1158-17-EP/21) sobre las piezas de contraparte."
            )

        eventos_sorted = sorted(eventos, key=lambda ev: _parse_date_sort_key(ev.fecha_exacta))

        return ConsolidatedDossierData(
            datos_accionante_o_actor=actor,
            datos_accionado_o_demandado=demandado,
            datos_proceso=proceso,
            linea_tiempo_eventos=eventos_sorted,
            catalogo_pruebas_y_anexos=catalogo,
            analisis_tecnico_documental=AnalisisTecnicoDocumental(
                fortalezas_probatorias=fortalezas,
                debilidades_y_riesgos_detectados=debilidades,
                vicios_y_contradicciones_contraparte=list(dict.fromkeys(vicios_contraparte)),
                hoja_de_ataque_o_defensa_documental=hoja_uso,
            ),
            model_used="deterministic_consolidator",
        )
