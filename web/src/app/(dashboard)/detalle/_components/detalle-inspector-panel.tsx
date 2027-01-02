"use client";

import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { DetailInspector } from "@/components/detail-inspector";
import { EsqueletoFicha } from "@/components/ficha/esqueleto-ficha";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import type { ModoInspector } from "../../radar/_hooks/use-media-query";

/**
 * Dónde vive la ficha de la licitación, según el ancho.
 *
 * - **≥ xl — anclado.** El 40 % de la pantalla (576 px a 1440). El suelo de
 *   30rem lo mantiene usable en un portátil de 1280 y el techo de 46rem evita
 *   que en un monitor de 2560 la ficha se estire sin ganar nada.
 * - **md–xl — `Sheet`.** No caben tabla e inspector a la vez: la ficha entra
 *   como panel lateral sobre la tabla y se cierra con Esc, con la X o
 *   navegando atrás.
 * - **< md — la ficha completa.** Abrir una fila (o un permalink) cambia la
 *   tabla por la ficha completa (`detalle-ficha-completa.tsx`), y este
 *   componente no se monta.
 *
 * En los tres casos la fuente es la misma `LicitacionDetail`: no hay dos
 * versiones de la ficha que puedan divergir.
 *
 * `onExpandir` abre la ficha completa, que sustituye a la tabla y a este
 * panel; por debajo de `md` es la única ficha (ver `use-ficha-completa`).
 */
export function DetalleInspectorPanel({
  modo,
  licitacion,
  cargando,
  onClose,
  onExpandir,
}: {
  modo: ModoInspector;
  licitacion: LicitacionDetail | null;
  /** Hay una ficha abierta que aún no ha llegado: el panel se queda y la espera. */
  cargando: boolean;
  onClose: () => void;
  onExpandir: () => void;
}) {
  if (!licitacion && !cargando) return null;

  // Como en el Radar, una ficha por expediente: así el scroll y el «Preguntar»
  // pendiente no pasan a la siguiente.
  const ficha = licitacion ? (
    <DetailInspector key={licitacion.id_externo} licitacion={licitacion} onClose={onClose} onExpandir={onExpandir} />
  ) : (
    <EsqueletoFicha />
  );

  if (modo === "sheet") {
    return (
      <Sheet open onOpenChange={(abierto) => !abierto && onClose()}>
        <SheetContent
          side="right"
          // `p-0` porque el inspector trae su propio ritmo de márgenes, y
          // `[&>button]:hidden` esconde la X que el Sheet pone en `right-4
          // top-4`: la cabecera de la ficha ya tiene su propio «Cerrar · Esc».
          className="flex w-[min(36rem,94vw)] flex-col gap-0 p-0 sm:max-w-none [&>button]:hidden"
          aria-describedby={undefined}
          // El primer control es la ayuda del estado, que se abre al recibir el
          // foco y tapaba la cabecera: el foco entra en el panel.
          onOpenAutoFocus={(evento) => {
            evento.preventDefault();
            (evento.currentTarget as HTMLElement).focus();
          }}
        >
          <SheetTitle className="sr-only">Ficha de la licitación</SheetTitle>
          {ficha}
        </SheetContent>
      </Sheet>
    );
  }

  return <div className="hidden w-[clamp(30rem,40vw,46rem)] flex-none xl:flex">{ficha}</div>;
}
