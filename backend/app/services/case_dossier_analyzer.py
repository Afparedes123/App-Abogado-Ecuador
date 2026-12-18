import asyncio
import json
import re
from typing import Any, Dict, List, Optional

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.domain.legal_catalog import get_matter_or_default
from app.schemas.documents import (
    AuditoriaAdversaria,
    ContradictionItem,
    DossierCrossExamination,
    EntidadesExtraidas,
    ExtractedDocumentProfile,
)
from app.services.document_processor import (
    HEAVY_DOC_CHUNK_THRESHOLD,
    build_preservative_legal_digest,
    split_legal_text_into_chunks,
)
from app.services.gemini_client import generate_structured_with_gemini


class CaseDossierAnalyzer:
    """Capa 8: Motor de Inteligencia Documental y Análisis Contradictorio de Expediente."""

    @property
    def settings(self):
        return get_settings()

    async def extract_document_profile(
        self,
        *,
        materia_id: str,
        nombre_archivo: str,
        origen: str,
        categoria_documental: str,
        nota_abogado: str,
        texto_extraido: str,
        relato_usuario: str,
        telemetry: CaseTelemetry,
    ) -> ExtractedDocumentProfile:
        if self.settings.use_live_llm:
            return await self._gemini_extract_profile(
                materia_id=materia_id,
                nombre_archivo=nombre_archivo,
                origen=origen,
                categoria_documental=categoria_documental,
                nota_abogado=nota_abogado,
                texto_extraido=texto_extraido,
                relato_usuario=relato_usuario,
                telemetry=telemetry,
            )
        return self._deterministic_extract_profile(
            origen=origen,
            categoria_documental=categoria_documental,
            texto_extraido=texto_extraido,
        )

    @staticmethod
    def _merge_profiles(profiles: List[ExtractedDocumentProfile]) -> ExtractedDocumentProfile:
        if len(profiles) == 1:
            return profiles[0]

        def _dedup(seq: List[str], limit: int = 40) -> List[str]:
            out: List[str] = []
            seen = set()
            for item in seq:
                clean = (item or "").strip()
                k = clean.lower()
                if clean and k not in seen:
                    seen.add(k)
                    out.append(clean)
                if len(out) >= limit:
                    break
            return out

        ent = EntidadesExtraidas(
            personas=_dedup([x for p in profiles for x in p.entidades_extraidas.personas]),
            cedulas_ruc=_dedup([x for p in profiles for x in p.entidades_extraidas.cedulas_ruc]),
            fechas_exactas=_dedup([x for p in profiles for x in p.entidades_extraidas.fechas_exactas]),
            montos=_dedup([x for p in profiles for x in p.entidades_extraidas.montos]),
            numeros_juicio_satje=_dedup([x for p in profiles for x in p.entidades_extraidas.numeros_juicio_satje]),
            noticias_del_delito=_dedup([x for p in profiles for x in p.entidades_extraidas.noticias_del_delito]),
            numeros_boleta=_dedup([x for p in profiles for x in p.entidades_extraidas.numeros_boleta]),
            direcciones=_dedup([x for p in profiles for x in p.entidades_extraidas.direcciones]),
            placas=_dedup([x for p in profiles for x in p.entidades_extraidas.placas]),
            folios=_dedup([x for p in profiles for x in p.entidades_extraidas.folios]),
        )

        auds = [p.auditoria_adversaria for p in profiles if p.auditoria_adversaria is not None]
        merged_aud = (
            AuditoriaAdversaria(
                afirmaciones_sin_respaldo=_dedup([x for a in auds for x in a.afirmaciones_sin_respaldo], 25),
                vicios_forma_o_motivacion=_dedup([x for a in auds for x in a.vicios_forma_o_motivacion], 25),
                plazos_vencidos_o_caducidad=_dedup([x for a in auds for x in a.plazos_vencidos_o_caducidad], 25),
                contradicciones_internas=_dedup([x for a in auds for x in a.contradicciones_internas], 25),
                observaciones_clave=" | ".join(_dedup([a.observaciones_clave for a in auds], 5)),
            )
            if auds
            else None
        )

        resumenes = _dedup([p.resumen_probatorio for p in profiles], 6)
        return ExtractedDocumentProfile(
            resumen_probatorio=" ".join(resumenes) or "Documento procesado por bloques.",
            hechos_verificables=_dedup([x for p in profiles for x in p.hechos_verificables], 30),
            citas_literales_relevantes=_dedup([x for p in profiles for x in p.citas_literales_relevantes], 20),
            entidades_extraidas=ent,
            auditoria_adversaria=merged_aud,
        )

    async def _gemini_extract_profile(
        self,
        *,
        materia_id: str,
        nombre_archivo: str,
        origen: str,
        categoria_documental: str,
        nota_abogado: str,
        texto_extraido: str,
        relato_usuario: str,
        telemetry: CaseTelemetry,
    ) -> ExtractedDocumentProfile:
        matter = get_matter_or_default(materia_id)
        system_instruction = (
            "Eres un perito analista de expedientes judiciales del Ecuador. "
            "Extrae ÚNICAMENTE información que conste textualmente en el documento proporcionado. "
            "PROHIBIDO inventar, asumir o completar datos ausentes (cédulas, fechas, montos o números de juicio que no aparezcan en el texto)."
        )

        adversaria_rule = (
            "Como el documento es de origen CONTRAPARTE, DEBES llenar `auditoria_adversaria` detectando afirmaciones sin respaldo, "
            "vicios de forma o motivación (Art. 76.7.l CRE / Sentencia CCE 1158-17-EP/21), posibles plazos vencidos/caducidad y contradicciones internas."
            if origen == "CONTRAPARTE"
            else "Como el documento es de origen PROPIO, deja `auditoria_adversaria`: null."
        )

        if len(texto_extraido or "") > HEAVY_DOC_CHUNK_THRESHOLD:
            raw_chunks = split_legal_text_into_chunks(texto_extraido, chunk_size=18_000, overlap=600)
            if len(raw_chunks) > 5:
                # Preservar bloque inicial, bloques clave intermedios condensados y bloque final (parte resolutiva)
                mid_text = "\n\n".join(raw_chunks[1:-1])
                mid_digest = build_preservative_legal_digest(mid_text, threshold=18_000, budget=18_000)
                blocks = [raw_chunks[0], mid_digest, raw_chunks[-1]]
            else:
                blocks = raw_chunks
        else:
            blocks = [texto_extraido]

        async def _extract_block(block_idx: int, total_blocks: int, block_text: str) -> ExtractedDocumentProfile:
            block_tag = f" (Bloque {block_idx}/{total_blocks})" if total_blocks > 1 else ""
            prompt = f"""
Analiza el siguiente documento incorporado al expediente judicial ecuatoriano{block_tag}:
- Materia: {matter.nombre} (Régimen: {matter.regimen_procesal})
- Archivo: {nombre_archivo}
- Origen: {origen}
- Categoría documental: {categoria_documental}
- Nota del abogado: {nota_abogado or "Ninguna"}
- Relato base del cliente (referencia): {relato_usuario[:1200]}

TEXTO EXTRAÍDO DEL DOCUMENTO{block_tag}:
{block_text}

INSTRUCCIONES:
1. Extrae `entidades_extraidas` (personas, cedulas_ruc, fechas_exactas, montos, numeros_juicio_satje, noticias_del_delito, numeros_boleta, direcciones, placas, folios) SOLO si figuran literalmente en el texto.
2. Extrae `hechos_verificables`, pretensiones, parte resolutiva y `citas_literales_relevantes` exactas del documento.
3. Redacta un `resumen_probatorio` conciso indicando qué prueba o acredita (o pretende acreditar) este bloque documental.
4. {adversaria_rule}

Devuelve ÚNICAMENTE JSON válido conforme al esquema:
{{
  "resumen_probatorio": "...",
  "hechos_verificables": ["..."],
  "citas_literales_relevantes": ["..."],
  "entidades_extraidas": {{
    "personas": [],
    "cedulas_ruc": [],
    "fechas_exactas": [],
    "montos": [],
    "numeros_juicio_satje": [],
    "noticias_del_delito": [],
    "numeros_boleta": [],
    "direcciones": [],
    "placas": [],
    "folios": []
  }},
  "auditoria_adversaria": null o {{
    "afirmaciones_sin_respaldo": [],
    "vicios_forma_o_motivacion": [],
    "plazos_vencidos_o_caducidad": [],
    "contradicciones_internas": [],
    "observaciones_clave": "..."
  }}
}}
"""
            profile, _model = await generate_structured_with_gemini(
                stage="capa_8_analisis_documento",
                system_instruction=system_instruction,
                prompt=prompt,
                schema_cls=ExtractedDocumentProfile,
                preferred_model=getattr(self.settings, "GEMINI_EXTRACTION_MODEL", None) or self.settings.GEMINI_MODEL_FAST,
                telemetry=telemetry,
                temperature=0.05,
                use_flash_semaphore=True,
            )
            return profile

        profiles = await asyncio.gather(
            *[_extract_block(i, len(blocks), b) for i, b in enumerate(blocks, start=1)]
        )
        return self._merge_profiles(list(profiles))

    def _deterministic_extract_profile(
        self,
        *,
        origen: str,
        categoria_documental: str,
        texto_extraido: str,
    ) -> ExtractedDocumentProfile:
        fechas = list(
            dict.fromkeys(
                re.findall(
                    r"\b(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}\s+de\s+(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)\s+de\s+\d{4})\b",
                    texto_extraido,
                    re.IGNORECASE,
                )
            )
        )
        raw_cedulas_hyphen = re.findall(r"\b(\d{9})-(\d)\b", texto_extraido)
        raw_cedulas_plain = re.findall(r"\b\d{10}(?:001)?\b", texto_extraido)
        cedulas_ruc = list(
            dict.fromkeys(
                [f"{a}{b}" for a, b in raw_cedulas_hyphen] + list(raw_cedulas_plain)
            )
        )
        montos = list(
            dict.fromkeys(
                re.findall(
                    r"(?:USD|\$)\s*\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?",
                    texto_extraido,
                    re.IGNORECASE,
                )
            )
        )
        juicios = list(
            dict.fromkeys(re.findall(r"\b\d{5}-\d{4}-\d{4,6}\b", texto_extraido))
        )
        boletas = list(
            dict.fromkeys(
                re.findall(
                    r"(?:boleta|citaci[oó]n|parte)\s*(?:N[°ºo.]*|#)?\s*([A-Z0-9-]{4,20})",
                    texto_extraido,
                    re.IGNORECASE,
                )
            )
        )
        placas = list(
            dict.fromkeys(
                [
                    p.strip().upper()
                    for p in re.findall(
                        r"(?:placa\s*(?:N[°ºo.]*|:)?\s*([A-Z]{2,3}[-\s]?\d{3,4})|\b([A-Z]{3}-\d{3,4})\b)",
                        texto_extraido,
                        re.IGNORECASE,
                    )
                    for p in p
                    if p
                ]
            )
        )
        noticias = list(
            dict.fromkeys(re.findall(r"\b\d{12,15}\b", texto_extraido))
        )
        folios = list(
            dict.fromkeys(
                re.findall(r"(?:foja|folio)s?\s*(?:N[°ºo.]*)?\s*(\d{1,5})", texto_extraido, re.IGNORECASE)
            )
        )
        direcciones = list(
            dict.fromkeys(
                [
                    d.strip(" .,:;\r\n")
                    for d in re.findall(
                        r"(?:Direcci[oó]n(?:\s+domiciliaria)?\s*:|Domicilio\s*:|domiciliad[oa]\s+en|Lugar\s+de\s+citaci[oó]n\s*:)\s*([^\n.;]{8,160})",
                        texto_extraido,
                        re.IGNORECASE,
                    )
                    if d.strip()
                ]
            )
        )

        # Detectar nombres propios tras etiquetas comunes (Sr./Sra./Conductor/Actor/Demandado/Emitido por)
        personas = list(
            dict.fromkeys(
                [
                    m.strip()
                    for m in re.findall(
                        r"(?:Sr\.|Sra\.|Abg\.|Conductor|Propietario|Actor|Demandado|Cliente|Pasajero|Agente)\s*:?\s*([A-ZÁÉÍÓÚÑ][a-záéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+){1,3})",
                        texto_extraido,
                    )
                ]
            )
        )

        lines = [
            ln.strip()
            for ln in re.split(r"\n+|(?<=[.!?])\s+", texto_extraido)
            if len(ln.strip()) >= 12
        ]
        hechos = lines[:8]
        citas = [ln for ln in lines[:4]]

        entidades = EntidadesExtraidas(
            personas=personas,
            cedulas_ruc=cedulas_ruc,
            fechas_exactas=fechas,
            montos=montos,
            numeros_juicio_satje=juicios,
            noticias_del_delito=noticias,
            numeros_boleta=boletas,
            direcciones=direcciones,
            placas=placas,
            folios=folios,
        )

        auditoria: Optional[AuditoriaAdversaria] = None
        if origen == "CONTRAPARTE":
            afirmaciones_sin_respaldo = []
            vicios_forma = []
            low = texto_extraido.lower()
            if "sin adjuntar" in low or "sin prueba" in low or "no consta" in low or "presunto" in low:
                afirmaciones_sin_respaldo.append(
                    "El documento de la contraparte contiene afirmaciones presuntivas o carentes de respaldo documental adjunto."
                )
            if len(texto_extraido) < 120 or ("motiv" not in low and "art." not in low and "artículo" not in low):
                vicios_forma.append(
                    "Posible insuficiencia de fundamentación normativa y fáctica (Art. 76.7.l CRE / Sentencia CCE 1158-17-EP/21)."
                )
            auditoria = AuditoriaAdversaria(
                afirmaciones_sin_respaldo=afirmaciones_sin_respaldo,
                vicios_forma_o_motivacion=vicios_forma,
                plazos_vencidos_o_caducidad=[],
                contradicciones_internas=[],
                observaciones_clave=f"Auditoría adversaria inicial sobre {categoria_documental} ({len(fechas)} fechas y {len(montos)} montos detectados).",
            )

        resumen = (
            f"Documento {origen} ({categoria_documental}) con {len(hechos)} hechos extraídos"
            + (f", fechas: {', '.join(fechas[:3])}" if fechas else "")
            + (f", montos: {', '.join(montos[:3])}" if montos else "")
            + "."
        )

        return ExtractedDocumentProfile(
            resumen_probatorio=resumen,
            hechos_verificables=hechos,
            citas_literales_relevantes=citas,
            entidades_extraidas=entidades,
            auditoria_adversaria=auditoria,
        )

    async def cross_examine_dossier(
        self,
        *,
        materia_id: str,
        relato_usuario: str,
        fechas_clave: str,
        docs_data: List[Dict[str, Any]],
        telemetry: CaseTelemetry,
    ) -> DossierCrossExamination:
        propios = [d for d in docs_data if d["origen"] == "PROPIO"]
        contrapartes = [d for d in docs_data if d["origen"] == "CONTRAPARTE"]

        if not contrapartes:
            return DossierCrossExamination(
                hechos_admitidos_o_no_controvertidos=[
                    f"Expediente cuenta con {len(propios)} documento(s) propio(s); aún no se han cargado piezas de la contraparte para cruce contradictorio."
                ],
                contradicciones_detectadas=[],
                vicios_formales_competencia_caducidad_motivacion=[],
                sintesis_estrategica_expediente=(
                    f"Bóveda con {len(propios)} documento(s) propio(s) verificado(s) listos para sustentar el relato del caso."
                ),
                model_used="sin_contraparte",
            )

        if self.settings.use_live_llm:
            return await self._gemini_cross_examine(
                materia_id=materia_id,
                relato_usuario=relato_usuario,
                fechas_clave=fechas_clave,
                propios=propios,
                contrapartes=contrapartes,
                telemetry=telemetry,
            )

        return self._deterministic_cross_examine(
            relato_usuario=relato_usuario,
            fechas_clave=fechas_clave,
            propios=propios,
            contrapartes=contrapartes,
        )

    async def _gemini_cross_examine(
        self,
        *,
        materia_id: str,
        relato_usuario: str,
        fechas_clave: str,
        propios: List[Dict[str, Any]],
        contrapartes: List[Dict[str, Any]],
        telemetry: CaseTelemetry,
    ) -> DossierCrossExamination:
        matter = get_matter_or_default(materia_id)
        total_docs = max(1, len(propios) + len(contrapartes))
        per_doc_budget = max(2500, min(6500, 40000 // total_docs))

        def _compact(items: List[Dict[str, Any]]) -> str:
            parts = []
            for d in items:
                digest = build_preservative_legal_digest(
                    d.get("texto_extraido") or "",
                    threshold=min(HEAVY_DOC_CHUNK_THRESHOLD, per_doc_budget),
                    budget=per_doc_budget,
                )
                parts.append(
                    f"--- ARCHIVO: {d['nombre_archivo']} ({d['categoria_documental']}, {d['origen']}) ---\n"
                    f"Entidades: {json.dumps(d['entidades_extraidas'], ensure_ascii=False)}\n"
                    f"Texto/Hechos:\n{digest}"
                )
            return "\n\n".join(parts)

        system_instruction = (
            "Eres un abogado litigante experto en análisis contradictorio de expedientes en Ecuador. "
            "Compara quirúrgicamente los documentos de la CONTRAPARTE frente a los documentos PROPIOS y el relato del usuario. "
            "PROHIBIDO inventar contradicciones o datos que no figuren literalmente en los documentos citados. "
            "Cita siempre el nombre exacto del archivo y la fecha o párrafo de referencia."
        )

        prompt = f"""
Materia: {matter.nombre} (Régimen: {matter.regimen_procesal})
Relato del usuario: {relato_usuario}
Fechas clave declaradas por el usuario: {fechas_clave or "No especificadas"}

DOCUMENTOS PROPIOS (NUESTRA PRUEBA):
{_compact(propios) if propios else "Ninguno cargado aún."}

DOCUMENTOS DE LA CONTRAPARTE (OBJETO DE CONTRADICCIÓN Y AUDITORÍA):
{_compact(contrapartes)}

Genera la matriz contradictoria del expediente en JSON válido:
{{
  "hechos_admitidos_o_no_controvertidos": ["..."],
  "contradicciones_detectadas": [
    {{
      "archivo_contraparte": "nombre exacto del archivo contraparte",
      "archivo_propio_o_relato": "nombre exacto del archivo propio o 'Relato del usuario'",
      "fecha_o_parrafo_referencia": "...",
      "afirmacion_contraparte": "...",
      "dato_verificado_propio": "...",
      "impacto_juridico": "..."
    }}
  ],
  "vicios_formales_competencia_caducidad_motivacion": ["..."],
  "sintesis_estrategica_expediente": "..."
}}
"""
        cruce, model_used = await generate_structured_with_gemini(
            stage="capa_8_cruce_expediente",
            system_instruction=system_instruction,
            prompt=prompt,
            schema_cls=DossierCrossExamination,
            preferred_model=getattr(self.settings, "GEMINI_EXTRACTION_MODEL", None) or self.settings.GEMINI_MODEL_FAST,
            telemetry=telemetry,
            temperature=0.05,
        )
        cruce.model_used = model_used
        return cruce

    def _deterministic_cross_examine(
        self,
        *,
        relato_usuario: str,
        fechas_clave: str,
        propios: List[Dict[str, Any]],
        contrapartes: List[Dict[str, Any]],
    ) -> DossierCrossExamination:
        contradicciones: List[ContradictionItem] = []
        vicios: List[str] = []
        admitidos: List[str] = []

        # Recolectar entidades verificadas de PROPIOS y del relato
        propio_fechas_por_archivo: List[tuple[str, List[str], List[str], str]] = []
        for p in propios:
            ent = p["entidades_extraidas"]
            propio_fechas_por_archivo.append(
                (p["nombre_archivo"], ent.get("fechas_exactas", []), ent.get("montos", []), p["texto_extraido"])
            )

        relato_fechas = re.findall(
            r"\b(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})\b",
            f"{relato_usuario} {fechas_clave}",
        )
        relato_montos = re.findall(r"(?:USD|\$)\s*\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?", relato_usuario, re.IGNORECASE)

        for c in contrapartes:
            c_name = c["nombre_archivo"]
            c_ent = c["entidades_extraidas"]
            c_fechas = c_ent.get("fechas_exactas", [])
            c_montos = c_ent.get("montos", [])
            c_text = c["texto_extraido"]

            # 1. Cruzar fechas y montos contra cada documento PROPIO
            for p_name, p_fechas, p_montos, p_text in propio_fechas_por_archivo:
                if c_fechas and p_fechas and set(c_fechas).isdisjoint(set(p_fechas)):
                    contradicciones.append(
                        ContradictionItem(
                            archivo_contraparte=c_name,
                            archivo_propio_o_relato=p_name,
                            fecha_o_parrafo_referencia=f"Fecha en contraparte: {c_fechas[0]} vs. fecha en prueba propia: {p_fechas[0]}",
                            afirmacion_contraparte=f"El documento '{c_name}' consigna la fecha {c_fechas[0]}.",
                            dato_verificado_propio=f"El documento propio '{p_name}' registra la fecha {p_fechas[0]}.",
                            impacto_juridico="Discrepancia cronológica verificable que debilita la certeza fáctica y permite impugnar términos o veracidad del parte/demanda.",
                        )
                    )
                elif c_fechas and p_fechas:
                    comunes = sorted(set(c_fechas).intersection(set(p_fechas)))
                    admitidos.append(
                        f"Coincidencia de fecha ({', '.join(comunes)}) entre '{c_name}' y '{p_name}'."
                    )

                if c_montos and p_montos and set(c_montos).isdisjoint(set(p_montos)):
                    contradicciones.append(
                        ContradictionItem(
                            archivo_contraparte=c_name,
                            archivo_propio_o_relato=p_name,
                            fecha_o_parrafo_referencia=f"Monto en contraparte: {c_montos[0]} vs. monto propio: {p_montos[0]}",
                            afirmacion_contraparte=f"El documento '{c_name}' afirma o reclama el valor {c_montos[0]}.",
                            dato_verificado_propio=f"El documento propio '{p_name}' acredita el valor {p_montos[0]}.",
                            impacto_juridico="Contradicción económica directa entre la pretensión/boleta adversa y el comprobante documental propio.",
                        )
                    )

                # Detectar negación explícita vs afirmación (ej. "no hubo pago" / "pagó tarifa")
                c_low = c_text.lower()
                p_low = p_text.lower()
                if ("cobro" in c_low or "tarifa" in c_low or "comercial" in c_low) and (
                    "sin lucro" in p_low or "no pag" in p_low or "diésel" in p_low or "gasto operativo" in p_low
                ):
                    contradicciones.append(
                        ContradictionItem(
                            archivo_contraparte=c_name,
                            archivo_propio_o_relato=p_name,
                            fecha_o_parrafo_referencia="Cruce sobre existencia de contraprestación económica",
                            afirmacion_contraparte=f"'{c_name}' atribuye cobro comercial/tarifa.",
                            dato_verificado_propio=f"'{p_name}' acredita reposición de gastos operativos / ausencia de lucro.",
                            impacto_juridico="Contradicción nuclear sobre el elemento normativo de contraprestación económica.",
                        )
                    )

            # 2. Cruzar también contra relato del usuario si no hubo match previo
            if not propios:
                if c_fechas and relato_fechas and set(c_fechas).isdisjoint(set(relato_fechas)):
                    contradicciones.append(
                        ContradictionItem(
                            archivo_contraparte=c_name,
                            archivo_propio_o_relato="Relato del usuario",
                            fecha_o_parrafo_referencia=f"Fecha {c_fechas[0]} vs {relato_fechas[0]}",
                            afirmacion_contraparte=f"'{c_name}' indica fecha {c_fechas[0]}.",
                            dato_verificado_propio=f"El relato declara fecha {relato_fechas[0]}.",
                            impacto_juridico="Diferencia de fecha entre la pieza de la contraparte y los hechos declarados.",
                        )
                    )
                if c_montos and relato_montos and set(c_montos).isdisjoint(set(relato_montos)):
                    contradicciones.append(
                        ContradictionItem(
                            archivo_contraparte=c_name,
                            archivo_propio_o_relato="Relato del usuario",
                            fecha_o_parrafo_referencia=f"Monto {c_montos[0]} vs {relato_montos[0]}",
                            afirmacion_contraparte=f"'{c_name}' registra {c_montos[0]}.",
                            dato_verificado_propio=f"El relato señala {relato_montos[0]}.",
                            impacto_juridico="Diferencia de cuantía frente al relato inicial.",
                        )
                    )

            # 3. Recoger vicios detectados en auditoría adversaria
            aud = c.get("auditoria_adversaria") or {}
            for v in aud.get("vicios_forma_o_motivacion", []) + aud.get("afirmaciones_sin_respaldo", []):
                vicios.append(f"[{c_name}] {v}")

        sintesis = (
            f"Análisis cruzado completado sobre {len(propios)} documento(s) propio(s) y {len(contrapartes)} documento(s) de contraparte: "
            f"se detectaron {len(contradicciones)} contradicción(es) directa(s) y {len(vicios)} observación(es) de forma/motivación."
        )

        return DossierCrossExamination(
            hechos_admitidos_o_no_controvertidos=admitidos,
            contradicciones_detectadas=contradicciones,
            vicios_formales_competencia_caducidad_motivacion=vicios,
            sintesis_estrategica_expediente=sintesis,
            model_used="deterministic_fallback",
        )
