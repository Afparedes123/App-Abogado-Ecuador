"use client";

import { useEffect, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  Download,
  FileSignature,
  Loader2,
  Save,
  Sparkles,
} from "lucide-react";
import {
  actualizarEscritoProcesal,
  exportarEscritoDocx,
  fetchEscritosCaso,
  fetchTiposEscrito,
  generarEscritoProcesal,
  type DatosPartesYAbogado,
  type PleadingOut,
  type PleadingTypeInfo,
  type PosturaLitigio,
} from "@/lib/api";

interface CasePleadingsGeneratorProps {
  caseId: string;
  materiaId: string;
  postura: PosturaLitigio;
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
  const [instrucciones, setInstrucciones] = useState("");
  const [showDatosOpcionales, setShowDatosOpcionales] = useState(false);

  const [generating, setGenerating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedBanner, setSavedBanner] = useState(false);

  useEffect(() => {
    fetchTiposEscrito(materiaId, postura)
      .then((list) => {
        setTipos(list);
        if (list.length > 0) setSelectedTipo(list[0].tipo_escrito);
      })
      .catch((err) => setError(err.message));

    fetchEscritosCaso(caseId)
      .then((list) => {
        setEscritos(list);
        if (list.length > 0) {
          setActiveEscrito(list[0]);
          setEditedMarkdown(list[0].contenido_markdown);
        }
      })
      .catch(() => {});
  }, [caseId, materiaId, postura]);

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

  const handleSaveEdits = async () => {
    if (!activeEscrito || saving) return;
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
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error guardando escrito.");
    } finally {
      setSaving(false);
    }
  };

  const handleExport = async () => {
    if (!activeEscrito || exporting) return;
    setExporting(true);
    try {
      await exportarEscritoDocx(caseId, activeEscrito.id);
    } finally {
      setExporting(false);
    }
  };

  const currentTypeInfo = tipos.find((t) => t.tipo_escrito === selectedTipo);

  return (
    <div className="space-y-6">
      {/* Generador */}
      <form
        onSubmit={handleGenerate}
        className="space-y-4 rounded-xl border border-slate-200 bg-slate-50/70 p-5"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="flex items-center gap-2 text-base font-semibold text-slate-900">
              <FileSignature className="h-5 w-5 text-blue-600" />
              Motor Generador de Escritos Procesales (Capa 9)
            </h3>
            <p className="text-xs text-slate-600">
              Solo muestra formatos procesalmente compatibles con {materiaId} y postura {postura}. Lo que falte se marca con [COMPLETAR: ...] resaltado en amarillo en el Word A4.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setShowDatosOpcionales((v) => !v)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
          >
            {showDatosOpcionales ? "Ocultar datos de partes/abogado" : "+ Completar datos de partes / abogado"}
          </button>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-700">
              Tipo de Escrito Procesal
            </label>
            <select
              value={selectedTipo}
              onChange={(e) => setSelectedTipo(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
            >
              {tipos.map((t) => (
                <option key={t.tipo_escrito} value={t.tipo_escrito}>
                  {t.nombre} {t.recomendado ? "(Recomendado)" : ""}
                </option>
              ))}
            </select>
            {currentTypeInfo && (
              <p className="mt-1 text-[11px] text-slate-600">
                {currentTypeInfo.fundamento_procesal} — {currentTypeInfo.descripcion}
              </p>
            )}
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-700">
              Instrucciones Adicionales (Opcional)
            </label>
            <input
              type="text"
              value={instrucciones}
              onChange={(e) => setInstrucciones(e.target.value)}
              placeholder="Ej. Enfatizar contradicción de boleta y pedir devolución inmediata del vehículo"
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
            />
          </div>
        </div>

        {showDatosOpcionales && (
          <div className="grid grid-cols-1 gap-3 rounded-lg border border-slate-200 bg-white p-4 md:grid-cols-3">
            <input
              type="text"
              placeholder="Nombre completo compareciente"
              value={datos.nombre_compareciente || ""}
              onChange={(e) => setDatos({ ...datos, nombre_compareciente: e.target.value })}
              className="rounded border border-slate-300 px-2.5 py-1.5 text-xs"
            />
            <input
              type="text"
              placeholder="Cédula / RUC compareciente"
              value={datos.cedula_compareciente || ""}
              onChange={(e) => setDatos({ ...datos, cedula_compareciente: e.target.value })}
              className="rounded border border-slate-300 px-2.5 py-1.5 text-xs"
            />
            <input
              type="text"
              placeholder="N.° Boleta / Proceso SATJE / NDD"
              value={datos.numero_proceso_satje || datos.numero_boleta || ""}
              onChange={(e) =>
                setDatos({
                  ...datos,
                  numero_proceso_satje: e.target.value,
                  numero_boleta: e.target.value,
                  numero_ndd: e.target.value,
                })
              }
              className="rounded border border-slate-300 px-2.5 py-1.5 text-xs"
            />
            <input
              type="text"
              placeholder="Nombre del Abogado Patrocinador"
              value={datos.nombre_abogado || ""}
              onChange={(e) => setDatos({ ...datos, nombre_abogado: e.target.value })}
              className="rounded border border-slate-300 px-2.5 py-1.5 text-xs"
            />
            <input
              type="text"
              placeholder="Matrícula Profesional / Foro"
              value={datos.matricula_abogado || ""}
              onChange={(e) => setDatos({ ...datos, matricula_abogado: e.target.value })}
              className="rounded border border-slate-300 px-2.5 py-1.5 text-xs"
            />
            <input
              type="text"
              placeholder="Casillero Judicial / Correo Abogado"
              value={datos.correo_abogado || ""}
              onChange={(e) => setDatos({ ...datos, correo_abogado: e.target.value })}
              className="rounded border border-slate-300 px-2.5 py-1.5 text-xs"
            />
          </div>
        )}

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={generating || !selectedTipo}
            className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-5 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
          >
            {generating ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Redactando Escrito Forense...
              </>
            ) : (
              <>
                <Sparkles className="h-4 w-4 text-amber-400" />
                Generar Escrito Procesal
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

      {/* Selector de escritos generados + Editor */}
      {escritos.length > 0 && activeEscrito && (
        <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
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
                {saving ? "Guardando..." : savedBanner ? "¡Guardado!" : "Guardar Edición"}
              </button>
              <button
                type="button"
                onClick={handleExport}
                disabled={exporting}
                className="inline-flex items-center gap-1.5 rounded-lg bg-amber-400 px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-amber-300 disabled:opacity-50"
              >
                <Download className="h-3.5 w-3.5" />
                {exporting ? "Generando Word A4..." : "Descargar Escrito (.docx A4)"}
              </button>
            </div>
          </div>

          {activeEscrito.placeholders_pendientes.length > 0 && (
            <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950">
              <div className="mb-1 flex items-center gap-1.5 font-semibold">
                <AlertTriangle className="h-4 w-4 text-amber-600" />
                Campos por completar antes de firmar ({activeEscrito.placeholders_pendientes.length}):
              </div>
              <div className="flex flex-wrap gap-1.5">
                {activeEscrito.placeholders_pendientes.map((ph, i) => (
                  <span key={i} className="rounded bg-yellow-200 px-2 py-0.5 font-mono text-[11px] font-semibold">
                    {ph}
                  </span>
                ))}
              </div>
            </div>
          )}

          <textarea
            rows={20}
            value={editedMarkdown}
            onChange={(e) => setEditedMarkdown(e.target.value)}
            className="w-full rounded-lg border border-slate-300 p-4 font-serif text-sm leading-relaxed text-slate-900 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/20"
          />
        </div>
      )}
    </div>
  );
}
