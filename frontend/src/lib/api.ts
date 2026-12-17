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

export interface ConflictoViaAnalisis {
  existe_conflicto_o_riesgo: boolean;
  via_seleccionada_es_idonea: boolean;
  via_correcta_recomendada: string;
  riesgo_inadmision_o_improcedencia: string;
}

export type EstadoOportunidadPlazo =
  | "EN_TERMINO"
  | "ALERTA_PROXIMO_A_VENCER"
  | "CRITICO_INMINENTE"
  | "POSIBLEMENTE_CADUCADO_O_PRESCRITO"
  | "SIN_CADUCIDAD_CONSTITUCIONAL"
  | "INDETERMINADO_SIN_FECHA";

export interface ComputoPlazoProcesal {
  fecha_referencia_actual: string;
  fecha_hecho_o_notificacion_detectada: string;
  dias_transcurridos: number | null;
  plazo_o_termino_legal_aplicable: string;
  estado_oportunidad: EstadoOportunidadPlazo;
  detalle_calculo_y_advertencia: string;
}

export interface LitisconsorcioAnalisis {
  requiere_integracion_litisconsorcio: boolean;
  debe_contar_con_pge: boolean;
  terceros_obligatorios: string[];
  riesgo_nulidad_procesal: string;
}

export interface ProcedibilidadAnalisis {
  existe_prejudicialidad_penal_civil: boolean;
  requiere_agotamiento_via_administrativa: boolean;
  mediacion_obligatoria_o_recomendada: string;
  requisitos_previos_obligatorios: string[];
  detalle_procedibilidad: string;
}

export interface AuditoriaTrampasProcesales {
  conflicto_vias_y_subsidiariedad: ConflictoViaAnalisis;
  computo_caducidad_prescripcion: ComputoPlazoProcesal;
  litisconsorcio_y_terceros_obligatorios: LitisconsorcioAnalisis;
  procedibilidad_y_prejudicialidad: ProcedibilidadAnalisis;
  nivel_alerta_trampas: "BAJO" | "MEDIO" | "ALTO" | "CRITICO";
  resumen_ejecutivo_trampas: string;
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
  articulos_clave?: string[];
  terminos_busqueda_normativa?: string[];
  terminos_busqueda_jurisprudencia?: string[];
  auditoria_trampas_procesales?: AuditoriaTrampasProcesales | null;
}

export interface DiagnosisResponse {
  case_id: string;
  materia_id: string;
  materia_nombre: string;
  canton: string;
  diagnostico: DiagnosisPayload;
  problema_juridico_actual: string;
  provider_mode: string;
  model_used?: string;
  auditoria_trampas_procesales?: AuditoriaTrampasProcesales | null;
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

export interface AntinomiaYColisionAnalisis {
  aplica_resolucion_antinomias: boolean;
  normas_o_derechos_en_colision: string;
  criterio_art_425_cre: string;
  principio_interpretativo_aplicable: string;
  conclusion_aplicativa: string;
}

export interface PlanEstrategicoAlternativo {
  plan_a_estrategia_principal: string;
  plan_b_estrategia_subsidiaria: string;
  supuesto_de_activacion_plan_b: string;
}

export interface GuionTacticoAudiencia {
  tipo_audiencia: string;
  puntos_alegato_apertura: string[];
  preguntas_clave_contrainterrogatorio: string[];
  puntos_alegato_cierre: string[];
}

export interface VulnerabilidadYBlindaje {
  ataque_probable_contraparte_o_juez: string;
  gravedad: "ALTA" | "MEDIA";
  como_blindarse_desde_ahora: string;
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
    resolucion_antinomias?: AntinomiaYColisionAnalisis | null;
    estrategia_dual_planes?: PlanEstrategicoAlternativo | null;
    estrategia_audiencia?: GuionTacticoAudiencia | null;
    vulnerabilidades_y_blindaje?: VulnerabilidadYBlindaje[];
    evaluacion_realismo_y_alternativas?: AlcanceYRealismoJuridico | null;
  };
  compliance_report: {
    cumple_ecuador_exclusivo: boolean;
    regimen_procesal?: string;
    normas_derogadas_bloqueadas: string[];
    normas_extranjeras_bloqueadas: string[];
    sentencias_no_verificadas_bloqueadas: string[];
    violaciones_regimen_procesal?: string[];
    sentencias_citadas_verificadas?: string[];
    reformas_y_modulaciones_vigentes_aplicadas?: string[];
    placeholders_evitados_por_dossier?: string[];
    alertas_coherencia?: string[];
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
  resolucion_antinomias?: AntinomiaYColisionAnalisis | null;
  estrategia_dual_planes?: PlanEstrategicoAlternativo | null;
  estrategia_audiencia?: GuionTacticoAudiencia | null;
  vulnerabilidades_y_blindaje?: VulnerabilidadYBlindaje[];
  evaluacion_realismo_y_alternativas?: AlcanceYRealismoJuridico | null;
}

export interface SolucionAlternativaRealista {
  titulo: string;
  via_y_base_legal: string;
  resultado_esperado: string;
  riesgos_o_condiciones?: string;
}

export type NivelExpectativaReal =
  | "COMPLETO"
  | "PARCIAL"
  | "LIMITADO_O_INVIABLE_DIRECTO";

export interface AlcanceYRealismoJuridico {
  solucion_total_disponible_en_ley_o_jurisprudencia: boolean;
  nivel_expectativa_real: NivelExpectativaReal;
  diagnostico_realista: string;
  soluciones_alternativas: SolucionAlternativaRealista[];
}

export interface JurisprudenciaRefinamiento {
  organo: string;
  numero_sentencia: string;
  fecha_sentencia?: string;
  criterio_aplicable: string;
  ubicacion_extracto?: string;
  extracto_literal_verificado?: string;
  como_citar_en_escrito?: string;
  url_fuente?: string | null;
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
  jurisprudencia_verificada_citada?: JurisprudenciaRefinamiento[];
  alcance_y_realismo?: AlcanceYRealismoJuridico | null;
  alertas_exactitud_normativa?: string[];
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
const ACTIVE_WORKSPACE_STORAGE_KEY = "app_abogado_active_workspace_v1";
const QUICK_CONSULT_STORAGE_KEY = "app_abogado_quick_consult_v1";
const APP_PIN_STORAGE_KEY = "app_abogado_access_pin_v1";

type AccessPinPromptHandler = (reason?: string) => Promise<string | null>;
let accessPinPromptHandler: AccessPinPromptHandler | null = null;
let pendingPinRequest: Promise<string | null> | null = null;

export function registerAccessPinHandler(
  handler: AccessPinPromptHandler
): () => void {
  accessPinPromptHandler = handler;
  return () => {
    if (accessPinPromptHandler === handler) {
      accessPinPromptHandler = null;
    }
  };
}

export function getStoredAccessPin(): string {
  if (typeof window === "undefined") return "";
  try {
    return window.sessionStorage.getItem(APP_PIN_STORAGE_KEY) || "";
  } catch {
    return "";
  }
}

export function setStoredAccessPin(pin: string): void {
  if (typeof window === "undefined") return;
  try {
    const clean = pin.trim();
    if (clean) {
      window.sessionStorage.setItem(APP_PIN_STORAGE_KEY, clean);
    } else {
      window.sessionStorage.removeItem(APP_PIN_STORAGE_KEY);
    }
  } catch {
    // Ignorar errores de almacenamiento de sesión
  }
}

export function clearStoredAccessPin(): void {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.removeItem(APP_PIN_STORAGE_KEY);
  } catch {
    // Ignorar errores de almacenamiento de sesión
  }
}

async function requestAccessPinInteractive(reason?: string): Promise<string | null> {
  if (!accessPinPromptHandler) return null;
  if (!pendingPinRequest) {
    pendingPinRequest = accessPinPromptHandler(reason).finally(() => {
      pendingPinRequest = null;
    });
  }
  return pendingPinRequest;
}

export async function apiFetch(
  input: RequestInfo | URL,
  init?: RequestInit
): Promise<Response> {
  const buildHeaders = (pinValue: string): Headers => {
    const headers = new Headers(init?.headers || undefined);
    if (pinValue) {
      headers.set("X-App-Pin", pinValue);
    }
    return headers;
  };

  let currentPin = getStoredAccessPin();
  let res = await fetch(input, {
    ...init,
    headers: buildHeaders(currentPin),
  });
  if (res.status !== 401) return res;

  // Si otra petición concurrente ya obtuvo un nuevo PIN, reintentar antes de abrir modal
  const updatedPin = getStoredAccessPin();
  if (updatedPin && updatedPin !== currentPin) {
    currentPin = updatedPin;
    res = await fetch(input, {
      ...init,
      headers: buildHeaders(currentPin),
    });
    if (res.status !== 401) return res;
  }

  let reason =
    "Esta plataforma está protegida. Ingresa el PIN de acceso autorizado para continuar.";
  if (currentPin) {
    clearStoredAccessPin();
    reason =
      "El PIN guardado ya no es válido. Ingresa nuevamente el PIN de acceso autorizado.";
  }

  for (let attempt = 0; attempt < 3; attempt++) {
    const entered = await requestAccessPinInteractive(reason);
    if (!entered) {
      return res;
    }
    setStoredAccessPin(entered);
    currentPin = entered;
    res = await fetch(input, {
      ...init,
      headers: buildHeaders(currentPin),
    });
    if (res.status !== 401) {
      return res;
    }
    clearStoredAccessPin();
    reason =
      "El PIN ingresado es incorrecto. Verifica la clave de acceso e intenta nuevamente.";
  }

  return res;
}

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
  dossier_consolidado?: ConsolidatedDossierData | null;
  cruce_expediente?: DossierCrossExamination | null;
  documentos_cache?: DocumentOut[];
  telemetria?: StrategyResponse["telemetria"] | null;
  updated_at?: string;
}

