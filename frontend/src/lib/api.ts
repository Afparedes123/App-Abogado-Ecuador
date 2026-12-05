const API_BASE = "";

export type PosturaLitigio = "ACCIONANTE" | "ACCIONADO";

export interface LegalMatter {
  id: string;
  nombre: string;
  descripcion: string;
  normativa_principal: string[];
  normativa_supletoria: string[];
  vias_procedimentales: string[];
  organos_competentes: string[];
}

export interface HechoRelevante {
  orden: number;
  fecha_aproximada: string;
  hecho: string;
  relevancia_juridica: string;
}

export interface DiagnosisPayload {
  hechos_relevantes: HechoRelevante[];
  problema_juridico_principal: string;
  subproblemas_conexos: string[];
  via_procedimental_sugerida: string;
  organo_competente_sugerido: string;
  alertas_caducidad_prescripcion: string[];
  lagunas_probatorias: string[];
  materia_corresponde: boolean;
  materia_sugerida_id: string | null;
  justificacion_materia: string;
}

export interface DiagnosisResponse {
  case_id: string;
  materia_id: string;
  materia_nombre: string;
  canton: string;
  diagnostico: DiagnosisPayload;
  problema_juridico_actual: string;
  provider_mode: string;
}

export interface NormativaVerificada {
  cuerpo_normativo: string;
  articulo: string;
  contenido_verificado: string;
  estado_vigencia: string;
  reforma_detectada: string;
  fuente_url: string;
  desde_cache: boolean;
}

export interface SentenciaVerificada {
  organo: string;
  numero_sentencia: string;
  fecha_sentencia: string;
  url_oficial: string;
  ratio_decidendi: string;
  resumen_factico: string;
  clasificacion: "FAVORABLE" | "ADVERSO_CRITICO";
  relevancia_score: number;
  fuente_tipo: string;
  desde_cache: boolean;
  nivel_busqueda_origen?: string | null;
  nivel_vinculacion?: string | null;
  extracto_literal_verificado?: string;
  ubicacion_extracto?: string;
  por_que_sirve_en_este_caso?: string;
  como_citar_en_escrito?: string;
}

export interface VerifiedPrecedent {
  organo: "CCE" | "CNJ";
  identificador: string;
  fecha_o_anio: string;
  nivel_busqueda_origen: string;
  nivel_vinculacion: string;
  direccion_estrategica: "FAVORABLE" | "ADVERSO_CRITICO";
  extracto_literal_verificado: string;
  ubicacion_extracto: string;
  por_que_sirve_en_este_caso: string;
  como_citar_en_escrito: string;
  url_fuente: string;
  score_factico?: number;
  score_juridico?: number;
  desde_cache?: boolean;
}

export interface CascadingSearchMetadata {
  queries_ejecutadas: string[];
  niveles_activados: string[];
  nivel_donde_se_encontraron: Record<string, number>;
  candidatos_totales: number;
  candidatos_aprobados: number;
  candidatos_descartados: number;
  fallo_verificacion_literal: number;
  influencia_documentos_adjuntos?: string[];
}

export interface VerifiedLegalResearchBundle {
  materia_id: string;
  normativa_verificada: NormativaVerificada[];
  sentencias_favorables: SentenciaVerificada[];
  sentencias_adversas_criticas: SentenciaVerificada[];
  sentencias_descartadas_count: number;
  precedentes_verificados?: VerifiedPrecedent[];
  resumen_busqueda_cascada?: CascadingSearchMetadata | null;
}

