import { cn } from "@/lib/utils";
import type { Plazo } from "./plazo";

/**
 * El plazo no vencido, en la fila de un listado: «Hasta el 4 ene 2027 · quedan 5
 * días». Lo comparten los hubs y la portada para decir lo mismo del mismo anuncio.
 */
export function PlazoAbierto({ plazo }: { plazo: Plazo }) {
  if (plazo.cerradoPorEstado) return "Ya no admite ofertas";
  return (
    <>
      Hasta el {plazo.fecha}
      {plazo.resto && (
        <>
          {" · "}
          <span className={cn("whitespace-nowrap", plazo.urgente && "text-foreground font-semibold")}>
            {plazo.resto}
          </span>
        </>
      )}
    </>
  );
}
