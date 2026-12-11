"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { AlertCircle, ArrowLeft, CheckCircle2, FilePlus2, RefreshCw } from "lucide-react";
import {
  eliminarCasoHistorial,
  eliminarTodoHistorialCasos,
  fetchHistorialCasos,
  fetchMaterias,
  type CaseHistoryItem,
  type LegalMatter,
} from "@/lib/api";
import { AppTopBar } from "@/components/AppTopBar";
import { ProcessHistoryPanel } from "@/components/ProcessHistoryPanel";

export default function MateriaHistorialPage() {
  const params = useParams<{ materiaId: string }>();
  const router = useRouter();
  const materiaId = decodeURIComponent(String(params?.materiaId || ""));

  const [matter, setMatter] = useState<LegalMatter | null>(null);
  const [items, setItems] = useState<CaseHistoryItem[]>([]);
  const [filterQuery, setFilterQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [openingCaseId, setOpeningCaseId] = useState<string | null>(null);
  const [deletingCaseId, setDeletingCaseId] = useState<string | null>(null);
  const [clearingAll, setClearingAll] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadMatterAndHistory = async (q: string = filterQuery) => {
    setLoading(true);
    setError(null);
    try {
      const [mattersList, historyList] = await Promise.all([
        matter ? Promise.resolve([matter]) : fetchMaterias(),
        fetchHistorialCasos(q, 100, materiaId),
      ]);
      if (!matter) {
        const found = mattersList.find((m) => m.id === materiaId) || null;
        if (!found) {
          setError(`Materia '${materiaId}' no encontrada en el catálogo.`);
        } else {
          setMatter(found);
        }
      }
      setItems(historyList);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "No se pudo cargar el historial de procesos de esta materia."
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const timer = setTimeout(() => {
      loadMatterAndHistory(filterQuery);
    }, 150);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [materiaId, filterQuery]);

  const handleOpenCase = (caseId: string) => {
    setOpeningCaseId(caseId);
    router.push(
      `/materias/${encodeURIComponent(materiaId)}?case_id=${encodeURIComponent(caseId)}`
    );
  };

  const handleNewCase = () => {
    router.push(`/materias/${encodeURIComponent(materiaId)}?nuevo=1`);
  };

  const handleDeleteIndividual = async (caseId: string) => {
    setError(null);
    setDeletingCaseId(caseId);
    try {
      await eliminarCasoHistorial(caseId, materiaId);
      setItems((prev) => prev.filter((it) => it.case_id !== caseId));
      setBanner("Proceso eliminado correctamente del historial de esta materia.");
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "No se pudo eliminar el proceso del historial."
      );
    } finally {
      setDeletingCaseId(null);
    }
  };

  const handleClearMatterHistory = async () => {
    setError(null);
    setClearingAll(true);
    try {
      await eliminarTodoHistorialCasos(materiaId);
      setItems([]);
      setBanner(
        `Se eliminó todo el historial de procesos de ${matter?.nombre || materiaId}.`
      );
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "No se pudo vaciar el historial de esta materia."
      );
    } finally {
      setClearingAll(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50">
      <AppTopBar
        activeNav="casos"
        subtitle={
          matter
            ? `Historial Independiente · ${matter.nombre}`
            : "Historial de Procesos por Materia"
        }
        rightActions={
          <Link
            href={`/materias/${encodeURIComponent(materiaId)}?nuevo=1`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/60 bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-emerald-500"
          >
            <FilePlus2 className="h-3.5 w-3.5" />
            Nuevo Caso
          </Link>
        }
      />

      <main className="mx-auto max-w-6xl space-y-5 px-4 py-6 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white px-4 py-3.5 shadow-sm">
          <div className="flex flex-wrap items-center gap-2">
            <Link
              href={`/materias/${encodeURIComponent(materiaId)}`}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-800 transition hover:bg-slate-100"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              Volver a {matter?.nombre || "la materia"}
            </Link>
            <Link
              href="/"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 transition hover:bg-slate-50"
            >
              Todas las Materias
            </Link>
          </div>

          <button
            type="button"
            onClick={() => loadMatterAndHistory(filterQuery)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Actualizar
          </button>
        </div>

        {banner && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-900">
            <div className="flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
              <span>{banner}</span>
            </div>
            <button
              type="button"
              onClick={() => setBanner(null)}
              className="rounded px-2 py-0.5 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100"
            >
              Cerrar
            </button>
          </div>
        )}

        {error && (
          <div className="flex items-center gap-2.5 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
            <AlertCircle className="h-5 w-5 shrink-0 text-rose-600" />
            <span>{error}</span>
          </div>
        )}

        <ProcessHistoryPanel
          items={items}
          activeCaseId={null}
          matterName={matter?.nombre || materiaId}
          loading={loading}
          openingCaseId={openingCaseId}
          deletingCaseId={deletingCaseId}
          clearingAll={clearingAll}
          filterQuery={filterQuery}
          onFilterChange={setFilterQuery}
          onSelectCase={handleOpenCase}
          onNewCase={handleNewCase}
          onDeleteCase={handleDeleteIndividual}
          onClearAll={handleClearMatterHistory}
        />
      </main>
    </div>
  );
}
