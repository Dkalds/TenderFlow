"use client";

import Link from "next/link";
import { EtiquetaChips } from "@/components/etiquetas/etiqueta-chips";
import { PursuitCommentsButton } from "@/components/pursuits/pursuit-comments-button";
import {
  AccionVencida,
  AvatarResponsable,
  ImporteOportunidad,
  LosetaPlazo,
  ResultadoCierre,
} from "@/components/pursuits/pursuit-piezas";
import { loteEtiqueta } from "@/components/pursuits/pursuit-presenters";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Pista } from "@/components/ui/pista";
import { cn } from "@/lib/utils";
import type { EtiquetaAplicada } from "@/hooks/use-etiquetas";
import type { Pursuit } from "@/hooks/use-pursuits";

/** De quién es y qué es, como un solo enlace a la ficha. Con lote, el lote y lo que abarca. */
export function EnlaceOportunidad({ pursuit, className }: { pursuit: Pursuit; className?: string }) {
  const titulo = pursuit.tender_title ?? `Licitación ${pursuit.licitacion_id}`;
  const lote = loteEtiqueta(pursuit);
  // Un lote sin título propio es «Lote 3»: solo no dice de qué es.
  const loteConTitulo = lote && !pursuit.lote_titulo ? `${lote} · ${titulo}` : lote;
  return (
    <Link href={`/oportunidades/${pursuit.id}`} className={cn("hover:text-primary block min-w-0 flex-1", className)}>
      <span className="text-tf-body line-clamp-2 leading-snug font-semibold">
        {pursuit.tender_organo ?? `Referencia ${pursuit.licitacion_id}`}
      </span>{" "}
      {/* La pista va en el texto y no en el enlace: con el foco se abriría y el
          lector diría el título dos veces. */}
      <Pista contenido={lote ? `${titulo}. ${lote}` : titulo}>
        <span className="text-tf-meta text-muted-foreground mt-0.5 line-clamp-2 leading-snug">
          {loteConTitulo ?? <TituloLicitacion titulo={titulo} unaLinea="siempre" />}
        </span>
      </Pista>
    </Link>
  );
}

/**
 * La tarjeta de una oportunidad abierta: cuándo, de quién, cuánto y qué toca.
 *
 * 1. **La fecha es la imagen.** Es lo que ordena la columna; el amarillo es
 *    «hoy», el ámbar la última semana y el rojo lo vencido.
 * 2. **El órgano va antes que el título**, que en un mismo servicio se repite.
 * 3. **Lo que toca hacer es un botón**, no una frase. La próxima acción solo se
 *    escribe cuando ya se pasó su fecha.
 *
 * `avanzar`, `botones` y `menu` llegan de la pantalla del tablero, que es la que
 * conoce el flujo de fases.
 */
export function PursuitCard({
  pursuit,
  etiquetas,
  elegida = false,
  avanzar,
  botones,
  menu,
  arrastrando = false,
  onArrastrar,
  onSoltar,
  ref,
}: {
  pursuit: Pursuit;
  /** F1.6 — etiquetas de la organización sobre esta oportunidad, si las hay. */
  etiquetas?: readonly EtiquetaAplicada[];
  /** La que se acaba de mover o de señalar en el río. */
  elegida?: boolean;
  /** El paso siguiente cuando es uno solo y no pregunta: un icono junto al responsable. */
  avanzar?: React.ReactNode;
  /** La decisión que toca en esta fase, a lo ancho. */
  botones?: React.ReactNode;
  menu?: React.ReactNode;
  arrastrando?: boolean;
  onArrastrar?: (pursuit: Pursuit) => void;
  onSoltar?: () => void;
  ref?: React.Ref<HTMLElement>;
}) {
  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- los manejadores son los del arrastre, un atajo de puntero: el teclado mueve la tarjeta por el menú que llega en `menu`, y el enlace la abre
    <article
      id={`oportunidad-${pursuit.id}`}
      data-estado={pursuit.status}
      ref={ref}
      draggable={Boolean(onArrastrar)}
      onDragStart={(event) => {
        // El id viaja en el propio evento además del estado de React: sin
        // `setData` Firefox no inicia el arrastre.
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", String(pursuit.id));
        onArrastrar?.(pursuit);
      }}
      onDragEnd={() => onSoltar?.()}
      className={cn(
        "group bg-card text-card-foreground relative flex scroll-mt-24 flex-col gap-2 rounded-xl border p-3 transition-colors",
        onArrastrar && "cursor-grab active:cursor-grabbing",
        elegida ? "border-primary ring-primary ring-1" : "border-divider hover:border-primary-line",
        arrastrando && "opacity-45",
      )}
    >
      <div className={cn("flex gap-2", menu && "pointer-coarse:pr-8")}>
        <LosetaPlazo pursuit={pursuit} />
        <EnlaceOportunidad pursuit={pursuit} />
      </div>
      {/* Con ratón el menú sale al acercarse; con el dedo está siempre. */}
      {menu ? (
        <div className="bg-card absolute top-1.5 right-1.5 rounded-md transition-opacity pointer-fine:opacity-0 pointer-fine:group-hover:opacity-100 pointer-fine:focus-within:opacity-100 pointer-fine:has-data-[state=open]:opacity-100">
          {menu}
        </div>
      ) : null}

      <AccionVencida pursuit={pursuit} />
      <ResultadoCierre pursuit={pursuit} />

      {/* El importe sale entero: lo que no cabe a su lado baja de línea. */}
      <div className="flex flex-wrap items-center">
        <ImporteOportunidad pursuit={pursuit} />
        <div className="ml-auto flex h-8 items-center gap-1.5 pl-1.5">
          {pursuit.comments_count ? <PursuitCommentsButton pursuit={pursuit} /> : null}
          <AvatarResponsable nombre={pursuit.responsible_name} />
          {avanzar ? <div className="-mr-1 flex-none">{avanzar}</div> : null}
        </div>
      </div>

      <EtiquetaChips etiquetas={etiquetas} />

      {botones ? <div className="flex gap-1.5 [&>*]:flex-1">{botones}</div> : null}
    </article>
  );
}
