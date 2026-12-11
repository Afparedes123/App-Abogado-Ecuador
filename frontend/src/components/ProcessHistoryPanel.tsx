"use client";

import { useState } from "react";
import {
  CheckCircle2,
  FilePlus2,
  FileText,
  FolderOpen,
  History,
  Loader2,
  Scale,
  Search,
  Trash2,
  X,
} from "lucide-react";
import type { CaseEtapa, CaseHistoryItem } from "@/lib/api";

interface ProcessHistoryPanelProps {
  items: CaseHistoryItem[];
  activeCaseId: string | null;
  matterName?: string;
  loading: boolean;
  openingCaseId: string | null;
  deletingCaseId: string | null;
  clearingAll: boolean;
  filterQuery: string;
  onFilterChange: (q: string) => void;
  onSelectCase: (caseId: string) => void;
  onNewCase: () => void;
  onDeleteCase: (caseId: string) => void;
  onClearAll: () => void;
  onClose?: () => void;
}

const ETAPA_META: Record<CaseEtapa, { label: string; className: string }> = {
  CON_ESTRATEGIA: {
    label: "Con Estrategia",
    className: "border-emerald-200 bg-emerald-50 text-emerald-800",
  },
  DIAGNOSTICADO: {
    label: "Diagnosticado",
    className: "border-blue-200 bg-blue-50 text-blue-800",
  },
  BORRADOR: {
    label: "Borrador / Expediente",
    className: "border-amber-200 bg-amber-50 text-amber-900",
  },
};

