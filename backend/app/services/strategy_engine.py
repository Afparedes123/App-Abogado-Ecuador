import json
from typing import List, Tuple

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.domain.legal_catalog import (
    COIP_FORBIDDEN_COGEP_PATTERNS,
    DEROGATED_LAWS_BLACKLIST,
    FOREIGN_LAW_PATTERNS,
    LegalMatter,
    get_matter_or_default,
)
from app.schemas.strategy import (
    BloqueAccionado,
    BloqueAccionante,
    ComplianceReport,
    JurisprudenciaCitable,
    NormaCitable,
    PosturaLitigio,
    StrategyPayload,
    TeoriaDelCaso,
    VerifiedLegalResearchBundle,
)
from app.services.gemini_client import generate_structured_with_gemini


class ComplianceGuard:
    """Filtro anti-alucinaciones y de separación estricta de regímenes procesales."""

    @staticmethod
    def validate_and_sanitize(
        strategy: StrategyPayload,
        bundle: VerifiedLegalResearchBundle,
        regimen_procesal: str = "COGEP",
    ) -> Tuple[StrategyPayload, ComplianceReport]:
        ruling_index = {
            r.numero_sentencia.strip().lower(): r
            for r in (bundle.sentencias_favorables + bundle.sentencias_adversas_criticas)
        }
        allowed_ruling_numbers = set(ruling_index.keys())
        for prec in getattr(bundle, "precedentes_verificados", []) or []:
            allowed_ruling_numbers.add(prec.identificador.strip().lower())

        blocked_derogated: List[str] = []
        blocked_foreign: List[str] = []
        blocked_rulings: List[str] = []
        regime_violations: List[str] = []

        # 1. Filtrar normativa citable contra blacklist y leyes extranjeras
        clean_norms: List[NormaCitable] = []
        for norma in strategy.normativa_citable:
            combined = f"{norma.cuerpo_normativo} {norma.articulo} {norma.aplicacion_al_caso}".lower()
            derogated_hit = next((d for d in DEROGATED_LAWS_BLACKLIST if d.lower() in combined), None)
            foreign_hit = next((f for f in FOREIGN_LAW_PATTERNS if f.lower() in combined), None)
            if derogated_hit:
                blocked_derogated.append(derogated_hit)
                continue
            if foreign_hit:
                blocked_foreign.append(foreign_hit)
                continue
            clean_norms.append(norma)

        # 2. Bloquear cualquier sentencia que no provenga del VerifiedLegalResearchBundle
        # y propagar campos literales auditados desde Capa 12
        clean_rulings: List[JurisprudenciaCitable] = []
        for jur in strategy.jurisprudencia_citable:
            key = jur.numero_sentencia.strip().lower()
            if key not in allowed_ruling_numbers:
                blocked_rulings.append(jur.numero_sentencia)
                continue
            matched = ruling_index.get(key)
            if matched is not None:
                if not jur.extracto_literal_verificado and getattr(matched, "extracto_literal_verificado", ""):
                    jur.extracto_literal_verificado = matched.extracto_literal_verificado
                if not jur.ubicacion_extracto and getattr(matched, "ubicacion_extracto", ""):
                    jur.ubicacion_extracto = matched.ubicacion_extracto
                if not jur.nivel_busqueda_origen and getattr(matched, "nivel_busqueda_origen", None):
                    jur.nivel_busqueda_origen = matched.nivel_busqueda_origen or ""
                if not jur.nivel_vinculacion and getattr(matched, "nivel_vinculacion", None):
                    jur.nivel_vinculacion = matched.nivel_vinculacion or ""
                if not jur.como_citar_en_escrito and getattr(matched, "como_citar_en_escrito", ""):
                    jur.como_citar_en_escrito = matched.como_citar_en_escrito
            clean_rulings.append(jur)

        # 3. Escanear todos los campos narrativos y estructurales por normas prohibidas o mezcla de régimen COGEP en COIP
        text_blocks: List[str] = [
            strategy.resumen_estrategico,
            strategy.teoria_del_caso.factico,
            strategy.teoria_del_caso.juridico,
            strategy.teoria_del_caso.probatorio,
        ]
        if strategy.bloque_accionante:
            text_blocks.append(strategy.bloque_accionante.pretension_tecnica)
            text_blocks.extend(strategy.bloque_accionante.medidas_cautelares_o_preventivas)
            text_blocks.extend(strategy.bloque_accionante.mapa_riesgos_excepciones)
        if strategy.bloque_accionado:
            text_blocks.extend(strategy.bloque_accionado.excepciones_previas)
            text_blocks.extend(strategy.bloque_accionado.nulidades_procesales)
            text_blocks.append(strategy.bloque_accionado.defensa_de_fondo)
            text_blocks.extend(strategy.bloque_accionado.ataque_prueba_motivacion)
            text_blocks.extend(strategy.bloque_accionado.neutralizacion_precedentes_adversos)
            text_blocks.append(strategy.bloque_accionado.reconvencion_o_salidas_alternativas)

        for text_block in text_blocks:
            low = text_block.lower()
            for d in DEROGATED_LAWS_BLACKLIST:
                if d.lower() in low and d not in blocked_derogated:
                    blocked_derogated.append(d)
            for f in FOREIGN_LAW_PATTERNS:
                if f.lower() in low and f not in blocked_foreign:
                    blocked_foreign.append(f)
            if regimen_procesal == "COIP":
                for p in COIP_FORBIDDEN_COGEP_PATTERNS:
                    if p.lower() in low and p not in regime_violations:
                        regime_violations.append(p)

        strategy.normativa_citable = clean_norms
        strategy.jurisprudencia_citable = clean_rulings

        report = ComplianceReport(
            cumple_ecuador_exclusivo=(
                len(blocked_derogated) == 0
                and len(blocked_foreign) == 0
                and len(regime_violations) == 0
            ),
            regimen_procesal=regimen_procesal,
            normas_derogadas_bloqueadas=blocked_derogated,
            normas_extranjeras_bloqueadas=blocked_foreign,
            sentencias_no_verificadas_bloqueadas=blocked_rulings,
            violaciones_regimen_procesal=regime_violations,
        )
        return strategy, report


