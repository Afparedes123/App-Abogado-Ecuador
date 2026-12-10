"use client";

import Link from "next/link";
import { BookOpen, Scale, Zap } from "lucide-react";
import { QuickConsultWorkspace } from "@/components/QuickConsultWorkspace";

export default function ConsultasRapidasPage() {
  return (
    <div className="min-h-screen bg-slate-50">
      <header className="sticky top-0 z-40 border-b border-slate-800 bg-slate-900/95 text-white shadow-md backdrop-blur-sm">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-4 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-amber-400 text-slate-950">
              <Scale className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-lg font-bold tracking-tight">
                App Abogado Ecuador
              </h1>
              <p className="text-xs text-slate-300">
                Consultas Jurídicas Rápidas con Respuesta Normativa Sustentada
              </p>
            </div>
          </div>

          <nav className="flex flex-wrap items-center gap-2">
            <Link
              href="/"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              <Scale className="h-3.5 w-3.5" />
              Casos / Litigio
            </Link>
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-amber-400 bg-amber-400 px-3 py-1.5 text-xs font-semibold text-slate-950">
              <Zap className="h-3.5 w-3.5" />
              Consultas Rápidas
            </span>
            <Link
              href="/biblioteca"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              <BookOpen className="h-3.5 w-3.5 text-amber-400" />
              Códigos y Leyes (PDF)
            </Link>
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        <QuickConsultWorkspace />
      </main>
    </div>
  );
}
