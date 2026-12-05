"use client";

import Link from "next/link";
import { ArrowLeft, Scale } from "lucide-react";
import { LegalLibraryViewer } from "@/components/LegalLibraryViewer";

export default function BibliotecaNormativaPage() {
  return (
    <div className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-200 bg-slate-900 text-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-4 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-amber-400 text-slate-950">
              <Scale className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-lg font-bold tracking-tight">
                App Abogado Ecuador
              </h1>
              <p className="text-xs text-slate-300">
                Biblioteca Normativa Oficial en PDF Actualizado
              </p>
            </div>
          </div>

          <Link
            href="/"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Ir al Espacio de Casos
          </Link>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        <LegalLibraryViewer />
      </main>
    </div>
  );
}
