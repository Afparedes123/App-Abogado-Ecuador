"use client";

import { useState } from "react";
import {
  AlertCircle,
  ArrowRightCircle,
  BookOpen,
  Check,
  CheckCircle2,
  ClipboardList,
  Copy,
  ExternalLink,
  FileText,
  Loader2,
  MessageSquarePlus,
  Scale,
  Send,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import {
  preguntarYRefinarCaso,
  type RefinementItem,
  type StrategyResponse,
  type TipoConsultaRefinamiento,
} from "@/lib/api";

interface CaseRefinementChatProps {
  caseId: string;
  materiaId: string;
  canton: string;
  refinamientos: RefinementItem[];
  onRefinementAdded: (data: {
    estrategia_actualizada: StrategyResponse["estrategia"];
    compliance_report: StrategyResponse["compliance_report"];
    refinamientos: RefinementItem[];
  }) => void;
  onRedirectMatter?: (matterId: string, contextText: string, canton: string) => void;
}

const QUICK_PROMPTS_BY_MATTER: Record<string, string[]> = {
  transito: [
    "¿Qué peso probatorio tiene el testimonio del pasajero en audiencia?",
    "¿Cómo puedo solicitar dentro o fuera de este proceso una sanción al agente por procedimiento erróneo y provocar gasto económico y de tiempo?",
    "¿Cómo solicitar la liberación del vehículo retenido paso a paso y qué documentos debo presentar?",
  ],
  default: [
    "¿Qué peso probatorio tienen mis pruebas y testimonios clave en audiencia?",
    "¿Qué paso procedimental y documentos necesito presentar a continuación?",
    "¿Existe alguna pretensión conexa o sanción que deba ventilarse en otra materia o proceso?",
  ],
};

const REF_TIPO_LABELS: Record<string, string> = {
  ESTRATEGICA: "Estratégica",
  PROBATORIA: "Probatoria",
  PROCEDIMENTAL: "Procedimental",
  SANCION_O_RESPONSABILIDAD: "Sanción / Responsabilidad",
  DERIVACION_MATERIA: "Derivación de materia",
};

const SECCION_DESTINO_LABELS: Record<string, string> = {
  pretension_tecnica: "Pretensión técnica",
  excepciones_previas: "Excepciones previas",
  nulidades_procesales: "Nulidades procesales",
  defensa_de_fondo: "Defensa de fondo",
  ataque_prueba_motivacion: "Ataque probatorio",
  neutralizacion_precedentes_adversos: "Neutralización de precedentes",
  reconvencion_o_salidas_alternativas: "Salidas alternativas / reconvención",
  medidas_cautelares_o_preventivas: "Medidas cautelares",
  mapa_riesgos_excepciones: "Mapa de riesgos",
};

export function CaseRefinementChat({
  caseId,
  materiaId,
  canton,
  refinamientos,
  onRefinementAdded,
  onRedirectMatter,
}: CaseRefinementChatProps) {
  const [pregunta, setPregunta] = useState("");
  const [tipoConsulta, setTipoConsulta] = useState<TipoConsultaRefinamiento>("AUTO");
  const [incorporar, setIncorporar] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copiedCitKey, setCopiedCitKey] = useState<string | null>(null);

  const handleCopyCitation = (key: string, text: string) => {
    if (typeof navigator !== "undefined" && navigator.clipboard) {
      navigator.clipboard.writeText(text).then(() => {
        setCopiedCitKey(key);
        setTimeout(() => setCopiedCitKey((prev) => (prev === key ? null : prev)), 2000);
      });
    }
  };

  const quickPrompts =
    QUICK_PROMPTS_BY_MATTER[materiaId] || QUICK_PROMPTS_BY_MATTER.default;

  const tipos: Array<{ value: TipoConsultaRefinamiento; label: string }> = [
    { value: "AUTO", label: "Automático" },
    { value: "PROBATORIA", label: "Peso Probatorio" },
    { value: "PROCEDIMENTAL", label: "Paso a Paso y Documentos" },
    { value: "SANCION_O_RESPONSABILIDAD", label: "Sanción / Daños" },
    { value: "DERIVACION_MATERIA", label: "¿Otra Materia?" },
  ];

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (pregunta.trim().length < 5 || loading) return;
    setError(null);
    setLoading(true);
    try {
      const res = await preguntarYRefinarCaso(caseId, {
        pregunta: pregunta.trim(),
        tipo_consulta: tipoConsulta,
        incorporar_a_estrategia: incorporar,
      });
      onRefinementAdded({
        estrategia_actualizada: res.estrategia_actualizada,
        compliance_report: res.compliance_report,
        refinamientos: res.refinamientos,
      });
      setPregunta("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error al consultar el caso.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="flex items-center gap-2 text-base font-semibold text-slate-900">
              <MessageSquarePlus className="h-5 w-5 text-blue-600" />
              Consultas y Afinamiento Iterativo de la Defensa / Estrategia
            </h3>
            <p className="text-xs text-slate-600">
              Pregunte sobre peso probatorio en audiencia, guías procedimentales paso a paso, documentos, sanciones o si corresponde derivar a otra materia. Cada respuesta se incorpora al dictamen y al Word (.docx).
            </p>
          </div>
        </div>

        {/* Sugerencias rápidas */}
        <div className="mb-3 flex flex-wrap gap-2">
          {quickPrompts.map((qp, idx) => (
            <button
              key={idx}
              type="button"
              onClick={() => setPregunta(qp)}
              className="rounded-full border border-blue-200 bg-white px-3 py-1 text-left text-xs font-medium text-blue-700 transition hover:bg-blue-50"
            >
              + {qp}
            </button>
          ))}
        </div>

        <form onSubmit={handleSubmit} className="space-y-3">
          {/* Tipo de consulta */}
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-xs font-medium text-slate-600">Enfoque:</span>
            {tipos.map((t) => (
              <button
                key={t.value}
                type="button"
                onClick={() => setTipoConsulta(t.value)}
                className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                  tipoConsulta === t.value
                    ? "bg-slate-900 text-white"
                    : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-100"
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>

          <textarea
            rows={3}
            value={pregunta}
            onChange={(e) => setPregunta(e.target.value)}
            placeholder="Escriba su pregunta probatoria, procedimental (ej. paso a paso y documentos) o sobre acciones conexas contra funcionarios..."
            className="w-full rounded-lg border border-slate-300 bg-white p-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/20"
          />

          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
              <input
                type="checkbox"
                checked={incorporar}
                onChange={(e) => setIncorporar(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-blue-600"
              />
              Incorporar argumento automáticamente en la estrategia y en el Word (.docx)
            </label>

            <button
              type="submit"
              disabled={loading || pregunta.trim().length < 5}
              className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {loading ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Analizando y afinando defensa...
                </>
              ) : (
                <>
                  <Send className="h-4 w-4" />
                  Preguntar y Afinar
                </>
              )}
            </button>
          </div>
        </form>

        {error && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
            <AlertCircle className="h-4 w-4 shrink-0 text-rose-600" />
            <span>{error}</span>
          </div>
        )}
      </div>

      {/* Historial de consultas y respuestas */}
      {refinamientos.length > 0 && (
        <div className="space-y-4">
          {refinamientos
            .slice()
            .reverse()
            .map((ref) => (
              <div
                key={ref.id}
                className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4"
              >
                <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-100 pb-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded bg-blue-100 px-2 py-0.5 text-[11px] font-semibold text-blue-800">
                        {REF_TIPO_LABELS[ref.tipo_detectado] || ref.tipo_detectado}
                      </span>
                      {ref.incorporado_en_estrategia && (
                        <span className="inline-flex items-center gap-1 rounded bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-800">
                          <CheckCircle2 className="h-3 w-3" />
                          Incorporado en {SECCION_DESTINO_LABELS[ref.seccion_destino] || ref.seccion_destino}
                        </span>
                      )}
                    </div>
                    <h4 className="mt-1.5 text-sm font-semibold text-slate-900">
                      {ref.pregunta}
                    </h4>
                  </div>
                </div>

                <p className="whitespace-pre-line text-sm leading-relaxed text-slate-800">
                  {ref.respuesta_juridica}
                </p>

                {ref.peso_probatorio_o_alcance && (
                  <div className="rounded-lg border border-indigo-200 bg-indigo-50/50 p-3 text-xs text-indigo-950">
                    <strong>Peso Probatorio / Alcance Procesal:</strong>{" "}
                    {ref.peso_probatorio_o_alcance}
                  </div>
                )}

                {ref.jurisprudencia_verificada_citada &&
                  ref.jurisprudencia_verificada_citada.length > 0 && (
                    <div className="space-y-2 rounded-lg border border-indigo-200 bg-indigo-50/40 p-3">
                      <h5 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-indigo-950">
                        <Scale className="h-4 w-4 text-indigo-600" />
                        Jurisprudencia Verificada (CCE / CNJ)
                      </h5>
                      <div className="space-y-2.5">
                        {ref.jurisprudencia_verificada_citada.map((jur, idx) => {
                          const courtFull =
                            jur.organo === "CCE"
                              ? "Corte Constitucional del Ecuador"
                              : jur.organo === "CNJ"
                                ? "Corte Nacional de Justicia del Ecuador"
                                : jur.organo;
                          const copyKey = `${ref.id}-jur-${idx}`;
                          const copyPayload =
                            jur.como_citar_en_escrito ||
                            `Conforme a ${courtFull}, ${jur.numero_sentencia}${jur.ubicacion_extracto ? ` (${jur.ubicacion_extracto})` : ""}: "${jur.extracto_literal_verificado || jur.criterio_aplicable}"`;
                          return (
                            <div
                              key={idx}
                              className="rounded-lg border border-indigo-200 bg-white p-3 text-xs shadow-2xs"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <span className="rounded bg-indigo-950 px-2 py-0.5 text-[10px] font-bold text-white">
                                    {courtFull}
                                  </span>
                                  <span className="font-bold text-indigo-950">
                                    {jur.numero_sentencia}
                                  </span>
                                  {jur.fecha_sentencia && (
                                    <span className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                                      {jur.fecha_sentencia}
                                    </span>
                                  )}
                                </div>
                                <button
                                  type="button"
                                  onClick={() => handleCopyCitation(copyKey, copyPayload)}
                                  className="inline-flex items-center gap-1 rounded border border-indigo-200 bg-indigo-50/60 px-2 py-0.5 text-[11px] font-semibold text-indigo-800 hover:bg-indigo-100"
                                >
                                  {copiedCitKey === copyKey ? (
                                    <>
                                      <Check className="h-3 w-3 text-emerald-600" />
                                      Cita copiada
                                    </>
                                  ) : (
                                    <>
                                      <Copy className="h-3 w-3" />
                                      Copiar cita para escrito
                                    </>
                                  )}
                                </button>
                              </div>

                              {jur.ubicacion_extracto && (
                                <div className="mt-2 inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-900">
                                  <BookOpen className="h-3 w-3 shrink-0" />
                                  <span>Ubicación exacta: {jur.ubicacion_extracto}</span>
                                </div>
                              )}

                              <p className="mt-2 text-slate-800 leading-relaxed">{jur.criterio_aplicable}</p>

                              {jur.extracto_literal_verificado && (
                                <blockquote className="mt-2 rounded-lg border-l-4 border-indigo-500 bg-slate-50 px-3 py-2 text-[11px] italic text-slate-700 leading-relaxed">
                                  &ldquo;{jur.extracto_literal_verificado}&rdquo;
                                </blockquote>
                              )}

                              {jur.url_fuente && (
                                <a
                                  href={jur.url_fuente}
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

                {ref.alcance_y_realismo &&
                  (ref.alcance_y_realismo.diagnostico_realista ||
                    ref.alcance_y_realismo.soluciones_alternativas.length > 0) && (
                    <div
                      className={`space-y-2.5 rounded-lg border p-3.5 text-xs ${
                        ref.alcance_y_realismo.solucion_total_disponible_en_ley_o_jurisprudencia
                          ? "border-emerald-200 bg-emerald-50/50 text-emerald-950"
                          : "border-orange-300 bg-orange-50/75 text-orange-950"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="flex items-center gap-1.5 font-bold">
                          <Scale className="h-4 w-4 shrink-0" />
                          Realismo Procesal y Soluciones Alternativas Viables
                        </span>
                        <span
                          className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                            ref.alcance_y_realismo.solucion_total_disponible_en_ley_o_jurisprudencia
                              ? "bg-emerald-700 text-white"
                              : "bg-orange-700 text-white"
                          }`}
                        >
                          {ref.alcance_y_realismo.nivel_expectativa_real ===
                          "LIMITADO_O_INVIABLE_DIRECTO"
                            ? "Límite Directo — Ruta Alternativa"
                            : ref.alcance_y_realismo.nivel_expectativa_real === "PARCIAL"
                            ? "Resultado Parcial / Gradual"
                            : "Cobertura Legal Directa"}
                        </span>
                      </div>
                      {ref.alcance_y_realismo.diagnostico_realista && (
                        <p className="leading-relaxed">
                          {ref.alcance_y_realismo.diagnostico_realista}
                        </p>
                      )}
                      {ref.alcance_y_realismo.soluciones_alternativas.length > 0 && (
                        <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                          {ref.alcance_y_realismo.soluciones_alternativas.map((alt, idx) => (
                            <div
                              key={idx}
                              className="rounded-lg border border-orange-200 bg-white p-2.5 text-slate-800"
                            >
                              <p className="font-bold text-slate-900">{alt.titulo}</p>
                              <p className="mt-0.5 text-[11px] font-semibold text-blue-800">
                                Vía y base legal: {alt.via_y_base_legal}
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
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                {ref.alertas_exactitud_normativa &&
                  ref.alertas_exactitud_normativa.length > 0 && (
                    <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950">
                      <div className="flex items-center gap-1.5 font-semibold">
                        <ShieldCheck className="h-4 w-4 text-amber-700" />
                        Control de Exactitud Normativa Aplicado
                      </div>
                      <ul className="mt-1 list-disc space-y-0.5 pl-4">
                        {ref.alertas_exactitud_normativa.map((alerta, idx) => (
                          <li key={idx}>{alerta}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                {ref.pasos_procedimentales.length > 0 && (
                  <div className="space-y-2">
                    <h5 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-700">
                      <ClipboardList className="h-4 w-4 text-blue-600" />
                      Guía Procedimental Paso a Paso
                    </h5>
                    <div className="space-y-2">
                      {ref.pasos_procedimentales.map((p) => (
                        <div
                          key={p.paso}
                          className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs"
                        >
                          <div className="font-semibold text-slate-900">
                            Paso {p.paso}: {p.autoridad_o_ventanilla}
                          </div>
                          <p className="mt-1 text-slate-700">{p.accion}</p>
                          {p.documentos_requeridos.length > 0 && (
                            <p className="mt-1 text-slate-600">
                              <strong>Documentos:</strong> {p.documentos_requeridos.join(" · ")}
                            </p>
                          )}
                          {p.fundamento_legal && (
                            <p className="mt-0.5 text-[11px] font-medium text-blue-700">
                              Base legal: {p.fundamento_legal}
                            </p>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {ref.documentos_a_presentar.length > 0 && (
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <h5 className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-slate-800">
                      <FileText className="h-4 w-4 text-slate-600" />
                      Documentos que debes presentar
                    </h5>
                    <ul className="list-disc space-y-0.5 pl-4 text-xs text-slate-700">
                      {ref.documentos_a_presentar.map((d, i) => (
                        <li key={i}>{d}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {ref.derivacion_materia.requiere_otra_materia && (
                  <div className="rounded-lg border border-amber-300 bg-amber-50 p-4">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="space-y-1">
                        <h5 className="text-sm font-semibold text-amber-950">
                          Derivación a Otra Materia:{" "}
                          {ref.derivacion_materia.materia_destino_nombre ||
                            ref.derivacion_materia.materia_destino_id}
                        </h5>
                        <p className="text-xs text-amber-900">
                          {ref.derivacion_materia.motivo}
                        </p>
                        {ref.derivacion_materia.via_y_proceso_sugerido && (
                          <p className="text-xs font-medium text-amber-950">
                            Vía recomendada: {ref.derivacion_materia.via_y_proceso_sugerido}
                          </p>
                        )}
                      </div>
                      {onRedirectMatter && ref.derivacion_materia.materia_destino_id && (
                        <button
                          type="button"
                          onClick={() =>
                            onRedirectMatter(
                              ref.derivacion_materia.materia_destino_id!,
                              `Caso derivado desde consulta previa: ${ref.pregunta}. Motivo: ${ref.derivacion_materia.motivo}. Vía sugerida: ${ref.derivacion_materia.via_y_proceso_sugerido}`,
                              canton
                            )
                          }
                          className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-2 text-xs font-semibold text-white transition hover:bg-amber-700"
                        >
                          <ArrowRightCircle className="h-4 w-4" />
                          Abrir caso en {ref.derivacion_materia.materia_destino_nombre || "esta materia"}
                        </button>
                      )}
                    </div>
                  </div>
                )}

                {ref.elemento_defensa_incorporado && (
                  <div className="rounded-lg border border-emerald-200 bg-emerald-50/60 p-3 text-xs text-emerald-950">
                    <div className="mb-1 flex items-center gap-1 font-semibold">
                      <Sparkles className="h-3.5 w-3.5 text-emerald-600" />
                      Argumento incorporado al dictamen ({ref.seccion_destino}):
                    </div>
                    <p>{ref.elemento_defensa_incorporado}</p>
                  </div>
                )}
              </div>
            ))}
        </div>
      )}
    </div>
  );
}
