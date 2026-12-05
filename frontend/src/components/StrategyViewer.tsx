"use client";

import { useState } from "react";
import {
  AlertCircle,
  Check,
  Copy,
  Download,
  ExternalLink,
  FileCheck2,
  Gavel,
  Scale,
  ShieldCheck,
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
            className="inline-flex items-center gap-2 rounded-lg bg-amber-400 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-amber-300 disabled:opacity-60"
          >
            <Download className="h-4 w-4" />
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

              const fechaFallo = matchedPrec?.fecha_o_anio || matchedSent?.fecha_sentencia || "";
              const ubicacion = j.ubicacion_extracto || matchedPrec?.ubicacion_extracto || "Ratio decidendi";
              const literalQuote =
                j.extracto_literal_verificado || matchedPrec?.extracto_literal_verificado || "";
              const porQueSirve =
                matchedPrec?.por_que_sirve_en_este_caso || j.aplicacion_estrategica;
              const paragraphForPleading =
                j.como_citar_en_escrito ||
                matchedPrec?.como_citar_en_escrito ||
                `Conforme ha establecido la ${j.organo === "CNJ" ? "Corte Nacional de Justicia" : "Corte Constitucional"} del Ecuador en ${j.numero_sentencia} (${ubicacion}): "${literalQuote || j.ratio_decidendi}". ${porQueSirve}`;
              const literalCopyText = `"${literalQuote || j.ratio_decidendi}" (${j.organo}, ${j.numero_sentencia}, ${ubicacion})`;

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
                      <span className="rounded bg-slate-900 px-1.5 py-0.5 text-[10px] font-bold text-white">
                        {j.organo}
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
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div className="rounded-lg border border-slate-200 p-4">
              <h4 className="mb-2 flex items-center gap-1.5 font-semibold text-slate-900">
                <FileCheck2 className="h-4 w-4 text-emerald-600" />
                ComplianceGuard (Filtro Anti-Alucinaciones)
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
                  <strong>{result.compliance_report.regimen_procesal || "N/A"}</strong>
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
                <li>Modelo usado: {result.telemetria.model_used || result.telemetria.provider_mode}</li>
                <li>Latencia total: {result.telemetria.total_latency_ms} ms</li>
                <li>Tokens consumidos: {result.telemetria.total_tokens}</li>
                <li>Cache hits (15d TTL): {result.telemetria.cache_hits}</li>
                <li>Cache misses: {result.telemetria.cache_misses}</li>
              </ul>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
