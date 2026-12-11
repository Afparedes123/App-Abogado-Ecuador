"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { AlertCircle, RefreshCw } from "lucide-react";
import {
  fetchMaterias,
  fetchResumenMateriasCasos,
  getCaseSnapshot,
  matchMatterIdFromHint,
  obtenerCaso,
  type LegalMatter,
} from "@/lib/api";
import { AppTopBar } from "@/components/AppTopBar";
import { MatterBoard } from "@/components/MatterBoard";

export default function HomePage() {
  const router = useRouter();
  const [materias, setMaterias] = useState<LegalMatter[]>([]);
  const [countsByMatter, setCountsByMatter] = useState<Record<string, number>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadDirectory = () => {
    setLoading(true);
    setError(null);
    Promise.all([fetchMaterias(), fetchResumenMateriasCasos().catch(() => ({}))])
      .then(([mattersList, counts]) => {
        setMaterias(mattersList);
        setCountsByMatter(counts);

        if (typeof window !== "undefined" && mattersList.length > 0) {
          const sp = new URLSearchParams(window.location.search);
          const vista = sp.get("vista");
          if (vista === "consultas") {
            router.replace("/consultas-rapidas");
            return;
          }
          if (vista === "biblioteca") {
            router.replace("/biblioteca");
            return;
          }

          const escPregunta = sp.get("escalar_pregunta");
          const escMateria = sp.get("escalar_materia");
          if (escPregunta) {
            const matched = matchMatterIdFromHint(escMateria || escPregunta, mattersList);
            if (matched) {
              const nextQs = new URLSearchParams({ escalar_pregunta: escPregunta });
              router.replace(`/materias/${encodeURIComponent(matched.id)}?${nextQs.toString()}`);
              return;
            }
          }

          const caseIdParam = sp.get("case_id");
          if (caseIdParam) {
            const snap = getCaseSnapshot(caseIdParam);
            if (snap?.materia_id) {
              router.replace(
                `/materias/${encodeURIComponent(snap.materia_id)}?case_id=${encodeURIComponent(caseIdParam)}`
              );
              return;
            }
            obtenerCaso(caseIdParam)
              .then((detail) => {
                router.replace(
                  `/materias/${encodeURIComponent(detail.materia_id)}?case_id=${encodeURIComponent(detail.case_id)}`
                );
              })
              .catch(() => {});
          }
        }
      })
      .catch((err) =>
        setError(
          err instanceof Error
            ? err.message
            : "No se pudo cargar el catálogo de materias jurídicas."
        )
      )
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    loadDirectory();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="min-h-screen bg-slate-50">
      <AppTopBar
        activeNav="casos"
        subtitle="Normativa Vigente & Jurisprudencia CCE / CNJ por Materia"
      />

      <main className="mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-6">
        {error && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
            <div className="flex items-center gap-2.5">
              <AlertCircle className="h-5 w-5 shrink-0 text-rose-600" />
              <span>{error}</span>
            </div>
            <button
              type="button"
              onClick={loadDirectory}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-xs font-semibold text-rose-800 hover:bg-rose-100"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Reintentar conexión
            </button>
          </div>
        )}

        {loading ? (
          <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-600 shadow-sm">
            <RefreshCw className="mx-auto mb-2.5 h-5 w-5 animate-spin text-blue-600" />
            <p className="font-semibold text-slate-800">
              Conectando con el catálogo jurídico ecuatoriano...
            </p>
            <p className="mt-1 text-xs text-slate-500">
              Si el servidor estuvo inactivo, el encendido inicial puede tomar unos segundos de forma automática.
            </p>
          </div>
        ) : (
          <MatterBoard materias={materias} countsByMatter={countsByMatter} />
        )}
      </main>
    </div>
  );
}
