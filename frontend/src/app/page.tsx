"use client";

import { useEffect, useRef, useState } from "react";
import { AlertCircle, ArrowLeft, BookOpen, RefreshCw, Scale } from "lucide-react";
import {
  construirEstrategia,
  crearCasoBorrador,
  diagnosticarCaso,
  fetchMaterias,
  rediagnosticarConDocumentos,
  saveCaseSnapshot,
  type DiagnosisResponse,
  type LegalMatter,
  type PosturaLitigio,
  type RefinementItem,
  type StrategyResponse,
} from "@/lib/api";
import { MatterBoard } from "@/components/MatterBoard";
import { CaseIntakeForm } from "@/components/CaseIntakeForm";
import { DiagnosisReviewPanel } from "@/components/DiagnosisReviewPanel";
import { StrategyViewer } from "@/components/StrategyViewer";
import { LegalLibraryViewer } from "@/components/LegalLibraryViewer";

export default function HomePage() {
  const [materias, setMaterias] = useState<LegalMatter[]>([]);
  const [selectedMatter, setSelectedMatter] = useState<LegalMatter | null>(null);
  const [diagnosis, setDiagnosis] = useState<DiagnosisResponse | null>(null);
  const [strategy, setStrategy] = useState<StrategyResponse | null>(null);
  const [draftRelato, setDraftRelato] = useState("");
  const [draftCanton, setDraftCanton] = useState("Quito");
  const [draftCaseId, setDraftCaseId] = useState<string | null>(null);
  const [showBiblioteca, setShowBiblioteca] = useState(false);
  const draftPromiseRef = useRef<Promise<string> | null>(null);

  const [loadingMaterias, setLoadingMaterias] = useState(true);
  const [loadingDiagnosis, setLoadingDiagnosis] = useState(false);
  const [refreshingDiagnosis, setRefreshingDiagnosis] = useState(false);
  const [loadingStrategy, setLoadingStrategy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchMaterias()
      .then((data) => {
        setMaterias(data);
        if (data.length > 0) setSelectedMatter(data[0]);
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoadingMaterias(false));
  }, []);

  const handleSelectMatter = (matter: LegalMatter) => {
    setSelectedMatter(matter);
    setDiagnosis(null);
    setStrategy(null);
    setDraftRelato("");
    setDraftCaseId(null);
    draftPromiseRef.current = null;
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
      setDiagnosis(res);
      saveCaseSnapshot({
        case_id: res.case_id,
        materia_id: res.materia_id,
        canton: res.canton,
        relato_original: payload.relato_hechos,
        fechas_clave: payload.fechas_clave,
        documentos_disponibles: payload.documentos_disponibles,
        problema_juridico_actual: res.problema_juridico_actual,
        diagnostico: res.diagnostico,
      });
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
        diagnostico: res.diagnostico,
      });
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
  };

  const handleRedirectMatter = (
    matterId: string,
    contextText: string,
    canton: string
  ) => {
    const target = materias.find((m) => m.id === matterId);
    if (!target) return;
    setSelectedMatter(target);
    setDiagnosis(null);
    setStrategy(null);
    setDraftRelato(contextText);
    setDraftCanton(canton || "Quito");
    setDraftCaseId(null);
    draftPromiseRef.current = null;
    setError(null);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const handleReset = () => {
    setDiagnosis(null);
    setStrategy(null);
    setDraftRelato("");
    setDraftCaseId(null);
    draftPromiseRef.current = null;
    setError(null);
  };

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-200 bg-slate-900 text-white">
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

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setShowBiblioteca((v) => !v)}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                showBiblioteca
                  ? "border-amber-400 bg-amber-400 text-slate-950 hover:bg-amber-300"
                  : "border-slate-700 bg-slate-800 text-slate-100 hover:border-amber-400/70 hover:bg-slate-700"
              }`}
            >
              {showBiblioteca ? (
                <>
                  <ArrowLeft className="h-3.5 w-3.5" />
                  Volver al Caso Actual
                </>
              ) : (
                <>
                  <BookOpen className="h-3.5 w-3.5 text-amber-400" />
                  Códigos y Leyes (PDF)
                </>
              )}
            </button>

            {diagnosis && !showBiblioteca && (
              <button
                type="button"
                onClick={handleReset}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                Nuevo Caso
              </button>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        {showBiblioteca && (
          <div className="mb-8">
            <LegalLibraryViewer />
          </div>
        )}

        <div className={showBiblioteca ? "hidden" : "space-y-8"}>
          {error && (
            <div className="flex items-center gap-2.5 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
              <AlertCircle className="h-5 w-5 shrink-0 text-rose-600" />
              <span>{error}</span>
            </div>
          )}

          {loadingMaterias ? (
            <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-600">
              Cargando catálogo jurídico ecuatoriano...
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
              matter={selectedMatter}
              loading={loadingDiagnosis}
              initialRelato={draftRelato}
              initialCanton={draftCanton}
              draftCaseId={draftCaseId}
              onEnsureDraftCaseId={handleEnsureDraftCaseId}
              onSubmit={handleDiagnose}
            />
          )}

          {diagnosis && (
            <DiagnosisReviewPanel
              diagnosis={diagnosis}
              loadingStrategy={loadingStrategy}
              refreshingDiagnosis={refreshingDiagnosis}
              strategyError={error}
              onRefreshDiagnosis={handleRefreshDiagnosis}
              onBuildStrategy={handleBuildStrategy}
            />
          )}

          {strategy && (
            <StrategyViewer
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
