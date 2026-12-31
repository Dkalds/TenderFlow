/**
 * ¿Por qué no salen? Una bola por oferta que no se ganó, en tres montones: las
 * que ganó otro, las que se dejaron a medias y las que no ganó nadie. Cada
 * motivo de pérdida abre sus cierres.
 */
import Link from "next/link";

import { Button } from "@/components/ui/button";
import type { Schemas } from "@/lib/api-types";
import { medidas } from "@/lib/medidas";
import { cn, formatNumber } from "@/lib/utils";
import { motivoCorto } from "../../_lib/hoja";
import { BOTON_TINTA, ENLACE_CAPA } from "./capa";

type Cuadro = Schemas["CuadroDireccion"];
interface Motivo {
  clave: string;
  nombre: string;
  n: number;
}

const VISIBLES = 5;
/** Por encima, las bolas de una columna ya no se cuentan ni caben: va una barra. */
const BOLAS = 10;

const enOrden = (reparto: Cuadro["perdidas_por_motivo"]): Motivo[] =>
  [...(reparto ?? [])]
    .sort((a, b) => b.n - a.n)
    .map(({ motivo, n }) => ({ clave: motivo, nombre: motivoCorto(motivo), n }));

function Columna({
  motivo,
  mayor,
  manda,
  onVer,
}: {
  motivo: Motivo;
  mayor: number;
  manda: boolean;
  onVer?: () => void;
}) {
  const tinta = manda ? "bg-foreground" : "bg-foreground/55";
  const contenido = (
    <>
      <strong
        className={cn(
          "font-display tf-tnum font-semibold max-md:order-last max-md:text-right",
          manda ? "text-tf-title md:text-tf-display" : "text-tf-lede md:text-tf-title",
        )}
      >
        {formatNumber(motivo.n)}
      </strong>
      {mayor <= BOLAS ? (
        <span aria-hidden="true" className="flex gap-0.5 md:flex-col">
          {Array.from({ length: motivo.n }, (_, i) => (
            <span key={i} className={cn("size-4 flex-none rounded-full md:size-5.5", tinta)} />
          ))}
        </span>
      ) : (
        <span
          aria-hidden="true"
          className={cn("h-4 w-(--parte) rounded-sm md:h-[calc(var(--parte)*2.2)] md:w-6", tinta)}
          ref={medidas({ "--parte": `${(motivo.n / mayor) * 100}%` })}
        />
      )}
      <span
        className={cn(
          "text-tf-body leading-tight max-md:order-first md:min-h-9 md:text-center",
          manda ? "font-semibold" : "font-medium",
        )}
      >
        {motivo.nombre}
      </span>
    </>
  );
  const caja =
    "grid w-full grid-cols-[7rem_minmax(0,1fr)_2rem] items-center gap-2 min-h-11 md:flex md:h-full md:flex-col md:justify-end md:px-1 md:pt-2";
  return onVer ? (
    <button
      type="button"
      onClick={onVer}
      aria-label={`${motivo.nombre}, ${formatNumber(motivo.n)}. Ver cuáles`}
      className={cn(caja, "hover:bg-foreground/10 rounded-md text-left transition-colors")}
    >
      {contenido}
    </button>
  ) : (
    <div className={caja}>{contenido}</div>
  );
}