export type CaseEtapa = "BORRADOR" | "DIAGNOSTICADO" | "CON_ESTRATEGIA";

export interface CaseHistoryItem {
  case_id: string;
  materia_id: string;
  materia_nombre: string;
  canton: string;
  titulo_resumen: string;
  relato_extracto: string;
  postura: string;
  etapa_actual: CaseEtapa;
  total_documentos: number;
  total_escritos: number;
  partes_resumen: string;
  numero_proceso_satje: string;
  created_at: string;
  updated_at: string;
}

export interface CaseDetailResponse {
  case_id: string;
  materia_id: string;
  canton: string;
  relato_original: string;
  fechas_clave: string;
  documentos_disponibles: string;
  problema_juridico_actual: string;
  postura: string;
  diagnostico: DiagnosisPayload;
  investigacion?: StrategyResponse["investigacion"] | null;
  estrategia?: {
    estrategia: StrategyResponse["estrategia"];
    compliance_report: StrategyResponse["compliance_report"];
  } | null;
  refinamientos?: RefinementItem[];
  dossier_consolidado?: ConsolidatedDossierData | null;
  cruce_expediente?: DossierCrossExamination | null;
  telemetria?: StrategyResponse["telemetria"] | null;
}

export interface ActiveWorkspaceState {
  activeCaseId: string | null;
  draftCaseId: string | null;
  materiaId: string;
  canton: string;
  fechas: string;
  documentos: string;
  relato: string;
  updatedAt: string;
}

export function saveActiveWorkspaceState(
  state: Omit<ActiveWorkspaceState, "updatedAt">
): void {
  if (typeof window === "undefined") return;
  const payload: ActiveWorkspaceState = {
    ...state,
    updatedAt: new Date().toISOString(),
  };
  try {
    window.localStorage.setItem(ACTIVE_WORKSPACE_STORAGE_KEY, JSON.stringify(payload));
  } catch {
    try {
      window.sessionStorage.setItem(ACTIVE_WORKSPACE_STORAGE_KEY, JSON.stringify(payload));
    } catch {
      // Ignorar cuota excedida
    }
  }
}

export function loadActiveWorkspaceState(): ActiveWorkspaceState | null {
  if (typeof window === "undefined") return null;
  try {
    const raw =
      window.localStorage.getItem(ACTIVE_WORKSPACE_STORAGE_KEY) ||
      window.sessionStorage.getItem(ACTIVE_WORKSPACE_STORAGE_KEY);
    if (!raw) return null;
    return JSON.parse(raw) as ActiveWorkspaceState;
  } catch {
    return null;
  }
}

