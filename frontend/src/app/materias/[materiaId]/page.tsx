"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  ClipboardCheck,
  FilePlus2,
  FileText,
  FolderOpen,
  History,
  Loader2,
  RefreshCw,
  Scale,
  Stethoscope,
} from "lucide-react";
import {
  actualizarCasoBorrador,
  clearMatterWorkspaceState,
  construirEstrategia,
  crearCasoBorrador,
  diagnosticarCaso,
  fetchDocumentosCaso,
  fetchHistorialCasos,
  fetchMaterias,
  getCaseSnapshot,
  loadMatterWorkspaceState,
  obtenerCaso,
  rediagnosticarConDocumentos,
  saveCaseSnapshot,
  saveMatterWorkspaceState,
  type CaseHistoryItem,
  type DiagnosisResponse,
  type LegalMatter,
  type PosturaLitigio,
  type RefinementItem,
  type StrategyResponse,
} from "@/lib/api";
import { AppTopBar } from "@/components/AppTopBar";
import { CaseIntakeForm } from "@/components/CaseIntakeForm";
import { DiagnosisReviewPanel } from "@/components/DiagnosisReviewPanel";
import { StrategyViewer } from "@/components/StrategyViewer";

type CaseApartado = "ingreso" | "diagnostico" | "estrategia";

