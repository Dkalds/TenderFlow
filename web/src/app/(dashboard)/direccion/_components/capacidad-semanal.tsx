import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Schemas } from "@/lib/api-types";
import { formatFechaExpediente as fecha, formatNumber } from "@/lib/utils";

type Persona = Schemas["PersonaPlan"];

/** Sin horas declaradas ninguna semana tiene con qué compararse. */
const sinHoras = (persona: Persona) => persona.semanas.every((s) => s.disponibles === null);

/** Horas comprometidas y disponibles de cada persona, semana a semana. */
export function CapacidadSemanal({ personas }: { personas: Persona[] }) {
  if (personas.every(sinHoras)) {
    return (
      <p className="text-muted-foreground">
        Nadie ha declarado todavía sus horas semanales: decláralas para ver la carga de cada semana.
      </p>
    );
  }
  return (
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
                <TableCell key={s.lunes} className="tf-tnum text-right whitespace-nowrap">
                  {s.disponibles === null ? (
                    "Sin datos"
                  ) : (
                    <>
                      {formatNumber(s.comprometidas)}
                      {s.adicionales > 0 && <strong className="text-primary"> + {formatNumber(s.adicionales)}</strong>}
                      {" / "}
                      {formatNumber(s.disponibles)} h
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
  );
}