function formatDateTime(iso: string): string {
  if (!iso) return "";
  try {
    const dt = new Date(iso);
    if (Number.isNaN(dt.getTime())) return "";
    return dt.toLocaleString("es-EC", {
      day: "2-digit",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "";
  }
}

export function ProcessHistoryPanel({
  items,
  activeCaseId,
  matterName,
  loading,
  openingCaseId,
  deletingCaseId,
  clearingAll,
  filterQuery,
  onFilterChange,
  onSelectCase,
  onNewCase,
  onDeleteCase,
  onClearAll,
  onClose,
}: ProcessHistoryPanelProps) {
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [confirmClearAll, setConfirmClearAll] = useState(false);

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3.5">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-slate-900 text-amber-400">
            <History className="h-4.5 w-4.5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-bold text-slate-900 sm:text-base">
                {matterName
                  ? `Historial de Procesos — ${matterName}`
                  : "Historial de Procesos"}
              </h2>
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-semibold text-slate-700">
                {items.length} {items.length === 1 ? "proceso" : "procesos"}
              </span>
              {loading && <Loader2 className="h-3.5 w-3.5 animate-spin text-blue-600" />}
            </div>
            <p className="text-xs text-slate-500">
              {matterName
                ? `Casos desarrollados exclusivamente en ${matterName}. Inicia un nuevo caso sin borrar los anteriores, reabre un expediente o elimina de forma individual o total.`
                : "Inicia un nuevo caso sin perder los anteriores, reabre cualquier expediente o limpia registros de forma individual o total."}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={onNewCase}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-slate-800"
          >
            <FilePlus2 className="h-3.5 w-3.5 text-amber-400" />
            Nuevo Caso
          </button>

          {items.length > 0 && !confirmClearAll && (
            <button
              type="button"
              onClick={() => {
                setConfirmDeleteId(null);
                setConfirmClearAll(true);
              }}
              disabled={clearingAll}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-700 transition hover:bg-rose-100 disabled:opacity-50"
            >
              <Trash2 className="h-3.5 w-3.5" />
              {matterName ? `Borrar historial de ${matterName}` : "Borrar todo el historial"}
            </button>
          )}

          {confirmClearAll && (
            <div className="flex items-center gap-1.5 rounded-lg border border-rose-300 bg-rose-50 px-2.5 py-1 text-xs">
              <span className="font-semibold text-rose-900">
                {matterName
                  ? `¿Borrar los ${items.length} de ${matterName}?`
                  : `¿Eliminar todos (${items.length})?`}
              </span>
              <button
                type="button"
                disabled={clearingAll}
                onClick={() => {
                  setConfirmClearAll(false);
                  onClearAll();
                }}
                className="rounded bg-rose-600 px-2 py-0.5 font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
              >
                {clearingAll ? "Borrando..." : "Confirmar"}
              </button>
              <button
                type="button"
                disabled={clearingAll}
                onClick={() => setConfirmClearAll(false)}
                className="rounded border border-slate-300 bg-white px-2 py-0.5 font-medium text-slate-700 hover:bg-slate-100"
              >
                Cancelar
              </button>
            </div>
          )}

          {onClose && (
            <button
              type="button"
              onClick={onClose}
              title="Ocultar historial"
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-100"
            >
              <X className="h-3.5 w-3.5" />
              Ocultar
            </button>
          )}
        </div>
      </div>

      {/* Buscador interno */}
      <div className="mt-3 flex items-center gap-2">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-slate-400" />
          <input
            type="text"
            value={filterQuery}
            onChange={(e) => onFilterChange(e.target.value)}
            placeholder={
              matterName
                ? `Buscar en ${matterName} por asunto, cantón, partes o N.° SATJE...`
                : "Buscar en el historial por asunto, materia, cantón, partes o N.° SATJE..."
            }
            className="w-full rounded-xl border border-slate-200 bg-slate-50 py-2 pl-9 pr-8 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:bg-white focus:outline-none"
          />
          {filterQuery && (
            <button
              type="button"
              onClick={() => onFilterChange("")}
              title="Limpiar búsqueda"
              className="absolute right-2.5 top-2 rounded p-0.5 text-slate-400 hover:text-slate-700"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Listado de procesos */}
      {items.length === 0 ? (
        <div className="mt-4 rounded-xl border border-dashed border-slate-200 bg-slate-50 p-6 text-center text-xs text-slate-500">
          {filterQuery.trim()
            ? "No se encontraron procesos que coincidan con tu búsqueda."
            : matterName
            ? `Aún no hay casos guardados en ${matterName}. Al ingresar un caso nuevo, subir documentos o diagnosticar en esta materia, aparecerá aquí automáticamente.`
            : "Aún no hay procesos guardados en el historial. Al subir documentos, diagnosticar un caso o guardar un borrador al iniciar uno nuevo, aparecerá aquí automáticamente."}
        </div>
      ) : (
        <div className={`mt-4 grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3 ${onClose ? "max-h-[380px] overflow-y-auto pr-1" : ""}`}>
          {items.map((item) => {
            const isActive = activeCaseId === item.case_id;
            const isOpening = openingCaseId === item.case_id;
            const isDeleting = deletingCaseId === item.case_id;
            const isConfirming = confirmDeleteId === item.case_id;
            const etapa = ETAPA_META[item.etapa_actual] || ETAPA_META.BORRADOR;
            const formattedDate = formatDateTime(item.updated_at || item.created_at);

            return (
              <div
                key={item.case_id}
                role="button"
                tabIndex={0}
                onClick={() => {
                  if (!isConfirming && !isDeleting && !isOpening) {
                    onSelectCase(item.case_id);
                  }
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !isConfirming && !isDeleting && !isOpening) {
                    onSelectCase(item.case_id);
                  }
                }}
                className={`group relative flex flex-col justify-between rounded-xl border p-3.5 text-left transition ${
                  isActive
                    ? "border-blue-500 bg-blue-50/60 ring-1 ring-blue-500/30"
                    : "border-slate-200 bg-slate-50/40 hover:border-blue-300 hover:bg-white hover:shadow-sm"
                } cursor-pointer`}
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${etapa.className}`}
                      >
                        {etapa.label}
                      </span>
                      {isActive && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-blue-600 px-2 py-0.5 text-[10px] font-semibold text-white">
                          <CheckCircle2 className="h-2.5 w-2.5" />
                          Activo
                        </span>
                      )}
                    </div>

                    <div
                      className="shrink-0"
                      onClick={(e) => e.stopPropagation()}
                    >
                      {isConfirming ? (
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            disabled={isDeleting}
                            onClick={() => {
                              setConfirmDeleteId(null);
                              onDeleteCase(item.case_id);
                            }}
                            className="rounded bg-rose-600 px-2 py-0.5 text-[10px] font-semibold text-white hover:bg-rose-700"
                          >
                            Borrar
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteId(null)}
                            className="rounded border border-slate-300 bg-white px-1.5 py-0.5 text-[10px] font-medium text-slate-600 hover:bg-slate-100"
                          >
                            No
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          disabled={isDeleting}
                          title="Eliminar este proceso del historial"
                          onClick={() => {
                            setConfirmClearAll(false);
                            setConfirmDeleteId(item.case_id);
                          }}
                          className="rounded-lg p-1 text-slate-400 transition hover:bg-rose-50 hover:text-rose-600 disabled:opacity-50"
                        >
                          {isDeleting ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin text-rose-600" />
                          ) : (
                            <Trash2 className="h-3.5 w-3.5" />
                          )}
                        </button>
                      )}
                    </div>
                  </div>

                  <p className="mt-2 line-clamp-2 text-xs font-bold text-slate-900">
                    {item.titulo_resumen}
                  </p>

                  {item.partes_resumen && (
                    <p className="mt-1 line-clamp-1 text-[11px] font-medium text-slate-700">
                      <Scale className="mr-1 inline h-3 w-3 text-slate-400" />
                      {item.partes_resumen}
                    </p>
                  )}

                  {item.relato_extracto &&
                    item.relato_extracto !== item.titulo_resumen && (
                      <p className="mt-1 line-clamp-2 text-[11px] leading-relaxed text-slate-600">
                        {item.relato_extracto}
                      </p>
                    )}
                </div>

                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/70 pt-2 text-[10px] text-slate-500">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="rounded bg-slate-200/70 px-1.5 py-0.5 font-semibold text-slate-700">
                      {item.materia_nombre}
                    </span>
                    {item.canton && (
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">
                        {item.canton}
                      </span>
                    )}
                    {item.numero_proceso_satje && (
                      <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-indigo-700">
                        {item.numero_proceso_satje}
                      </span>
                    )}
                  </div>

                  <div className="flex items-center gap-2 font-medium text-slate-600">
                    {item.total_documentos > 0 && (
                      <span className="inline-flex items-center gap-0.5">
                        <FolderOpen className="h-3 w-3 text-slate-400" />
                        {item.total_documentos}
                      </span>
                    )}
                    {item.total_escritos > 0 && (
                      <span className="inline-flex items-center gap-0.5">
                        <FileText className="h-3 w-3 text-slate-400" />
                        {item.total_escritos}
                      </span>
                    )}
                    {isOpening ? (
                      <span className="inline-flex items-center gap-1 font-semibold text-blue-700">
                        <Loader2 className="h-3 w-3 animate-spin" />
                        Abriendo...
                      </span>
                    ) : (
                      formattedDate && <span>{formattedDate}</span>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
