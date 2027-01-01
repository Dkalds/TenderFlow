"use client";

/**
 * Una licitación dentro de la lista de resultados por palabras.
 *
 * A la izquierda, lo que decide si merece el clic —estado, plazo, comunidad, importe— y qué hacer
 * con ella. A la derecha, **por qué salió**: el fragmento de su pliego, la página donde está y las
 * demás que también lo dicen. Sin pasaje es una sola columna, con la descripción donde casa.
 *
 * No enseña un porcentaje de relevancia: sería relativo al primer resultado de la misma lista, y el
 * primero saldría siempre al 100 % aunque no tuviera nada que ver. Dónde casa y qué falta dicen lo
 * mismo sin fingir una medida.
 */

import dynamic from "next/dynamic";
import { useId, useState } from "react";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { ExternalLink } from "lucide-react";
import { ROTULO_DATO, SUPERFICIE_PANEL } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import type { EvidenceRef } from "@/lib/api-types";
import { urlHttp } from "@/lib/url-http";
import { cn, formatCurrency, formatDate } from "@/lib/utils";
import { TextoResaltado } from "../_lib/highlight";
import type { PaginasPliego } from "../_lib/mural";
import { plazoDe } from "../_lib/plazo";
import { soloPorSignificado as esSoloPorSignificado } from "../_lib/grupos";
import type { SearchResult } from "../_lib/types";
import { AccionesExpediente } from "./acciones-expediente";
import { TiraPaginas } from "./mural-pliegos";

const PaginaPliegoDialog = dynamic(() =>
  import("@/components/pliego/pagina-pliego-dialog").then((modulo) => modulo.PaginaPliegoDialog),
);

/** Nombre legible de la clase de documento de un pasaje. */
const CLASE_DE_PLIEGO: Record<string, string> = {
  legal: "Pliego administrativo",
  technical: "Pliego técnico",
  additional: "Documento adicional",
};
/** Las demás páginas que se ofrecen; con más, la lista ya no se lee. */
const MAX_PAGINAS = 8;

function origenDelPasaje(pasaje: NonNullable<SearchResult["pasaje"]>, soloPorSignificado: boolean): string {
  // Un resultado que llegó solo por significado trae el fragmento más parecido,
  // sin términos que resaltar ni documento de origen.
  if (soloPorSignificado) return "Fragmento parecido del pliego";
  const partes = [
    (pasaje.tipo && CLASE_DE_PLIEGO[pasaje.tipo]) || "Pliego",
    pasaje.filename,
    pasaje.page_number != null ? `p. ${pasaje.page_number}` : null,
  ];
  return partes.filter(Boolean).join(" · ");
}

/**
 * La descripción de muchos anuncios es el título otra vez: así no explica por
 * qué salió. Si detrás del título hay algo que casa, sí se enseña.
 */
function repiteElTitulo({ titulo, extracto }: SearchResult): boolean {
  const limpio = (texto: string) => texto.toLowerCase().replace(/[\s….]+$/, "");
  const delTitulo = limpio(titulo ?? "");
  const delExtracto = limpio(extracto.map((t) => t.texto).join(""));
  if (!delTitulo || !delExtracto) return false;
  if (delTitulo.startsWith(delExtracto)) return true;
  if (!delExtracto.startsWith(delTitulo)) return false;
  let hasta = 0;
  return !extracto.some((t) => {
    hasta += t.texto.length;
    return t.resaltado && hasta > delTitulo.length;
  });
}

interface Props {
  result: SearchResult;
  /** Las páginas de sus pliegos donde está lo buscado, si se miraron. */
  pliegos?: readonly PaginasPliego[];
  /** Nivel del título: `h4` cuando la lista va partida en grupos con su `h3`. */
  nivel?: "h3" | "h4";
  /** Es el que señala el mural de la banda. */
  activo?: boolean;
  /** Las páginas de su pliego, dibujadas: donde no está el mural. */
  conTira?: boolean;
  /** Marcado para preguntarle al asistente por él. */
  marcado: boolean;
  /** Ya hay tres marcados y este no es uno de ellos. */
  sinHueco: boolean;
  onAlternar: (result: SearchResult) => void;
}