export function clearActiveWorkspaceState(): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.removeItem(ACTIVE_WORKSPACE_STORAGE_KEY);
    window.sessionStorage.removeItem(ACTIVE_WORKSPACE_STORAGE_KEY);
  } catch {
    // Ignorar errores de almacenamiento
  }
}

export function saveMatterWorkspaceState(
  materiaId: string,
  state: Omit<ActiveWorkspaceState, "updatedAt">
): void {
  if (typeof window === "undefined" || !materiaId) return;
  const key = `${ACTIVE_WORKSPACE_STORAGE_KEY}_${materiaId}`;
  const payload: ActiveWorkspaceState = {
    ...state,
    materiaId,
    updatedAt: new Date().toISOString(),
  };
  try {
    window.localStorage.setItem(key, JSON.stringify(payload));
  } catch {
    try {
      window.sessionStorage.setItem(key, JSON.stringify(payload));
    } catch {
      // Ignorar cuota excedida
    }
  }
  saveActiveWorkspaceState(payload);
}

export function loadMatterWorkspaceState(materiaId: string): ActiveWorkspaceState | null {
  if (typeof window === "undefined" || !materiaId) return null;
  const key = `${ACTIVE_WORKSPACE_STORAGE_KEY}_${materiaId}`;
  try {
    const raw =
      window.localStorage.getItem(key) || window.sessionStorage.getItem(key);
    if (!raw) return null;
    return JSON.parse(raw) as ActiveWorkspaceState;
  } catch {
    return null;
  }
}

export function clearMatterWorkspaceState(materiaId: string): void {
  if (typeof window === "undefined" || !materiaId) return;
  const key = `${ACTIVE_WORKSPACE_STORAGE_KEY}_${materiaId}`;
  try {
    window.localStorage.removeItem(key);
    window.sessionStorage.removeItem(key);
    const active = loadActiveWorkspaceState();
    if (active?.materiaId === materiaId) {
      clearActiveWorkspaceState();
    }
  } catch {
    // Ignorar errores de almacenamiento
  }
}

const memoryCaseSnapshots = new Map<string, CaseSessionSnapshot>();

function readSnapshotMap(): Record<string, CaseSessionSnapshot> {
  if (typeof window === "undefined") return {};
  try {
    const raw =
      window.localStorage.getItem(CASE_SNAPSHOT_STORAGE_KEY) ||
      window.sessionStorage.getItem(CASE_SNAPSHOT_STORAGE_KEY);
    return raw ? (JSON.parse(raw) as Record<string, CaseSessionSnapshot>) : {};
  } catch {
    return {};
  }
}

export function saveCaseSnapshot(snapshot: CaseSessionSnapshot): void {
  if (!snapshot.case_id) return;
  const existing = getCaseSnapshot(snapshot.case_id);
  const merged: CaseSessionSnapshot = {
    ...existing,
    ...snapshot,
    dossier_consolidado:
      snapshot.dossier_consolidado !== undefined
        ? snapshot.dossier_consolidado
        : existing?.dossier_consolidado,
    cruce_expediente:
      snapshot.cruce_expediente !== undefined
        ? snapshot.cruce_expediente
        : existing?.cruce_expediente,
    documentos_cache:
      snapshot.documentos_cache !== undefined
        ? snapshot.documentos_cache
        : existing?.documentos_cache,
    updated_at: new Date().toISOString(),
  };
  memoryCaseSnapshots.set(snapshot.case_id, merged);
  if (typeof window !== "undefined") {
    const mapObj = readSnapshotMap();
    mapObj[snapshot.case_id] = merged;
    const entries = Object.entries(mapObj).sort((a, b) =>
      String(b[1]?.updated_at || "").localeCompare(String(a[1]?.updated_at || ""))
    );
    const trimmed = Object.fromEntries(entries.slice(0, 30));
    const tryPersist = (obj: Record<string, CaseSessionSnapshot>): boolean => {
      const serialized = JSON.stringify(obj);
      try {
        window.localStorage.setItem(CASE_SNAPSHOT_STORAGE_KEY, serialized);
        return true;
      } catch {
        try {
          window.sessionStorage.setItem(CASE_SNAPSHOT_STORAGE_KEY, serialized);
          return true;
        } catch {
          return false;
        }
      }
    };

    if (!tryPersist(trimmed)) {
      // Si se excede cuota de navegador, conservar documentos_cache solo para el caso activo
      const slimmed = Object.fromEntries(
        Object.entries(trimmed).map(([k, v]) =>
          k === snapshot.case_id ? [k, v] : [k, { ...v, documentos_cache: undefined }]
        )
      );
      if (!tryPersist(slimmed)) {
        const noDocsCache = Object.fromEntries(
          Object.entries(slimmed).map(([k, v]) => [k, { ...v, documentos_cache: undefined }])
        );
        tryPersist(noDocsCache);
      }
    }
  }
}

export function getCaseSnapshot(caseId: string): CaseSessionSnapshot | null {
  const fromMem = memoryCaseSnapshots.get(caseId);
  if (fromMem) return fromMem;
  if (typeof window !== "undefined") {
    const mapObj = readSnapshotMap();
    if (mapObj[caseId]) {
      memoryCaseSnapshots.set(caseId, mapObj[caseId]);
      return mapObj[caseId];
    }
  }
  return null;
}

export function getAllCaseSnapshots(): CaseSessionSnapshot[] {
  const combined: Record<string, CaseSessionSnapshot> =
    typeof window !== "undefined" ? { ...readSnapshotMap() } : {};
  memoryCaseSnapshots.forEach((v, k) => {
    combined[k] = v;
  });
  return Object.values(combined).sort((a, b) =>
    String(b?.updated_at || "").localeCompare(String(a?.updated_at || ""))
  );
}