function MateriaWorkspaceContent() {
  const params = useParams<{ materiaId: string }>();
  const router = useRouter();
  const searchParams = useSearchParams();
  const materiaId = decodeURIComponent(String(params?.materiaId || ""));

  const [matter, setMatter] = useState<LegalMatter | null>(null);
  const [matterCases, setMatterCases] = useState<CaseHistoryItem[]>([]);
  const [loadingMatter, setLoadingMatter] = useState(true);
  const [loadingCase, setLoadingCase] = useState(false);

  const [diagnosis, setDiagnosis] = useState<DiagnosisResponse | null>(null);
  const [strategy, setStrategy] = useState<StrategyResponse | null>(null);
  const [activeApartado, setActiveApartado] = useState<CaseApartado>("ingreso");

  const [draftRelato, setDraftRelato] = useState("");
  const [draftCanton, setDraftCanton] = useState("Quito");
  const [draftFechas, setDraftFechas] = useState("");
  const [draftDocumentos, setDraftDocumentos] = useState("");
  const [draftCaseId, setDraftCaseId] = useState<string | null>(null);
  const [workspaceResetNonce, setWorkspaceResetNonce] = useState(0);

  const [loadingDiagnosis, setLoadingDiagnosis] = useState(false);
  const [refreshingDiagnosis, setRefreshingDiagnosis] = useState(false);
  const [loadingStrategy, setLoadingStrategy] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const draftPromiseRef = useRef<Promise<string> | null>(null);
  const hydratedRef = useRef(false);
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

  const activeCaseId = strategy?.case_id || diagnosis?.case_id || draftCaseId || null;

  const refreshMatterHistory = async (targetMatterId: string = materiaId) => {
    if (!targetMatterId) return;
    try {
      const list = await fetchHistorialCasos("", 50, targetMatterId);
      setMatterCases(list);
    } catch {
      // Conservar lista previa si falla lectura puntual
    }
  };

  const applySnapshot = (
    snap: NonNullable<ReturnType<typeof getCaseSnapshot>>,
    currentMatter: LegalMatter
  ) => {
    setDraftCanton(snap.canton || "Quito");
    setDraftFechas(snap.fechas_clave || "");
    setDraftDocumentos(snap.documentos_disponibles || "");
    setDraftRelato(snap.relato_original || "");
    setDraftCaseId(snap.case_id);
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

    if (hasValidDiag && diagPayload) {
      setDiagnosis({
        case_id: snap.case_id,
        materia_id: currentMatter.id,
        materia_nombre: currentMatter.nombre,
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

    if (snap.estrategia && snap.investigacion) {
      setStrategy({
        case_id: snap.case_id,
        materia_id: currentMatter.id,
        materia_nombre: currentMatter.nombre,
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
        vulnerabilidades_y_blindaje:
          snap.estrategia.estrategia.vulnerabilidades_y_blindaje ?? [],
      });
      setActiveApartado("estrategia");
    } else {
      setStrategy(null);
      setActiveApartado(hasValidDiag ? "diagnostico" : "ingreso");
    }
  };

  const openCaseById = async (targetCaseId: string, currentMatter: LegalMatter) => {
    setError(null);
    setLoadingCase(true);
    try {
      let snap = getCaseSnapshot(targetCaseId);
      if (snap && snap.materia_id === currentMatter.id) {
        applySnapshot(snap, currentMatter);
      }
      try {
        const [detail, docList] = await Promise.all([
          obtenerCaso(targetCaseId),
          fetchDocumentosCaso(targetCaseId).catch(() => null),
        ]);
        if (detail.materia_id !== currentMatter.id) {
          router.replace(
            `/materias/${encodeURIComponent(detail.materia_id)}?case_id=${encodeURIComponent(detail.case_id)}`
          );
          return;
        }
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
        applySnapshot(snap, currentMatter);
        setWorkspaceResetNonce((n) => n + 1);
      } catch (err) {
        if (!snap) throw err;
      }
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "No se pudo abrir el caso solicitado."
      );
    } finally {
      setLoadingCase(false);
    }
  };

  useEffect(() => {
    let cancelled = false;
    setLoadingMatter(true);
    setError(null);
    hydratedRef.current = false;

    Promise.all([
      fetchMaterias(),
      fetchHistorialCasos("", 50, materiaId).catch(() => []),
    ])
      .then(async ([materiasList, casesList]) => {
        if (cancelled) return;
        const found = materiasList.find((m) => m.id === materiaId) || null;
        if (!found) {
          setError(`Materia jurídica '${materiaId}' no encontrada en el catálogo.`);
          setLoadingMatter(false);
          return;
        }
        setMatter(found);
        setMatterCases(casesList);

        const caseIdQuery = searchParams.get("case_id");
        const nuevoQuery = searchParams.get("nuevo");
        const escalarPregunta = searchParams.get("escalar_pregunta");
        const escalarCanton = searchParams.get("canton") || "Quito";

        if (escalarPregunta) {
          setDiagnosis(null);
          setStrategy(null);
          setDraftCaseId(null);
          setDraftCanton(escalarCanton);
          setDraftFechas("");
          setDraftDocumentos("");
          setDraftRelato(escalarPregunta);
          setActiveApartado("ingreso");
          setWorkspaceResetNonce((n) => n + 1);
        } else if (nuevoQuery === "1") {
          setDiagnosis(null);
          setStrategy(null);
          setDraftCaseId(null);
          setDraftCanton("Quito");
          setDraftFechas("");
          setDraftDocumentos("");
          setDraftRelato("");
          clearMatterWorkspaceState(found.id);
          setActiveApartado("ingreso");
          setWorkspaceResetNonce((n) => n + 1);
        } else if (caseIdQuery) {
          await openCaseById(caseIdQuery, found);
        } else {
          const saved = loadMatterWorkspaceState(found.id);
          const targetId = saved?.activeCaseId || saved?.draftCaseId || null;
          if (saved) {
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
          }
          if (targetId) {
            await openCaseById(targetId, found);
          }
        }
        hydratedRef.current = true;
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Error cargando la materia.");
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingMatter(false);
      });

    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [materiaId, searchParams]);

  useEffect(() => {
    const onDossierUpdated = () => refreshMatterHistory(materiaId);
    window.addEventListener("app:dossier-updated", onDossierUpdated);
    return () => window.removeEventListener("app:dossier-updated", onDossierUpdated);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [materiaId]);

  useEffect(() => {
    if (!hydratedRef.current || !matter) return;
    saveMatterWorkspaceState(matter.id, {
      activeCaseId: strategy?.case_id || diagnosis?.case_id || draftCaseId || null,
      draftCaseId,
      materiaId: matter.id,
      canton: draftCanton,
      fechas: draftFechas,
      documentos: draftDocumentos,
      relato: draftRelato,
    });
  }, [
    matter,
    draftCanton,
    draftFechas,
    draftDocumentos,
    draftRelato,
    draftCaseId,
    diagnosis,
    strategy,
  ]);

  const saveCurrentDraftBeforeLeave = async () => {
    if (!matter || diagnosis) return;
    const cleanRelato = draftRelato.trim();
    if (draftCaseId) {
      await actualizarCasoBorrador(draftCaseId, {
        materia_id: matter.id,
        canton: draftCanton.trim() || "Quito",
        relato_hechos: cleanRelato,
        fechas_clave: draftFechas.trim(),
        documentos_disponibles: draftDocumentos.trim(),
      });
    } else if (cleanRelato.length >= 10) {
      try {
        await crearCasoBorrador({
          materia_id: matter.id,
          canton: draftCanton.trim() || "Quito",
          relato_hechos: cleanRelato,
          fechas_clave: draftFechas.trim(),
          documentos_disponibles: draftDocumentos.trim(),
        });
      } catch {
        // No bloquear creación de caso nuevo
      }
    }
  };

  const handleNewCase = async () => {
    if (!matter) return;
    const hadPrev = Boolean(
      diagnosis || strategy || draftCaseId || draftRelato.trim().length >= 10
    );
    await saveCurrentDraftBeforeLeave();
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
    clearMatterWorkspaceState(matter.id);
    setActiveApartado("ingreso");
    setWorkspaceResetNonce((n) => n + 1);
    setError(null);
    await refreshMatterHistory(matter.id);
    if (hadPrev) {
      setBanner(
        `El proceso anterior quedó guardado en el Historial de ${matter.nombre}. Ya puedes ingresar un caso nuevo sin perder el previo.`
      );
    } else {
      setBanner(null);
    }
    if (
      typeof window !== "undefined" &&
      (searchParams.get("case_id") || searchParams.get("nuevo") || searchParams.get("escalar_pregunta"))
    ) {
      window.history.replaceState(
        null,
        "",
        `/materias/${encodeURIComponent(matter.id)}`
      );
    }
    window.scrollTo({ top: 0, behavior: "smooth" });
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
        refreshMatterHistory(draftInfo.materia_id);
        return res.case_id;
      })
      .finally(() => {
        draftPromiseRef.current = null;
      });
    draftPromiseRef.current = promise;
    return promise;
  };

  const handleDiagnose = async (payload: {
    materia_id: string;
    relato_hechos: string;
    fechas_clave: string;
    canton: string;
    documentos_disponibles: string;
  }) => {
    setError(null);
    setBanner(null);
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
      setActiveApartado("diagnostico");
      refreshMatterHistory(res.materia_id);
      window.scrollTo({ top: 0, behavior: "smooth" });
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
      refreshMatterHistory(res.materia_id);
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
      setActiveApartado("estrategia");
      refreshMatterHistory(res.materia_id);
      window.scrollTo({ top: 0, behavior: "smooth" });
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
    refreshMatterHistory(materiaId);
  };

  const handleRedirectMatter = async (
    targetMatterId: string,
    contextText: string,
    canton: string
  ) => {
    await saveCurrentDraftBeforeLeave();
    const qs = new URLSearchParams({ escalar_pregunta: contextText });
    if (canton) qs.set("canton", canton);
    router.push(`/materias/${encodeURIComponent(targetMatterId)}?${qs.toString()}`);
  };

  const rightHeaderActions = matter ? (
    <>
      <Link
        href={`/materias/${encodeURIComponent(matter.id)}/historial`}
        className="inline-flex items-center gap-1.5 rounded-lg border border-blue-400/70 bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-blue-500"
      >
        <History className="h-3.5 w-3.5" />
        Historial ({matterCases.length})
      </Link>
      <button
        type="button"
        onClick={handleNewCase}
        className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/60 bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-emerald-500"
      >
        <FilePlus2 className="h-3.5 w-3.5" />
        Nuevo Caso
      </button>
    </>
  ) : null;

  return (
    <div className="min-h-screen bg-slate-50">
      <AppTopBar
        activeNav="casos"
        subtitle={
          matter
            ? `${matter.nombre} · Casos y Litigio Independiente`
            : "Cargando materia jurídica..."
        }
        rightActions={rightHeaderActions}
      />

      <main className="mx-auto max-w-6xl space-y-5 px-4 py-6 sm:px-6">
        {/* Navegación contextual de la materia y acceso rápido a historial exclusivo */}
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-3">
              <Link
                href="/"
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-100"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                Materias
              </Link>

              {matter && (
                <div>
                  <h2 className="text-lg font-bold text-slate-900">
                    {matter.nombre}
                  </h2>
                  <p className="text-xs text-slate-500">
                    Normativa base: {matter.normativa_principal.join(" · ")}
                  </p>
                </div>
              )}
            </div>

            {matter && (
              <div className="flex flex-wrap items-center gap-2">
                <Link
                  href={`/materias/${encodeURIComponent(matter.id)}/historial`}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-blue-200 bg-blue-50 px-3.5 py-2 text-xs font-bold text-blue-800 transition hover:bg-blue-100"
                >
                  <History className="h-3.5 w-3.5" />
                  Ir al Historial de {matter.nombre} ({matterCases.length})
                </Link>

                <button
                  type="button"
                  onClick={handleNewCase}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-slate-800"
                >
                  <FilePlus2 className="h-3.5 w-3.5 text-amber-400" />
                  + Nuevo Caso
                </button>
              </div>
            )}
          </div>

          {/* Selector rápido exclusivo de casos desarrollados en esta materia */}
          {matter && matterCases.length > 0 && (
            <div className="mt-4 border-t border-slate-100 pt-3">
              <div className="mb-2 flex items-center justify-between gap-2 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                <span className="flex items-center gap-1.5">
                  <FolderOpen className="h-3.5 w-3.5 text-blue-600" />
                  Casos desarrollados en {matter.nombre} ({matterCases.length})
                </span>
                <Link
                  href={`/materias/${encodeURIComponent(matter.id)}/historial`}
                  className="font-semibold text-blue-700 hover:underline"
                >
                  Administrar / Borrar historial →
                </Link>
              </div>
              <div className="flex gap-2 overflow-x-auto pb-1">
                {matterCases.slice(0, 6).map((c) => {
                  const isActive = activeCaseId === c.case_id;
                  return (
                    <button
                      key={c.case_id}
                      type="button"
                      onClick={() => openCaseById(c.case_id, matter)}
                      className={`shrink-0 rounded-xl border px-3 py-2 text-left text-xs transition max-w-[260px] ${
                        isActive
                          ? "border-blue-600 bg-blue-50 text-blue-950 ring-1 ring-blue-600/20"
                          : "border-slate-200 bg-slate-50/70 text-slate-800 hover:border-blue-300 hover:bg-white"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate font-semibold">
                          {c.titulo_resumen}
                        </span>
                      </div>
                      <div className="mt-1 flex items-center gap-1.5 text-[10px] text-slate-500">
                        <span className="rounded bg-white px-1.5 py-0.5 font-semibold text-slate-700 border border-slate-200">
                          {c.etapa_actual === "CON_ESTRATEGIA"
                            ? "Estrategia"
                            : c.etapa_actual === "DIAGNOSTICADO"
                            ? "Diagnóstico"
                            : "Borrador"}
                        </span>
                        {c.canton && <span>{c.canton}</span>}
                        {c.total_documentos > 0 && (
                          <span>· {c.total_documentos} docs</span>
                        )}
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {/* Menú de apartados independientes del caso actual (sin apilar ni hacer scroll vertical largo) */}
          {matter && (
            <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
              <button
                type="button"
                onClick={() => setActiveApartado("ingreso")}
                className={`inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-semibold transition ${
                  activeApartado === "ingreso"
                    ? "bg-slate-900 text-white shadow-sm"
                    : "border border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                }`}
              >
                <FileText className="h-3.5 w-3.5" />
                1. Planteamiento y Documentos
              </button>

              <button
                type="button"
                disabled={!diagnosis}
                onClick={() => diagnosis && setActiveApartado("diagnostico")}
                className={`inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-semibold transition disabled:cursor-not-allowed disabled:opacity-45 ${
                  activeApartado === "diagnostico"
                    ? "bg-blue-600 text-white shadow-sm"
                    : "border border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                }`}
              >
                <Stethoscope className="h-3.5 w-3.5" />
                2. Diagnóstico Jurídico
              </button>

              <button
                type="button"
                disabled={!strategy}
                onClick={() => strategy && setActiveApartado("estrategia")}
                className={`inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-semibold transition disabled:cursor-not-allowed disabled:opacity-45 ${
                  activeApartado === "estrategia"
                    ? "bg-amber-400 text-slate-950 shadow-sm"
                    : "border border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                }`}
              >
                <Scale className="h-3.5 w-3.5" />
                3. Estrategia, Normativa y Escritos
              </button>

              {activeCaseId && (
                <span className="ml-auto inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-medium text-slate-600">
                  <ClipboardCheck className="h-3 w-3 text-emerald-600" />
                  Expediente activo #{activeCaseId.slice(0, 8)}
                </span>
              )}
            </div>
          )}
        </div>

        {banner && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-900">
            <div className="flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
              <span>{banner}</span>
            </div>
            <button
              type="button"
              onClick={() => setBanner(null)}
              className="rounded px-2 py-0.5 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100"
            >
              Cerrar
            </button>
          </div>
        )}

        {error && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
            <div className="flex items-center gap-2.5">
              <AlertCircle className="h-5 w-5 shrink-0 text-rose-600" />
              <span>{error}</span>
            </div>
            <Link
              href="/"
              className="rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-xs font-semibold text-rose-800 hover:bg-rose-100"
            >
              Volver a Materias
            </Link>
          </div>
        )}

        {loadingMatter || loadingCase ? (
          <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-600 shadow-sm">
            <RefreshCw className="mx-auto mb-2.5 h-5 w-5 animate-spin text-blue-600" />
            <p className="font-semibold text-slate-800">
              {loadingCase
                ? "Abriendo expediente y documentos guardados..."
                : "Cargando apartado de la materia..."}
            </p>
          </div>
        ) : (
          matter && (
            <>
              {activeApartado === "ingreso" && (
                <CaseIntakeForm
                  key={`intake-${matter.id}-${workspaceResetNonce}`}
                  matter={matter}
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

              {activeApartado === "diagnostico" && diagnosis && (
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

              {activeApartado === "estrategia" && strategy && (
                <StrategyViewer
                  key={`${strategy.case_id}-${workspaceResetNonce}`}
                  result={strategy}
                  onRefinementApplied={handleRefinementApplied}
                  onRedirectMatter={handleRedirectMatter}
                />
              )}
            </>
          )
        )}
      </main>
    </div>
  );
}

export default function MateriaWorkspacePage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-slate-50 flex items-center justify-center p-8 text-sm text-slate-600">
          <Loader2 className="mr-2 h-5 w-5 animate-spin text-blue-600" />
          Cargando materia jurídica...
        </div>
      }
    >
      <MateriaWorkspaceContent />
    </Suspense>
  );
}