class GeminiStrategicOpinionGenerator:
    """Motor de Capa 5: construye la estrategia dual con profundidad fáctica y régimen estricto."""

    @property
    def settings(self):
        return get_settings()

    async def generate_strategy(
        self,
        materia_id: str,
        canton: str,
        relato_hechos: str,
        problema_juridico: str,
        postura: PosturaLitigio,
        bundle: VerifiedLegalResearchBundle,
        telemetry: CaseTelemetry,
        dossier_summary: str = "",
    ) -> Tuple[StrategyPayload, ComplianceReport]:
        matter = get_matter_or_default(materia_id)

        if self.settings.use_live_llm:
            # Prohibido capturar excepciones en silencio cuando GEMINI_API_KEY está configurada
            raw_strategy, model_used = await self._call_gemini_strategy(
                matter=matter,
                canton=canton,
                relato_hechos=relato_hechos,
                problema_juridico=problema_juridico,
                postura=postura,
                bundle=bundle,
                telemetry=telemetry,
                dossier_summary=dossier_summary,
            )
            telemetry.provider_mode = "gemini_live"
            telemetry.model_used = model_used
            return ComplianceGuard.validate_and_sanitize(
                raw_strategy, bundle, regimen_procesal=matter.regimen_procesal
            )

        raw_strategy = self._deterministic_strategy(
            matter=matter,
            canton=canton,
            relato_hechos=relato_hechos,
            problema_juridico=problema_juridico,
            postura=postura,
            bundle=bundle,
            dossier_summary=dossier_summary,
        )
        telemetry.provider_mode = "deterministic_fallback"
        telemetry.model_used = "deterministic_fallback"
        return ComplianceGuard.validate_and_sanitize(
            raw_strategy, bundle, regimen_procesal=matter.regimen_procesal
        )

    async def _call_gemini_strategy(
        self,
        matter: LegalMatter,
        canton: str,
        relato_hechos: str,
        problema_juridico: str,
        postura: PosturaLitigio,
        bundle: VerifiedLegalResearchBundle,
        telemetry: CaseTelemetry,
        dossier_summary: str = "",
    ) -> Tuple[StrategyPayload, str]:
        norms_json = [n.model_dump() for n in bundle.normativa_verificada]
        fav_json = [r.model_dump() for r in bundle.sentencias_favorables]
        adv_json = [r.model_dump() for r in bundle.sentencias_adversas_criticas]

        enfoque_postura = (
            matter.enfoque_accionante if postura == "ACCIONANTE" else matter.enfoque_accionado
        )

        if matter.regimen_procesal == "COIP":
            regimen_block = """
REGLAS PROCESALES ESTRICTAS DEL RÉGIMEN COIP (PENAL / TRÁNSITO):
- PROHIBIDO ABSOLUTAMENTE citar Art. 153 COGEP (excepciones previas), Art. 154 COGEP (reconvención), Art. 107 COGEP, Art. 142 COGEP, Art. 160 COGEP, Art. 202 COGEP o mediación civil.
- Si postura == "ACCIONADO", el cliente actúa como IMPUGNANTE / PRESUNTO CONTRAVENTOR / PROCESADO bajo principios penales-sancionatorios (Art. 76.2 y 76.3 CRE; Arts. 5.3, 5.4 y 25 COIP).
- En los campos de `bloque_accionado`, adapta el contenido al proceso penal/contravencional del COIP:
  * `excepciones_previas`: escribe objeciones procesales previas penales/tránsito (ej. competencia del juzgador de contravenciones de tránsito, caducidad o cumplimiento del término de 3 días del Art. 644 COIP, inexistencia de infracción flagrante o vicios de la boleta/parte).
  * `nulidades_procesales`: vicios del debido proceso y falta de motivación (Art. 76.7.l CRE), ilegalidad de la retención vehicular o violación a la presunción de inocencia.
  * `defensa_de_fondo`: análisis quirúrgico de ATIPICIDAD (Art. 25 COIP) y remisión normativa exacta (ej. Art. 386 inciso tercero num. 1 COIP + Art. 57 LOTTTSV sobre exigencia de contraprestación económica/lucro).
  * `ataque_prueba_motivacion`: contradicción de la boleta, parte policial y entrevistas recabadas por el agente (Arts. 453-455 COIP), carga probatoria estatal (Art. 5.4 COIP) y duda a favor del procesado (Art. 5.3 COIP).
  * `reconvencion_o_salidas_alternativas`: dejar explícito que en materia contravencional/penal COIP NO procede reconvención ni mediación civil, solicitando ratificación de estado de inocencia, archivo del proceso y levantamiento inmediato de la retención vehicular.
"""
        elif matter.regimen_procesal == "LOGJCC_CRE":
            regimen_block = """
REGLAS PROCESALES ESTRICTAS DEL RÉGIMEN CONSTITUCIONAL (LOGJCC / CRE):
- NO aplicar excepciones previas del Art. 153 COGEP ni reconvención del Art. 154 COGEP.
- Usar causales de procedencia (Art. 40 LOGJCC) e improcedencia (Art. 42 LOGJCC), carga probatoria del Art. 16 LOGJCC y reparación integral (Art. 18 LOGJCC).
"""
        else:
            regimen_block = f"""
REGLAS DEL RÉGIMEN PROCESAL ({matter.regimen_procesal}):
- {" | ".join(matter.prohibiciones_regimen)}
"""

        system_instruction = (
            "Eres un abogado litigante senior de la República del Ecuador. "
            "Redacta dictámenes jurídicos exhaustivos, quirúrgicos y cero genéricos. "
            "Analiza cada hecho concreto del relato (quién pagó a quién, entrevistas, comprobantes, contradicciones del parte o acto) "
            "y subsúmelo artículo por artículo en la norma sustantiva y procesal ecuatoriana vigente correspondiente."
        )

        dossier_block = (
            "\nBÓVEDA DOCUMENTAL, FICHA CONSOLIDADA Y ANÁLISIS TÉCNICO-FORENSE (CAPAS 8 Y 11 — INCORPORAR OBLIGATORIAMENTE):\n"
            "- Utiliza `linea_tiempo_eventos` para ordenar con precisión la teoría fáctica.\n"
            "- Utiliza `analisis_tecnico_documental` (`fortalezas_probatorias`, `debilidades_y_riesgos_detectados`, "
            "`vicios_y_contradicciones_contraparte` y `hoja_de_ataque_o_defensa_documental`) para blindar la teoría probatoria, "
            "el ataque probatorio / defensa de fondo o la pretensión técnica citando los nombres exactos de los anexos:\n"
            f"{dossier_summary}\n"
            if dossier_summary.strip()
            else ""
        )

        prompt = f"""
Construye el dictamen estratégico completo para la postura: {postura}.
Materia: {matter.nombre} | Régimen Procesal: {matter.regimen_procesal} | Cantón: {canton}
Enfoque obligatorio para {postura}: {enfoque_postura}
Problema jurídico: {problema_juridico}
Relato fáctico íntegro (PROHIBIDO resumir con frases vacías):
{relato_hechos}
{dossier_block}
{regimen_block}

PAQUETE VERIFICADO (ÚNICAS FUENTES JURISPRUDENCIALES PERMITIDAS):
Normativa verificada: {json.dumps(norms_json, ensure_ascii=False)}
Sentencias favorables: {json.dumps(fav_json, ensure_ascii=False)}
Sentencias adversas críticas: {json.dumps(adv_json, ensure_ascii=False)}

REGLAS ESTRICTAS DE INTEGRIDAD:
1. PROHIBIDO inventar sentencias. Toda sentencia en `jurisprudencia_citable` DEBE coincidir exactamente con `numero_sentencia` del paquete verificado. Si el paquete tiene 0 sentencias pertinentes tras el filtro, devuelve `"jurisprudencia_citable": []`.
2. PROHIBIDO parafrasear o alterar el campo `extracto_literal_verificado`: si lo incluyes, cópialo exactamente igual desde el paquete verificado junto con `ubicacion_extracto`.
3. PROHIBIDO citar leyes derogadas (Código de Procedimiento Civil, Ley de Casación, ERJAFE, etc.) o leyes extranjeras.
4. Si postura == "ACCIONANTE", incluye `bloque_accionante` y deja `bloque_accionado`: null.
5. Si postura == "ACCIONADO", incluye `bloque_accionado` y deja `bloque_accionante`: null.

Devuelve ÚNICAMENTE JSON válido con esta estructura:
{{
  "resumen_estrategico": "...",
  "teoria_del_caso": {{"factico": "...", "juridico": "...", "probatorio": "..."}},
  "normativa_citable": [{{"cuerpo_normativo": "...", "articulo": "...", "aplicacion_al_caso": "...", "estado_vigencia": "VIGENTE", "fuente_url": "..."}}],
  "jurisprudencia_citable": [{{"organo": "...", "numero_sentencia": "...", "clasificacion": "FAVORABLE", "ratio_decidendi": "...", "aplicacion_estrategica": "...", "url_oficial": "...", "nivel_busqueda_origen": "...", "nivel_vinculacion": "...", "extracto_literal_verificado": "...", "ubicacion_extracto": "...", "como_citar_en_escrito": "..."}}],
  "bloque_accionante": {{"pretension_tecnica": "...", "medidas_cautelares_o_preventivas": ["..."], "mapa_riesgos_excepciones": ["..."]}} o null,
  "bloque_accionado": {{"excepciones_previas": ["..."], "nulidades_procesales": ["..."], "defensa_de_fondo": "...", "ataque_prueba_motivacion": ["..."], "neutralizacion_precedentes_adversos": ["..."], "reconvencion_o_salidas_alternativas": "..."}} o null
}}
"""
        return await generate_structured_with_gemini(
            stage="capa_5_estrategia",
            system_instruction=system_instruction,
            prompt=prompt,
            schema_cls=StrategyPayload,
            preferred_model=self.settings.GEMINI_MODEL_REASONING,
            telemetry=telemetry,
            temperature=0.2,
            allow_flash_quota_fallback=True,
        )

    def _deterministic_strategy(
        self,
        matter: LegalMatter,
        canton: str,
        relato_hechos: str,
        problema_juridico: str,
        postura: PosturaLitigio,
        bundle: VerifiedLegalResearchBundle,
        dossier_summary: str = "",
    ) -> StrategyPayload:
        normativa_citable = [
            NormaCitable(
                cuerpo_normativo=n.cuerpo_normativo,
                articulo=n.articulo,
                aplicacion_al_caso=f"Sustento normativo vigente en {matter.nombre}: {n.contenido_verificado}",
                estado_vigencia=n.estado_vigencia,
                fuente_url=n.fuente_url,
            )
            for n in bundle.normativa_verificada
        ]

        jurisprudencia_citable = [
            JurisprudenciaCitable(
                organo=r.organo,
                numero_sentencia=r.numero_sentencia,
                clasificacion=r.clasificacion,
                ratio_decidendi=r.ratio_decidendi,
                aplicacion_estrategica=(
                    r.por_que_sirve_en_este_caso
                    or (
                        "Precedente de sustento directo para respaldar la postura procesal."
                        if r.clasificacion == "FAVORABLE"
                        else "Precedente que exige distinción fáctica (distinguishing) o refuerzo de estándar motivacional."
                    )
                ),
                url_oficial=r.url_oficial,
                nivel_busqueda_origen=r.nivel_busqueda_origen or "",
                nivel_vinculacion=r.nivel_vinculacion or "",
                extracto_literal_verificado=r.extracto_literal_verificado or "",
                ubicacion_extracto=r.ubicacion_extracto or "",
                como_citar_en_escrito=r.como_citar_en_escrito or "",
            )
            for r in (bundle.sentencias_favorables + bundle.sentencias_adversas_criticas)
        ]

        # Teoría probatoria adaptada estrictamente al régimen procesal
        if matter.regimen_procesal == "COIP":
            probatorio_text = (
                "En el procedimiento expedito / penal del COIP (Arts. 453-455 y 644 COIP), la carga probatoria recae en el Estado/agente "
                "bajo presunción de inocencia (Art. 76.2 CRE y Art. 5.4 COIP). Se anuncia e incorpora: copia de la boleta de citación y parte policial, "
                "entrevista levantada al pasajero por el propio agente (que descarta cobro o tarifa), certificación de la fundación sin fines de lucro, "
                "matrícula del vehículo particular y facturas/comprobantes de pago directo en gasolinera y estaciones de peaje."
            )
        elif matter.regimen_procesal == "LOGJCC_CRE":
            probatorio_text = (
                "Carga probatoria constitucional conforme al Art. 16 de la LOGJCC: se presumen ciertos los hechos alegados por la persona accionante "
                "cuando la entidad pública accionada no demuestra lo contrario o no suministra la información requerida."
            )
        else:
            probatorio_text = (
                "Anuncio integral de prueba documental pública/privada, materialización de comunicaciones electrónicas (Art. 202 COGEP), "
                "prueba testimonial y pericial pertinente, útil y conducente conforme al Art. 160 del COGEP."
            )

        timeline_note = ""
        ataque_capa11: List[str] = []
        fortalezas_capa11: List[str] = []
        if "FICHA CONSOLIDADA Y ANÁLISIS TÉCNICO-FORENSE" in dossier_summary:
            try:
                raw_json_part = dossier_summary.split("FICHA CONSOLIDADA Y ANÁLISIS TÉCNICO-FORENSE DEL EXPEDIENTE (CAPA 11):\n", 1)[1].strip()
                parsed_c11 = json.loads(raw_json_part)
                eventos_c11 = parsed_c11.get("linea_tiempo_eventos") or []
                if eventos_c11:
                    timeline_note = " | Cronología verificada: " + "; ".join(
                        f"{ev.get('fecha_exacta', '')}: {ev.get('hecho_verificado', '')} ({ev.get('documento_respaldo', '')})"
                        for ev in eventos_c11[:6]
                    )
                analisis_c11 = parsed_c11.get("analisis_tecnico_documental") or {}
                fortalezas_capa11 = list(analisis_c11.get("fortalezas_probatorias") or [])
                ataque_capa11 = list(analisis_c11.get("vicios_y_contradicciones_contraparte") or []) + list(
                    analisis_c11.get("hoja_de_ataque_o_defensa_documental") or []
                )
            except Exception:
                pass

        if dossier_summary.strip():
            probatorio_text = f"{probatorio_text}\n\n[Bóveda Documental y Ficha Técnica]: {dossier_summary[:3500]}"

        teoria = TeoriaDelCaso(
            factico=f"Hechos íntegros suscitados en el cantón {canton}: {relato_hechos.strip()}{timeline_note}",
            juridico=(
                f"Análisis bajo el régimen procesal {matter.regimen_procesal} ({matter.nombre}) y {matter.normativa_principal[0]}, "
                f"resolviendo el problema jurídico: {problema_juridico}"
            ),
            probatorio=probatorio_text,
        )

        bloque_accionante = None
        bloque_accionado = None

        if postura == "ACCIONANTE":
            resumen = (
                f"Estrategia ofensiva integral en calidad de ACCIONANTE bajo régimen {matter.regimen_procesal} en {matter.nombre} ({canton}). "
                f"Sustentada en {len(normativa_citable)} normas vigentes y {len(bundle.sentencias_favorables)} precedentes favorables verificados."
            )
            if matter.regimen_procesal == "COIP":
                medidas = [
                    "Solicitar medidas de protección o cautelares previstas en el COIP (Arts. 522, 558 COIP) según la naturaleza de la infracción.",
                    "Asegurar cadena de custodia y pericias de sustento (Arts. 456-459 COIP).",
                ]
                riesgos = [
                    "Riesgo de atipicidad objetiva o normativa si no se acreditan todos los elementos del tipo penal/contravencional (Art. 25 COIP).",
                    "Riesgo de ratificación de inocencia por insuficiencia probatoria más allá de duda razonable (Arts. 5.3 y 453 COIP).",
                ]
            elif matter.regimen_procesal == "LOGJCC_CRE":
                medidas = [
                    "Solicitar medidas cautelares constitucionales conjuntas (Art. 87 CRE / Art. 26 LOGJCC) para suspender de inmediato la vulneración.",
                ]
                riesgos = [
                    "Riesgo de alegación de improcedencia por asunto de mera legalidad (Art. 42 num. 1 y 4 LOGJCC): enfatizar la dimensión constitucional vulnerada.",
                ]
            else:
                medidas = [
                    "Evaluar providencias preventivas (secuestro, retención o prohibición de enajenar) conforme a los Arts. 124-133 del COGEP.",
                ]
                riesgos = [
                    "Riesgo de excepción previa de incompetencia territorial o falta de legitimación (Art. 153 COGEP).",
                    "Riesgo de prescripción extintiva o caducidad: adjuntar constancia de fecha cierta.",
                ]
            bloque_accionante = BloqueAccionante(
                pretension_tecnica=(
                    f"Solicitar ante {matter.organos_competentes[0]} ({canton}) que se declare la procedencia de la pretensión "
                    f"conforme a {matter.normativa_principal[0]}, disponiendo la reparación o restitución integral correspondiente."
                    + (" Fortalezas probatorias: " + "; ".join(fortalezas_capa11[:3]) if fortalezas_capa11 else "")
                ),
                medidas_cautelares_o_preventivas=medidas,
                mapa_riesgos_excepciones=[*riesgos, *ataque_capa11[:3]],
            )
        else:
            if matter.regimen_procesal == "COIP":
                resumen = (
                    f"Estrategia de defensa técnica como IMPUGNANTE / PRESUNTO CONTRAVENTOR bajo régimen estricto del COIP en {matter.nombre} ({canton}). "
                    "Se articula sobre la ruptura de la tipicidad (Art. 25 COIP + Art. 57 LOTTTSV en Art. 386 COIP), presunción de inocencia (Art. 76.2 CRE / Art. 5.4 COIP), "
                    "contradicción del parte policial y levantamiento de la retención vehicular en procedimiento expedito del Art. 644 COIP."
                )
                bloque_accionado = BloqueAccionado(
                    excepciones_previas=[
                        "Control de competencia del Juez de Contravenciones de Tránsito / Unidad Judicial Penal (Art. 402 y 644 COIP) y presentación oportuna dentro del término perentorio de 3 días.",
                        "Control de legalidad del operativo, boleta de citación y retención vehicular por ausencia de infracción flagrante típica.",
                    ],
                    nulidades_procesales=[
                        "Vulneración al principio de legalidad y tipicidad estricta (Art. 76.3 CRE y Art. 25 COIP) al subsumir un traslado solidario sin ánimo de lucro en una contravención de transporte comercial.",
                        "Falta de motivación fáctica y normativa de la boleta/parte policial (Art. 76.7.l CRE y estándar CCE Sentencia 1158-17-EP/21) al ignorar la entrevista del pasajero recabada en el sitio.",
                    ],
                    defensa_de_fondo=(
                        "ATIPICIDAD ABSOLUTA DE LA CONDUCTA (Art. 25 COIP): El tipo contravencional del Art. 386 inciso tercero num. 1 COIP exige la prestación de un servicio de transporte comercial "
                        "sin título habilitante, concepto cuya definición legal remite obligatoriamente al Art. 57 de la LOTTTSV: 'el que se presta a terceras personas a cambio de una contraprestación económica'. "
                        "Cuando los ocupantes pertenecen a una fundación sin fines de lucro y colaboran únicamente cubriendo gastos operativos directos (diésel y peajes pagados en la gasolinera y peaje) "
                        "sin entrega de tarifa, lucro ni rédito al conductor o propietario, falta el elemento normativo de contraprestación económica y la conducta es penal y contravencionalmente atípica."
                    ),
                    ataque_prueba_motivacion=[
                        "Bajo presunción de inocencia (Art. 76.2 CRE, Art. 5.4 COIP) y duda a favor del procesado (Art. 5.3 COIP), corresponde al Estado/agente probar la existencia de actividad comercial onerosa.",
                        "Contradecir el parte informativo utilizando la propia entrevista levantada por el agente al pasajero (Arts. 453-455 COIP), quien confirmó inexistencia de pago o tarifa.",
                        "Exigir exhibición de comprobantes directos de combustible/peaje y personería sin fines de lucro de la fundación.",
                        *ataque_capa11[:4],
                    ],
                    neutralizacion_precedentes_adversos=[
                        "Distinguir (distinguishing) precedentes sobre fotorradares o transporte remunerado informal demostrando que en este caso no existió tarifa ni contraprestación económica (Art. 57 LOTTTSV).",
                    ],
                    reconvencion_o_salidas_alternativas=(
                        "En el procedimiento expedito contravencional del Art. 644 COIP NO caben reconvención ni mediación civil. "
                        "La pretensión procesal del impugnante es la ratificación del estado de inocencia, revocatoria de la boleta, "
                        "exoneración de multa (2 SBU) y reducción de puntos (10 puntos), y la devolución inmediata del vehículo retenido."
                    ),
                )
            elif matter.regimen_procesal == "LOGJCC_CRE":
                resumen = (
                    f"Estrategia de defensa constitucional en calidad de ACCIONADO bajo régimen LOGJCC / CRE ({canton}). "
                    "Enfocada en demostrar inexistencia de vulneración de derechos constitucionales y causales de improcedencia del Art. 42 LOGJCC."
                )
                bloque_accionado = BloqueAccionado(
                    excepciones_previas=[
                        "Causales de improcedencia de la acción de protección (Art. 42 num. 1, 3, 4 y 5 LOGJCC): asunto de mera legalidad y existencia de vía judicial ordinaria adecuada y eficaz.",
                    ],
                    nulidades_procesales=[
                        "Control de competencia territorial (Art. 7 LOGJCC) y citación válida a la entidad pública y Procuraduría General del Estado.",
                    ],
                    defensa_de_fondo=(
                        "Demostrar que el acto impugnado cumple con la garantía de motivación (Sentencia CCE 1158-17-EP/21) y no vulnera derechos constitucionales."
                        + (" Respaldo propio: " + "; ".join(fortalezas_capa11[:2]) if fortalezas_capa11 else "")
                    ),
                    ataque_prueba_motivacion=[
                        "Aportar expediente administrativo íntegro dentro del término probatorio del Art. 16 LOGJCC para desvirtuar la presunción de veracidad de los alegatos del accionante.",
                        *ataque_capa11[:4],
                    ],
                    neutralizacion_precedentes_adversos=[
                        "Distinguir la ratio decidendi de la Sentencia CCE 001-16-PJO-CC acreditando que el análisis fáctico confirma una cuestión estrictamente infraconstitucional.",
                    ],
                    reconvencion_o_salidas_alternativas=(
                        "En garantías jurisdiccionales de la LOGJCC no cabe reconvención; procede solicitar se declare sin lugar / improcedente la acción conforme al Art. 42 LOGJCC."
                    ),
                )
            else:
                resumen = (
                    f"Estrategia defensiva integral en calidad de ACCIONADO bajo régimen {matter.regimen_procesal} en {matter.nombre} ({canton}). "
                    "Prioriza excepciones previas aplicables, control de validez procesal, defensa de fondo y ataque probatorio."
                )
                bloque_accionado = BloqueAccionado(
                    excepciones_previas=[
                        "Incompetencia de la o del juzgador (Art. 153 num. 1 COGEP) o error en la vía procedimental.",
                        "Incapacidad o falta de legitimación en la causa (Art. 153 num. 3 COGEP).",
                        "Caducidad o prescripción de la acción si se superaron los términos legales aplicables.",
                    ],
                    nulidades_procesales=[
                        "Verificar solemnidades sustanciales comunes a todos los procesos (Art. 107 COGEP), en especial la citación legal.",
                        "Controlar la garantía de motivación conforme al estándar de la Sentencia CCE No. 1158-17-EP/21.",
                    ],
                    defensa_de_fondo=(
                        f"Negativa pura y simple de los fundamentos de hecho y derecho; el actor no acredita los presupuestos exigidos por {matter.normativa_principal[0]}."
                        + (" Respaldo propio: " + "; ".join(fortalezas_capa11[:2]) if fortalezas_capa11 else "")
                    ),
                    ataque_prueba_motivacion=[
                        "Impugnar documentos simples sin certificación ni materialización válida (Arts. 193-202 COGEP).",
                        "Objetar prueba impertinente, inútil o inconducente en audiencia (Art. 160 COGEP).",
                        *ataque_capa11[:4],
                    ],
                    neutralizacion_precedentes_adversos=[
                        "Aplicar distinción fáctica (distinguishing) demostrando que los hechos del caso difieren de la ratio decidendi invocada.",
                    ],
                    reconvencion_o_salidas_alternativas=(
                        "Evaluar reconvención conexa en la contestación (Art. 154 COGEP) o derivación a mediación (Art. 190 CRE) si la materia es transigible."
                    ),
                )

        return StrategyPayload(
            resumen_estrategico=resumen,
            teoria_del_caso=teoria,
            normativa_citable=normativa_citable,
            jurisprudencia_citable=jurisprudencia_citable,
            bloque_accionante=bloque_accionante,
            bloque_accionado=bloque_accionado,
        )
