"use client";

import { useEffect, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  FileSearch,
  FolderLock,
  Loader2,
  RefreshCw,
  ShieldAlert,
  Trash2,
  UploadCloud,
} from "lucide-react";
import {
  eliminarDocumentoCaso,
  fetchDocumentosCaso,
  recalcularCruceCaso,
  subirDocumentoCaso,
  type CategoriaDocumental,
  type DocumentOut,
  type DocumentoOrigen,
  type DossierCrossExamination,
} from "@/lib/api";

interface CaseDocumentsVaultProps {
  caseId: string;
  onRefreshDiagnosis?: () => Promise<void>;
  refreshingDiagnosis?: boolean;
}

const CATEGORIES: Array<{ value: CategoriaDocumental; label: string }> = [
  { value: "PRUEBA_DOCUMENTAL", label: "Prueba Documental" },
  { value: "BOLETA_O_PARTE", label: "Boleta o Parte Policial" },
  { value: "DEMANDA_RECIBIDA", label: "Demanda Recibida" },
  { value: "CONTESTACION", label: "Contestación" },
  { value: "ACTO_ADMINISTRATIVO", label: "Acto Administrativo" },
  { value: "CONTRATO_O_ESCRITURA", label: "Contrato o Escritura" },
  { value: "CEDULA_O_HABILITANTE", label: "Cédula o Habilitante" },
  { value: "PROVIDENCIA_O_IMPULSO", label: "Providencia o Impulso" },
  { value: "OTRO", label: "Otro" },
];

