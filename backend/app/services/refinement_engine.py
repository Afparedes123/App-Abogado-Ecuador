import json
import uuid
from datetime import datetime, timezone
from typing import List, Literal, Optional
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.domain.legal_catalog import LEGAL_MATTERS, LegalMatter, get_matter_or_default, resolve_matter_id
from app.schemas.strategy import (
    DerivacionMateria,
    PasoProcedimental,
    PosturaLitigio,
    RefinementItem,
    RefinementRequest,
    SeccionDestinoEstrategia,
    StrategyPayload,
    VerifiedLegalResearchBundle,
)
from app.services.gemini_client import generate_structured_with_gemini


class _GeminiRefinementOutput(BaseModel):
    tipo_detectado: Literal[
        "ESTRATEGICA",
        "PROBATORIA",
        "PROCEDIMENTAL",
        "SANCION_O_RESPONSABILIDAD",
        "DERIVACION_MATERIA",
    ]
    respuesta_juridica: str = Field(..., min_length=20)
    peso_probatorio_o_alcance: str = Field(default="")
    pasos_procedimentales: List[PasoProcedimental] = Field(default_factory=list)
    documentos_a_presentar: List[str] = Field(default_factory=list)
    derivacion_materia: DerivacionMateria = Field(default_factory=DerivacionMateria)
    elemento_defensa_incorporado: str = Field(default="")
    seccion_destino: SeccionDestinoEstrategia = "defensa_de_fondo"
    normas_citadas: List[str] = Field(default_factory=list)