export interface StrategyResponse {
  case_id: string;
  materia_id: string;
  materia_nombre: string;
  canton: string;
  postura: PosturaLitigio;
  problema_juridico: string;
  investigacion: VerifiedLegalResearchBundle;
  estrategia: {
    resumen_estrategico: string;
    teoria_del_caso: {
      factico: string;
      juridico: string;
      probatorio: string;
    };
    normativa_citable: Array<{
      cuerpo_normativo: string;
      articulo: string;
      aplicacion_al_caso: string;
      estado_vigencia: string;
      fuente_url: string;
    }>;
    jurisprudencia_citable: Array<{
      organo: string;
      numero_sentencia: string;
      clasificacion: "FAVORABLE" | "ADVERSO_CRITICO";
      ratio_decidendi: string;
      aplicacion_estrategica: string;
      url_oficial: string;
      nivel_busqueda_origen?: string;
      nivel_vinculacion?: string;
      extracto_literal_verificado?: string;
      ubicacion_extracto?: string;
      como_citar_en_escrito?: string;
    }>;
    bloque_accionante: {
      pretension_tecnica: string;
      medidas_cautelares_o_preventivas: string[];
      mapa_riesgos_excepciones: string[];
    } | null;
    bloque_accionado: {
      excepciones_previas: string[];
      nulidades_procesales: string[];
      defensa_de_fondo: string;
      ataque_prueba_motivacion: string[];
      neutralizacion_precedentes_adversos: string[];
      reconvencion_o_salidas_alternativas: string;
    } | null;
  };
  compliance_report: {
    cumple_ecuador_exclusivo: boolean;
    regimen_procesal?: string;
    normas_derogadas_bloqueadas: string[];
    normas_extranjeras_bloqueadas: string[];
    sentencias_no_verificadas_bloqueadas: string[];
    violaciones_regimen_procesal?: string[];
  };
  refinamientos?: RefinementItem[];
  telemetria: {
    stage_timings_ms: Record<string, number>;
    total_latency_ms: number;
    total_tokens: number;
    cache_hits: number;
    cache_misses: number;
    provider_mode: string;
    model_used?: string;
  };
}

export type TipoConsultaRefinamiento =
  | "AUTO"
  | "PROBATORIA"
  | "PROCEDIMENTAL"
  | "SANCION_O_RESPONSABILIDAD"
  | "DERIVACION_MATERIA";

export interface PasoProcedimental {
  paso: number;
  accion: string;
  autoridad_o_ventanilla: string;
  documentos_requeridos: string[];
  fundamento_legal: string;
}

export interface DerivacionMateria {
  requiere_otra_materia: boolean;
  materia_destino_id: string | null;
  materia_destino_nombre: string | null;
  puede_ventilarse_en_mismo_proceso: boolean;
  via_y_proceso_sugerido: string;
  motivo: string;
}

export interface RefinementItem {
  id: string;
  pregunta: string;
  tipo_detectado: string;
  respuesta_juridica: string;
  peso_probatorio_o_alcance: string;
  pasos_procedimentales: PasoProcedimental[];
  documentos_a_presentar: string[];
  derivacion_materia: DerivacionMateria;
  elemento_defensa_incorporado: string;
  seccion_destino: string;
  incorporado_en_estrategia: boolean;
  normas_citadas: string[];
  model_used: string;
  created_at: string;
}

export interface RefinementResponse {
  case_id: string;
  refinamiento: RefinementItem;
  estrategia_actualizada: StrategyResponse["estrategia"];
  compliance_report: StrategyResponse["compliance_report"];
  refinamientos: RefinementItem[];
  telemetria: StrategyResponse["telemetria"];
}

const CASE_SNAPSHOT_STORAGE_KEY = "app_abogado_case_snapshots_v1";

export interface CaseSessionSnapshot {
  case_id: string;
  materia_id: string;
  canton: string;
  relato_original: string;
  fechas_clave: string;
  documentos_disponibles: string;
  problema_juridico_actual: string;
  postura?: string;
  diagnostico?: DiagnosisPayload | null;
  investigacion?: StrategyResponse["investigacion"] | null;
  estrategia?: {
    estrategia: StrategyResponse["estrategia"];
    compliance_report: StrategyResponse["compliance_report"];
  } | null;
  refinamientos?: RefinementItem[];
  telemetria?: StrategyResponse["telemetria"] | null;
}

const memoryCaseSnapshots = new Map<string, CaseSessionSnapshot>();

export function saveCaseSnapshot(snapshot: CaseSessionSnapshot): void {
  if (!snapshot.case_id) return;
  const existing = getCaseSnapshot(snapshot.case_id);
  const merged: CaseSessionSnapshot = {
    ...existing,
    ...snapshot,
  };
  memoryCaseSnapshots.set(snapshot.case_id, merged);
  if (typeof window !== "undefined") {
    try {
      const raw = window.sessionStorage.getItem(CASE_SNAPSHOT_STORAGE_KEY);
      const mapObj = raw ? (JSON.parse(raw) as Record<string, CaseSessionSnapshot>) : {};
      mapObj[snapshot.case_id] = merged;
      window.sessionStorage.setItem(CASE_SNAPSHOT_STORAGE_KEY, JSON.stringify(mapObj));
    } catch {
      // Ignorar cuota de sessionStorage
    }
  }
}

