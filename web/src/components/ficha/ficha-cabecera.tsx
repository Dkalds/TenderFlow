"use client";

import * as React from "react";
import Link from "next/link";
import {
  ChevronDown,
  ClipboardList,
  Columns3,
  ExternalLink,
  Flag,
  Link2,
  Loader2,
  MessageSquareText,
} from "lucide-react";
import { toast } from "@/lib/toast";
import { CotaScore } from "@/components/console/chip-banda";
import { DossierBoton, OportunidadBoton, useDossier, useExtraerPliego } from "@/components/ficha/ficha-oportunidad";
import { CompararBoton, useMarcarParaComparar } from "@/components/pliego/comparar-boton";
import { ReportarDatoDialog } from "@/components/pliego/reportar-dato";
import { RecurridoBadge } from "@/components/resoluciones-block";
import { SeguirBoton } from "@/components/seguir-boton";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { GlosarioHint } from "@/components/ui/glosario-hint";
import { StatusBadge } from "@/components/ui/status-badge";
import { useAsistente } from "@/lib/asistente-store";
import { fuenteLinkLabel } from "@/lib/fuentes";
import { ICONO_CONCEPTO } from "@/lib/iconos";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { riesgoLabel } from "@/lib/riesgos";
import { urlHttp } from "@/lib/url-http";
import { cn } from "@/lib/utils";

const IconoPliego = ICONO_CONCEPTO.investigar;
const IconoExportar = ICONO_CONCEPTO.exportar;
// El mismo que en `guion-oferta.tsx`. No está en `lib/iconos.ts` porque ese mapa
// lo carga cada pantalla y este icono solo sale en la ficha.
const IconoGuion = ClipboardList;

/** La sección del guion en la ficha completa. */
export const ANCLA_GUION = "ficha-guion";

/**
 * La cabecera de la ficha de una licitación, en piezas: la comparten el
 * inspector de /detalle y la ficha completa, que las colocan distinto pero
 * tienen que decir lo mismo.
 */

/** Estado, aviso de recurrida y expediente. */
export function FichaEstado({ licitacion: l, className }: { licitacion: LicitacionDetail; className?: string }) {
  return (
    <div className={cn("flex min-w-0 flex-wrap items-center gap-2", className)}>
      <StatusBadge value={l.estado} kind="estado" showIcon />
      {/* F1.8 — «Evaluación» no dice que ya no se puede presentar. */}
      <GlosarioHint termino={l.estado ?? undefined} />
      <RecurridoBadge licitacionId={l.id_externo} />
      <span className="text-tf-micro text-muted-foreground truncate font-mono">{l.expediente ?? l.id_externo}</span>
    </div>
  );
}

/** Quién licita y dónde, justo bajo el título. */
export function FichaOrgano({ licitacion: l, className }: { licitacion: LicitacionDetail; className?: string }) {
  const lugar = [l.provincia, l.ccaa].filter(Boolean).join(", ");
  if (!l.organo_contratacion && !lugar) return null;
  return (
    <p className={cn("text-tf-body text-muted-foreground flex flex-wrap items-baseline gap-x-1.5", className)}>
      {/* Al perfil del órgano en Mercado: quién le gana, cuánto adjudica y
          cuándo. Es el enlace de siempre a ese perfil (`organo_q`). */}
      {l.organo_contratacion && (
        <Link
          href={`/mercado?vista=organos&organo_q=${encodeURIComponent(l.organo_contratacion)}`}
          className="text-foreground decoration-divider hover:text-primary hover:decoration-primary font-medium underline underline-offset-2"
        >
          {l.organo_contratacion}
        </Link>
      )}
      {l.organo_contratacion && lugar && <span aria-hidden="true">·</span>}
      {lugar && <span>{lugar}</span>}
    </p>
  );
}

/**
 * Los avisos del score, a la vista desde la cabecera. Aviso y no alarma: un
 * riesgo es algo que leer antes de decidir, no un fallo (el mismo tono que en
 * el desglose del Radar).
 */
export function FichaAvisos({ flags }: { flags: string[] | undefined }) {
  if (!flags || flags.length === 0) return null;
  return (
    <ul aria-label="Avisos de la puntuación" className="flex flex-wrap gap-1.5">
      {flags.map((flag) => (
        <li key={flag}>
          <Badge variant="warning" size="sm">
            {riesgoLabel(flag)}
          </Badge>
        </li>
      ))}
    </ul>
  );
}

const CLASES_SEGUIR = {
  base: cn(buttonVariants({ variant: "outline", size: "sm" }), "tf-pressable flex-none"),
  activo: "border-primary-line-strong bg-primary-selected text-primary hover:bg-primary-soft hover:text-primary",
  inactivo: "",
};

function EnCurso({ children }: { children: React.ReactNode }) {
  return (
    <Button type="button" variant="outline" size="sm" disabled aria-busy>
      <Loader2 className="animate-spin" aria-hidden="true" />
      {children}
    </Button>
  );
}

/** La puntuación en su cota, a la derecha del título. Sin puntuar no pinta nada: la ficha no la inventa. */
export function FichaCota({ licitacion: l, className }: { licitacion: LicitacionDetail; className?: string }) {
  if (l.score == null) return null;
  return (
    <p className={cn("flex flex-none flex-col items-center gap-1", className)}>
      <span className="sr-only">Puntuación</span>
      <CotaScore score={l.score} banda={l.band} size="lg" />
      {l.band && <span className="text-tf-meta text-muted-foreground font-medium">{l.band}</span>}
    </p>
  );
}

