"use client";

import Link from "next/link";
import { esDelNavegador, rutaFicha } from "@/components/ficha/enlace-ficha";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Checkbox } from "@/components/ui/checkbox";
import { cn, formatCompactCurrency } from "@/lib/utils";
import { SIN_DATO, type Fila } from "../../_lib/en-plazo/filtros";
import { cuantas } from "../../_lib/en-plazo/orden";
import { NOMBRE_COLUMNA } from "../../_lib/en-plazo/titular";
import { Estado, Estrella, Plazo, Puntuacion, Valor, type Herramientas } from "./celdas";
import { Nueva, type PropsFila } from "./fila";
import { ResumenGrupo, VerMas, VerMasGrupos } from "./resumen-grupo";
import type { PropsLista } from "./tabla";

/** Quién ganó y por cuánto. */
function Ganador({ fila: { lic, valores }, ...util }: Herramientas & { fila: Fila }) {
  const [primero, ...otros] = valores.adjudicatario;
  if (primero === SIN_DATO) return null;
  return (
    <p className="text-tf-meta flex min-w-0 items-baseline gap-1 whitespace-nowrap">
      <span className="text-muted-foreground">Para</span>
      <Valor
        d="adjudicatario"
        valor={primero}
        className="relative z-10 -mx-1.5 -my-3.5 px-1.5 py-3.5 font-medium"
        {...util}
      />
      {otros.length > 0 && <span className="text-muted-foreground">y {otros.length} más</span>}
      {lic.importe_adjudicado != null && (
        <span className="tf-tnum">
          <span className="text-muted-foreground">por</span> {formatCompactCurrency(lic.importe_adjudicado)}
        </span>
      )}
    </p>
  );
}

function Tarjeta({
  como: Titulo,
  fila,
  indice,
  abierta,
  marcada,
  cursor,
  nueva,
  conEstado,
  onAbrir,
  onMarcar,
  ...util
}: PropsFila & {
  como: "h2" | "h3";
  /** Con cerradas en la lista, en qué fase está en vez del Score, que ellas no tienen. */
  conEstado: boolean;
}) {
  const { lic, id, valores } = fila;
  const [tecnologia, ...otras] = valores.tecnologia;
  const [comunidad] = valores.ccaa;
  return (
    <li
      data-detalle-row={cursor ? "cursor" : undefined}
      className={cn(
        // Lo que mide `BarraMovil`, que se queda arriba: por debajo de 352 px, dos líneas.
        "border-divider-subtle relative flex scroll-mt-15 gap-2 border-b py-3 pr-4 pl-2 max-[22rem]:scroll-mt-28",
        // Las que no se ven no se maquetan: con «Ver 50 más» pueden ser cientos.
        "[contain-intrinsic-size:auto_7rem] [content-visibility:auto]",
        abierta ? "bg-primary-selected" : marcada && "bg-primary-hover",
      )}
    >
      {/* Entre los dos centros, 44 px: la diana de uno no pisa la del otro. */}
      <div className="relative z-10 flex w-9 flex-none flex-col items-center gap-6 pt-1">
        <Checkbox
          className="diana-tactil relative block h-4 w-4"
          aria-label={`Seleccionar ${lic.titulo}`}
          checked={marcada}
          onCheckedChange={() => onMarcar(id)}
        />
        <Estrella fila={fila} />
      </div>
      <div className="min-w-0 flex-1 space-y-1">
        <div className="flex items-start gap-3">
          <Titulo className="text-tf-body min-w-0 flex-1 leading-snug font-medium">
            {/* La tarjeta entera abre la ficha; los valores y las casillas quedan por encima. */}
            <Link
              href={rutaFicha(id)}
              prefetch={false}
              onClick={(event) => {
                if (esDelNavegador(event)) return;
                event.preventDefault();
                onAbrir(indice, id);
              }}
              className="active:after:bg-primary-selected line-clamp-2 after:absolute after:inset-0 after:content-['']"
            >
              <TituloLicitacion titulo={lic.titulo} />
            </Link>
          </Titulo>
          {nueva && <Nueva />}
          {conEstado ? <Estado fila={fila} /> : <Puntuacion fila={fila} />}
        </div>
        {/* Si no cabe, se recorta el órgano y no la comunidad. */}
        <p className="text-tf-meta text-muted-foreground flex">
          <span className="truncate">{lic.organo_contratacion}</span>
          {comunidad !== SIN_DATO && (
            <span className="flex-none whitespace-pre">
              {lic.organo_contratacion && " · "}
              {util.rotulo("ccaa", comunidad)}
            </span>
          )}
        </p>
        {/* La tecnología entera, aunque baje de línea: dos recortadas no se distinguen. */}
        <div className="text-tf-meta flex flex-wrap items-baseline gap-x-3">
          <span className="tf-tnum text-tf-body font-semibold">
            {lic.importe == null ? "Sin importe" : formatCompactCurrency(lic.importe)}
          </span>
          <span className="whitespace-nowrap">
            <Plazo fila={fila} compacta />
          </span>
          {tecnologia !== SIN_DATO && (
            <span className="text-muted-foreground flex max-w-full items-baseline gap-1">
              <Valor
                d="tecnologia"
                valor={tecnologia}
                // 44 px de alto en relleno y no con `diana-tactil`: `truncate` le recortaría la diana.
                className="relative z-10 -mx-1.5 -my-3.5 px-1.5 py-3.5"
                {...util}
              />
              {otras.length > 0 && <span className="flex-none">y {otras.length} más</span>}
            </span>
          )}
        </div>
        <Ganador fila={fila} {...util} />
        {(
          [
            ["basados", lic.negocio_enlazado],
            ["basados_organo", lic.negocio_del_organo],
          ] as const
        ).map(
          ([columna, negocio]) =>
            negocio && (
              <p key={columna} className="text-tf-meta text-muted-foreground">
                {NOMBRE_COLUMNA[columna]} en 12 meses:{" "}
                <span className="tf-tnum whitespace-nowrap">
                  {negocio.importe == null
                    ? `${cuantas(negocio.contratos, "contrato", "contratos")} sin importe`
                    : formatCompactCurrency(negocio.importe)}
                </span>
              </p>
            ),
        )}
      </div>
    </li>
  );
}