export function getCaseSnapshot(caseId: string): CaseSessionSnapshot | null {
  const fromMem = memoryCaseSnapshots.get(caseId);
  if (fromMem) return fromMem;
  if (typeof window !== "undefined") {
    try {
      const raw = window.sessionStorage.getItem(CASE_SNAPSHOT_STORAGE_KEY);
      if (raw) {
        const mapObj = JSON.parse(raw) as Record<string, CaseSessionSnapshot>;
        if (mapObj[caseId]) {
          memoryCaseSnapshots.set(caseId, mapObj[caseId]);
          return mapObj[caseId];
        }
      }
    } catch {
      // Ignorar errores de parseo
    }
  }
  return null;
}

async function rehidratarCasoSiFalta(caseId: string): Promise<boolean> {
  const snapshot = getCaseSnapshot(caseId);
  if (!snapshot) return false;
  try {
    const res = await fetch(`${API_BASE}/api/v1/casos/rehidratar`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(snapshot),
    });
    return res.ok;
  } catch {
    return false;
  }
}

async function fetchWithCaseRehydrate(
  caseId: string,
  doFetch: () => Promise<Response>
): Promise<Response> {
  let res = await doFetch();
  if (res.status === 404) {
    const ok = await rehidratarCasoSiFalta(caseId);
    if (ok) {
      res = await doFetch();
    }
  }
  return res;
}

async function fetchWithWakeupRetry(url: string, attempts: number = 3): Promise<Response> {
  const delays = [2000, 4000, 6000];
  let lastError: unknown = null;
  for (let i = 0; i < attempts; i++) {
    try {
      const res = await fetch(url, { cache: "no-store" });
      if ((res.status === 502 || res.status === 503 || res.status === 504) && i < attempts - 1) {
        await new Promise((r) => setTimeout(r, delays[i] || 3000));
        continue;
      }
      return res;
    } catch (err) {
      lastError = err;
      if (i < attempts - 1) {
        await new Promise((r) => setTimeout(r, delays[i] || 3000));
        continue;
      }
    }
  }
  throw lastError instanceof Error ? lastError : new Error("Error de red al conectar con el servidor.");
}

export async function fetchMaterias(): Promise<LegalMatter[]> {
  const res = await fetchWithWakeupRetry(`${API_BASE}/api/v1/materias`, 3);
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(
      err.detail || `No se pudo cargar el catálogo de materias jurídicas (HTTP ${res.status}).`
    );
  }
  return res.json();
}

export async function crearCasoBorrador(payload: {
  materia_id: string;
  canton?: string;
  relato_hechos?: string;
  fechas_clave?: string;
  documentos_disponibles?: string;
}): Promise<{ case_id: string; materia_id: string; canton: string }> {
  const res = await fetch(`${API_BASE}/api/v1/casos/borrador`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "No se pudo inicializar el expediente borrador.");
  }
  const data = (await res.json()) as { case_id: string; materia_id: string; canton: string };
  saveCaseSnapshot({
    case_id: data.case_id,
    materia_id: data.materia_id,
    canton: data.canton,
    relato_original: payload.relato_hechos || "",
    fechas_clave: payload.fechas_clave || "",
    documentos_disponibles: payload.documentos_disponibles || "",
    problema_juridico_actual: "",
  });
  return data;
}

export async function diagnosticarCaso(payload: {
  materia_id: string;
  relato_hechos: string;
  fechas_clave: string;
  canton: string;
  documentos_disponibles: string;
  case_id?: string;
}): Promise<DiagnosisResponse> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 90000);
  try {
    const res = await fetch(`${API_BASE}/api/v1/casos/diagnosticar`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(
        err.error_llm || err.detail || `Error HTTP ${res.status} al diagnosticar el caso.`
      );
    }
    return res.json();
  } catch (err) {
    if (err instanceof Error && err.name === "AbortError") {
      throw new Error("Tiempo de espera agotado (90s) al ejecutar el diagnóstico.");
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

export async function actualizarProblemaJuridico(
  caseId: string,
  problemaJuridicoEditado: string
): Promise<{ case_id: string; problema_juridico_actual: string }> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    fetch(`${API_BASE}/api/v1/casos/${caseId}/problema`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ problema_juridico_editado: problemaJuridicoEditado }),
    })
  );
  if (!res.ok) throw new Error("No se pudo actualizar el problema jurídico.");
  return res.json();
}

