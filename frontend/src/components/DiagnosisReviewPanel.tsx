"use client";

import { useEffect, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  ClipboardCheck,
  Edit3,
  GitFork,
  Loader2,
  Shield,
  ShieldAlert,
  Sparkles,
  Sword,
  Users,
} from "lucide-react";
import type {
  DiagnosisResponse,
  EstadoOportunidadPlazo,
  PosturaLitigio,
} from "@/lib/api";
import { CaseDocumentsVault } from "@/components/CaseDocumentsVault";

interface DiagnosisReviewPanelProps {
  diagnosis: DiagnosisResponse;
  initialPostura?: PosturaLitigio;
  loadingStrategy: boolean;
  refreshingDiagnosis?: boolean;
  strategyError?: string | null;
  onRefreshDiagnosis?: () => Promise<void>;
  onBuildStrategy: (postura: PosturaLitigio, problemaConfirmado: string) => void;
}

const PLAZO_ESTADO_CONFIG: Record<
  EstadoOportunidadPlazo,
  { label: string; badgeClass: string }
> = {
  EN_TERMINO: {
    label: "En término / plazo vigente",
    badgeClass: "bg-emerald-100 text-emerald-800 border-emerald-200",
  },
  ALERTA_PROXIMO_A_VENCER: {
    label: "Alerta: próximo a vencer",
    badgeClass: "bg-amber-100 text-amber-900 border-amber-300",
  },
  CRITICO_INMINENTE: {
    label: "Crítico: vencimiento inminente",
    badgeClass: "bg-rose-600 text-white border-rose-700",
  },
  POSIBLEMENTE_CADUCADO_O_PRESCRITO: {
    label: "Posiblemente caducado o prescrito",
    badgeClass: "bg-rose-700 text-white border-rose-800",
  },
  SIN_CADUCIDAD_CONSTITUCIONAL: {
    label: "Sin caducidad (vía constitucional)",
    badgeClass: "bg-blue-100 text-blue-800 border-blue-200",
  },
  INDETERMINADO_SIN_FECHA: {
    label: "Indeterminado (verificar fecha)",
    badgeClass: "bg-slate-200 text-slate-800 border-slate-300",
  },
};

