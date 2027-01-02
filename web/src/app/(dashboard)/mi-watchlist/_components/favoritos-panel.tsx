"use client";

/**
 * Pestaña «Favoritos»: licitaciones marcadas una a una, no capturadas por una
 * regla de criterio. Primero lo que ha cambiado en lo que se sigue, con lo que ha
 * movido el equipo; debajo, todas.
 */

import * as React from "react";
import Link from "next/link";
import { Recuadro } from "@/components/layout/banda";
import { PanelEmpty, PanelError } from "@/components/console/panel";
import { abrirFicha } from "@/components/ficha/enlace-ficha";
import { VistaMarcoEsqueleto } from "@/components/layout/marco-esqueleto";
import { idsVista } from "@/components/layout/space-shell";
import { Button } from "@/components/ui/button";
import { useWatchlistItems } from "@/hooks/use-watchlist-items";
import { registrarEvento } from "@/lib/analytics";
import { estaCerrada } from "@/lib/estados";
import { daysLeft, formatNumber } from "@/lib/utils";
import { useDesdeUltimaVisita } from "../_hooks/use-desde-ultima-visita";
import { comoAbierta, porPlazo } from "../_hooks/watchlist-matches";
import { cuantosCambios, deQuienSon, puntoDe } from "../_lib/vigilancia";
import { type Cambio, CambiosFavoritos } from "./cambios-favoritos";
import { BandaFaro } from "./faro/banda-faro";
import { ListaFavoritos } from "./lista-favoritos";

/** Con más, los rótulos se pisan y solo salen al pasar por encima. */
const CON_ROTULO = 8;

/** Lo que lleva cada fila, para el vacío: con los nombres de las columnas del CSV. */
const DE_CADA_FAVORITO = [
  { titulo: "Fecha límite", descripcion: "Y los días que quedan." },
  { titulo: "Título", descripcion: "Con enlace a su ficha y tus etiquetas." },
  { titulo: "Importe", descripcion: "Si está publicado." },
  { titulo: "Estado", descripcion: "En qué punto está el expediente." },
  { titulo: "Nota", descripcion: "La que escribas tú." },
];

export function FavoritosPanel() {
  const { data: items, isLoading, error, refetch } = useWatchlistItems();
  // Lo de después de la última vez que se dio por visto. Si falla, la banda no dice si algo ha cambiado.
  const { data: novedades } = useDesdeUltimaVisita();
  const cambios = React.useMemo((): Cambio[] => {
    const porId = new Map(items?.map((item) => [item.id_externo, item]));
    return (novedades?.items ?? []).map((novedad) => ({
      ...novedad,
      favorito: porId.get(novedad.licitacion_id ?? ""),
    }));
  }, [novedades, items]);
  const seccionCambios = React.useRef<HTMLElement>(null);
  const lista = React.useRef<HTMLElement>(null);

  // ¿Se llega a ver lo que ha cambiado? Una vez por visita a la pestaña.
  const medida = React.useRef(false);
  React.useEffect(() => {
    if (!novedades || medida.current) return;
    medida.current = true;
    registrarEvento("espacio_abierto", {
      espacio: "mi-watchlist",
      origen: "pantalla",
      banda: "desde_ultima_visita",
    });
  }, [novedades]);

  if (isLoading) return <VistaMarcoEsqueleto />;

  // La consulta es silenciosa (también la usa «Seguir» en otras pantallas):
  // el fallo se pinta aquí. Sin esto caía en «No tienes favoritos», un vacío
  // falso que invitaba a volver a marcarlos.
  const fallo = !items && error && (
    <PanelError title="No se pudieron cargar tus favoritos" error={error} onRetry={() => void refetch()} />
  );
  // Los cambios son otra consulta: si los hay, el fallo va en el sitio de la lista.
  if (fallo && cambios.length === 0) return <Recuadro>{fallo}</Recuadro>;

  // Sin favoritos puede haber cambios: los de las oportunidades del equipo.
  if (!items?.length && cambios.length === 0) {
    return (
      // Dice dónde está la estrella y lleva hasta ella (C7.3).
      <Recuadro>
        <PanelEmpty
          size="pagina"
          title="No tienes licitaciones marcadas como favoritas"
          hint="Pulsa la estrella de una fila en Licitaciones, o la tecla S sobre la fila activa, y aparecerá aquí."
          action={
            <Button asChild>
              <Link href="/detalle">Ir a Licitaciones</Link>
            </Button>
          }
          muestra={DE_CADA_FAVORITO}
        />
      </Recuadro>
    );
  }

  const cambiadas = new Set(cambios.map(({ licitacion_id: id }) => id));
  // En el faro, lo que sigue a tiempo: lo vencido o adjudicado ya no se acerca a nada.
  const vivas = (items ?? [])
    .map(comoAbierta)
    .filter((item) => item.admite_empresas || ((daysLeft(item.fecha_limite) ?? -1) >= 0 && !estaCerrada(item.estado)))
    .sort((a, b) => porPlazo(a, b));

  return (
    <div className="h-full overflow-y-auto">
      <BandaFaro
        frase={{
          primera: !items
            ? "Lo que sigues."
            : items.length > 0
              ? `Sigues ${formatNumber(items.length)}.`
              : "Aún no sigues ninguna.",
          segunda: novedades && cuantosCambios(cambios.length, novedades.desde, deQuienSon(cambios)),
          espera: cambios.length > 0,
        }}
        texto="Te avisamos si cambia el plazo, el importe o el estado, y 30 días, 7 días y un día antes del cierre."
        acciones={
          <>
            {cambios.length > 0 && (
              <Button
                onClick={() => {
                  seccionCambios.current?.focus({ preventScroll: true });
                  seccionCambios.current?.scrollIntoView?.({ block: "nearest" });
                }}
              >
                {cambios.length === 1 ? "Ver el cambio" : `Ver los ${formatNumber(cambios.length)} cambios`}
              </Button>
            )}
            <Button asChild variant="outline">
              <Link href="/detalle">Buscar más licitaciones</Link>
            </Button>
          </>
        }
        haces={[
          {
            id: "favoritos",
            luz: "encendido",
            puntos: vivas.map((item) =>
              puntoDe(item, { espera: cambiadas.has(item.id_externo), rotulado: vivas.length <= CON_ROTULO }),
            ),
          },
        ]}
        onElegir={abrirFicha}
      />
      <div className="space-y-6 px-4 pt-5 pb-8 md:px-6">
        {novedades && cambios.length > 0 && (
          <CambiosFavoritos
            ref={seccionCambios}
            cambios={cambios}
            desde={novedades.desde}
            recortada={novedades.ventana_recortada}
            onVisto={() => {
              // Sin favoritos tampoco hay lista: queda la pestaña.
              const destino = lista.current ?? document.getElementById(idsVista("mi-watchlist", "favoritos").tab);
              destino?.focus({ preventScroll: true });
            }}
          />
        )}
        {fallo}
        {items && items.length > 0 && <ListaFavoritos ref={lista} items={items} />}
      </div>
    </div>
  );
}