export function removeCaseSnapshot(caseId: string): void {
  if (!caseId) return;
  memoryCaseSnapshots.delete(caseId);
  if (typeof window !== "undefined") {
    try {
      const mapObj = readSnapshotMap();
      if (caseId in mapObj) {
        delete mapObj[caseId];
        const serialized = JSON.stringify(mapObj);
        try {
          window.localStorage.setItem(CASE_SNAPSHOT_STORAGE_KEY, serialized);
        } catch {
          // Ignorar error de cuota
        }
        try {
          window.sessionStorage.setItem(CASE_SNAPSHOT_STORAGE_KEY, serialized);
        } catch {
          // Ignorar error de cuota
        }
      }
    } catch {
      // Ignorar errores de almacenamiento
    }
  }
}

export function removeCaseSnapshotsByMatter(materiaId: string): void {
  if (!materiaId) return;
  memoryCaseSnapshots.forEach((snap, k) => {
    if (snap?.materia_id === materiaId) {
      memoryCaseSnapshots.delete(k);
    }
  });
  if (typeof window !== "undefined") {
    try {
      const mapObj = readSnapshotMap();
      let changed = false;
      Object.keys(mapObj).forEach((k) => {
        if (mapObj[k]?.materia_id === materiaId) {
          delete mapObj[k];
          changed = true;
        }
      });
      if (changed) {
        const serialized = JSON.stringify(mapObj);
        try {
          window.localStorage.setItem(CASE_SNAPSHOT_STORAGE_KEY, serialized);
        } catch {
          // Ignorar error de cuota
        }
        try {
          window.sessionStorage.setItem(CASE_SNAPSHOT_STORAGE_KEY, serialized);
        } catch {
          // Ignorar error de cuota
        }
      }
    } catch {
      // Ignorar errores de almacenamiento
    }
    clearMatterWorkspaceState(materiaId);
  }
}

export function clearAllCaseSnapshots(): void {
  memoryCaseSnapshots.clear();
  if (typeof window !== "undefined") {
    try {
      window.localStorage.removeItem(CASE_SNAPSHOT_STORAGE_KEY);
      window.sessionStorage.removeItem(CASE_SNAPSHOT_STORAGE_KEY);
      Object.keys(MATTER_LABEL_MAP).forEach((mid) => {
        window.localStorage.removeItem(`${ACTIVE_WORKSPACE_STORAGE_KEY}_${mid}`);
        window.sessionStorage.removeItem(`${ACTIVE_WORKSPACE_STORAGE_KEY}_${mid}`);
      });
    } catch {
      // Ignorar errores de almacenamiento
    }
  }
}