export async function construirEstrategia(
  caseId: string,
  postura: PosturaLitigio,
  problemaConfirmado?: string
): Promise<StrategyResponse> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 95000);
  try {
    const res = await fetchWithCaseRehydrate(caseId, () =>
      fetch(`${API_BASE}/api/v1/casos/${caseId}/estrategia`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          postura,
          problema_juridico_confirmado: problemaConfirmado || null,
        }),
        signal: controller.signal,
      })
    );
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(
        err.error_llm ||
          err.detail ||
          `Error HTTP ${res.status} al investigar normativa/jurisprudencia y construir la estrategia.`
      );
    }
    return res.json();
  } catch (err) {
    if (err instanceof Error && err.name === "AbortError") {
      throw new Error(
        "Tiempo de espera agotado (95s) al construir la estrategia. Intenta nuevamente."
      );
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

export async function preguntarYRefinarCaso(
  caseId: string,
  payload: {
    pregunta: string;
    tipo_consulta?: TipoConsultaRefinamiento;
    incorporar_a_estrategia?: boolean;
  }
): Promise<RefinementResponse> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    fetch(`${API_BASE}/api/v1/casos/${caseId}/preguntar`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        pregunta: payload.pregunta,
        tipo_consulta: payload.tipo_consulta || "AUTO",
        incorporar_a_estrategia: payload.incorporar_a_estrategia ?? true,
      }),
    })
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.error_llm || err.detail || "Error al procesar la consulta sobre el caso.");
  }
  return res.json();
}

export type DocumentoOrigen = "PROPIO" | "CONTRAPARTE";

export type CategoriaDocumental =
  | "DEMANDA_RECIBIDA"
  | "CONTESTACION"
  | "BOLETA_O_PARTE"
  | "ACTO_ADMINISTRATIVO"
  | "CONTRATO_O_ESCRITURA"
  | "PRUEBA_DOCUMENTAL"
  | "CEDULA_O_HABILITANTE"
  | "PROVIDENCIA_O_IMPULSO"
  | "OTRO";

export interface EntidadesExtraidas {
  personas: string[];
  cedulas_ruc: string[];
  fechas_exactas: string[];
  montos: string[];
  numeros_juicio_satje: string[];
  noticias_del_delito: string[];
  numeros_boleta: string[];
  direcciones: string[];
  placas: string[];
  folios: string[];
}

export interface AuditoriaAdversaria {
  afirmaciones_sin_respaldo: string[];
  vicios_forma_o_motivacion: string[];
  plazos_vencidos_o_caducidad: string[];
  contradicciones_internas: string[];
  observaciones_clave: string;
}

export interface DocumentOut {
  id: string;
  case_id: string;
  nombre_archivo: string;
  tipo_mime: string;
  origen: DocumentoOrigen;
  categoria_documental: CategoriaDocumental;
  nota_abogado: string;
  metodo_extraccion: string;
  texto_extraido: string;
  entidades_extraidas: EntidadesExtraidas;
  auditoria_adversaria: AuditoriaAdversaria | null;
  resumen_probatorio: string;
  hechos_verificables: string[];
  citas_literales_relevantes: string[];
  created_at: string;
}

export interface ContradictionItem {
  archivo_contraparte: string;
  archivo_propio_o_relato: string;
  fecha_o_parrafo_referencia: string;
  afirmacion_contraparte: string;
  dato_verificado_propio: string;
  impacto_juridico: string;
}

export interface DossierCrossExamination {
  hechos_admitidos_o_no_controvertidos: string[];
  contradicciones_detectadas: ContradictionItem[];
  vicios_formales_competencia_caducidad_motivacion: string[];
  sintesis_estrategica_expediente: string;
  model_used: string;
}

export interface ParteProcesalData {
  nombres_completos?: string | null;
  cedula_o_ruc?: string | null;
  estado_civil?: string | null;
  edad_o_fecha_nacimiento?: string | null;
  profesion_ocupacion?: string | null;
  direccion_domicilio?: string | null;
  correo_electronico?: string | null;
  telefono?: string | null;
  calidad_comparecencia?: string | null;
  fuente_documento?: string | null;
}

