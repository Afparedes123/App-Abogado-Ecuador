"use client";

import Link from "next/link";
import { Scale, BookOpen, ChevronRight, History } from "lucide-react";
import type { LegalMatter } from "@/lib/api";

interface MatterBoardProps {
  materias: LegalMatter[];
  selectedId?: string | null;
  countsByMatter?: Record<string, number>;
  onSelect?: (matter: LegalMatter) => void;
}

export function MatterBoard({
  materias,
  selectedId = null,
  countsByMatter = {},
  onSelect,
}: MatterBoardProps) {
  return (
    <section className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">
            Seleccione la Materia Jurídica (Ecuador)
          </h2>
          <p className="text-sm text-slate-600">
            Cada materia cuenta con su propio apartado de casos nuevos, documentos, diagnóstico, estrategia, escritos e historial independiente.
          </p>
        </div>
        <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold text-slate-700">
          {materias.length} ramas activas
        </span>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
        {materias.map((m) => {
          const isSelected = m.id === selectedId;
          const count = countsByMatter[m.id] || 0;

          return (
            <div
              key={m.id}
              className={`group flex flex-col justify-between rounded-2xl border p-4 text-left transition-all ${
                isSelected
                  ? "border-blue-600 bg-blue-50/70 ring-2 ring-blue-600/20"
                  : "border-slate-200 bg-white hover:border-blue-300 hover:shadow-md"
              }`}
            >
              <Link
                href={`/materias/${encodeURIComponent(m.id)}`}
                onClick={(e) => {
                  if (onSelect) {
                    e.preventDefault();
                    onSelect(m);
                  }
                }}
                className="block flex-1"
              >
                <div className="mb-3 flex items-center justify-between gap-2">
                  <span
                    className={`inline-flex h-9 w-9 items-center justify-center rounded-xl transition ${
                      isSelected
                        ? "bg-blue-600 text-white"
                        : "bg-slate-100 text-slate-700 group-hover:bg-blue-600 group-hover:text-white"
                    }`}
                  >
                    <Scale className="h-4 w-4" />
                  </span>

                  <div className="flex items-center gap-1.5">
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                        count > 0
                          ? "bg-blue-100 text-blue-800"
                          : "bg-slate-100 text-slate-500"
                      }`}
                    >
                      {count === 0
                        ? "Sin casos"
                        : `${count} ${count === 1 ? "caso" : "casos"}`}
                    </span>
                    <ChevronRight
                      className={`h-4 w-4 transition-transform group-hover:translate-x-0.5 ${
                        isSelected ? "text-blue-600" : "text-slate-400 group-hover:text-blue-600"
                      }`}
                    />
                  </div>
                </div>

                <h3 className="text-base font-bold text-slate-900 group-hover:text-blue-800">
                  {m.nombre}
                </h3>
                <p className="mt-1 line-clamp-2 text-xs leading-relaxed text-slate-600">
                  {m.descripcion}
                </p>
              </Link>

              <div className="mt-4 flex items-center justify-between gap-2 border-t border-slate-100 pt-2.5">
                <div className="flex min-w-0 items-center gap-1 text-[11px] font-medium text-slate-500">
                  <BookOpen className="h-3 w-3 shrink-0" />
                  <span className="truncate">{m.normativa_principal[0]}</span>
                </div>

                <Link
                  href={`/materias/${encodeURIComponent(m.id)}/historial`}
                  className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] font-semibold text-slate-700 transition hover:border-blue-300 hover:bg-blue-50 hover:text-blue-800"
                  title={`Ver historial exclusivo de ${m.nombre}`}
                >
                  <History className="h-3 w-3" />
                  Historial
                </Link>
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