class RefinementEngine:
    """Motor iterativo para preguntas probatorias, procedimentales, de sanción/derivación y afinamiento de defensa."""

    @property
    def settings(self):
        return get_settings()

    async def answer_and_refine(
        self,
        *,
        materia_id: str,
        canton: str,
        postura: PosturaLitigio,
        relato_hechos: str,
        problema_juridico: str,
        bundle: VerifiedLegalResearchBundle,
        estrategia_actual: StrategyPayload,
        refinamientos_previos: List[RefinementItem],
        request: RefinementRequest,
        telemetry: CaseTelemetry,
    ) -> RefinementItem:
        matter = get_matter_or_default(materia_id)

        if self.settings.use_live_llm:
            parsed, model_used = await self._call_gemini_refinement(
                matter=matter,
                canton=canton,
                postura=postura,
                relato_hechos=relato_hechos,
                problema_juridico=problema_juridico,
                bundle=bundle,
                estrategia_actual=estrategia_actual,
                refinamientos_previos=refinamientos_previos,
                request=request,
                telemetry=telemetry,
            )
            telemetry.provider_mode = "gemini_live"
            telemetry.model_used = model_used
        else:
            parsed = self._deterministic_refinement(
                matter=matter,
                canton=canton,
                postura=postura,
                relato_hechos=relato_hechos,
                request=request,
            )
            model_used = "deterministic_fallback"
            telemetry.provider_mode = "deterministic_fallback"
            telemetry.model_used = model_used

        derivacion = parsed.derivacion_materia
        if derivacion.materia_destino_id:
            resolved_dest = resolve_matter_id(derivacion.materia_destino_id)
            dest_matter = get_matter_or_default(resolved_dest)
            derivacion.materia_destino_id = dest_matter.id
            if not derivacion.materia_destino_nombre:
                derivacion.materia_destino_nombre = dest_matter.nombre

        return RefinementItem(
            id=str(uuid.uuid4())[:8],
            pregunta=request.pregunta.strip(),
            tipo_detectado=parsed.tipo_detectado,
            respuesta_juridica=parsed.respuesta_juridica,
            peso_probatorio_o_alcance=parsed.peso_probatorio_o_alcance,
            pasos_procedimentales=parsed.pasos_procedimentales,
            documentos_a_presentar=parsed.documentos_a_presentar,
            derivacion_materia=derivacion,
            elemento_defensa_incorporado=parsed.elemento_defensa_incorporado,
            seccion_destino=parsed.seccion_destino,
            incorporado_en_estrategia=request.incorporar_a_estrategia and bool(parsed.elemento_defensa_incorporado.strip()),
            normas_citadas=parsed.normas_citadas,
            model_used=model_used,
            created_at=datetime.now(timezone.utc).isoformat(),
        )

    async def _call_gemini_refinement(
        self,
        *,
        matter: LegalMatter,
        canton: str,
        postura: PosturaLitigio,
        relato_hechos: str,
        problema_juridico: str,
        bundle: VerifiedLegalResearchBundle,
        estrategia_actual: StrategyPayload,
        refinamientos_previos: List[RefinementItem],
        request: RefinementRequest,
        telemetry: CaseTelemetry,
    ) -> tuple[_GeminiRefinementOutput, str]:
        matters_catalog = [
            {"id": m.id, "nombre": m.nombre, "regimen": m.regimen_procesal}
            for m in LEGAL_MATTERS
        ]
        historial = [
            {"pregunta": r.pregunta, "elemento_incorporado": r.elemento_defensa_incorporado}
            for r in refinamientos_previos[-5:]
        ]

        allowed_sections = (
            "pretension_tecnica, medidas_cautelares_o_preventivas, mapa_riesgos_excepciones"
            if postura == "ACCIONANTE"
            else "defensa_de_fondo, ataque_prueba_motivacion, nulidades_procesales, excepciones_previas, reconvencion_o_salidas_alternativas"
        )

        system_instruction = (
            "Eres un abogado litigante senior de la República del Ecuador experto en práctica procesal y estrategia de audiencias. "
            "Respondes consultas de seguimiento sobre un dictamen ya emitido, evaluando peso probatorio, pasos procedimentales exactos, "
            "documentos requeridos y si alguna pretensión (ej. sanción disciplinaria al agente o indemnización de daños) debe tramitarse en otra materia y proceso distinto. "
            f"RÉGIMEN PROCESAL DEL CASO ACTUAL: {matter.regimen_procesal}. "
            f"PROHIBICIONES: {' | '.join(matter.prohibiciones_regimen)}. "
            "PROHIBIDO citar leyes derogadas o leyes extranjeras."
        )

        prompt = f"""
CONTEXTO DEL CASO EN LITIGIO:
- Materia actual: {matter.nombre} (id: {matter.id}, régimen: {matter.regimen_procesal})
- Postura del cliente: {postura}
- Cantón: {canton}
- Problema jurídico: {problema_juridico}
- Relato original: {relato_hechos}
- Estrategia actual (resumen y bloque): {json.dumps(estrategia_actual.model_dump(), ensure_ascii=False)[:4500]}
- Sentencias verificadas del caso: {json.dumps([s.numero_sentencia for s in (bundle.sentencias_favorables + bundle.sentencias_adversas_criticas)], ensure_ascii=False)}
- Historial previo de afinamiento: {json.dumps(historial, ensure_ascii=False)}
- Catálogo oficial de materias para derivación: {json.dumps(matters_catalog, ensure_ascii=False)}

PREGUNTA DEL ABOGADO (enfoque sugerido: {request.tipo_consulta}):
"{request.pregunta}"

INSTRUCCIONES OBLIGATORIAS:
1. Responde con rigor técnico ecuatoriano vigente, directo al caso concreto (citando artículos exactos del COIP/LOTTTSV/CRE/COGEP/COA/COESCOP según corresponda).
2. Si pregunta sobre **peso probatorio** (ej. testimonio del pasajero en audiencia contravencional): analiza las reglas específicas de valoración probatoria del régimen ({matter.regimen_procesal}: ej. Arts. 453, 455, 457, 501, 502, 5.3 y 5.4 COIP; contradicción con la entrevista previa del agente; estándar de duda razonable).
3. Si pregunta sobre **sanción al agente, funcionario o resarcimiento de gastos/daños**: evalúa honestamente si eso cabe dentro del MISMO proceso (ej. en impugnación expedita Art. 644 COIP el Juez de Tránsito solo resuelve la contravención y devolución vehicular, NO impone sanciones disciplinarias al agente ni indemnizaciones civiles de daños en esa misma audiencia, salvo compulsar copias si hubiera delito). En `derivacion_materia`, marca `requiere_otra_materia: true`, `puede_ventilarse_en_mismo_proceso: false`, indica el `materia_destino_id` exacto del catálogo (ej. `"administrativo"` para reclamo/queja disciplinaria ante entidad de tránsito bajo COESCOP/COA y acción de responsabilidad estatal Art. 11.9 CRE ante TDCA; o `"penal_vif"` si hay delito flagrante/abuso de autoridad Art. 294 COIP) y explica la vía exacta.
4. Si la pregunta es **procedimental** (ej. cómo solicitar la liberación/devolución del vehículo paso a paso y qué documentos presentar): llena `pasos_procedimentales` con pasos ordenados 1..N (acción concreta, autoridad o ventanilla exacta en {canton}/Ecuador, documentos requeridos en ese paso y fundamento legal) y `documentos_a_presentar` con la lista consolidada de documentos.
5. En `elemento_defensa_incorporado`, redacta un párrafo/argumento procesal listo para inyectar a la estrategia del dictamen actual (sin mezclar COGEP si el caso es COIP) y elige `seccion_destino` exclusivamente entre: {allowed_sections}.
6. Devuelve ÚNICAMENTE JSON válido con esta estructura:
{{
  "tipo_detectado": "ESTRATEGICA" | "PROBATORIA" | "PROCEDIMENTAL" | "SANCION_O_RESPONSABILIDAD" | "DERIVACION_MATERIA",
  "respuesta_juridica": "...",
  "peso_probatorio_o_alcance": "...",
  "pasos_procedimentales": [{{"paso": 1, "accion": "...", "autoridad_o_ventanilla": "...", "documentos_requeridos": ["..."], "fundamento_legal": "..."}}],
  "documentos_a_presentar": ["..."],
  "derivacion_materia": {{"requiere_otra_materia": false, "materia_destino_id": null, "materia_destino_nombre": null, "puede_ventilarse_en_mismo_proceso": true, "via_y_proceso_sugerido": "", "motivo": ""}},
  "elemento_defensa_incorporado": "...",
  "seccion_destino": "ataque_prueba_motivacion",
  "normas_citadas": ["..."]
}}
"""
        return await generate_structured_with_gemini(
            stage="capa_6_refinamiento",
            system_instruction=system_instruction,
            prompt=prompt,
            schema_cls=_GeminiRefinementOutput,
            preferred_model=self.settings.GEMINI_MODEL_FAST,
            telemetry=telemetry,
            temperature=0.15,
            allow_flash_quota_fallback=True,
        )

    def _deterministic_refinement(
        self,
        *,
        matter: LegalMatter,
        canton: str,
        postura: PosturaLitigio,
        relato_hechos: str,
        request: RefinementRequest,
    ) -> _GeminiRefinementOutput:
        q = request.pregunta.lower()
        default_section: SeccionDestinoEstrategia = (
            "pretension_tecnica" if postura == "ACCIONANTE" else "defensa_de_fondo"
        )

        # Caso 1: Pregunta probatoria (testimonio / entrevista / prueba en audiencia)
        if request.tipo_consulta == "PROBATORIA" or any(
            k in q for k in ("testimonio", "pasajero", "peso probatorio", "prueba", "entrevista", "testigo")
        ):
            return _GeminiRefinementOutput(
                tipo_detectado="PROBATORIA",
                respuesta_juridica=(
                    "En el procedimiento expedito contravencional (Art. 644 COIP), la prueba testimonial practicada en audiencia única "
                    "bajo juramento e inmediación (Arts. 501 y 502 COIP) tiene valor probatorio pleno para acreditar hechos percibidos "
                    "directamente por el testigo. Al declarar el pasajero que no existió pago de tarifa ni retribución alguna y que los "
                    "aportes fueron exclusivamente para diésel y peaje pagados a terceros, su testimonio no solo goza de credibilidad "
                    "intrínseca sino que concuerda con la entrevista previa levantada por el propio agente, destruyendo el nexo causal (Art. 455 COIP) "
                    "y consolidando la duda razonable y presunción de inocencia (Arts. 5.3 y 5.4 COIP; Art. 76.2 CRE)."
                ),
                peso_probatorio_o_alcance=(
                    "Valor probatorio decisivo cuando converge con prueba documental (facturas de combustible/peaje y estatuto de la fundación): "
                    "impide que el juzgador alcance certeza sobre el elemento normativo de 'contraprestación económica' (Art. 57 LOTTTSV)."
                ),
                pasos_procedimentales=[
                    PasoProcedimental(
                        paso=1,
                        accion="Anunciar al pasajero como testigo dentro del escrito de impugnación (término de 3 días) o hasta antes de la audiencia única del Art. 644 COIP, precisando su número de cédula y los hechos sobre los que declarará.",
                        autoridad_o_ventanilla=f"Unidad Judicial de Contravenciones de Tránsito ({canton})",
                        documentos_requeridos=["Escrito de impugnación y anuncio probatorio", "Copia de cédula del testigo", "Copia del parte policial donde consta su entrevista"],
                        fundamento_legal="Arts. 453, 501, 502 y 644 COIP",
                    ),
                    PasoProcedimental(
                        paso=2,
                        accion="Durante el interrogatorio en audiencia, contrastar su testimonio presencial con el parte informativo/entrevista del agente y exhibir las facturas de diésel y peajes.",
                        autoridad_o_ventanilla=f"Audiencia Única - Juez de Contravenciones ({canton})",
                        documentos_requeridos=["Facturas de combustible y comprobantes de peaje", "Certificación de la fundación sin fines de lucro"],
                        fundamento_legal="Arts. 5.3, 5.4, 454 y 455 COIP; Art. 76.2 y 76.7.h CRE",
                    ),
                ],
                documentos_a_presentar=[
                    "Nómina y copia de cédula del pasajero testigo",
                    "Parte policial / entrevista previa levantada por el agente",
                    "Facturas de combustible y recibos de peaje",
                ],
                elemento_defensa_incorporado=(
                    "Refuerzo Probatorio en Audiencia (Arts. 501-502 y 455 COIP): Anunciar e interrogar al pasajero entrevistado por el propio agente "
                    "para ratificar bajo juramento la inexistencia de tarifa o lucro y confirmar el pago directo de diésel y peaje, "
                    "destruyendo la hipótesis contravencional por falta de contraprestación económica (Art. 57 LOTTTSV) y aplicando duda a favor del procesado (Art. 5.3 COIP)."
                ),
                seccion_destino="ataque_prueba_motivacion" if postura == "ACCIONADO" else default_section,
                normas_citadas=["Arts. 5.3, 5.4, 453, 455, 501, 502 y 644 COIP", "Art. 57 LOTTTSV", "Art. 76.2 CRE"],
            )

        # Caso 2: Sanción al agente / gasto económico / derivación a otra materia
        if request.tipo_consulta in ("SANCION_O_RESPONSABILIDAD", "DERIVACION_MATERIA") or any(
            k in q for k in ("sancion", "sanción", "agente", "gasto", "daño", "perjuicio", "indemniz", "otra materia")
        ):
            return _GeminiRefinementOutput(
                tipo_detectado="SANCION_O_RESPONSABILIDAD",
                respuesta_juridica=(
                    "Dentro del procedimiento expedito de impugnación de contravención de tránsito (Art. 644 COIP), la competencia del Juez de Contravenciones "
                    "se limita a ratificar o revocar el estado de inocencia respecto a la citación y ordenar la devolución del vehículo retenido (y exoneración de valores cuando la retención fue ilegal). "
                    "NO es procedente imponer sanciones administrativas disciplinarias ni condenar al pago de daños y perjuicios contra el agente dentro de la misma audiencia contravencional. "
                    "Lo que SÍ puedes solicitar al Juez en la sentencia ratificatoria de inocencia es que oficie / compulse copias a la entidad de control (AMT/CTE) o a Fiscalía si existiera falsedad o abuso de autoridad, "
                    "y paralelamente iniciar la vía ADMINISTRATIVA disciplinaria y/o de responsabilidad patrimonial del Estado."
                ),
                peso_probatorio_o_alcance=(
                    "La sentencia ejecutoriada que ratifica tu inocencia y declara atípica la retención vehicular constituye prueba documental clave "
                    "para sustentar la queja disciplinaria (COESCOP / COA) y la reclamación de reparación por deficiente prestación de servicio público (Art. 11.9 CRE)."
                ),
                pasos_procedimentales=[
                    PasoProcedimental(
                        paso=1,
                        accion="En la audiencia del Art. 644 COIP, solicitar que conste en acta y sentencia que la detención/retención careció de sustento típico al existir entrevista previa favorable ignorada por el agente, pidiendo se oficie al órgano de control interno.",
                        autoridad_o_ventanilla=f"Juez de Contravenciones de Tránsito ({canton})",
                        documentos_requeridos=["Audio/acta de audiencia", "Sentencia ratificatoria de inocencia"],
                        fundamento_legal="Art. 644 COIP; Art. 76.7.l CRE; Sentencia CCE 106-20-IN/24",
                    ),
                    PasoProcedimental(
                        paso=2,
                        accion="Con la sentencia ejecutoriada, presentar queja/denuncia administrativa disciplinaria contra el agente ante Asuntos Internos / Dirección de Talento Humano (AMT/CTE) y/o reclamo administrativo de responsabilidad estatal (COA) o acción ante el TDCA.",
                        autoridad_o_ventanilla=f"AMT / CTE ({canton}) y Tribunal Distrital de lo Contencioso Administrativo",
                        documentos_requeridos=["Copia certificada de sentencia absolutoria", "Facturas de gastos causados (grúa/garaje/transporte alternativo)", "Parte policial y boleta"],
                        fundamento_legal="Art. 11 num. 9 y Art. 233 CRE; Código Orgánico Administrativo (COA); COESCOP; Art. 326 COGEP",
                    ),
                ],
                documentos_a_presentar=[
                    "Copia certificada de la sentencia ratificatoria de inocencia (Art. 644 COIP)",
                    "Comprobantes de gastos económicos sufridos (garaje, grúa, movilización)",
                    "Copia de la boleta de citación, parte policial y hoja de ingreso/egreso del patio de retención",
                ],
                derivacion_materia=DerivacionMateria(
                    requiere_otra_materia=True,
                    materia_destino_id="administrativo",
                    materia_destino_nombre="Administrativo y Contencioso Administrativo",
                    puede_ventilarse_en_mismo_proceso=False,
                    via_y_proceso_sugerido="Procedimiento Disciplinario Interno (COESCOP/COA) ante AMT/CTE + Reclamo Administrativo de Responsabilidad Patrimonial del Estado (COA) o Acción Subjetiva/Reparación ante el TDCA (Art. 326 COGEP).",
                    motivo="El Juez de Tránsito en audiencia expedita del Art. 644 COIP carece de competencia para imponer sanciones disciplinarias al agente o liquidar indemnizaciones por daños y tiempo perdido; debe ventilarse por vía Administrativa / Contencioso Administrativa una vez obtenida la sentencia de inocencia.",
                ),
                elemento_defensa_incorporado=(
                    "Solicitud Accesoria en Sentencia y Reserva de Acciones (Art. 11.9 CRE / Sentencia 106-20-IN/24): Solicitar al Juez de Contravenciones que, "
                    "al ratificar la inocencia por atipicidad manifiesta (entrevista ignorada en el parte), disponga oficiar a la unidad de control disciplinario de la institución de tránsito "
                    "y deje a salvo el derecho de reclamar en sede Administrativa / Contencioso Administrativa los gastos ocasionados por la retención arbitraria."
                ),
                seccion_destino="reconvencion_o_salidas_alternativas" if postura == "ACCIONADO" else default_section,
                normas_citadas=["Art. 11 num. 9 y Art. 233 CRE", "COA", "COESCOP", "Art. 644 COIP", "Sentencia CCE 106-20-IN/24"],
            )

        # Caso 3: Pregunta procedimental (liberación / devolución del vehículo paso a paso y documentos)
        return _GeminiRefinementOutput(
            tipo_detectado="PROCEDIMENTAL",
            respuesta_juridica=(
                f"La liberación de un vehículo retenido bajo el Art. 386 COIP debe tramitarse de forma inmediata ante el Juez de Contravenciones de Tránsito de {canton} "
                "dentro del procedimiento expedito de impugnación (Art. 644 COIP, presentado dentro de los 3 días hábiles desde la citación). "
                "Invocando la Sentencia CCE 106-20-IN/24 (proporcionalidad y legalidad de la retención) y la atipicidad manifiesta acreditada por la entrevista del pasajero, "
                "se debe pedir la devolución inmediata del automotor en la misma resolución de audiencia y la emisión del oficio dirigido al Centro de Retención Vehicular (CRV / AMT / CTE)."
            ),
            peso_probatorio_o_alcance=(
                "La orden judicial expresa en sentencia o auto motivado es el único título habilitante para que el patio de retención vehicular "
                "entregue el vehículo sin exigir el cumplimiento de los 7 días de retención punitiva."
            ),
            pasos_procedimentales=[
                PasoProcedimental(
                    paso=1,
                    accion="Presentar el escrito de impugnación de la boleta dentro del término perentorio de 3 días (Art. 644 COIP), solicitando expresamente audiencia oral urgente y medida de devolución del vehículo por atipicidad manifiesta.",
                    autoridad_o_ventanilla=f"Ventanilla de Sorteos - Unidad Judicial de Contravenciones de Tránsito ({canton})",
                    documentos_requeridos=["Escrito de impugnación firmado por abogado", "Original/copia de boleta de citación", "Copia de matrícula y cédula del propietario"],
                    fundamento_legal="Art. 644 COIP; Sentencia CCE 106-20-IN/24",
                ),
                PasoProcedimental(
                    paso=2,
                    accion="Comparecer a la audiencia única, evacuar testimonio del pasajero y comprobantes de diésel/peaje; tras obtener resolución oral ratificando la inocencia, solicitar en el mismo acto que se gire el oficio de liberación vehicular.",
                    autoridad_o_ventanilla=f"Sala de Audiencias - Juez de Contravenciones ({canton})",
                    documentos_requeridos=["Comprobantes de combustible/peaje", "Estatuto o certificado de la fundación", "Autorización de comparecencia"],
                    fundamento_legal="Arts. 25, 386 y 644 COIP; Art. 76.2 CRE",
                ),
                PasoProcedimental(
                    paso=3,
                    accion="Retirar el oficio judicial de devolución y copia certificada de la sentencia/acta en la Judicatura.",
                    autoridad_o_ventanilla=f"Secretaría de la Unidad Judicial de Tránsito ({canton})",
                    documentos_requeridos=["Cédula de ciudadanía del propietario o poder especial", "Credencial del abogado"],
                    fundamento_legal="Art. 644 COIP",
                ),
                PasoProcedimental(
                    paso=4,
                    accion="Entregar el oficio judicial y documentación del automotor en el Centro de Retención Vehicular (AMT / CTE) para retirar la furgoneta, dejando constancia de exoneración/reclamo si pretendieran cobrar garaje tras declararse la inocencia.",
                    autoridad_o_ventanilla=f"Centro de Retención Vehicular (CRV - AMT / CTE {canton})",
                    documentos_requeridos=["Oficio judicial original de liberación", "Copia certificada de la sentencia/resolución", "Matrícula original vigente", "Cédula y licencia vigente del propietario/conductor autorizado", "Hoja de inventario de ingreso al patio"],
                    fundamento_legal="Art. 644 COIP; Sentencia CCE 106-20-IN/24; Ordenanza / Reglamento CRV",
                ),
            ],
            documentos_a_presentar=[
                "Escrito de impugnación dentro de los 3 días (Art. 644 COIP)",
                "Matrícula original vigente del vehículo y revisión técnica",
                "Cédula de ciudadanía del propietario (o poder notarial si retira un tercero)",
                "Licencia de conducir vigente de quien retira el vehículo",
                "Boleta de citación e inventario de ingreso al Centro de Retención Vehicular",
                "Oficio judicial de liberación + copia certificada de la resolución de inocencia",
            ],
            elemento_defensa_incorporado=(
                "Petición Procedimental de Liberación Inmediata (Art. 644 COIP / Sentencia CCE 106-20-IN/24): Solicitar al Juez de Contravenciones que, "
                "al declarar la atipicidad y ratificar la inocencia, ordene en la misma audiencia la emisión inmediata del oficio de liberación al Centro de Retención Vehicular "
                "dejando sin efecto la retención de 7 días y exonerando de valores derivados de una retención sin sustento típico."
            ),
            seccion_destino="nulidades_procesales" if postura == "ACCIONADO" else default_section,
            normas_citadas=["Art. 386 y Art. 644 COIP", "Sentencia CCE 106-20-IN/24"],
        )


