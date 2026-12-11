"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { BookOpen, Scale, Zap } from "lucide-react";

interface AppTopBarProps {
  activeNav: "casos" | "consultas" | "biblioteca";
  subtitle?: string;
  rightActions?: ReactNode;
}

export function AppTopBar({
  activeNav,
  subtitle = "Normativa Vigente & Jurisprudencia CCE / CNJ en Tiempo Real",
  rightActions,
}: AppTopBarProps) {
  return (
    <header className="sticky top-0 z-40 border-b border-slate-800 bg-slate-900/95 text-white shadow-md backdrop-blur-sm">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-4 sm:px-6">
        <Link href="/" className="flex items-center gap-3 group">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-amber-400 text-slate-950 transition group-hover:scale-105">
            <Scale className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-lg font-bold tracking-tight">
              App Abogado Ecuador
            </h1>
            <p className="text-xs text-slate-300">{subtitle}</p>
          </div>
        </Link>

        <nav className="flex flex-wrap items-center gap-2">
          <Link
            href="/"
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
              activeNav === "casos"
                ? "border-amber-400 bg-amber-400 text-slate-950"
                : "border-slate-700 bg-slate-800 text-slate-200 hover:bg-slate-700"
            }`}
          >
            <Scale className="h-3.5 w-3.5" />
            Casos / Litigio
          </Link>

          <Link
            href="/consultas-rapidas"
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
              activeNav === "consultas"
                ? "border-amber-400 bg-amber-400 text-slate-950"
                : "border-slate-700 bg-slate-800 text-slate-200 hover:border-amber-400/70 hover:bg-slate-700"
            }`}
          >
            <Zap
              className={`h-3.5 w-3.5 ${
                activeNav === "consultas" ? "text-slate-950" : "text-amber-400"
              }`}
            />
            Consultas Rápidas
          </Link>

          <Link
            href="/biblioteca"
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
              activeNav === "biblioteca"
                ? "border-amber-400 bg-amber-400 text-slate-950"
                : "border-slate-700 bg-slate-800 text-slate-200 hover:border-amber-400/70 hover:bg-slate-700"
            }`}
          >
            <BookOpen
              className={`h-3.5 w-3.5 ${
                activeNav === "biblioteca" ? "text-slate-950" : "text-amber-400"
              }`}
            />
            Códigos y Leyes (PDF)
          </Link>

          {rightActions}
        </nav>
      </div>
    </header>
  );
}
