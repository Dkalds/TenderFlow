"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { Download, MessageSquareText, Presentation, X } from "lucide-react";
import { Button, buttonVariants } from "@/components/ui/button";
import type { Pursuit } from "@/hooks/use-pursuits";
import { useAsistente } from "@/lib/asistente-store";
import { toast } from "@/lib/toast";

// Trae Radix Dialog y solo se abre en el comité.
const PresentacionComite = dynamic(() => import("./presentacion-comite").then((modulo) => modulo.PresentacionComite));
const AccionesMovil = dynamic(() => import("./acciones-movil").then((modulo) => modulo.AccionesMovil));

/**
 * Las acciones de la cabecera de una oportunidad: presentarla a pantalla
 * completa en el comité, el one-pager para dirección, preguntar a la IA sobre su
 * expediente, abrirlo en Detalle y cerrar la ficha. Bajo `lg` caben en un menú
 * (`acciones-movil.tsx`) y el título se queda con el ancho.
 *
 * «Preguntar a la IA» llegó en 2026-10 con el asistente único: lo abre con el
 * expediente de la oportunidad como contexto —con su resumen a un clic—, el
 * mismo asistente y la misma conversación que se abren desde la ficha de
 * Detalle, sin salir de la pantalla donde se decide.
 */
export function AccionesCabecera({ pursuit }: { pursuit: Pursuit }) {
  const [presentando, setPresentando] = React.useState(false);
  const presentarRef = React.useRef<HTMLButtonElement>(null);
  const menuRef = React.useRef<HTMLButtonElement>(null);
  // Cuál de los dos disparadores abrió la presentación: el otro está oculto.
  const volverA = React.useRef<HTMLElement | null>(null);
  const abrirAsistente = useAsistente((s) => s.abrir);
  const hrefLicitacion = `/detalle?lic=${encodeURIComponent(pursuit.licitacion_id)}`;
  const presentar = (desde: React.RefObject<HTMLElement | null>) => {
    volverA.current = desde.current;
    setPresentando(true);
  };
  // F2.7 — el one-pager para dirección. La API lo servía desde
  // `GET /pursuits/{id}/ficha.pdf` y ninguna pantalla lo pedía.
  // El código de descarga, al pulsar: no hace falta para pintar la ficha.
  const descargar = () =>
    void import("@/lib/export")
      .then((modulo) => modulo.triggerDownload(`/api/v1/pursuits/${pursuit.id}/ficha.pdf`))
      .catch(() => toast.error("No se pudo descargar el fichero", { description: "Recarga la página y repítelo." }));
  const preguntar = () =>
    abrirAsistente({
      contexto: {
        expedientes: [
          { id: pursuit.licitacion_id, titulo: pursuit.tender_title ?? `Licitación ${pursuit.licitacion_id}` },
        ],
        origen: "oportunidad",
      },
    });

  return (
    <div className="flex flex-none items-center gap-2">
      <div className="hidden items-center gap-2 lg:flex">
        <Button ref={presentarRef} type="button" variant="outline" size="sm" onClick={() => presentar(presentarRef)}>
          <Presentation aria-hidden="true" />
          Presentar al comité
        </Button>
        <Button type="button" variant="outline" size="sm" onClick={descargar}>
          <Download aria-hidden="true" />
          Descargar PDF
        </Button>
        <Button type="button" variant="outline" size="sm" onClick={preguntar}>
          <MessageSquareText aria-hidden="true" />
          Preguntar a la IA
        </Button>
        {/* Destino de TenderFlow: sin icono de «salir». */}
        <Link href={hrefLicitacion} className={buttonVariants({ variant: "outline", size: "sm" })}>
          Ver la licitación
        </Link>
      </div>
      <div className="lg:hidden">
        <AccionesMovil
          disparador={menuRef}
          onPresentar={() => presentar(menuRef)}
          onDescargar={descargar}
          onPreguntar={preguntar}
          hrefLicitacion={hrefLicitacion}
        />
      </div>
      {presentando ? (
        <PresentacionComite pursuit={pursuit} onCerrar={() => setPresentando(false)} volverA={volverA} />
      ) : null}
      <Link
        href="/oportunidades"
        aria-label="Cerrar la ficha"
        className={buttonVariants({
          variant: "ghost",
          size: "icon-sm",
          className: "text-muted-foreground diana-tactil flex-none",
        })}
      >
        <X aria-hidden="true" />
      </Link>
    </div>
  );
}
