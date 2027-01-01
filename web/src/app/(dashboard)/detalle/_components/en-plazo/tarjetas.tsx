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

function Tarjeta({ fila, indice, abierta, marcada, cursor, nueva, onAbrir, onMarcar, ...util }: PropsFila) {
  const { lic, id, valores } = fila;
  const tecnologias = valores.tecnologia.filter((valor) => valor !== SIN_DATO).slice(0, 2);
  const [comunidad] = valores.ccaa;
  return (
    <li
      data-detalle-row={cursor ? "cursor" : undefined}
      className={cn(
        // `scroll-mt-14`: lo que mide `BarraMovil`, que se queda arriba.
        "border-divider-subtle relative flex scroll-mt-14 gap-2 border-b py-3 pr-4 pl-2",
        abierta ? "bg-primary-selected" : marcada && "bg-primary-hover",
      )}
    >
      <div className="relative z-10 flex w-9 flex-none flex-col items-center gap-4 pt-1">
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
          <h3 className="text-tf-body min-w-0 flex-1 leading-snug font-medium">
            {/* La tarjeta entera abre la ficha; los valores y las casillas quedan por encima. */}
            <button
              type="button"
              onClick={() => onAbrir(indice, id)}
              className="line-clamp-2 text-left after:absolute after:inset-0 after:content-['']"
            >
              <TituloLicitacion titulo={lic.titulo} />
            </button>
          </h3>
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
        <div className="text-tf-meta flex items-baseline gap-x-3">
          <span className="tf-tnum text-tf-body font-semibold">
            {lic.importe == null ? "Sin importe" : formatCompactCurrency(lic.importe)}
          </span>
          <span className="whitespace-nowrap">
            <Plazo fecha={lic.fecha_limite} compacta />
          </span>
          {tecnologias.map((valor) => (
            <Valor
              key={valor}
              d="tecnologia"
              valor={valor}
              // 44 px de alto en relleno y no con `diana-tactil`: `truncate` le recortaría la diana.
              className="text-muted-foreground relative z-10 -mx-1.5 -my-3.5 px-1.5 py-3.5"
              {...util}
            />
          ))}
        </div>
      </div>
    </li>
  );
}

/** La misma lista en el móvil: una tarjeta por licitación, con los mismos grupos. */
export function TarjetasEnPlazo({ mesa, lista, detailId, cursor, marcadas, esNueva, onAbrir, onMarcar }: PropsLista) {
  return (
    // `isolate`: la casilla y la estrella van por encima de su tarjeta, no de la barra que se queda arriba al bajar.
    <div className={cn("bg-card isolate", mesa.buscando && "opacity-60", marcadas.size > 0 && "pb-32")}>
      {lista.tramos.map((tramo) => (
        <section key={tramo.grupo?.clave ?? ""}>
          {tramo.grupo && (
            <h2 className="border-divider bg-secondary border-b">
              <ResumenGrupo
                grupo={tramo.grupo}
                plegado={tramo.plegado}
                hoy={mesa.hoy}
                onPlegar={() => lista.plegar(tramo.grupo!.clave, !tramo.plegado)}
              />
            </h2>
          )}
          <ul>
            {tramo.filas.map((fila, i) => (
              <Tarjeta
                key={fila.id}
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
