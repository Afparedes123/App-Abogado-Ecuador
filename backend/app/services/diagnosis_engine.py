from datetime import date, datetime, timedelta
import re
from typing import List, Optional, Tuple

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.domain.legal_catalog import LEGAL_MATTERS, LegalMatter, get_matter_or_default
from app.schemas.diagnosis import (
    AuditoriaTrampasProcesales,
    ComputoPlazoProcesal,
    ConflictoViaAnalisis,
    DiagnosisPayload,
    DiagnosisRequest,
    HechoRelevante,
    LitisconsorcioAnalisis,
    ProcedibilidadAnalisis,
)
from app.services.gemini_client import generate_structured_with_gemini

_SPANISH_MONTHS = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "setiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}

_PUBLIC_ENTITY_MARKERS = (
    "ministerio",
    "municipio",
    "gad",
    "alcaldía",
    "alcaldia",
    "prefectura",
    "iess",
    "sri",
    "hospital público",
    "hospital publico",
    "entidad pública",
    "entidad publica",
    "institución pública",
    "institucion publica",
    "servidor público",
    "servidor publico",
    "funcionaria pública",
    "funcionario público",
    "sumario administrativo",
    "contraloría",
    "contraloria",
    "superintendencia",
    "senescyt",
    "losep",
    "amt",
    "cte",
    "ant ",
    "policía",
    "policia",
    "gobierno autónomo",
    "estado ecuatoriano",
)

_SUCCESSION_OR_NULLITY_MARKERS = (
    "hereder",
    "sucesi",
    "posesión efectiva",
    "posesion efectiva",
    "petición de herencia",
    "peticion de herencia",
    "testament",
    "escritura pública",
    "escritura publica",
    "compraventa",
    "tercero comprador",
    "comprador",
    "copropiet",
    "masa hereditaria",
    "bien sucesorio",
    "inmueble",
    "poder falso",
    "poder falsificado",
)


