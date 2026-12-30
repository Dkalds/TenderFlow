"use client";

/**
 * Una licitación dentro de la lista de resultados.
 *
 * Enseña lo que decide si merece el clic —estado, plazo, comunidad, importe— y
 * **por qué salió**: el título con lo que casa marcado, el fragmento de la
 * descripción o del pliego donde está, y los términos que le faltan.
 *
 * Lo que ya no enseña: el porcentaje de relevancia con su «Alta/Media/Baja».
 * Era relativo al primer resultado de la misma lista, así que el primero salía
 * siempre «Alta · 100 %» aunque no tuviera nada que ver, y los del último
 * recurso, todos «Baja · 20 %». Dónde casa y qué falta dicen lo mismo sin
 * fingir una medida.
 */

import { useId } from "react";
import Link from "next/link";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { ExternalLink } from "lucide-react";
import { Panel, ROTULO_DATO } from "@/components/console/panel";
import { SeguirBoton } from "@/components/seguir-boton";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import { useAbrirOportunidad } from "@/hooks/use-abrir-oportunidad";
import { useLicitacionesConPursuit } from "@/hooks/use-pursuits";
import { urlHttp } from "@/lib/url-http";
import { cn, formatCurrency, formatDate } from "@/lib/utils";
import { TextoResaltado } from "../_lib/highlight";
import { plazoDe } from "../_lib/plazo";
import { soloPorSignificado as esSoloPorSignificado } from "../_lib/grupos";
import type { SearchResult } from "../_lib/types";

/** Nombre legible de la clase de documento de un pasaje. */
const CLASE_DE_PLIEGO: Record<string, string> = {
  legal: "Pliego administrativo",
  technical: "Pliego técnico",
  additional: "Documento adicional",
};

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

const MOTIVO_SIN_HUECO = "El asistente lee como mucho tres expedientes a la vez";

/** «Seguir» con la piel de las demás acciones de la tarjeta. */
const CLASES_SEGUIR = {
  base: buttonVariants({ variant: "ghost", size: "sm" }),
  activo: "text-primary",
  inactivo: "",
};

/** Lo que se hace con lo encontrado: llevarlo al equipo, o ir a la oportunidad que ya tiene. */
function OportunidadAccion({ licitacionId }: { licitacionId: string }) {
  // Una sola consulta para toda la lista: la clave es la misma en cada tarjeta.
  const { data: conOportunidad } = useLicitacionesConPursuit();
  const { abrir, abriendo } = useAbrirOportunidad(licitacionId);
  const existente = conOportunidad?.get(licitacionId);

  if (existente != null) {
    return (
      <Button asChild variant="ghost" size="sm">
        <Link href={`/oportunidades/${existente}`}>Ver oportunidad</Link>
      </Button>
    );
  }
  return (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      onClick={() => void abrir()}
      disabled={abriendo}
      aria-busy={abriendo}
    >
      {abriendo ? "Abriendo…" : "Abrir oportunidad"}
    </Button>
  );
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
  /** Nivel del título: `h4` cuando la lista va partida en grupos con su `h3`. */
  nivel?: "h3" | "h4";
  /** Marcado para preguntarle al asistente por él. */
  marcado: boolean;
  /** Ya hay tres marcados y este no es uno de ellos. */
  sinHueco: boolean;
  onAlternar: (result: SearchResult) => void;
}

export function InvestigadorResultCard({ result, nivel: Titulo = "h3", marcado, sinHueco, onAlternar }: Props) {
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
  const idMotivo = useId();

  return (
    <Panel tono={marcado ? "accent" : undefined}>
      <div className="flex items-start justify-between gap-3">
        {/* Tres líneas como mucho: hay anuncios cuyo «título» es el objeto del
            contrato entero, con sus seis lotes, y uno solo ocupaba la pantalla. */}
        <Titulo className="font-display text-tf-lede line-clamp-3 min-w-0 font-semibold text-pretty">
          <EnlaceFicha idExterno={result.id_externo} className="hover:underline">
            <TextoResaltado tramos={result.titulo_tramos} alternativa={result.titulo ?? "Sin título"} />
          </EnlaceFicha>
        </Titulo>
        {result.estado && <StatusBadge value={result.estado} className="flex-none" />}
      </div>

      <p className="text-tf-meta text-muted-foreground mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5">
        {result.organo_contratacion && <span className="min-w-0 truncate">{result.organo_contratacion}</span>}
        {result.ccaa && <span>{result.ccaa}</span>}
        {result.importe != null && (
          <span className="tf-tnum text-foreground font-medium">{formatCurrency(result.importe)}</span>
        )}
        {plazo && <span className={cn(!plazo.vencido && "text-foreground font-medium")}>{plazo.texto}</span>}
        {result.fecha_publicacion && <span>Publicada el {formatDate(result.fecha_publicacion)}</span>}
      </p>

      {result.extracto.length > 0 && !repiteElTitulo(result) && (
        <p className="text-tf-body text-muted-foreground mt-2 max-w-[90ch] text-pretty">
          <TextoResaltado tramos={result.extracto} />
        </p>
      )}

      {result.pasaje && result.pasaje.tramos.length > 0 && (
        <div className="bg-background mt-3 max-w-[90ch] rounded-md px-3 py-2">
          <p className={ROTULO_DATO}>{origenDelPasaje(result.pasaje, soloPorSignificado)}</p>
          <p className="text-tf-body mt-0.5 text-pretty">
            <TextoResaltado tramos={result.pasaje.tramos} />
          </p>
        </div>
      )}

      <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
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
        <div className="ml-auto flex flex-wrap items-center gap-1">
          {/* El mismo control de la ficha y del Radar (ADR-031 §C). */}
          <SeguirBoton
            targetType="licitacion"
            targetId={result.id_externo}
            nombreAccesible="visible"
            clases={CLASES_SEGUIR}
          />
          <OportunidadAccion licitacionId={result.id_externo} />
          {/* Sin hueco no se deshabilita con `disabled`: un botón deshabilitado
              no recibe foco, y con teclado o lector de pantalla no se llegaba
              al porqué. `aria-disabled` lo deja enfocable y el motivo va
              asociado como descripción. */}
          <Button
            type="button"
            variant={marcado ? "secondary" : "ghost"}
            size="sm"
            aria-pressed={marcado}
            aria-disabled={sinHueco || undefined}
            aria-describedby={sinHueco ? idMotivo : undefined}
            title={sinHueco ? MOTIVO_SIN_HUECO : undefined}
            className={cn(sinHueco && "cursor-not-allowed opacity-50")}
            onClick={() => {
              if (!sinHueco) onAlternar(result);
            }}
          >
            {marcado ? "Quitar del asistente" : "Preguntar por este"}
          </Button>
          {sinHueco && (
            <span id={idMotivo} className="sr-only">
              {MOTIVO_SIN_HUECO}
            </span>
          )}
          {fuente && (
            <Button asChild variant="ghost" size="sm">
              <a href={fuente} target="_blank" rel="noopener noreferrer">
                Ver en la fuente
                <ExternalLink aria-hidden="true" />
              </a>
            </Button>
          )}
        </div>
      </div>
    </Panel>
  );
}
