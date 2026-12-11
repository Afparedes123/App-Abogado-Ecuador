"use client";

import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  BookOpen,
  CheckCircle2,
  FilePlus2,
  History,
  RefreshCw,
  Scale,
  Zap,
} from "lucide-react";
import {
  actualizarCasoBorrador,
  clearActiveWorkspaceState,
  construirEstrategia,
  crearCasoBorrador,
  diagnosticarCaso,
  eliminarCasoHistorial,
  eliminarTodoHistorialCasos,
  fetchDocumentosCaso,
  fetchHistorialCasos,
  fetchMaterias,
  getCaseSnapshot,
  loadActiveWorkspaceState,
  obtenerCaso,
  rediagnosticarConDocumentos,
  saveActiveWorkspaceState,
  saveCaseSnapshot,
  type CaseHistoryItem,
  type DiagnosisResponse,
  type LegalMatter,
  type PosturaLitigio,
  type QuickConsultResponse,
  type RefinementItem,
  type StrategyResponse,
} from "@/lib/api";
import { MatterBoard } from "@/components/MatterBoard";
import { CaseIntakeForm } from "@/components/CaseIntakeForm";
import { DiagnosisReviewPanel } from "@/components/DiagnosisReviewPanel";
import { StrategyViewer } from "@/components/StrategyViewer";
import { LegalLibraryViewer } from "@/components/LegalLibraryViewer";
import { QuickConsultWorkspace } from "@/components/QuickConsultWorkspace";
import { ProcessHistoryPanel } from "@/components/ProcessHistoryPanel";

