"use client";

import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  Download,
  ExternalLink,
  FileText,
  Info,
  Loader2,
  RefreshCw,
  Search,
} from "lucide-react";
import {
  buscarEnPdfBiblioteca,
  descargarPdfBiblioteca,
  fetchBibliotecaPdfBlobUrl,
  fetchCatalogoBiblioteca,
  getBibliotecaPdfUrl,
  resolverPdfBiblioteca,
  type LegalCodeCatalogItem,
  type PdfSearchMatch,
  type ResolveLibraryPdfResponse,
} from "@/lib/api";

const QUICK_CODES: Array<{ label: string; query: string }> = [
  { label: "CRE (Constitución)", query: "CRE" },
  { label: "COGEP", query: "COGEP" },
  { label: "COIP", query: "COIP" },
  { label: "Código Civil", query: "Código Civil" },
  { label: "CONA (Niñez)", query: "CONA" },
  { label: "Código del Trabajo", query: "Código del Trabajo" },
  { label: "COA", query: "COA" },
  { label: "LOTTTSV (Tránsito)", query: "LOTTTSV" },
];

interface LegalLibraryViewerProps {
  initialCodigo?: string;
  initialBuscar?: string;
}

function renderHighlightedSnippet(text: string, query: string): React.ReactNode {
  const cleanQuery = query.trim();
  if (!cleanQuery) return text;
  const fold = (s: string) =>
    s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const tokens = fold(cleanQuery)
    .split(/\s+/)
    .filter((t) => t.length >= 2);
  if (tokens.length === 0) return text;

  const nfc = text.normalize("NFC");
  let folded = "";
  const origChars: string[] = [];
  for (const ch of nfc) {
    const base = ch.normalize("NFD").replace(/[\u0300-\u036f]/g, "");
    if (base.length >= 1) {
      folded += base[0].toLowerCase();
      origChars.push(ch);
    }
  }

  const escaped = tokens.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const rx = new RegExp(`(${escaped.join("|")})`, "gi");
  const nodes: React.ReactNode[] = [];
  let lastIdx = 0;
  let m: RegExpExecArray | null;
  let k = 0;
  while ((m = rx.exec(folded)) !== null) {
    if (m[0].length === 0) {
      rx.lastIndex += 1;
      continue;
    }
    if (m.index > lastIdx) {
      nodes.push(origChars.slice(lastIdx, m.index).join(""));
    }
    const end = m.index + m[0].length;
    nodes.push(
      <mark key={k++} className="rounded bg-amber-200/80 px-0.5 font-semibold text-slate-900">
        {origChars.slice(m.index, end).join("")}
      </mark>
    );
    lastIdx = end;
  }
  if (lastIdx < origChars.length) {
    nodes.push(origChars.slice(lastIdx).join(""));
  }
  return nodes.length > 0 ? nodes : text;
}

