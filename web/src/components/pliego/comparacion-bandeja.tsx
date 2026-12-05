"use client";

import dynamic from "next/dynamic";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { useBandejaComparacion } from "@/hooks/use-comparacion";
import { MAX_COMPARAR } from "@/hooks/use-comparar-fichas";
import { useAsistente } from "@/lib/asistente-store";
import { truncate } from "@/lib/utils";

// Compatibilidad con los importadores existentes; los nuevos importan directo
// de `@/components/pliego/comparar-boton` para no arrastrar el `Dialog`.
export { CompararBoton } from "@/components/pliego/comparar-boton";

// Lo de dentro del diálogo solo existe con el diálogo abierto, y es lo pesado
// de este módulo.
const ComparacionFichasTabla = dynamic(
  () => import("@/components/pliego/comparar-fichas").then((modulo) => modulo.ComparacionFichasTabla),
  { ssr: false, loading: () => <Skeleton className="mt-4 h-[240px] w-full rounded-md" /> },
);

/**
 * La bandeja y su diálogo de comparación.
 *
 * La pregunta cruzada («¿cuál exige más solvencia técnica?») es la del
 * asistente único: hasta 2026-10 el diálogo tenía su propio chat debajo de la
 * tabla, con su conversación. El botón abre el asistente con los expedientes
 * de la bandeja como contexto —la API reparte el contexto entre ellos y cita
 * cada dato con su expediente— y cierra el diálogo: es modal, y con él abierto
 * no se podría escribir en el asistente. La tabla sigue a un clic.
 */
export function BandejaComparacion() {
  const { items, abierta, quitar, vaciar, setAbierta } = useBandejaComparacion();
  const abrirAsistente = useAsistente((s) => s.abrir);
  if (items.length === 0) return null;

  const ids = items.map((i) => i.id);
  const etiquetas = Object.fromEntries(items.map((i) => [i.id, i.titulo ? truncate(i.titulo, 60) : i.id]));
  const preguntar = () => {
    setAbierta(false);
    abrirAsistente({
      contexto: { expedientes: items.map((i) => ({ id: i.id, titulo: i.titulo ?? i.id })), origen: "comparacion" },
    });
  };

  return (
    <>
      <div
        role="region"
        aria-label="Expedientes para comparar"
        className="fixed bottom-[calc(1rem+var(--alto-barra-inferior))] left-1/2 z-40 flex max-w-[calc(100vw-2rem-env(safe-area-inset-left,0px)-env(safe-area-inset-right,0px))] -translate-x-1/2 flex-wrap items-center gap-2 rounded-xl border border-border bg-popover px-3 py-2 shadow-md"
      >
        <span className="text-tf-meta font-medium text-muted-foreground">
          Comparar {items.length}/{MAX_COMPARAR}
        </span>
        <ul className="flex flex-wrap gap-1.5">
          {items.map((item) => (
            <li
              key={item.id}
              className="inline-flex max-w-52 items-center gap-1 rounded-md border border-divider bg-background px-2 py-0.5 text-tf-meta"
            >
              <span className="truncate">
                {item.titulo ? truncate(item.titulo, 40) : item.id}
              </span>
              <button
                type="button"
                onClick={() => quitar(item.id)}
                aria-label={`Quitar ${item.titulo ?? item.id} de la comparación`}
                className="tf-pressable grid h-5 w-5 place-items-center rounded-sm text-muted-foreground hover:text-foreground"
              >
                <X className="h-3 w-3" aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
        <Button size="sm" disabled={items.length < 2} onClick={() => setAbierta(true)}>
          Comparar fichas
        </Button>
        <Button size="sm" variant="ghost" onClick={vaciar}>
          Vaciar
        </Button>
      </div>

      <Dialog open={abierta} onOpenChange={setAbierta}>
        <DialogContent className="mx-4 max-h-[90vh] w-full max-w-6xl overflow-auto">
          <DialogTitle>Comparar fichas del pliego</DialogTitle>
          <DialogDescription>
            Lo que cada pliego dice de cada familia, tal como se extrajo, sin resumir: la comparación
            la haces tú. Para preguntar sobre los expedientes a la vez, el asistente.
          </DialogDescription>
          {abierta && <ComparacionFichasTabla ids={ids} etiquetas={etiquetas} />}
          <div className="mt-6 flex flex-wrap items-center gap-3 border-t border-divider pt-4">
            <Button size="sm" variant="outline" onClick={preguntar}>
              Preguntar al asistente sobre estos {ids.length} expedientes
            </Button>
            <span className="text-tf-meta text-muted-foreground">
              Cita cada dato con su expediente y la página del pliego de la que sale.
            </span>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