export function DiagnosisReviewPanel({
  diagnosis,
  initialPostura,
  loadingStrategy,
  refreshingDiagnosis = false,
  strategyError = null,
  onRefreshDiagnosis,
  onBuildStrategy,
}: DiagnosisReviewPanelProps) {
  const [problemaEditado, setProblemaEditado] = useState(
    diagnosis.problema_juridico_actual
  );
  const [postura, setPostura] = useState<PosturaLitigio>(
    initialPostura || "ACCIONANTE"
  );

  useEffect(() => {
    setProblemaEditado(diagnosis.problema_juridico_actual);
  }, [diagnosis.problema_juridico_actual]);

  useEffect(() => {
    if (initialPostura) {
      setPostura(initialPostura);
    }
  }, [initialPostura, diagnosis.case_id]);

  const d = diagnosis.diagnostico;
  const trampas = diagnosis.auditoria_trampas_procesales || d.auditoria_trampas_procesales;
  const nivelAlerta = trampas?.nivel_alerta_trampas || "BAJO";
  const nivelStyles =
    nivelAlerta === "CRITICO"
      ? "border-rose-300 bg-rose-50/70"
      : nivelAlerta === "ALTO"
      ? "border-amber-300 bg-amber-50/70"
      : nivelAlerta === "MEDIO"
      ? "border-yellow-300 bg-yellow-50/60"
      : "border-slate-200 bg-slate-50/70";
  const nivelBadge =
    nivelAlerta === "CRITICO"
      ? "bg-rose-600 text-white"
      : nivelAlerta === "ALTO"
      ? "bg-amber-600 text-white"
      : nivelAlerta === "MEDIO"
      ? "bg-amber-200 text-amber-950"
      : "bg-emerald-100 text-emerald-800";

  const computo = trampas?.computo_caducidad_prescripcion;
  const plazoCfg =
    (computo?.estado_oportunidad && PLAZO_ESTADO_CONFIG[computo.estado_oportunidad]) ||
    PLAZO_ESTADO_CONFIG.INDETERMINADO_SIN_FECHA;

  return (
    <section className="space-y-6 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-4">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">
            3. Diagnóstico Técnico y Selección de Postura
          </h2>
          <p className="text-sm text-slate-600">
            Revise los hechos ordenados, verifique plazos/trampas procesales y elija su enfoque de patrocinio.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded-full bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-700">
            Vía sugerida: {d.via_procedimental_sugerida}
          </span>
          {d.organo_competente_sugerido && (
            <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700">
              Órgano: {d.organo_competente_sugerido}
            </span>
          )}
        </div>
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

      {/* Auditoría de Trampas Procesales y Cómputo de Plazos (Fase 2) */}
      {trampas && (
        <div className={`space-y-4 rounded-xl border-2 p-4 ${nivelStyles}`}>
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <ShieldAlert className="h-4 w-4 text-rose-600" />
                Trampas Procesales y Cómputo de Plazos
              </h3>
              {trampas.resumen_ejecutivo_trampas && (
                <p className="mt-1 text-xs leading-relaxed text-slate-700">
                  {trampas.resumen_ejecutivo_trampas}
                </p>
              )}
            </div>
            <span className={`rounded-full px-3 py-1 text-[11px] font-bold ${nivelBadge}`}>
              Nivel de alerta: {nivelAlerta}
            </span>
          </div>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {/* 1. Cómputo de caducidad / prescripción */}
            <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-3.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <span className="flex items-center gap-1.5 font-bold text-slate-900">
                  <CalendarClock className="h-4 w-4 text-blue-600" />
                  Cómputo de Caducidad y Prescripción
                </span>
                <span
                  className={`rounded-full border px-2 py-0.5 text-[10px] font-bold ${plazoCfg.badgeClass}`}
                >
                  {plazoCfg.label}
                </span>
              </div>
              {computo?.plazo_o_termino_legal_aplicable && (
                <p className="font-semibold text-slate-800">
                  Plazo aplicable: {computo.plazo_o_termino_legal_aplicable}
                </p>
              )}
              <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-slate-600">
                {computo?.fecha_hecho_o_notificacion_detectada && (
                  <span>
                    <strong>Fecha detectada:</strong> {computo.fecha_hecho_o_notificacion_detectada}
                  </span>
                )}
                {computo?.fecha_referencia_actual && (
                  <span>
                    <strong>Fecha cálculo:</strong> {computo.fecha_referencia_actual}
                  </span>
                )}
                {typeof computo?.dias_transcurridos === "number" && (
                  <span className="font-semibold text-blue-700">
                    {computo.dias_transcurridos} día(s) transcurrido(s)
                  </span>
                )}
              </div>
              {computo?.detalle_calculo_y_advertencia && (
                <p className="leading-relaxed text-slate-700">
                  {computo.detalle_calculo_y_advertencia}
                </p>
              )}
            </div>

            {/* 2. Conflicto de vías y subsidiariedad */}
            <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-3.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <span className="flex items-center gap-1.5 font-bold text-slate-900">
                  <GitFork className="h-4 w-4 text-indigo-600" />
                  Control de Vía y Subsidiariedad
                </span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                    trampas.conflicto_vias_y_subsidiariedad.existe_conflicto_o_riesgo ||
                    !trampas.conflicto_vias_y_subsidiariedad.via_seleccionada_es_idonea
                      ? "bg-rose-100 text-rose-800"
                      : "bg-emerald-100 text-emerald-800"
                  }`}
                >
                  {trampas.conflicto_vias_y_subsidiariedad.existe_conflicto_o_riesgo ||
                  !trampas.conflicto_vias_y_subsidiariedad.via_seleccionada_es_idonea
                    ? "Riesgo de vía / improcedencia"
                    : "Vía procesal idónea"}
                </span>
              </div>
              {trampas.conflicto_vias_y_subsidiariedad.via_correcta_recomendada && (
                <p className="font-semibold text-slate-800">
                  Vía recomendada: {trampas.conflicto_vias_y_subsidiariedad.via_correcta_recomendada}
                </p>
              )}
              {trampas.conflicto_vias_y_subsidiariedad.riesgo_inadmision_o_improcedencia && (
                <p className="leading-relaxed text-slate-700">
                  {trampas.conflicto_vias_y_subsidiariedad.riesgo_inadmision_o_improcedencia}
                </p>
              )}
            </div>

            {/* 3. Litisconsorcio necesario y PGE (Art. 6 LOPGE) */}
            <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-3.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <span className="flex items-center gap-1.5 font-bold text-slate-900">
                  <Users className="h-4 w-4 text-amber-600" />
                  Litisconsorcio y Terceros Obligatorios
                </span>
                <div className="flex flex-wrap gap-1">
                  {trampas.litisconsorcio_y_terceros_obligatorios.debe_contar_con_pge && (
                    <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-800">
                      Citar a PGE (Art. 6 LOPGE)
                    </span>
                  )}
                  {trampas.litisconsorcio_y_terceros_obligatorios.requiere_integracion_litisconsorcio && (
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-900">
                      Litisconsorcio necesario
                    </span>
                  )}
                </div>
              </div>
              {trampas.litisconsorcio_y_terceros_obligatorios.terceros_obligatorios.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {trampas.litisconsorcio_y_terceros_obligatorios.terceros_obligatorios.map(
                    (t, idx) => (
                      <span
                        key={idx}
                        className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-800"
                      >
                        {t}
                      </span>
                    )
                  )}
                </div>
              )}
              {trampas.litisconsorcio_y_terceros_obligatorios.riesgo_nulidad_procesal && (
                <p className="leading-relaxed text-slate-700">
                  {trampas.litisconsorcio_y_terceros_obligatorios.riesgo_nulidad_procesal}
                </p>
              )}
            </div>

            {/* 4. Procedibilidad, vía administrativa y prejudicialidad */}
            <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-3.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <span className="flex items-center gap-1.5 font-bold text-slate-900">
                  <ClipboardCheck className="h-4 w-4 text-emerald-600" />
                  Procedibilidad y Prejudicialidad
                </span>
                <div className="flex flex-wrap gap-1">
                  {trampas.procedibilidad_y_prejudicialidad.existe_prejudicialidad_penal_civil && (
                    <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-800">
                      Prejudicialidad
                    </span>
                  )}
                  {trampas.procedibilidad_y_prejudicialidad.requiere_agotamiento_via_administrativa && (
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-900">
                      Agotar vía administrativa
                    </span>
                  )}
                </div>
              </div>
              {trampas.procedibilidad_y_prejudicialidad.mediacion_obligatoria_o_recomendada && (
                <p className="font-medium text-slate-800">
                  Mediación: {trampas.procedibilidad_y_prejudicialidad.mediacion_obligatoria_o_recomendada}
                </p>
              )}
              {trampas.procedibilidad_y_prejudicialidad.requisitos_previos_obligatorios.length > 0 && (
                <ul className="list-disc space-y-0.5 pl-4 text-slate-700">
                  {trampas.procedibilidad_y_prejudicialidad.requisitos_previos_obligatorios.map(
                    (req, idx) => (
                      <li key={idx}>{req}</li>
                    )
                  )}
                </ul>
              )}
              {trampas.procedibilidad_y_prejudicialidad.detalle_procedibilidad && (
                <p className="leading-relaxed text-slate-700">
                  {trampas.procedibilidad_y_prejudicialidad.detalle_procedibilidad}
                </p>
              )}
            </div>
          </div>
        </div>
      )}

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
          className="w-full rounded-lg border border-slate-300 bg-white p-3 text-sm font-medium text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/20"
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