export function LegalLibraryViewer({
  initialCodigo = "",
  initialBuscar = "",
}: LegalLibraryViewerProps) {
  const [searchInput, setSearchInput] = useState(initialCodigo);
  const [catalogItems, setCatalogItems] = useState<LegalCodeCatalogItem[]>([]);
  const [showSuggestions, setShowSuggestions] = useState(false);

  const [resolving, setResolving] = useState(false);
  const [resolvedPdf, setResolvedPdf] = useState<ResolveLibraryPdfResponse | null>(null);
  const [resolveError, setResolveError] = useState<string | null>(null);

  const [pdfBlobUrl, setPdfBlobUrl] = useState<string | null>(null);
  const [loadingPdfBlob, setLoadingPdfBlob] = useState(false);
  const [pdfBlobError, setPdfBlobError] = useState<string | null>(null);
  const [downloadingPdf, setDownloadingPdf] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [isMobileEmbedBlocked, setIsMobileEmbedBlocked] = useState(false);
  const blobUrlRef = useRef<string | null>(null);

  const [articleQuery, setArticleQuery] = useState(initialBuscar);
  const [searchMode, setSearchMode] = useState<"auto" | "articulo" | "palabra">("auto");
  const [searchingArticle, setSearchingArticle] = useState(false);
  const [matches, setMatches] = useState<PdfSearchMatch[]>([]);
  const [hasSearched, setHasSearched] = useState(false);
  const [lastSearchedQuery, setLastSearchedQuery] = useState("");
  const [searchError, setSearchError] = useState<string | null>(null);

  const [activePage, setActivePage] = useState<number>(1);
  const [viewerNonce, setViewerNonce] = useState<number>(0);

  // Detectar navegadores móviles o pantallas pequeñas donde los iframe PDF nativos suelen fallar
  useEffect(() => {
    const checkEmbedSupport = () => {
      const mobileUa =
        typeof navigator !== "undefined" &&
        /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent);
      const smallViewport =
        typeof window !== "undefined" &&
        window.matchMedia("(max-width: 767px)").matches;
      setIsMobileEmbedBlocked(Boolean(mobileUa || smallViewport));
    };
    checkEmbedSupport();
    window.addEventListener("resize", checkEmbedSupport);
    return () => window.removeEventListener("resize", checkEmbedSupport);
  }, []);

  // Limpiar objectURLs al desmontar
  useEffect(() => {
    return () => {
      if (blobUrlRef.current) {
        window.URL.revokeObjectURL(blobUrlRef.current);
        blobUrlRef.current = null;
      }
    };
  }, []);

  const loadPdfBlobForSlug = async (slug: string, isCancelled?: () => boolean) => {
    setLoadingPdfBlob(true);
    setPdfBlobError(null);
    if (blobUrlRef.current) {
      window.URL.revokeObjectURL(blobUrlRef.current);
      blobUrlRef.current = null;
      setPdfBlobUrl(null);
    }
    try {
      const nextUrl = await fetchBibliotecaPdfBlobUrl(slug);
      if (isCancelled?.()) {
        window.URL.revokeObjectURL(nextUrl);
        return;
      }
      blobUrlRef.current = nextUrl;
      setPdfBlobUrl(nextUrl);
      setViewerNonce((n) => n + 1);
    } catch (err) {
      if (!isCancelled?.()) {
        setPdfBlobError(
          err instanceof Error
            ? err.message
            : "No se pudo cargar la vista previa integrada del PDF."
        );
      }
    } finally {
      if (!isCancelled?.()) {
        setLoadingPdfBlob(false);
      }
    }
  };

  // Autocompletado reactivo contra /api/v1/biblioteca/catalogo
  useEffect(() => {
    const timer = setTimeout(() => {
      fetchCatalogoBiblioteca(searchInput)
        .then((list) => setCatalogItems(list))
        .catch(() => {});
    }, 150);
    return () => clearTimeout(timer);
  }, [searchInput]);

  // Apertura automática desde /biblioteca?codigo=...&buscar=...
  useEffect(() => {
    const code = initialCodigo.trim();
    if (!code) return;
    let cancelled = false;

    const loadDeepLink = async () => {
      setShowSuggestions(false);
      setResolving(true);
      setResolveError(null);
      setDownloadError(null);
      setMatches([]);
      setHasSearched(false);
      setLastSearchedQuery("");
      setSearchError(null);
      setActivePage(1);
      try {
        const data = await resolverPdfBiblioteca(code, false);
        if (cancelled) return;
        setResolvedPdf(data);
        setSearchInput(data.nombre_oficial);
        setViewerNonce((n) => n + 1);
        fetchCatalogoBiblioteca("").then(setCatalogItems).catch(() => {});
        void loadPdfBlobForSlug(data.slug, () => cancelled);

        const artSearch = initialBuscar.trim();
        if (artSearch) {
          setArticleQuery(artSearch);
          setSearchingArticle(true);
          try {
            const found = await buscarEnPdfBiblioteca(data.slug, artSearch, "auto");
            if (!cancelled) {
              setMatches(found.coincidencias);
              setHasSearched(true);
              setLastSearchedQuery(artSearch);
              if (found.coincidencias.length > 0) {
                setActivePage(found.coincidencias[0].pagina);
                setViewerNonce((n) => n + 1);
              }
            }
          } catch {
            if (!cancelled) {
              setHasSearched(true);
              setLastSearchedQuery(artSearch);
            }
          } finally {
            if (!cancelled) setSearchingArticle(false);
          }
        }
      } catch (err) {
        if (!cancelled) {
          setResolveError(
            err instanceof Error ? err.message : "No se pudo abrir el PDF solicitado."
          );
        }
      } finally {
        if (!cancelled) setResolving(false);
      }
    };

    loadDeepLink();
    return () => {
      cancelled = true;
    };
  }, [initialCodigo, initialBuscar]);

  const handleResolve = async (queryText: string, forceRefresh: boolean = false) => {
    const trimmed = queryText.trim();
    if (trimmed.length < 2) return;
    setShowSuggestions(false);
    setResolving(true);
    setResolveError(null);
    setDownloadError(null);
    setMatches([]);
    setHasSearched(false);
    setLastSearchedQuery("");
    setSearchError(null);
    setArticleQuery("");
    setActivePage(1);

    try {
      const data = await resolverPdfBiblioteca(trimmed, forceRefresh);
      setResolvedPdf(data);
      setSearchInput(data.nombre_oficial);
      setViewerNonce((n) => n + 1);
      fetchCatalogoBiblioteca("").then(setCatalogItems).catch(() => {});
      void loadPdfBlobForSlug(data.slug);
    } catch (err) {
      setResolveError(
        err instanceof Error ? err.message : "No se pudo obtener el PDF oficial."
      );
    } finally {
      setResolving(false);
    }
  };

  const handleArticleSearch = async (
    e?: React.FormEvent,
    overrideMode?: "auto" | "articulo" | "palabra"
  ) => {
    if (e) e.preventDefault();
    if (!resolvedPdf || !articleQuery.trim()) return;
    const activeMode = overrideMode ?? searchMode;
    const cleanQ = articleQuery.trim();
    setSearchingArticle(true);
    setSearchError(null);
    try {
      const res = await buscarEnPdfBiblioteca(resolvedPdf.slug, cleanQ, activeMode);
      setMatches(res.coincidencias);
      setHasSearched(true);
      setLastSearchedQuery(cleanQ);
      if (res.coincidencias.length > 0) {
        setActivePage(res.coincidencias[0].pagina);
        setViewerNonce((n) => n + 1);
      }
    } catch (err) {
      setSearchError(
        err instanceof Error ? err.message : "Error al buscar dentro del PDF."
      );
    } finally {
      setSearchingArticle(false);
    }
  };

  const handleJumpToPage = (page: number) => {
    setActivePage(page);
    setViewerNonce((n) => n + 1);
  };

  const handleDownloadPdf = async () => {
    if (!resolvedPdf || downloadingPdf) return;
    setDownloadingPdf(true);
    setDownloadError(null);
    try {
      await descargarPdfBiblioteca(
        resolvedPdf.slug,
        `${resolvedPdf.slug || "normativa"}.pdf`
      );
    } catch (err) {
      setDownloadError(
        err instanceof Error ? err.message : "No se pudo descargar el PDF oficial."
      );
    } finally {
      setDownloadingPdf(false);
    }
  };

  const baseViewerUrl = resolvedPdf
    ? pdfBlobUrl || getBibliotecaPdfUrl(resolvedPdf.slug)
    : "";
  const pdfViewerUrl = baseViewerUrl
    ? activePage >= 1
      ? `${baseViewerUrl}#page=${activePage}`
      : baseViewerUrl
    : "";

  const hasPosteriorUpdates = Boolean(
    resolvedPdf &&
      (resolvedPdf.alerta_reforma_posterior?.existe_alerta ||
        (resolvedPdf.reformas_posteriores && resolvedPdf.reformas_posteriores.length > 0))
  );

  return (
    <div className="space-y-5">
      {/* Encabezado y Buscador Global de Códigos */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-bold text-slate-900">
              <BookOpen className="h-5 w-5 text-blue-600" />
              Biblioteca Normativa Oficial del Ecuador (PDF Actualizado)
            </h2>
            <p className="mt-0.5 text-xs text-slate-600">
              Busca cualquier código, ley orgánica o reglamento vigente del Ecuador. El sistema consulta prioritariamente la Biblioteca Digital de la Defensoría Pública y portales oficiales, valida la integridad normativa y permite buscar por artículos o palabras clave.
            </p>
          </div>
        </div>

        {/* Barra de búsqueda con autocompletado */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            handleResolve(searchInput, false);
          }}
          className="relative mt-4 flex flex-col gap-2 sm:flex-row"
        >
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="text"
              value={searchInput}
              onFocus={() => setShowSuggestions(true)}
              onBlur={() => setTimeout(() => setShowSuggestions(false), 180)}
              onChange={(e) => {
                setSearchInput(e.target.value);
                setShowSuggestions(true);
              }}
              placeholder="Ej. COGEP, COIP, Código Civil, CONA, Tránsito, Ley Orgánica de Defensa del Consumidor..."
              className="w-full rounded-xl border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
            />

            {showSuggestions && catalogItems.length > 0 && (
              <div className="absolute z-30 mt-1 max-h-72 w-full overflow-y-auto rounded-xl border border-slate-200 bg-white shadow-lg">
                {catalogItems.slice(0, 10).map((item) => (
                  <button
                    key={item.slug}
                    type="button"
                    onMouseDown={(e) => {
                      e.preventDefault();
                      handleResolve(item.slug, false);
                    }}
                    className="flex w-full items-center justify-between gap-2 border-b border-slate-100 px-3.5 py-2 text-left text-xs hover:bg-blue-50/70 last:border-b-0"
                  >
                    <div>
                      <span className="mr-2 rounded bg-slate-900 px-1.5 py-0.5 text-[10px] font-bold text-white">
                        {item.sigla}
                      </span>
                      <span className="font-medium text-slate-900">
                        {item.nombre_oficial}
                      </span>
                      <p className="mt-0.5 text-[11px] text-slate-500">
                        {item.categoria}
                      </p>
                    </div>
                    {item.en_cache && (
                      <span className="shrink-0 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-800">
                        En caché
                      </span>
                    )}
                  </button>
                ))}
              </div>
            )}
          </div>

          <button
            type="submit"
            disabled={resolving || searchInput.trim().length < 2}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-blue-600 px-5 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {resolving ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Localizando PDF...
              </>
            ) : (
              <>
                <FileText className="h-4 w-4" />
                Abrir Cuerpo Legal
              </>
            )}
          </button>
        </form>

        {/* Chips de acceso rápido a los 8 códigos más usados */}
        <div className="mt-3 flex flex-wrap items-center gap-1.5">
          <span className="mr-1 text-[11px] font-semibold text-slate-500">
            Accesos rápidos:
          </span>
          {QUICK_CODES.map((chip) => {
            const active = resolvedPdf?.sigla === chip.query || resolvedPdf?.nombre_oficial === chip.query;
            return (
              <button
                key={chip.query}
                type="button"
                disabled={resolving}
                onClick={() => handleResolve(chip.query, false)}
                className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                  active
                    ? "border-blue-600 bg-blue-600 text-white"
                    : "border-slate-200 bg-slate-50 text-slate-700 hover:border-blue-300 hover:bg-blue-50"
                }`}
              >
                {chip.label}
              </button>
            );
          })}
        </div>
      </div>

      {resolveError && (
        <div className="flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
          <span>{resolveError}</span>
        </div>
      )}

      {resolving && (
        <div className="flex items-center justify-center gap-3 rounded-2xl border border-blue-200 bg-blue-50/60 p-10 text-sm font-medium text-blue-900">
          <Loader2 className="h-5 w-5 animate-spin text-blue-600" />
          Consultando Biblioteca Digital de la Defensoría Pública y validando vigencia normativa...
        </div>
      )}

      {/* Visor PDF + Metadatos de Vigencia + Buscador de Artículos */}
      {resolvedPdf && !resolving && (
        <div className="space-y-4">
          {/* Aviso de redirección de norma derogada */}
          {resolvedPdf.aviso_redireccion && (
            <div className="flex items-start gap-2 rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-xs text-blue-900">
              <Info className="mt-0.5 h-4 w-4 shrink-0 text-blue-600" />
              <span>{resolvedPdf.aviso_redireccion}</span>
            </div>
          )}

          {/* Panel de Reformas 2025-2026 y Radar CCE/RO */}
          {hasPosteriorUpdates && (
            <div className="space-y-2 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-950">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-start gap-2">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                  <div>
                    <p className="font-semibold">
                      Panel de Reformas 2025–2026 y Modulaciones Posteriores (Registro Oficial / CCE)
                    </p>
                    {resolvedPdf.alerta_reforma_posterior?.mensaje && (
                      <p className="mt-0.5 text-amber-900">
                        {resolvedPdf.alerta_reforma_posterior.mensaje}
                      </p>
                    )}
                  </div>
                </div>
                {resolvedPdf.alerta_reforma_posterior?.url_registro_oficial && (
                  <a
                    href={resolvedPdf.alerta_reforma_posterior.url_registro_oficial}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 rounded-lg border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-amber-900 hover:bg-amber-100"
                  >
                    Ver más reciente <ExternalLink className="h-3 w-3" />
                  </a>
                )}
              </div>

              {resolvedPdf.reformas_posteriores && resolvedPdf.reformas_posteriores.length > 0 && (
                <div className="space-y-1.5 border-t border-amber-200/80 pt-2">
                  {resolvedPdf.reformas_posteriores.map((rf, idx) => (
                    <div
                      key={idx}
                      className="flex flex-wrap items-start justify-between gap-2 rounded-lg border border-amber-200 bg-white/85 px-3 py-2"
                    >
                      <div className="space-y-0.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span
                            className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                              rf.tipo === "SENTENCIA_INCONSTITUCIONALIDAD_CCE"
                                ? "bg-rose-100 text-rose-800"
                                : "bg-amber-100 text-amber-900"
                            }`}
                          >
                            {rf.tipo === "SENTENCIA_INCONSTITUCIONALIDAD_CCE"
                              ? "SENTENCIA CCE"
                              : "REFORMA REGISTRO OFICIAL"}
                          </span>
                          {rf.fecha_publicacion && (
                            <span className="font-mono text-[10px] font-semibold text-slate-600">
                              {rf.fecha_publicacion}
                            </span>
                          )}
                          <span className="font-semibold text-slate-900">
                            {rf.titulo_ley_o_sentencia}
                          </span>
                        </div>
                        {rf.resumen_cambio && (
                          <p className="text-[11px] text-slate-700">{rf.resumen_cambio}</p>
                        )}
                      </div>
                      {rf.url_fuente && (
                        <a
                          href={rf.url_fuente}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex shrink-0 items-center gap-1 text-[11px] font-semibold text-blue-700 hover:underline"
                        >
                          Fuente <ExternalLink className="h-3 w-3" />
                        </a>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Encabezado y Semáforo de Vigencia */}
          <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded bg-slate-900 px-2 py-0.5 text-xs font-bold text-white">
                    {resolvedPdf.sigla}
                  </span>
                  <h3 className="text-base font-bold text-slate-900">
                    {resolvedPdf.nombre_oficial}
                  </h3>
                  <span
                    className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${
                      hasPosteriorUpdates
                        ? "border-amber-300 bg-amber-100 text-amber-950"
                        : "border-emerald-200 bg-emerald-100 text-emerald-800"
                    }`}
                  >
                    <span
                      className={`h-2 w-2 rounded-full ${
                        hasPosteriorUpdates ? "bg-amber-500" : "bg-emerald-500"
                      }`}
                    />
                    {hasPosteriorUpdates ? (
                      "Semáforo Ámbar: Con reformas/modulaciones 2025–2026 posteriores"
                    ) : (
                      <>
                        <CheckCircle2 className="h-3 w-3" />
                        Semáforo Verde: {resolvedPdf.estado_vigencia}
                      </>
                    )}
                  </span>
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-600">
                  <span>
                    <strong>Última reforma en PDF:</strong> {resolvedPdf.ultima_reforma_detectada}
                  </span>
                  {resolvedPdf.fecha_ultima_reforma_pdf && (
                    <span>
                      <strong>Fecha corte PDF:</strong> {resolvedPdf.fecha_ultima_reforma_pdf}
                    </span>
                  )}
                  <span>
                    <strong>Páginas:</strong> {resolvedPdf.total_paginas}
                  </span>
                  <span>
                    <strong>Fuente:</strong> {resolvedPdf.dominio_fuente}
                  </span>
                  {(resolvedPdf.candidatos_evaluados_torneo ?? 0) > 0 && (
                    <span className="rounded bg-blue-50 px-1.5 py-0.5 text-[10px] font-medium text-blue-800">
                      Torneo: {resolvedPdf.candidatos_evaluados_torneo} PDF(s) comparados
                      {(resolvedPdf.candidatos_obsoletos_descartados ?? 0) > 0 &&
                        ` · ${resolvedPdf.candidatos_obsoletos_descartados} obsoleto(s) descartado(s)`}
                    </span>
                  )}
                  {resolvedPdf.desde_cache && (
                    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                      Caché local verificado
                    </span>
                  )}
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => handleResolve(resolvedPdf.slug, true)}
                  disabled={resolving}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Verificar actualización
                </button>
                <button
                  type="button"
                  onClick={handleDownloadPdf}
                  disabled={downloadingPdf}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {downloadingPdf ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Download className="h-3.5 w-3.5" />
                  )}
                  {downloadingPdf ? "Descargando PDF..." : "Descargar PDF"}
                </button>
                <a
                  href={pdfViewerUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
                >
                  Abrir PDF en pestaña nueva <ExternalLink className="h-3.5 w-3.5" />
                </a>
              </div>
            </div>

            {downloadError && (
              <div className="mt-3 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                <AlertTriangle className="h-4 w-4 shrink-0 text-rose-600" />
                <span>{downloadError}</span>
              </div>
            )}
          </div>

          {/* Grid: Buscador interno (artículos y palabras) + Visor PDF embebido de pantalla amplia */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
            {/* Panel izquierdo: Buscador interno de artículos y palabras */}
            <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm lg:col-span-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs font-bold uppercase tracking-wide text-slate-700">
                  Buscador Interno (Artículos / Palabras)
                </p>
              </div>

              <div className="flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-[11px] font-medium">
                {(
                  [
                    { id: "auto", label: "Automático" },
                    { id: "articulo", label: "Por Artículo" },
                    { id: "palabra", label: "Por Palabras" },
                  ] as const
                ).map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => {
                      setSearchMode(tab.id);
                      if (articleQuery.trim()) {
                        handleArticleSearch(undefined, tab.id);
                      }
                    }}
                    className={`flex-1 rounded-md px-2 py-1 transition ${
                      searchMode === tab.id
                        ? "bg-blue-600 text-white shadow-sm"
                        : "text-slate-600 hover:text-slate-900"
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>

              <form onSubmit={handleArticleSearch} className="flex gap-1.5">
                <input
                  type="text"
                  value={articleQuery}
                  onChange={(e) => setArticleQuery(e.target.value)}
                  placeholder={
                    searchMode === "articulo"
                      ? "Ej. Art. 142, 386, 153..."
                      : searchMode === "palabra"
                      ? "Ej. embriaguez, despido intempestivo, alimentos..."
                      : "Ej. Art. 142, embriaguez, despido intempestivo..."
                  }
                  className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
                />
                <button
                  type="submit"
                  disabled={searchingArticle || !articleQuery.trim()}
                  className="shrink-0 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
                >
                  {searchingArticle ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    "Buscar"
                  )}
                </button>
              </form>

              {searchError && (
                <p className="text-xs text-rose-700">{searchError}</p>
              )}

              {matches.length > 0 ? (
                <div className="max-h-[580px] space-y-2 overflow-y-auto pr-1">
                  <p className="text-[11px] font-medium text-slate-500">
                    {matches.length} coincidencia(s) — haz clic para ir a la página:
                  </p>
                  {matches.map((m, idx) => (
                    <button
                      key={idx}
                      type="button"
                      onClick={() => handleJumpToPage(m.pagina)}
                      className={`w-full rounded-lg border p-2.5 text-left text-xs transition ${
                        activePage === m.pagina
                          ? "border-blue-500 bg-blue-50/70"
                          : "border-slate-200 bg-slate-50/50 hover:border-blue-300"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <span className="rounded bg-blue-600 px-2 py-0.5 text-[10px] font-bold text-white">
                          Página {m.pagina}
                        </span>
                        {m.titulo_coincidencia && (
                          <span
                            className={`max-w-[200px] truncate rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                              m.es_definicion_articulo
                                ? "bg-emerald-100 text-emerald-800"
                                : "bg-slate-200/80 text-slate-800"
                            }`}
                          >
                            {m.titulo_coincidencia}
                          </span>
                        )}
                      </div>
                      <p className="mt-1.5 line-clamp-4 text-[11px] text-slate-700">
                        {renderHighlightedSnippet(m.fragmento_contexto, lastSearchedQuery || articleQuery)}
                      </p>
                    </button>
                  ))}
                </div>
              ) : hasSearched ? (
                <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-[11px] text-amber-900">
                  No se encontraron coincidencias para <strong>&laquo;{lastSearchedQuery}&raquo;</strong> en este PDF. Prueba con palabras sueltas o sinónimos jurídicos.
                </p>
              ) : (
                <p className="rounded-lg border border-dashed border-slate-200 bg-slate-50 p-3 text-[11px] text-slate-500">
                  Busca por número de artículo (ej. <code>Art. 142</code>, <code>386</code>) o por palabras clave y frases (ej. <code>estado de embriaguez</code>, <code>despido intempestivo</code>) para saltar directo a su página.
                </p>
              )}
            </div>

            {/* Panel derecho: Visor PDF embebido con fallback automático en móvil o bloqueo */}
            <div className="overflow-hidden rounded-2xl border border-slate-300 bg-slate-800 shadow-sm lg:col-span-8">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-700 bg-slate-900 px-4 py-2 text-xs text-slate-200">
                <span className="truncate font-medium">
                  {resolvedPdf.nombre_oficial} — Página {activePage} de {resolvedPdf.total_paginas}
                </span>
                <div className="flex items-center gap-3">
                  <span className="hidden text-[11px] text-slate-400 sm:inline">
                    Documento oficial verificado
                  </span>
                  <a
                    href={pdfViewerUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 rounded bg-amber-400 px-2.5 py-1 text-[11px] font-bold text-slate-950 hover:bg-amber-300"
                  >
                    Abrir PDF en pestaña nueva <ExternalLink className="h-3 w-3" />
                  </a>
                </div>
              </div>

              {loadingPdfBlob ? (
                <div className="flex h-[520px] flex-col items-center justify-center gap-3 bg-slate-900/95 p-6 text-center text-xs text-slate-200 sm:h-[680px]">
                  <Loader2 className="h-6 w-6 animate-spin text-amber-400" />
                  <p className="font-medium">Cargando documento PDF en el visor seguro...</p>
                </div>
              ) : pdfBlobError || isMobileEmbedBlocked ? (
                <div className="flex min-h-[340px] flex-col items-center justify-center gap-4 bg-slate-900 p-8 text-center text-xs text-slate-200 sm:min-h-[460px]">
                  <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-amber-400/20 text-amber-400">
                    <FileText className="h-6 w-6" />
                  </div>
                  <div className="max-w-md space-y-1.5">
                    <p className="text-sm font-bold text-white">
                      {pdfBlobError
                        ? "Vista previa embebida no disponible"
                        : "Visor optimizado para navegador móvil / tablet"}
                    </p>
                    <p className="text-slate-300">
                      {pdfBlobError ||
                        "En dispositivos móviles muchos navegadores bloquean los visores PDF integrados dentro de marcos. Abre el cuerpo legal directamente en una pestaña nueva (Página " +
                          activePage +
                          ") o descárgalo a tu dispositivo."}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center justify-center gap-2.5">
                    <a
                      href={pdfViewerUrl}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-2 rounded-xl bg-amber-400 px-5 py-2.5 text-xs font-bold text-slate-950 shadow-sm hover:bg-amber-300"
                    >
                      <ExternalLink className="h-4 w-4" />
                      Abrir PDF en pestaña nueva
                    </a>
                    <button
                      type="button"
                      onClick={handleDownloadPdf}
                      disabled={downloadingPdf}
                      className="inline-flex items-center gap-2 rounded-xl border border-slate-600 bg-slate-800 px-4 py-2.5 text-xs font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
                    >
                      {downloadingPdf ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : (
                        <Download className="h-4 w-4" />
                      )}
                      {downloadingPdf ? "Descargando..." : "Descargar PDF"}
                    </button>
                  </div>
                </div>
              ) : (
                <object
                  key={`${resolvedPdf.slug}-${activePage}-${viewerNonce}`}
                  data={pdfViewerUrl}
                  type="application/pdf"
                  className="h-[680px] w-full bg-slate-100"
                >
                  <iframe
                    key={`iframe-${resolvedPdf.slug}-${activePage}-${viewerNonce}`}
                    src={pdfViewerUrl}
                    title={resolvedPdf.nombre_oficial}
                    className="h-[680px] w-full border-0 bg-slate-100"
                  />
                  <div className="p-8 text-center text-xs text-slate-200">
                    Tu navegador bloqueó la vista previa integrada del PDF.{" "}
                    <a
                      href={pdfViewerUrl}
                      target="_blank"
                      rel="noreferrer"
                      className="ml-1 inline-flex items-center gap-1 rounded-lg bg-amber-400 px-3 py-1.5 font-bold text-slate-950"
                    >
                      Abrir PDF en pestaña nueva <ExternalLink className="h-3 w-3" />
                    </a>
                  </div>
                </object>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
