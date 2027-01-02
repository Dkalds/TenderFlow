import { IndicadorOrden } from "@/components/ui/indicador-orden";
import { CABECERA_COLUMNA, TableHead } from "@/components/ui/table";
import { cn } from "@/lib/utils";

/**
 * Cabecera ordenable: rotula la columna y anuncia por cuál se ordena. El
 * `aria-sort` va en el `<th>` y la versal en el botón (el navegador no se la
 * hereda a un `<button>`).
 */
export function CabeceraOrdenable<K extends string>({
  columnKey,
  label,
  numeric,
  activeKey,
  dir,
  onSort,
  className,
}: {
  columnKey: K;
  label: string;
  /** Las columnas de cifras se alinean a la derecha; la de texto, no. */
  numeric?: boolean;
  activeKey: K;
  dir: "asc" | "desc";
  onSort: (key: K) => void;
  className?: string;
}) {
  const activa = activeKey === columnKey;
  return (
    <TableHead
      aria-sort={activa ? (dir === "asc" ? "ascending" : "descending") : "none"}
      className={cn(className, numeric && "text-right")}
    >
      <button
        type="button"
        onClick={() => onSort(columnKey)}
        className={cn(
          CABECERA_COLUMNA,
          // Un `<button>` centra su texto: partido en dos líneas, se despegaría de su columna.
          "group hover:text-foreground inline-flex items-center gap-1 [text-align:inherit] transition-colors",
          // La flecha, por dentro: por fuera empujaba el rótulo y no quedaba sobre sus cifras.
          numeric && "flex-row-reverse",
          activa && "text-foreground",
        )}
      >
        {label}
        <IndicadorOrden direccion={activa ? dir : null} />
      </button>
    </TableHead>
  );
}
