"use client";

import { AppTopBar } from "@/components/AppTopBar";
import { QuickConsultWorkspace } from "@/components/QuickConsultWorkspace";

export default function ConsultasRapidasPage() {
  return (
    <div className="min-h-screen bg-slate-50">
      <AppTopBar
        activeNav="consultas"
        subtitle="Consultas Jurídicas Rápidas con Respuesta Normativa Sustentada"
      />

      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        <QuickConsultWorkspace />
      </main>
    </div>
  );
}
