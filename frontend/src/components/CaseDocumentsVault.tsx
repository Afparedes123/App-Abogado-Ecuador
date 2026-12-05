"use client";

import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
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
  type ConsolidatedDossierData,
  type ContradictionItem,
  type DocumentOut,
  type DocumentoOrigen,
  type DossierCrossExamination,
} from "@/lib/api";

interface CaseDocumentsVaultProps {
  caseId: string | null;
  onEnsureCaseId?: () => Promise<string>;
  onRefreshDiagnosis?: () => Promise<void>;
  refreshingDiagnosis?: boolean;
  compact?: boolean;
}

interface UploadingItem {
  key: string;
  name: string;
  origen: DocumentoOrigen;
  status: "processing" | "queued";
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
  onEnsureCaseId,
  onRefreshDiagnosis,
  refreshingDiagnosis = false,
  compact = false,
}: CaseDocumentsVaultProps) {
  const [docs, setDocs] = useState<DocumentOut[]>([]);
  const [cruce, setCruce] = useState<DossierCrossExamination | null>(null);
  const [dossier, setDossier] = useState<ConsolidatedDossierData | null>(null);

  const [propioCategoria, setPropioCategoria] = useState<CategoriaDocumental>("PRUEBA_DOCUMENTAL");
  const [propioNota, setPropioNota] = useState("");
  const [contraparteCategoria, setContraparteCategoria] = useState<CategoriaDocumental>("BOLETA_O_PARTE");
  const [contraparteNota, setContraparteNota] = useState("");

  const [dragActive, setDragActive] = useState<DocumentoOrigen | null>(null);
  const [uploadingQueue, setUploadingQueue] = useState<UploadingItem[]>([]);
  const [loadingList, setLoadingList] = useState(false);
  const [recomputing, setRecomputing] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const propioInputRef = useRef<HTMLInputElement | null>(null);
  const contraparteInputRef = useRef<HTMLInputElement | null>(null);
  const resolvedCaseIdRef = useRef<string | null>(caseId);
  const skipNextFetchCaseIdRef = useRef<string | null>(null);

  useEffect(() => {
    resolvedCaseIdRef.current = caseId;
    if (!caseId) {
      setDocs([]);
      setCruce(null);
      setDossier(null);
      setLoadingList(false);
      return;
    }
    if (skipNextFetchCaseIdRef.current === caseId) {
      skipNextFetchCaseIdRef.current = null;
      setLoadingList(false);
      return;
    }
    setLoadingList(true);
    fetchDocumentosCaso(caseId)
      .then((res) => {
        setDocs(res.documentos);
        setCruce(res.cruce_expediente);
        setDossier(res.dossier_consolidado ?? null);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Error cargando expediente."))
      .finally(() => setLoadingList(false));
  }, [caseId]);

  const handleFilesForOrigen = async (files: FileList | File[], origen: DocumentoOrigen) => {
    const fileArray = Array.from(files);
    if (fileArray.length === 0) return;

    setError(null);
    const categoria = origen === "PROPIO" ? propioCategoria : contraparteCategoria;
    const nota = origen === "PROPIO" ? propioNota : contraparteNota;

    const batchItems: UploadingItem[] = fileArray.map((f, idx) => ({
      key: `${origen}-${Date.now()}-${idx}-${f.name}`,
      name: f.name,
      origen,
      status: idx === 0 ? "processing" : "queued",
    }));

    setUploadingQueue((prev) => [...prev, ...batchItems]);

    try {
      let targetCaseId = resolvedCaseIdRef.current;
      if (!targetCaseId) {
        if (!onEnsureCaseId) {
          throw new Error("No existe un identificador de caso activo para adjuntar archivos.");
        }
        targetCaseId = await onEnsureCaseId();
        skipNextFetchCaseIdRef.current = targetCaseId;
        resolvedCaseIdRef.current = targetCaseId;
      }

      for (let i = 0; i < fileArray.length; i++) {
        const currentItem = batchItems[i];
        setUploadingQueue((prev) =>
          prev.map((item) =>
            item.key === currentItem.key ? { ...item, status: "processing" } : item
          )
        );
        try {
          const res = await subirDocumentoCaso(targetCaseId, {
            file: fileArray[i],
            origen,
            categoria_documental: categoria,
            nota_abogado: nota,
          });
          setDocs((prev) => [...prev, res.documento]);
          setCruce(res.cruce_expediente);
          if (res.dossier_consolidado !== undefined) {
            setDossier(res.dossier_consolidado);
          }
        } catch (err) {
          setError(
            err instanceof Error
              ? `Error en ${fileArray[i].name}: ${err.message}`
              : `Error subiendo ${fileArray[i].name}.`
          );
        } finally {
          setUploadingQueue((prev) => prev.filter((item) => item.key !== currentItem.key));
        }
      }

      if (origen === "PROPIO") setPropioNota("");
      else setContraparteNota("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error al inicializar bóveda documental.");
      const batchKeys = new Set(batchItems.map((b) => b.key));
      setUploadingQueue((prev) => prev.filter((item) => !batchKeys.has(item.key)));
    }
  };

  const handleDelete = async (docId: string) => {
    const activeId = resolvedCaseIdRef.current;
    if (!activeId) return;
    setError(null);
    setDeletingId(docId);
    try {
      const res = await eliminarDocumentoCaso(activeId, docId);
      setDocs((prev) => prev.filter((d) => d.id !== docId));
      setCruce(res.cruce_expediente);
      if (res.dossier_consolidado !== undefined) {
        setDossier(res.dossier_consolidado);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error eliminando documento.");
    } finally {
      setDeletingId(null);
    }
  };

  const handleRecompute = async () => {
    const activeId = resolvedCaseIdRef.current;
    if (!activeId) return;
    setError(null);
    setRecomputing(true);
    try {
      const res = await recalcularCruceCaso(activeId);
      setCruce(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error recalculando cruce.");
    } finally {
      setRecomputing(false);
    }
  };

  const propioDocs = docs.filter((d) => d.origen === "PROPIO");
  const contraparteDocs = docs.filter((d) => d.origen === "CONTRAPARTE");

  const getContradictionsForDoc = (docName: string): ContradictionItem[] => {
    if (!cruce) return [];
    return cruce.contradicciones_detectadas.filter(
      (c) =>
        c.archivo_contraparte.toLowerCase().includes(docName.toLowerCase()) ||
        docName.toLowerCase().includes(c.archivo_contraparte.toLowerCase())
    );
  };

  const renderColumn = (
    origen: DocumentoOrigen,
    title: string,
    subtitle: string,
    colDocs: DocumentOut[]
  ) => {
    const isPropio = origen === "PROPIO";
    const categoria = isPropio ? propioCategoria : contraparteCategoria;
    const setCategoria = isPropio ? setPropioCategoria : setContraparteCategoria;
    const nota = isPropio ? propioNota : contraparteNota;
    const setNota = isPropio ? setPropioNota : setContraparteNota;
    const inputRef = isPropio ? propioInputRef : contraparteInputRef;
    const colQueue = uploadingQueue.filter((q) => q.origen === origen);
    const isDragging = dragActive === origen;

    return (
      <div
        className={`flex flex-col rounded-xl border p-4 transition ${
          isPropio
            ? "border-emerald-200 bg-white"
            : "border-amber-200 bg-white"
        }`}
      >
        {/* Cabecera columna */}
        <div className="mb-3 flex items-center justify-between gap-2 border-b border-slate-100 pb-2.5">
          <div>
            <div className="flex items-center gap-2">
              <span
                className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                  isPropio
                    ? "bg-emerald-100 text-emerald-800"
                    : "bg-amber-100 text-rose-800"
                }`}
              >
                {origen}
              </span>
              <h4 className="text-sm font-semibold text-slate-900">{title}</h4>
            </div>
            <p className="mt-0.5 text-[11px] text-slate-500">{subtitle}</p>
          </div>
          <span className="rounded-md bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-700">
            {colDocs.length}
          </span>
        </div>

        {/* Selector de categoría y nota breve */}
        <div className="mb-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-[11px] font-medium text-slate-700">
              Categoría documental
            </label>
            <select
              value={categoria}
              onChange={(e) => setCategoria(e.target.value as CategoriaDocumental)}
              className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs focus:border-blue-500 focus:outline-none"
            >
              {CATEGORIES.map((c) => (
                <option key={c.value} value={c.value}>
                  {c.label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-[11px] font-medium text-slate-700">
              Nota opcional breve
            </label>
            <input
              type="text"
              value={nota}
              onChange={(e) => setNota(e.target.value)}
              placeholder={
                isPropio
                  ? "Ej. Factura pagada directo en gasolinera"
                  : "Ej. Boleta sin firma ni testigo"
              }
              className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs focus:border-blue-500 focus:outline-none"
            />
          </div>
        </div>

        {/* Dropzone Arrastrar y Soltar */}
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragActive(origen);
          }}
          onDragLeave={(e) => {
            e.preventDefault();
            setDragActive((curr) => (curr === origen ? null : curr));
          }}
          onDrop={(e) => {
            e.preventDefault();
            setDragActive(null);
            if (e.dataTransfer.files?.length) {
              void handleFilesForOrigen(e.dataTransfer.files, origen);
            }
          }}
          onClick={() => inputRef.current?.click()}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              inputRef.current?.click();
            }
          }}
          className={`mb-3 flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed px-4 py-4 text-center transition ${
            isDragging
              ? isPropio
                ? "border-emerald-500 bg-emerald-50"
                : "border-rose-500 bg-rose-50"
              : isPropio
              ? "border-emerald-200 bg-emerald-50/30 hover:border-emerald-400 hover:bg-emerald-50/60"
              : "border-amber-300 bg-amber-50/30 hover:border-rose-400 hover:bg-amber-50/60"
          }`}
        >
          <input
            ref={inputRef}
            type="file"
            multiple
            accept=".pdf,.docx,.jpg,.jpeg,.png,.webp"
            className="hidden"
            onChange={(e) => {
              if (e.target.files?.length) {
                void handleFilesForOrigen(e.target.files, origen);
                e.target.value = "";
              }
            }}
          />
          <UploadCloud
            className={`mb-1.5 h-5 w-5 ${
              isPropio ? "text-emerald-600" : "text-rose-600"
            }`}
          />
          <p className="text-xs font-medium text-slate-800">
            Arrastra y suelta aquí o haz clic para seleccionar
          </p>
          <p className="mt-0.5 text-[11px] text-slate-500">
            PDF (digital o escaneado), DOCX, JPG o PNG — soporta carga múltiple
          </p>
        </div>

        {/* Estado de carga individual por archivo */}
        {colQueue.length > 0 && (
          <div className="mb-3 space-y-2">
            {colQueue.map((item) => (
              <div
                key={item.key}
                className="flex items-center gap-2.5 rounded-lg border border-blue-200 bg-blue-50/70 px-3 py-2 text-xs text-blue-900"
              >
                <Loader2 className="h-4 w-4 shrink-0 animate-spin text-blue-600" />
                <div className="min-w-0 flex-1">
                  <p className="truncate font-semibold">{item.name}</p>
                  <p className="text-[11px] text-blue-700">
                    {item.status === "processing"
                      ? "Extrayendo texto / OCR multimodal y auditando entidades..."
                      : "En cola para análisis..."}
                  </p>
                </div>
              </div>
            ))}
          </div>
        )}

        {/* Tarjetas compactas de archivos procesados */}
        {colDocs.length === 0 && colQueue.length === 0 ? (
          <p className="rounded-lg bg-slate-50 px-3 py-3 text-center text-[11px] text-slate-500">
            Sin archivos {isPropio ? "propios" : "de contraparte"} cargados aún.
          </p>
        ) : (
          <div className="space-y-2.5">
            {colDocs.map((d) => {
              const docContradictions = isPropio ? [] : getContradictionsForDoc(d.nombre_archivo);
              const adv = d.auditoria_adversaria;
              const hasFindings =
                !isPropio &&
                (docContradictions.length > 0 ||
                  Boolean(adv?.observaciones_clave) ||
                  (adv?.afirmaciones_sin_respaldo.length || 0) > 0 ||
                  (adv?.vicios_forma_o_motivacion.length || 0) > 0 ||
                  (adv?.plazos_vencidos_o_caducidad.length || 0) > 0 ||
                  (adv?.contradicciones_internas.length || 0) > 0);

              return (
                <div
                  key={d.id}
                  className="space-y-2 rounded-lg border border-slate-200 bg-slate-50/60 p-3 text-xs"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span
                          className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                            isPropio
                              ? "bg-emerald-100 text-emerald-800"
                              : "bg-rose-100 text-rose-800"
                          }`}
                        >
                          {d.origen}
                        </span>
                        <span className="rounded bg-white px-1.5 py-0.5 text-[10px] font-medium text-slate-700 border border-slate-200">
                          {d.categoria_documental}
                        </span>
                        <span className="text-[10px] text-slate-400">
                          {d.metodo_extraccion}
                        </span>
                      </div>
                      <h5 className="mt-1 truncate font-semibold text-slate-900">
                        {d.nombre_archivo}
                      </h5>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleDelete(d.id)}
                      disabled={deletingId === d.id}
                      className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-40"
                      title="Eliminar documento"
                    >
                      {deletingId === d.id ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Trash2 className="h-3.5 w-3.5" />
                      )}
                    </button>
                  </div>

                  <p className="text-[11px] leading-relaxed text-slate-700">
                    {d.resumen_probatorio}
                  </p>

                  {/* Entidades extraídas automáticamente */}
                  {(d.entidades_extraidas.fechas_exactas.length > 0 ||
                    d.entidades_extraidas.montos.length > 0 ||
                    d.entidades_extraidas.cedulas_ruc.length > 0 ||
                    d.entidades_extraidas.numeros_juicio_satje.length > 0 ||
                    d.entidades_extraidas.noticias_del_delito.length > 0 ||
                    d.entidades_extraidas.numeros_boleta.length > 0 ||
                    d.entidades_extraidas.placas.length > 0) && (
                    <div className="flex flex-wrap gap-1 pt-0.5">
                      {d.entidades_extraidas.fechas_exactas.slice(0, 3).map((f, i) => (
                        <span
                          key={`f-${i}`}
                          className="rounded bg-blue-50 px-1.5 py-0.5 text-[10px] font-medium text-blue-800"
                        >
                          Fecha: {f}
                        </span>
                      ))}
                      {d.entidades_extraidas.montos.slice(0, 3).map((m, i) => (
                        <span
                          key={`m-${i}`}
                          className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium text-amber-800"
                        >
                          Monto: {m}
                        </span>
                      ))}
                      {d.entidades_extraidas.cedulas_ruc.slice(0, 2).map((c, i) => (
                        <span
                          key={`c-${i}`}
                          className="rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-medium text-indigo-800"
                        >
                          ID/RUC: {c}
                        </span>
                      ))}
                      {d.entidades_extraidas.numeros_juicio_satje.slice(0, 2).map((j, i) => (
                        <span
                          key={`j-${i}`}
                          className="rounded bg-slate-200 px-1.5 py-0.5 text-[10px] font-medium text-slate-800"
                        >
                          SATJE: {j}
                        </span>
                      ))}
                      {d.entidades_extraidas.noticias_del_delito.slice(0, 2).map((n, i) => (
                        <span
                          key={`n-${i}`}
                          className="rounded bg-slate-200 px-1.5 py-0.5 text-[10px] font-medium text-slate-800"
                        >
                          NDD: {n}
                        </span>
                      ))}
                      {d.entidades_extraidas.numeros_boleta.slice(0, 2).map((b, i) => (
                        <span
                          key={`b-${i}`}
                          className="rounded bg-slate-200 px-1.5 py-0.5 text-[10px] font-medium text-slate-800"
                        >
                          Boleta: {b}
                        </span>
                      ))}
                      {d.entidades_extraidas.placas.slice(0, 2).map((p, i) => (
                        <span
                          key={`p-${i}`}
                          className="rounded bg-slate-200 px-1.5 py-0.5 text-[10px] font-medium text-slate-800"
                        >
                          Placa: {p}
                        </span>
                      ))}
                    </div>
                  )}

                  {/* Panel desplegable de Vulnerabilidades y Contradicciones para CONTRAPARTE */}
                  {!isPropio && (
                    <details
                      open={docContradictions.length > 0}
                      className="rounded-lg border border-rose-200 bg-rose-50/60 text-[11px] text-rose-950"
                    >
                      <summary className="flex cursor-pointer items-center justify-between gap-2 px-2.5 py-2 font-semibold select-none">
                        <span className="flex items-center gap-1.5">
                          <ShieldAlert className="h-3.5 w-3.5 text-rose-600" />
                          Vulnerabilidades y Contradicciones Detectadas
                        </span>
                        <span className="flex items-center gap-1 text-[10px]">
                          {docContradictions.length > 0 && (
                            <span className="rounded bg-rose-600 px-1.5 py-0.5 font-bold text-white">
                              {docContradictions.length} cruce(s)
                            </span>
                          )}
                          <ChevronDown className="h-3.5 w-3.5 text-rose-700" />
                        </span>
                      </summary>
                      <div className="space-y-2 border-t border-rose-200/80 px-2.5 py-2">
                        {!hasFindings && (
                          <p className="text-slate-600">
                            No se detectaron contradicciones críticas automáticas todavía para esta pieza.
                          </p>
                        )}
                        {adv?.observaciones_clave && (
                          <p className="font-medium text-rose-900">{adv.observaciones_clave}</p>
                        )}
                        {adv && adv.vicios_forma_o_motivacion.length > 0 && (
                          <div>
                            <p className="font-semibold text-rose-800">Vicios de forma / motivación:</p>
                            <ul className="list-disc pl-4 space-y-0.5">
                              {adv.vicios_forma_o_motivacion.map((v, i) => (
                                <li key={i}>{v}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                        {adv && adv.afirmaciones_sin_respaldo.length > 0 && (
                          <div>
                            <p className="font-semibold text-rose-800">Afirmaciones sin respaldo:</p>
                            <ul className="list-disc pl-4 space-y-0.5">
                              {adv.afirmaciones_sin_respaldo.map((a, i) => (
                                <li key={i}>{a}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                        {adv && adv.plazos_vencidos_o_caducidad.length > 0 && (
                          <div>
                            <p className="font-semibold text-rose-800">Plazos / caducidad:</p>
                            <ul className="list-disc pl-4 space-y-0.5">
                              {adv.plazos_vencidos_o_caducidad.map((p, i) => (
                                <li key={i}>{p}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                        {adv && adv.contradicciones_internas.length > 0 && (
                          <div>
                            <p className="font-semibold text-rose-800">Contradicciones internas:</p>
                            <ul className="list-disc pl-4 space-y-0.5">
                              {adv.contradicciones_internas.map((ci, i) => (
                                <li key={i}>{ci}</li>
                              ))}
                            </ul>
                          </div>
                        )}
                        {docContradictions.map((c, idx) => (
                          <div
                            key={idx}
                            className="rounded border border-amber-300 bg-white p-2 space-y-0.5 text-[11px]"
                          >
                            <p className="font-semibold text-rose-700">
                              Vs. {c.archivo_propio_o_relato} ({c.fecha_o_parrafo_referencia})
                            </p>
                            <p className="text-slate-700">
                              <strong>Contraparte:</strong> {c.afirmacion_contraparte}
                            </p>
                            <p className="text-slate-700">
                              <strong>Prueba propia:</strong> {c.dato_verificado_propio}
                            </p>
                            <p className="text-blue-800">
                              <strong>Impacto:</strong> {c.impacto_juridico}
                            </p>
                          </div>
                        ))}
                      </div>
                    </details>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    );
  };

  return (
    <div className={`space-y-4 rounded-xl border border-slate-200 bg-slate-50/70 ${compact ? "p-4" : "p-5"}`}>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-3">
        <div>
          <h3 className="flex items-center gap-2 text-base font-semibold text-slate-900">
            <FolderLock className="h-5 w-5 text-blue-600" />
            Bóveda Documental y Análisis Contradictorio (Capa 8)
          </h3>
          <p className="text-xs text-slate-600">
            Suba PDF (digitales o escaneados), DOCX e imágenes. El análisis extrae entidades clave, detecta contradicciones y alimenta Diagnóstico, Estrategia y Escritos.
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

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
          <AlertCircle className="h-4 w-4 shrink-0 text-rose-600" />
          <span>{error}</span>
        </div>
      )}

      {loadingList ? (
        <div className="flex items-center gap-2 py-4 text-xs text-slate-500">
          <Loader2 className="h-4 w-4 animate-spin" />
          Cargando documentos de la bóveda...
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {renderColumn(
            "PROPIO",
            "Mis Documentos / Pruebas",
            "Facturas, actas, contratos, habilitantes, cédulas y respaldos propios",
            propioDocs
          )}
          {renderColumn(
            "CONTRAPARTE",
            "Documentos de la Contraparte",
            "Demanda recibida, boleta de citación, parte policial o resolución administrativa",
            contraparteDocs
          )}
        </div>
      )}

      {/* Matriz Contradictoria Global del Expediente */}
      {cruce &&
        (cruce.contradicciones_detectadas.length > 0 ||
          cruce.vicios_formales_competencia_caducidad_motivacion.length > 0 ||
          cruce.hechos_admitidos_o_no_controvertidos.length > 0) && (
          <div className="space-y-3 rounded-lg border border-amber-300 bg-amber-50/70 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="flex items-center gap-1.5 text-sm font-semibold text-amber-950">
                <ShieldAlert className="h-4 w-4 text-amber-700" />
                Matriz Contradictoria del Expediente
              </h4>
              <span className="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-0.5 text-[11px] font-semibold text-amber-900 border border-amber-200">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                {cruce.contradicciones_detectadas.length} contradicción(es)
              </span>
            </div>
            {cruce.sintesis_estrategica_expediente && (
              <p className="text-xs leading-relaxed text-amber-950">
                {cruce.sintesis_estrategica_expediente}
              </p>
            )}

            {cruce.contradicciones_detectadas.map((c, idx) => (
              <div
                key={idx}
                className="space-y-1 rounded border border-amber-200 bg-white p-3 text-xs"
              >
                <div className="flex items-center gap-1.5 font-semibold text-rose-700">
                  <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                  <span>
                    {c.archivo_contraparte} vs. {c.archivo_propio_o_relato} ({c.fecha_o_parrafo_referencia})
                  </span>
                </div>
                <p className="text-slate-700">
                  <strong>Contraparte afirma:</strong> {c.afirmacion_contraparte}
                </p>
                <p className="text-slate-700">
                  <strong>Prueba propia:</strong> {c.dato_verificado_propio}
                </p>
                <p className="text-blue-800">
                  <strong>Impacto jurídico:</strong> {c.impacto_juridico}
                </p>
              </div>
            ))}

            {cruce.vicios_formales_competencia_caducidad_motivacion.length > 0 && (
              <div className="rounded border border-amber-200 bg-white p-3 text-xs">
                <p className="mb-1 font-semibold text-slate-900">
                  Vicios formales / caducidad / motivación detectados:
                </p>
                <ul className="list-disc pl-4 space-y-0.5 text-slate-700">
                  {cruce.vicios_formales_competencia_caducidad_motivacion.map((v, i) => (
                    <li key={i}>{v}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

      {/* Ficha Consolidada Auto-Llenada y Análisis Técnico-Forense (Capa 11) */}
      {dossier && docs.length > 0 && (
        <details className="rounded-lg border border-blue-200 bg-blue-50/40 p-4 text-xs text-slate-800">
          <summary className="flex cursor-pointer flex-wrap items-center justify-between gap-2 font-semibold text-blue-950 select-none">
            <span className="flex items-center gap-1.5">
              <FileSearch className="h-4 w-4 text-blue-600" />
              Ficha Consolidada Auto-Llenada y Análisis Técnico-Forense (Capa 11)
            </span>
            <span className="inline-flex items-center gap-1 text-[11px] font-medium text-blue-700">
              {dossier.catalogo_pruebas_y_anexos.length} anexo(s) · {dossier.linea_tiempo_eventos.length} evento(s)
              <ChevronDown className="h-3.5 w-3.5" />
            </span>
          </summary>

          <div className="mt-3 space-y-3 border-t border-blue-200/70 pt-3">
            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
              <div className="rounded border border-slate-200 bg-white p-2.5 space-y-1">
                <p className="font-semibold text-slate-900">Accionante / Compareciente</p>
                <p><strong>Nombre:</strong> {dossier.datos_accionante_o_actor.nombres_completos || "No consta"}</p>
                <p><strong>Cédula/RUC:</strong> {dossier.datos_accionante_o_actor.cedula_o_ruc || "No consta"}</p>
                <p><strong>Domicilio:</strong> {dossier.datos_accionante_o_actor.direccion_domicilio || "No consta"}</p>
              </div>
              <div className="rounded border border-slate-200 bg-white p-2.5 space-y-1">
                <p className="font-semibold text-slate-900">Accionado / Contraparte</p>
                <p><strong>Nombre:</strong> {dossier.datos_accionado_o_demandado.nombres_completos || "No consta"}</p>
                <p><strong>Cédula/RUC:</strong> {dossier.datos_accionado_o_demandado.cedula_o_ruc || "No consta"}</p>
                <p><strong>Citación:</strong> {dossier.datos_accionado_o_demandado.lugar_citacion_o_notificacion || dossier.datos_accionado_o_demandado.direccion_domicilio || "No consta"}</p>
              </div>
              <div className="rounded border border-slate-200 bg-white p-2.5 space-y-1">
                <p className="font-semibold text-slate-900">Datos del Proceso</p>
                <p><strong>SATJE / NDD / Boleta:</strong> {dossier.datos_proceso.numero_proceso_satje || dossier.datos_proceso.numero_ndd_fiscalia || dossier.datos_proceso.numero_boleta_o_acto || "No consta"}</p>
                <p><strong>Autoridad:</strong> {dossier.datos_proceso.unidad_judicial_o_fiscalia || "No consta"}</p>
                <p><strong>Cuantía:</strong> {dossier.datos_proceso.cuantia_estimada || "No consta"}</p>
              </div>
            </div>

            {dossier.analisis_tecnico_documental.fortalezas_probatorias.length > 0 && (
              <div className="rounded border border-emerald-200 bg-white p-2.5">
                <p className="mb-1 font-semibold text-emerald-900">Fortalezas probatorias</p>
                <ul className="list-disc pl-4 space-y-0.5">
                  {dossier.analisis_tecnico_documental.fortalezas_probatorias.map((f, i) => (
                    <li key={i}>{f}</li>
                  ))}
                </ul>
              </div>
            )}

            {dossier.analisis_tecnico_documental.debilidades_y_riesgos_detectados.length > 0 && (
              <div className="rounded border border-amber-200 bg-white p-2.5">
                <p className="mb-1 font-semibold text-amber-900">Debilidades y riesgos a subsanar</p>
                <ul className="list-disc pl-4 space-y-0.5">
                  {dossier.analisis_tecnico_documental.debilidades_y_riesgos_detectados.map((d, i) => (
                    <li key={i}>{d}</li>
                  ))}
                </ul>
              </div>
            )}

            {dossier.analisis_tecnico_documental.vicios_y_contradicciones_contraparte.length > 0 && (
              <div className="rounded border border-rose-200 bg-white p-2.5">
                <p className="mb-1 font-semibold text-rose-900">Vicios y contradicciones detectados en contraparte</p>
                <ul className="list-disc pl-4 space-y-0.5">
                  {dossier.analisis_tecnico_documental.vicios_y_contradicciones_contraparte.map((v, i) => (
                    <li key={i}>{v}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </details>
      )}
    </div>
  );
}