export interface ParteAccionadaData extends ParteProcesalData {
  lugar_citacion_o_notificacion?: string | null;
  representante_legal?: string | null;
}

export interface DatosProcesoDossier {
  numero_proceso_satje?: string | null;
  numero_ndd_fiscalia?: string | null;
  numero_boleta_o_acto?: string | null;
  unidad_judicial_o_fiscalia?: string | null;
  juez_o_fiscal?: string | null;
  canton?: string | null;
  provincia?: string | null;
  cuantia_estimada?: string | null;
  fuente_documento?: string | null;
}

export interface EventoLineaTiempo {
  fecha_exacta: string;
  hora?: string | null;
  hecho_verificado: string;
  participantes: string[];
  documento_respaldo: string;
  relevancia_juridica: string;
}

export interface PruebaCatalogoItem {
  numero_anexo: number;
  nombre_archivo: string;
  origen: string;
  tipo_prueba: string;
  fecha_documento?: string | null;
  que_prueba_especificamente: string;
  fundamento_admisibilidad: string;
}

export interface AnalisisTecnicoDocumental {
  fortalezas_probatorias: string[];
  debilidades_y_riesgos_detectados: string[];
  vicios_y_contradicciones_contraparte: string[];
  hoja_de_ataque_o_defensa_documental: string[];
}

export interface ConsolidatedDossierData {
  datos_accionante_o_actor: ParteProcesalData;
  datos_accionado_o_demandado: ParteAccionadaData;
  datos_proceso: DatosProcesoDossier;
  linea_tiempo_eventos: EventoLineaTiempo[];
  catalogo_pruebas_y_anexos: PruebaCatalogoItem[];
  analisis_tecnico_documental: AnalisisTecnicoDocumental;
  model_used: string;
}

export interface DossierListResponse {
  case_id: string;
  total_documentos: number;
  documentos: DocumentOut[];
  cruce_expediente: DossierCrossExamination | null;
  dossier_consolidado?: ConsolidatedDossierData | null;
}

export interface DocumentUploadResponse {
  documento: DocumentOut;
  cruce_expediente: DossierCrossExamination | null;
  dossier_consolidado?: ConsolidatedDossierData | null;
  telemetria: StrategyResponse["telemetria"];
}

export async function fetchDocumentosCaso(caseId: string): Promise<DossierListResponse> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    fetch(`${API_BASE}/api/v1/casos/${caseId}/documentos`, {
      cache: "no-store",
    })
  );
  if (!res.ok) throw new Error("No se pudieron cargar los documentos del expediente.");
  return res.json();
}

export async function fetchDossierConsolidado(
  caseId: string
): Promise<ConsolidatedDossierData> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    fetch(`${API_BASE}/api/v1/casos/${caseId}/dossier-consolidado`, {
      cache: "no-store",
    })
  );
  if (!res.ok) throw new Error("No se pudo cargar la ficha consolidada del expediente.");
  return res.json();
}

export async function actualizarDossierConsolidado(
  caseId: string,
  payload: ConsolidatedDossierData
): Promise<ConsolidatedDossierData> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    fetch(`${API_BASE}/api/v1/casos/${caseId}/dossier-consolidado`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
  if (!res.ok) throw new Error("No se pudo actualizar la ficha consolidada del expediente.");
  return res.json();
}

export async function subirDocumentoCaso(
  caseId: string,
  payload: {
    file: File;
    origen: DocumentoOrigen;
    categoria_documental: CategoriaDocumental;
    nota_abogado?: string;
  }
): Promise<DocumentUploadResponse> {
  const buildForm = () => {
    const form = new FormData();
    form.append("file", payload.file);
    form.append("origen", payload.origen);
    form.append("categoria_documental", payload.categoria_documental);
    form.append("nota_abogado", payload.nota_abogado || "");
    return form;
  };

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 90000);
  try {
    const res = await fetchWithCaseRehydrate(caseId, () =>
      fetch(`${API_BASE}/api/v1/casos/${caseId}/documentos`, {
        method: "POST",
        body: buildForm(),
        signal: controller.signal,
      })
    );
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.error_llm || err.detail || "No se pudo procesar el documento.");
    }
    return res.json();
  } catch (err) {
    if (err instanceof Error && err.name === "AbortError") {
      throw new Error(
        "Tiempo de espera agotado (90s) procesando el archivo. Verifica que el Backend esté despierto o intenta con un PDF digital / archivo más pequeño."
      );
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

export async function eliminarDocumentoCaso(
  caseId: string,
  docId: string
): Promise<{
  deleted: boolean;
  cruce_expediente: DossierCrossExamination | null;
  dossier_consolidado?: ConsolidatedDossierData | null;
}> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    fetch(`${API_BASE}/api/v1/casos/${caseId}/documentos/${docId}`, {
      method: "DELETE",
    })
  );
  if (!res.ok) throw new Error("No se pudo eliminar el documento.");
  return res.json();
}

