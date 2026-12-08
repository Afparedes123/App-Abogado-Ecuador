"use client";

import { useEffect, useRef, useState } from "react";
import { AlertCircle, Eye, EyeOff, KeyRound, Loader2, Lock, X } from "lucide-react";
import { registerAccessPinHandler } from "@/lib/api";

interface PendingPrompt {
  reason: string;
  resolve: (pin: string | null) => void;
}

export function AppAccessPinModal() {
  const [prompt, setPrompt] = useState<PendingPrompt | null>(null);
  const [pin, setPin] = useState("");
  const [showPin, setShowPin] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const unregister = registerAccessPinHandler((reason?: string) => {
      return new Promise<string | null>((resolve) => {
        setPin("");
        setSubmitting(false);
        setPrompt({
          reason:
            reason ||
            "Esta instancia requiere una clave de acceso (PIN) para operar con el motor jurídico.",
          resolve,
        });
      });
    });
    return unregister;
  }, []);

  useEffect(() => {
    if (prompt) {
      setTimeout(() => inputRef.current?.focus(), 40);
    }
  }, [prompt]);

  if (!prompt) return null;

  const handleCancel = () => {
    const resolve = prompt.resolve;
    setPrompt(null);
    setPin("");
    setSubmitting(false);
    resolve(null);
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const clean = pin.trim();
    if (!clean || submitting) return;
    setSubmitting(true);
    const resolve = prompt.resolve;
    setPrompt(null);
    setPin("");
    setSubmitting(false);
    resolve(clean);
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/65 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="app-pin-modal-title"
    >
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 text-slate-900 shadow-2xl">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-slate-900 text-amber-400">
              <Lock className="h-5 w-5" />
            </div>
            <div>
              <h2
                id="app-pin-modal-title"
                className="text-base font-bold text-slate-900"
              >
                Acceso Protegido por PIN
              </h2>
              <p className="text-xs text-slate-500">
                App Abogado Ecuador · Sesión Segura
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={handleCancel}
            aria-label="Cerrar ventana"
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-950">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
          <span>{prompt.reason}</span>
        </div>

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          <div>
            <label
              htmlFor="app-access-pin-input"
              className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-slate-700"
            >
              <KeyRound className="h-3.5 w-3.5 text-slate-500" />
              PIN de Acceso Autorizado
            </label>
            <div className="relative">
              <input
                ref={inputRef}
                id="app-access-pin-input"
                type={showPin ? "text" : "password"}
                value={pin}
                onChange={(e) => setPin(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Escape") {
                    e.preventDefault();
                    handleCancel();
                  }
                }}
                placeholder="Ingresa tu PIN de acceso..."
                autoComplete="current-password"
                className="w-full rounded-xl border border-slate-300 bg-white py-2.5 pl-3.5 pr-10 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/20"
              />
              <button
                type="button"
                onClick={() => setShowPin((v) => !v)}
                aria-label={showPin ? "Ocultar PIN" : "Mostrar PIN"}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded p-1 text-slate-400 hover:text-slate-700"
              >
                {showPin ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
            <p className="mt-1.5 text-[11px] text-slate-500">
              Se conservará únicamente durante esta sesión del navegador (sessionStorage).
            </p>
          </div>

          <div className="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={handleCancel}
              className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={!pin.trim() || submitting}
              className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Validando...
                </>
              ) : (
                "Desbloquear y continuar"
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
