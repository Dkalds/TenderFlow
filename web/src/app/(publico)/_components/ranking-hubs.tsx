import Link from "next/link";
import { BarraPct } from "@/components/console/dibujos";
import { cn, formatNumber } from "@/lib/utils";

export interface FilaRanking {
  href: string;
  nombre: string;
  total: number;
}

/**
 * Lista de hubs por volumen: nombre, total y una barra proporcional al mayor.
 *
 * El total es el del backend y el orden también; lo único que se calcula aquí es
 * el largo de la barra, contra `maximo`, que solo hace falta pasar cuando la
 * lista es un trozo de otra.
 */
export function RankingHubs({
  filas,
  maximo = Math.max(...filas.map((fila) => fila.total)),
  codigo = false,
  className,
}: {
  filas: FilaRanking[];
  maximo?: number;
  /** Los nombres son códigos: van en monoespaciada. */
  codigo?: boolean;
  className?: string;
}) {
  return (
    <ul className={className}>
      {filas.map((fila) => (
        <li key={fila.href} className="break-inside-avoid">
          <Link
            href={fila.href}
            className="group focus-visible:ring-ring hover:bg-primary-hover -mx-3 block rounded-md px-3 py-3 transition-colors focus-visible:ring-2 focus-visible:outline-none"
          >
            <span className="flex items-baseline justify-between gap-6">
              <span
                className={cn(
                  "group-hover:text-primary min-w-0 text-base leading-snug font-medium transition-colors",
                  codigo && "font-mono",
                )}
              >
                {fila.nombre}
              </span>
              <span className="tf-tnum shrink-0 text-base font-semibold">
                {formatNumber(fila.total)}
                <span className="sr-only"> licitaciones</span>
              </span>
            </span>
            <BarraPct pct={(fila.total / maximo) * 100} className="mt-2 h-1.5" />
          </Link>
        </li>
      ))}
    </ul>
  );
}
