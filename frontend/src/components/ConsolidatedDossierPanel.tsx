"use client";

import { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  FileCheck2,
  FileSearch,
  Loader2,
  Paperclip,
  Save,
  ShieldAlert,
  UserCheck,
  Users,
} from "lucide-react";
import {
  actualizarDossierConsolidado,
  type ConsolidatedDossierData,
} from "@/lib/api";

interface ConsolidatedDossierPanelProps {
  caseId: string;
  initialDossier: ConsolidatedDossierData | null;
  onDossierUpdated?: (updated: ConsolidatedDossierData) => void;
  defaultOpen?: boolean;
}

function SourceBadge({ fuente }: { fuente?: string | null }) {
  if (!fuente) return null;
  return (
    <span className="inline-flex items-center gap-1 rounded bg-blue-100/80 px-1.5 py-0.5 text-[10px] font-medium text-blue-800">
      <Paperclip className="h-2.5 w-2.5" />
      Extraído de: {fuente}
    </span>
  );
}

export function ConsolidatedDossierPanel({
  caseId,
  initialDossier,
  onDossierUpdated,
  defaultOpen = true,
}: ConsolidatedDossierPanelProps) {
  const [dossier, setDossier] = useState<ConsolidatedDossierData | null>(initialDossier);
  const [isOpen, setIsOpen] = useState(defaultOpen);
  const [activeSubTab, setActiveSubTab] = useState<"ficha" | "forense">("ficha");
  const [saving, setSaving] = useState(false);
  const [saveMessage, setSaveMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setDossier(initialDossier);
  }, [initialDossier]);

  if (!dossier) return null;

  const actor = dossier.datos_accionante_o_actor || {};
  const demandado = dossier.datos_accionado_o_demandado || {};
  const proceso = dossier.datos_proceso || {};
  const timeline = dossier.linea_tiempo_eventos || [];
  const anexos = dossier.catalogo_pruebas_y_anexos || [];
  const analisis = dossier.analisis_tecnico_documental || {
    fortalezas_probatorias: [],
    debilidades_y_riesgos_detectados: [],
    vicios_y_contradicciones_contraparte: [],
    hoja_de_ataque_o_defensa_documental: [],
  };

  const updateActor = (patch: Partial<typeof actor>) => {
    setDossier((prev) =>
      prev
        ? { ...prev, datos_accionante_o_actor: { ...prev.datos_accionante_o_actor, ...patch } }
        : prev
    );
  };

  const updateDemandado = (patch: Partial<typeof demandado>) => {
    setDossier((prev) =>
      prev
        ? { ...prev, datos_accionado_o_demandado: { ...prev.datos_accionado_o_demandado, ...patch } }
        : prev
    );
  };

  const updateProceso = (patch: Partial<typeof proceso>) => {
    setDossier((prev) =>
      prev ? { ...prev, datos_proceso: { ...prev.datos_proceso, ...patch } } : prev
    );
  };

  const handleSave = async () => {
    if (!dossier) return;
    setSaving(true);
    setError(null);
    setSaveMessage(null);
    try {
      const saved = await actualizarDossierConsolidado(caseId, dossier);
      setDossier(saved);
      onDossierUpdated?.(saved);
      setSaveMessage("Ajustes de ficha guardados en el expediente.");
      setTimeout(() => setSaveMessage(null), 4000);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error al guardar la ficha consolidada.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="rounded-xl border border-blue-200 bg-blue-50/40 text-xs text-slate-800">
      <button
        type="button"
        onClick={() => setIsOpen((v) => !v)}
        className="flex w-full flex-wrap items-center justify-between gap-2 px-4 py-3 text-left font-semibold text-blue-950"
      >
        <span className="flex items-center gap-2 text-sm">
          <FileSearch className="h-4 w-4 text-blue-600" />
          Ficha Consolidada del Expediente (Auto-llenado desde Documentos)
        </span>
        <span className="inline-flex items-center gap-2 text-[11px] font-medium text-blue-700">
          <span>
            {anexos.length} prueba(s) · {timeline.length} evento(s)
          </span>
          {isOpen ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
        </span>
      </button>

      {isOpen && (
        <div className="space-y-4 border-t border-blue-200/70 p-4">
          {/* Subtabs Ficha vs Análisis Técnico-Forense */}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="inline-flex rounded-lg border border-blue-200 bg-white p-0.5">
              <button
                type="button"
                onClick={() => setActiveSubTab("ficha")}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${
                  activeSubTab === "ficha"
                    ? "bg-blue-600 text-white"
                    : "text-slate-700 hover:bg-slate-50"
                }`}
              >
                Datos Editables, Cronología y Pruebas
              </button>
              <button
                type="button"
                onClick={() => setActiveSubTab("forense")}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${
                  activeSubTab === "forense"
                    ? "bg-slate-900 text-white"
                    : "text-slate-700 hover:bg-slate-50"
                }`}
              >
                Análisis Técnico-Forense de Documentos (
                {analisis.fortalezas_probatorias.length +
                  analisis.debilidades_y_riesgos_detectados.length +
                  analisis.vicios_y_contradicciones_contraparte.length}
                )
              </button>
            </div>

            {activeSubTab === "ficha" && (
              <button
                type="button"
                disabled={saving}
                onClick={handleSave}
                className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
              >
                {saving ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Save className="h-3.5 w-3.5" />
                )}
                Guardar ajustes de ficha
              </button>
            )}
          </div>

          {saveMessage && (
            <div className="flex items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              {saveMessage}
            </div>
          )}
          {error && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
              {error}
            </div>
          )}

          {activeSubTab === "ficha" && (
            <div className="space-y-4">
              {/* 3 tarjetas editables principales */}
              <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
                {/* Accionante / Actor */}
                <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-3">
                  <div className="flex flex-wrap items-center justify-between gap-1">
                    <span className="inline-flex items-center gap-1 font-semibold text-slate-900">
                      <UserCheck className="h-3.5 w-3.5 text-emerald-600" />
                      Accionante / Actor
                    </span>
                    <SourceBadge fuente={actor.fuente_documento} />
                  </div>
                  <div className="space-y-1.5">
                    <label className="block">
                      <span className="text-[10px] font-medium text-slate-500">Nombres completos</span>
                      <input
                        type="text"
                        value={actor.nombres_completos || ""}
                        onChange={(e) => updateActor({ nombres_completos: e.target.value })}
                        placeholder="Sin extraer"
                        className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                      />
                    </label>
                    <div className="grid grid-cols-2 gap-1.5">
                      <label className="block">
                        <span className="text-[10px] font-medium text-slate-500">Cédula / RUC</span>
                        <input
                          type="text"
                          value={actor.cedula_o_ruc || ""}
                          onChange={(e) => updateActor({ cedula_o_ruc: e.target.value })}
                          placeholder="Cédula/RUC"
                          className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                        />
                      </label>
                      <label className="block">
                        <span className="text-[10px] font-medium text-slate-500">Estado civil</span>
                        <input
                          type="text"
                          value={actor.estado_civil || ""}
                          onChange={(e) => updateActor({ estado_civil: e.target.value })}
                          placeholder="Estado civil"
                          className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                        />
                      </label>
                    </div>
                    <label className="block">
                      <span className="text-[10px] font-medium text-slate-500">Domicilio</span>
                      <input
                        type="text"
                        value={actor.direccion_domicilio || ""}
                        onChange={(e) => updateActor({ direccion_domicilio: e.target.value })}
                        placeholder="Dirección domiciliaria"
                        className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                      />
                    </label>
                    <div className="grid grid-cols-2 gap-1.5">
                      <label className="block">
                        <span className="text-[10px] font-medium text-slate-500">Correo</span>
                        <input
                          type="text"
                          value={actor.correo_electronico || ""}
                          onChange={(e) => updateActor({ correo_electronico: e.target.value })}
                          placeholder="Correo"
                          className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                        />
                      </label>
                      <label className="block">
                        <span className="text-[10px] font-medium text-slate-500">Ocupación</span>
                        <input
                          type="text"
                          value={actor.profesion_ocupacion || ""}
                          onChange={(e) => updateActor({ profesion_ocupacion: e.target.value })}
                          placeholder="Profesión"
                          className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                        />
                      </label>
                    </div>
                  </div>
                </div>

                {/* Accionado / Demandado */}
                <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-3">
                  <div className="flex flex-wrap items-center justify-between gap-1">
                    <span className="inline-flex items-center gap-1 font-semibold text-slate-900">
                      <Users className="h-3.5 w-3.5 text-amber-600" />
                      Accionado / Demandado
                    </span>
                    <SourceBadge fuente={demandado.fuente_documento} />
                  </div>
                  <div className="space-y-1.5">
                    <label className="block">
                      <span className="text-[10px] font-medium text-slate-500">Nombres o Razón Social</span>
                      <input
                        type="text"
                        value={demandado.nombres_completos || ""}
                        onChange={(e) => updateDemandado({ nombres_completos: e.target.value })}
                        placeholder="Sin extraer"
                        className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                      />
                    </label>
                    <div className="grid grid-cols-2 gap-1.5">
                      <label className="block">
                        <span className="text-[10px] font-medium text-slate-500">Cédula / RUC</span>
                        <input
                          type="text"
                          value={demandado.cedula_o_ruc || ""}
                          onChange={(e) => updateDemandado({ cedula_o_ruc: e.target.value })}
                          placeholder="Cédula/RUC"
                          className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                        />
                      </label>
                      <label className="block">
                        <span className="text-[10px] font-medium text-slate-500">Representante Legal</span>
                        <input
                          type="text"
                          value={demandado.representante_legal || ""}
                          onChange={(e) => updateDemandado({ representante_legal: e.target.value })}
                          placeholder="Si aplica"
                          className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                        />
                      </label>
                    </div>
                    <label className="block">
                      <span className="text-[10px] font-medium text-slate-500">Lugar de citación / notificación</span>
                      <input
                        type="text"
                        value={
                          demandado.lugar_citacion_o_notificacion ||
                          demandado.direccion_domicilio ||
                          ""
                        }
                        onChange={(e) =>
                          updateDemandado({
                            lugar_citacion_o_notificacion: e.target.value,
                            direccion_domicilio: e.target.value,
                          })
                        }
                        placeholder="Dirección de citación"
                        className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                      />
                    </label>
                    <label className="block">
                      <span className="text-[10px] font-medium text-slate-500">Correo electrónico</span>
                      <input
                        type="text"
                        value={demandado.correo_electronico || ""}
                        onChange={(e) => updateDemandado({ correo_electronico: e.target.value })}
                        placeholder="Correo de la contraparte"
                        className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                      />
                    </label>
                  </div>
                </div>

                {/* Datos del Proceso */}
                <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-3">
                  <div className="flex flex-wrap items-center justify-between gap-1">
                    <span className="inline-flex items-center gap-1 font-semibold text-slate-900">
                      <FileCheck2 className="h-3.5 w-3.5 text-blue-600" />
                      Datos del Proceso
                    </span>
                    <SourceBadge fuente={proceso.fuente_documento} />
                  </div>
                  <div className="space-y-1.5">
                    <label className="block">
                      <span className="text-[10px] font-medium text-slate-500">N.° Proceso SATJE</span>
                      <input
                        type="text"
                        value={proceso.numero_proceso_satje || ""}
                        onChange={(e) => updateProceso({ numero_proceso_satje: e.target.value })}
                        placeholder="Ej. 17203-2026-00123"
                        className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                      />
                    </label>
                    <div className="grid grid-cols-2 gap-1.5">
                      <label className="block">
                        <span className="text-[10px] font-medium text-slate-500">NDD Fiscalía</span>
                        <input
                          type="text"
                          value={proceso.numero_ndd_fiscalia || ""}
                          onChange={(e) => updateProceso({ numero_ndd_fiscalia: e.target.value })}
                          placeholder="Noticia del delito"
                          className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                        />
                      </label>
                      <label className="block">
                        <span className="text-[10px] font-medium text-slate-500">Boleta / Acto</span>
                        <input
                          type="text"
                          value={proceso.numero_boleta_o_acto || ""}
                          onChange={(e) => updateProceso({ numero_boleta_o_acto: e.target.value })}
                          placeholder="N.° Boleta/Resolución"
                          className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                        />
                      </label>
                    </div>
                    <label className="block">
                      <span className="text-[10px] font-medium text-slate-500">Unidad Judicial / Fiscalía / Autoridad</span>
                      <input
                        type="text"
                        value={proceso.unidad_judicial_o_fiscalia || ""}
                        onChange={(e) =>
                          updateProceso({ unidad_judicial_o_fiscalia: e.target.value })
                        }
                        placeholder="Unidad Judicial / Fiscalía competente"
                        className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                      />
                    </label>
                    <div className="grid grid-cols-2 gap-1.5">
                      <label className="block">
                        <span className="text-[10px] font-medium text-slate-500">Cuantía</span>
                        <input
                          type="text"
                          value={proceso.cuantia_estimada || ""}
                          onChange={(e) => updateProceso({ cuantia_estimada: e.target.value })}
                          placeholder="$ USD o Indeterminada"
                          className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                        />
                      </label>
                      <label className="block">
                        <span className="text-[10px] font-medium text-slate-500">Cantón</span>
                        <input
                          type="text"
                          value={proceso.canton || ""}
                          onChange={(e) => updateProceso({ canton: e.target.value })}
                          placeholder="Cantón"
                          className="mt-0.5 w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                        />
                      </label>
                    </div>
                  </div>
                </div>
              </div>

              {/* Línea de Tiempo Cronológica */}
              {timeline.length > 0 && (
                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <p className="mb-2 flex items-center gap-1.5 font-semibold text-slate-900">
                    <Clock className="h-3.5 w-3.5 text-blue-600" />
                    Línea de Tiempo Cronológica Verificada ({timeline.length})
                  </p>
                  <div className="space-y-1.5">
                    {timeline.map((ev, i) => (
                      <div
                        key={i}
                        className="flex flex-wrap items-start justify-between gap-2 rounded border border-slate-100 bg-slate-50/70 px-2.5 py-1.5"
                      >
                        <div className="space-y-0.5">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="rounded bg-slate-200 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-800">
                              {ev.fecha_exacta}
                              {ev.hora ? ` ${ev.hora}` : ""}
                            </span>
                            <SourceBadge fuente={ev.documento_respaldo} />
                          </div>
                          <p className="text-xs text-slate-800">{ev.hecho_verificado}</p>
                          {ev.relevancia_juridica && (
                            <p className="text-[11px] text-slate-600">
                              <strong>Relevancia:</strong> {ev.relevancia_juridica}
                            </p>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Lista de Pruebas y Anexos */}
              {anexos.length > 0 && (
                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <p className="mb-2 flex items-center gap-1.5 font-semibold text-slate-900">
                    <Paperclip className="h-3.5 w-3.5 text-emerald-600" />
                    Catálogo de Pruebas y Anexos Listos para Demanda / Contestación ({anexos.length})
                  </p>
                  <div className="space-y-1.5">
                    {anexos.map((ax, idx) => (
                      <div
                        key={idx}
                        className="rounded border border-slate-100 bg-slate-50/70 p-2 text-xs"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="rounded bg-emerald-100 px-1.5 py-0.5 font-semibold text-emerald-800">
                            Anexo {ax.numero_anexo}
                          </span>
                          <span className="font-medium text-slate-900">{ax.nombre_archivo}</span>
                          <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[10px] text-slate-700">
                            {ax.origen} · {ax.tipo_prueba}
                          </span>
                        </div>
                        <p className="mt-1 text-[11px] text-slate-700">
                          <strong>Qué acredita:</strong> {ax.que_prueba_especificamente}
                        </p>
                        {ax.fundamento_admisibilidad && (
                          <p className="text-[11px] text-slate-500">
                            <strong>Admisibilidad:</strong> {ax.fundamento_admisibilidad}
                          </p>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {activeSubTab === "forense" && (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
              <div className="rounded-lg border border-emerald-200 bg-white p-3">
                <p className="mb-1.5 flex items-center gap-1.5 font-semibold text-emerald-900">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  Fortalezas Probatorias
                </p>
                {analisis.fortalezas_probatorias.length === 0 ? (
                  <p className="text-[11px] text-slate-500">
                    Sube documentos propios para identificar fortalezas verificables.
                  </p>
                ) : (
                  <ul className="list-disc space-y-1 pl-4 text-slate-700">
                    {analisis.fortalezas_probatorias.map((f, i) => (
                      <li key={i}>{f}</li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="rounded-lg border border-amber-200 bg-white p-3">
                <p className="mb-1.5 flex items-center gap-1.5 font-semibold text-amber-900">
                  <AlertTriangle className="h-4 w-4 text-amber-600" />
                  Debilidades a Subsanar
                </p>
                {analisis.debilidades_y_riesgos_detectados.length === 0 ? (
                  <p className="text-[11px] text-slate-500">
                    No se detectaron vacíos críticos pendientes en la prueba adjunta.
                  </p>
                ) : (
                  <ul className="list-disc space-y-1 pl-4 text-slate-700">
                    {analisis.debilidades_y_riesgos_detectados.map((d, i) => (
                      <li key={i}>{d}</li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="rounded-lg border border-rose-200 bg-white p-3">
                <p className="mb-1.5 flex items-center gap-1.5 font-semibold text-rose-900">
                  <ShieldAlert className="h-4 w-4 text-rose-600" />
                  Contradicciones / Vicios Contraparte
                </p>
                {analisis.vicios_y_contradicciones_contraparte.length === 0 ? (
                  <p className="text-[11px] text-slate-500">
                    Sube documentos de la contraparte (demandas, boletas, resoluciones) para auditar vicios.
                  </p>
                ) : (
                  <ul className="list-disc space-y-1 pl-4 text-slate-700">
                    {analisis.vicios_y_contradicciones_contraparte.map((v, i) => (
                      <li key={i}>{v}</li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
