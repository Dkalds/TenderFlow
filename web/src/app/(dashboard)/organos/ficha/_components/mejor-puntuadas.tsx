import { CotaScore } from "@/components/console/chip-banda";
import { SectionTitle } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Pista } from "@/components/ui/pista";
import type { Schemas } from "@/lib/api-types";
import { formatCurrency, formatDate, formatNumber } from "@/lib/utils";

/** Cuántas de las mejor puntuadas se enseñan. */
const VISIBLES = 3;

/**
 * Las mejor puntuadas: cada una abre su ficha, como en el resto de listas. El color de la cota sale de la
 * **banda que da la API**, la misma que colorea el Radar.
 */
export function MejorPuntuadas({
  items,
  truncado = false,
  corte = null,
}: {
  items: Schemas["TopScored"][];
  /** El ranking no puntuó todas las licitaciones del órgano, solo las más recientes. */
  truncado?: boolean;
  /** Con `truncado`, la fecha de publicación desde la que (hacia atrás) ya no entran. */
  corte?: string | null;
}) {
  const visibles = items.slice(0, VISIBLES);
  return (
    <section>
      <SectionTitle
        as="h3"
        // La ficha a la que enlazan puntúa con tu perfil: sin decirlo, la misma licitación tiene dos notas.
        hint={
          items.length
            ? `${formatNumber(visibles.length)} de ${formatNumber(items.length)}, sin contar tu perfil`
            : undefined
        }
      >
        Mejor puntuadas
      </SectionTitle>
      {items.length ? null : (
        <p className="text-tf-meta text-muted-foreground">Ninguna puntuada en el tramo que entra en el ranking.</p>
      )}
      <ul className="space-y-1.5" hidden={!items.length}>
        {visibles.map((s) => {
          const titulo = s.titulo ?? s.id_externo;
          return (
            <li key={s.id_externo} className="text-tf-meta flex items-start gap-2">
              <span className="flex-none">
                <span className="sr-only">Puntuación, banda {s.banda ?? "sin puntuar"}: </span>
                <CotaScore score={s.score} banda={s.banda} />
              </span>
              <div className="min-w-0 flex-1">
                <Pista contenido={titulo}>
                  <EnlaceFicha
                    idExterno={s.id_externo}
                    className="hover:text-primary line-clamp-2 font-medium transition-colors"
                  >
                    <TituloLicitacion titulo={titulo} />
                  </EnlaceFicha>
                </Pista>
                {/* La nota no dice si todavía se puede ir: una adjudicada puntúa igual que una en plazo. */}
                <span className="tf-tnum text-muted-foreground block empty:hidden">
                  {[s.importe != null && formatCurrency(s.importe), s.estado_desc].filter(Boolean).join(", ")}
                </span>
              </div>
            </li>
          );
        })}
      </ul>
      {truncado ? (
        <p className="text-tf-micro text-muted-foreground mt-2">
          {corte
            ? `Puntuadas entre las publicadas después del ${formatDate(corte)}.`
            : "Puntuadas entre las que tienen fecha de publicación."}
        </p>
      ) : null}
    </section>
  );
}