async function rehidratarCasoSiFalta(caseId: string): Promise<boolean> {
  const snapshot = getCaseSnapshot(caseId);
  if (!snapshot) return false;
  try {
    const res = await apiFetch(`${API_BASE}/api/v1/casos/rehidratar`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...snapshot,
        documentos: snapshot.documentos_cache,
      }),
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
      const res = await apiFetch(url, { cache: "no-store" });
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

const MATTER_LABEL_MAP: Record<string, string> = {
  civil_sucesiones: "Civil y Sucesiones",
  familia_ninez: "Familia, Niñez y Adolescencia",
  laboral: "Laboral",
  penal_vif: "Penal y Violencia",
  transito: "Tránsito y Transporte",
  administrativo: "Administrativo",
  constitucional: "Constitucional",
  mercantil_inquilinato: "Mercantil e Inquilinato",
};

function snapshotToHistoryItem(snap: CaseSessionSnapshot): CaseHistoryItem {
  const hasStrategy = Boolean(snap.estrategia && snap.investigacion);
  const hasDiag = Boolean(
    snap.diagnostico &&
      Array.isArray(snap.diagnostico.hechos_relevantes) &&
      snap.diagnostico.hechos_relevantes.length > 0
  );
  const etapa: CaseEtapa = hasStrategy
    ? "CON_ESTRATEGIA"
    : hasDiag
    ? "DIAGNOSTICADO"
    : "BORRADOR";

  const relatoClean = (snap.relato_original || "").replace(/\s+/g, " ").trim();
  const titulo =
    (snap.problema_juridico_actual || "").trim() ||
    (relatoClean ? `${relatoClean.slice(0, 110)}${relatoClean.length > 110 ? "..." : ""}` : "") ||
    `Expediente en borrador — ${MATTER_LABEL_MAP[snap.materia_id] || snap.materia_id}`;

  const actorNom = (snap.dossier_consolidado?.datos_accionante_o_actor?.nombres_completos || "").trim();
  const demNom = (snap.dossier_consolidado?.datos_accionado_o_demandado?.nombres_completos || "").trim();
  const partes = [actorNom, demNom].filter((x) => x && x.toUpperCase() !== "N/D").join(" vs. ");
  const satje = (snap.dossier_consolidado?.datos_proceso?.numero_proceso_satje || "").trim();

  return {
    case_id: snap.case_id,
    materia_id: snap.materia_id,
    materia_nombre: MATTER_LABEL_MAP[snap.materia_id] || snap.materia_id,
    canton: snap.canton || "",
    titulo_resumen: titulo,
    relato_extracto:
      relatoClean.length > 180 ? `${relatoClean.slice(0, 180)}...` : relatoClean,
    postura: snap.postura || "",
    etapa_actual: etapa,
    total_documentos: Array.isArray(snap.documentos_cache)
      ? snap.documentos_cache.length
      : 0,
    total_escritos: 0,
    partes_resumen: partes,
    numero_proceso_satje: satje,
    created_at: snap.updated_at || "",
    updated_at: snap.updated_at || "",
  };
}

export function matchMatterIdFromHint(
  hint: string,
  matters: LegalMatter[]
): LegalMatter | null {
  if (!matters.length) return null;
  const low = (hint || "").toLowerCase();
  const findById = (id: string) => matters.find((m) => m.id === id) || null;
  if (low.includes("transito") || low.includes("tránsito") || low.includes("lottstv")) {
    return findById("transito");
  }
  if (low.includes("laboral") || low.includes("trabajo") || low.includes("losep") || low.includes("loei")) {
    return findById("laboral");
  }
  if (low.includes("penal") || low.includes("coip") || low.includes("violencia")) {
    return findById("penal_vif");
  }
  if (low.includes("familia") || low.includes("niñez") || low.includes("ninez") || low.includes("cona")) {
    return findById("familia_ninez");
  }
  if (low.includes("administrativo") || low.includes("coa") || low.includes("losncp")) {
    return findById("administrativo");
  }
  if (low.includes("constitucional") || low.includes("logjcc")) {
    return findById("constitucional");
  }
  if (low.includes("mercantil") || low.includes("inquilinato") || low.includes("comercio")) {
    return findById("mercantil_inquilinato");
  }
  if (low.includes("civil") || low.includes("cogep") || low.includes("sucesion")) {
    return findById("civil_sucesiones");
  }
  return matters[0];
}

export async function fetchResumenMateriasCasos(): Promise<Record<string, number>> {
  const counts: Record<string, number> = {};
  let serverIds: Set<string> | null = null;
  try {
    const res = await fetchWithWakeupRetry(`${API_BASE}/api/v1/casos/resumen-materias`, 2);
    if (res.ok) {
      const data = (await res.json()) as { counts?: Record<string, number> };
      if (data?.counts) {
        Object.entries(data.counts).forEach(([mid, cnt]) => {
          counts[mid] = Number(cnt) || 0;
        });
      }
      serverIds = new Set();
    }
  } catch {
    // Continuar con conteo local si el backend está despertando
  }

  // Combinar conteo de snapshots locales si aún no hay registros en backend (ej. reinicio Render)
  const localByMatter: Record<string, number> = {};
  getAllCaseSnapshots().forEach((snap) => {
    if (snap?.materia_id) {
      localByMatter[snap.materia_id] = (localByMatter[snap.materia_id] || 0) + 1;
    }
  });
  Object.entries(localByMatter).forEach(([mid, localCnt]) => {
    if (!serverIds || (counts[mid] || 0) < localCnt) {
      counts[mid] = Math.max(counts[mid] || 0, localCnt);
    }
  });

  return counts;
}

export async function fetchHistorialCasos(
  q: string = "",
  limit: number = 80,
  materiaId: string = ""
): Promise<CaseHistoryItem[]> {
  const qs = new URLSearchParams({ limit: String(limit) });
  const cleanQ = q.trim();
  const cleanMateria = materiaId.trim();
  if (cleanQ) qs.set("q", cleanQ);
  if (cleanMateria) qs.set("materia_id", cleanMateria);

  let serverItems: CaseHistoryItem[] = [];
  try {
    const res = await fetchWithWakeupRetry(`${API_BASE}/api/v1/casos?${qs.toString()}`, 2);
    if (res.ok) {
      serverItems = (await res.json()) as CaseHistoryItem[];
    }
  } catch {
    // Continuar con snapshots locales si el backend no responde temporalmente
  }

  const seen = new Set(serverItems.map((it) => it.case_id));
  const localSnaps = getAllCaseSnapshots()
    .filter((snap) => {
      if (!snap || !snap.case_id || seen.has(snap.case_id)) return false;
      if (cleanMateria && snap.materia_id !== cleanMateria) return false;
      return true;
    })
    .map(snapshotToHistoryItem)
    .filter((it) => {
      if (!cleanQ) return true;
      const needle = cleanQ.toLowerCase();
      return (
        it.titulo_resumen.toLowerCase().includes(needle) ||
        it.relato_extracto.toLowerCase().includes(needle) ||
        it.materia_nombre.toLowerCase().includes(needle) ||
        it.canton.toLowerCase().includes(needle) ||
        it.partes_resumen.toLowerCase().includes(needle) ||
        it.numero_proceso_satje.toLowerCase().includes(needle) ||
        it.case_id.toLowerCase().includes(needle)
      );
    });

  return [...serverItems, ...localSnaps].sort((a, b) =>
    String(b.updated_at || b.created_at || "").localeCompare(
      String(a.updated_at || a.created_at || "")
    )
  );
}

export async function obtenerCaso(caseId: string): Promise<CaseDetailResponse> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    apiFetch(`${API_BASE}/api/v1/casos/${encodeURIComponent(caseId)}`, {
      cache: "no-store",
    })
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `No se pudo recuperar el caso (HTTP ${res.status}).`);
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
  const res = await apiFetch(`${API_BASE}/api/v1/casos/borrador`, {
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

export async function actualizarCasoBorrador(
  caseId: string,
  payload: {
    materia_id: string;
    canton?: string;
    relato_hechos?: string;
    fechas_clave?: string;
    documentos_disponibles?: string;
  }
): Promise<void> {
  if (!caseId) return;
  saveCaseSnapshot({
    case_id: caseId,
    materia_id: payload.materia_id,
    canton: payload.canton || "Quito",
    relato_original: payload.relato_hechos || "",
    fechas_clave: payload.fechas_clave || "",
    documentos_disponibles: payload.documentos_disponibles || "",
    problema_juridico_actual: "",
  });
  try {
    await apiFetch(`${API_BASE}/api/v1/casos/${encodeURIComponent(caseId)}/borrador`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  } catch {
    // El snapshot local ya quedó respaldado
  }
}

export async function eliminarCasoHistorial(
  caseId: string,
  materiaIdHint?: string
): Promise<void> {
  const existingSnap = getCaseSnapshot(caseId);
  const matterId = materiaIdHint || existingSnap?.materia_id || "";

  const res = await apiFetch(`${API_BASE}/api/v1/casos/${encodeURIComponent(caseId)}`, {
    method: "DELETE",
  });
  if (!res.ok && res.status !== 404) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `No se pudo eliminar el proceso (HTTP ${res.status}).`);
  }
  removeCaseSnapshot(caseId);
  const ws = loadActiveWorkspaceState();
  if (ws && (ws.activeCaseId === caseId || ws.draftCaseId === caseId)) {
    clearActiveWorkspaceState();
  }
  if (matterId) {
    const mws = loadMatterWorkspaceState(matterId);
    if (mws && (mws.activeCaseId === caseId || mws.draftCaseId === caseId)) {
      clearMatterWorkspaceState(matterId);
    }
  }
}

export async function eliminarTodoHistorialCasos(materiaId?: string): Promise<{
  deleted: boolean;
  total_eliminados: number;
}> {
  const cleanMateria = (materiaId || "").trim();
  const qs = cleanMateria ? `?materia_id=${encodeURIComponent(cleanMateria)}` : "";
  const res = await apiFetch(`${API_BASE}/api/v1/casos${qs}`, {
    method: "DELETE",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(
      err.detail || `No se pudo vaciar el historial de procesos (HTTP ${res.status}).`
    );
  }
  const data = (await res.json()) as { deleted: boolean; total_eliminados: number };
  if (cleanMateria) {
    removeCaseSnapshotsByMatter(cleanMateria);
    clearMatterWorkspaceState(cleanMateria);
  } else {
    clearAllCaseSnapshots();
    clearActiveWorkspaceState();
  }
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
  const timer = setTimeout(() => controller.abort(), 120000);
  try {
    const res = await apiFetch(`${API_BASE}/api/v1/casos/diagnosticar`, {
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
      throw new Error("Tiempo de espera agotado (120s) al ejecutar el diagnóstico.");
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
    apiFetch(`${API_BASE}/api/v1/casos/${caseId}/problema`, {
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
  const timer = setTimeout(() => controller.abort(), 140000);
  try {
    const res = await fetchWithCaseRehydrate(caseId, () =>
      apiFetch(`${API_BASE}/api/v1/casos/${caseId}/estrategia`, {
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
        "Tiempo de espera agotado (140s) al construir la estrategia. Intenta nuevamente."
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
    apiFetch(`${API_BASE}/api/v1/casos/${caseId}/preguntar`, {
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

function compactDocumentForCache(doc: DocumentOut): DocumentOut {
  return {
    ...doc,
    texto_extraido: (doc.texto_extraido || "").slice(0, 18000),
    hechos_verificables: Array.isArray(doc.hechos_verificables)
      ? doc.hechos_verificables.slice(0, 20)
      : [],
    citas_literales_relevantes: Array.isArray(doc.citas_literales_relevantes)
      ? doc.citas_literales_relevantes.slice(0, 12)
      : [],
  };
}

function syncSnapshotDossier(
  caseId: string,
  updates: {
    dossier?: ConsolidatedDossierData | null;
    cruce?: DossierCrossExamination | null;
    docs?: DocumentOut[];
    addedDoc?: DocumentOut;
    removedDocId?: string;
  }
): void {
  if (!caseId) return;
  const existing = getCaseSnapshot(caseId);
  const activeWs = loadActiveWorkspaceState();
  const baseSnapshot: CaseSessionSnapshot = existing || {
    case_id: caseId,
    materia_id: activeWs?.materiaId || "civil",
    canton: activeWs?.canton || "Quito",
    relato_original: activeWs?.relato || "",
    fechas_clave: activeWs?.fechas || "",
    documentos_disponibles: activeWs?.documentos || "",
    problema_juridico_actual: "",
  };

  let nextDocs = baseSnapshot.documentos_cache
    ? [...baseSnapshot.documentos_cache]
    : undefined;
  if (Array.isArray(updates.docs)) {
    nextDocs = updates.docs.map(compactDocumentForCache);
  } else if (updates.addedDoc) {
    const compacted = compactDocumentForCache(updates.addedDoc);
    const prev = nextDocs || [];
    nextDocs = [compacted, ...prev.filter((d) => d.id !== compacted.id)];
  } else if (updates.removedDocId && nextDocs) {
    nextDocs = nextDocs.filter((d) => d.id !== updates.removedDocId);
  }

  saveCaseSnapshot({
    ...baseSnapshot,
    dossier_consolidado:
      updates.dossier !== undefined
        ? updates.dossier
        : baseSnapshot.dossier_consolidado,
    cruce_expediente:
      updates.cruce !== undefined
        ? updates.cruce
        : baseSnapshot.cruce_expediente,
    documentos_cache: nextDocs,
  });

  if (typeof window !== "undefined" && updates.dossier) {
    window.dispatchEvent(
      new CustomEvent("app:dossier-updated", {
        detail: { caseId, dossier: updates.dossier },
      })
    );
  }
}

export async function fetchDocumentosCaso(caseId: string): Promise<DossierListResponse> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    apiFetch(`${API_BASE}/api/v1/casos/${caseId}/documentos`, {
      cache: "no-store",
    })
  );
  if (!res.ok) throw new Error("No se pudieron cargar los documentos del expediente.");
  const data = (await res.json()) as DossierListResponse;
  syncSnapshotDossier(caseId, {
    dossier: data.dossier_consolidado,
    cruce: data.cruce_expediente,
    docs: data.documentos,
  });
  return data;
}

export async function fetchDossierConsolidado(
  caseId: string
): Promise<ConsolidatedDossierData> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    apiFetch(`${API_BASE}/api/v1/casos/${caseId}/dossier-consolidado`, {
      cache: "no-store",
    })
  );
  if (!res.ok) throw new Error("No se pudo cargar la ficha consolidada del expediente.");
  const data = (await res.json()) as ConsolidatedDossierData;
  syncSnapshotDossier(caseId, { dossier: data });
  return data;
}

export async function actualizarDossierConsolidado(
  caseId: string,
  payload: ConsolidatedDossierData
): Promise<ConsolidatedDossierData> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    apiFetch(`${API_BASE}/api/v1/casos/${caseId}/dossier-consolidado`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
  );
  if (!res.ok) throw new Error("No se pudo actualizar la ficha consolidada del expediente.");
  const data = (await res.json()) as ConsolidatedDossierData;
  syncSnapshotDossier(caseId, { dossier: data });
  return data;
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
  const timer = setTimeout(() => controller.abort(), 120000);
  try {
    const res = await fetchWithCaseRehydrate(caseId, () =>
      apiFetch(`${API_BASE}/api/v1/casos/${caseId}/documentos`, {
        method: "POST",
        body: buildForm(),
        signal: controller.signal,
      })
    );
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.error_llm || err.detail || "No se pudo procesar el documento.");
    }
    const data = (await res.json()) as DocumentUploadResponse;
    syncSnapshotDossier(caseId, {
      dossier: data.dossier_consolidado,
      cruce: data.cruce_expediente,
      addedDoc: data.documento,
    });
    return data;
  } catch (err) {
    if (err instanceof Error && err.name === "AbortError") {
      throw new Error(
        "Tiempo de espera agotado (120s) procesando el archivo. Verifica que el Backend esté despierto o intenta con un PDF digital / archivo más pequeño."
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
    apiFetch(`${API_BASE}/api/v1/casos/${caseId}/documentos/${docId}`, {
      method: "DELETE",
    })
  );
  if (!res.ok) throw new Error("No se pudo eliminar el documento.");
  const data = (await res.json()) as {
    deleted: boolean;
    cruce_expediente: DossierCrossExamination | null;
    dossier_consolidado?: ConsolidatedDossierData | null;
  };
  syncSnapshotDossier(caseId, {
    dossier: data.dossier_consolidado,
    cruce: data.cruce_expediente,
    removedDocId: docId,
  });
  return data;
}

export async function recalcularCruceCaso(
  caseId: string
): Promise<DossierCrossExamination> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    apiFetch(`${API_BASE}/api/v1/casos/${caseId}/documentos/cruce`, {
      method: "POST",
    })
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.error_llm || err.detail || "Error al recalcular el cruce del expediente.");
  }
  const data = (await res.json()) as DossierCrossExamination;
  syncSnapshotDossier(caseId, { cruce: data });
  return data;
}

export async function rediagnosticarConDocumentos(
  caseId: string
): Promise<DiagnosisResponse> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    apiFetch(`${API_BASE}/api/v1/casos/${caseId}/rediagnosticar`, {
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
  vulnerabilidades_y_blindaje?: VulnerabilidadYBlindaje[];
  auto_correcciones_abogado_diablo?: string[];
  model_used: string;
  created_at: string;
  updated_at: string;
}

function extractFilenameFromDisposition(
  disposition: string | null,
  fallback: string
): string {
  if (!disposition) return fallback;
  const utf8Match = disposition.match(/filename\*=UTF-8''([^;\n]+)/i);
  if (utf8Match?.[1]) {
    try {
      const decoded = decodeURIComponent(utf8Match[1].trim().replace(/['"]/g, ""));
      if (decoded) return decoded;
    } catch {
      // Continuar con filename estándar
    }
  }
  const plainMatch = disposition.match(/filename="?([^";\n]+)"?/i);
  if (plainMatch?.[1]) {
    const clean = plainMatch[1].trim();
    if (clean) return clean;
  }
  return fallback;
}

function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => window.URL.revokeObjectURL(url), 2000);
}

export async function fetchTiposEscrito(
  materiaId: string,
  postura?: PosturaLitigio
): Promise<PleadingTypeInfo[]> {
  const qs = new URLSearchParams({ materia_id: materiaId });
  if (postura) qs.set("postura", postura);
  const res = await apiFetch(`${API_BASE}/api/v1/escritos/tipos?${qs.toString()}`, {
    cache: "no-store",
  });
  if (!res.ok) throw new Error("No se pudieron cargar los tipos de escrito compatibles.");
  return res.json();
}

export async function fetchEscritosCaso(caseId: string): Promise<PleadingOut[]> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    apiFetch(`${API_BASE}/api/v1/casos/${caseId}/escritos`, {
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
    dossier_consolidado_override?: ConsolidatedDossierData | null;
  }
): Promise<PleadingOut> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 120000);
  try {
    const snapshotDossier = getCaseSnapshot(caseId)?.dossier_consolidado ?? null;
    const requestPayload =
      payload.dossier_consolidado_override === undefined ||
      payload.dossier_consolidado_override === null
        ? { ...payload, dossier_consolidado_override: snapshotDossier }
        : payload;
    const res = await fetchWithCaseRehydrate(caseId, () =>
      apiFetch(`${API_BASE}/api/v1/casos/${caseId}/escritos/generar`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(requestPayload),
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
      throw new Error("Tiempo de espera agotado (120s) redactando el escrito. Intenta nuevamente.");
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
    apiFetch(`${API_BASE}/api/v1/casos/${caseId}/escritos/${escritoId}`, {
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

export type ModoEdicionEscrito = "AUTO" | "AUMENTAR" | "QUITAR" | "CORREGIR";

export async function modificarEscritoProcesal(
  caseId: string,
  escritoId: string,
  payload: {
    instruccion: string;
    modo_edicion?: ModoEdicionEscrito;
    contenido_actual_markdown?: string;
  }
): Promise<PleadingOut> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 120000);
  try {
    const res = await fetchWithCaseRehydrate(caseId, () =>
      apiFetch(`${API_BASE}/api/v1/casos/${caseId}/escritos/${escritoId}/modificar`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          instruccion: payload.instruccion,
          modo_edicion: payload.modo_edicion || "AUTO",
          contenido_actual_markdown: payload.contenido_actual_markdown,
        }),
        signal: controller.signal,
      })
    );
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(
        err.error_llm || err.detail || `Error HTTP ${res.status} al modificar el escrito.`
      );
    }
    return res.json();
  } catch (err) {
    if (err instanceof Error && err.name === "AbortError") {
      throw new Error("Tiempo de espera agotado (120s) modificando el escrito. Intenta nuevamente.");
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

export async function exportarEscritoDocx(
  caseId: string,
  escritoId: string
): Promise<void> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    apiFetch(`${API_BASE}/api/v1/casos/${caseId}/escritos/${escritoId}/exportar-docx`)
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `No se pudo exportar el escrito a Word (HTTP ${res.status}).`);
  }
  const blob = await res.blob();
  if (!blob || blob.size === 0) {
    throw new Error("El archivo Word generado está vacío. Intenta nuevamente.");
  }
  const filename = extractFilenameFromDisposition(
    res.headers.get("content-disposition"),
    `escrito_${escritoId.slice(0, 8)}.docx`
  );
  triggerBlobDownload(blob, filename);
}

export async function exportarDocx(caseId: string): Promise<void> {
  const res = await fetchWithCaseRehydrate(caseId, () =>
    apiFetch(`${API_BASE}/api/v1/casos/${caseId}/exportar-docx`)
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `No se pudo exportar el documento Word (HTTP ${res.status}).`);
  }
  const blob = await res.blob();
  if (!blob || blob.size === 0) {
    throw new Error("El dictamen Word generado está vacío. Intenta nuevamente.");
  }
  const filename = extractFilenameFromDisposition(
    res.headers.get("content-disposition"),
    `dictamen_estrategico_${caseId.slice(0, 8)}.docx`
  );
  triggerBlobDownload(blob, filename);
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

export async function fetchBibliotecaPdfBlobUrl(slug: string): Promise<string> {
  const res = await apiFetch(getBibliotecaPdfUrl(slug), { cache: "no-store" });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(
      err.detail || `No se pudo cargar el documento PDF oficial (HTTP ${res.status}).`
    );
  }
  const blob = await res.blob();
  if (!blob || blob.size === 0) {
    throw new Error("El PDF recibido del servidor está vacío.");
  }
  return window.URL.createObjectURL(blob);
}

export async function descargarPdfBiblioteca(
  slug: string,
  fallbackFilename?: string
): Promise<void> {
  const res = await apiFetch(getBibliotecaPdfDownloadUrl(slug), { cache: "no-store" });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(
      err.detail || `No se pudo descargar el PDF oficial (HTTP ${res.status}).`
    );
  }
  const blob = await res.blob();
  if (!blob || blob.size === 0) {
    throw new Error("El archivo PDF recibido está vacío.");
  }
  const filename = extractFilenameFromDisposition(
    res.headers.get("content-disposition"),
    fallbackFilename || `${slug}.pdf`
  );
  triggerBlobDownload(blob, filename);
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
  const res = await apiFetch(`${API_BASE}/api/v1/biblioteca/resolver`, {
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
  const res = await apiFetch(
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
  verificacion_literal?: string;
  extracto_verificado?: string;
  url_fuente?: string | null;
}

export interface MapaNormativoItem {
  eje_normativo: string;
  cuerpo_legal: string;
  slug_biblioteca: string;
  articulos_exactos: string;
  aplicacion_exacta_al_caso: string;
  extracto_verificado?: string;
  estado_vigencia: EstadoVigenciaNorma;
  verificacion_literal?: string;
  url_fuente?: string | null;
}

export interface AlcanceYLimitesReales {
  que_si_produce_o_gana: string[];
  que_no_produce_y_riesgos: string[];
}

export interface HojaRutaEstrategicaItem {
  fase: string;
  titulo: string;
  actuaciones_concretas: string[];
  fundamento_legal?: string;
  limites_recursivos?: string;
}

export interface QuickConsultResponse {
  id: string;
  parent_id?: string | null;
  pregunta: string;
  materia_detectada: string;
  tipo_consulta: TipoConsultaRapida;
  nota_factica_preliminar?: string;
  respuesta_directa: string;
  mapa_normativo_exacto?: MapaNormativoItem[];
  diagnostico_tecnico_procesal?: string;
  alcance_y_limites_reales?: AlcanceYLimitesReales | null;
  hoja_de_ruta_estrategica?: HojaRutaEstrategicaItem[];
  regimenes_o_supuestos: string[];
  tabla_escalas_o_comparativa?: TablaEscalasComparativa | null;
  procedimiento_paso_a_paso: PasoProcedimiento[];
  base_legal_exacta: BaseLegalExacta[];
  requisitos_y_plazos_clave: string[];
  alertas_practicas: string[];
  jurisprudencia_citada?: JurisprudenciaRefinamiento[];
  evaluacion_realismo_y_alternativas?: AlcanceYRealismoJuridico | null;
  alertas_exactitud_normativa?: string[];
  verificado_en_vivo: boolean;
  modelo_usado?: string;
  thinking_level_usado?: string;
  articulos_verificados_count?: number;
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
  modelo_usado?: string;
  latencia_ms: number;
  created_at: string;
}

export interface StoredQuickConsultState {
  pregunta: string;
  materiaOpcional: string;
  activeResult: QuickConsultResponse | null;
}

export function saveQuickConsultState(state: StoredQuickConsultState): void {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.setItem(QUICK_CONSULT_STORAGE_KEY, JSON.stringify(state));
  } catch {
    // Ignorar cuota de almacenamiento
  }
}

export function loadQuickConsultState(): StoredQuickConsultState | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.sessionStorage.getItem(QUICK_CONSULT_STORAGE_KEY);
    return raw ? (JSON.parse(raw) as StoredQuickConsultState) : null;
  } catch {
    return null;
  }
}

export async function ejecutarConsultaRapida(
  payload: QuickConsultRequest
): Promise<QuickConsultResponse> {
  const res = await apiFetch(`${API_BASE}/api/v1/consultas-rapidas`, {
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
  const res = await apiFetch(`${API_BASE}/api/v1/consultas-rapidas?${params.toString()}`, {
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
  const res = await apiFetch(
    `${API_BASE}/api/v1/consultas-rapidas/${encodeURIComponent(consultId)}`,
    { cache: "no-store" }
  );
  if (!res.ok) {
    throw new Error("No se pudo recuperar la consulta seleccionada.");
  }
  return res.json();
}

export async function exportarConsultaRapidaDocx(consultId: string): Promise<void> {
  const res = await apiFetch(
    `${API_BASE}/api/v1/consultas-rapidas/${encodeURIComponent(consultId)}/exportar-docx`,
    { method: "GET" }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "No se pudo generar el informe en Word (.docx).");
  }
  const blob = await res.blob();
  const url = window.URL.createObjectURL(blob);
  try {
    const a = document.createElement("a");
    a.href = url;
    a.download = `analisis_juridico_${consultId.slice(0, 8)}.docx`;
    document.body.appendChild(a);
    a.click();
    a.remove();
  } finally {
    window.URL.revokeObjectURL(url);
  }
}

export async function eliminarConsultaRapida(consultId: string): Promise<void> {
  const res = await apiFetch(
    `${API_BASE}/api/v1/consultas-rapidas/${encodeURIComponent(consultId)}`,
    { method: "DELETE" }
  );
  if (!res.ok) {
    throw new Error("No se pudo eliminar la consulta del historial.");
  }
}