/**
 * Lo que se hace con la licitación, en cuatro pesos: abrir la oportunidad es LA
 * acción; el guion de la oferta va a su lado, teñido, porque es lo que ayuda a
 * prepararla y vive más abajo; seguirla y preguntar a la IA, después; lo menos
 * frecuente (comparar, extraer el pliego, compartir, el dossier y reportar un
 * dato) espera en «Más acciones». Lo que está en marcha o ya marcado sale del
 * menú: ahí dentro no se vería. Con `conFuente` (la ficha completa), el dossier
 * y el enlace al portal de origen quedan a la vista.
 *
 * El guion no se genera desde aquí, que gasta presupuesto de IA: el botón lleva
 * a su sitio, en la ficha completa con un ancla y en el inspector con `onGuion`.
 *
 * «Preguntar a la IA» abre el asistente único con este expediente como
 * contexto, desde el inspector y desde la ficha completa por igual.
 */
export function FichaAcciones({
  licitacion: l,
  onGuion,
  conFuente = false,
  claseFuente,
  className,
}: {
  licitacion: LicitacionDetail;
  /** Abre el guion donde es una pestaña; sin él, el botón es un enlace a `ANCLA_GUION`. */
  onGuion?: () => void;
  conFuente?: boolean;
  /** Clases del enlace al portal (p. ej. esconderlo en móvil, donde va al pie). */
  claseFuente?: string;
  className?: string;
}) {
  const copiarEnlace = React.useCallback(async () => {
    const url = `${window.location.origin}/detalle?lic=${encodeURIComponent(l.id_externo)}`;
    try {
      await navigator.clipboard.writeText(url);
      toast.success("Enlace copiado al portapapeles");
    } catch {
      toast.error("No se pudo copiar el enlace");
    }
  }, [l.id_externo]);
  const comparacion = useMarcarParaComparar(l.id_externo, l.titulo);
  const pliego = useExtraerPliego(l.id_externo);
  const dossier = useDossier(l.id_externo);
  const [reportando, setReportando] = React.useState(false);
  const disparador = React.useRef<HTMLButtonElement>(null);
  const abrirAsistente = useAsistente((s) => s.abrir);
  // La URL del anuncio la escribe quien publica: sin http(s), no hay botón.
  const fuente = urlHttp(l.url);
  const preguntar = () =>
    abrirAsistente({
      contexto: {
        expedientes: [{ id: l.id_externo, titulo: l.titulo ?? l.id_externo }],
        origen: "ficha",
      },
    });

  const guion = (
    <>
      <IconoGuion aria-hidden="true" />
      Guion de la oferta
    </>
  );

  return (
    <div className={cn("flex flex-wrap items-center gap-2", className)}>
      <OportunidadBoton licitacionId={l.id_externo} />
      {onGuion ? (
        <Button type="button" variant="tinted" size="sm" onClick={onGuion}>
          {guion}
        </Button>
      ) : (
        <Button asChild variant="tinted" size="sm">
          <a href={`#${ANCLA_GUION}`}>{guion}</a>
        </Button>
      )}
      {/* El control único de seguimiento (ADR-031 §C): el mismo de la estrella
          de la tabla, así que marcar aquí la enciende allí. */}
      <SeguirBoton
        targetType="licitacion"
        targetId={l.id_externo}
        icono="estrella"
        nombreAccesible="visible"
        clases={CLASES_SEGUIR}
      />
      <Button type="button" variant="outline" size="sm" onClick={preguntar}>
        <MessageSquareText aria-hidden="true" />
        Preguntar a la IA
      </Button>
      {conFuente && <DossierBoton licitacionId={l.id_externo} />}
      {conFuente && fuente && (
        <Button asChild variant="outline" size="sm" className={claseFuente}>
          <a href={fuente} target="_blank" rel="noopener noreferrer">
            {fuenteLinkLabel(l.fuente, fuente)}
            <ExternalLink aria-hidden="true" />
            <AvisoPestanaNueva />
          </a>
        </Button>
      )}
      {comparacion.marcado && <CompararBoton id={l.id_externo} titulo={l.titulo} />}
      {pliego.extrayendo && <EnCurso>Extrayendo pliego…</EnCurso>}
      {dossier.generando && <EnCurso>Generando dossier…</EnCurso>}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button ref={disparador} type="button" variant="ghost" size="sm" className="text-muted-foreground">
            Más acciones
            <ChevronDown aria-hidden="true" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="min-w-48">
          {!comparacion.marcado && (
            <DropdownMenuItem onSelect={comparacion.alternar}>
              <Columns3 aria-hidden="true" />
              Comparar
            </DropdownMenuItem>
          )}
          {pliego.disponible && (
            <DropdownMenuItem onSelect={() => void pliego.extraer()}>
              <IconoPliego aria-hidden="true" />
              Extraer pliego
            </DropdownMenuItem>
          )}
          {!conFuente && !dossier.generando && (
            <DropdownMenuItem onSelect={() => void dossier.descargar()}>
              <IconoExportar aria-hidden="true" />
              Dossier PDF
            </DropdownMenuItem>
          )}
          <DropdownMenuItem onSelect={() => void copiarEnlace()}>
            <Link2 aria-hidden="true" />
            Copiar enlace
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => setReportando(true)}>
            <Flag aria-hidden="true" />
            Reportar dato
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {/* Fuera del menú: dentro se desmontaría al cerrarse. */}
      {reportando && (
        <ReportarDatoDialog
          licitacionId={l.id_externo}
          onClose={() => {
            setReportando(false);
            // La opción que lo abrió ya no existe: el foco vuelve al menú.
            requestAnimationFrame(() => disparador.current?.focus());
          }}
        />
      )}
    </div>
  );
}