export async function recalcularCruceCaso(
  caseId: string
): Promise<DossierCrossExamination> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    fetch(`${API_BASE}/api/v1/casos/${caseId}/documentos/cruce`, {
      method: "POST",
    })
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.error_llm || err.detail || "Error al recalcular el cruce del expediente.");
  }
  return res.json();
}

export async function rediagnosticarConDocumentos(
  caseId: string
): Promise<DiagnosisResponse> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    fetch(`${API_BASE}/api/v1/casos/${caseId}/rediagnosticar`, {
      method: "POST",
    })
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.error_llm || err.detail || "Error al actualizar diagnóstico con documentos.");
  }
  return res.json();
}

export interface PleadingTypeInfo {
  tipo_escrito: string;
  nombre: string;
  descripcion: string;
  fundamento_procesal: string;
  recomendado: boolean;
  secciones_obligatorias: string[];
}

export interface DatosPartesYAbogado {
  nombre_compareciente?: string;
  cedula_compareciente?: string;
  domicilio_compareciente?: string;
  correo_compareciente?: string;
  nombre_contraparte?: string;
  cedula_ruc_contraparte?: string;
  direccion_citacion_contraparte?: string;
  numero_proceso_satje?: string;
  numero_ndd?: string;
  numero_boleta?: string;
  fecha_boleta?: string;
  cuantia?: string;
  nombre_abogado?: string;
  matricula_abogado?: string;
  casillero_judicial?: string;
  correo_abogado?: string;
}

export interface PleadingOut {
  id: string;
  case_id: string;
  tipo_escrito: string;
  titulo: string;
  contenido_markdown: string;
  placeholders_pendientes: string[];
  compliance_report: Record<string, unknown>;
  model_used: string;
  created_at: string;
  updated_at: string;
}

export async function fetchTiposEscrito(
  materiaId: string,
  postura?: PosturaLitigio
): Promise<PleadingTypeInfo[]> {
  const qs = new URLSearchParams({ materia_id: materiaId });
  if (postura) qs.set("postura", postura);
  const res = await fetch(`${API_BASE}/api/v1/escritos/tipos?${qs.toString()}`, {
    cache: "no-store",
  });
  if (!res.ok) throw new Error("No se pudieron cargar los tipos de escrito compatibles.");
  return res.json();
}

export async function fetchEscritosCaso(caseId: string): Promise<PleadingOut[]> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    fetch(`${API_BASE}/api/v1/casos/${caseId}/escritos`, {
      cache: "no-store",
    })
  );
  if (!res.ok) throw new Error("No se pudieron cargar los escritos del caso.");
  return res.json();
}

