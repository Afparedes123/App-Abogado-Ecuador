"use client";

import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { AppTopBar } from "@/components/AppTopBar";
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
      <AppTopBar
        activeNav="biblioteca"
        subtitle="Biblioteca Normativa Oficial en PDF Actualizado"
      />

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
