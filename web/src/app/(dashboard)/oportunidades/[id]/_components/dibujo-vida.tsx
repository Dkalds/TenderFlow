import { Sitio } from "@/components/console/sitio";
import { cn } from "@/lib/utils";
import { eje, enX, enY, HILO } from "../_lib/rio-ficha";
import type { Hito, Sitios, Tramo, Vida } from "../_lib/vida-contrato";
import { TramoRio } from "./tramo-rio";

const Punto = ({ hoy, className }: { hoy: boolean; className?: string }) => (
  <span
    aria-hidden="true"
    className={cn(
      "border-rail size-4 flex-none rounded-full border-2",
      hoy ? "bg-sol" : "bg-rail-foreground",
      className,
    )}
  />
);

function RotuloHito({ hito, className }: { hito: Hito; className?: string }) {
  return (
    <span className={cn("text-tf-meta block leading-4", className)}>
      <strong
        className={cn(
          "text-tf-body tf-tnum block leading-5 font-semibold text-balance",
          hito.clave === "hoy" && "text-sol",
        )}
      >
        {hito.fecha}
      </strong>
      {hito.que}
    </span>
  );
}

function RotuloTramo({ tramo, className }: { tramo: Tramo; className?: string }) {
  return (
    <span className={cn("text-tf-meta block leading-4", className)}>
      <strong className={cn("text-tf-body block leading-5 font-semibold text-balance", tramo.hoy && "text-sol")}>
        {tramo.titulo}
      </strong>
      {tramo.detalle}
    </span>
  );
}

/** Dónde empieza cada año, dentro del río. */
export function Mojones({ sitios }: { sitios: Sitios }) {
  return sitios.tramos.map(({ desde }) => (
    <line
      key={desde}
      x1={desde}
      x2={desde}
      y1={eje(desde) - 40}
      y2={eje(desde) + 40}
      className="stroke-orilla"
      strokeOpacity="0.6"
      strokeWidth="1.5"
      vectorEffect="non-scaling-stroke"
    />
  ));
}

const ROTULO = "w-22 -translate-x-1/2 text-center xl:w-24";
const BAJO_EL_RIO = "80.8%";

/** Los hitos y los años sobre el río tumbado. */
export function DibujoVida({ vida, sitios }: { vida: Vida; sitios: Sitios }) {
  return (
    <ol aria-label="La vida del contrato">
      {vida.hitos.map((hito, i) => {
        const x = sitios.hitos[i];
        return (
          <li key={hito.clave}>
            <Sitio x={enX(x)} y={enY(eje(x))}>
              <Punto hoy={hito.clave === "hoy"} className="-translate-1/2" />
            </Sitio>
            <Sitio x={enX(x)} y={BAJO_EL_RIO}>
              <RotuloHito hito={hito} className={ROTULO} />
            </Sitio>
          </li>
        );
      })}
      {vida.tramos.map((tramo, i) => {
        const { desde, hasta } = sitios.tramos[i];
        return (
          <li key={tramo.titulo}>
            <Sitio x={enX((desde + hasta) / 2)} y={BAJO_EL_RIO}>
              <RotuloTramo tramo={tramo} className={cn(ROTULO, "w-14 lg:w-22")} />
            </Sitio>
          </li>
        );
      })}
    </ol>
  );
}

/** En móvil el río baja, y cada hito y cada año es una fila. */
export function VidaEnVertical({ vida }: { vida: Vida }) {
  const anchos = [...vida.hitos.map(() => HILO + 2), ...vida.tramos.map(() => 34)];
  const fila = "relative grid min-h-13 grid-cols-[7rem_minmax(0,1fr)] items-center";
  const agua = (i: number) => (
    <span aria-hidden="true" className="absolute inset-y-0 left-0 w-28">
      <TramoRio anchos={anchos} i={i} />
    </span>
  );
  return (
    <ol aria-label="La vida del contrato" className="pb-4">
      {vida.hitos.map((hito, i) => (
        <li key={hito.clave} className={fila}>
          {agua(i)}
          <Punto hoy={hito.clave === "hoy"} className="relative justify-self-center" />
          <RotuloHito hito={hito} className="py-1.5 pr-4" />
        </li>
      ))}
      {vida.tramos.map((tramo, i) => (
        <li key={tramo.titulo} className={fila}>
          {agua(vida.hitos.length + i)}
          <RotuloTramo tramo={tramo} className="col-start-2 py-1.5 pr-4" />
        </li>
      ))}
    </ol>
  );
}
