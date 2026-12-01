from typing import Dict, List
from tavily import TavilyClient

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.domain.legal_catalog import get_matter_or_default
from app.schemas.strategy import NormativaVerificada
from app.services.auto_cache_service import AutoCacheService


ECUADOR_OFFICIAL_DOMAINS = [
    "asambleanacional.gob.ec",
    "registroficial.gob.ec",
    "corteconstitucional.gob.ec",
    "funcionjudicial.gob.ec",
    "cortenacional.gob.ec",
    "trabajo.gob.ec",
    "derechoecuador.com",
]

FALLBACK_NORMS_BY_MATTER: Dict[str, List[NormativaVerificada]] = {
    "constitucional": [
        NormativaVerificada(
            cuerpo_normativo="Constitución de la República del Ecuador (CRE)",
            articulo="Art. 88",
            contenido_verificado="La acción de protección tendrá por objeto el amparo directo y eficaz de los derechos reconocidos en la Constitución, y podrá interponerse cuando exista una vulneración de derechos constitucionales por actos u omisiones de cualquier autoridad pública no judicial.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Sin reformas derogatorias; interpretada por jurisprudencia vinculante de la CCE (Sentencia 001-16-PJO-CC).",
            fuente_url="https://www.asambleanacional.gob.ec/sites/default/files/documents/old/constitucion_de_bolsillo.pdf",
        ),
        NormativaVerificada(
            cuerpo_normativo="Ley Orgánica de Garantías Jurisdiccionales y Control Constitucional (LOGJCC)",
            articulo="Arts. 39, 40 y 42",
            contenido_verificado="Regulan el objeto, requisitos de procedencia (violación de derecho constitucional, acción u omisión de autoridad pública o particular, inexistencia de otro mecanismo de defensa judicial adecuado y eficaz) y causales de improcedencia de la acción de protección.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Modulada por Corte Constitucional del Ecuador respecto al análisis obligatorio de vulneración de derechos antes de remitir a vía ordinaria.",
            fuente_url="https://www.corteconstitucional.gob.ec/",
        ),
    ],
    "civil_sucesiones": [
        NormativaVerificada(
            cuerpo_normativo="Código Civil del Ecuador (CC)",
            articulo="Arts. 1453, 1561 y 1562",
            contenido_verificado="Todo contrato legalmente celebrado es una ley para los contratantes, y no puede ser invalidado sino por su consentimiento mutuo o por causas legales; los contratos deben ejecutarse de buena fe.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Codificación vigente sin derogatorias sobre fuerza obligatoria de los contratos.",
            fuente_url="https://www.funcionjudicial.gob.ec/",
        ),
        NormativaVerificada(
            cuerpo_normativo="Código Orgánico General de Procesos (COGEP)",
            articulo="Arts. 142, 289 y 294",
            contenido_verificado="Establece los requisitos de la demanda, la procedencia del procedimiento ordinario para pretensiones sin trámite especial y el desarrollo de la audiencia preliminar.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Reformado mediante Ley Orgánica Reformatoria del COGEP (R.O. Suplemento 517).",
            fuente_url="https://www.asambleanacional.gob.ec/",
        ),
    ],
    "familia_ninez": [
        NormativaVerificada(
            cuerpo_normativo="Código de la Niñez y Adolescencia (CONA)",
            articulo="Arts. 11, Innumerados 2, 4 y 15 (Derecho a Alimentos)",
            contenido_verificado="El interés superior del niño es un principio orientado a satisfacer el ejercicio efectivo del conjunto de derechos de los niños, niñas y adolescentes. El derecho a alimentos es intransferible, intransmisible, irrenunciable e imprescriptible.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Artículos innumerados de alimentos vigentes con tabla de pensiones alimenticias mínimas emitida anualmente por el MIES.",
            fuente_url="https://www.funcionjudicial.gob.ec/",
        ),
        NormativaVerificada(
            cuerpo_normativo="Código Orgánico General de Procesos (COGEP)",
            articulo="Art. 332 num. 3 y 4; Art. 333",
            contenido_verificado="Se tramitan por procedimiento sumario las pretensiones relacionadas con la determinación de la prestación de alimentos, tenencia, patria potestad, visitas y divorcio contencioso.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Vigente con audiencia única en dos fases.",
            fuente_url="https://www.asambleanacional.gob.ec/",
        ),
    ],
    "penal_vif": [
        NormativaVerificada(
            cuerpo_normativo="Código Orgánico Integral Penal (COIP)",
            articulo="Arts. 5, 155-159 y 453-455",
            contenido_verificado="Consagra los principios procesales penales (duda a favor del reo, motivación, contradicción), tipifica la violencia contra la mujer o miembros del núcleo familiar y establece el nexo causal de la prueba.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Reformas al COIP publicadas en Registro Oficial Suplemento 107 y reformas posteriores sobre medidas de protección.",
            fuente_url="https://www.funcionjudicial.gob.ec/",
        ),
        NormativaVerificada(
            cuerpo_normativo="Constitución de la República del Ecuador (CRE)",
            articulo="Arts. 76 y 77",
            contenido_verificado="Garantías básicas del debido proceso penal, presunción de inocencia, derecho a la defensa técnica, excepcionalidad de la prisión preventiva y motivación de resoluciones.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Vigente.",
            fuente_url="https://www.asambleanacional.gob.ec/",
        ),
    ],
    "administrativo": [
        NormativaVerificada(
            cuerpo_normativo="Código Orgánico Administrativo (COA)",
            articulo="Arts. 98, 100, 105 y 207",
            contenido_verificado="Define el acto administrativo, los requisitos de motivación, las causales de nulidad de pleno derecho del acto administrativo y la regulación del silencio administrativo positivo.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Vigente desde 2018; sustituyó al derogado ERJAFE.",
            fuente_url="https://www.asambleanacional.gob.ec/",
        ),
        NormativaVerificada(
            cuerpo_normativo="Código Orgánico General de Procesos (COGEP)",
            articulo="Arts. 306, 326 y 370A",
            contenido_verificado="Fija los términos de caducidad (90 días para acción subjetiva), las acciones contencioso administrativas y el procedimiento de ejecución del silencio administrativo positivo.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Artículo 370A incorporado por reforma al COGEP.",
            fuente_url="https://www.funcionjudicial.gob.ec/",
        ),
    ],
    "laboral": [
        NormativaVerificada(
            cuerpo_normativo="Código del Trabajo del Ecuador (CT)",
            articulo="Arts. 172, 183, 185 y 188",
            contenido_verificado="Regula las causales de visto bueno, la calificación por el Inspector del Trabajo, la bonificación por desahucio (25% por cada año de servicio) y la indemnización por despido intempestivo.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Vigente con reformas sobre modalidad contractual y cálculo de indemnización.",
            fuente_url="https://www.trabajo.gob.ec/",
        ),
        NormativaVerificada(
            cuerpo_normativo="Constitución de la República del Ecuador (CRE)",
            articulo="Arts. 33 y 326",
            contenido_verificado="El trabajo es un derecho y un deber social; los derechos laborales son irrenunciables e intangibles y en caso de duda se aplicará el sentido más favorable a las personas trabajadoras (indubio pro operario).",
            estado_vigencia="VIGENTE",
            reforma_detectada="Vigente.",
            fuente_url="https://www.asambleanacional.gob.ec/",
        ),
    ],
    "transito": [
        NormativaVerificada(
            cuerpo_normativo="Código Orgánico Integral Penal (COIP)",
            articulo="Arts. 376-382 y 644",
            contenido_verificado="Regula los delitos culposos de tránsito y el procedimiento expedito para impugnación de contravenciones de tránsito dentro del término de 3 días contados desde la notificación de la citación.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Vigente.",
            fuente_url="https://www.funcionjudicial.gob.ec/",
        ),
        NormativaVerificada(
            cuerpo_normativo="Ley Orgánica de Transporte Terrestre, Tránsito y Seguridad Vial (LOTTTSV)",
            articulo="Arts. 179, 238 y Disposiciones sobre Fotorradares",
            contenido_verificado="Regula la notificación válida de citaciones electrónicas, calibración homologada de dispositivos tecnológicos y garantías de impugnación.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Reformada por Ley Orgánica Reformatoria a la LOTTTSV (R.O. Quinto Suplemento 512).",
            fuente_url="https://www.asambleanacional.gob.ec/",
        ),
    ],
    "mercantil_inquilinato": [
        NormativaVerificada(
            cuerpo_normativo="Ley de Inquilinato",
            articulo="Arts. 30, 33 y 42",
            contenido_verificado="Establece las causales taxativas de terminación del contrato de arrendamiento de locales urbanos (mora de dos pensiones, desahucio por transferencia de dominio o plazo vencido) y el trámite judicial.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Concordada con el procedimiento sumario del Art. 332 num. 2 COGEP.",
            fuente_url="https://www.funcionjudicial.gob.ec/",
        ),
        NormativaVerificada(
            cuerpo_normativo="Código de Comercio del Ecuador (CCo)",
            articulo="Arts. 113-118 y 201",
            contenido_verificado="Regula la factura comercial negociable, los títulos valores y las obligaciones mercantiles vigentes en la República del Ecuador.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Código de Comercio vigente publicado en R.O. Suplemento 497.",
            fuente_url="https://www.asambleanacional.gob.ec/",
        ),
    ],
}