export function InvestigadorResultCard({
  result,
  pliegos = [],
  nivel: Titulo = "h3",
  activo = false,
  conTira = true,
  marcado,
  sinHueco,
  onAlternar,
}: Props) {
  const idTitulo = useId();
  const plazo = plazoDe(result.fecha_limite);
  const fuente = urlHttp(result.url);
  const tecnologias = (result.tecnologia ?? "")
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean);
  const enAnuncio = result.coincide_en.includes("anuncio");
  const soloEnPliego = result.coincide_en.includes("pliego") && !enAnuncio;
  const porSignificado = result.coincide_en.includes("significado");
  const soloPorSignificado = esSoloPorSignificado(result);
  const conPasaje = result.pasaje !== null && result.pasaje.tramos.length > 0;

  return (
    <article
      aria-labelledby={idTitulo}
      tabIndex={-1}
      data-expediente={result.id_externo}
      className={cn(
        SUPERFICIE_PANEL,
        "@container scroll-mt-4 overflow-clip p-0 focus-visible:outline-none",
        activo && "border-muted-foreground",
        marcado && "border-primary",
      )}
    >
      <div className={cn("grid", conPasaje && "@min-[52rem]:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)]")}>
        <div className="min-w-0 p-4">
          <div className="flex items-start justify-between gap-3">
            {/* Tres líneas como mucho: hay anuncios cuyo «título» es el objeto del
                contrato entero, con sus seis lotes, y uno solo ocupaba la pantalla. */}
            <Titulo id={idTitulo} className="font-display text-tf-lede line-clamp-3 min-w-0 font-semibold text-pretty">
              <EnlaceFicha idExterno={result.id_externo} className="hover:underline">
                <TextoResaltado tramos={result.titulo_tramos} alternativa={result.titulo ?? "Sin título"} />
              </EnlaceFicha>
            </Titulo>
            {result.estado && <StatusBadge value={result.estado} className="flex-none" />}
          </div>

          <p className="text-tf-meta text-muted-foreground mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5">
            {result.organo_contratacion && <span className="min-w-0 truncate">{result.organo_contratacion}</span>}
            {result.ccaa && <span>{result.ccaa}</span>}
            {plazo && <span className={cn(!plazo.vencido && "text-foreground font-medium")}>{plazo.texto}</span>}
            {result.fecha_publicacion && <span>Publicada el {formatDate(result.fecha_publicacion)}</span>}
          </p>

          {result.importe != null && (
            <p className="font-display text-tf-title tf-tnum mt-2">{formatCurrency(result.importe)}</p>
          )}

          {result.extracto.length > 0 && !repiteElTitulo(result) && (
            <p className="text-tf-body text-muted-foreground mt-2 max-w-[90ch] text-pretty">
              <TextoResaltado tramos={result.extracto} />
            </p>
          )}

          <div className="mt-2.5 flex flex-wrap items-center gap-1.5 empty:hidden">
            {soloEnPliego && (
              <Badge variant="info" size="sm">
                Coincide en el pliego
              </Badge>
            )}
            {/* Llegó por la similitud de significado: no usa (todas) tus palabras,
                o además de usarlas se parece. */}
            {porSignificado && (
              <Badge variant="info" size="sm">
                {soloPorSignificado ? "Parecido por significado" : "También por significado"}
              </Badge>
            )}
            {tecnologias.map((t) => (
              <Badge key={t} variant="outline" size="sm">
                {t}
              </Badge>
            ))}
            {result.terminos_ausentes.length > 0 && (
              <span className="text-tf-meta text-muted-foreground">
                Falta: {result.terminos_ausentes.map((t) => `«${t}»`).join(", ")}
              </span>
            )}
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-1.5">
            <AccionesExpediente
              idExterno={result.id_externo}
              marcado={marcado}
              sinHueco={sinHueco}
              onAlternar={() => onAlternar(result)}
            />
            {fuente && (
              <Button asChild variant="ghost" size="sm" className="h-9 max-md:h-11">
                <a href={fuente} target="_blank" rel="noopener noreferrer">
                  Ver en la fuente
                  <ExternalLink aria-hidden="true" />
                </a>
              </Button>
            )}
          </div>
        </div>
        {conPasaje && (
          <Pasaje result={result} pliegos={pliegos} conTira={conTira} soloPorSignificado={soloPorSignificado} />
        )}
      </div>
    </article>
  );
}