def _extract_reference_date_and_elapsed(
    text: str,
    today: date,
) -> Tuple[Optional[date], Optional[int], str]:
    """Extrae fecha del acto/notificación o días transcurridos expresados en relato/fechas_clave."""
    combined = (text or "").strip()
    if not combined:
        return None, None, ""

    # 1. Duración relativa explícita: "95 días después", "hace 95 días", "han transcurrido 3 años", etc.
    m_rel_days = re.search(
        r"(?:hace|transcurrido[s]?|pasado[s]?|luego\s+de|despu[eé]s\s+de)?\s*\b(\d{1,4})\s+d[ií]as(?:\s+(?:despu[eé]s|h[aá]biles|calendario|atrás|atras|corridos))?\b",
        combined,
        re.IGNORECASE,
    )
    if m_rel_days:
        num_days = int(m_rel_days.group(1))
        # Evitar confundir el texto legal "término de 3 días" o "90 días de ley" con el tiempo ya transcurrido
        snippet = combined[max(0, m_rel_days.start() - 35) : min(len(combined), m_rel_days.end() + 25)].lower()
        is_elapsed_phrase = any(
            k in snippet
            for k in ("hace ", "después", "despues", "transcurr", "pasado", "luego de", "hoy son", "ya han")
        )
        if is_elapsed_phrase and 0 <= num_days <= 20000:
            est_date = today - timedelta(days=num_days)
            return est_date, num_days, f"{est_date.isoformat()} (calculada por referencia '{m_rel_days.group(0).strip()}')"

    m_rel_months = re.search(
        r"(?:hace|despu[eé]s\s+de|transcurridos)\s+(\d{1,3})\s+mes(?:es)?\b",
        combined,
        re.IGNORECASE,
    )
    if m_rel_months:
        num_days = int(m_rel_months.group(1)) * 30
        est_date = today - timedelta(days=num_days)
        return est_date, num_days, f"{est_date.isoformat()} (aprox. por '{m_rel_months.group(0).strip()}')"

    m_rel_years = re.search(
        r"(?:hace|despu[eé]s\s+de|transcurridos)\s+(\d{1,2})\s+a[nñ]os?\b",
        combined,
        re.IGNORECASE,
    )
    if m_rel_years:
        num_days = int(m_rel_years.group(1)) * 365
        est_date = today - timedelta(days=num_days)
        return est_date, num_days, f"{est_date.isoformat()} (aprox. por '{m_rel_years.group(0).strip()}')"

    # 2. Fechas absolutas: YYYY-MM-DD, DD/MM/YYYY, DD de <mes> de YYYY
    candidates: List[Tuple[date, str]] = []
    for m in re.finditer(r"\b(\d{4})-(\d{2})-(\d{2})\b", combined):
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if date(1980, 1, 1) <= d <= today + timedelta(days=30):
                candidates.append((d, m.group(0)))
        except ValueError:
            pass

    for m in re.finditer(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b", combined):
        try:
            d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            if date(1980, 1, 1) <= d <= today + timedelta(days=30):
                candidates.append((d, m.group(0)))
        except ValueError:
            pass

    for m in re.finditer(
        r"\b(\d{1,2})\s+de\s+([a-záéíóúñ]+)\s+(?:de|del)\s+(\d{4})\b",
        combined,
        re.IGNORECASE,
    ):
        month_num = _SPANISH_MONTHS.get(m.group(2).lower())
        if month_num:
            try:
                d = date(int(m.group(3)), month_num, int(m.group(1)))
                if date(1980, 1, 1) <= d <= today + timedelta(days=30):
                    candidates.append((d, m.group(0)))
            except ValueError:
                pass

    if candidates:
        # Priorizar fechas más recientes que no estén en el futuro lejano
        past_or_today = [c for c in candidates if c[0] <= today]
        chosen_date, raw_lbl = max(past_or_today, key=lambda x: x[0]) if past_or_today else candidates[0]
        return chosen_date, max(0, (today - chosen_date).days), f"{chosen_date.isoformat()} (texto: '{raw_lbl}')"

    return None, None, ""


_PUBLIC_ENTITY_REGEX = re.compile(
    r"(?:\b(?:ministerio|municipio|gad|gads|alcald[ií]a|prefectura|iess|sri|amt|cte|ant|losep|contralor[ií]a|superintendencia|senescyt)\b"
    r"|hospital\s+p[úu]blico|entidad\s+p[úu]blica|instituci[oó]n\s+p[úu]blica|servidor(?:a)?\s+p[úu]blico|funcionari[oa]\s+p[úu]blic[oa]"
    r"|sumario\s+administrativo|gobierno\s+aut[óo]nomo|estado\s+ecuatoriano)",
    re.IGNORECASE,
)


def _is_public_sector_involved(low_text: str, matter: LegalMatter) -> bool:
    if matter.regimen_procesal == "COIP":
        return False
    if matter.id == "administrativo":
        return True
    return bool(_PUBLIC_ENTITY_REGEX.search(low_text or ""))


def analyze_procedural_traps(
    request: DiagnosisRequest,
    matter: LegalMatter,
    dossier_summary: str = "",
    *,
    today_override: Optional[date] = None,
) -> AuditoriaTrampasProcesales:
    """Radar determinista de trampas procesales ecuatorianas (vía, caducidad, litisconsorcio, PGE y prejudicialidad)."""
    today = today_override or datetime.now().date()
    full_text = f"{request.fechas_clave or ''} \n {request.relato_hechos or ''} \n {dossier_summary or ''}"
    low = full_text.lower()

    ref_date, dias_transcurridos, ref_label = _extract_reference_date_and_elapsed(
        f"{request.fechas_clave} . {request.relato_hechos} . {dossier_summary[:3000]}",
        today,
    )

    is_public_entity = _is_public_sector_involved(low, matter)
    has_constitutional_violation = any(
        tok in low
        for tok in (
            "derecho a la defensa",
            "debido proceso",
            "indefensi",
            "sin notificaci",
            "falta de notificaci",
            "sumario sin",
            "sin pruebas",
            "sin orden judicial",
            "vulneraci",
            "discriminaci",
            "motivaci",
            "intimidad",
            "celular",
        )
    )
    has_mera_legalidad_signals = any(
        tok in low
        for tok in (
            "multa contractual",
            "incumplimiento de contrato",
            "glosa tributaria",
            "devolución de impuesto",
            "liquidación de haberes",
            "reliquidación de pensión",
            "cobro de factura",
            "deuda comercial",
            "licitación",
        )
    )
    has_succession_or_nullity = any(tok in low for tok in _SUCCESSION_OR_NULLITY_MARKERS)
    has_penal_fraud_signals = any(
        tok in low
        for tok in (
            "falsific",
            "documento falso",
            "poder falso",
            "suplant",
            "uso doloso",
            "estafa",
            "fraude",
            "usurpaci",
        )
    )
    has_spouse_or_coprop = any(
        tok in low for tok in ("cónyuge", "conyuge", "sociedad conyugal", "gananciales", "copropiet")
    )
    has_mediation_context = any(
        tok in low for tok in ("contrato", "alimentos", "arriendo", "herenc", "deuda", "partición", "particion")
    )

    # --- 1. Conflicto de vías y subsidiariedad (Art. 42.1 y 42.4 LOGJCC + separación COIP/COGEP/COA) ---
    existe_conflicto_via = False
    via_idonea = True
    via_recomendada = matter.vias_procedimentales[0]
    riesgo_via = "Sin conflicto aparente de vías bajo la selección actual; sostener argumentación estricta dentro del régimen procesal."

    if matter.id == "administrativo":
        if (dias_transcurridos is not None and dias_transcurridos > 90) or (
            has_constitutional_violation and ("destitu" in low or "sumario" in low or "indefensi" in low or "sin notific" in low)
        ):
            existe_conflicto_via = True
            via_idonea = False if (dias_transcurridos is not None and dias_transcurridos > 90) else True
            via_recomendada = (
                "Acción de Protección (Art. 88 CRE / Art. 40 LOGJCC) ante Juez Constitucional de primer nivel"
                if (dias_transcurridos is not None and dias_transcurridos > 90)
                else "Acción Contencioso Administrativa Subjetiva (Art. 306 COGEP) o Acción de Protección si hay violación directa a defensa/motivación"
            )
            cad_msg = (
                f"Han transcurrido {dias_transcurridos} días (> 90 días término del Art. 306 num. 1 COGEP), por lo que la acción subjetiva "
                "contencioso-administrativa ordinaria estaría CADUCADA. "
                if (dias_transcurridos is not None and dias_transcurridos > 90)
                else ""
            )
            riesgo_via = (
                f"{cad_msg}TRAMPA PROCESAL CRÍTICA (Art. 42 num. 1 y 4 LOGJCC y Sentencia CCE 001-16-PJO-CC): si se plantea Acción de Protección, "
                "la entidad accionada y la PGE alegarán que el sumario administrativo o destitución constituye mera legalidad impugnable ante el TDCA "
                "(no pudiendo usarse la vía constitucional para revivir términos caducados del Art. 306 COGEP). Blindaje: demostrar vulneración "
                "directa e inmediata del derecho a la defensa y debido proceso (Art. 76.7 lit. a, b, c, h, l CRE) por falta de notificación de pruebas de cargo."
            )
    elif matter.id == "constitucional":
        if has_mera_legalidad_signals and not has_constitutional_violation:
            existe_conflicto_via = True
            via_idonea = False
            via_recomendada = "Vía Ordinaria Contencioso Administrativa / Civil / Laboral según corresponda (COGEP / COA / CT)"
            riesgo_via = (
                "ALERTA DE INADMISIÓN / IMPROCEDENCIA (Art. 42 num. 1 y 4 LOGJCC; Sentencia CCE 001-16-PJO-CC): los hechos reflejan "
                "controversia patrimonial, contractual o de mera legalidad. Si no se acredita violación directa de un derecho constitucional ni "
                "ineficacia de la vía ordinaria, la Acción de Protección será declarada improcedente en sentencia."
            )
        else:
            riesgo_via = (
                "Vigilar el filtro estricto del Art. 42 num. 1 y 4 LOGJCC: estructurar el núcleo constitucional (derechos fundamentales vulnerados) "
                "para evitar que el juez remita el conflicto a vía ordinaria contencioso-administrativa o laboral."
            )
    elif matter.id == "civil_sucesiones" and has_penal_fraud_signals:
        existe_conflicto_via = True
        via_recomendada = (
            "Doble vía coordinada: (1) Demanda Civil Ordinaria de Petición de Herencia y Nulidad Absoluta de Escritura (Arts. 1287, 1698 CC; Art. 289 COGEP) "
            "+ (2) Denuncia Penal ante Fiscalía por falsificación/uso doloso de documento público (Arts. 327-328, 421, 430 COIP)"
        )
        riesgo_via = (
            "TRAMPA DE VÍAS CIVIL-PENAL: el juez civil (COGEP) NO impone penas privativas de libertad por falsificación ni ordena actos investigativos fiscales, "
            "y la Fiscalía (COIP) tampoco anula por sí sola títulos inscritos en el Registro de la Propiedad sin reparación integral o sentencia civil. "
            "Se requiere coordinar la demanda civil de nulidad/petición de herencia (inscribiendo demanda conforme al Art. 146 COGEP) con la denuncia penal y pericia documentológica."
        )
    elif matter.id == "transito":
        if "celular" in low or "sin orden judicial" in low or "intimidad" in low:
            existe_conflicto_via = True
            via_recomendada = (
                "Impugnación Contravencional Expedita (Art. 644 COIP) con exclusión probatoria constitucional (Art. 76.4 CRE / Art. 454.6 COIP) "
                "y eventual queja disciplinaria/administrativa separada (COESCOP)"
            )
            riesgo_via = (
                "RIESGO DE MEZCLA DE REGÍMENES: las nulidades constitucionales por revisión/toma de fotos al celular sin orden judicial se plantean DENTRO "
                "de la audiencia única del Art. 644 COIP vía exclusión de prueba ilícita (Art. 76.4 CRE, Art. 66.20-21 CRE, Arts. 454.6 y 476 COIP). "
                "No mezclar artículos del COGEP (142, 153, 154) ni pretender indemnizaciones civiles dentro de la audiencia expedita."
            )

    # --- 2. Cómputo expreso de caducidad y prescripción (usando fecha del sistema) ---
    plazo_str = "Según régimen legal aplicable (COGEP / Código Civil / COIP / CT)."
    estado_op = "INDETERMINADO_SIN_FECHA"
    detalle_plazo = (
        f"Fecha actual de cómputo del sistema: {today.isoformat()}. "
        "No consta fecha exacta del acto o notificación en el relato/documentos para efectuar cálculo matemático de días."
    )

    if matter.id == "transito" and "accidente" not in low or (matter.id == "transito" and ("boleta" in low or "citación" in low or "citacion" in low or "386" in low or "644" in low)):
        plazo_str = "3 días término (hábiles) desde la citación o notificación para impugnar contravención de tránsito (Art. 644 COIP)."
        if dias_transcurridos is not None:
            if dias_transcurridos <= 2:
                estado_op = "CRITICO_INMINENTE"
                detalle_plazo = (
                    f"Hoy ({today.isoformat()}) han transcurrido aprox. {dias_transcurridos} día(s) desde {ref_label}. "
                    "VENCIMIENTO INMINENTE DEL TÉRMINO FATAL DE 3 DÍAS HÁBILES (Art. 644 COIP): debe presentarse hoy mismo la impugnación ante la Unidad Judicial de Tránsito."
                )
            elif dias_transcurridos <= 4:
                estado_op = "ALERTA_PROXIMO_A_VENCER"
                detalle_plazo = (
                    f"Hoy ({today.isoformat()}) han transcurrido {dias_transcurridos} días calendario desde {ref_label}. "
                    "Verificar inmediatamente si hubo fin de semana/feriado para validar si sigue dentro de los 3 días HÁBILES del Art. 644 COIP; "
                    "si venció el término, la boleta queda en firme salvo acción por falta de notificación real."
                )
            else:
                estado_op = "POSIBLEMENTE_CADUCADO_O_PRESCRITO"
                detalle_plazo = (
                    f"Hoy ({today.isoformat()}) han transcurrido {dias_transcurridos} días desde {ref_label}, superando el término perentorio de 3 días del Art. 644 COIP. "
                    "Evaluar si existió omisión absoluta de citación o notificación válida para no quedar en indefensión."
                )
    elif matter.id == "administrativo":
        plazo_str = (
            "90 días término para acción subjetiva (Art. 306 num. 1 COGEP); 3 años en responsabilidad objetiva / lesividad (Art. 306 num. 2/6); "
            "5 años en materia contractual administrativa (Art. 306 num. 3 COGEP)."
        )
        if dias_transcurridos is not None:
            if dias_transcurridos > 90:
                estado_op = "POSIBLEMENTE_CADUCADO_O_PRESCRITO"
                detalle_plazo = (
                    f"ALERTA DE CADUCIDAD CONTENCIOSA (cómputo al {today.isoformat()}): desde {ref_label} han transcurrido {dias_transcurridos} días "
                    "(excede los 90 días término del Art. 306 num. 1 COGEP para acción subjetiva de plena jurisdicción, salvo interrupción válida por recursos administrativos o feriados judiciales). "
                    "Si hubo violación directa a derechos constitucionales (defensa/motivación), evaluar Acción de Protección (Art. 88 CRE, sin caducidad)."
                )
            elif dias_transcurridos >= 70:
                estado_op = "CRITICO_INMINENTE"
                detalle_plazo = (
                    f"Hoy ({today.isoformat()}) han transcurrido {dias_transcurridos} días desde {ref_label}. "
                    "Restan menos de 20 días dentro de los 90 días término (Art. 306 num. 1 COGEP): radicar demanda urgente en TDCA."
                )
            else:
                estado_op = "EN_TERMINO"
                detalle_plazo = (
                    f"Hoy ({today.isoformat()}) han transcurrido {dias_transcurridos} días desde {ref_label}: la acción subjetiva de 90 días término (Art. 306 num. 1 COGEP) estaría EN TÉRMINO."
                )
    elif matter.id == "constitucional":
        plazo_str = "Acción de Protección: sin plazo de caducidad (Art. 88 CRE); Acción Extraordinaria de Protección: 20 días término (Art. 60 LOGJCC)."
        estado_op = "SIN_CADUCIDAD_CONSTITUCIONAL"
        extra_dias = f" Han transcurrido {dias_transcurridos} días desde {ref_label}." if dias_transcurridos is not None else ""
        detalle_plazo = (
            f"Fecha del sistema {today.isoformat()}.{extra_dias} La Acción de Protección no caduca por el paso del tiempo, pero una demora prolongada "
            "exige motivar con precisión la persistencia del daño y por qué la vía ordinaria es inadecuada o ineficaz (Sentencia 001-16-PJO-CC / 179-13-EP/20)."
        )
    elif matter.id == "laboral":
        plazo_str = "3 años prescripción de acciones laborales desde terminación de relación (Art. 635 CT); 30 días para visto bueno (Art. 636 CT)."
        if dias_transcurridos is not None:
            estado_op = "POSIBLEMENTE_CADUCADO_O_PRESCRITO" if dias_transcurridos > 1095 else ("ALERTA_PROXIMO_A_VENCER" if dias_transcurridos >= 950 else "EN_TERMINO")
            detalle_plazo = f"Al {today.isoformat()} han transcurrido {dias_transcurridos} días desde {ref_label} frente al límite de 3 años (1,095 días, Art. 635 CT)."
    elif matter.id == "civil_sucesiones":
        plazo_str = (
            "15 años prescripción extraordinaria y saneamiento de nulidad absoluta (Arts. 1699, 2411 CC); 10 años acciones ordinarias y petición de herencia "
            "frente a heredero putativo (Arts. 1292, 2415 CC); 4 años nulidad relativa; 10 días (ejecutivo/sumario niñez) o 30 días (ordinario) contestación COGEP."
        )
        if dias_transcurridos is not None:
            estado_op = "POSIBLEMENTE_CADUCADO_O_PRESCRITO" if dias_transcurridos > 5475 else "EN_TERMINO"
            detalle_plazo = (
                f"Al {today.isoformat()} han transcurrido {dias_transcurridos} días desde {ref_label}. "
                "Verificar si el comprador tercero opone prescripción de 4, 10 o 15 años (Arts. 1292, 1699, 2411, 2415 CC) o justo título de buena fe."
            )
    elif matter.id == "penal_vif":
        plazo_str = "Prescripción acción penal según máximo de pena del tipo (Art. 417 COIP; mínimo 5 años delitos, 3 meses contravenciones; imprescriptibles delitos graves)."
        if dias_transcurridos is not None:
            estado_op = "EN_TERMINO"
            detalle_plazo = f"Al {today.isoformat()} han transcurrido {dias_transcurridos} días desde {ref_label}. Verificar vigencia del Art. 417 COIP."

    # --- 3. Litisconsorcio necesario y terceros obligatorios (incluyendo Art. 6 LOPGE) ---
    terceros: List[str] = []
    req_litis = False
    riesgo_nulidad = (
        "No se advierte omisión crítica de terceros obligatorios; verificar legitimación activa y pasiva conforme al régimen aplicable."
    )

    if is_public_entity:
        req_litis = True
        terceros.append(
            "Procuraduría General del Estado (Art. 6 LOPGE: obligatoria notificación/citación al Procurador o Director Regional cuando interviene una entidad u organismo del sector público)"
        )
    if has_succession_or_nullity:
        req_litis = True
        if "comprador" in low or "tercero" in low or "vendi" in low or "escritura" in low or "compraventa" in low:
            terceros.append("Tercero comprador / adquirente actual del inmueble cuyo título o escritura se impugna (Litisconsorcio necesario pasivo, Art. 51 COGEP)")
        if "hereder" in low or "hermano" in low or "sucesi" in low or "masa" in low:
            terceros.append("Todos los coherederos declarados o conocidos dentro de la sucesión abierta (Art. 51 COGEP)")
        if "escritura" in low or "notar" in low or "poder" in low:
            terceros.append("Notario Público otorgante / Registrador de la Propiedad (citación o requerimiento registral en acción de nulidad de escritura pública e inscripción Art. 146 COGEP)")
    if has_spouse_or_coprop:
        req_litis = True
        terceros.append("Cónyuge / conviviente en unión de hecho cuando el bien forma parte de la sociedad conyugal o copropiedad (Art. 181 CC / Art. 51 COGEP)")

    if terceros:
        riesgo_nulidad = (
            "PELIGRO DE NULIDAD PROCESAL INSANABLE O SENTENCIA INEFICAZ: si se omite citar o notificar a los terceros obligatorios detectados "
            "(en especial la Procuraduría General del Estado bajo Art. 6 LOPGE, o el comprador tercero y todos los coherederos en litisconsorcio necesario "
            "pasivo del Art. 51 COGEP), el proceso puede anularse o declararse falta de legítimo contradictor."
        )

    # --- 4. Requisitos de procedibilidad y prejudicialidad ---
    req_previos: List[str] = []
    mediacion_msg = "No obligatoria en esta materia; evaluar solo si existen obligaciones civiles transigibles (Art. 190 CRE)."
    prejud_penal_civil = False
    agot_admin = False

    if has_penal_fraud_signals and matter.id == "civil_sucesiones":
        prejud_penal_civil = True
        req_previos.append(
            "Coordinar denuncia penal ante Fiscalía por falsificación/uso doloso de documento público (Arts. 327-328 COIP) con la acción civil de nulidad y petición de herencia."
        )
        req_previos.append(
            "Solicitar inscripción de la demanda en el Registro de la Propiedad (Art. 146 inc. 5 COGEP) para bloquear nuevas enajenaciones a terceros."
        )
        req_previos.append(
            "Incorporar posesión efectiva, partidas de defunción/nacimiento, certificado del Registro de la Propiedad actualizado y copia certificada de la escritura impugnada."
        )
    if matter.id in ("administrativo", "constitucional") and is_public_entity:
        if matter.id == "constitucional":
            agot_admin = False
            req_previos.append("Para Acción de Protección NO se exige agotar la vía administrativa (Art. 40 LOGJCC), pero sí declaración bajo juramento de no haber planteado otra garantía (Art. 10.6 LOGJCC).")
            mediacion_msg = "PROHIBIDO someter a mediación violaciones directas de derechos constitucionales (derechos irrenunciables)."
        else:
            req_previos.append("Verificar si existe recurso administrativo pendiente en sede del COA antes de acudir al TDCA y adjuntar el acto administrativo impugnado.")
    if matter.regimen_procesal == "COIP":
        mediacion_msg = "IMPROCEDENTE: en contravenciones o delitos de tránsito/penales de acción pública (COIP) no aplica mediación civil (Art. 190 CRE / Art. 663 COIP solo permite conciliación penal en casos taxativos)."
        if matter.id == "transito":
            req_previos.append("Adjuntar copia de la boleta de citación y acreditar fecha/hora exacta de notificación dentro del término fatal de 3 días (Art. 644 COIP).")
    elif has_mediation_context and matter.regimen_procesal == "COGEP":
        mediacion_msg = "Mediación recomendada/posible (Art. 190 CRE y Ley de Arbitraje y Mediación) en derechos transigibles para suspender temporalmente o resolver la controversia."

    detalle_proced = (
        " ".join(req_previos)
        if req_previos
        else f"Verificar requisitos de admisibilidad propios del régimen {matter.regimen_procesal} (documentos habilitantes Art. 143 COGEP o requisitos Art. 430/644 COIP)."
    )

    # --- Nivel de alerta global ---
    if estado_op in ("CRITICO_INMINENTE", "POSIBLEMENTE_CADUCADO_O_PRESCRITO") or (existe_conflicto_via and not via_idonea):
        nivel_alerta = "CRITICO"
    elif existe_conflicto_via or req_litis or prejud_penal_civil:
        nivel_alerta = "ALTO"
    elif estado_op == "ALERTA_PROXIMO_A_VENCER":
        nivel_alerta = "MEDIO"
    else:
        nivel_alerta = "BAJO"

    resumen_parts = [f"Nivel {nivel_alerta}."]
    if existe_conflicto_via:
        resumen_parts.append(f"Vía recomendada: {via_recomendada}.")
    if dias_transcurridos is not None:
        resumen_parts.append(f"Cómputo temporal ({estado_op}): {dias_transcurridos} días transcurridos al {today.isoformat()}.")
    if is_public_entity:
        resumen_parts.append("Contar obligatoriamente con la Procuraduría General del Estado (Art. 6 LOPGE).")
    if has_succession_or_nullity:
        resumen_parts.append("Integrar litisconsorcio necesario pasivo con comprador tercero y coherederos (Art. 51 COGEP).")

    return AuditoriaTrampasProcesales(
        conflicto_vias_y_subsidiariedad=ConflictoViaAnalisis(
            existe_conflicto_o_riesgo=existe_conflicto_via,
            via_seleccionada_es_idonea=via_idonea,
            via_correcta_recomendada=via_recomendada,
            riesgo_inadmision_o_improcedencia=riesgo_via,
        ),
        computo_caducidad_prescripcion=ComputoPlazoProcesal(
            fecha_referencia_actual=today.isoformat(),
            fecha_hecho_o_notificacion_detectada=ref_label or "No precisada en el relato",
            dias_transcurridos=dias_transcurridos,
            plazo_o_termino_legal_aplicable=plazo_str,
            estado_oportunidad=estado_op,
            detalle_calculo_y_advertencia=detalle_plazo,
        ),
        litisconsorcio_y_terceros_obligatorios=LitisconsorcioAnalisis(
            requiere_integracion_litisconsorcio=req_litis,
            debe_contar_con_pge=is_public_entity,
            terceros_obligatorios=terceros,
            riesgo_nulidad_procesal=riesgo_nulidad,
        ),
        procedibilidad_y_prejudicialidad=ProcedibilidadAnalisis(
            existe_prejudicialidad_penal_civil=prejud_penal_civil,
            requiere_agotamiento_via_administrativa=agot_admin,
            mediacion_obligatoria_o_recomendada=mediacion_msg,
            requisitos_previos_obligatorios=req_previos,
            detalle_procedibilidad=detalle_proced,
        ),
        nivel_alerta_trampas=nivel_alerta,
        resumen_ejecutivo_trampas=" ".join(resumen_parts),
    )


class GeminiStructuredGenerator:
    """Motor de Capa 3: extrae hechos cronológicos, problema jurídico, artículos clave y Radar de Trampas Procesales."""

    @property
    def settings(self):
        return get_settings()

    async def generate_diagnosis(
        self,
        request: DiagnosisRequest,
        telemetry: CaseTelemetry,
        dossier_summary: str = "",
    ) -> Tuple[DiagnosisPayload, str]:
        matter = get_matter_or_default(request.materia_id)
        baseline_traps = analyze_procedural_traps(request, matter, dossier_summary=dossier_summary)

        if self.settings.use_live_llm:
            # Prohibido capturar excepciones en silencio cuando GEMINI_API_KEY está configurada
            payload, model_used = await self._call_gemini(
                request,
                matter,
                telemetry,
                dossier_summary=dossier_summary,
                baseline_traps=baseline_traps,
            )
            payload = self._enforce_traps_integrity(payload, baseline_traps)
            from app.services.article_verifier import audit_and_clean_ecuador_procedural_text

            payload.problema_juridico_principal, _ = audit_and_clean_ecuador_procedural_text(
                payload.problema_juridico_principal
            )
            payload.articulos_clave = [
                audit_and_clean_ecuador_procedural_text(a)[0] for a in payload.articulos_clave
            ]
            telemetry.provider_mode = "gemini_live"
            telemetry.model_used = model_used
            return payload, f"gemini_live ({model_used})"

        payload = self._deterministic_fallback(
            request,
            matter,
            dossier_summary=dossier_summary,
            baseline_traps=baseline_traps,
        )
        telemetry.provider_mode = "deterministic_fallback"
        telemetry.model_used = "deterministic_fallback"
        return payload, "deterministic_fallback"

    def _enforce_traps_integrity(
        self,
        payload: DiagnosisPayload,
        baseline: AuditoriaTrampasProcesales,
    ) -> DiagnosisPayload:
        """Asegura fecha actual exacta, PGE (Art. 6 LOPGE) y alertas matemáticas en diagnóstico en vivo."""
        traps = payload.auditoria_trampas_procesales
        if not traps.computo_caducidad_prescripcion.fecha_referencia_actual:
            traps.computo_caducidad_prescripcion.fecha_referencia_actual = (
                baseline.computo_caducidad_prescripcion.fecha_referencia_actual
            )
        if (
            baseline.computo_caducidad_prescripcion.dias_transcurridos is not None
            and traps.computo_caducidad_prescripcion.dias_transcurridos is None
        ):
            traps.computo_caducidad_prescripcion.dias_transcurridos = (
                baseline.computo_caducidad_prescripcion.dias_transcurridos
            )
            traps.computo_caducidad_prescripcion.estado_oportunidad = (
                baseline.computo_caducidad_prescripcion.estado_oportunidad
            )
        if baseline.litisconsorcio_y_terceros_obligatorios.debe_contar_con_pge:
            traps.litisconsorcio_y_terceros_obligatorios.debe_contar_con_pge = True
            traps.litisconsorcio_y_terceros_obligatorios.requiere_integracion_litisconsorcio = True
            if not any("Procuradur" in t for t in traps.litisconsorcio_y_terceros_obligatorios.terceros_obligatorios):
                traps.litisconsorcio_y_terceros_obligatorios.terceros_obligatorios.extend(
                    baseline.litisconsorcio_y_terceros_obligatorios.terceros_obligatorios
                )
        if baseline.litisconsorcio_y_terceros_obligatorios.requiere_integracion_litisconsorcio:
            traps.litisconsorcio_y_terceros_obligatorios.requiere_integracion_litisconsorcio = True
        if not traps.resumen_ejecutivo_trampas:
            traps.resumen_ejecutivo_trampas = baseline.resumen_ejecutivo_trampas
            traps.nivel_alerta_trampas = baseline.nivel_alerta_trampas
        return payload

    async def _call_gemini(
        self,
        request: DiagnosisRequest,
        matter: LegalMatter,
        telemetry: CaseTelemetry,
        dossier_summary: str = "",
        baseline_traps: Optional[AuditoriaTrampasProcesales] = None,
    ) -> Tuple[DiagnosisPayload, str]:
        matters_summary = ", ".join([f"{m.id} ({m.nombre})" for m in LEGAL_MATTERS])
        today_str = datetime.now().date().isoformat()
        traps_hint = baseline_traps.model_dump_json() if baseline_traps else "{}"

        system_instruction = (
            f"FECHA ACTUAL DEL SISTEMA: {today_str}. "
            "Eres un Abogado Litigante de Casación y Experto en Derecho Constitucional de la República del Ecuador. "
            "Tu análisis debe ser quirúrgico, fácticamente profundo y detectar toda trampa procesal antes de litigar. "
            "PROHIBIDO usar frases genéricas, recortar el relato o mezclar regímenes procesales (jamás aplicar COGEP a contravenciones/delitos del COIP). "
            "PROHIBIDO citar leyes derogadas o legislación extranjera."
        )

        dossier_block = (
            f"\nEXPEDIENTE DOCUMENTAL VERIFICADO (CAPA 8 — HECHOS, ENTIDADES Y CONTRADICCIONES):\n{dossier_summary}\n"
            if dossier_summary.strip()
            else ""
        )

        from app.services.statute_guard import format_statute_anchors_for_prompt

        anchors_block = format_statute_anchors_for_prompt(
            f"{request.relato_hechos[:1200]} {request.fechas_clave}", matter.id
        )

        prompt = f"""
FECHA ACTUAL DEL SISTEMA PARA CÓMPUTO DE PLAZOS: {today_str}

Analiza el siguiente caso bajo la materia seleccionada: {matter.nombre} (id: {matter.id}).
RÉGIMEN PROCESAL OBLIGATORIO: {matter.regimen_procesal}
PROHIBICIONES DE RÉGIMEN: {" | ".join(matter.prohibiciones_regimen)}
Normativa permitida: {", ".join(matter.normativa_principal + matter.normativa_supletoria)}.
Vías procedimentales de esta materia: {", ".join(matter.vias_procedimentales)}.
Catálogo válido de materias: {matters_summary}.

{anchors_block}

DATOS COMPLETOS DEL CASO:
- Cantón: {request.canton}
- Fechas clave: {request.fechas_clave or "No especificadas"}
- Documentos disponibles: {request.documentos_disponibles or "No especificados"}
- Relato fáctico íntegro:
{request.relato_hechos}
{dossier_block}

PRE-CÁLCULO AUTOMÁTICO DE RADAR DE TRAMPAS PROCESALES (AUDITAR Y PROFUNDIZAR):
{traps_hint}

INSTRUCCIONES QUIRÚRGICAS OBLIGATORIAS:
1. Analiza CADA hecho específico del relato (fechas exactas, plazos transcurridos frente a {today_str}, quién pagó o firmó qué, qué tercero intervino, si hay entidad pública).
2. Completa obligatoriamente `auditoria_trampas_procesales` evaluando:
   a) **Conflicto de vías y subsidiariedad:** si procede vía ordinaria (COGEP/COA/COIP) vs Acción de Protección (Art. 42 num. 1 y 4 LOGJCC y Sentencia 001-16-PJO-CC) o coexistencia civil-penal.
   b) **Cómputo expreso de caducidad y prescripción:** calculado respecto a {today_str} (3 días hábiles Art. 644 COIP; 90 días / 3 años / 5 años Art. 306 COGEP; 3 años Art. 635 CT; 15 años Art. 2411 CC; 10/30 días contestación COGEP).
   c) **Litisconsorcio necesario y terceros obligatorios:** Procuraduría General del Estado (Art. 6 LOPGE) si interviene entidad pública, todos los coherederos, tercero comprador en nulidades/sucesiones o cónyuge (Art. 51 COGEP).
   d) **Requisitos de procedibilidad y prejudicialidad:** prejudicialidad penal-civil, agotamiento administrativo o mediación.
3. Redacta `problema_juridico_principal` en formato técnico interrogativo citando los artículos nucleares con incisos/numerales exactos y hechos específicos.
4. En `articulos_clave` lista ÚNICAMENTE artículos vigentes de Ecuador cuyo contenido literal coincida con la figura (PROHIBIDO citar Art. 14 COGEP para preclusión, Arts. 18-19 COFJ para celeridad, Art. 332 COGEP para medidas cautelares o figuras inexistentes como 'junta previa').
5. En `terminos_busqueda_normativa` y `terminos_busqueda_jurisprudencia` genera 2 a 3 consultas específicas.
6. Devuelve ÚNICAMENTE un JSON válido conforme al esquema `DiagnosisPayload` completo incluyendo `auditoria_trampas_procesales`.
"""
        return await generate_structured_with_gemini(
            stage="capa_3_diagnostico",
            system_instruction=system_instruction,
            prompt=prompt,
            schema_cls=DiagnosisPayload,
            preferred_model=self.settings.GEMINI_PRIMARY_MODEL,
            telemetry=telemetry,
            thinking_level=self.settings.GEMINI_THINKING_LEVEL,
            deep_reasoning=True,
            max_output_tokens=self.settings.GEMINI_MAX_OUTPUT_TOKENS,
        )

    def _deterministic_fallback(
        self,
        request: DiagnosisRequest,
        matter: LegalMatter,
        dossier_summary: str = "",
        baseline_traps: Optional[AuditoriaTrampasProcesales] = None,
    ) -> DiagnosisPayload:
        traps = baseline_traps or analyze_procedural_traps(
            request, matter, dossier_summary=dossier_summary
        )
        sentences = [
            s.strip()
            for s in re.split(r"(?<=[.!?])\s+|\n+", request.relato_hechos.strip())
            if len(s.strip()) > 10
        ]
        if not sentences:
            sentences = [request.relato_hechos.strip()]

        hechos = []
        for idx, sent in enumerate(sentences[:8], start=1):
            fecha_match = re.search(
                r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)\s+de\s+\d{4})\b",
                sent,
                re.IGNORECASE,
            )
            fecha_str = (
                fecha_match.group(0)
                if fecha_match
                else (request.fechas_clave if idx == 1 and request.fechas_clave else "Secuencia cronológica")
            )
            hechos.append(
                HechoRelevante(
                    orden=idx,
                    fecha_aproximada=fecha_str,
                    hecho=sent,
                    relevancia_juridica=f"Hecho relevante bajo régimen {matter.regimen_procesal} en materia {matter.nombre} ({request.canton}).",
                )
            )

        text_lower = f"{request.relato_hechos} {request.fechas_clave}".lower()
        best_matter = matter
        best_score = sum(1 for kw in matter.palabras_clave if kw in text_lower)
        for candidate in LEGAL_MATTERS:
            score = sum(1 for kw in candidate.palabras_clave if kw in text_lower)
            if score > best_score + 1:
                best_score = score
                best_matter = candidate

        # Detección de trampa de caducidad en administrativo (95 días -> sugerir constitucional si hay violación defensa)
        dias = traps.computo_caducidad_prescripcion.dias_transcurridos
        if (
            matter.id == "administrativo"
            and dias is not None
            and dias > 90
            and ("destitu" in text_lower or "sumario" in text_lower or "defensa" in text_lower or "notific" in text_lower)
        ):
            best_matter = get_matter_or_default("constitucional")

        materia_corresponde = best_matter.id == matter.id and traps.conflicto_vias_y_subsidiariedad.via_seleccionada_es_idonea
        materia_sugerida_id = None if materia_corresponde else best_matter.id
        justificacion = (
            f"Los hechos descritos se subsumen en {matter.nombre} bajo el régimen procesal {matter.regimen_procesal}."
            if materia_corresponde
            else (
                f"{traps.conflicto_vias_y_subsidiariedad.riesgo_inadmision_o_improcedencia} "
                f"Vía sugerida: {best_matter.nombre}."
            )
        )

        articulos_clave: List[str] = []
        terminos_norm: List[str] = []
        terminos_juris: List[str] = []
        via_sugerida = traps.conflicto_vias_y_subsidiariedad.via_correcta_recomendada or matter.vias_procedimentales[0]

        if matter.id == "transito" and any(
            kw in text_lower
            for kw in ("transporte comercial", "permiso de oper", "título habilitante", "furgoneta", "pasajero", "386", "lucro", "diésel", "peaje", "fundación", "celular", "retención", "retencion")
        ):
            articulos_clave = [
                "Art. 386 COIP",
                "Art. 57 LOTTTSV",
                "Art. 25 COIP",
                "Art. 644 COIP",
                "Art. 454.6 COIP",
                "Art. 66.20-21 y 76.4 CRE",
            ]
            terminos_norm = [
                '"Art. 386" COIP transporte "título habilitante"',
                '"Art. 57" LOTTTSV "transporte comercial"',
            ]
            terminos_juris = [
                '"Art. 386" COIP "transporte"',
                '"106-20-IN/24" retencion vehicular Corte Constitucional',
            ]
            if "celular" in text_lower or "foto" in text_lower or "orden judicial" in text_lower:
                problema = (
                    f"¿Debe ratificarse el estado de inocencia y ordenarse el levantamiento de retención vehicular dentro de la impugnación "
                    f"oportuna (Art. 644 COIP) en {request.canton}, al carecer de tipicidad bajo el Art. 386 COIP y adolecer de nulidad constitucional "
                    f"por obtención de fotografías del teléfono celular sin orden judicial previa (Arts. 66.20-21, 76.4 CRE y Art. 454.6 COIP)?"
                )
                subproblemas = [
                    "¿Carecen de eficacia probatoria las fotografías tomadas del celular del conductor sin autorización judicial previa (Art. 76.4 CRE, Art. 454.6 y 476 COIP)?",
                    "¿Resulta atípica la contravención del Art. 386 COIP cuando no existe contraprestación económica acreditada (Art. 57 LOTTTSV) y desproporcionada la retención vehicular?",
                ]
            else:
                problema = (
                    f"¿Existe tipicidad bajo el Art. 386 inciso tercero numeral 1 del COIP en concordancia con el Art. 57 de la LOTTTSV "
                    f"cuando en {request.canton} un vehículo particular traslada integrantes de una fundación sin fines de lucro aportando únicamente "
                    f"gastos operativos directos (combustible y peajes) sin contraprestación económica ni lucro para el propietario?"
                )
                subproblemas = [
                    "¿La reposición directa de gastos operativos configura 'contraprestación económica' bajo Art. 57 LOTTTSV o torna atípica la conducta (Art. 25 COIP)?",
                    "¿Cumple la boleta/parte policial con el estándar probatorio más allá de toda duda razonable (Arts. 5.3 y 5.4 COIP) y garantía de motivación (Art. 76.7.l CRE)?",
                ]
        elif matter.id in ("administrativo", "constitucional") and (
            "destitu" in text_lower or "sumario" in text_lower or "servidor" in text_lower
        ):
            articulos_clave = [
                "Art. 76 num. 7 CRE",
                "Art. 88 CRE",
                "Arts. 40 y 42 num. 1 y 4 LOGJCC",
                "Art. 306 num. 1 COGEP",
                "Art. 6 LOPGE",
            ]
            terminos_norm = [
                "Art. 306 COGEP caducidad 90 dias contencioso administrativo",
                "Art. 42 LOGJCC accion de proteccion derecho a la defensa sumario administrativo",
            ]
            terminos_juris = [
                "Sentencia CCE 001-16-PJO-CC mera legalidad accion de proteccion",
                "Sentencia 1158-17-EP/21 motivacion sumario administrativo",
            ]
            problema = (
                f"¿Configura una vulneración directa al derecho constitucional a la defensa y debido proceso (Art. 76.7 CRE) la destitución "
                f"de un servidor público mediante sumario administrativo sin notificación de pruebas de cargo en {request.canton}, haciendo "
                f"procedente la Acción de Protección (Art. 88 CRE / Art. 40 LOGJCC) pese a haber caducado los 90 días del Art. 306.1 COGEP, sin incurrir en causal de improcedencia del Art. 42 LOGJCC?"
            )
            subproblemas = [
                "¿Superó la causa el término de caducidad de 90 días para la acción subjetiva contencioso-administrativa (Art. 306 num. 1 COGEP)?",
                "¿Cómo superar la trampa de mera legalidad del Art. 42 num. 1 y 4 LOGJCC y asegurar la notificación obligatoria a la Procuraduría General del Estado (Art. 6 LOPGE)?",
            ]
        elif matter.id == "civil_sucesiones" and (
            "hereder" in text_lower or "sucesi" in text_lower or "poder" in text_lower or "falsific" in text_lower
        ):
            articulos_clave = [
                "Arts. 1287-1292 CC (Petición de herencia)",
                "Arts. 1698-1699 CC (Nulidad absoluta)",
                "Art. 51 COGEP (Litisconsorcio necesario)",
                "Art. 146 COGEP (Inscripción de demanda)",
                "Arts. 327-328 y 430 COIP (Falsificación / uso doloso)",
            ]
            terminos_norm = [
                "Art. 1698 Codigo Civil nulidad absoluta escritura poder falso",
                "Art. 1287 Codigo Civil peticion de herencia Ecuador",
            ]
            terminos_juris = [
                "litisconsorcio necesario comprador tercero nulidad escritura Corte Nacional Ecuador",
                "peticion de herencia nulidad escritura publica Ecuador",
            ]
            problema = (
                f"¿Proceden acumuladamente en vía ordinaria (Art. 289 COGEP) en {request.canton} la acción de petición de herencia (Art. 1287 CC) y la "
                f"nulidad absoluta de escritura pública de compraventa (Art. 1698 CC) por haberse enajenado un bien sucesorio con un poder presuntamente falsificado, "
                f"demandando en litisconsorcio necesario pasivo al hermano vendedor y al tercero comprador (Art. 51 COGEP) en coordinación con denuncia fiscal (Arts. 327-328 COIP)?"
            )
            subproblemas = [
                "¿Existe nulidad procesal insanable por falta de litisconsorcio necesario si no se cita conjuntamente al tercero comprador y a todos los coherederos?",
                "¿Cómo articular la prueba pericial grafológica/documentológica entre la denuncia penal (Art. 328 COIP) y el proceso civil de nulidad sin quedar paralizados por prejudicialidad?",
            ]
        else:
            problema = (
                f"¿Cómo debe resolverse en derecho ecuatoriano bajo el régimen {matter.regimen_procesal} ({matter.nombre}) "
                f"en el cantón {request.canton} la controversia derivada de: {sentences[0]}?"
            )
            subproblemas = [
                f"¿Es idónea la vía procedimental ({via_sugerida}) y la competencia en {request.canton}?",
                f"¿Qué estándar probatorio exige el régimen {matter.regimen_procesal} para acreditar los hechos controvertidos?",
            ]

        alertas = [traps.computo_caducidad_prescripcion.detalle_calculo_y_advertencia]
        if traps.conflicto_vias_y_subsidiariedad.existe_conflicto_o_riesgo:
            alertas.append(traps.conflicto_vias_y_subsidiariedad.riesgo_inadmision_o_improcedencia)
        if traps.litisconsorcio_y_terceros_obligatorios.requiere_integracion_litisconsorcio:
            alertas.append(traps.litisconsorcio_y_terceros_obligatorios.riesgo_nulidad_procesal)

        lagunas = []
        if not request.fechas_clave.strip():
            lagunas.append("No se precisaron fechas y horas exactas del acto, boleta o notificación para validar con exactitud el cómputo de término/plazo.")
        if not request.documentos_disponibles.strip():
            if matter.regimen_procesal == "COIP":
                lagunas.append(
                    "Recabar copia íntegra de la boleta de citación, parte policial/informativo, entrevista del testigo, matrícula vehicular y soportes de exclusión probatoria (Arts. 453-455 COIP)."
                )
            else:
                lagunas.append("Recabar documentos habilitantes (certificados registrales, acto impugnado, expediente íntegro y medios probatorios del Art. 143 COGEP / Art. 10.8 LOGJCC).")
        else:
            lagunas.append(f"Verificar cadena de custodia, certificación o incorporación procesal válida de: {request.documentos_disponibles}.")

        if dossier_summary.strip():
            subproblemas.append(
                "¿Qué impacto probatorio y contradictorio generan los documentos incorporados en la Bóveda Documental (Capa 8)?"
            )
            justificacion = f"{justificacion} Además, se integró el expediente documental verificado:\n{dossier_summary[:600]}"

        return DiagnosisPayload(
            hechos_relevantes=hechos,
            problema_juridico_principal=problema,
            subproblemas_conexos=subproblemas,
            via_procedimental_sugerida=via_sugerida,
            organo_competente_sugerido=f"{matter.organos_competentes[0]} ({request.canton})",
            alertas_caducidad_prescripcion=alertas,
            lagunas_probatorias=lagunas,
            materia_corresponde=materia_corresponde,
            materia_sugerida_id=materia_sugerida_id,
            justificacion_materia=justificacion,
            articulos_clave=articulos_clave,
            terminos_busqueda_normativa=terminos_norm,
            terminos_busqueda_jurisprudencia=terminos_juris,
            auditoria_trampas_procesales=traps,
        )
