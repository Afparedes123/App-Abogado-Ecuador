"use client";

import { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Copy,
  Download,
  FileSignature,
  Loader2,
  Save,
  Sparkles,
  UserCheck,
} from "lucide-react";
import {
  actualizarEscritoProcesal,
  exportarEscritoDocx,
  fetchDossierConsolidado,
  fetchEscritosCaso,
  fetchTiposEscrito,
  generarEscritoProcesal,
  type ConsolidatedDossierData,
  type DatosPartesYAbogado,
  type PleadingOut,
  type PleadingTypeInfo,
  type PosturaLitigio,
} from "@/lib/api";
import { ConsolidatedDossierPanel } from "@/components/ConsolidatedDossierPanel";

interface CasePleadingsGeneratorProps {
  caseId: string;
  materiaId: string;
  postura: PosturaLitigio;
}

const LAWYER_STORAGE_KEY = "app_abogado_ecuador_patrocinio_v1";

interface SavedLawyerInfo {
  nombre_abogado?: string;
  matricula_abogado?: string;
  casillero_judicial?: string;
  correo_abogado?: string;
}

export function CasePleadingsGenerator({
  caseId,
  materiaId,
  postura,
}: CasePleadingsGeneratorProps) {
  const [tipos, setTipos] = useState<PleadingTypeInfo[]>([]);
  const [selectedTipo, setSelectedTipo] = useState<string>("");
  const [escritos, setEscritos] = useState<PleadingOut[]>([]);
  const [activeEscrito, setActiveEscrito] = useState<PleadingOut | null>(null);
  const [editedMarkdown, setEditedMarkdown] = useState<string>("");

  const [datos, setDatos] = useState<DatosPartesYAbogado>({});
  const [dossier, setDossier] = useState<ConsolidatedDossierData | null>(null);
  const [instrucciones, setInstrucciones] = useState("");
  const [showDatosOpcionales, setShowDatosOpcionales] = useState(false);

  const [loadingTipos, setLoadingTipos] = useState(true);
  const [autoFilledDossier, setAutoFilledDossier] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedBanner, setSavedBanner] = useState(false);

  // Cargar datos del abogado patrocinador desde localStorage
  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(LAWYER_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw) as SavedLawyerInfo;
        setDatos((prev) => ({
          ...prev,
          nombre_abogado: parsed.nombre_abogado || "",
          matricula_abogado: parsed.matricula_abogado || "",
          casillero_judicial: parsed.casillero_judicial || "",
          correo_abogado: parsed.correo_abogado || "",
        }));
      }
    } catch {
      // Ignorar errores de almacenamiento local
    }
  }, []);

  useEffect(() => {
    setLoadingTipos(true);
    fetchTiposEscrito(materiaId, postura)
      .then((list) => {
        setTipos(list);
        if (list.length > 0) setSelectedTipo(list[0].tipo_escrito);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Error cargando tipos de escrito."))
      .finally(() => setLoadingTipos(false));

    fetchEscritosCaso(caseId)
      .then((list) => {
        setEscritos(list);
        if (list.length > 0) {
          setActiveEscrito(list[0]);
          setEditedMarkdown(list[0].contenido_markdown);
        }
      })
      .catch(() => {});

    fetchDossierConsolidado(caseId)
      .then((dc: ConsolidatedDossierData) => {
        setDossier(dc);
        applyDossierToDatos(dc, false);
      })
      .catch(() => {});
  }, [caseId, materiaId, postura]); // eslint-disable-line react-hooks/exhaustive-deps

  const applyDossierToDatos = (dc: ConsolidatedDossierData, overwrite: boolean = true) => {
    setDossier(dc);
    const actor = dc.datos_accionante_o_actor || {};
    const demandado = dc.datos_accionado_o_demandado || {};
    const proc = dc.datos_proceso || {};
    const comp =
      postura === "ACCIONADO" && !actor.nombres_completos && demandado.nombres_completos
        ? demandado
        : actor;
    const contra = comp === actor ? demandado : actor;

    const hasAny = Boolean(
      comp.nombres_completos ||
        comp.cedula_o_ruc ||
        contra.nombres_completos ||
        proc.numero_proceso_satje ||
        proc.numero_boleta_o_acto ||
        proc.cuantia_estimada
    );
    if (hasAny) setAutoFilledDossier(true);

    setDatos((prev) => ({
      ...prev,
      nombre_compareciente:
        (overwrite ? comp.nombres_completos : prev.nombre_compareciente) ||
        comp.nombres_completos ||
        "",
      cedula_compareciente:
        (overwrite ? comp.cedula_o_ruc : prev.cedula_compareciente) ||
        comp.cedula_o_ruc ||
        "",
      domicilio_compareciente:
        (overwrite ? comp.direccion_domicilio : prev.domicilio_compareciente) ||
        comp.direccion_domicilio ||
        "",
      correo_compareciente:
        (overwrite ? comp.correo_electronico : prev.correo_compareciente) ||
        comp.correo_electronico ||
        "",
      nombre_contraparte:
        (overwrite ? contra.nombres_completos : prev.nombre_contraparte) ||
        contra.nombres_completos ||
        "",
      cedula_ruc_contraparte:
        (overwrite ? contra.cedula_o_ruc : prev.cedula_ruc_contraparte) ||
        contra.cedula_o_ruc ||
        "",
      direccion_citacion_contraparte:
        (overwrite
          ? demandado.lugar_citacion_o_notificacion || contra.direccion_domicilio
          : prev.direccion_citacion_contraparte) ||
        demandado.lugar_citacion_o_notificacion ||
        contra.direccion_domicilio ||
        "",
      numero_proceso_satje:
        (overwrite ? proc.numero_proceso_satje : prev.numero_proceso_satje) ||
        proc.numero_proceso_satje ||
        "",
      numero_ndd:
        (overwrite ? proc.numero_ndd_fiscalia : prev.numero_ndd) ||
        proc.numero_ndd_fiscalia ||
        "",
      numero_boleta:
        (overwrite ? proc.numero_boleta_o_acto : prev.numero_boleta) ||
        proc.numero_boleta_o_acto ||
        "",
      cuantia: (overwrite ? proc.cuantia_estimada : prev.cuantia) || proc.cuantia_estimada || "",
    }));
  };

  const updateDatos = (patch: Partial<DatosPartesYAbogado>) => {
    setDatos((prev) => {
      const next = { ...prev, ...patch };
      const lawyerData: SavedLawyerInfo = {
        nombre_abogado: next.nombre_abogado || "",
        matricula_abogado: next.matricula_abogado || "",
        casillero_judicial: next.casillero_judicial || "",
        correo_abogado: next.correo_abogado || "",
      };
      try {
        window.localStorage.setItem(LAWYER_STORAGE_KEY, JSON.stringify(lawyerData));
      } catch {
        // Ignorar errores de almacenamiento local
      }
      return next;
    });
  };

  // Auditor de placeholders pendientes en tiempo real sobre el editor
  const livePlaceholders = useMemo(() => {
    if (!editedMarkdown) return [];
    const matches = editedMarkdown.match(/\[COMPLETAR:[^\]]*\]/gi) || [];
    return Array.from(new Set(matches.map((m) => m.trim())));
  }, [editedMarkdown]);

  const hasUnsavedChanges =
    Boolean(activeEscrito) && editedMarkdown !== activeEscrito?.contenido_markdown;

  const handleGenerate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedTipo || generating) return;
    setError(null);
    setGenerating(true);
    try {
      const created = await generarEscritoProcesal(caseId, {
        tipo_escrito: selectedTipo,
        datos_partes_y_abogado: datos,
        instrucciones_adicionales: instrucciones.trim(),
      });
      setEscritos((prev) => [created, ...prev]);
      setActiveEscrito(created);
      setEditedMarkdown(created.contenido_markdown);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error generando escrito.");
    } finally {
      setGenerating(false);
    }
  };

  const handleSaveEdits = async (): Promise<PleadingOut | null> => {
    if (!activeEscrito || saving) return activeEscrito;
    setError(null);
    setSaving(true);
    setSavedBanner(false);
    try {
      const updated = await actualizarEscritoProcesal(caseId, activeEscrito.id, {
        contenido_markdown: editedMarkdown,
      });
      setActiveEscrito(updated);
      setEscritos((prev) => prev.map((x) => (x.id === updated.id ? updated : x)));
      setSavedBanner(true);
      setTimeout(() => setSavedBanner(false), 2200);
      return updated;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error guardando escrito.");
      return null;
    } finally {
      setSaving(false);
    }
  };

  const handleCopyFullText = async () => {
    if (!editedMarkdown) return;
    try {
      await navigator.clipboard.writeText(editedMarkdown);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setError("No se pudo copiar al portapapeles desde el navegador.");
    }
  };

  const handleExport = async () => {
    if (!activeEscrito || exporting) return;
    setError(null);
    setExporting(true);
    try {
      let target = activeEscrito;
      if (hasUnsavedChanges) {
        const saved = await handleSaveEdits();
        if (saved) target = saved;
      }
      await exportarEscritoDocx(caseId, target.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error exportando a Word.");
    } finally {
      setExporting(false);
    }
  };

  const currentTypeInfo = tipos.find((t) => t.tipo_escrito === selectedTipo);

  const trackedFieldValues = [
    datos.nombre_compareciente,
    datos.cedula_compareciente,
    datos.domicilio_compareciente,
    datos.correo_compareciente,
    datos.nombre_contraparte,
    datos.cedula_ruc_contraparte,
    datos.direccion_citacion_contraparte,
    datos.numero_proceso_satje || datos.numero_ndd || datos.numero_boleta,
    datos.cuantia,
    datos.nombre_abogado,
    datos.matricula_abogado,
    datos.casillero_judicial,
    datos.correo_abogado,
  ];
  const filledCount = trackedFieldValues.filter((v) => Boolean(v && v.trim())).length;
  const missingCount = trackedFieldValues.length - filledCount;

  return (
    <div className="space-y-6">
      {dossier && (
        <ConsolidatedDossierPanel
          caseId={caseId}
          initialDossier={dossier}
          onDossierUpdated={(updated) => applyDossierToDatos(updated, true)}
          defaultOpen={false}
        />
      )}

      {/* Generador */}
      <form
        onSubmit={handleGenerate}
        className="space-y-4 rounded-xl border border-slate-200 bg-slate-50/70 p-5"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="flex items-center gap-2 text-base font-semibold text-slate-900">
              <FileSignature className="h-5 w-5 text-blue-600" />
              Generar Escrito Judicial / Fiscal (Capa 9)
            </h3>
            <p className="text-xs text-slate-600">
              Solo muestra formatos procesalmente compatibles con <strong>{materiaId}</strong> y postura <strong>{postura}</strong>. Los datos faltantes quedan marcados con [COMPLETAR: ...].
            </p>
            <div className="mt-1.5 flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800">
                {filledCount} de {trackedFieldValues.length} campos auto-llenados desde documentos y patrocinio
              </span>
              {missingCount > 0 && (
                <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-[11px] font-medium text-amber-800">
                  {missingCount} campo(s) por completar ([COMPLETAR: ...])
                </span>
              )}
            </div>
          </div>
          <button
            type="button"
            onClick={() => setShowDatosOpcionales((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
          >
            {showDatosOpcionales ? (
              <>
                <ChevronUp className="h-3.5 w-3.5" />
                Ocultar Datos del Patrocinio y Partes
              </>
            ) : (
              <>
                <ChevronDown className="h-3.5 w-3.5" />
                Datos del Patrocinio y Partes
              </>
            )}
          </button>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-700">
              Tipo de Escrito Compatible
            </label>
            {loadingTipos ? (
              <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-500">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Cargando formatos compatibles...
              </div>
            ) : (
              <select
                value={selectedTipo}
                onChange={(e) => setSelectedTipo(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-500 focus:outline-none"
              >
                {tipos.map((t) => (
                  <option key={t.tipo_escrito} value={t.tipo_escrito}>
                    {t.nombre} {t.recomendado ? "(Recomendado)" : ""}
                  </option>
                ))}
              </select>
            )}
            {currentTypeInfo && (
              <p className="mt-1 text-[11px] text-slate-600">
                {currentTypeInfo.fundamento_procesal} — {currentTypeInfo.descripcion}
              </p>
            )}
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-700">
              Instrucciones específicas para este escrito (Opcional)
            </label>
            <input
              type="text"
              value={instrucciones}
              onChange={(e) => setInstrucciones(e.target.value)}
              placeholder="Ej. Solicitar devolución inmediata del vehículo retenido o medida cautelar..."
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
            />
          </div>
        </div>

        {/* Formulario colapsable opcional: Datos del Patrocinio y Partes */}
        {showDatosOpcionales && (
          <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-4">
            <div>
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 text-xs font-semibold text-slate-900">
                  <UserCheck className="h-4 w-4 text-emerald-600" />
                  Datos del Abogado Patrocinador
                </span>
                <span className="rounded bg-emerald-50 px-2 py-0.5 text-[10px] font-medium text-emerald-700">
                  Guardado automático en este navegador
                </span>
              </div>
              <div className="grid grid-cols-1 gap-2.5 md:grid-cols-4">
                <input
                  type="text"
                  placeholder="Nombre del Abogado/a"
                  value={datos.nombre_abogado || ""}
                  onChange={(e) => updateDatos({ nombre_abogado: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                />
                <input
                  type="text"
                  placeholder="Matrícula Foro / Colegio"
                  value={datos.matricula_abogado || ""}
                  onChange={(e) => updateDatos({ matricula_abogado: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                />
                <input
                  type="text"
                  placeholder="Casillero Judicial"
                  value={datos.casillero_judicial || ""}
                  onChange={(e) => updateDatos({ casillero_judicial: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                />
                <input
                  type="text"
                  placeholder="Correo de notificaciones"
                  value={datos.correo_abogado || ""}
                  onChange={(e) => updateDatos({ correo_abogado: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                />
              </div>
            </div>

            <div className="border-t border-slate-100 pt-3">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs font-semibold text-slate-900">
                  Identificación de Partes y Proceso
                </p>
                {autoFilledDossier && (
                  <span className="rounded bg-blue-50 px-2 py-0.5 text-[10px] font-medium text-blue-700">
                    Auto-llenado desde adjuntos (Capa 11)
                  </span>
                )}
              </div>
              <div className="grid grid-cols-1 gap-2.5 md:grid-cols-3">
                <input
                  type="text"
                  placeholder="Nombre compareciente / cliente"
                  value={datos.nombre_compareciente || ""}
                  onChange={(e) => updateDatos({ nombre_compareciente: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                />
                <input
                  type="text"
                  placeholder="Cédula / RUC compareciente"
                  value={datos.cedula_compareciente || ""}
                  onChange={(e) => updateDatos({ cedula_compareciente: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                />
                <input
                  type="text"
                  placeholder="Correo compareciente"
                  value={datos.correo_compareciente || ""}
                  onChange={(e) => updateDatos({ correo_compareciente: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                />
                <input
                  type="text"
                  placeholder="Domicilio compareciente"
                  value={datos.domicilio_compareciente || ""}
                  onChange={(e) => updateDatos({ domicilio_compareciente: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                />
                <input
                  type="text"
                  placeholder="Nombre contraparte / demandado / denunciado"
                  value={datos.nombre_contraparte || ""}
                  onChange={(e) => updateDatos({ nombre_contraparte: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                />
                <input
                  type="text"
                  placeholder="Cédula / RUC contraparte"
                  value={datos.cedula_ruc_contraparte || ""}
                  onChange={(e) => updateDatos({ cedula_ruc_contraparte: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                />
                <input
                  type="text"
                  placeholder="Dirección de citación / notificación contraparte"
                  value={datos.direccion_citacion_contraparte || ""}
                  onChange={(e) => updateDatos({ direccion_citacion_contraparte: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                />
                <input
                  type="text"
                  placeholder="N.° Proceso SATJE / NDD Fiscalía"
                  value={datos.numero_proceso_satje || ""}
                  onChange={(e) =>
                    updateDatos({
                      numero_proceso_satje: e.target.value,
                      numero_ndd: e.target.value,
                    })
                  }
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                />
                <input
                  type="text"
                  placeholder="N.° Boleta / Cuantía (ej. USD 5,000)"
                  value={datos.numero_boleta || datos.cuantia || ""}
                  onChange={(e) =>
                    updateDatos({
                      numero_boleta: e.target.value,
                      cuantia: e.target.value,
                    })
                  }
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                />
              </div>
            </div>
          </div>
        )}

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={generating || !selectedTipo || loadingTipos}
            className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {generating ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin text-amber-400" />
                Redactando Escrito Sustentado...
              </>
            ) : (
              <>
                <Sparkles className="h-4 w-4 text-amber-400" />
                Redactar Escrito Sustentado
              </>
            )}
          </button>
        </div>

        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
            <AlertCircle className="h-4 w-4 shrink-0 text-rose-600" />
            <span>{error}</span>
          </div>
        )}
      </form>

      {/* Visor, Auditor de Pendientes y Descarga */}
      {escritos.length > 0 && activeEscrito && (
        <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          {/* Selector de borradores generados y acciones principales */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
            <div className="flex flex-wrap items-center gap-2">
              {escritos.map((esc) => (
                <button
                  key={esc.id}
                  type="button"
                  onClick={() => {
                    setActiveEscrito(esc);
                    setEditedMarkdown(esc.contenido_markdown);
                  }}
                  className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                    activeEscrito.id === esc.id
                      ? "bg-blue-600 text-white"
                      : "border border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                  }`}
                >
                  {esc.titulo}
                </button>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={handleSaveEdits}
                disabled={saving}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50"
              >
                <Save className="h-3.5 w-3.5" />
                {saving
                  ? "Guardando..."
                  : savedBanner
                  ? "¡Guardado!"
                  : hasUnsavedChanges
                  ? "Guardar cambios*"
                  : "Guardar cambios"}
              </button>

              <button
                type="button"
                onClick={handleCopyFullText}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50"
              >
                {copied ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-emerald-600" />
                    ¡Copiado!
                  </>
                ) : (
                  <>
                    <Copy className="h-3.5 w-3.5" />
                    Copiar texto completo
                  </>
                )}
              </button>

              <button
                type="button"
                onClick={handleExport}
                disabled={exporting}
                className="inline-flex items-center gap-1.5 rounded-lg bg-amber-400 px-4 py-2 text-xs font-semibold text-slate-950 shadow-sm hover:bg-amber-300 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {exporting ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Download className="h-3.5 w-3.5" />
                )}
                {exporting ? "Generando Word (.docx)..." : "Descargar Escrito en Word (.docx)"}
              </button>
            </div>
          </div>

          {/* Alerta superior con contador vivo de campos [COMPLETAR: ...] pendientes */}
          {livePlaceholders.length > 0 ? (
            <div className="rounded-lg border border-amber-300 bg-amber-50 p-3.5 text-xs text-amber-950">
              <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 font-semibold">
                <span className="flex items-center gap-1.5">
                  <AlertTriangle className="h-4 w-4 text-amber-600" />
                  Auditor de Pendientes: faltan datos verificados antes de firmar
                </span>
                <span className="rounded-full bg-amber-200 px-2.5 py-0.5 text-[11px] font-bold text-amber-950">
                  {livePlaceholders.length} campo(s) [COMPLETAR]
                </span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {livePlaceholders.map((ph, i) => (
                  <span
                    key={i}
                    className="rounded bg-yellow-200 px-2 py-0.5 font-mono text-[11px] font-semibold"
                  >
                    {ph}
                  </span>
                ))}
              </div>
            </div>
          ) : (
            <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs font-medium text-emerald-900">
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              <span>
                Auditor de Pendientes: 0 campos [COMPLETAR] pendientes. El escrito está listo para firma y descarga.
              </span>
            </div>
          )}

          {/* Blindaje y Auto-correcciones del Abogado del Diablo (Fase 2) */}
          {((activeEscrito.auto_correcciones_abogado_diablo?.length ?? 0) > 0 ||
            (activeEscrito.vulnerabilidades_y_blindaje?.length ?? 0) > 0) && (
            <div className="space-y-2 rounded-lg border border-indigo-200 bg-indigo-50/40 p-3.5 text-xs">
              <p className="font-bold text-indigo-950">
                Auto-auditoría y Blindaje Procesal del Escrito
              </p>
              {activeEscrito.auto_correcciones_abogado_diablo &&
                activeEscrito.auto_correcciones_abogado_diablo.length > 0 && (
                  <ul className="list-disc space-y-0.5 pl-4 text-indigo-900">
                    {activeEscrito.auto_correcciones_abogado_diablo.map((corr, idx) => (
                      <li key={idx}>{corr}</li>
                    ))}
                  </ul>
                )}
              {activeEscrito.vulnerabilidades_y_blindaje &&
                activeEscrito.vulnerabilidades_y_blindaje.length > 0 && (
                  <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                    {activeEscrito.vulnerabilidades_y_blindaje.map((v, idx) => (
                      <div
                        key={idx}
                        className="rounded border border-rose-200 bg-white p-2.5 text-[11px]"
                      >
                        <div className="mb-1 flex items-center justify-between gap-2">
                          <span className="font-semibold text-rose-900">
                            Riesgo detectado
                          </span>
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                              v.gravedad === "ALTA"
                                ? "bg-rose-600 text-white"
                                : "bg-amber-400 text-slate-950"
                            }`}
                          >
                            {v.gravedad}
                          </span>
                        </div>
                        <p className="text-slate-700">{v.ataque_probable_contraparte_o_juez}</p>
                        <p className="mt-1 text-emerald-800">
                          <strong>Blindaje:</strong> {v.como_blindarse_desde_ahora}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
            </div>
          )}

          {/* Editor de texto limpio para ajustar párrafos */}
          <div>
            <div className="mb-1.5 flex items-center justify-between text-[11px] text-slate-500">
              <span>Editor de párrafos en pantalla (los cambios se incluyen en el Word A4)</span>
              <span>Modelo: {activeEscrito.model_used}</span>
            </div>
            <textarea
              rows={22}
              value={editedMarkdown}
              onChange={(e) => setEditedMarkdown(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white p-4 font-serif text-sm leading-relaxed text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/20"
            />
          </div>
        </div>
      )}
    </div>
  );
}
