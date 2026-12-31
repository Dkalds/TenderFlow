import type { ReactNode } from "react";
import { slugificar } from "@/lib/slug";
import { cn, formatDate, ZONA_ES } from "@/lib/utils";
import { TITULO_SECCION } from "../../_components/piel-publica";
import { obtenerCobertura, type EstadoCobertura } from "../_lib/cobertura-api";
import { ESTADOS, EXCLUSIONES, FUENTES, SIN_INVENTARIO } from "../_lib/copy";

/**
 * Las fuentes con su estado, y lo que queda fuera del producto con su fecha.
 *
 * Es la mitad de `/cobertura` que **no** se escribe a mano: todo lo que se
 * pinta aquí llega de `GET /api/v1/publico/cobertura`, que a su vez lo lee del
 * inventario de conectores. El componente no ordena, no agrupa, no cuenta y no
 * completa: renderiza el orden que le dan y la frase que le dan (ADR-014).
 *
 * Lo único que deriva del dato es qué estados aparecen en la leyenda, y solo
 * para no explicar un estado que hoy no usa ninguna fuente.
 *
 * No hay ni un total. Es la regla dura de `docs/regional-source-coverage.md`:
 * estos feeds cubren universos distintos y sumarlos produciría un número que se
 * lee como cuota de mercado sin serlo.
 */

const ORDEN_ESTADOS: readonly EstadoCobertura[] = ["activa", "opcional", "fuera_de_alcance"];

/* Estado de una fuente: una palabra («Activa», «Opcional»), así que va en sans
 * y con la forma de todo chip de la casa (`rounded-md`). El identificador de la
 * fuente, que sí es un código, conserva la monoespaciada más abajo. */
function EstadoFuente({ estado }: { estado: EstadoCobertura }) {
  return (
    <span className="border-divider text-muted-foreground text-tf-meta rounded-md border px-2 py-0.5 font-medium">
      {ESTADOS[estado].etiqueta}
    </span>
  );
}

/** Titular y explicación a la izquierda, la lista a la derecha. */
export function SeccionPartida({
  titulo,
  entrada,
  children,
}: {
  titulo: string;
  entrada?: ReactNode;
  children: ReactNode;
}) {
  const id = slugificar(titulo);
  return (
    <section
      aria-labelledby={id}
      className="border-divider grid gap-x-16 gap-y-8 border-t py-12 md:py-16 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]"
    >
      <div>
        <h2 id={id} className={cn(TITULO_SECCION, "scroll-mt-20")}>
          {titulo}
        </h2>
        {entrada && <div className="text-muted-foreground mt-5 max-w-[60ch] text-base leading-relaxed">{entrada}</div>}
      </div>
      <div className="min-w-0">{children}</div>
    </section>
  );
}

export async function CoberturaDeclarada() {
  const cobertura = await obtenerCobertura();

  // El build de CI compila sin `API_BASE_URL` a propósito. Antes que una tabla
  // de fuentes vacía —la mentira más cara posible justo en esta página— la
  // página declara el hueco y la primera revalidación con backend lo rellena.
  if (!cobertura) {
    return (
      <SeccionPartida titulo={FUENTES.titulo}>
        <p className="max-w-[60ch] text-base leading-relaxed">{SIN_INVENTARIO}</p>
      </SeccionPartida>
    );
  }

  const estadosPresentes = ORDEN_ESTADOS.filter((estado) =>
    cobertura.fuentes.some((fuente) => fuente.estado === estado),
  );

  return (
    <>
      <SeccionPartida
        titulo={FUENTES.titulo}
        entrada={
          <>
            <p>{FUENTES.introduccion}</p>
            <dl className="mt-6 space-y-3 text-sm">
              {estadosPresentes.map((estado) => (
                <div key={estado}>
                  <dt className="text-foreground font-medium">{ESTADOS[estado].etiqueta}</dt>
                  <dd className="mt-0.5 leading-relaxed">{ESTADOS[estado].glosa}</dd>
                </div>
              ))}
            </dl>
            <p className="mt-6 text-sm leading-relaxed">{FUENTES.sinCuota}</p>
          </>
        }
      >
        <ul className="divide-divider divide-y">
          {cobertura.fuentes.map((fuente) => (
            <li key={fuente.source_id} className="py-6 first:pt-0">
              <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
                <h3 className="font-display text-lg leading-snug font-semibold">{fuente.nombre}</h3>
                <EstadoFuente estado={fuente.estado} />
              </div>
              <p className="text-muted-foreground mt-2 max-w-[68ch] text-base leading-relaxed">{fuente.alcance}</p>
              <p className="text-muted-foreground mt-2 flex flex-wrap gap-x-4 text-sm">
                <span>
                  <span className="sr-only">{FUENTES.identificador}: </span>
                  <code className="font-mono">{fuente.source_id}</code>
                </span>
                {/* Una fuente retirada no se vigila: no se declara atrasada nunca. */}
                {fuente.estado !== "fuera_de_alcance" && (
                  <span>
                    {FUENTES.frescuraPrefijo} {fuente.max_lag_hours} {FUENTES.frescuraSufijo}
                  </span>
                )}
              </p>
            </li>
          ))}
        </ul>
      </SeccionPartida>

      <SeccionPartida
        titulo={EXCLUSIONES.titulo}
        entrada={
          <>
            <p>{EXCLUSIONES.introduccion}</p>
            {/* La vía de entrada la declara el backend junto a las exclusiones:
                es parte de la decisión, no del envoltorio de esta página. */}
            <p className="text-foreground mt-4 font-medium">{cobertura.via_de_entrada}</p>
          </>
        }
      >
        <ul className="divide-divider divide-y">
          {cobertura.fuera_de_alcance.map((excluido) => (
            <li key={excluido.ambito} className="py-6 first:pt-0">
              <h3 className="font-display text-lg leading-snug font-semibold">{excluido.ambito}</h3>
              <p className="text-muted-foreground mt-2 max-w-[68ch] text-base leading-relaxed">{excluido.motivo}</p>
              <p className="text-muted-foreground mt-2 flex flex-wrap gap-x-4 text-sm">
                <span>
                  {EXCLUSIONES.decision} {excluido.decision}
                </span>
                <span>
                  {EXCLUSIONES.desde}{" "}
                  <time dateTime={excluido.desde} className="text-foreground font-medium">
                    {formatDate(excluido.desde, "es-ES", ZONA_ES)}
                  </time>
                </span>
              </p>
            </li>
          ))}
        </ul>
      </SeccionPartida>
    </>
  );
}
