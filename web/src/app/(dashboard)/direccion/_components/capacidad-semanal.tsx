import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Schemas } from "@/lib/api-types";
import { cn, formatFechaExpediente as fecha, formatNumber } from "@/lib/utils";

type Persona = Schemas["PersonaPlan"];
type Semana = Persona["semanas"][number];

/** Sin horas declaradas ninguna semana tiene con qué compararse. */
const sinHoras = (persona: Persona) => persona.semanas.every((s) => s.disponibles === null);

const TINTE = {
  media: "bg-primary-selected",
  llena: "bg-primary-line",
  pasada: "bg-warning/15",
} as const;

/** Cuánto pesa la semana; sin disponibilidad declarada no hay tinte, que se leería como un 0 %. */
function tinteDe({ disponibles, comprometidas, adicionales, sin_cabida }: Semana): string | null {
  const horas = comprometidas + adicionales;
  if (disponibles === null) return null;
  // Lo reservado nunca pasa de lo disponible: lo que no cupo llega aparte, y puede no quedar nada reservado.
  if (sin_cabida > 0) return TINTE.pasada;
  if (horas === 0) return null;
  return horas * 2 > disponibles ? TINTE.llena : TINTE.media;
}

/** Horas comprometidas y disponibles de cada persona, semana a semana. */
export function CapacidadSemanal({ personas }: { personas: Persona[] }) {
  if (personas.every(sinHoras)) {
    return (
      <p className="text-tf-body text-muted-foreground">
        Nadie ha declarado todavía sus horas semanales: decláralas para ver la carga de cada semana.
      </p>
    );
  }
  return (
    <div>
      <Table aria-label="Horas planificadas y disponibles por semana">
        <TableHeader>
          <TableRow>
            <TableHead>Persona</TableHead>
            {personas[0].semanas.map((s) => (
              <TableHead className="text-right whitespace-nowrap" key={s.lunes}>
                {fecha(s.lunes)}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {personas.map((p) => (
            <TableRow key={p.user_id}>
              <TableCell className="font-medium whitespace-nowrap">{p.nombre}</TableCell>
              {sinHoras(p) ? (
                <TableCell colSpan={p.semanas.length} className="text-muted-foreground">
                  Sin disponibilidad declarada
                </TableCell>
              ) : (
                p.semanas.map((s) => (
                  <TableCell
                    key={s.lunes}
                    className={cn("tf-tnum border-card border-l-2 text-right whitespace-nowrap", tinteDe(s))}
                  >
                    {s.disponibles === null ? (
                      "Sin datos"
                    ) : (
                      <>
                        <span className={s.comprometidas > 0 ? "font-semibold" : "text-muted-foreground"}>
                          {formatNumber(s.comprometidas)}
                        </span>
                        {s.adicionales > 0 && <strong> + {formatNumber(s.adicionales)}</strong>}
                        {/* En gris solo sobre la hoja: encima del tinte no llega al contraste. */}
                        <span className={cn(!tinteDe(s) && "text-muted-foreground")}>
                          {" / "}
                          {formatNumber(s.disponibles)} h
                        </span>
                        {s.sin_cabida > 0 && (
                          <span className="text-warning block">{formatNumber(s.sin_cabida)} h sin encajar</span>
                        )}
                      </>
                    )}
                  </TableCell>
                ))
              )}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <ul className="text-tf-meta text-muted-foreground mt-3 flex flex-wrap gap-x-4 gap-y-1" aria-label="Leyenda">
        {(
          [
            [TINTE.media, "Hasta la mitad de las horas"],
            [TINTE.llena, "Más de la mitad"],
            [TINTE.pasada, "Con horas sin encajar"],
          ] as const
        ).map(([clase, texto]) => (
          <li key={texto} className="flex items-center gap-1.5">
            <span aria-hidden="true" className={cn("border-divider size-3 rounded-sm border", clase)} />
            {texto}
          </li>
        ))}
      </ul>
    </div>
  );
}