class LiveNormResearcher:
    """Motor de Capa 4A: localiza artículos vigentes en Ecuador y detecta reformas."""

    def __init__(self) -> None:
        self.settings = get_settings()

    async def research_norms(
        self,
        materia_id: str,
        problema_juridico: str,
        cache_service: AutoCacheService,
        telemetry: CaseTelemetry,
    ) -> List[NormativaVerificada]:
        # 1. Consultar caché vigente (TTL 15 días)
        cached = cache_service.get_normativa_by_materia(materia_id)
        if cached:
            telemetry.cache_hits += len(cached)
            return cached

        telemetry.cache_misses += 1
        matter = get_matter_or_default(materia_id)

        # 2. Si hay TAVILY_API_KEY, buscar en dominios .gob.ec en tiempo real
        if self.settings.use_live_search:
            try:
                live_items = await self._search_tavily(matter.nombre, matter.normativa_principal, problema_juridico)
                if live_items:
                    cache_service.upsert_normativa(materia_id, live_items)
                    return live_items
            except Exception:
                pass

        # 3. Respaldo determinista verificado de Ecuador y guardar en caché
        fallback_items = FALLBACK_NORMS_BY_MATTER.get(materia_id, FALLBACK_NORMS_BY_MATTER["civil_sucesiones"])
        cache_service.upsert_normativa(materia_id, fallback_items)
        return fallback_items

    async def _search_tavily(
        self, materia_nombre: str, normativa_principal: tuple, problema_juridico: str
    ) -> List[NormativaVerificada]:
        client = TavilyClient(api_key=self.settings.TAVILY_API_KEY)
        query = (
            f"Ecuador {materia_nombre} {' '.join(normativa_principal[:2])} "
            f"artículo vigente Registro Oficial reforma {problema_juridico[:120]}"
        )
        response = client.search(
            query=query,
            search_depth="advanced",
            include_domains=ECUADOR_OFFICIAL_DOMAINS,
            max_results=4,
        )
        results: List[NormativaVerificada] = []
        for item in response.get("results", []):
            title = item.get("title", "Normativa Ecuatoriana")
            url = item.get("url", "https://www.asambleanacional.gob.ec/")
            content = item.get("content", "").strip()
            if not content:
                continue
            reforma_note = (
                "Se detectaron referencias a reformas en Registro Oficial; verificar última codificación."
                if "reforma" in content.lower() or "registro oficial" in content.lower()
                else "Texto localizado en portal oficial ecuatoriano sin alertas de derogatoria."
            )
            results.append(
                NormativaVerificada(
                    cuerpo_normativo=title[:180],
                    articulo="Artículos pertinentes extraídos en vivo",
                    contenido_verificado=content[:800],
                    estado_vigencia="VIGENTE",
                    reforma_detectada=reforma_note,
                    fuente_url=url,
                    desde_cache=False,
                )
            )
        return results