function Monton({
  titulo,
  motivos,
  mayor,
  vacio,
  onVer,
}: {
  titulo: string;
  motivos: Motivo[];
  mayor: number;
  /** Con menos del mínimo no hay reparto: se dice cuántos faltan. */
  vacio?: string;
  onVer?: (motivo: string) => void;
}) {
  const resto = motivos.slice(VISIBLES);
  return (
    <section className="flex min-w-0 flex-col max-md:flex-col-reverse max-md:justify-end">
      {motivos.length > 0 ? (
        <ul className="md:grid md:h-80 md:auto-cols-fr md:grid-flow-col">
          {motivos.slice(0, VISIBLES).map((motivo, i) => (
            <li key={motivo.clave} className="min-w-0">
              <Columna
                motivo={motivo}
                mayor={mayor}
                manda={i === 0 && motivo.n > (motivos[1]?.n ?? 1)}
                onVer={onVer && (() => onVer(motivo.clave))}
              />
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-tf-body flex-1 content-end py-3">{vacio}</p>
      )}
      <div className="border-foreground text-tf-body max-md:border-b-2 max-md:pb-1.5 md:mt-2 md:border-t-2 md:pt-2.5">
        <h3 className="font-semibold">{titulo}</h3>
        {resto.length > 0 ? (
          <p>Y además: {resto.map(({ nombre, n }) => `${nombre.toLowerCase()}, ${formatNumber(n)}`).join("; ")}.</p>
        ) : null}
      </div>
    </section>
  );
}

export function Perdidas({ cuadro, onVer }: { cuadro: Cuadro; onVer: (motivo: string) => void }) {
  const minimo = formatNumber(cuadro.perdidas_n_minimo);
  const perdidas = enOrden(cuadro.perdidas_por_motivo);
  const retiradas = enOrden(cuadro.retiradas_por_motivo);
  const mayor = Math.max(...[...perdidas, ...retiradas].map(({ n }) => n), cuadro.desiertas, 1);
  // Cada montón, tan ancho como los motivos que tiene.
  const ancho = (motivos: Motivo[]) => `minmax(0, ${Math.max(2, Math.min(motivos.length, VISIBLES))}fr)`;
  const columnas = [
    cuadro.perdidas > 0 && ancho(perdidas),
    cuadro.retiradas > 0 && ancho(retiradas),
    cuadro.desiertas > 0 && "minmax(6rem, 1fr)",
  ].filter(Boolean);
  if (columnas.length === 0) return null;
  return (
    <div className="grid gap-x-8 gap-y-7 md:grid-cols-(--montones)" ref={medidas({ "--montones": columnas.join(" ") })}>
      {cuadro.perdidas > 0 ? (
        <Monton
          titulo={`Te la ganaron, ${formatNumber(cuadro.perdidas)}`}
          motivos={perdidas}
          mayor={mayor}
          vacio={`Con ${minimo} pérdidas verás el reparto por motivo.`}
          onVer={onVer}
        />
      ) : null}
      {cuadro.retiradas > 0 ? (
        <Monton
          titulo={`Te retiraste, ${formatNumber(cuadro.retiradas)}`}
          motivos={retiradas}
          mayor={mayor}
          vacio={`Con ${minimo} retiradas verás el reparto por motivo.`}
        />
      ) : null}
      {cuadro.desiertas > 0 ? (
        <Monton
          titulo={cuadro.desiertas === 1 ? "Desierta" : "Desiertas"}
          motivos={[{ clave: "desiertas", nombre: "Nadie ganó", n: cuadro.desiertas }]}
          mayor={mayor}
        />
      ) : null}
    </div>
  );
}

export function PerdidasLateral({ cuadro, onVer }: { cuadro: Cuadro; onVer: (motivo: string) => void }) {
  const [principal] = enOrden(cuadro.retiradas_por_motivo);
  const sinMotivo = cuadro.perdidas_sin_motivo;
  return (
    <>
      {principal?.clave === "sin_capacidad" ? (
        <>
          <p className="text-tf-body">Antes de decir que sí, mira quién tiene hueco.</p>
          <Button asChild size="lg" className={BOTON_TINTA}>
            <Link href="/direccion?vista=carga">Ver el equipo</Link>
          </Button>
        </>
      ) : null}
      {sinMotivo > 0 ? (
        <button type="button" onClick={() => onVer("sin_codificar")} className={ENLACE_CAPA}>
          {sinMotivo === 1 ? "A una le falta el motivo" : `A ${formatNumber(sinMotivo)} les falta el motivo`}
        </button>
      ) : null}
    </>
  );
}
