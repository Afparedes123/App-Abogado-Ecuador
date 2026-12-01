"use client";

import { Scale, BookOpen, ChevronRight } from "lucide-react";
import type { LegalMatter } from "@/lib/api";

interface MatterBoardProps {
  materias: LegalMatter[];
  selectedId: string | null;
  onSelect: (matter: LegalMatter) => void;
}

export function MatterBoard({ materias, selectedId, onSelect }: MatterBoardProps) {
  return (
    <section className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">
            1. Seleccione la Materia Jurídica (Ecuador)
          </h2>
          <p className="text-sm text-slate-600">
            Acota desde el inicio la normativa principal, supletoria y vías procedimentales permitidas.
          </p>
        </div>
        <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700">
          {materias.length} ramas activas
        </span>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
        {materias.map((m) => {
          const isSelected = m.id === selectedId;
          return (
            <button
              key={m.id}
              type="button"
              onClick={() => onSelect(m)}
              className={`group flex flex-col justify-between rounded-xl border p-4 text-left transition-all ${
                isSelected
                  ? "border-blue-600 bg-blue-50/70 ring-2 ring-blue-600/20"
                  : "border-slate-200 bg-white hover:border-blue-300 hover:shadow-sm"
              }`}
            >
              <div>
                <div className="mb-2 flex items-center justify-between">
                  <span
                    className={`inline-flex h-8 w-8 items-center justify-center rounded-lg ${
                      isSelected
                        ? "bg-blue-600 text-white"
                        : "bg-slate-100 text-slate-700 group-hover:bg-blue-100 group-hover:text-blue-700"
                    }`}
                  >
                    <Scale className="h-4 w-4" />
                  </span>
                  <ChevronRight
                    className={`h-4 w-4 transition-transform ${
                      isSelected ? "translate-x-0.5 text-blue-600" : "text-slate-400"
                    }`}
                  />
                </div>
                <h3 className="font-semibold text-slate-900">{m.nombre}</h3>
                <p className="mt-1 line-clamp-2 text-xs text-slate-600">{m.descripcion}</p>
              </div>

              <div className="mt-3 border-t border-slate-100 pt-2">
                <div className="flex items-center gap-1 text-[11px] font-medium text-slate-500">
                  <BookOpen className="h-3 w-3" />
                  <span className="truncate">{m.normativa_principal[0]}</span>
                </div>
              </div>
            </button>
          );
        })}
      </div>
    </section>
  );
}
