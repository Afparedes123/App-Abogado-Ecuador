"use client";

import { useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  Check,
  Copy,
  Download,
  ExternalLink,
  FileCheck2,
  Gavel,
  GitBranch,
  Loader2,
  Mic,
  Scale,
  ShieldAlert,
  ShieldCheck,
  Swords,
} from "lucide-react";
import { exportarDocx, type RefinementItem, type StrategyResponse } from "@/lib/api";
import { CaseRefinementChat } from "@/components/CaseRefinementChat";
import { CaseDocumentsVault } from "@/components/CaseDocumentsVault";
import { CasePleadingsGenerator } from "@/components/CasePleadingsGenerator";

interface StrategyViewerProps {
  result: StrategyResponse;
  onRefinementApplied: (data: {
    estrategia_actualizada: StrategyResponse["estrategia"];
    compliance_report: StrategyResponse["compliance_report"];
    refinamientos: RefinementItem[];
  }) => void;
  onRedirectMatter?: (matterId: string, contextText: string, canton: string) => void;
}

type TabKey =
  | "resumen"
  | "normativa"
  | "jurisprudencia"
  | "estrategia"
  | "boveda"
  | "consultas"
  | "escritos"
  | "auditoria";

export function StrategyViewer({
  result,
  onRefinementApplied,
  onRedirectMatter,
}: StrategyViewerProps) {
  const [activeTab, setActiveTab] = useState<TabKey>("resumen");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);

  const copyText = async (key: string, text: string) => {
    await navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 1800);
  };

  const handleExport = async () => {
    setExporting(true);
    setExportError(null);
    try {
      await exportarDocx(result.case_id);
    } catch (err) {
      setExportError(err instanceof Error ? err.message : "No se pudo descargar el documento Word.");
    } finally {
      setExporting(false);
    }
  };

  const resolucionAntinomias =
    result.resolucion_antinomias || result.estrategia.resolucion_antinomias || null;
  const estrategiaDual =
    result.estrategia_dual_planes || result.estrategia.estrategia_dual_planes || null;
  const guionAudiencia =
    result.estrategia_audiencia || result.estrategia.estrategia_audiencia || null;
  const vulnerabilidades =
    (result.vulnerabilidades_y_blindaje && result.vulnerabilidades_y_blindaje.length > 0
      ? result.vulnerabilidades_y_blindaje
      : result.estrategia.vulnerabilidades_y_blindaje) || [];
  const evaluacionRealismo =
    result.evaluacion_realismo_y_alternativas ||
    result.estrategia.evaluacion_realismo_y_alternativas ||
    null;

  const hasDualPlans = Boolean(
    estrategiaDual &&
      (estrategiaDual.plan_a_estrategia_principal ||
        estrategiaDual.plan_b_estrategia_subsidiaria)
  );
  const hasAntinomias = Boolean(
    resolucionAntinomias &&
      (resolucionAntinomias.aplica_resolucion_antinomias ||
        resolucionAntinomias.normas_o_derechos_en_colision)
  );
  const hasGuionAudiencia = Boolean(
    guionAudiencia &&
      (guionAudiencia.puntos_alegato_apertura.length > 0 ||
        guionAudiencia.preguntas_clave_contrainterrogatorio.length > 0 ||
        guionAudiencia.puntos_alegato_cierre.length > 0)
  );

  const renderFase2TacticalBlocks = () => (
    <div className="space-y-5">
      {/* Plan A vs Plan B */}
      {hasDualPlans && estrategiaDual && (
        <div className="space-y-3 rounded-xl border border-indigo-200 bg-indigo-50/40 p-4">
          <h3 className="flex items-center gap-2 text-sm font-bold text-indigo-950">
            <GitBranch className="h-4 w-4 text-indigo-600" />
            Arquitectura Estratégica Dual: Plan A vs. Plan B
          </h3>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <div className="rounded-lg border border-blue-200 bg-white p-3.5">
              <span className="inline-block rounded bg-blue-600 px-2 py-0.5 text-[10px] font-bold uppercase text-white">
                Plan A — Estrategia Principal
              </span>
              <p className="mt-2 text-xs leading-relaxed text-slate-800">
                {estrategiaDual.plan_a_estrategia_principal}
              </p>
            </div>
            <div className="rounded-lg border border-indigo-200 bg-white p-3.5">
              <span className="inline-block rounded bg-indigo-600 px-2 py-0.5 text-[10px] font-bold uppercase text-white">
                Plan B — Estrategia Subsidiaria / Contingencia
              </span>
              <p className="mt-2 text-xs leading-relaxed text-slate-800">
                {estrategiaDual.plan_b_estrategia_subsidiaria}
              </p>
            </div>
          </div>
          {estrategiaDual.supuesto_de_activacion_plan_b && (
            <div className="rounded-lg border border-amber-200 bg-amber-50/90 px-3 py-2 text-xs text-amber-950">
              <strong>Supuesto de activación del Plan B:</strong>{" "}
              {estrategiaDual.supuesto_de_activacion_plan_b}
            </div>
          )}
        </div>
      )}

      {/* Resolución de Antinomias (Art. 425 CRE) */}
      {hasAntinomias && resolucionAntinomias && (
        <div className="space-y-2.5 rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs">
          <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
            <Scale className="h-4 w-4 text-blue-600" />
            Resolución de Antinomias y Jerarquía Normativa (Art. 425 CRE)
          </h3>
          {resolucionAntinomias.normas_o_derechos_en_colision && (
            <p className="text-slate-800">
              <strong>Normas o derechos en colisión:</strong>{" "}
              {resolucionAntinomias.normas_o_derechos_en_colision}
            </p>
          )}
          <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
            {resolucionAntinomias.criterio_art_425_cre && (
              <div className="rounded-lg border border-slate-200 bg-white p-3">
                <p className="font-semibold text-slate-900">Criterio Jerárquico / Especialidad</p>
                <p className="mt-1 text-slate-700">{resolucionAntinomias.criterio_art_425_cre}</p>
              </div>
            )}
            {resolucionAntinomias.principio_interpretativo_aplicable && (
              <div className="rounded-lg border border-slate-200 bg-white p-3">
                <p className="font-semibold text-slate-900">Principio Interpretativo Aplicable</p>
                <p className="mt-1 text-slate-700">
                  {resolucionAntinomias.principio_interpretativo_aplicable}
                </p>
              </div>
            )}
          </div>
          {resolucionAntinomias.conclusion_aplicativa && (
            <p className="rounded-lg border border-blue-200 bg-blue-50/70 px-3 py-2 text-blue-950">
              <strong>Conclusión aplicativa:</strong> {resolucionAntinomias.conclusion_aplicativa}
            </p>
          )}
        </div>
      )}

      {/* Contra-Auditoría (Abogado del Diablo) */}
      {vulnerabilidades.length > 0 && (
        <div className="space-y-3 rounded-xl border border-rose-200 bg-rose-50/40 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="flex items-center gap-2 text-sm font-bold text-rose-950">
              <Swords className="h-4 w-4 text-rose-600" />
              Contra-Auditoría (Abogado del Diablo)
            </h3>
            <span className="rounded-full bg-rose-100 px-2.5 py-0.5 text-[11px] font-bold text-rose-800">
              {vulnerabilidades.length} punto(s) de ataque y blindaje
            </span>
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {vulnerabilidades.map((v, idx) => {
              const isAlta = v.gravedad === "ALTA";
              return (
                <div
                  key={idx}
                  className={`space-y-2 rounded-lg border bg-white p-3.5 text-xs ${
                    isAlta ? "border-rose-300" : "border-amber-300"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-slate-900">
                      Flanco #{idx + 1}
                    </span>
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                        isAlta
                          ? "bg-rose-600 text-white"
                          : "bg-amber-400 text-slate-950"
                      }`}
                    >
                      Gravedad {v.gravedad}
                    </span>
                  </div>
                  <p className="text-slate-800">
                    <strong className="text-rose-900">Ataque probable:</strong>{" "}
                    {v.ataque_probable_contraparte_o_juez}
                  </p>
                  <div className="rounded-md border border-emerald-200 bg-emerald-50/70 p-2.5 text-emerald-950">
                    <strong>Cómo blindarse desde ahora:</strong>{" "}
                    {v.como_blindarse_desde_ahora}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Realismo Jurídico y Rutas Alternativas Viables */}
      {evaluacionRealismo &&
        (evaluacionRealismo.diagnostico_realista ||
          evaluacionRealismo.soluciones_alternativas.length > 0) && (
          <div
            className={`space-y-3 rounded-xl border p-4 text-xs ${
              evaluacionRealismo.solucion_total_disponible_en_ley_o_jurisprudencia
                ? "border-emerald-200 bg-emerald-50/50 text-emerald-950"
                : "border-orange-300 bg-orange-50/70 text-orange-950"
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="flex items-center gap-2 text-sm font-bold">
                <Scale className="h-4 w-4 shrink-0" />
                Realismo Procesal y Alternativas Viables
              </h3>
              <span
                className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                  evaluacionRealismo.solucion_total_disponible_en_ley_o_jurisprudencia
                    ? "bg-emerald-700 text-white"
                    : "bg-orange-700 text-white"
                }`}
              >
                {evaluacionRealismo.nivel_expectativa_real === "LIMITADO_O_INVIABLE_DIRECTO"
                  ? "Límite Legal — Vía Alternativa"
                  : evaluacionRealismo.nivel_expectativa_real === "PARCIAL"
                  ? "Resultado Parcial / Gradual"
                  : "Cobertura Legal Directa"}
              </span>
            </div>
            {evaluacionRealismo.diagnostico_realista && (
              <p className="leading-relaxed">{evaluacionRealismo.diagnostico_realista}</p>
            )}
            {evaluacionRealismo.soluciones_alternativas.length > 0 && (
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                {evaluacionRealismo.soluciones_alternativas.map((alt, i) => (
                  <div
                    key={i}
                    className="rounded-lg border border-orange-200 bg-white p-3 text-slate-800"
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

      {/* Guion Táctico para Audiencia */}
      {hasGuionAudiencia && guionAudiencia && (
        <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/80 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <Mic className="h-4 w-4 text-blue-600" />
              Guion Táctico para Audiencia
            </h3>
            {guionAudiencia.tipo_audiencia && (
              <span className="rounded-full bg-slate-900 px-2.5 py-0.5 text-[11px] font-semibold text-amber-300">
                {guionAudiencia.tipo_audiencia}
              </span>
            )}
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            <div className="rounded-lg border border-slate-200 bg-white p-3.5 text-xs">
              <h4 className="mb-1.5 font-bold text-blue-900">Alegato de Apertura</h4>
              <ul className="list-disc space-y-1 pl-4 text-slate-700">
                {guionAudiencia.puntos_alegato_apertura.map((pt, i) => (
                  <li key={i}>{pt}</li>
                ))}
              </ul>
            </div>
            <div className="rounded-lg border border-slate-200 bg-white p-3.5 text-xs">
              <h4 className="mb-1.5 font-bold text-rose-900">
                Preguntas Clave de Contrainterrogatorio
              </h4>
              <ol className="list-decimal space-y-1 pl-4 text-slate-700">
                {guionAudiencia.preguntas_clave_contrainterrogatorio.map((q, i) => (
                  <li key={i}>{q}</li>
                ))}
              </ol>
            </div>
            <div className="rounded-lg border border-slate-200 bg-white p-3.5 text-xs">
              <h4 className="mb-1.5 font-bold text-emerald-900">Alegato de Cierre</h4>
              <ul className="list-disc space-y-1 pl-4 text-slate-700">
                {guionAudiencia.puntos_alegato_cierre.map((pt, i) => (
                  <li key={i}>{pt}</li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      )}
    </div>
  );

  const refCount = result.refinamientos?.length ?? 0;

  const tabs: Array<{ key: TabKey; label: string }> = [
    { key: "resumen", label: "Resumen y Teoría del Caso" },
    { key: "normativa", label: `Normativa (${result.estrategia.normativa_citable.length})` },
    {
      key: "jurisprudencia",
      label: `Jurisprudencia CCE/CNJ (${result.estrategia.jurisprudencia_citable.length})`,
    },
    { key: "estrategia", label: `Estrategia ${result.postura}` },
    { key: "boveda", label: "Bóveda Documental (Capa 8)" },
    { key: "consultas", label: `Preguntas y Afinamiento (${refCount})` },
    { key: "escritos", label: "Generar Escrito Judicial / Fiscal" },
    { key: "auditoria", label: "Auditoría y Telemetría" },
  ];

  return (
    <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 bg-slate-900 p-6 text-white rounded-t-xl">
        <div>
          <div className="flex items-center gap-2 text-xs font-medium text-amber-300">
            <ShieldCheck className="h-4 w-4" />
            <span>DICTAMEN ESTRATÉGICO VERIFICADO — {result.materia_nombre.toUpperCase()}</span>
          </div>
          <h2 className="mt-1 text-xl font-bold">
            Postura: {result.postura} · Cantón {result.canton}
          </h2>
          <p className="mt-1 text-xs text-slate-300">{result.problema_juridico}</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setActiveTab("consultas")}
            className="inline-flex items-center gap-2 rounded-lg border border-blue-400/50 bg-blue-600/20 px-4 py-2.5 text-sm font-semibold text-blue-100 transition hover:bg-blue-600/40"
          >
            Preguntar y Afinar Defensa
          </button>
          <button
            type="button"
            onClick={handleExport}
            disabled={exporting}
            className="inline-flex items-center gap-2 rounded-lg bg-amber-400 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-amber-300 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {exporting ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Download className="h-4 w-4" />
            )}
            {exporting ? "Generando Word..." : "Exportar Word (.docx)"}
          </button>
        </div>
      </div>

      {exportError && (
        <div className="mx-6 mt-4 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
          <AlertCircle className="h-4 w-4 shrink-0 text-rose-600" />
          <span>{exportError}</span>
        </div>
      )}

      {/* Tabs */}
      <div className="flex flex-wrap gap-1 border-b border-slate-200 bg-slate-50 px-4 pt-3">
        {tabs.map((t) => (
          <button
            key={t.key}
            type="button"
            onClick={() => setActiveTab(t.key)}
            className={`rounded-t-lg px-4 py-2.5 text-sm font-medium transition ${
              activeTab === t.key
                ? "border border-b-white border-slate-200 bg-white text-blue-700"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* Tab Content */}
      <div className="p-6">
        {activeTab === "resumen" && (
          <div className="space-y-6">
            <div>
              <h3 className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-500">
                Resumen Estratégico
              </h3>
              <p className="rounded-lg border border-slate-200 bg-slate-50 p-4 text-sm leading-relaxed text-slate-800">
                {result.estrategia.resumen_estrategico}
              </p>
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
              <div className="rounded-lg border border-slate-200 p-4">
                <h4 className="mb-1.5 text-sm font-semibold text-slate-900">
                  Teoría Fáctica
                </h4>
                <p className="text-xs leading-relaxed text-slate-700">
                  {result.estrategia.teoria_del_caso.factico}
                </p>
              </div>
              <div className="rounded-lg border border-slate-200 p-4">
                <h4 className="mb-1.5 text-sm font-semibold text-slate-900">
                  Teoría Jurídica
                </h4>
                <p className="text-xs leading-relaxed text-slate-700">
                  {result.estrategia.teoria_del_caso.juridico}
                </p>
              </div>
              <div className="rounded-lg border border-slate-200 p-4">
                <h4 className="mb-1.5 text-sm font-semibold text-slate-900">
                  Teoría Probatoria
                </h4>
                <p className="text-xs leading-relaxed text-slate-700">
                  {result.estrategia.teoria_del_caso.probatorio}
                </p>
              </div>
            </div>

            {renderFase2TacticalBlocks()}
          </div>
        )}

        {activeTab === "normativa" && (
          <div className="space-y-3">
            {result.estrategia.normativa_citable.map((n, idx) => {
              const cite = `${n.cuerpo_normativo}, ${n.articulo} (${n.estado_vigencia}): ${n.aplicacion_al_caso} [Fuente: ${n.fuente_url}]`;
              return (
                <div
                  key={idx}
                  className="rounded-lg border border-slate-200 p-4 transition hover:border-blue-300"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Scale className="h-4 w-4 text-blue-600" />
                      <h4 className="font-semibold text-slate-900">
                        {n.cuerpo_normativo} — {n.articulo}
                      </h4>
                      <span className="rounded bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-800">
                        {n.estado_vigencia}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => copyText(`norm-${idx}`, cite)}
                      className="inline-flex items-center gap-1 rounded border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                    >
                      {copiedKey === `norm-${idx}` ? (
                        <>
                          <Check className="h-3.5 w-3.5 text-emerald-600" />
                          Copiado
                        </>
                      ) : (
                        <>
                          <Copy className="h-3.5 w-3.5" />
                          Copiar cita
                        </>
                      )}
                    </button>
                  </div>
                  <p className="mt-2 text-sm text-slate-700">{n.aplicacion_al_caso}</p>
                  <a
                    href={n.fuente_url}
                    target="_blank"
                    rel="noreferrer"
                    className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-blue-600 hover:underline"
                  >
                    Fuente oficial <ExternalLink className="h-3 w-3" />
                  </a>
                </div>
              );
            })}
          </div>
        )}

        {activeTab === "jurisprudencia" && (
          <div className="space-y-3">
            {result.investigacion?.resumen_busqueda_cascada && (
              <div className="rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-700">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-semibold text-slate-800">
                      Trazabilidad de búsqueda en cascada:
                    </span>
                    {result.investigacion.resumen_busqueda_cascada.niveles_activados.map((nv) => {
                      const count =
                        result.investigacion.resumen_busqueda_cascada?.nivel_donde_se_encontraron?.[
                          nv
                        ] || 0;
                      const label =
                        nv === "NIVEL_1_ANALOGIA_DIRECTA"
                          ? "Analogía directa"
                          : nv === "NIVEL_2_INSTITUCION_JURIDICA"
                            ? "Institución jurídica"
                            : "Precedente vinculante";
                      return (
                        <span
                          key={nv}
                          className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                            count > 0
                              ? "bg-blue-100 text-blue-800"
                              : "bg-slate-200/70 text-slate-600"
                          }`}
                        >
                          {label} ({count})
                        </span>
                      );
                    })}
                  </div>
                  <span className="text-[11px] text-slate-600">
                    Aprobados: {result.investigacion.resumen_busqueda_cascada.candidatos_aprobados}
                    {result.investigacion.resumen_busqueda_cascada.fallo_verificacion_literal > 0 && (
                      <>
                        {" "}
                        · Descartados sin cita literal:{" "}
                        {result.investigacion.resumen_busqueda_cascada.fallo_verificacion_literal}
                      </>
                    )}
                  </span>
                </div>
                {result.investigacion.resumen_busqueda_cascada.influencia_documentos_adjuntos &&
                  result.investigacion.resumen_busqueda_cascada.influencia_documentos_adjuntos.length > 0 && (
                    <p className="mt-1.5 text-[11px] text-slate-600">
                      <strong>Documentos considerados en la búsqueda:</strong>{" "}
                      {result.investigacion.resumen_busqueda_cascada.influencia_documentos_adjuntos.join(" | ")}
                    </p>
                  )}
              </div>
            )}

            {result.estrategia.jurisprudencia_citable.map((j, idx) => {
              const matchedPrec = result.investigacion?.precedentes_verificados?.find(
                (p) => p.identificador.trim().toLowerCase() === j.numero_sentencia.trim().toLowerCase()
              );
              const matchedSent = [
                ...(result.investigacion?.sentencias_favorables || []),
                ...(result.investigacion?.sentencias_adversas_criticas || []),
              ].find(
                (s) => s.numero_sentencia.trim().toLowerCase() === j.numero_sentencia.trim().toLowerCase()
              );

              const organoFull =
                j.organo === "CNJ" || j.organo.toUpperCase().includes("NACIONAL")
                  ? "Corte Nacional de Justicia del Ecuador (CNJ)"
                  : j.organo === "CCE" || j.organo.toUpperCase().includes("CONSTITUCIONAL")
                    ? "Corte Constitucional del Ecuador (CCE)"
                    : j.organo;
              const fechaFallo = matchedPrec?.fecha_o_anio || matchedSent?.fecha_sentencia || "";
              const ubicacion = j.ubicacion_extracto || matchedPrec?.ubicacion_extracto || "Cuerpo del fallo verificado";
              const literalQuote =
                j.extracto_literal_verificado || matchedPrec?.extracto_literal_verificado || "";
              const porQueSirve =
                matchedPrec?.por_que_sirve_en_este_caso || j.aplicacion_estrategica;
              const paragraphForPleading =
                j.como_citar_en_escrito ||
                matchedPrec?.como_citar_en_escrito ||
                `Conforme ha establecido la ${j.organo === "CNJ" ? "Corte Nacional de Justicia del Ecuador" : "Corte Constitucional del Ecuador"} en ${j.numero_sentencia} (${ubicacion}): "${literalQuote || j.ratio_decidendi}". ${porQueSirve}`;
              const literalCopyText = `"${literalQuote || j.ratio_decidendi}" (${organoFull}, ${j.numero_sentencia}, ${ubicacion})`;

              const isFav = j.clasificacion === "FAVORABLE";
              const origenLabel =
                j.nivel_busqueda_origen === "NIVEL_1_ANALOGIA_DIRECTA"
                  ? "Analogía directa"
                  : j.nivel_busqueda_origen === "NIVEL_2_INSTITUCION_JURIDICA"
                    ? "Institución jurídica"
                    : j.nivel_busqueda_origen === "NIVEL_3_PRECEDENTE_VINCULANTE_TRANSVERSAL"
                      ? "Precedente vinculante"
                      : j.nivel_busqueda_origen?.replaceAll("_", " ");

              return (
                <div
                  key={idx}
                  className={`rounded-xl border p-4 ${
                    isFav
                      ? "border-emerald-200 bg-emerald-50/30"
                      : "border-rose-200 bg-amber-50/40"
                  }`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Gavel className="h-4 w-4 text-slate-700" />
                      <span className="rounded bg-slate-900 px-2 py-0.5 text-[10px] font-bold text-white">
                        {organoFull}
                      </span>
                      <h4 className="font-semibold text-slate-900">
                        {j.numero_sentencia}
                      </h4>
                      {fechaFallo && (
                        <span className="rounded border border-slate-200 bg-white px-2 py-0.5 text-[10px] font-medium text-slate-600">
                          {fechaFallo}
                        </span>
                      )}
                      <span
                        className={`rounded px-2 py-0.5 text-[10px] font-bold ${
                          isFav
                            ? "bg-emerald-100 text-emerald-800"
                            : "bg-rose-100 text-rose-800"
                        }`}
                      >
                        {isFav ? "FAVORABLE" : "ADVERSO CRÍTICO"}
                      </span>
                      {j.nivel_vinculacion && (
                        <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-700">
                          {j.nivel_vinculacion.replaceAll("_", " ")}
                        </span>
                      )}
                      {origenLabel && (
                        <span className="rounded bg-blue-50 px-2 py-0.5 text-[10px] font-medium text-blue-700">
                          {origenLabel}
                        </span>
                      )}
                    </div>

                    <button
                      type="button"
                      onClick={() => copyText(`jur-pleading-${idx}`, paragraphForPleading)}
                      className="inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-white px-2.5 py-1 text-xs font-semibold text-blue-700 hover:bg-blue-50"
                    >
                      {copiedKey === `jur-pleading-${idx}` ? (
                        <>
                          <Check className="h-3.5 w-3.5 text-emerald-600" />
                          Párrafo copiado
                        </>
                      ) : (
                        <>
                          <Copy className="h-3.5 w-3.5" />
                          Copiar párrafo listo para el escrito
                        </>
                      )}
                    </button>
                  </div>

                  {/* Bloque: Por qué sirve para este caso */}
                  <div className="mt-3 rounded-lg border border-slate-200/80 bg-white/90 px-3 py-2 text-xs text-slate-800">
                    <p className="font-semibold text-slate-900">Por qué sirve para este caso:</p>
                    <p className="mt-0.5 text-slate-700">{porQueSirve}</p>
                  </div>

                  {/* Bloque desplegable: Extracto Literal Verificado */}
                  <details open className="mt-2.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs">
                    <summary className="flex cursor-pointer flex-wrap items-center justify-between gap-2 font-semibold text-slate-800 select-none">
                      <span>
                        Extracto Literal Verificado ({ubicacion})
                      </span>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.preventDefault();
                          e.stopPropagation();
                          copyText(`jur-lit-${idx}`, literalCopyText);
                        }}
                        className="inline-flex items-center gap-1 rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-100"
                      >
                        {copiedKey === `jur-lit-${idx}` ? (
                          <>
                            <Check className="h-3 w-3 text-emerald-600" />
                            Cita copiada
                          </>
                        ) : (
                          <>
                            <Copy className="h-3 w-3" />
                            Copiar cita textual
                          </>
                        )}
                      </button>
                    </summary>
                    <blockquote className="mt-2 border-l-4 border-blue-400 bg-slate-50/70 px-3 py-2 italic text-slate-800">
                      &ldquo;{literalQuote || j.ratio_decidendi}&rdquo;
                    </blockquote>
                  </details>

                  <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[11px] text-slate-500">
                      Ubicación verificada: <strong>{ubicacion}</strong>
                    </span>
                    <a
                      href={j.url_oficial}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-xs font-semibold text-blue-600 hover:underline"
                    >
                      Abrir documento oficial <ExternalLink className="h-3.5 w-3.5" />
                    </a>
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {activeTab === "estrategia" && (
          <div className="space-y-4">
            {result.estrategia.bloque_accionante && (
              <>
                <div className="rounded-lg border border-slate-200 p-4">
                  <h4 className="mb-1.5 font-semibold text-slate-900">
                    Pretensión Técnica
                  </h4>
                  <p className="text-sm text-slate-700">
                    {result.estrategia.bloque_accionante.pretension_tecnica}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-200 p-4">
                  <h4 className="mb-1.5 font-semibold text-slate-900">
                    Medidas Cautelares o Providencias Preventivas
                  </h4>
                  <ul className="list-disc space-y-1 pl-5 text-sm text-slate-700">
                    {result.estrategia.bloque_accionante.medidas_cautelares_o_preventivas.map(
                      (m, i) => (
                        <li key={i}>{m}</li>
                      )
                    )}
                  </ul>
                </div>
                <div className="rounded-lg border border-amber-200 bg-amber-50/40 p-4">
                  <h4 className="mb-1.5 font-semibold text-amber-900">
                    Mapa de Riesgos frente a Excepciones del Demandado
                  </h4>
                  <ul className="list-disc space-y-1 pl-5 text-sm text-amber-900">
                    {result.estrategia.bloque_accionante.mapa_riesgos_excepciones.map(
                      (r, i) => (
                        <li key={i}>{r}</li>
                      )
                    )}
                  </ul>
                </div>
              </>
            )}

            {result.estrategia.bloque_accionado && (() => {
              const isCoip =
                result.materia_id === "transito" || result.materia_id === "penal_vif";
              const isConstitucional = result.materia_id === "constitucional";
              return (
              <>
                <div className="rounded-lg border border-slate-200 p-4">
                  <h4 className="mb-1.5 font-semibold text-slate-900">
                    {isCoip
                      ? "Objeciones de Competencia, Término y Procedimiento (COIP)"
                      : isConstitucional
                      ? "Causales de Improcedencia (Art. 42 LOGJCC)"
                      : "Excepciones Previas Aplicables (Art. 153 COGEP)"}
                  </h4>
                  <ul className="list-disc space-y-1 pl-5 text-sm text-slate-700">
                    {result.estrategia.bloque_accionado.excepciones_previas.map((e, i) => (
                      <li key={i}>{e}</li>
                    ))}
                  </ul>
                </div>
                <div className="rounded-lg border border-slate-200 p-4">
                  <h4 className="mb-1.5 font-semibold text-slate-900">
                    {isCoip
                      ? "Vicios del Debido Proceso, Legalidad y Motivación"
                      : "Nulidades Procesales"}
                  </h4>
                  <ul className="list-disc space-y-1 pl-5 text-sm text-slate-700">
                    {result.estrategia.bloque_accionado.nulidades_procesales.map((n, i) => (
                      <li key={i}>{n}</li>
                    ))}
                  </ul>
                </div>
                <div className="rounded-lg border border-slate-200 p-4">
                  <h4 className="mb-1.5 font-semibold text-slate-900">
                    {isCoip ? "Defensa de Fondo (Atipicidad / Sustento COIP)" : "Defensa de Fondo"}
                  </h4>
                  <p className="text-sm text-slate-700">
                    {result.estrategia.bloque_accionado.defensa_de_fondo}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-200 p-4">
                  <h4 className="mb-1.5 font-semibold text-slate-900">
                    {isCoip
                      ? "Contradicción de la Prueba y Carga Estatal (Arts. 453-455 COIP)"
                      : "Ataque a la Prueba y Motivación"}
                  </h4>
                  <ul className="list-disc space-y-1 pl-5 text-sm text-slate-700">
                    {result.estrategia.bloque_accionado.ataque_prueba_motivacion.map(
                      (a, i) => (
                        <li key={i}>{a}</li>
                      )
                    )}
                  </ul>
                </div>
                <div className="rounded-lg border border-slate-200 p-4">
                  <h4 className="mb-1.5 font-semibold text-slate-900">
                    {isCoip
                      ? "Neutralización de Precedentes y Pretensión Defensiva (COIP)"
                      : "Neutralización de Precedentes Adversos y Salidas Alternativas"}
                  </h4>
                  <ul className="list-disc space-y-1 pl-5 text-sm text-slate-700">
                    {result.estrategia.bloque_accionado.neutralizacion_precedentes_adversos.map(
                      (np, i) => (
                        <li key={i}>{np}</li>
                      )
                    )}
                  </ul>
                  <p className="mt-2 text-sm text-slate-700">
                    <strong>
                      {isCoip
                        ? "Pretensión Defensiva (Inocencia y Devolución Vehicular):"
                        : isConstitucional
                        ? "Resolución Solicitada:"
                        : "Reconvención / Mediación:"}
                    </strong>{" "}
                    {result.estrategia.bloque_accionado.reconvencion_o_salidas_alternativas}
                  </p>
                </div>
              </>
              );
            })()}

            {renderFase2TacticalBlocks()}
          </div>
        )}

        {activeTab === "boveda" && (
          <CaseDocumentsVault caseId={result.case_id} />
        )}

        {activeTab === "consultas" && (
          <CaseRefinementChat
            caseId={result.case_id}
            materiaId={result.materia_id}
            canton={result.canton}
            refinamientos={result.refinamientos || []}
            onRefinementAdded={onRefinementApplied}
            onRedirectMatter={onRedirectMatter}
          />
        )}

        {activeTab === "escritos" && (
          <CasePleadingsGenerator
            caseId={result.case_id}
            materiaId={result.materia_id}
            postura={result.postura}
          />
        )}

        {activeTab === "auditoria" && (
          <div className="space-y-4">
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div className="rounded-lg border border-slate-200 p-4">
                <h4 className="mb-2 flex items-center gap-1.5 font-semibold text-slate-900">
                  <FileCheck2 className="h-4 w-4 text-emerald-600" />
                  Control de Cumplimiento Normativo (Anti-Alucinaciones)
                </h4>
                <ul className="space-y-1.5 text-sm text-slate-700">
                  <li>
                    Exclusividad Ecuador:{" "}
                    <strong>
                      {result.compliance_report.cumple_ecuador_exclusivo ? "VERIFICADA" : "OBSERVADA"}
                    </strong>
                  </li>
                  <li>
                    Régimen procesal:{" "}
                    <strong>{result.compliance_report.regimen_procesal || "No especificado"}</strong>
                  </li>
                  <li>
                    Normas derogadas bloqueadas:{" "}
                    {result.compliance_report.normas_derogadas_bloqueadas.length}
                  </li>
                  <li>
                    Normas extranjeras bloqueadas:{" "}
                    {result.compliance_report.normas_extranjeras_bloqueadas.length}
                  </li>
                  <li>
                    Sentencias no verificadas bloqueadas:{" "}
                    {result.compliance_report.sentencias_no_verificadas_bloqueadas.length}
                  </li>
                  <li>
                    Violaciones de régimen procesal:{" "}
                    {result.compliance_report.violaciones_regimen_procesal?.length ?? 0}
                  </li>
                </ul>
              </div>

              <div className="rounded-lg border border-slate-200 p-4">
                <h4 className="mb-2 font-semibold text-slate-900">
                  Telemetría del Caso
                </h4>
                <ul className="space-y-1.5 text-sm text-slate-700">
                  <li>
                    Modelo usado: {result.telemetria.model_used || result.telemetria.provider_mode}
                  </li>
                  <li>Latencia total: {result.telemetria.total_latency_ms} ms</li>
                  <li>Tokens consumidos: {result.telemetria.total_tokens}</li>
                  <li>Aciertos de caché (vigencia 15 días): {result.telemetria.cache_hits}</li>
                  <li>Consultas nuevas en vivo: {result.telemetria.cache_misses}</li>
                </ul>
              </div>
            </div>

            {((result.compliance_report.alertas_coherencia?.length ?? 0) > 0 ||
              (result.compliance_report.reformas_y_modulaciones_vigentes_aplicadas?.length ?? 0) > 0 ||
              (result.compliance_report.sentencias_citadas_verificadas?.length ?? 0) > 0) && (
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                {result.compliance_report.sentencias_citadas_verificadas &&
                  result.compliance_report.sentencias_citadas_verificadas.length > 0 && (
                    <div className="rounded-lg border border-emerald-200 bg-emerald-50/40 p-4 text-xs">
                      <h5 className="mb-1.5 font-semibold text-emerald-950">
                        Sentencias Verificadas Citadas en el Dictamen
                      </h5>
                      <ul className="list-disc space-y-1 pl-4 text-emerald-900">
                        {result.compliance_report.sentencias_citadas_verificadas.map((s, idx) => (
                          <li key={idx}>{s}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                {result.compliance_report.reformas_y_modulaciones_vigentes_aplicadas &&
                  result.compliance_report.reformas_y_modulaciones_vigentes_aplicadas.length > 0 && (
                    <div className="rounded-lg border border-blue-200 bg-blue-50/40 p-4 text-xs">
                      <h5 className="mb-1.5 font-semibold text-blue-950">
                        Reformas y Modulaciones Vigentes Aplicadas
                      </h5>
                      <ul className="list-disc space-y-1 pl-4 text-blue-900">
                        {result.compliance_report.reformas_y_modulaciones_vigentes_aplicadas.map(
                          (rf, idx) => (
                            <li key={idx}>{rf}</li>
                          )
                        )}
                      </ul>
                    </div>
                  )}

                {result.compliance_report.alertas_coherencia &&
                  result.compliance_report.alertas_coherencia.length > 0 && (
                    <div className="rounded-lg border border-amber-200 bg-amber-50/60 p-4 text-xs md:col-span-2">
                      <h5 className="mb-1.5 flex items-center gap-1.5 font-semibold text-amber-950">
                        <AlertTriangle className="h-4 w-4 text-amber-600" />
                        Alertas de Coherencia Interna
                      </h5>
                      <ul className="list-disc space-y-1 pl-4 text-amber-900">
                        {result.compliance_report.alertas_coherencia.map((al, idx) => (
                          <li key={idx}>{al}</li>
                        ))}
                      </ul>
                    </div>
                  )}
              </div>
            )}

            {(result.compliance_report.placeholders_evitados_por_dossier?.length ?? 0) > 0 && (
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-4 text-xs">
                <h5 className="mb-1.5 flex items-center gap-1.5 font-semibold text-slate-900">
                  <ShieldAlert className="h-4 w-4 text-blue-600" />
                  Campos Resueltos Automáticamente desde Dossier Documental
                </h5>
                <div className="flex flex-wrap gap-1.5">
                  {result.compliance_report.placeholders_evitados_por_dossier?.map((campo, idx) => (
                    <span
                      key={idx}
                      className="rounded border border-slate-200 bg-white px-2 py-0.5 font-medium text-slate-700"
                    >
                      {campo}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