export function CaseDocumentsVault({
  caseId,
  onRefreshDiagnosis,
  refreshingDiagnosis = false,
}: CaseDocumentsVaultProps) {
  const [docs, setDocs] = useState<DocumentOut[]>([]);
  const [cruce, setCruce] = useState<DossierCrossExamination | null>(null);
  const [origen, setOrigen] = useState<DocumentoOrigen>("PROPIO");
  const [categoria, setCategoria] = useState<CategoriaDocumental>("PRUEBA_DOCUMENTAL");
  const [nota, setNota] = useState("");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);

  const [loadingList, setLoadingList] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [recomputing, setRecomputing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoadingList(true);
    fetchDocumentosCaso(caseId)
      .then((res) => {
        setDocs(res.documentos);
        setCruce(res.cruce_expediente);
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoadingList(false));
  }, [caseId]);

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedFile || uploading) return;
    setError(null);
    setUploading(true);
    try {
      const res = await subirDocumentoCaso(caseId, {
        file: selectedFile,
        origen,
        categoria_documental: categoria,
        nota_abogado: nota,
      });
      setDocs((prev) => [...prev, res.documento]);
      setCruce(res.cruce_expediente);
      setSelectedFile(null);
      setNota("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error subiendo documento.");
    } finally {
      setUploading(false);
    }
  };

  const handleDelete = async (docId: string) => {
    setError(null);
    try {
      const res = await eliminarDocumentoCaso(caseId, docId);
      setDocs((prev) => prev.filter((d) => d.id !== docId));
      setCruce(res.cruce_expediente);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error eliminando documento.");
    }
  };

  const handleRecompute = async () => {
    setError(null);
    setRecomputing(true);
    try {
      const res = await recalcularCruceCaso(caseId);
      setCruce(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error recalculando cruce.");
    } finally {
      setRecomputing(false);
    }
  };

  return (
    <div className="space-y-5 rounded-xl border border-slate-200 bg-slate-50/70 p-5">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-3">
        <div>
          <h3 className="flex items-center gap-2 text-base font-semibold text-slate-900">
            <FolderLock className="h-5 w-5 text-blue-600" />
            Bóveda Documental y Análisis Contradictorio (Capa 8)
          </h3>
          <p className="text-xs text-slate-600">
            Suba PDF digitales o escaneados, DOCX e imágenes (JPG/PNG). El sistema extrae entidades, audita piezas de la contraparte y alimenta Diagnóstico y Estrategia.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          {docs.length > 0 && (
            <button
              type="button"
              onClick={handleRecompute}
              disabled={recomputing}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${recomputing ? "animate-spin" : ""}`} />
              Recalcular Cruce
            </button>
          )}
          {onRefreshDiagnosis && docs.length > 0 && (
            <button
              type="button"
              onClick={onRefreshDiagnosis}
              disabled={refreshingDiagnosis}
              className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {refreshingDiagnosis ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <FileSearch className="h-3.5 w-3.5" />
              )}
              Re-diagnosticar con Expediente
            </button>
          )}
        </div>
      </div>

      {/* Formulario de carga */}
      <form onSubmit={handleUpload} className="grid grid-cols-1 gap-3 rounded-lg border border-slate-200 bg-white p-4 md:grid-cols-4">
        <div>
          <label className="mb-1 block text-xs font-medium text-slate-700">Procedencia</label>
          <div className="grid grid-cols-2 gap-1.5">
            {(["PROPIO", "CONTRAPARTE"] as DocumentoOrigen[]).map((o) => (
              <button
                key={o}
                type="button"
                onClick={() => setOrigen(o)}
                className={`rounded-lg border px-2 py-1.5 text-xs font-semibold transition ${
                  origen === o
                    ? o === "PROPIO"
                      ? "border-emerald-600 bg-emerald-50 text-emerald-800"
                      : "border-rose-600 bg-rose-50 text-rose-800"
                    : "border-slate-200 bg-white text-slate-600"
                }`}
              >
                {o}
              </button>
            ))}
          </div>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-700">Categoría</label>
          <select
            value={categoria}
            onChange={(e) => setCategoria(e.target.value as CategoriaDocumental)}
            className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs focus:border-blue-500 focus:outline-none"
          >
            {CATEGORIES.map((c) => (
              <option key={c.value} value={c.value}>
                {c.label}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-700">
            Archivo (.pdf, .docx, .jpg, .png)
          </label>
          <input
            type="file"
            accept=".pdf,.docx,.jpg,.jpeg,.png,.webp"
            onChange={(e) => setSelectedFile(e.target.files?.[0] || null)}
            className="w-full text-xs text-slate-600 file:mr-2 file:rounded file:border-0 file:bg-blue-50 file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-blue-700"
          />
        </div>

        <div className="flex flex-col justify-end">
          <button
            type="submit"
            disabled={!selectedFile || uploading}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-blue-700 disabled:opacity-50"
          >
            {uploading ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Procesando OCR/Análisis...
              </>
            ) : (
              <>
                <UploadCloud className="h-3.5 w-3.5" />
                Subir y Analizar
              </>
            )}
          </button>
        </div>

        <div className="md:col-span-4">
          <input
            type="text"
            value={nota}
            onChange={(e) => setNota(e.target.value)}
            placeholder="Nota opcional del abogado (ej. 'Factura pagada directamente en gasolinera' o 'Boleta impugnada sin firma')"
            className="w-full rounded-lg border border-slate-200 px-3 py-1.5 text-xs focus:border-blue-500 focus:outline-none"
          />
        </div>
      </form>

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
          <AlertCircle className="h-4 w-4 shrink-0 text-rose-600" />
          <span>{error}</span>
        </div>
      )}

      {/* Lista de documentos */}
      {loadingList ? (
        <p className="text-xs text-slate-500">Cargando documentos de la bóveda...</p>
      ) : docs.length === 0 ? (
        <p className="text-xs text-slate-500">
          No hay documentos cargados aún. Sube archivos propios o de la contraparte para activar el análisis contradictorio automático.
        </p>
      ) : (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {docs.map((d) => (
            <div key={d.id} className="rounded-lg border border-slate-200 bg-white p-3.5 text-xs space-y-2">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span
                      className={`rounded px-2 py-0.5 text-[10px] font-bold ${
                        d.origen === "PROPIO"
                          ? "bg-emerald-100 text-emerald-800"
                          : "bg-rose-100 text-rose-800"
                      }`}
                    >
                      {d.origen}
                    </span>
                    <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-700">
                      {d.categoria_documental}
                    </span>
                    <span className="text-[10px] text-slate-400">{d.metodo_extraccion}</span>
                  </div>
                  <h4 className="mt-1 font-semibold text-slate-900">{d.nombre_archivo}</h4>
                </div>
                <button
                  type="button"
                  onClick={() => handleDelete(d.id)}
                  className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                  title="Eliminar documento"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>

              <p className="text-slate-700">{d.resumen_probatorio}</p>

              {(d.entidades_extraidas.fechas_exactas.length > 0 ||
                d.entidades_extraidas.montos.length > 0 ||
                d.entidades_extraidas.cedulas_ruc.length > 0 ||
                d.entidades_extraidas.numeros_boleta.length > 0) && (
                <div className="flex flex-wrap gap-1 pt-1">
                  {d.entidades_extraidas.fechas_exactas.map((f, i) => (
                    <span key={`f-${i}`} className="rounded bg-blue-50 px-1.5 py-0.5 text-[10px] text-blue-800">
                      Fecha: {f}
                    </span>
                  ))}
                  {d.entidades_extraidas.montos.map((m, i) => (
                    <span key={`m-${i}`} className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] text-amber-800">
                      Monto: {m}
                    </span>
                  ))}
                  {d.entidades_extraidas.numeros_boleta.map((b, i) => (
                    <span key={`b-${i}`} className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-800">
                      Boleta: {b}
                    </span>
                  ))}
                </div>
              )}

              {d.auditoria_adversaria && (
                <div className="rounded border border-rose-200 bg-rose-50/50 p-2 text-[11px] text-rose-900">
                  <strong>Auditoría Adversaria:</strong> {d.auditoria_adversaria.observaciones_clave}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {/* Matriz Contradictoria */}
      {cruce && (cruce.contradicciones_detectadas.length > 0 || cruce.vicios_formales_competencia_caducidad_motivacion.length > 0) && (
        <div className="space-y-3 rounded-lg border border-amber-300 bg-amber-50/60 p-4">
          <h4 className="flex items-center gap-1.5 text-sm font-semibold text-amber-950">
            <ShieldAlert className="h-4 w-4 text-amber-700" />
            Matriz Contradictoria del Expediente
          </h4>
          <p className="text-xs text-amber-900">{cruce.sintesis_estrategica_expediente}</p>

          {cruce.contradicciones_detectadas.map((c, idx) => (
            <div key={idx} className="rounded border border-amber-200 bg-white p-3 text-xs space-y-1">
              <div className="flex items-center gap-1.5 font-semibold text-rose-700">
                <AlertTriangle className="h-3.5 w-3.5" />
                <span>
                  {c.archivo_contraparte} vs. {c.archivo_propio_o_relato} ({c.fecha_o_parrafo_referencia})
                </span>
              </div>
              <p className="text-slate-700"><strong>Contraparte afirma:</strong> {c.afirmacion_contraparte}</p>
              <p className="text-slate-700"><strong>Prueba propia:</strong> {c.dato_verificado_propio}</p>
              <p className="text-blue-800"><strong>Impacto jurídico:</strong> {c.impacto_juridico}</p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