def apply_refinement_to_strategy(
    strategy: StrategyPayload,
    item: RefinementItem,
) -> StrategyPayload:
    """Incorpora el argumento validado del refinamiento dentro de la sección correspondiente de la estrategia."""
    text = item.elemento_defensa_incorporado.strip()
    if not text:
        return strategy

    updated = strategy.model_copy(deep=True)
    target = item.seccion_destino

    if updated.bloque_accionado is not None:
        bd = updated.bloque_accionado
        if target == "defensa_de_fondo":
            if text not in bd.defensa_de_fondo:
                bd.defensa_de_fondo = f"{bd.defensa_de_fondo}\n\n[Elemento Afinado]: {text}"
        elif target == "ataque_prueba_motivacion":
            if text not in bd.ataque_prueba_motivacion:
                bd.ataque_prueba_motivacion.append(text)
        elif target == "nulidades_procesales":
            if text not in bd.nulidades_procesales:
                bd.nulidades_procesales.append(text)
        elif target == "excepciones_previas":
            if text not in bd.excepciones_previas:
                bd.excepciones_previas.append(text)
        elif target == "reconvencion_o_salidas_alternativas":
            if text not in bd.reconvencion_o_salidas_alternativas:
                bd.reconvencion_o_salidas_alternativas = (
                    f"{bd.reconvencion_o_salidas_alternativas}\n\n[Elemento Afinado]: {text}"
                )
        else:
            if text not in bd.ataque_prueba_motivacion:
                bd.ataque_prueba_motivacion.append(text)

    elif updated.bloque_accionante is not None:
        ba = updated.bloque_accionante
        if target == "pretension_tecnica":
            if text not in ba.pretension_tecnica:
                ba.pretension_tecnica = f"{ba.pretension_tecnica}\n\n[Elemento Afinado]: {text}"
        elif target == "medidas_cautelares_o_preventivas":
            if text not in ba.medidas_cautelares_o_preventivas:
                ba.medidas_cautelares_o_preventivas.append(text)
        else:
            if text not in ba.mapa_riesgos_excepciones:
                ba.mapa_riesgos_excepciones.append(text)

    return updated
