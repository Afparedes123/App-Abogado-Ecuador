"use client";

import { useEffect, useState } from "react";
import { FileText, Loader2, MapPin, Calendar, Send } from "lucide-react";
import type { LegalMatter } from "@/lib/api";
import { CaseDocumentsVault } from "@/components/CaseDocumentsVault";

interface CaseIntakeFormProps {
  matter: LegalMatter;
  loading: boolean;
  initialRelato?: string;
  initialCanton?: string;
  draftCaseId: string | null;
  onEnsureDraftCaseId: (draftInfo: {
    materia_id: string;
    canton: string;
    relato_hechos: string;
    fechas_clave: string;
    documentos_disponibles: string;
  }) => Promise<string>;
  onSubmit: (data: {
    materia_id: string;
    relato_hechos: string;
    fechas_clave: string;
    canton: string;
    documentos_disponibles: string;
  }) => void;
}

export function CaseIntakeForm({
  matter,
  loading,
  initialRelato = "",
  initialCanton = "Quito",
  draftCaseId,
  onEnsureDraftCaseId,
  onSubmit,
}: CaseIntakeFormProps) {
  const [relato, setRelato] = useState(initialRelato);
  const [fechas, setFechas] = useState("");
  const [canton, setCanton] = useState(initialCanton);
  const [documentos, setDocumentos] = useState("");

  useEffect(() => {
    if (initialRelato) setRelato(initialRelato);
    if (initialCanton) setCanton(initialCanton);
  }, [initialRelato, initialCanton, matter.id]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (relato.trim().length < 20) return;
    onSubmit({
      materia_id: matter.id,
      relato_hechos: relato.trim(),
      fechas_clave: fechas.trim(),
      canton: canton.trim() || "Quito",
      documentos_disponibles: documentos.trim(),
    });
  };

  return (
    <form
      onSubmit={handleSubmit}
      className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm"
    >
      <div className="mb-5 flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-4">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">
            2. Planteamiento del Caso — {matter.nombre}
          </h2>
          <p className="text-sm text-slate-600">
            Normativa permitida: {matter.normativa_principal.join(" · ")}
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div>
          <label className="mb-1.5 flex items-center gap-1.5 text-sm font-medium text-slate-700">
            <MapPin className="h-4 w-4 text-slate-500" />
            Cantón / Jurisdicción
          </label>
          <input
            type="text"
            value={canton}
            onChange={(e) => setCanton(e.target.value)}
            placeholder="Ej. Quito, Guayaquil, Cuenca, Ambato..."
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/20"
          />
        </div>

        <div>
          <label className="mb-1.5 flex items-center gap-1.5 text-sm font-medium text-slate-700">
            <Calendar className="h-4 w-4 text-slate-500" />
            Fechas Clave (Notificación, Contrato, Despido)
          </label>
          <input
            type="text"
            value={fechas}
            onChange={(e) => setFechas(e.target.value)}
            placeholder="Ej. 15/01/2026 notificación del acto administrativo"
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/20"
          />
        </div>
      </div>

      <div className="mt-4">
        <label className="mb-1.5 flex items-center gap-1.5 text-sm font-medium text-slate-700">
          <FileText className="h-4 w-4 text-slate-500" />
          Documentos y Medios Probatorios Disponibles
        </label>
        <input
          type="text"
          value={documentos}
          onChange={(e) => setDocumentos(e.target.value)}
          placeholder="Ej. Contrato, mecanizado IESS, correos electrónicos materializados, memorando..."
          className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/20"
        />
      </div>

      <div className="mt-4">
        <label className="mb-1.5 block text-sm font-medium text-slate-700">
          Relato Fáctico del Caso (mínimo 20 caracteres)
        </label>
        <textarea
          rows={5}
          required
          minLength={20}
          value={relato}
          onChange={(e) => setRelato(e.target.value)}
          placeholder="Describa los hechos cronológicamente con claridad: quién, qué ocurrió, cuándo, dónde y qué actuación pública o privada generó el conflicto..."
          className="w-full rounded-lg border border-slate-300 p-3 text-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/20"
        />
      </div>

      <div className="mt-5">
        <CaseDocumentsVault
          caseId={draftCaseId}
          onEnsureCaseId={() =>
            onEnsureDraftCaseId({
              materia_id: matter.id,
              canton: canton.trim() || "Quito",
              relato_hechos: relato.trim(),
              fechas_clave: fechas.trim(),
              documentos_disponibles: documentos.trim(),
            })
          }
          compact
        />
      </div>

      <div className="mt-5 flex justify-end">
        <button
          type="submit"
          disabled={loading || relato.trim().length < 20}
          className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {loading ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              Ejecutando Diagnóstico Técnico...
            </>
          ) : (
            <>
              <Send className="h-4 w-4" />
              Diagnosticar Caso (Capa 3)
            </>
          )}
        </button>
      </div>
    </form>
  );
}