export async function generarEscritoProcesal(
  caseId: string,
  payload: {
    tipo_escrito: string;
    datos_partes_y_abogado?: DatosPartesYAbogado;
    instrucciones_adicionales?: string;
  }
): Promise<PleadingOut> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 85000);
  try {
    const res = await fetchWithCaseRehydrate(caseId, () =>
      fetch(`${API_BASE}/api/v1/casos/${caseId}/escritos/generar`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal: controller.signal,
      })
    );
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(
        err.error_llm || err.detail || `Error HTTP ${res.status} al generar el escrito procesal.`
      );
    }
    return res.json();
  } catch (err) {
    if (err instanceof Error && err.name === "AbortError") {
      throw new Error("Tiempo de espera agotado (85s) redactando el escrito. Intenta nuevamente.");
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

export async function actualizarEscritoProcesal(
  caseId: string,
  escritoId: string,
  payload: { titulo?: string; contenido_markdown: string }
): Promise<PleadingOut> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    fetch(`${API_BASE}/api/v1/casos/${caseId}/escritos/${escritoId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "No se pudieron guardar los cambios del escrito.");
  }
  return res.json();
}

export async function exportarEscritoDocx(
  caseId: string,
  escritoId: string
): Promise<void> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    fetch(`${API_BASE}/api/v1/casos/${caseId}/escritos/${escritoId}/exportar-docx`)
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `No se pudo exportar el escrito a Word (HTTP ${res.status}).`);
  }
  const blob = await res.blob();
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `escrito_${escritoId.slice(0, 8)}.docx`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => window.URL.revokeObjectURL(url), 1500);
}

export async function exportarDocx(caseId: string): Promise<void> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    fetch(`${API_BASE}/api/v1/casos/${caseId}/exportar-docx`)
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `No se pudo exportar el documento Word (HTTP ${res.status}).`);
  }
  const blob = await res.blob();
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `dictamen_estrategico_${caseId.slice(0, 8)}.docx`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => window.URL.revokeObjectURL(url), 1500);
}

// ==========================================
// CAPA 13 — BIBLIOTECA NORMATIVA OFICIAL PDF
// ==========================================

export interface LegalCodeCatalogItem {
  slug: string;
  sigla: string;
  nombre_oficial: string;
  categoria: string;
  aliases: string[];
  descripcion_breve: string;
  en_cache: boolean;
  ultima_reforma_detectada: string;
}

export interface ReformAlertInfo {
  existe_alerta: boolean;
  mensaje: string;
  fecha_pdf: string;
  fecha_reforma_ro: string;
  titulo_ro: string;
  url_registro_oficial: string;
}

export interface PosteriorReformItem {
  titulo_ley_o_sentencia: string;
  fecha_publicacion: string;
  tipo: "REFORMA_REGISTRO_OFICIAL" | "SENTENCIA_INCONSTITUCIONALIDAD_CCE";
  resumen_cambio: string;
  url_fuente: string;
}

export interface ResolveLibraryPdfResponse {
  slug: string;
  sigla: string;
  nombre_oficial: string;
  url_pdf_oficial: string;
  dominio_fuente: string;
  tamano_bytes: number;
  total_paginas: number;
  ultima_reforma_detectada: string;
  fecha_ultima_reforma_pdf?: string | null;
  reformas_posteriores?: PosteriorReformItem[];
  candidatos_evaluados_torneo?: number;
  candidatos_obsoletos_descartados?: number;
  estado_vigencia: string;
  desde_cache: boolean;
  verificado_en: string;
  expira_en: string;
  aviso_redireccion: string;
  alerta_reforma_posterior?: ReformAlertInfo | null;
  pdf_proxy_url: string;
  pdf_descarga_url: string;
}

export interface PdfSearchMatch {
  pagina: number;
  es_definicion_articulo: boolean;
  titulo_coincidencia: string;
  fragmento_contexto: string;
}

export interface PdfSearchResponse {
  slug: string;
  query: string;
  modo_busqueda?: "articulo" | "palabra";
  total_coincidencias: number;
  total_paginas: number;
  coincidencias: PdfSearchMatch[];
}

export function getBibliotecaPdfUrl(slug: string, page?: number): string {
  const base = `${API_BASE}/api/v1/biblioteca/pdf/${encodeURIComponent(slug)}`;
  return page && page >= 1 ? `${base}#page=${page}` : base;
}

export function getBibliotecaPdfDownloadUrl(slug: string): string {
  return `${API_BASE}/api/v1/biblioteca/pdf/${encodeURIComponent(slug)}/descargar`;
}

export async function fetchCatalogoBiblioteca(
  q: string = ""
): Promise<LegalCodeCatalogItem[]> {
  const qs = q.trim() ? `?q=${encodeURIComponent(q.trim())}` : "";
  const res = await fetchWithWakeupRetry(
    `${API_BASE}/api/v1/biblioteca/catalogo${qs}`,
    3
  );
  if (!res.ok) {
    throw new Error("No se pudo cargar el catálogo de códigos y leyes del Ecuador.");
  }
  return res.json();
}

export async function resolverPdfBiblioteca(
  query: string,
  forceRefresh: boolean = false
): Promise<ResolveLibraryPdfResponse> {
  const res = await fetch(`${API_BASE}/api/v1/biblioteca/resolver`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query, force_refresh: forceRefresh }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(
      err.detail || `No se pudo localizar el PDF oficial para "${query}".`
    );
  }
  return res.json();
}

export async function buscarEnPdfBiblioteca(
  slug: string,
  query: string,
  modo?: "auto" | "articulo" | "palabra"
): Promise<PdfSearchResponse> {
  const modeParam = modo && modo !== "auto" ? `&modo=${encodeURIComponent(modo)}` : "";
  const res = await fetch(
    `${API_BASE}/api/v1/biblioteca/pdf/${encodeURIComponent(slug)}/buscar?q=${encodeURIComponent(query)}${modeParam}`,
    { cache: "no-store" }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "No se pudo realizar la búsqueda dentro del PDF.");
  }
  return res.json();
}