/** La misma lista en el móvil: una tarjeta por licitación, con los mismos grupos. */
export function TarjetasEnPlazo({
  mesa,
  lista,
  detailId,
  cursor,
  marcadas,
  esNueva,
  onAbrir,
  onMarcar,
  onMarcarVarias,
}: PropsLista) {
  return (
    // `isolate`: la casilla y la estrella van por encima de su tarjeta, no de la barra que se queda arriba al bajar.
    // `scroll-mt`: lo que recibe el foco al retroceder no se queda debajo de ella.
    <div
      className={cn(
        "bg-card isolate [&_:is(button,a)]:scroll-mt-20 max-[22rem]:[&_:is(button,a)]:scroll-mt-32",
        mesa.buscando && "opacity-60",
      )}
    >
      {lista.tramos.map((tramo) => (
        <section key={tramo.grupo?.clave ?? ""}>
          {tramo.grupo && (
            <div className="border-divider bg-secondary border-b">
              <ResumenGrupo
                como="h2"
                mesa={mesa}
                lista={lista}
                tramo={tramo}
                marcadas={marcadas}
                onMarcarVarias={onMarcarVarias}
              />
            </div>
          )}
          <ul>
            {tramo.filas.map((fila, i) => (
              <Tarjeta
                key={fila.id}
                como={tramo.grupo ? "h3" : "h2"}
                fila={fila}
                indice={tramo.desde + i}
                abierta={fila.id === detailId}
                marcada={marcadas.has(fila.id)}
                cursor={tramo.desde + i === cursor}
                nueva={esNueva(fila)}
                conEstado={mesa.estado.plazo !== "abiertas"}
                onAbrir={onAbrir}
                onMarcar={onMarcar}
                rotulo={mesa.rotulo}
                abrir={mesa.abrir}
              />
            ))}
          </ul>
          {!tramo.plegado && tramo.quedan > 0 && (
            <div className="p-4 text-center">
              <VerMas tramo={tramo} onVerMas={lista.verMas} />
            </div>
          )}
        </section>
      ))}
      <VerMasGrupos lista={lista} />
    </div>
  );
}
