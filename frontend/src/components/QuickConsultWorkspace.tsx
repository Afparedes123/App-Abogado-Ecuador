"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRightCircle,
  BookOpen,
  Check,
  CheckCircle2,
  Clock,
  Compass,
  Copy,
  Download,
  ExternalLink,
  FileText,
  History,
  Info,
  Loader2,
  MessageSquarePlus,
  PanelRightClose,
  PanelRightOpen,
  Scale,
  Search,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Split,
  Trash2,
  Zap,
} from "lucide-react";
import {
  ejecutarConsultaRapida,
  eliminarConsultaRapida,
  exportarConsultaRapidaDocx,
  fetchConsultaRapidaDetalle,
  fetchHistorialConsultasRapidas,
  loadQuickConsultState,
  saveQuickConsultState,
  type QuickConsultHistoryItem,
  type QuickConsultResponse,
} from "@/lib/api";

const CONSULT_TYPE_LABELS: Record<string, string> = {
  SANCION_O_ESCALA: "Sanción o Escala",
  PROCEDIMIENTO_TRAMITE: "Procedimiento y Trámite",
  REGIMEN_DERECHOS: "Régimen de Derechos",
  PLAZO_PRESCRIPCION: "Plazo o Prescripción",
  OTRO: "Consulta Jurídica",
};

const LOADING_PROGRESS_STAGES: string[] = [
  "Identificando figura procesal, vía aplicable y artículos candidatos...",
  "Verificando artículos en normativa vigente (Biblioteca PDF y Registro Oficial)...",
  "Razonando estrategia procesal profunda con pensamiento alto (Gemini 4)...",
  "Auditando correspondencia literal de cada artículo y límites procesales...",
];

const EXAMPLE_CHIPS: string[] = [
  "Sanción por conducir en estado de embriaguez",
  "Docente falta más de 5 días sin justificativo",
  "Devolución de vehículo retenido por accidente de tránsito",
  "Requisitos y plazo para impugnar una contravención de tránsito",
];

const MATTER_OPTIONS: Array<{ value: string; label: string }> = [
  { value: "", label: "Automático (detectar según pregunta)" },
  { value: "Tránsito y Transporte", label: "Tránsito y Transporte" },
  { value: "Penal y Violencia", label: "Penal (COIP)" },
  { value: "Laboral y Seguridad Social", label: "Laboral / LOSEP / LOEI" },
  { value: "Civil y Sucesiones", label: "Civil y Sucesiones (COGEP)" },
  { value: "Familia, Niñez y Adolescencia", label: "Familia y Niñez (CONA)" },
  { value: "Administrativo y Contratación Pública", label: "Administrativo (COA / LOSNCP)" },
  { value: "Constitucional", label: "Constitucional (CRE / LOGJCC)" },
  { value: "Mercantil e Inquilinato", label: "Mercantil e Inquilinato" },
];

interface QuickConsultWorkspaceProps {
  onEscalateToCase?: (consult: QuickConsultResponse) => void;
}