function matchMatterIdFromHint(hint: string, matters: LegalMatter[]): LegalMatter | null {
  if (!matters.length) return null;
  const low = hint.toLowerCase();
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

export default function HomePage() {
  const [materias, setMaterias] = useState<LegalMatter[]>([]);
  const [selectedMatter, setSelectedMatter] = useState<LegalMatter | null>(null);
  const [diagnosis, setDiagnosis] = useState<DiagnosisResponse | null>(null);
  const [strategy, setStrategy] = useState<StrategyResponse | null>(null);
  const [draftRelato, setDraftRelato] = useState("");
  const [draftCanton, setDraftCanton] = useState("Quito");
  const [draftFechas, setDraftFechas] = useState("");
  const [draftDocumentos, setDraftDocumentos] = useState("");
  const [draftCaseId, setDraftCaseId] = useState<string | null>(null);
  const [activeSection, setActiveSection] = useState<"casos" | "consultas" | "biblioteca">("casos");
  const [workspaceResetNonce, setWorkspaceResetNonce] = useState(0);
  const draftPromiseRef = useRef<Promise<string> | null>(null);
  const workspaceHydratedRef = useRef(false);

  const [historyItems, setHistoryItems] = useState<CaseHistoryItem[]>([]);
  const [historyFilter, setHistoryFilter] = useState("");
  const [showHistory, setShowHistory] = useState(false);
  const historyToggledByUserRef = useRef(false);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [openingCaseId, setOpeningCaseId] = useState<string | null>(null);
  const [deletingCaseId, setDeletingCaseId] = useState<string | null>(null);
  const [clearingHistory, setClearingHistory] = useState(false);
  const [historyBanner, setHistoryBanner] = useState<string | null>(null);

  const [loadingMaterias, setLoadingMaterias] = useState(true);
  const [loadingDiagnosis, setLoadingDiagnosis] = useState(false);
  const [refreshingDiagnosis, setRefreshingDiagnosis] = useState(false);
  const [loadingStrategy, setLoadingStrategy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const activeCaseId = strategy?.case_id || diagnosis?.case_id || draftCaseId || null;

  const refreshCaseHistory = async (q: string = historyFilter) => {
    setLoadingHistory(true);
    try {
      const items = await fetchHistorialCasos(q, 80);
      setHistoryItems(items);
      if (items.length > 0 && !historyToggledByUserRef.current && !q.trim()) {
        setShowHistory(true);
      }
    } catch {
      // Conservar lista actual si falla lectura puntual
    } finally {
      setLoadingHistory(false);
    }
  };

  const applyCaseSnapshotToUI = (
    snap: NonNullable<ReturnType<typeof getCaseSnapshot>>,
    matterList: LegalMatter[]
  ) => {
    const matched = matterList.find((m) => m.id === snap.materia_id) || matterList[0];
    if (matched) setSelectedMatter(matched);
    setDraftCanton(snap.canton || "Quito");
    setDraftFechas(snap.fechas_clave || "");
    setDraftDocumentos(snap.documentos_disponibles || "");
    setDraftRelato(snap.relato_original || "");
    lastIntakeRef.current = {
      relato_hechos: snap.relato_original || "",
      fechas_clave: snap.fechas_clave || "",
      canton: snap.canton || "Quito",
      documentos_disponibles: snap.documentos_disponibles || "",
    };

    const diagPayload = snap.diagnostico;
    const hasValidDiag = Boolean(
      diagPayload &&
        Array.isArray(diagPayload.hechos_relevantes) &&
        diagPayload.hechos_relevantes.length > 0
    );

    setDraftCaseId(snap.case_id);
    if (hasValidDiag && diagPayload && matched) {
      setDiagnosis({
        case_id: snap.case_id,
        materia_id: matched.id,
        materia_nombre: matched.nombre,
        canton: snap.canton || "Quito",
        diagnostico: diagPayload,
        problema_juridico_actual:
          snap.problema_juridico_actual || diagPayload.problema_juridico_principal,
        provider_mode: "sesion_recuperada",
        auditoria_trampas_procesales: diagPayload.auditoria_trampas_procesales ?? null,
      });
    } else {
      setDiagnosis(null);
    }

    if (snap.estrategia && snap.investigacion && matched) {
      setStrategy({
        case_id: snap.case_id,
        materia_id: matched.id,
        materia_nombre: matched.nombre,
        canton: snap.canton || "Quito",
        postura: (snap.postura as PosturaLitigio) || "ACCIONANTE",
        problema_juridico: snap.problema_juridico_actual,
        investigacion: snap.investigacion,
        estrategia: snap.estrategia.estrategia,
        compliance_report: snap.estrategia.compliance_report,
        refinamientos: snap.refinamientos || [],
        telemetria: snap.telemetria || {
          stage_timings_ms: {},
          total_latency_ms: 0,
          total_tokens: 0,
          cache_hits: 0,
          cache_misses: 0,
          provider_mode: "sesion_recuperada",
        },
        resolucion_antinomias: snap.estrategia.estrategia.resolucion_antinomias ?? null,
        estrategia_dual_planes: snap.estrategia.estrategia.estrategia_dual_planes ?? null,
        estrategia_audiencia: snap.estrategia.estrategia.estrategia_audiencia ?? null,
        vulnerabilidades_y_blindaje: snap.estrategia.estrategia.vulnerabilidades_y_blindaje ?? [],
      });
    } else {
      setStrategy(null);
    }
  };

  const loadMaterias = () => {
    setLoadingMaterias(true);
    setError(null);
    fetchMaterias()
      .then((data) => {
        setMaterias(data);
        if (data.length > 0) {
          const sp = new URLSearchParams(window.location.search);
          const escPregunta = sp.get("escalar_pregunta");
          const escMateria = sp.get("escalar_materia");
          const vistaParam = sp.get("vista");
          const caseIdParam = sp.get("case_id");

          if (escPregunta) {
            const matched = matchMatterIdFromHint(escMateria || escPregunta, data);
            setSelectedMatter(matched || data[0]);
            setDraftRelato(escPregunta);
            setDraftCanton("Quito");
            setDraftFechas("");
            setDraftDocumentos("");
            setDraftCaseId(null);
            setDiagnosis(null);
            setStrategy(null);
            setActiveSection("casos");
            workspaceHydratedRef.current = true;
            return;
          }

          if (vistaParam === "consultas" || vistaParam === "biblioteca" || vistaParam === "casos") {
            setActiveSection(vistaParam);
          }

          const saved = loadActiveWorkspaceState();
          const targetCaseId = caseIdParam || saved?.activeCaseId || saved?.draftCaseId || null;

          if (saved) {
            const matchedSaved =
              data.find((m) => m.id === saved.materiaId) || data[0];
            setSelectedMatter(matchedSaved);
            setDraftCanton(saved.canton || "Quito");
            setDraftFechas(saved.fechas || "");
            setDraftDocumentos(saved.documentos || "");
            setDraftRelato(saved.relato || "");
            setDraftCaseId(saved.draftCaseId || null);
            lastIntakeRef.current = {
              relato_hechos: saved.relato || "",
              fechas_clave: saved.fechas || "",
              canton: saved.canton || "Quito",
              documentos_disponibles: saved.documentos || "",
            };
          } else {
            setSelectedMatter(data[0]);
          }

          if (targetCaseId) {
            const snap = getCaseSnapshot(targetCaseId);
            if (snap) {
              applyCaseSnapshotToUI(snap, data);
            }
            if (!snap || (snap.diagnostico && Object.keys(snap.diagnostico).length > 0)) {
              obtenerCaso(targetCaseId)
                .then((detail) => {
                  const existingSnap = getCaseSnapshot(targetCaseId);
                  const hasDiag = Boolean(
                    detail.diagnostico &&
                      Array.isArray(detail.diagnostico.hechos_relevantes) &&
                      detail.diagnostico.hechos_relevantes.length > 0
                  );
                  const refreshedSnap = {
                    case_id: detail.case_id,
                    materia_id: detail.materia_id,
                    canton: detail.canton,
                    relato_original: detail.relato_original,
                    fechas_clave: detail.fechas_clave,
                    documentos_disponibles: detail.documentos_disponibles,
                    problema_juridico_actual: detail.problema_juridico_actual,
                    postura: detail.postura,
                    diagnostico: hasDiag ? detail.diagnostico : null,
                    investigacion: detail.investigacion ?? null,
                    estrategia: detail.estrategia ?? null,
                    refinamientos: detail.refinamientos || [],
                    dossier_consolidado:
                      detail.dossier_consolidado ?? existingSnap?.dossier_consolidado ?? null,
                    cruce_expediente:
                      detail.cruce_expediente ?? existingSnap?.cruce_expediente ?? null,
                    telemetria: detail.telemetria ?? null,
                  };
                  saveCaseSnapshot(refreshedSnap);
                  applyCaseSnapshotToUI(refreshedSnap, data);
                })
                .catch(() => {
                  // Conservar snapshot local si existe
                });
            }
          }
        }
        workspaceHydratedRef.current = true;
      })
      .catch((err) => setError(err instanceof Error ? err.message : "No se pudo cargar el catálogo de materias jurídicas."))
      .finally(() => setLoadingMaterias(false));
  };

  useEffect(() => {
    loadMaterias();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => {
      refreshCaseHistory(historyFilter);
    }, 180);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [historyFilter]);

  useEffect(() => {
    const onDossierUpdated = () => {
      refreshCaseHistory(historyFilter);
    };
    window.addEventListener("app:dossier-updated", onDossierUpdated);
    return () => window.removeEventListener("app:dossier-updated", onDossierUpdated);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [historyFilter]);

  useEffect(() => {
    if (!workspaceHydratedRef.current || !selectedMatter) return;
    const currentCaseId = strategy?.case_id || diagnosis?.case_id || draftCaseId || null;
    saveActiveWorkspaceState({
      activeCaseId: currentCaseId,
      draftCaseId,
      materiaId: selectedMatter.id,
      canton: draftCanton,
      fechas: draftFechas,
      documentos: draftDocumentos,
      relato: draftRelato,
    });
  }, [
    selectedMatter,
    draftCanton,
    draftFechas,
    draftDocumentos,
    draftRelato,
    draftCaseId,
    diagnosis,
    strategy,
  ]);

  const saveCurrentDraftBeforeLeave = async () => {
    if (!selectedMatter || diagnosis) return;
    const cleanRelato = draftRelato.trim();
    if (draftCaseId) {
      await actualizarCasoBorrador(draftCaseId, {
        materia_id: selectedMatter.id,
        canton: draftCanton.trim() || "Quito",
        relato_hechos: cleanRelato,
        fechas_clave: draftFechas.trim(),
        documentos_disponibles: draftDocumentos.trim(),
      });
    } else if (cleanRelato.length >= 10) {
      try {
        await crearCasoBorrador({
          materia_id: selectedMatter.id,
          canton: draftCanton.trim() || "Quito",
          relato_hechos: cleanRelato,
          fechas_clave: draftFechas.trim(),
          documentos_disponibles: draftDocumentos.trim(),
        });
      } catch {
        // No bloquear creación de nuevo caso si falla el respaldo de borrador
      }
    }
  };

  const handleSelectMatter = async (matter: LegalMatter) => {
    if (selectedMatter?.id === matter.id && !diagnosis && !strategy) {
      return;
    }
    if (diagnosis || strategy || draftCaseId) {
      await saveCurrentDraftBeforeLeave();
      setDiagnosis(null);
      setStrategy(null);
      setDraftRelato("");
      setDraftFechas("");
      setDraftDocumentos("");
      setDraftCaseId(null);
      draftPromiseRef.current = null;
      clearActiveWorkspaceState();
      setWorkspaceResetNonce((n) => n + 1);
      refreshCaseHistory();
    }
    setSelectedMatter(matter);
    setError(null);
  };

  const handleEnsureDraftCaseId = async (draftInfo: {
    materia_id: string;
    canton: string;
    relato_hechos: string;
    fechas_clave: string;
    documentos_disponibles: string;
  }): Promise<string> => {
    if (draftCaseId) return draftCaseId;
    if (draftPromiseRef.current) return draftPromiseRef.current;

    const promise = crearCasoBorrador(draftInfo)
      .then((res) => {
        setDraftCaseId(res.case_id);
        refreshCaseHistory();
        return res.case_id;
      })
      .finally(() => {
        draftPromiseRef.current = null;
      });
    draftPromiseRef.current = promise;
    return promise;
  };

  const lastIntakeRef = useRef<{
    relato_hechos: string;
    fechas_clave: string;
    canton: string;
    documentos_disponibles: string;
  }>({
    relato_hechos: "",
    fechas_clave: "",
    canton: "Quito",
    documentos_disponibles: "",
  });

  const handleDiagnose = async (payload: {
    materia_id: string;
    relato_hechos: string;
    fechas_clave: string;
    canton: string;
    documentos_disponibles: string;
  }) => {
    setError(null);
    setHistoryBanner(null);
    setLoadingDiagnosis(true);
    setStrategy(null);
    lastIntakeRef.current = {
      relato_hechos: payload.relato_hechos,
      fechas_clave: payload.fechas_clave,
      canton: payload.canton,
      documentos_disponibles: payload.documentos_disponibles,
    };
    try {
      const res = await diagnosticarCaso({
        ...payload,
        case_id: draftCaseId || undefined,
      });
      setDraftCaseId(res.case_id);
      setDiagnosis(res);
      saveCaseSnapshot({
        case_id: res.case_id,
        materia_id: res.materia_id,
        canton: res.canton,
        relato_original: payload.relato_hechos,
        fechas_clave: payload.fechas_clave,
        documentos_disponibles: payload.documentos_disponibles,
        problema_juridico_actual: res.problema_juridico_actual,
        diagnostico: {
          ...res.diagnostico,
          auditoria_trampas_procesales:
            res.auditoria_trampas_procesales ?? res.diagnostico.auditoria_trampas_procesales,
        },
      });
      refreshCaseHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error inesperado en diagnóstico.");
    } finally {
      setLoadingDiagnosis(false);
    }
  };

  const handleRefreshDiagnosis = async () => {
    if (!diagnosis) return;
    setError(null);
    setRefreshingDiagnosis(true);
    try {
      const res = await rediagnosticarConDocumentos(diagnosis.case_id);
      setDiagnosis(res);
      saveCaseSnapshot({
        case_id: res.case_id,
        materia_id: res.materia_id,
        canton: res.canton,
        relato_original: lastIntakeRef.current.relato_hechos,
        fechas_clave: lastIntakeRef.current.fechas_clave,
        documentos_disponibles: lastIntakeRef.current.documentos_disponibles,
        problema_juridico_actual: res.problema_juridico_actual,
        diagnostico: {
          ...res.diagnostico,
          auditoria_trampas_procesales:
            res.auditoria_trampas_procesales ?? res.diagnostico.auditoria_trampas_procesales,
        },
      });
      refreshCaseHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error actualizando diagnóstico.");
    } finally {
      setRefreshingDiagnosis(false);
    }
  };

  const handleBuildStrategy = async (
    postura: PosturaLitigio,
    problemaConfirmado: string
  ) => {
    if (!diagnosis) return;
    setError(null);
    setLoadingStrategy(true);
    try {
      const res = await construirEstrategia(
        diagnosis.case_id,
        postura,
        problemaConfirmado
      );
      setStrategy(res);
      saveCaseSnapshot({
        case_id: res.case_id,
        materia_id: res.materia_id,
        canton: res.canton,
        relato_original: lastIntakeRef.current.relato_hechos,
        fechas_clave: lastIntakeRef.current.fechas_clave,
        documentos_disponibles: lastIntakeRef.current.documentos_disponibles,
        problema_juridico_actual: res.problema_juridico,
        postura: res.postura,
        diagnostico: diagnosis.diagnostico,
        investigacion: res.investigacion,
        estrategia: {
          estrategia: res.estrategia,
          compliance_report: res.compliance_report,
        },
        refinamientos: res.refinamientos || [],
        telemetria: res.telemetria,
      });
      refreshCaseHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error inesperado en estrategia.");
    } finally {
      setLoadingStrategy(false);
    }
  };

  const handleRefinementApplied = (data: {
    estrategia_actualizada: StrategyResponse["estrategia"];
    compliance_report: StrategyResponse["compliance_report"];
    refinamientos: RefinementItem[];
  }) => {
    setStrategy((prev) => {
      if (!prev) return prev;
      const updated = {
        ...prev,
        estrategia: data.estrategia_actualizada,
        compliance_report: data.compliance_report,
        refinamientos: data.refinamientos,
      };
      saveCaseSnapshot({
        case_id: updated.case_id,
        materia_id: updated.materia_id,
        canton: updated.canton,
        relato_original: lastIntakeRef.current.relato_hechos,
        fechas_clave: lastIntakeRef.current.fechas_clave,
        documentos_disponibles: lastIntakeRef.current.documentos_disponibles,
        problema_juridico_actual: updated.problema_juridico,
        postura: updated.postura,
        investigacion: updated.investigacion,
        estrategia: {
          estrategia: updated.estrategia,
          compliance_report: updated.compliance_report,
        },
        refinamientos: updated.refinamientos,
        telemetria: updated.telemetria,
      });
      return updated;
    });
    refreshCaseHistory();
  };

  const handleRedirectMatter = async (
    matterId: string,
    contextText: string,
    canton: string
  ) => {
    const target = materias.find((m) => m.id === matterId);
    if (!target) return;
    await saveCurrentDraftBeforeLeave();
    setSelectedMatter(target);
    setDiagnosis(null);
    setStrategy(null);
    setDraftRelato(contextText);
    setDraftCanton(canton || "Quito");
    setDraftFechas("");
    setDraftDocumentos("");
    setDraftCaseId(null);
    draftPromiseRef.current = null;
    setWorkspaceResetNonce((n) => n + 1);
    setError(null);
    refreshCaseHistory();
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const handleEscalateConsultToCase = async (consult: QuickConsultResponse) => {
    await saveCurrentDraftBeforeLeave();
    const matched = matchMatterIdFromHint(consult.materia_detectada, materias);
    if (matched) setSelectedMatter(matched);
    setDiagnosis(null);
    setStrategy(null);
    setDraftCaseId(null);
    draftPromiseRef.current = null;
    setDraftFechas("");
    setDraftDocumentos("");
    setDraftRelato(
      `${consult.pregunta}\n\nAntecedente jurídico preliminar identificado: ${consult.respuesta_directa}`
    );
    setWorkspaceResetNonce((n) => n + 1);
    setError(null);
    setActiveSection("casos");
    refreshCaseHistory();
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const resetActiveWorkspaceUI = () => {
    setDiagnosis(null);
    setStrategy(null);
    setDraftRelato("");
    setDraftFechas("");
    setDraftDocumentos("");
    setDraftCanton("Quito");
    setDraftCaseId(null);
    draftPromiseRef.current = null;
    lastIntakeRef.current = {
      relato_hechos: "",
      fechas_clave: "",
      canton: "Quito",
      documentos_disponibles: "",
    };
    clearActiveWorkspaceState();
    setWorkspaceResetNonce((n) => n + 1);
    setError(null);
  };

  const handleReset = async () => {
    const hadPreviousProcess = Boolean(
      diagnosis || strategy || draftCaseId || draftRelato.trim().length >= 10
    );
    await saveCurrentDraftBeforeLeave();
    resetActiveWorkspaceUI();
    await refreshCaseHistory();
    if (hadPreviousProcess) {
      setHistoryBanner(
        "El proceso anterior quedó guardado en el Historial de Procesos. Ya puedes iniciar un caso nuevo sin perder el previo."
      );
    }
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const handleSelectCaseFromHistory = async (targetCaseId: string) => {
    if (!targetCaseId || openingCaseId) return;
    setError(null);
    setHistoryBanner(null);
    setOpeningCaseId(targetCaseId);
    try {
      if (targetCaseId !== activeCaseId) {
        await saveCurrentDraftBeforeLeave();
      }
      let snap = getCaseSnapshot(targetCaseId);
      try {
        const [detail, docList] = await Promise.all([
          obtenerCaso(targetCaseId),
          fetchDocumentosCaso(targetCaseId).catch(() => null),
        ]);
        const hasDiag = Boolean(
          detail.diagnostico &&
            Array.isArray(detail.diagnostico.hechos_relevantes) &&
            detail.diagnostico.hechos_relevantes.length > 0
        );
        snap = {
          case_id: detail.case_id,
          materia_id: detail.materia_id,
          canton: detail.canton,
          relato_original: detail.relato_original,
          fechas_clave: detail.fechas_clave,
          documentos_disponibles: detail.documentos_disponibles,
          problema_juridico_actual: detail.problema_juridico_actual,
          postura: detail.postura,
          diagnostico: hasDiag ? detail.diagnostico : null,
          investigacion: detail.investigacion ?? null,
          estrategia: detail.estrategia ?? null,
          refinamientos: detail.refinamientos || [],
          dossier_consolidado:
            detail.dossier_consolidado ??
            docList?.dossier_consolidado ??
            snap?.dossier_consolidado ??
            null,
          cruce_expediente:
            detail.cruce_expediente ??
            docList?.cruce_expediente ??
            snap?.cruce_expediente ??
            null,
          documentos_cache: docList?.documentos ?? snap?.documentos_cache,
          telemetria: detail.telemetria ?? null,
        };
        saveCaseSnapshot(snap);
      } catch (err) {
        if (!snap) {
          throw err;
        }
      }

      if (snap) {
        applyCaseSnapshotToUI(snap, materias);
        setWorkspaceResetNonce((n) => n + 1);
        setActiveSection("casos");
      }
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "No se pudo abrir el proceso seleccionado del historial."
      );
    } finally {
      setOpeningCaseId(null);
    }
  };

  const handleDeleteCaseFromHistory = async (targetCaseId: string) => {
    setError(null);
    setDeletingCaseId(targetCaseId);
    try {
      await eliminarCasoHistorial(targetCaseId);
      setHistoryItems((prev) => prev.filter((it) => it.case_id !== targetCaseId));
      if (targetCaseId === activeCaseId) {
        resetActiveWorkspaceUI();
      }
      setHistoryBanner("Proceso eliminado del historial.");
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "No se pudo eliminar el proceso del historial."
      );
    } finally {
      setDeletingCaseId(null);
    }
  };

  const handleClearAllHistory = async () => {
    setError(null);
    setClearingHistory(true);
    try {
      await eliminarTodoHistorialCasos();
      setHistoryItems([]);
      resetActiveWorkspaceUI();
      setHistoryBanner("Se borró todo el historial de procesos.");
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "No se pudo vaciar el historial de procesos."
      );
    } finally {
      setClearingHistory(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="sticky top-0 z-40 border-b border-slate-800 bg-slate-900/95 text-white shadow-md backdrop-blur-sm">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-4 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-amber-400 text-slate-950">
              <Scale className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-lg font-bold tracking-tight">
                App Abogado Ecuador
              </h1>
              <p className="text-xs text-slate-300">
                Normativa Vigente &amp; Jurisprudencia CCE / CNJ en Tiempo Real
              </p>
            </div>
          </div>

          <nav className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setActiveSection("casos")}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                activeSection === "casos"
                  ? "border-amber-400 bg-amber-400 text-slate-950"
                  : "border-slate-700 bg-slate-800 text-slate-200 hover:bg-slate-700"
              }`}
            >
              <Scale className="h-3.5 w-3.5" />
              Casos / Litigio
            </button>

            <button
              type="button"
              onClick={() => setActiveSection("consultas")}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                activeSection === "consultas"
                  ? "border-amber-400 bg-amber-400 text-slate-950"
                  : "border-slate-700 bg-slate-800 text-slate-200 hover:border-amber-400/70 hover:bg-slate-700"
              }`}
            >
              <Zap className={`h-3.5 w-3.5 ${activeSection === "consultas" ? "text-slate-950" : "text-amber-400"}`} />
              Consultas Rápidas
            </button>

            <button
              type="button"
              onClick={() => setActiveSection("biblioteca")}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                activeSection === "biblioteca"
                  ? "border-amber-400 bg-amber-400 text-slate-950"
                  : "border-slate-700 bg-slate-800 text-slate-200 hover:border-amber-400/70 hover:bg-slate-700"
              }`}
            >
              <BookOpen className={`h-3.5 w-3.5 ${activeSection === "biblioteca" ? "text-slate-950" : "text-amber-400"}`} />
              Códigos y Leyes (PDF)
            </button>

            {activeSection === "casos" && (
              <>
                <button
                  type="button"
                  onClick={() => {
                    historyToggledByUserRef.current = true;
                    setShowHistory((v) => {
                      const next = !v;
                      if (next) {
                        refreshCaseHistory();
                        window.scrollTo({ top: 0, behavior: "smooth" });
                      }
                      return next;
                    });
                  }}
                  className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                    showHistory
                      ? "border-blue-400 bg-blue-600 text-white"
                      : "border-slate-700 bg-slate-800 text-slate-200 hover:border-blue-400/70 hover:bg-slate-700"
                  }`}
                >
                  <History className="h-3.5 w-3.5" />
                  Historial ({historyItems.length})
                </button>

                {(diagnosis || draftCaseId || draftRelato.trim().length > 0) && (
                  <button
                    type="button"
                    onClick={handleReset}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/60 bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500"
                  >
                    <FilePlus2 className="h-3.5 w-3.5" />
                    Nuevo Caso
                  </button>
                )}
              </>
            )}
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        <div className={activeSection === "consultas" ? "block" : "hidden"}>
          <QuickConsultWorkspace onEscalateToCase={handleEscalateConsultToCase} />
        </div>

        <div className={activeSection === "biblioteca" ? "block" : "hidden"}>
          <LegalLibraryViewer />
        </div>

        <div className={activeSection === "casos" ? "space-y-8" : "hidden"}>
          {historyBanner && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-900">
              <div className="flex items-center gap-2">
                <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
                <span>{historyBanner}</span>
              </div>
              <button
                type="button"
                onClick={() => setHistoryBanner(null)}
                className="rounded px-2 py-0.5 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100"
              >
                Cerrar
              </button>
            </div>
          )}

          {showHistory ? (
            <ProcessHistoryPanel
              items={historyItems}
              activeCaseId={activeCaseId}
              loading={loadingHistory}
              openingCaseId={openingCaseId}
              deletingCaseId={deletingCaseId}
              clearingAll={clearingHistory}
              filterQuery={historyFilter}
              onFilterChange={setHistoryFilter}
              onSelectCase={handleSelectCaseFromHistory}
              onNewCase={handleReset}
              onDeleteCase={handleDeleteCaseFromHistory}
              onClearAll={handleClearAllHistory}
              onClose={() => {
                historyToggledByUserRef.current = true;
                setShowHistory(false);
              }}
            />
          ) : (
            historyItems.length > 0 && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-2.5 shadow-sm">
                <div className="flex items-center gap-2 text-xs text-slate-700">
                  <History className="h-4 w-4 text-slate-500" />
                  <span className="font-semibold text-slate-900">
                    Historial de Procesos:
                  </span>
                  <span>
                    {historyItems.length}{" "}
                    {historyItems.length === 1
                      ? "proceso guardado"
                      : "procesos guardados"}
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      historyToggledByUserRef.current = true;
                      setShowHistory(true);
                      refreshCaseHistory();
                    }}
                    className="rounded-lg border border-slate-300 bg-slate-50 px-3 py-1 text-xs font-semibold text-slate-800 hover:bg-slate-100"
                  >
                    Ver historial
                  </button>
                  <button
                    type="button"
                    onClick={handleReset}
                    className="inline-flex items-center gap-1 rounded-lg bg-slate-900 px-3 py-1 text-xs font-semibold text-white hover:bg-slate-800"
                  >
                    <FilePlus2 className="h-3.5 w-3.5 text-amber-400" />
                    Nuevo Caso
                  </button>
                </div>
              </div>
            )
          )}

          {error && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
              <div className="flex items-center gap-2.5">
                <AlertCircle className="h-5 w-5 shrink-0 text-rose-600" />
                <span>{error}</span>
              </div>
              {materias.length === 0 && !loadingMaterias && (
                <button
                  type="button"
                  onClick={loadMaterias}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-xs font-semibold text-rose-800 hover:bg-rose-100"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Reintentar conexión
                </button>
              )}
            </div>
          )}

          {loadingMaterias ? (
            <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-600">
              <RefreshCw className="mx-auto mb-2 h-5 w-5 animate-spin text-blue-600" />
              <p className="font-medium text-slate-800">
                Conectando con el catálogo jurídico ecuatoriano...
              </p>
              <p className="mt-1 text-xs text-slate-500">
                Si el servidor estuvo inactivo, el encendido inicial puede tomar unos segundos de forma automática.
              </p>
            </div>
          ) : (
            <MatterBoard
              materias={materias}
              selectedId={selectedMatter?.id || null}
              onSelect={handleSelectMatter}
            />
          )}

          {selectedMatter && !diagnosis && (
            <CaseIntakeForm
              key={`intake-${selectedMatter.id}-${workspaceResetNonce}`}
              matter={selectedMatter}
              loading={loadingDiagnosis}
              initialRelato={draftRelato}
              initialCanton={draftCanton}
              initialFechas={draftFechas}
              initialDocumentos={draftDocumentos}
              draftCaseId={draftCaseId}
              onDraftChange={(d) => {
                setDraftCanton(d.canton);
                setDraftFechas(d.fechas);
                setDraftDocumentos(d.documentos);
                setDraftRelato(d.relato);
              }}
              onEnsureDraftCaseId={handleEnsureDraftCaseId}
              onSubmit={handleDiagnose}
            />
          )}

          {diagnosis && (
            <DiagnosisReviewPanel
              key={`${diagnosis.case_id}-${workspaceResetNonce}`}
              diagnosis={diagnosis}
              initialPostura={strategy?.postura}
              loadingStrategy={loadingStrategy}
              refreshingDiagnosis={refreshingDiagnosis}
              strategyError={error}
              onRefreshDiagnosis={handleRefreshDiagnosis}
              onBuildStrategy={handleBuildStrategy}
            />
          )}

          {strategy && (
            <StrategyViewer
              key={`${strategy.case_id}-${workspaceResetNonce}`}
              result={strategy}
              onRefinementApplied={handleRefinementApplied}
              onRedirectMatter={handleRedirectMatter}
            />
          )}
        </div>
      </main>
    </div>
  );
}
