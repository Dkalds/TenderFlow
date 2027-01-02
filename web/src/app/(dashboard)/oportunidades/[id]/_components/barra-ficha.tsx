"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { ArrowLeft, Ellipsis, MessageSquare, MessageSquareText } from "lucide-react";
import { useTeclasPestanas } from "@/components/console/pestanas";
import { MARCO } from "@/components/layout/marco";
import { loteEtiqueta, PursuitLoteBadge } from "@/components/pursuits/pursuit-presenters";
import { Button, buttonVariants } from "@/components/ui/button";
import { Pista } from "@/components/ui/pista";
import { useLicitacion } from "@/hooks/use-licitacion";
import { usePursuitChecklist } from "@/hooks/use-pursuit-checklist";
import { resumenKit, usePursuitKit } from "@/hooks/use-pursuit-kit";
import { useAsistente } from "@/lib/asistente-store";
import { cn } from "@/lib/utils";
import { cifrasDeVistas, type CifraVista } from "../_lib/cifras-vistas";
import { cuantos } from "../_lib/frase-fase";
import { NOMBRE_VISTA, VISTAS, type Vista } from "../_lib/vistas";
import { useFicha } from "./ficha-contexto";

/** El botón recibe el foco al cerrar la conversación y los diálogos del menú. */
export const ID_CONVERSACION = "ficha-conversacion";

const ICONO = "text-foreground size-11 flex-none md:size-9";

// Trae Radix; mientras llega, el botón está pero no abre.
const MenuFicha = dynamic(() => import("./menu-ficha").then((modulo) => modulo.MenuFicha), {
  loading: () => (
    <Button type="button" variant="ghost" size="icon" className={ICONO} aria-label="Más acciones" disabled>
      <Ellipsis aria-hidden="true" />
    </Button>
  ),
});

function Pestana({
  vista,
  cifra,
  activa,
  onIr,
  onKeyDown,
}: {
  vista: Vista;
  cifra: CifraVista | null;
  activa: boolean;
  onIr: () => void;
  onKeyDown: (event: React.KeyboardEvent<HTMLElement>) => void;
}) {
  return (
    <button
      type="button"
      role="tab"
      id={`ficha-tab-${vista}`}
      aria-controls={activa ? `ficha-panel-${vista}` : undefined}
      aria-selected={activa}
      tabIndex={activa ? 0 : -1}
      onKeyDown={onKeyDown}
      onClick={onIr}
      className={cn(
        "text-tf-meta xl:text-tf-body inline-flex min-h-12 min-w-0 flex-auto cursor-pointer flex-col items-center justify-center rounded-md px-1 font-semibold whitespace-nowrap transition-colors lg:min-h-10 lg:px-3 xl:min-h-9 xl:flex-row xl:gap-2",
        activa ? "bg-rail-foreground text-rail" : "text-rail-foreground hover:bg-rail",
      )}
    >
      {NOMBRE_VISTA[vista]} {/* Sin cifra el hueco se queda, para que las cinco casen. */}
      <span
        className={cn(
          "tf-tnum text-tf-micro xl:text-tf-meta max-w-full truncate font-medium empty:h-4 xl:empty:hidden",
          activa ? "text-rail" : cifra?.falta ? "text-sol" : "text-rail-muted",
        )}
      >
        {cifra ? (
          <>
            <span aria-hidden="true">{cifra.corta}</span>
            <span className="sr-only">{cifra.larga}</span>
          </>
        ) : null}
      </span>
    </button>
  );
}

/**
 * La barra que no se va: de quién es, las cinco vistas con cómo está cada una y
 * lo que se puede pedir desde cualquiera.
 */
export function BarraFicha({ onConversacion }: { onConversacion: () => void }) {
  const { pursuit, vista, irA } = useFicha();
  const contraste = usePursuitChecklist(pursuit.id).data;
  const kit = usePursuitKit(pursuit.id).data;
  const licitacion = useLicitacion(pursuit.licitacion_id).data;
  const preguntar = useAsistente((estado) => estado.abrir);
  const { ref, onKeyDown } = useTeclasPestanas(VISTAS, vista, (destino) => irA(destino));
  const cifras = cifrasDeVistas({ pursuit, contraste, kit: kit && resumenKit(kit), licitacion });
  const mensajes = pursuit.comments_count ?? 0;
  const organo = pursuit.tender_organo ?? `Referencia ${pursuit.licitacion_id}`;

  return (
    <header
      className={cn(
        MARCO,
        // Con muy poco alto (zoom al 400 %) se va al desplazar: pegada, dejaba 36 px para leer.
        "sticky top-0 z-20 flex flex-wrap items-center gap-x-3 gap-y-1 px-2 py-1.5 md:px-4 md:py-2 lg:flex-nowrap [@media(max-height:24rem)]:static",
      )}
    >
      <div className="flex min-w-0 flex-1 items-center gap-1">
        <Link
          href="/oportunidades"
          aria-label="Volver a Oportunidades"
          className={buttonVariants({ variant: "ghost", size: "icon", className: ICONO })}
        >
          <ArrowLeft aria-hidden="true" />
        </Link>
        <Pista contenido={organo}>
          <p className="font-display text-tf-lede min-w-0 truncate font-semibold">{organo}</p>
        </Pista>
        {/* Dos oportunidades del mismo expediente solo se distinguen por el lote. */}
        {loteEtiqueta(pursuit) ? (
          <span className="max-w-40 min-w-0 flex-none truncate max-md:max-w-24">
            <PursuitLoteBadge pursuit={pursuit} />
          </span>
        ) : null}
      </div>

      <div
        ref={ref}
        role="tablist"
        aria-label="Vistas de la oportunidad"
        className="bg-rail-hover flex flex-none gap-0.5 rounded-xl p-1 max-lg:order-last max-lg:w-full"
      >
        {VISTAS.map((destino) => (
          <Pestana
            key={destino}
            vista={destino}
            cifra={cifras[destino]}
            activa={destino === vista}
            onIr={() => irA(destino)}
            onKeyDown={onKeyDown}
          />
        ))}
      </div>

      <div className="flex flex-none items-center justify-end gap-0.5 xl:flex-1">
        <Button
          id={ID_CONVERSACION}
          type="button"
          variant="ghost"
          className="text-foreground h-11 gap-1.5 px-3 md:h-9"
          // Sin coma: se ve «Conversación 2», y quien maneja la página por voz dice lo que ve.
          aria-label={mensajes > 0 ? `Conversación ${cuantos(mensajes, "mensaje", "mensajes")}` : "Conversación"}
          onClick={onConversacion}
        >
          <MessageSquare aria-hidden="true" />
          {/* El espacio separa el texto, no la caja (eso es `gap`): sin él se lee «Conversación2». */}
          <span className="hidden xl:inline">Conversación</span>{" "}
          {mensajes > 0 ? <span className="tf-tnum">{mensajes}</span> : null}
        </Button>
        <Button
          type="button"
          variant="ghost"
          className="text-foreground h-11 gap-1.5 px-3 md:h-9"
          aria-label="Preguntar al asistente"
          onClick={() =>
            preguntar({
              contexto: {
                expedientes: [
                  { id: pursuit.licitacion_id, titulo: pursuit.tender_title ?? `Licitación ${pursuit.licitacion_id}` },
                ],
                origen: "oportunidad",
              },
            })
          }
        >
          <MessageSquareText aria-hidden="true" />
          <span className="hidden xl:inline">Preguntar</span>
        </Button>
        <MenuFicha className={ICONO} />
      </div>
    </header>
  );
}
