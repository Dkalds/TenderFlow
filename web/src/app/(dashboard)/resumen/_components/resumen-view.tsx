"use client";

import { useMemo, useRef, useState, type ReactNode } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { Segmented } from "@/components/console/panel";
import { useAnnounce } from "@/components/live-region";
import { useActiveOrganizationId } from "@/hooks/use-organization";
import { useScopedHref } from "@/lib/filters";
import { cn, formatDia, formatNumber } from "@/lib/utils";
import { useCosta, type Costa } from "../_hooks/use-costa";
import { useMedidas } from "../_hooks/use-medidas";
import { diaTras } from "../_lib/cierres";
import { CARTA, LIENZO, MAPA, PORTADA, RAIZ } from "../_lib/marco";
import { planificar, type Tramo } from "../_lib/plano";
import type { Accion, Seleccion } from "../_lib/titular";
import { FichaLicitacion } from "./ficha";
import { cuantas, FichaCierres, Flechas } from "./ficha-cierres";
import { Mapa, type Filtro } from "./mapa";
import { cuandoCierra } from "./marca";
import { Portada } from "./portada";
import { PreguntaNif, PrimerosPasos, usePrimerosPasos } from "./primeros-pasos";
import { Puertas } from "./puertas";

/** Solo lo descarga quien lo ve. Sin `ssr: false`, al cargarse volvería el esqueleto de la pantalla entera. */
const PedirTecnologias = dynamic(
  () => import("../../equipo/_components/pedir-tecnologias").then((m) => m.PedirTecnologias),
  { ssr: false },
);

const CLASE = { tuyas: "tuya", parati: "parati" } as const;

/** La figura de cada clase en el mapa: el filtro es también su leyenda. */
const FIGURA: Record<Filtro, ReactNode> = {
  todo: <circle cx={7} cy={7} r={4} className="fill-primary" />,
  tuyas: (
    <>
      <circle cx={7} cy={7} r={6} className="fill-none stroke-current" />
      <circle cx={7} cy={7} r={3.5} className="fill-current" />
    </>
  ),
  parati: <rect y={1} width={14} height={12} rx={3} className="fill-cota-hot" />,
};

const opcion = (value: Filtro, nombre: string): { value: Filtro; label: ReactNode } => ({
  value,
  label: (
    <>
      <svg viewBox="0 0 14 14" aria-hidden="true">
        {FIGURA[value]}
      </svg>
      {nombre}
    </>
  ),
});

/** Los días que enseña la ficha: el elegido o los seguidos con más cierres. */
function diasElegidos(seleccion: Seleccion | null, { dias, hoy, tramo }: Costa): Tramo | null {
  if (seleccion?.tipo !== "dia") return seleccion?.tipo === "tramo" ? tramo : null;
  const { dia } = seleccion;
  const fecha = diaTras(hoy, dia);
  return { desde: fecha, hasta: fecha, de: dia, a: dia, count: dias.find((d) => d.dia === dia)?.count ?? 0 };
}

function enPalabras(seleccion: Seleccion, costa: Costa): string {
  const elegidos = diasElegidos(seleccion, costa);
  if (elegidos) {
    const fecha = formatDia(elegidos.desde, { weekday: "long", day: "numeric", month: "long" });
    return `${cuantas(elegidos.count)}${seleccion.tipo === "dia" ? ` el ${fecha}` : ""}`;
  }
  const marca = seleccion.tipo === "lic" && costa.marcas.find((m) => m.id === seleccion.id);
  return marca ? `${marca.corto}. ${cuandoCierra(marca)}` : "";
}

/**
 * Resumen, la entrada del producto. El tiempo es el mar: la línea amarilla es
 * hoy, cada curva un día más hasta el cierre y cada punto una licitación en
 * plazo, o varias donde no caben. Arriba, una frase y un botón; al lado, la
 * ficha de lo elegido; debajo, a dónde se sigue.
 *
 * El detalle de cada cosa vive en su espacio: aquí no hay tablas ni gráficos.
 */
