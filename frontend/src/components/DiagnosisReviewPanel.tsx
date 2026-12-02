"use client";

import { useEffect, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Edit3,
  Loader2,
  Shield,
  Sword,
  Sparkles,
} from "lucide-react";
import type { DiagnosisResponse, PosturaLitigio } from "@/lib/api";
import { CaseDocumentsVault } from "@/components/CaseDocumentsVault";

interface DiagnosisReviewPanelProps {
  diagnosis: DiagnosisResponse;
  loadingStrategy: boolean;
  refreshingDiagnosis?: boolean;
  strategyError?: string | null;
  onRefreshDiagnosis?: () => Promise<void>;
  onBuildStrategy: (postura: PosturaLitigio, problemaConfirmado: string) => void;
}

export function DiagnosisReviewPanel({
  diagnosis,
  loadingStrategy,
  refreshingDiagnosis = false,
  strategyError = null,
  onRefreshDiagnosis,
  onBuildStrategy,
}: DiagnosisReviewPanelProps) {
  const [problemaEditado, setProblemaEditado] = useState(
    diagnosis.problema_juridico_actual
  );
  const [postura, setPostura] = useState<PosturaLitigio>("ACCIONANTE");

  useEffect(() => {
    setProblemaEditado(diagnosis.problema_juridico_actual);
  }, [diagnosis.problema_juridico_actual]);

  const d = diagnosis.diagnostico;

  return (
    <section className="space-y-6 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-4">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">
            3. Diagnóstico Técnico y Selección de Postura
          </h2>
          <p className="text-sm text-slate-600">
            Revise los hechos ordenados, afine el problema jurídico y elija su enfoque de patrocinio.
          </p>
        </div>
        <span className="rounded-full bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-700">
          Vía sugerida: {d.via_procedimental_sugerida}
        </span>
      </div>

      {/* Verificación de materia */}
      <div
        className={`flex items-start gap-3 rounded-lg border p-3.5 text-sm ${
          d.materia_corresponde
            ? "border-emerald-200 bg-emerald-50/70 text-emerald-900"
            : "border-amber-200 bg-amber-50 text-amber-900"
        }`}
      >
        {d.materia_corresponde ? (
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
        ) : (
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
        )}
        <div>
          <p className="font-medium">
            {d.materia_corresponde
              ? `Materia confirmada: ${diagnosis.materia_nombre}`
              : `Sugerencia de cambio de materia (${d.materia_sugerida_id})`}
          </p>
          <p className="mt-0.5 text-xs opacity-90">{d.justificacion_materia}</p>
        </div>
      </div>

      {/* Hechos cronológicos */}
      <div>
        <h3 className="mb-2 text-sm font-semibold text-slate-800">
          Hechos Jurídicamente Relevantes (Orden Cronológico)
        </h3>
        <div className="space-y-2">
          {d.hechos_relevantes.map((h) => (
            <div
              key={h.orden}
              className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 text-sm"
            >
              <div className="flex items-center gap-2 text-xs font-semibold text-blue-700">
                <span>#{h.orden}</span>
                <span>·</span>
                <span>{h.fecha_aproximada}</span>
              </div>
              <p className="mt-1 text-slate-900">{h.hecho}</p>
              <p className="mt-1 text-xs text-slate-600">{h.relevancia_juridica}</p>
            </div>
          ))}
        </div>
      </div>

      {/* Alertas y lagunas */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="rounded-lg border border-amber-200 bg-amber-50/50 p-4">
          <h4 className="mb-2 flex items-center gap-1.5 text-sm font-semibold text-amber-900">
            <AlertTriangle className="h-4 w-4 text-amber-600" />
            Alertas de Caducidad / Prescripción
          </h4>
          <ul className="list-disc space-y-1 pl-4 text-xs text-amber-900">
            {d.alertas_caducidad_prescripcion.map((a, i) => (
              <li key={i}>{a}</li>
            ))}
          </ul>
        </div>

        <div className="rounded-lg border border-slate-200 bg-slate-50 p-4">
          <h4 className="mb-2 text-sm font-semibold text-slate-800">
            Lagunas Probatorias por Confirmar
          </h4>
          <ul className="list-disc space-y-1 pl-4 text-xs text-slate-700">
            {d.lagunas_probatorias.map((l, i) => (
              <li key={i}>{l}</li>
            ))}
          </ul>
        </div>
      </div>

      {/* Bóveda Documental (Capa 8) */}
      <CaseDocumentsVault
        caseId={diagnosis.case_id}
        onRefreshDiagnosis={onRefreshDiagnosis}
        refreshingDiagnosis={refreshingDiagnosis}
      />

      {/* Editor del problema jurídico */}
      <div>
        <label className="mb-1.5 flex items-center gap-1.5 text-sm font-semibold text-slate-800">
          <Edit3 className="h-4 w-4 text-blue-600" />
          Problema Jurídico Principal (Editable antes de investigar)
        </label>
        <textarea
          rows={3}
          value={problemaEditado}
          onChange={(e) => setProblemaEditado(e.target.value)}
          className="w-full rounded-lg border border-slate-300 p-3 text-sm font-medium text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/20"
        />
      </div>

      {/* Selector dual Accionante / Accionado */}
      <div>
        <h3 className="mb-2 text-sm font-semibold text-slate-800">
          Seleccione la Postura de Patrocinio
        </h3>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          <button
            type="button"
            onClick={() => setPostura("ACCIONANTE")}
            className={`flex items-start gap-3 rounded-xl border p-4 text-left transition ${
              postura === "ACCIONANTE"
                ? "border-blue-600 bg-blue-50 ring-2 ring-blue-600/20"
                : "border-slate-200 hover:border-blue-300"
            }`}
          >
            <Sword
              className={`mt-0.5 h-5 w-5 ${
                postura === "ACCIONANTE" ? "text-blue-600" : "text-slate-500"
              }`}
            />
            <div>
              <p className="font-semibold text-slate-900">ACCIONANTE</p>
              <p className="text-xs text-slate-600">
                Quien demanda, acciona o denuncia. Redacta pretensión técnica, medidas cautelares y mapa de riesgos.
              </p>
            </div>
          </button>

          <button
            type="button"
            onClick={() => setPostura("ACCIONADO")}
            className={`flex items-start gap-3 rounded-xl border p-4 text-left transition ${
              postura === "ACCIONADO"
                ? "border-indigo-600 bg-indigo-50 ring-2 ring-indigo-600/20"
                : "border-slate-200 hover:border-indigo-300"
            }`}
          >
            <Shield
              className={`mt-0.5 h-5 w-5 ${
                postura === "ACCIONADO" ? "text-indigo-600" : "text-slate-500"
              }`}
            />
            <div>
              <p className="font-semibold text-slate-900">ACCIONADO</p>
              <p className="text-xs text-slate-600">
                Quien contesta, excepciona o se defiende. Desglosa excepciones previas, nulidades, ataque probatorio y reconvención.
              </p>
            </div>
          </button>
        </div>
      </div>

      {strategyError && (
        <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
          <span>{strategyError}</span>
        </div>
      )}

      <div className="flex justify-end pt-2">
        <button
          type="button"
          disabled={loadingStrategy || problemaEditado.trim().length < 10}
          onClick={() => onBuildStrategy(postura, problemaEditado.trim())}
          className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-6 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {loadingStrategy ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              Investigando Normativa + CCE/CNJ y Construyendo Estrategia...
            </>
          ) : (
            <>
              <Sparkles className="h-4 w-4 text-amber-400" />
              Construir Estrategia Blindada (Capas 4 y 5)
            </>
          )}
        </button>
      </div>
    </section>
  );
}
