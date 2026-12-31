/**
 * F4.1 — la previsión por trimestre y los supuestos del valor ponderado.
 *
 * El reparto por trimestre de adjudicación prevista y las probabilidades por
 * etapa con las que se ponderó, en Oportunidades › Resultados. Hasta 2026-10
 * Dirección lo pintaba también; hoy su tarjeta del valor ponderado enlaza aquí,
 * porque Resultados lo ve todo el equipo y Dirección solo un owner o un admin.
 * Las cifras vienen hechas (`prevision_trimestral`,
 * `probabilidades_etapa_usadas`); aquí sólo se ordenan y se dibujan columnas
 * proporcionales al trimestre mayor.
 */
import type { SupuestoEtapa, TrimestrePrevision } from "@/lib/pipeline-ponderado";
import { cn, formatCompactCurrency, trimestreDe } from "@/lib/utils";

export function SupuestosEtapas({ supuestos, className }: { supuestos: SupuestoEtapa[]; className?: string }) {
  if (supuestos.length === 0) return null;
  return (
    <dl className={cn("text-tf-micro flex flex-wrap gap-x-4 gap-y-1", className)} aria-label="Probabilidad por etapa">
      {supuestos.map((s) => (
        <div key={s.etapa} className="flex gap-1">
          <dt className="text-muted-foreground">{s.etiqueta}</dt>
          <dd className="tf-tnum font-medium">{s.probabilidad} %</dd>
        </div>
      ))}
    </dl>
  );
}

export function PrevisionTrimestral({
  prevision,
  // eslint-disable-next-line react-hooks/purity -- el trimestre en curso
  ahora = new Date(),
  className,
}: {
  prevision: TrimestrePrevision[];
  /** Para decir qué trimestres ya pasaron; inyectable en los tests. */
  ahora?: Date;
  className?: string;
}) {
  if (prevision.length === 0) {
    return (
      <p className={cn("text-tf-body text-muted-foreground", className)}>
        Sin oportunidades abiertas con importe y fecha para repartir.
      </p>
    );
  }
  const mayor = Math.max(1, ...prevision.map((t) => t.valor));
  // Una adjudicación prevista en un trimestre que ya pasó no es «lo que viene»:
  // es una oportunidad abierta que va con retraso, y se dice. Comparar claves
  // `AAAA-QN` es comparar texto, no calcular nada.
  const actual = trimestreDe(ahora);
  const retrasada = prevision.some((t) => t.clave < actual);
  return (
    <div className={className}>
      <ul
        aria-label="Previsión por trimestre"
        className="grid grid-cols-[repeat(auto-fit,minmax(4.25rem,1fr))] items-end gap-3"
      >
        {prevision.map((t) => (
          <li key={t.clave} className="flex min-w-0 flex-col items-center gap-1.5">
            <span className="tf-tnum font-display text-tf-body font-semibold whitespace-nowrap">
              {formatCompactCurrency(t.valor)}
            </span>
            {/* La columna es un atributo del SVG y no un estilo en línea (C2.8). */}
            <svg
              aria-hidden="true"
              className="w-full max-w-24 rounded-md"
              height={Math.max(5, (t.valor / mayor) * 108)}
            >
              <rect width="100%" height="100%" className={t.valor === mayor ? "fill-primary" : "fill-primary-ramp-3"} />
            </svg>
            <span className="text-tf-meta text-muted-foreground text-center whitespace-nowrap">
              {t.etiqueta}
              {t.clave < actual ? <span className="text-tf-micro text-warning block">con retraso</span> : null}
            </span>
          </li>
        ))}
      </ul>
      {retrasada ? (
        <p className="text-tf-meta text-muted-foreground mt-3">
          «Con retraso»: la fecha prevista ya pasó y la oportunidad sigue abierta.
        </p>
      ) : null}
    </div>
  );
}
