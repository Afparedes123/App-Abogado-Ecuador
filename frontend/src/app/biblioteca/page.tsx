"use client";

import { Suspense } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { BookOpen, Scale, Zap } from "lucide-react";
import { LegalLibraryViewer } from "@/components/LegalLibraryViewer";

function BibliotecaContent() {
  const searchParams = useSearchParams();
  const codigo = searchParams.get("codigo") || "";
  const buscar = searchParams.get("buscar") || "";

  return <LegalLibraryViewer initialCodigo={codigo} initialBuscar={buscar} />;
}

export default function BibliotecaNormativaPage() {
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
                Biblioteca Normativa Oficial en PDF Actualizado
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
            <Link
              href="/consultas-rapidas"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              <Zap className="h-3.5 w-3.5 text-amber-400" />
              Consultas Rápidas
            </Link>
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-amber-400 bg-amber-400 px-3 py-1.5 text-xs font-semibold text-slate-950">
              <BookOpen className="h-3.5 w-3.5" />
              Códigos y Leyes (PDF)
            </span>
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        <Suspense
          fallback={
            <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-600">
              Cargando Biblioteca Normativa PDF...
            </div>
          }
        >
          <BibliotecaContent />
        </Suspense>
      </main>
    </div>
  );
}
