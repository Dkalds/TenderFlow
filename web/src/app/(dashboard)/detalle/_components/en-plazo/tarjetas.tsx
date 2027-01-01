"use client";

import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Checkbox } from "@/components/ui/checkbox";
import { cn, formatCompactCurrency } from "@/lib/utils";
import { SIN_DATO } from "../../_lib/en-plazo/filtros";
import { PAGINA } from "../../_hooks/use-lista-en-plazo";
import { Estrella, Plazo, Puntuacion, Valor } from "./celdas";
import { Nueva, type PropsFila } from "./fila";
import { ResumenGrupo, VerMas } from "./resumen-grupo";
import type { PropsLista } from "./tabla";

function Tarjeta({
  como: Titulo,
  fila,
  indice,
  abierta,
  marcada,
  cursor,
  nueva,
  onAbrir,
  onMarcar,
  ...util
}: PropsFila & { como: "h2" | "h3" }) {
  const { lic, id, valores } = fila;
  const [tecnologia, ...otras] = valores.tecnologia;
  const [comunidad] = valores.ccaa;
  return (
    <li
      data-detalle-row={cursor ? "cursor" : undefined}
      className={cn(
        // `scroll-mt-14`: lo que mide `BarraMovil`, que se queda arriba.
        "border-divider-subtle relative flex scroll-mt-14 gap-2 border-b py-3 pr-4 pl-2",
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
            <button
              type="button"
              onClick={() => onAbrir(indice, id)}
              className="line-clamp-2 text-left after:absolute after:inset-0 after:content-['']"
            >
              <TituloLicitacion titulo={lic.titulo} />
            </button>
          </Titulo>
          {nueva && <Nueva />}
          <Puntuacion fila={fila} />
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
            <Plazo fecha={lic.fecha_limite} compacta />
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
    <div className={cn("bg-card isolate", mesa.buscando && "opacity-60")}>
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
                onAbrir={onAbrir}
                onMarcar={onMarcar}
                rotulo={mesa.rotulo}
                abrir={mesa.abrir}
              />
            ))}
          </ul>
          {!tramo.plegado && tramo.quedan > 0 && (
            <div className="p-4 text-center">
              <VerMas tramo={tramo} paso={PAGINA} onVerMas={lista.verMas} />
            </div>
          )}
        </section>
      ))}
    </div>
  );
}