// ==========================================
// CAPA 15/16 — CONSULTAS JURÍDICAS RÁPIDAS
// ==========================================

export type TipoConsultaRapida =
  | "SANCION_O_ESCALA"
  | "PROCEDIMIENTO_TRAMITE"
  | "REGIMEN_DERECHOS"
  | "PLAZO_PRESCRIPCION"
  | "OTRO";

export type EstadoVigenciaNorma = "VIGENTE" | "REFORMADO" | "MODULADO_CCE";

export interface QuickConsultRequest {
  pregunta: string;
  materia_opcional?: string | null;
  parent_id?: string | null;
}

export interface TablaEscalasComparativa {
  titulo: string;
  columnas: string[];
  filas: string[][];
}

export interface PasoProcedimiento {
  paso: number;
  accion: string;
  ante_quien: string;
  plazo_o_requisito: string;
}

export interface BaseLegalExacta {
  cuerpo_legal: string;
  slug_biblioteca: string;
  numero_articulo: string;
  resumen_norma: string;
  estado_vigencia: EstadoVigenciaNorma;
  url_fuente?: string | null;
}

export interface QuickConsultResponse {
  id: string;
  parent_id?: string | null;
  pregunta: string;
  materia_detectada: string;
  tipo_consulta: TipoConsultaRapida;
  respuesta_directa: string;
  regimenes_o_supuestos: string[];
  tabla_escalas_o_comparativa?: TablaEscalasComparativa | null;
  procedimiento_paso_a_paso: PasoProcedimiento[];
  base_legal_exacta: BaseLegalExacta[];
  requisitos_y_plazos_clave: string[];
  alertas_practicas: string[];
  verificado_en_vivo: boolean;
  latencia_ms: number;
  created_at: string;
}

export interface QuickConsultHistoryItem {
  id: string;
  parent_id?: string | null;
  pregunta: string;
  materia_detectada: string;
  tipo_consulta: string;
  respuesta_directa: string;
  verificado_en_vivo: boolean;
  latencia_ms: number;
  created_at: string;
}

export async function ejecutarConsultaRapida(
  payload: QuickConsultRequest
): Promise<QuickConsultResponse> {
  const res = await fetch(`${API_BASE}/api/v1/consultas-rapidas`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "No se pudo procesar la consulta jurídica rápida.");
  }
  return res.json();
}

export async function fetchHistorialConsultasRapidas(
  q: string = "",
  limit: number = 30
): Promise<QuickConsultHistoryItem[]> {
  const params = new URLSearchParams({ limit: String(limit) });
  if (q.trim()) params.set("q", q.trim());
  const res = await fetch(`${API_BASE}/api/v1/consultas-rapidas?${params.toString()}`, {
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error("No se pudo cargar el historial de consultas rápidas.");
  }
  return res.json();
}

export async function fetchConsultaRapidaDetalle(
  consultId: string
): Promise<QuickConsultResponse> {
  const res = await fetch(
    `${API_BASE}/api/v1/consultas-rapidas/${encodeURIComponent(consultId)}`,
    { cache: "no-store" }
  );
  if (!res.ok) {
    throw new Error("No se pudo recuperar la consulta seleccionada.");
  }
  return res.json();
}

export async function eliminarConsultaRapida(consultId: string): Promise<void> {
  const res = await fetch(
    `${API_BASE}/api/v1/consultas-rapidas/${encodeURIComponent(consultId)}`,
    { method: "DELETE" }
  );
  if (!res.ok) {
    throw new Error("No se pudo eliminar la consulta del historial.");
  }
}