/** Lo que dice el pliego, dónde, y en qué otras páginas lo dice. */
function Pasaje({
  result,
  pliegos,
  conTira,
  soloPorSignificado,
}: {
  result: SearchResult;
  pliegos: readonly PaginasPliego[];
  conTira: boolean;
  soloPorSignificado: boolean;
}) {
  const [cita, setCita] = useState<EvidenceRef | null>(null);
  const { pasaje } = result;
  if (!pasaje) return null;
  const { documento_id, page_number } = pasaje;
  const ver = (documento: number, pagina: number) =>
    setCita({ documento_id: documento, page_number: pagina, quote: "", ocr: false });
  const citado = pliegos.find((p) => p.documento_id === documento_id);
  const otras = pliegos.flatMap((p) =>
    p.con_todo
      .filter((pagina) => p.documento_id !== documento_id || pagina !== page_number)
      .map((pagina) => ({ pliego: p, pagina })),
  );
  const vistas = otras.slice(0, MAX_PAGINAS);

  return (
    <div className="bg-background border-divider min-w-0 space-y-3 border-t p-4 @min-[52rem]:border-t-0 @min-[52rem]:border-l">
      <blockquote className="bg-card border-divider text-tf-body rounded-md border px-4 py-3 text-pretty">
        <TextoResaltado tramos={pasaje.tramos} />
      </blockquote>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <p className={cn(ROTULO_DATO, "min-w-0 break-words")}>{origenDelPasaje(pasaje, soloPorSignificado)}</p>
        {documento_id != null && page_number != null && (
          <Button
            type="button"
            variant="link"
            size="sm"
            className="px-0 max-md:h-11"
            onClick={() => ver(documento_id, page_number)}
          >
            Ver en el pliego, p. {page_number}
          </Button>
        )}
      </div>
      {conTira && citado && <TiraPaginas pliego={citado} resultado={result} />}
      {vistas.length > 0 && (
        <div className="text-tf-meta text-muted-foreground flex flex-wrap items-center gap-x-2 gap-y-1">
          <span>También lo dicen</span>
          {vistas.map(({ pliego, pagina }, i) => {
            const clase = CLASE_DE_PLIEGO[pliego.tipo] ?? "Pliego";
            const cambia =
              pliego.documento_id !== (i === 0 ? documento_id : vistas[i - 1].pliego.documento_id) ? clase : null;
            return (
              <span key={`${pliego.documento_id}-${pagina}`} className="flex items-center gap-2">
                {cambia && <span>{cambia.toLowerCase()}</span>}
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="tf-tnum max-md:h-11"
                  aria-label={`${clase}, página ${pagina}`}
                  onClick={() => ver(pliego.documento_id, pagina)}
                >
                  p. {pagina}
                </Button>
              </span>
            );
          })}
          {otras.length > vistas.length && <span>y {otras.length - vistas.length} más</span>}
        </div>
      )}
      {cita && <PaginaPliegoDialog licitacionId={result.id_externo} cita={cita} onClose={() => setCita(null)} />}
    </div>
  );
}