export function ResumenView() {
  const costa = useCosta();
  const pasos = usePrimerosPasos();
  const organizacion = useActiveOrganizationId();
  const scopedHref = useScopedHref();
  const anunciar = useAnnounce();
  const raiz = useRef<HTMLDivElement>(null);
  const lienzo = useRef<HTMLDivElement>(null);
  const [elegida, setElegida] = useState<Seleccion | null>(null);
  const [filtro, setFiltro] = useState<Filtro>("todo");
  const { mercado, titular, marcas, dias, tramo, hoy, sonPocas } = costa;
  // Un fallo se dice antes que preguntar nada: detrás no habría cierres.
  const preguntar = pasos.preguntarNif && costa.error == null;

  // Un cambio de ámbito puede llevarse lo elegido: se vuelve a lo del titular.
  const sigue =
    elegida &&
    (elegida.tipo === "dia" || (elegida.tipo === "tramo" ? tramo : marcas.some((marca) => marca.id === elegida.id)));
  const seleccion = titular && ((sigue && elegida) || titular.seleccion);
  const licitacion = seleccion?.tipo === "lic" ? marcas.find((marca) => marca.id === seleccion.id) : undefined;
  const elegidos = diasElegidos(seleccion, costa);

  const opciones = [
    opcion("todo", "Todo"),
    ...(marcas.some((marca) => marca.clase === "tuya") ? [opcion("tuyas", "Tuyas")] : []),
    ...(marcas.some((marca) => marca.clase === "parati") ? [opcion("parati", "Para ti")] : []),
  ];
  // Lo de la ficha no queda apagado en el mapa: si ya no es de la clase filtrada, se ve todo.
  const filtroVigente = filtro !== "todo" && licitacion?.clase === CLASE[filtro] ? filtro : "todo";
  const lejos = mercado?.abiertas_despues ?? null;
  const hayPuntos = mercado != null && mercado.total > 0;
  const medidas = useMedidas(
    lienzo,
    [titular != null, preguntar, seleccion != null, opciones.length > 1, hayPuntos, lejos].join(),
  );
  const contar = titular?.contar;
  const plano = useMemo(
    () =>
      medidas && costa.mapaListo
        ? planificar({ medidas, hoy, marcas, dias, tramo, conImporte: sonPocas, contar })
        : null,
    [medidas, costa.mapaListo, hoy, marcas, dias, tramo, sonPocas, contar],
  );
  const cadaPunto =
    plano && (plano.porPunto === 1 ? "una licitación" : `hasta ${formatNumber(plano.porPunto)} licitaciones`);

  const elegir = (nueva: Seleccion) => {
    setElegida(nueva);
    if (nueva.tipo !== "lic") setFiltro("todo");
    anunciar(enPalabras(nueva, costa));
  };
  const irAlDia = (dia: number) => elegir({ tipo: "dia", dia });
  const filtrar = (nuevo: Filtro) => {
    setFiltro(nuevo);
    if (nuevo === "todo" || licitacion?.clase === CLASE[nuevo]) return;
    const primera = marcas.find((marca) => marca.clase === CLASE[nuevo]);
    if (primera) elegir({ tipo: "lic", id: primera.id });
  };
  // El botón pulsado desaparece con lo que arregla: el foco se queda en la pantalla.
  const alPrincipio = () => raiz.current?.focus({ preventScroll: true });
  const actuar = (accion: Accion) => {
    if (accion === "reintentar") costa.reintentar();
    else costa.quitarFiltros();
    anunciar(accion === "reintentar" ? "Cargando de nuevo" : "Filtros quitados");
    alPrincipio();
  };

  return (
    <div
      ref={raiz}
      tabIndex={-1}
      aria-busy={costa.anterior}
      className={cn(RAIZ, "[&>*]:transition-opacity [&>*]:duration-200", costa.anterior && "[&>*]:opacity-60")}
    >
      <div data-carta="" aria-busy={!titular && !costa.error} className={CARTA}>
        <div className={MAPA}>
          {/* El sitio de la barra de ámbito, que desde `md` flota sobre el mapa. */}
          <div data-ocupa="" className="pointer-events-none absolute inset-x-0 top-0 h-9 max-md:hidden" />
          {preguntar ? (
            // La caja se mide entera: lo de dentro llega después, con su chunk.
            <div data-ocupa="" className={PORTADA}>
              <PreguntaNif onDescartar={alPrincipio} />
            </div>
          ) : (
            <Portada titular={titular} fallo={costa.error != null} onAccion={actuar} />
          )}
          <div ref={lienzo} className={LIENZO}>
            {plano && mercado && (
              <Mapa
                plano={plano}
                tramo={tramo}
                descripcion={`${cuantas(mercado.total)} en los próximos 30 días. Cada curva es un día más y cada punto, ${cadaPunto}. Las que llevan marca se pueden elegir; los días se recorren con las flechas de la ficha.`}
                filtro={filtroVigente}
                seleccion={seleccion}
                onSeleccionar={elegir}
              />
            )}
          </div>
          {mercado && lejos != null && lejos > 0 && (
            <Link
              data-ocupa=""
              href={scopedHref(`/detalle?solo_abiertas=true&cierre_desde=${diaTras(mercado.hasta, 1)}`)}
              className="text-rail-foreground text-tf-body group absolute top-[71.5%] left-4 md:left-7 @4xl:top-[12%] @4xl:left-[86%] @4xl:max-w-28"
            >
              <span className="font-display text-tf-lede text-foreground underline underline-offset-4 @4xl:block">
                {cuantas(lejos)}
              </span>{" "}
              después del {formatDia(mercado.hasta, { day: "numeric", month: "long" })}
            </Link>
          )}
          {mercado && (hayPuntos || opciones.length > 1) && (
            // De ancho fijo: el plano cuenta con esta caja, y su texto sale del plano.
            <div
              data-ocupa=""
              className="absolute inset-x-4 bottom-24 md:inset-x-7 @4xl:right-auto @4xl:bottom-7 @4xl:min-w-60"
            >
              {hayPuntos && (
                <p className="text-tf-meta text-rail-foreground min-h-lh">{cadaPunto && `Cada punto, ${cadaPunto}`}</p>
              )}
              {opciones.length > 1 && (
                <Segmented
                  aria-label="Qué se ve en la carta"
                  value={filtroVigente}
                  onChange={filtrar}
                  options={opciones}
                  className="border-rail-line bg-rail [&>button]:text-tf-body [&>button[aria-pressed=true]]:bg-foreground [&>button[aria-pressed=true]]:text-rail mt-2 flex rounded-xl border p-1 @max-4xl:[&>button]:h-11 @max-4xl:[&>button]:flex-1 @max-4xl:[&>button]:justify-center @4xl:[&>button]:h-9"
                />
              )}
            </div>
          )}
        </div>
        {seleccion && (
          <section
            data-ocupa="ficha"
            data-ficha-pegada={elegida ? "" : undefined}
            aria-label={licitacion ? "Licitación elegida" : "Cierres elegidos"}
            className={cn(
              "border-divider bg-card text-card-foreground relative mx-4 -mt-21 mb-4 rounded-xl border px-5 pt-4.5 pb-1.5 md:mx-7 @4xl:absolute @4xl:right-7 @4xl:bottom-7 @4xl:m-0 @4xl:w-[clamp(290px,25%,372px)] @4xl:px-6 @4xl:pt-5.5 @4xl:pb-3.5",
              // En un teléfono el mapa no cabe entero con la ficha: al tocar un punto se queda a
              // la vista. Tumbado no, que taparía la pantalla.
              elegida && "z-20 @max-4xl:[@media(min-height:40rem)]:sticky @max-4xl:[@media(min-height:40rem)]:bottom-3",
            )}
          >
            <Flechas
              de={elegidos?.de ?? licitacion?.dias ?? 0}
              a={elegidos?.a ?? licitacion?.dias ?? 0}
              dias={dias}
              onIr={irAlDia}
            />
            {licitacion && <FichaLicitacion cierre={licitacion} />}
            {elegidos && mercado && (
              <FichaCierres
                tramo={elegidos}
                dias={dias}
                // El mercado no cuenta las republicaciones de otra y la agenda sí: puede traer más.
                tuyas={Math.min(
                  elegidos.count,
                  [...costa.delEquipo.values()].filter((dia) => dia >= elegidos.de && dia <= elegidos.a).length,
                )}
                enPlazo={mercado.kpis.abiertas}
                onIr={irAlDia}
              />
            )}
          </section>
        )}
      </div>
      {costa.sinPerfil && !preguntar && !pasos.comprobando && (
        <PedirTecnologias
          key={organizacion}
          onGuardado={alPrincipio}
          className="dark bg-rail text-foreground md:[&_form]:px-7 md:[&>[role=note]]:px-7"
        />
      )}
      {!pasos.enLugarDePuertas && (
        <Puertas puertas={costa.puertas} esperar={pasos.comprobando} onReintentar={() => actuar("reintentar")} />
      )}
      {pasos.banda && !preguntar && <PrimerosPasos {...pasos.banda} onDescartar={alPrincipio} />}
    </div>
  );
}