export function QuickConsultWorkspace({ onEscalateToCase }: QuickConsultWorkspaceProps) {
  const router = useRouter();
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const stateHydratedRef = useRef(false);

  const [pregunta, setPregunta] = useState("");
  const [materiaOpcional, setMateriaOpcional] = useState("");
  const [loading, setLoading] = useState(false);
  const [loadingStageIdx, setLoadingStageIdx] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const [activeResult, setActiveResult] = useState<QuickConsultResponse | null>(null);
  const [followUpText, setFollowUpText] = useState("");
  const [loadingFollowUp, setLoadingFollowUp] = useState(false);
  const [copiedAnswer, setCopiedAnswer] = useState(false);
  const [downloadingDocx, setDownloadingDocx] = useState(false);

  const [showHistory, setShowHistory] = useState(true);
  const [historyFilter, setHistoryFilter] = useState("");
  const [historyItems, setHistoryItems] = useState<QuickConsultHistoryItem[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);

  useEffect(() => {
    if (!loading && !loadingFollowUp) {
      setLoadingStageIdx(0);
      return;
    }
    setLoadingStageIdx(0);
    const interval = setInterval(() => {
      setLoadingStageIdx((prev) =>
        prev < LOADING_PROGRESS_STAGES.length - 1 ? prev + 1 : prev
      );
    }, 5500);
    return () => clearInterval(interval);
  }, [loading, loadingFollowUp]);

  useEffect(() => {
    const saved = loadQuickConsultState();
    if (saved) {
      if (saved.pregunta) setPregunta(saved.pregunta);
      if (saved.materiaOpcional) setMateriaOpcional(saved.materiaOpcional);
      if (saved.activeResult) setActiveResult(saved.activeResult);
    }
    stateHydratedRef.current = true;
  }, []);

  useEffect(() => {
    if (!stateHydratedRef.current) return;
    saveQuickConsultState({
      pregunta,
      materiaOpcional,
      activeResult,
    });
  }, [pregunta, materiaOpcional, activeResult]);

  const refreshHistory = (q: string = historyFilter) => {
    setLoadingHistory(true);
    fetchHistorialConsultasRapidas(q, 30)
      .then(setHistoryItems)
      .catch(() => {})
      .finally(() => setLoadingHistory(false));
  };

  useEffect(() => {
    const timer = setTimeout(() => {
      refreshHistory(historyFilter);
    }, 180);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [historyFilter]);

  const adjustTextareaHeight = () => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
  };

  const submitQuestion = async (rawText: string, parentId?: string | null) => {
    const clean = rawText.trim();
    if (clean.length < 4) return;

    setError(null);
    if (parentId) {
      setLoadingFollowUp(true);
    } else {
      setLoading(true);
    }

    try {
      const res = await ejecutarConsultaRapida({
        pregunta: clean,
        materia_opcional: materiaOpcional || null,
        parent_id: parentId || null,
      });
      setActiveResult(res);
      if (parentId) {
        setFollowUpText("");
      }
      refreshHistory(historyFilter);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "No se pudo procesar la consulta rápida."
      );
    } finally {
      setLoading(false);
      setLoadingFollowUp(false);
    }
  };

  const handleSelectHistory = async (consultId: string) => {
    setError(null);
    setLoading(true);
    try {
      const detail = await fetchConsultaRapidaDetalle(consultId);
      setActiveResult(detail);
      setPregunta(detail.pregunta);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error recuperando la consulta.");
    } finally {
      setLoading(false);
    }
  };

  const handleDeleteHistory = async (consultId: string, e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      await eliminarConsultaRapida(consultId);
      setHistoryItems((prev) => prev.filter((it) => it.id !== consultId));
      if (activeResult?.id === consultId) {
        setActiveResult(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo eliminar.");
    }
  };

  const buildPlainTextSummary = (r: QuickConsultResponse): string => {
    const lines: string[] = [
      `ANÁLISIS JURÍDICO PROCESAL — ECUADOR`,
      `Pregunta: ${r.pregunta}`,
      `Materia: ${r.materia_detectada}`,
    ];

    if (r.nota_factica_preliminar) {
      lines.push(``, `NOTA FÁCTICA PRELIMINAR:`, r.nota_factica_preliminar);
    }

    lines.push(``, `TESIS JURÍDICA Y RESPUESTA DIRECTA:`, r.respuesta_directa);

    if (r.mapa_normativo_exacto && r.mapa_normativo_exacto.length > 0) {
      lines.push(``, `MAPA NORMATIVO EXACTO VERIFICADO:`);
      r.mapa_normativo_exacto.forEach((m) =>
        lines.push(`• ${m.eje_normativo} | ${m.cuerpo_legal} (${m.articulos_exactos}): ${m.aplicacion_exacta_al_caso}`)
      );
    }

    if (r.diagnostico_tecnico_procesal) {
      lines.push(``, `DIAGNÓSTICO TÉCNICO-PROCESAL:`, r.diagnostico_tecnico_procesal);
    }

    if (r.alcance_y_limites_reales) {
      if (r.alcance_y_limites_reales.que_si_produce_o_gana.length > 0) {
        lines.push(``, `QUÉ SÍ PRODUCE / VENTAJAS CONSOLIDADAS:`);
        r.alcance_y_limites_reales.que_si_produce_o_gana.forEach((it) => lines.push(`✓ ${it}`));
      }
      if (r.alcance_y_limites_reales.que_no_produce_y_riesgos.length > 0) {
        lines.push(``, `QUÉ NO PRODUCE / RIESGOS A EVITAR:`);
        r.alcance_y_limites_reales.que_no_produce_y_riesgos.forEach((it) => lines.push(`✕ ${it}`));
      }
    }

    if (r.hoja_de_ruta_estrategica && r.hoja_de_ruta_estrategica.length > 0) {
      lines.push(``, `HOJA DE RUTA ESTRATÉGICA:`);
      r.hoja_de_ruta_estrategica.forEach((h, idx) => {
        lines.push(`${idx + 1}. [${h.fase}] ${h.titulo}`);
        h.actuaciones_concretas.forEach((act) => lines.push(`   - ${act}`));
        if (h.limites_recursivos) lines.push(`   Límites recursivos: ${h.limites_recursivos}`);
      });
    }

    if (r.regimenes_o_supuestos.length > 0) {
      lines.push(``, `ESCENARIOS / REGÍMENES APLICABLES:`);
      r.regimenes_o_supuestos.forEach((reg, idx) => lines.push(`${idx + 1}. ${reg}`));
    }

    if (r.tabla_escalas_o_comparativa && r.tabla_escalas_o_comparativa.filas.length > 0) {
      lines.push(``, `${r.tabla_escalas_o_comparativa.titulo.toUpperCase()}:`);
      lines.push(r.tabla_escalas_o_comparativa.columnas.join(" | "));
      r.tabla_escalas_o_comparativa.filas.forEach((f) => lines.push(`- ${f.join(" | ")}`));
    }

    if (r.procedimiento_paso_a_paso.length > 0) {
      lines.push(``, `PROCEDIMIENTO PASO A PASO:`);
      r.procedimiento_paso_a_paso.forEach((p) =>
        lines.push(`Paso ${p.paso}: ${p.accion} (Ante: ${p.ante_quien} | ${p.plazo_o_requisito})`)
      );
    }

    if (r.base_legal_exacta.length > 0) {
      lines.push(``, `BASE LEGAL VIGENTE (ECUADOR):`);
      r.base_legal_exacta.forEach((b) =>
        lines.push(`• ${b.cuerpo_legal} — ${b.numero_articulo} [${b.estado_vigencia}]: ${b.resumen_norma}`)
      );
    }

    if (r.jurisprudencia_citada && r.jurisprudencia_citada.length > 0) {
      lines.push(``, `JURISPRUDENCIA VERIFICADA:`);
      r.jurisprudencia_citada.forEach((j) =>
        lines.push(`• ${j.organo} — ${j.numero_sentencia}: ${j.criterio_aplicable}`)
      );
    }

    if (r.evaluacion_realismo_y_alternativas?.diagnostico_realista) {
      lines.push(
        ``,
        `ALCANCE REAL (${r.evaluacion_realismo_y_alternativas.nivel_expectativa_real}):`,
        r.evaluacion_realismo_y_alternativas.diagnostico_realista
      );
      r.evaluacion_realismo_y_alternativas.soluciones_alternativas.forEach((alt) =>
        lines.push(`• Alternativa: ${alt.titulo} (${alt.via_y_base_legal}) -> ${alt.resultado_esperado}`)
      );
    }

    if (r.requisitos_y_plazos_clave.length > 0) {
      lines.push(``, `REQUISITOS Y PLAZOS CLAVE:`);
      r.requisitos_y_plazos_clave.forEach((q) => lines.push(`• ${q}`));
    }

    if (r.alertas_practicas.length > 0) {
      lines.push(``, `ALERTAS PRÁCTICAS:`);
      r.alertas_practicas.forEach((a) => lines.push(`⚠ ${a}`));
    }

    return lines.join("\n");
  };

  const handleCopyResponse = () => {
    if (!activeResult) return;
    navigator.clipboard.writeText(buildPlainTextSummary(activeResult));
    setCopiedAnswer(true);
    setTimeout(() => setCopiedAnswer(false), 2200);
  };

  const handleDownloadDocx = async () => {
    if (!activeResult || downloadingDocx) return;
    setError(null);
    setDownloadingDocx(true);
    try {
      await exportarConsultaRapidaDocx(activeResult.id);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "No se pudo descargar el análisis jurídico en Word (.docx)."
      );
    } finally {
      setDownloadingDocx(false);
    }
  };

  const handleEscalate = () => {
    if (!activeResult) return;
    if (onEscalateToCase) {
      onEscalateToCase(activeResult);
      return;
    }
    const hint = (activeResult.materia_detectada || activeResult.pregunta || "").toLowerCase();
    let targetMatterId = "civil_sucesiones";
    if (hint.includes("transito") || hint.includes("tránsito") || hint.includes("lottstv")) {
      targetMatterId = "transito";
    } else if (hint.includes("laboral") || hint.includes("trabajo") || hint.includes("losep") || hint.includes("loei")) {
      targetMatterId = "laboral";
    } else if (hint.includes("penal") || hint.includes("coip") || hint.includes("violencia")) {
      targetMatterId = "penal_vif";
    } else if (hint.includes("familia") || hint.includes("niñez") || hint.includes("ninez") || hint.includes("cona")) {
      targetMatterId = "familia_ninez";
    } else if (hint.includes("administrativo") || hint.includes("coa") || hint.includes("losncp")) {
      targetMatterId = "administrativo";
    } else if (hint.includes("constitucional") || hint.includes("logjcc")) {
      targetMatterId = "constitucional";
    } else if (hint.includes("mercantil") || hint.includes("inquilinato") || hint.includes("comercio")) {
      targetMatterId = "mercantil_inquilinato";
    }
    const params = new URLSearchParams({
      escalar_pregunta: `${activeResult.pregunta}\n\nAntecedente jurídico identificado: ${activeResult.respuesta_directa}`,
    });
    router.push(`/materias/${encodeURIComponent(targetMatterId)}?${params.toString()}`);
  };

  return (
    <div className="space-y-5">
      {/* Encabezado de sección */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-bold text-slate-900">
            <Zap className="h-5 w-5 text-amber-500" />
            Consultas Jurídicas Rápidas (Ecuador)
          </h2>
          <p className="text-xs text-slate-600">
            Respuestas normativas ejecutivas en segundos con escalas vigentes, pasos procedimentales y enlace directo al PDF oficial.
          </p>
        </div>

        <button
          type="button"
          onClick={() => setShowHistory((v) => !v)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          {showHistory ? (
            <>
              <PanelRightClose className="h-3.5 w-3.5" />
              Ocultar historial ({historyItems.length})
            </>
          ) : (
            <>
              <PanelRightOpen className="h-3.5 w-3.5" />
              Ver historial ({historyItems.length})
            </>
          )}
        </button>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Columna principal: Buscador + Respuesta estructurada */}
        <div className={showHistory ? "space-y-5 lg:col-span-8" : "space-y-5 lg:col-span-12"}>
          {/* Buscador rápido */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              submitQuestion(pregunta);
            }}
            className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm space-y-3"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label className="text-xs font-semibold text-slate-700">
                Pregunta jurídica concreta
              </label>
              <select
                value={materiaOpcional}
                onChange={(e) => setMateriaOpcional(e.target.value)}
                className="rounded-lg border border-slate-300 bg-slate-50 px-2.5 py-1 text-xs text-slate-900 focus:border-blue-500 focus:outline-none"
              >
                {MATTER_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    Materia: {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="relative">
              <textarea
                ref={textareaRef}
                rows={2}
                value={pregunta}
                onChange={(e) => {
                  setPregunta(e.target.value);
                  adjustTextareaHeight();
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    submitQuestion(pregunta);
                  }
                }}
                placeholder="Escribe tu duda jurídica puntual (Enter para consultar, Shift + Enter para salto de línea)..."
                className="w-full resize-none rounded-xl border border-slate-300 bg-white p-3 pr-28 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
              />
              <button
                type="submit"
                disabled={loading || pregunta.trim().length < 4}
                className="absolute bottom-2.5 right-2.5 inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
              >
                {loading ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Send className="h-3.5 w-3.5" />
                )}
                Consultar
              </button>
            </div>

            {/* 4 chips de ejemplo clickeables */}
            <div className="flex flex-wrap items-center gap-1.5 pt-1">
              <span className="mr-1 text-[11px] font-medium text-slate-500">
                Ejemplos rápidos:
              </span>
              {EXAMPLE_CHIPS.map((chip) => (
                <button
                  key={chip}
                  type="button"
                  disabled={loading}
                  onClick={() => {
                    setPregunta(chip);
                    submitQuestion(chip);
                  }}
                  className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-left text-[11px] font-medium text-slate-700 transition hover:border-amber-300 hover:bg-amber-50 hover:text-slate-900"
                >
                  {chip}
                </button>
              ))}
            </div>
          </form>

          {error && (
            <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
              <span>{error}</span>
            </div>
          )}

          {loading && (
            <div className="rounded-2xl border border-blue-200 bg-blue-50/60 p-6 shadow-xs">
              <div className="flex items-center gap-3 text-sm font-semibold text-blue-950">
                <Loader2 className="h-5 w-5 shrink-0 animate-spin text-blue-600" />
                <span>{LOADING_PROGRESS_STAGES[loadingStageIdx]}</span>
              </div>
              <div className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-2">
                {LOADING_PROGRESS_STAGES.map((stageLabel, idx) => {
                  const isDone = idx < loadingStageIdx;
                  const isCurrent = idx === loadingStageIdx;
                  return (
                    <div
                      key={idx}
                      className={`flex items-center gap-2 rounded-lg border px-2.5 py-1.5 text-[11px] transition ${
                        isCurrent
                          ? "border-blue-300 bg-white font-semibold text-blue-900 shadow-2xs"
                          : isDone
                            ? "border-emerald-200 bg-emerald-50/70 text-emerald-800"
                            : "border-slate-200/70 bg-white/40 text-slate-400"
                      }`}
                    >
                      {isDone ? (
                        <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                      ) : isCurrent ? (
                        <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-blue-600" />
                      ) : (
                        <span className="h-2 w-2 shrink-0 rounded-full bg-slate-300" />
                      )}
                      <span className="truncate">{stageLabel}</span>
                    </div>
                  );
                })}
              </div>
              <p className="mt-3 text-[11px] text-blue-800/80">
                Análisis jurídico profundo con verificación de artículos vigentes y contraste procesal (15–40 s).
              </p>
            </div>
          )}

          {/* Respuesta estructurada estilo informe jurídico */}
          {activeResult && !loading && (
            <div className="space-y-4">
              {/* 1. Tarjeta de Tesis / Respuesta Directa + Micro-badge de transparencia */}
              <div className="rounded-2xl border border-blue-200 bg-white p-5 shadow-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="rounded-full bg-blue-100 px-2.5 py-0.5 text-[11px] font-semibold text-blue-900">
                      {activeResult.materia_detectada}
                    </span>
                    <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-700">
                      {CONSULT_TYPE_LABELS[activeResult.tipo_consulta] ||
                        activeResult.tipo_consulta.replaceAll("_", " ")}
                    </span>
                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800">
                      <CheckCircle2 className="h-3 w-3" />
                      Artículos verificados contra normativa oficial
                      {typeof activeResult.articulos_verificados_count === "number" &&
                      activeResult.articulos_verificados_count > 0
                        ? ` (${activeResult.articulos_verificados_count})`
                        : ""}
                    </span>
                    {activeResult.modelo_usado && (
                      <span className="inline-flex items-center gap-1 rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 text-[10px] font-semibold text-indigo-800">
                        <Sparkles className="h-3 w-3 text-indigo-600" />
                        {activeResult.modelo_usado}
                        {activeResult.thinking_level_usado &&
                        activeResult.thinking_level_usado !== "none"
                          ? ` · ${activeResult.thinking_level_usado.toUpperCase()}`
                          : ""}
                      </span>
                    )}
                  </div>
                  <span className="inline-flex items-center gap-1 text-[11px] text-slate-500">
                    <Clock className="h-3 w-3" />
                    {(activeResult.latencia_ms / 1000).toFixed(2)}s
                  </span>
                </div>

                <p className="mt-2.5 text-xs font-medium text-slate-500">
                  Consulta: &ldquo;{activeResult.pregunta}&rdquo;
                </p>

                {/* Nota Fáctica Preliminar (si aplica) */}
                {activeResult.nota_factica_preliminar && (
                  <div className="mt-3 flex items-start gap-2.5 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-3 text-xs text-slate-700">
                    <Info className="mt-0.5 h-4 w-4 shrink-0 text-slate-500" />
                    <div>
                      <p className="text-[11px] font-bold uppercase tracking-wide text-slate-800">
                        Nota Fáctica Preliminar
                      </p>
                      <p className="mt-1 whitespace-pre-line leading-relaxed">
                        {activeResult.nota_factica_preliminar}
                      </p>
                    </div>
                  </div>
                )}

                <div className="mt-3 rounded-xl border border-blue-100 bg-blue-50/50 p-4">
                  <p className="text-[11px] font-bold uppercase tracking-wide text-blue-800">
                    Tesis Jurídica y Respuesta Directa
                  </p>
                  <p className="mt-1.5 whitespace-pre-line text-sm leading-relaxed text-slate-900">
                    {activeResult.respuesta_directa}
                  </p>
                </div>

                {/* Botones de acción rápida sobre la respuesta */}
                <div className="mt-4 flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={handleDownloadDocx}
                    disabled={downloadingDocx}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-60"
                  >
                    {downloadingDocx ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Download className="h-3.5 w-3.5" />
                    )}
                    {downloadingDocx ? "Generando Word..." : "Descargar Análisis (.docx)"}
                  </button>

                  <button
                    type="button"
                    onClick={handleCopyResponse}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    {copiedAnswer ? (
                      <>
                        <Check className="h-3.5 w-3.5 text-emerald-600" />
                        Respuesta copiada
                      </>
                    ) : (
                      <>
                        <Copy className="h-3.5 w-3.5" />
                        Copiar respuesta sustentada
                      </>
                    )}
                  </button>

                  <button
                    type="button"
                    onClick={handleEscalate}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
                  >
                    <ArrowRightCircle className="h-3.5 w-3.5 text-amber-400" />
                    Convertir en Caso Completo
                  </button>
                </div>
              </div>

              {/* 1B. Tabla del Mapa Normativo Exacto */}
              {activeResult.mapa_normativo_exacto &&
                activeResult.mapa_normativo_exacto.length > 0 && (
                  <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-4 py-3">
                      <h3 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-slate-900">
                        <Scale className="h-4 w-4 text-blue-600" />
                        Mapa Normativo Exacto Verificado
                      </h3>
                      <span className="text-[11px] font-medium text-slate-500">
                        Artículos con incisos y numerales contrastados
                      </span>
                    </div>
                    <div className="overflow-x-auto">
                      <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                        <thead className="bg-slate-900 text-white">
                          <tr>
                            <th className="px-3.5 py-2.5 font-semibold">Eje Normativo</th>
                            <th className="px-3.5 py-2.5 font-semibold">Artículos Exactos</th>
                            <th className="px-3.5 py-2.5 font-semibold">Aplicación Exacta al Caso</th>
                            <th className="px-3.5 py-2.5 text-right font-semibold">Biblioteca</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 bg-white">
                          {activeResult.mapa_normativo_exacto.map((item, idx) => {
                            const pdfHref = `/biblioteca?codigo=${encodeURIComponent(
                              item.slug_biblioteca || "cogep"
                            )}&buscar=${encodeURIComponent(item.articulos_exactos)}`;
                            return (
                              <tr key={idx} className="align-top hover:bg-slate-50/80">
                                <td className="px-3.5 py-3 font-semibold text-slate-900">
                                  {item.eje_normativo}
                                </td>
                                <td className="px-3.5 py-3">
                                  <p className="font-bold text-blue-900">{item.articulos_exactos}</p>
                                  <p className="mt-0.5 text-[11px] text-slate-600">
                                    {item.cuerpo_legal}
                                  </p>
                                  <div className="mt-1 flex flex-wrap gap-1">
                                    <span
                                      className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                                        item.estado_vigencia === "VIGENTE"
                                          ? "bg-emerald-100 text-emerald-800"
                                          : item.estado_vigencia === "MODULADO_CCE"
                                            ? "bg-blue-100 text-blue-800"
                                            : "bg-amber-100 text-amber-800"
                                      }`}
                                    >
                                      {item.estado_vigencia}
                                    </span>
                                    {item.verificacion_literal === "NO_VERIFICADO_EN_PDF" && (
                                      <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-900">
                                        Verificar en PDF
                                      </span>
                                    )}
                                  </div>
                                </td>
                                <td className="px-3.5 py-3 leading-relaxed text-slate-700">
                                  {item.aplicacion_exacta_al_caso}
                                </td>
                                <td className="px-3.5 py-3 text-right">
                                  <Link
                                    href={pdfHref}
                                    className="inline-flex items-center gap-1 whitespace-nowrap rounded-lg bg-blue-600 px-2.5 py-1.5 text-[11px] font-semibold text-white hover:bg-blue-700"
                                  >
                                    <BookOpen className="h-3 w-3" />
                                    Ver en PDF
                                  </Link>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

              {/* 1C. Diagnóstico Técnico-Procesal */}
              {activeResult.diagnostico_tecnico_procesal && (
                <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                  <h3 className="mb-2.5 flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-slate-900">
                    <FileText className="h-4 w-4 text-slate-700" />
                    Diagnóstico Técnico-Procesal
                  </h3>
                  <div className="whitespace-pre-line text-sm leading-relaxed text-slate-800">
                    {activeResult.diagnostico_tecnico_procesal}
                  </div>
                </div>
              )}

              {/* 1D. Tarjetas contrastadas: Qué SÍ produce vs. Qué NO produce / Riesgos */}
              {activeResult.alcance_y_limites_reales &&
                (activeResult.alcance_y_limites_reales.que_si_produce_o_gana.length > 0 ||
                  activeResult.alcance_y_limites_reales.que_no_produce_y_riesgos.length > 0) && (
                  <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                    <div className="rounded-2xl border border-emerald-200 bg-emerald-50/50 p-4 shadow-2xs">
                      <h3 className="mb-2.5 flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-emerald-900">
                        <ShieldCheck className="h-4 w-4 text-emerald-600" />
                        Qué SÍ produce / Ventajas Consolidadas
                      </h3>
                      <ul className="space-y-2 text-xs leading-relaxed text-emerald-950">
                        {activeResult.alcance_y_limites_reales.que_si_produce_o_gana.map(
                          (item, idx) => (
                            <li
                              key={idx}
                              className="flex items-start gap-2 rounded-lg border border-emerald-200/70 bg-white/80 p-2.5"
                            >
                              <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
                              <span>{item}</span>
                            </li>
                          )
                        )}
                      </ul>
                    </div>

                    <div className="rounded-2xl border border-rose-200 bg-rose-50/50 p-4 shadow-2xs">
                      <h3 className="mb-2.5 flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-rose-900">
                        <ShieldAlert className="h-4 w-4 text-rose-600" />
                        Qué NO produce / Riesgos a Evitar
                      </h3>
                      <ul className="space-y-2 text-xs leading-relaxed text-rose-950">
                        {activeResult.alcance_y_limites_reales.que_no_produce_y_riesgos.map(
                          (item, idx) => (
                            <li
                              key={idx}
                              className="flex items-start gap-2 rounded-lg border border-rose-200/70 bg-white/80 p-2.5"
                            >
                              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-600" />
                              <span>{item}</span>
                            </li>
                          )
                        )}
                      </ul>
                    </div>
                  </div>
                )}

              {/* 1E. Hoja de Ruta Estratégica (Escrito previo, Audiencia y Límites Recursivos) */}
              {activeResult.hoja_de_ruta_estrategica &&
                activeResult.hoja_de_ruta_estrategica.length > 0 && (
                  <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                    <h3 className="mb-3 flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-slate-900">
                      <Compass className="h-4 w-4 text-indigo-600" />
                      Hoja de Ruta Estratégica (Escrito Previo, Audiencia y Recursos)
                    </h3>
                    <div className="space-y-3">
                      {activeResult.hoja_de_ruta_estrategica.map((step, idx) => (
                        <div
                          key={idx}
                          className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs"
                        >
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="rounded-md bg-slate-900 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-white">
                              {step.fase}
                            </span>
                            <h4 className="font-bold text-slate-900">{step.titulo}</h4>
                          </div>
                          {step.actuaciones_concretas.length > 0 && (
                            <ul className="mt-2 list-disc space-y-1 pl-5 leading-relaxed text-slate-700">
                              {step.actuaciones_concretas.map((act, aIdx) => (
                                <li key={aIdx}>{act}</li>
                              ))}
                            </ul>
                          )}
                          <div className="mt-2.5 flex flex-wrap gap-3 border-t border-slate-200/70 pt-2 text-[11px]">
                            {step.fundamento_legal && (
                              <span className="font-medium text-blue-900">
                                <strong>Base legal:</strong> {step.fundamento_legal}
                              </span>
                            )}
                            {step.limites_recursivos && (
                              <span className="font-medium text-amber-900">
                                <strong>Límites recursivos:</strong> {step.limites_recursivos}
                              </span>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

              {/* 2. Bifurcación de Regímenes */}
              {activeResult.regimenes_o_supuestos.length > 0 && (
                <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                  <h3 className="mb-2.5 flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-slate-800">
                    <Split className="h-4 w-4 text-indigo-600" />
                    Escenarios y Regímenes Aplicables
                  </h3>
                  <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                    {activeResult.regimenes_o_supuestos.map((reg, idx) => (
                      <div
                        key={idx}
                        className="rounded-xl border border-indigo-100 bg-indigo-50/40 p-3 text-xs leading-relaxed text-slate-800"
                      >
                        <span className="mb-1 inline-block rounded bg-indigo-100 px-1.5 py-0.5 text-[10px] font-bold text-indigo-800">
                          Escenario {idx + 1}
                        </span>
                        <p>{reg}</p>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* 3. Tabla de Escalas / Comparativa */}
              {activeResult.tabla_escalas_o_comparativa &&
                activeResult.tabla_escalas_o_comparativa.filas.length > 0 && (
                  <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
                    <div className="border-b border-slate-200 bg-slate-50 px-4 py-2.5">
                      <h3 className="text-xs font-bold uppercase tracking-wide text-slate-800">
                        {activeResult.tabla_escalas_o_comparativa.titulo}
                      </h3>
                    </div>
                    <div className="overflow-x-auto">
                      <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                        <thead className="bg-slate-900 text-white">
                          <tr>
                            {activeResult.tabla_escalas_o_comparativa.columnas.map((col, i) => (
                              <th key={i} className="px-3.5 py-2.5 font-semibold">
                                {col}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 bg-white">
                          {activeResult.tabla_escalas_o_comparativa.filas.map((row, rIdx) => (
                            <tr key={rIdx} className="hover:bg-slate-50/80">
                              {row.map((cell, cIdx) => (
                                <td
                                  key={cIdx}
                                  className={`px-3.5 py-2.5 ${
                                    cIdx === 0 ? "font-semibold text-slate-900" : "text-slate-700"
                                  }`}
                                >
                                  {cell}
                                </td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

              {/* 4. Procedimiento Paso a Paso */}
              {activeResult.procedimiento_paso_a_paso.length > 0 && (
                <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                  <h3 className="mb-3 text-xs font-bold uppercase tracking-wide text-slate-800">
                    Procedimiento Paso a Paso
                  </h3>
                  <ol className="space-y-2.5">
                    {activeResult.procedimiento_paso_a_paso.map((step) => (
                      <li
                        key={step.paso}
                        className="flex items-start gap-3 rounded-xl border border-slate-100 bg-slate-50/70 p-3 text-xs"
                      >
                        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-blue-600 text-[11px] font-bold text-white">
                          {step.paso}
                        </span>
                        <div className="space-y-1">
                          <p className="font-medium text-slate-900">{step.accion}</p>
                          <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-600">
                            <span>
                              <strong>Ante quién:</strong> {step.ante_quien}
                            </span>
                            <span>
                              <strong>Plazo / Requisito:</strong> {step.plazo_o_requisito}
                            </span>
                          </div>
                        </div>
                      </li>
                    ))}
                  </ol>
                </div>
              )}

              {/* 5. Base Legal Exacta (con integración directa hacia /biblioteca?codigo=...&buscar=...) */}
              {activeResult.base_legal_exacta.length > 0 && (
                <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                  <h3 className="mb-3 flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-slate-800">
                    <Scale className="h-4 w-4 text-blue-600" />
                    Base Legal Exacta Vigente
                  </h3>
                  <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                    {activeResult.base_legal_exacta.map((b, idx) => {
                      const pdfHref = `/biblioteca?codigo=${encodeURIComponent(
                        b.slug_biblioteca
                      )}&buscar=${encodeURIComponent(b.numero_articulo)}`;

                      return (
                        <div
                          key={idx}
                          className="flex flex-col justify-between rounded-xl border border-slate-200 bg-slate-50/50 p-3 text-xs"
                        >
                          <div>
                            <div className="flex flex-wrap items-center justify-between gap-1.5">
                              <span className="font-bold text-slate-900">
                                {b.numero_articulo}
                              </span>
                              <span
                                className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                                  b.estado_vigencia === "VIGENTE"
                                    ? "bg-emerald-100 text-emerald-800"
                                    : b.estado_vigencia === "MODULADO_CCE"
                                      ? "bg-blue-100 text-blue-800"
                                      : "bg-amber-100 text-amber-800"
                                }`}
                              >
                                {b.estado_vigencia}
                              </span>
                            </div>
                            <p className="mt-0.5 text-[11px] font-semibold text-blue-800">
                              {b.cuerpo_legal}
                            </p>
                            <p className="mt-1.5 text-[11px] leading-relaxed text-slate-700">
                              {b.resumen_norma}
                            </p>
                          </div>

                          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/70 pt-2">
                            <Link
                              href={pdfHref}
                              className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-blue-700"
                            >
                              <BookOpen className="h-3 w-3" />
                              Ver en PDF
                            </Link>
                            {b.url_fuente && (
                              <a
                                href={b.url_fuente}
                                target="_blank"
                                rel="noreferrer"
                                className="inline-flex items-center gap-1 text-[11px] font-medium text-blue-700 hover:underline"
                              >
                                Fuente RO/Oficial <ExternalLink className="h-3 w-3" />
                              </a>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* 5B. Jurisprudencia Verificada (cuando aplica) */}
              {activeResult.jurisprudencia_citada &&
                activeResult.jurisprudencia_citada.length > 0 && (
                  <div className="space-y-2 rounded-2xl border border-indigo-200 bg-indigo-50/40 p-4">
                    <h4 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-indigo-950">
                      <Scale className="h-4 w-4 text-indigo-600" />
                      Jurisprudencia Verificada (CCE / CNJ)
                    </h4>
                    <div className="space-y-2.5">
                      {activeResult.jurisprudencia_citada.map((j, idx) => {
                        const courtFull =
                          j.organo === "CCE"
                            ? "Corte Constitucional del Ecuador"
                            : j.organo === "CNJ"
                              ? "Corte Nacional de Justicia del Ecuador"
                              : j.organo;
                        return (
                          <div
                            key={idx}
                            className="rounded-xl border border-indigo-200 bg-white p-3.5 text-xs shadow-2xs"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="rounded bg-indigo-950 px-2 py-0.5 text-[10px] font-bold text-white">
                                  {courtFull}
                                </span>
                                <span className="font-bold text-indigo-950">
                                  {j.numero_sentencia}
                                </span>
                                {j.fecha_sentencia && (
                                  <span className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                                    {j.fecha_sentencia}
                                  </span>
                                )}
                              </div>
                            </div>

                            {j.ubicacion_extracto && (
                              <div className="mt-2 inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-900">
                                <BookOpen className="h-3 w-3 shrink-0" />
                                <span>Ubicación exacta: {j.ubicacion_extracto}</span>
                              </div>
                            )}

                            <p className="mt-2 text-slate-800 leading-relaxed">{j.criterio_aplicable}</p>

                            {j.extracto_literal_verificado && (
                              <blockquote className="mt-2 rounded-lg border-l-4 border-indigo-500 bg-slate-50 px-3 py-2 text-[11px] italic text-slate-700 leading-relaxed">
                                &ldquo;{j.extracto_literal_verificado}&rdquo;
                              </blockquote>
                            )}

                            {j.url_fuente && (
                              <a
                                href={j.url_fuente}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="mt-2 inline-flex items-center gap-1 text-[11px] font-semibold text-indigo-700 hover:underline"
                              >
                                Ver documento oficial (.gob.ec)
                                <ExternalLink className="h-3 w-3" />
                              </a>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

              {/* 5C. Realismo Jurídico y Soluciones Alternativas Viables */}
              {activeResult.evaluacion_realismo_y_alternativas &&
                (activeResult.evaluacion_realismo_y_alternativas.diagnostico_realista ||
                  activeResult.evaluacion_realismo_y_alternativas.soluciones_alternativas.length > 0) && (
                  <div
                    className={`space-y-2.5 rounded-2xl border p-4 text-xs ${
                      activeResult.evaluacion_realismo_y_alternativas
                        .solucion_total_disponible_en_ley_o_jurisprudencia
                        ? "border-emerald-200 bg-emerald-50/50 text-emerald-950"
                        : "border-orange-300 bg-orange-50/70 text-orange-950"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="flex items-center gap-1.5 font-bold">
                        <Scale className="h-4 w-4 shrink-0" />
                        Alcance Real y Alternativas Viables
                      </span>
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                          activeResult.evaluacion_realismo_y_alternativas
                            .solucion_total_disponible_en_ley_o_jurisprudencia
                            ? "bg-emerald-700 text-white"
                            : "bg-orange-700 text-white"
                        }`}
                      >
                        {activeResult.evaluacion_realismo_y_alternativas.nivel_expectativa_real ===
                        "LIMITADO_O_INVIABLE_DIRECTO"
                          ? "Límite Directo — Ruta Alternativa"
                          : activeResult.evaluacion_realismo_y_alternativas
                              .nivel_expectativa_real === "PARCIAL"
                          ? "Resultado Parcial / Gradual"
                          : "Cobertura Legal Directa"}
                      </span>
                    </div>
                    {activeResult.evaluacion_realismo_y_alternativas.diagnostico_realista && (
                      <p className="leading-relaxed">
                        {activeResult.evaluacion_realismo_y_alternativas.diagnostico_realista}
                      </p>
                    )}
                    {activeResult.evaluacion_realismo_y_alternativas.soluciones_alternativas
                      .length > 0 && (
                      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                        {activeResult.evaluacion_realismo_y_alternativas.soluciones_alternativas.map(
                          (alt, i) => (
                            <div
                              key={i}
                              className="rounded-xl border border-orange-200 bg-white p-3 text-slate-800"
                            >
                              <p className="font-bold text-slate-900">{alt.titulo}</p>
                              <p className="mt-0.5 text-[11px] font-semibold text-blue-800">
                                Base: {alt.via_y_base_legal}
                              </p>
                              <p className="mt-1 text-slate-700">
                                <strong>Resultado esperado:</strong> {alt.resultado_esperado}
                              </p>
                              {alt.riesgos_o_condiciones && (
                                <p className="mt-1 text-[11px] text-amber-900">
                                  <strong>Condición / Riesgo:</strong> {alt.riesgos_o_condiciones}
                                </p>
                              )}
                            </div>
                          )
                        )}
                      </div>
                    )}
                  </div>
                )}

              {/* 6. Requisitos, Plazos y Alertas Prácticas */}
              {(activeResult.requisitos_y_plazos_clave.length > 0 ||
                activeResult.alertas_practicas.length > 0) && (
                <div className="rounded-2xl border border-amber-200 bg-amber-50/70 p-4 text-xs text-amber-950">
                  {activeResult.requisitos_y_plazos_clave.length > 0 && (
                    <div>
                      <p className="font-bold text-amber-900">Requisitos y Plazos Clave</p>
                      <ul className="mt-1 list-disc space-y-1 pl-4">
                        {activeResult.requisitos_y_plazos_clave.map((r, i) => (
                          <li key={i}>{r}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {activeResult.alertas_practicas.length > 0 && (
                    <div className={activeResult.requisitos_y_plazos_clave.length > 0 ? "mt-3" : ""}>
                      <p className="flex items-center gap-1 font-bold text-amber-900">
                        <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                        Alertas Prácticas y Excepciones
                      </p>
                      <ul className="mt-1 list-disc space-y-1 pl-4">
                        {activeResult.alertas_practicas.map((a, i) => (
                          <li key={i}>{a}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}

              {/* 7. Repregunta rápida encadenada (parent_id) */}
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  submitQuestion(followUpText, activeResult.id);
                }}
                className="flex flex-col gap-2 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:flex-row"
              >
                <div className="relative flex-1">
                  <MessageSquarePlus className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                  <input
                    type="text"
                    value={followUpText}
                    onChange={(e) => setFollowUpText(e.target.value)}
                    placeholder="Hacer una aclaración o repregunta sobre este tema (ej. ¿Y si hubo reincidencia?)..."
                    className="w-full rounded-xl border border-slate-300 bg-white py-2 pl-9 pr-3 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                  />
                </div>
                <button
                  type="submit"
                  disabled={loadingFollowUp || followUpText.trim().length < 4}
                  className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
                >
                  {loadingFollowUp ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Send className="h-3.5 w-3.5" />
                  )}
                  Repreguntar
                </button>
              </form>
            </div>
          )}
        </div>

        {/* Panel lateral colapsable: Historial de Consultas Rápidas */}
        {showHistory && (
          <aside className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm lg:col-span-4 lg:self-start">
            <div className="flex items-center justify-between gap-2">
              <h3 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-slate-800">
                <History className="h-4 w-4 text-slate-600" />
                Historial Reciente
              </h3>
              {loadingHistory && <Loader2 className="h-3.5 w-3.5 animate-spin text-slate-400" />}
            </div>

            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
              <input
                type="text"
                value={historyFilter}
                onChange={(e) => setHistoryFilter(e.target.value)}
                placeholder="Filtrar historial..."
                className="w-full rounded-lg border border-slate-200 bg-slate-50 py-1.5 pl-8 pr-2.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:bg-white focus:outline-none"
              />
            </div>

            {historyItems.length === 0 ? (
              <p className="rounded-lg border border-dashed border-slate-200 bg-slate-50 p-3 text-center text-[11px] text-slate-500">
                Aún no hay consultas rápidas guardadas.
              </p>
            ) : (
              <div className="max-h-[600px] space-y-2 overflow-y-auto pr-1">
                {historyItems.map((item) => {
                  const isActive = activeResult?.id === item.id;
                  return (
                    <div
                      key={item.id}
                      role="button"
                      tabIndex={0}
                      onClick={() => handleSelectHistory(item.id)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") handleSelectHistory(item.id);
                      }}
                      className={`group cursor-pointer rounded-xl border p-2.5 text-xs transition ${
                        isActive
                          ? "border-blue-500 bg-blue-50/70"
                          : "border-slate-200 bg-slate-50/40 hover:border-blue-300 hover:bg-white"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <p className="line-clamp-2 font-semibold text-slate-900">
                          {item.pregunta}
                        </p>
                        <button
                          type="button"
                          title="Eliminar consulta"
                          onClick={(e) => handleDeleteHistory(item.id, e)}
                          className="shrink-0 rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-1 text-[10px] text-slate-500">
                        <span className="rounded bg-slate-200/70 px-1.5 py-0.5 font-medium text-slate-700">
                          {item.materia_detectada}
                        </span>
                        {item.parent_id && (
                          <span className="text-blue-600 font-medium">Repregunta</span>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </aside>
        )}
      </div>
    </div>
  );
}
