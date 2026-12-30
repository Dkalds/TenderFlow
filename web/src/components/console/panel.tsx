"use client";

import * as React from "react";
import Link from "next/link";
import { ArrowRight, CircleAlert, RotateCcw, type LucideIcon } from "lucide-react";
import { cn, EMPTY, formatPercent } from "@/lib/utils";
import { detalleTecnico, getErrorMessage } from "@/lib/query-feedback";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { clasePestana, claseContador, useTeclasPestanas } from "./pestanas";
import { SUPERFICIE_PANEL } from "./superficie";

export { SUPERFICIE_PANEL } from "./superficie";
export { Aviso, type TonoAviso } from "./aviso";
export { clasePestana, claseContador, useTeclasPestanas } from "./pestanas";

/**
 * Vocabulario de panel de la consola.
 *
 * Es la parte del sistema de gráficos que aterriza en código: una sola forma de
 * panel, un solo título, y **los tres estados ocupando el mismo alto que el
 * gráfico real**, para que la página no salte al cargar. Antes cada pantalla
 * inventaba su tarjeta, su cabecera y su vacío, y la diferencia se notaba al
 * pasar de una a otra.
 *
 * Reglas duras que hereda del sistema de gráficos y conviene no romper:
 * - El color de serie se toma por índice de `lib/chart-colors.ts`, nunca a mano.
 * - «Otros» siempre en `chart-8`.
 * - Nunca dos ejes Y en un panel: dos paneles apilados compartiendo eje X.
 * - Clic en una marca = filtrar el ámbito, no navegar.
 *
 * Reglas de dibujo (las que estos primitivos fijan para toda la consola):
 * - **Rótulos de dato** en sans, en frase y a 12 px (`ROTULO_DATO`). Sin mono,
 *   sin versal, sin tracking. La versal queda solo en las cabeceras de columna
 *   de tabla (`CABECERA_COLUMNA` de `@/components/ui/table`).
 * - **Mono** solo para identificadores y código (expediente, CPV, NIF, claves,
 *   rutas): `Fact variant="codigo"`. Cifras, importes, fechas y palabras en
 *   sans; el `tnum` ya viene del body.
 * - **Cifra de KPI** en la display, a 26 px (20 si la celda es estrecha), en
 *   `StatCell`, que es el KPI canónico. Una por tira puede ir `destacado` (32 px).
 * - **Título de panel** a 16 px (`PanelTitle`): manda sobre las filas de 14.
 * - **Superficies** opacas (`bg-card`), sin degradados ni sombra. El énfasis de
 *   un panel es su borde (`tono`), nunca un relleno de color.
 * - **Tintes**: `/5` hover, `/10` seleccionado o chip, `/15` énfasis fuerte;
 *   bordes tintados `/30` o `/40`.
 * - **Iconos**: los títulos de panel, tarjeta, sección y hoja no llevan icono
 *   (salvo el chevron de un desplegable, a la derecha). Un botón con texto no
 *   lleva icono salvo `Download` = exportar, `Plus` = crear, `RotateCcw` =
 *   reintentar, y `ExternalLink` detrás del texto cuando sale de TenderFlow. Un
 *   botón solo-icono lleva `aria-label` y `Tooltip`. El mapa entidad → icono
 *   está en `lib/iconos.ts`.
 * - **Vacíos** con `PanelEmpty`, **errores** con `PanelError`, **avisos** con
 *   `Aviso`, **«ir a»** con `EnlaceIr`, **conmutadores** con `PanelTabs`
 *   (pestañas con panel) o `Segmented` (filtros y modos con `aria-pressed`).
 */

/* ── Rótulos ──────────────────────────────────────────────────────────── */

/**
 * Rótulo de un dato (etiqueta de KPI, de `Fact`, de un par clave-valor): sans,
 * en frase, a 12 px. Una sola receta para toda la consola; antes había ~29
 * combinaciones de mono, versal y tracking para el mismo papel.
 */
export const ROTULO_DATO = "text-tf-micro font-medium text-muted-foreground";

/* ── Tonos ────────────────────────────────────────────────────────────── */

/** Tono semántico del texto de un dato. */
export type TonoDato = "success" | "destructive" | "warning" | "primary" | "muted";

const TEXTO_TONO: Record<TonoDato, string> = {
  success: "text-success",
  destructive: "text-destructive",
  warning: "text-warning",
  primary: "text-primary",
  muted: "text-muted-foreground",
};

/* ── Panel ────────────────────────────────────────────────────────────── */

/**
 * Énfasis de un panel: solo el color del borde, sobre la misma superficie
 * opaca. Exportado para las superficies que no son un `Panel` (un `<section>`
 * con su propio `aria-labelledby`): `cn(SUPERFICIE_PANEL, TONO_PANEL.accent)`.
 */
export const TONO_PANEL = {
  accent: "border-primary-line",
  danger: "border-destructive/40",
} as const;

export type TonoPanel = keyof typeof TONO_PANEL;

/**
 * Rejilla de 1 px que junta celdas `Fact` o `StatCell` en un solo bloque: el
 * hueco de 1 px deja ver el divisor del fondo. Las columnas las pone quien la usa.
 */
export const REJILLA_DATOS = "grid gap-px overflow-hidden rounded-xl border border-divider bg-divider bg-clip-padding";

export function Panel({
  className,
  tono,
  children,
  ...props
}: React.HTMLAttributes<HTMLDivElement> & {
  /** Énfasis del panel: borde primario (`accent`) o destructivo (`danger`). */
  tono?: TonoPanel;
}) {
  return (
    <div className={cn(SUPERFICIE_PANEL, "px-4 py-4 md:px-5", tono && TONO_PANEL[tono], className)} {...props}>
      {children}
    </div>
  );
}

/** Título de panel: qué es, y en una línea de qué ámbito habla. */
export function PanelTitle({
  title,
  hint,
  actions,
  as: Nivel = "h3",
  id,
  className,
}: {
  title: React.ReactNode;
  hint?: React.ReactNode;
  actions?: React.ReactNode;
  /** Nivel del encabezado; `h2` cuando el panel es una sección de la página. */
  as?: "h2" | "h3";
  /** Para el `aria-labelledby` de la sección que lo contiene. */
  id?: string;
  className?: string;
}) {
  return (
    // En móvil la fila se parte: si las acciones no caben junto al título, bajan
    // a su propia línea en vez de empujar el panel (un selector de 224 px
    // desbordaba Equipo a 375 px). La pista no fuerza el salto (`basis-0`):
    // se queda junto al título y se recorta, como en escritorio.
    <div className={cn("mb-3 flex items-baseline gap-2 max-md:flex-wrap max-md:gap-y-2", className)}>
      <Nivel id={id} className="text-tf-lede flex-none font-semibold">
        {title}
      </Nivel>
      {hint && (
        <span className="text-tf-meta text-muted-foreground min-w-0 truncate max-md:flex-1 max-md:basis-0">{hint}</span>
      )}
      {actions && <div className="ml-auto flex flex-none items-center gap-1.5">{actions}</div>}
    </div>
  );
}

/**
 * Rótulo de sección dentro de un panel o de un inspector: en frase, a 13 px,
 * semibold y en gris. `hint` va a la derecha (un recuento, una fecha).
 */
export function SectionTitle({
  as: Nivel = "h4",
  children,
  hint,
  id,
  className,
}: {
  as?: "h3" | "h4";
  children: React.ReactNode;
  hint?: React.ReactNode;
  id?: string;
  className?: string;
}) {
  return (
    // El rótulo no se parte («Kit de / presentación»): la que cede es la pista,
    // que en móvil baja a su línea si no cabe al lado.
    <div
      className={cn("mb-2.5 flex items-baseline justify-between gap-2 max-md:flex-wrap max-md:gap-y-0.5", className)}
    >
      <Nivel id={id} className="text-tf-meta text-muted-foreground font-semibold max-md:flex-none">
        {children}
      </Nivel>
      {hint != null && hint !== false && <span className="text-tf-meta text-muted-foreground">{hint}</span>}
    </div>
  );
}

/* ── Dato suelto ──────────────────────────────────────────────────────── */

/** Cómo se lee el valor de un `Fact`. */
export type VarianteFact = "texto" | "cifra" | "codigo";

const VALOR_FACT: Record<VarianteFact, string> = {
  texto: "text-tf-body font-medium",
  cifra: "tf-tnum text-tf-body font-medium",
  codigo: "font-mono text-tf-body",
};

/**
 * Un dato suelto con su rótulo: la celda de las rejillas de ficha e inspector
 * (van en una rejilla de 1 px: `grid gap-px bg-divider`, como `StatStrip`).
 *
 * `variant`: `texto` (por defecto), `cifra` (importe, días, score: sans con
 * cifras tabulares) o `codigo` (expediente, CPV, NIF: mono). La mono es para
 * identificadores, nunca para cifras ni palabras.
 */
export function Fact({
  label,
  value,
  variant = "texto",
  tono,
  className,
}: {
  label: React.ReactNode;
  /** Sin valor (`null`/`undefined`) pinta la raya de vacío de la casa. */
  value: React.ReactNode;
  variant?: VarianteFact;
  tono?: TonoDato;
  className?: string;
}) {
  return (
    <div className={cn("bg-card min-w-0 px-3 py-2.5", className)}>
      <div className={cn("mb-1", ROTULO_DATO)}>{label}</div>
      <div className={cn(VALOR_FACT[variant], "leading-snug", tono && TEXTO_TONO[tono])}>
        {value ?? <span className="text-muted-foreground">{EMPTY}</span>}
      </div>
    </div>
  );
}

/* ── KPI ──────────────────────────────────────────────────────────────── */

/**
 * Tinte de una superficie pulsable que se apoya en otra (la celda de una tira
 * sobre la rejilla de 1 px): /5 al pasar y /10 al pulsar, mezclados con la
 * tarjeta y no transparentes, porque un `bg-primary-hover` dejaba ver el gris de
 * la rejilla y el hover salía sucio. El pulsado va sin transición (responde en
 * el mismo frame del pointer-down) y vuelve con la del elemento.
 */
const PULSABLE_SOBRE_TARJETA =
  "hover:bg-[color-mix(in_oklab,hsl(var(--primary))_5%,hsl(var(--card)))] active:bg-[color-mix(in_oklab,hsl(var(--primary))_10%,hsl(var(--card)))]";

type LargoImporte = "medio" | "largo" | "maximo";

/**
 * Cuánto ocupa un importe, o nada si el valor no lo es o es corto. Un importe
 * con un dígito menos es un importe falso, así que baja de talla en vez de
 * cortarse; en caracteres, porque las cifras son tabulares y el ancho sale de
 * ahí: «1.586.093 €» es medio, «117.228.427 €» largo y «1.459.873.146 €» máximo.
 */
function largoImporte(value: React.ReactNode): LargoImporte | undefined {
  if (typeof value !== "string" || !/^-?[\d.,]+\s(mil\s)?(M\s)?€$/.test(value)) return undefined;
  if (value.length >= 14) return "maximo";
  if (value.length === 13) return "largo";
  return value.length >= 10 ? "medio" : undefined;
}

/**
 * Los escalones de la cifra, por el ancho útil de su celda. Los dos primeros son
 * los de siempre; el resto solo actúa si la tira trae un importe que a esa talla
 * no cabría, y baja la tira entera: dos cifras vecinas a distinta talla leerían
 * como dos jerarquías. La destacada ya va a otra talla y a otro ancho: ni baja a
 * las demás ni la bajan.
 */
const TALLA_CIFRA = cn(
  "text-tf-title @[11rem]:text-tf-display",
  "group-has-[[data-importe=medio]]/tira:@max-[8.5rem]:text-tf-lede",
  "group-has-[[data-importe=largo]]/tira:@max-[12rem]:text-tf-title group-has-[[data-importe=largo]]/tira:@max-[9.25rem]:text-tf-lede",
  "group-has-[[data-importe=maximo]]/tira:@max-[14.5rem]:text-tf-title group-has-[[data-importe=maximo]]/tira:@max-[11rem]:text-tf-lede",
);
const TALLA_DESTACADA = {
  corto: "text-tf-display @[11rem]:text-tf-hero",
  medio: "text-tf-title @[11rem]:text-tf-display @[13.5rem]:text-tf-hero",
  largo: "text-tf-title @[12rem]:text-tf-display @[15rem]:text-tf-hero",
  maximo: "text-tf-lede @[11rem]:text-tf-title @[14.5rem]:text-tf-display @[18rem]:text-tf-hero",
} as const;

/**
 * Celda de una tira de estadísticas: **el KPI canónico de la consola**. Los KPIs
 * van pegados en una rejilla de 1 px (`StatStrip`), no en cuatro tarjetas
 * separadas: leen como una sola fila de dato en vez de como cuatro objetos que
 * compiten.
 *
 * La cifra va en la display, seminegrita y con cifras tabulares: a 26 px si la
 * celda mide 11 rem o más y a 20 si es más estrecha. No se corta nunca: un
 * importe largo baja de talla y un valor que es texto se parte en líneas.
 * El rótulo, a 12 px en frase (`ROTULO_DATO`).
 */
export function StatCell({
  label,
  value,
  hint,
  grafico,
  trend,
  badge,
  loading,
  href,
  tono,
  destacado,
  className,
}: {
  label: React.ReactNode;
  value: React.ReactNode;
  hint?: React.ReactNode;
  /**
   * La cifra que responde a la pregunta de la vista: una por tira como mucho,
   * a 32 px y sobre el tinte de la marca. El ancho lo pone quien la usa
   * (`className="col-span-2"`).
   */
  destacado?: boolean;
  /**
   * El dibujo de la cifra, entre el valor y su pie: una barra de proporción,
   * una regla con zonas, doce columnas. Un gráfico mínimo que sitúa el número,
   * no un segundo dato; mientras carga no se pinta.
   */
  grafico?: React.ReactNode;
  trend?: number;
  badge?: React.ReactNode;
  loading?: boolean;
  /**
   * Destino de la celda, cuando lo tiene. Ancla de verdad y no un `onClick` con
   * `router.push`: la celda que lo estrena venía de ser una tarjeta enlazada, y
   * degradarla a botón le habría quitado el clic-central, el «abrir en pestaña
   * nueva» y el destino en la barra de estado — tres cosas que ya tenía.
   */
  href?: string;
  /** Color semántico de la cifra (un estado, no decoración). */
  tono?: "success" | "destructive" | "warning";
  className?: string;
}) {
  const up = (trend ?? 0) >= 0;
  const importe = largoImporte(value);
  const talla = destacado ? TALLA_DESTACADA[importe ?? "corto"] : TALLA_CIFRA;
  const body = (
    <>
      {/* Con poco ancho el rótulo se parte en líneas en vez de cortarse: a media
          columna de 375 px quedaba en «Importe de licitación ponde…», y a un
          sexto de 1024, en «Concentración (…». La pista, solo en móvil. */}
      <div className="mb-1 flex min-w-0 items-center gap-1.5">
        <span className={cn("truncate max-xl:whitespace-normal", ROTULO_DATO)}>{label}</span>
        {badge}
      </div>
      {loading ? (
        // Mide lo que la línea de la cifra que va a haber.
        <div className={cn("flex h-[1lh] items-center", talla)}>
          <Skeleton className="h-[0.8em] w-24 rounded-sm" />
        </div>
      ) : (
        <div className="flex min-w-0 flex-wrap items-baseline gap-x-2">
          <span
            data-slot="stat-valor"
            data-importe={destacado ? undefined : importe}
            className={cn(
              "tf-tnum font-display min-w-0 font-semibold",
              importe && "whitespace-nowrap",
              talla,
              tono && TEXTO_TONO[tono],
            )}
          >
            {value}
          </span>
          {trend != null && (
            <span
              className={cn("tf-tnum text-tf-meta flex-none font-medium", up ? "text-success" : "text-destructive")}
            >
              {/* `formatPercent` y no `toFixed`: éste emite siempre el punto
                  decimal, y la tira sacaba «+768.9%» pegado a un «93,1%» del
                  panel de al lado. */}
              {up ? "+" : ""}
              {formatPercent(trend)}
            </span>
          )}
        </div>
      )}
      {grafico != null && !loading && <div className="mt-2">{grafico}</div>}
      {/* Dos líneas y no una: la nota es la base de la cifra, y a 1024 px se cortaba. */}
      {hint && (
        <div className="text-tf-meta text-muted-foreground mt-1 line-clamp-2 max-md:line-clamp-none">{hint}</div>
      )}
    </>
  );

  const base = cn("@container min-w-0 px-4 py-3", destacado ? "bg-accent" : "bg-card", className);
  const pulsable = cn("text-left transition-colors active:duration-0", PULSABLE_SOBRE_TARJETA);

  if (href) {
    return (
      <Link href={href} data-slot="stat-cell" className={cn(pulsable, base)}>
        {body}
      </Link>
    );
  }
  return (
    <div data-slot="stat-cell" className={base}>
      {body}
    </div>
  );
}

/**
 * Columnas desde `lg`, como clases literales y no como custom property en
 * `style`: la tira se renderiza en servidor, y un atributo `style` en ese HTML
 * es lo que bloquearía una CSP sin `'unsafe-inline'` (C2.8). Con la propiedad
 * bloqueada la rejilla caía a una columna.
 */
const COLUMNAS_LG = {
  2: "lg:grid-cols-2",
  3: "lg:grid-cols-3",
  4: "lg:grid-cols-4",
  5: "lg:grid-cols-5",
  6: "lg:grid-cols-6",
} as const;

/**
 * Contenedor de una tira de `StatCell`, con la rejilla de 1 px del sistema: dos
 * columnas por debajo de `lg` y las que pida `columns` a partir de ahí.
 */
export function StatStrip({
  columns = 4,
  sinMarco,
  className,
  children,
}: {
  columns?: keyof typeof COLUMNAS_LG;
  /**
   * Dentro de un `Panel`: sin caja propia, solo los filetes entre celdas, y con
   * el texto de la primera a plomo con el título del panel.
   */
  sinMarco?: boolean;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div
      className={cn(
        // Apretar seis KPIs en una pantalla de portátil los vuelve ilegibles
        // antes que compactos: dos columnas hasta `lg`.
        REJILLA_DATOS,
        // El nombre del grupo es el que mira `TALLA_CIFRA`.
        "group/tira grid-cols-2",
        COLUMNAS_LG[columns],
        sinMarco && "-mx-4 rounded-none border-0",
        // Una celda que trae su propio marco (`KpiCard` suelto) lo pierde dentro
        // de la tira: aquí el marco es la rejilla.
        "[&_[data-slot=stat-cell]]:rounded-none [&_[data-slot=stat-cell]]:border-0",
        // Con un número impar de celdas, la última ocupa la fila entera en
        // vez de dejar un hueco gris (el fondo de la rejilla) a su lado.
        "max-md:[&>*:last-child:nth-child(odd)]:col-span-2",
        className,
      )}
    >
      {children}
    </div>
  );
}

/* ── Estados: carga, vacío, error ─────────────────────────────────────── */

/**
 * Alturas de `PanelLoading` como clases literales, no como `style`: el
 * esqueleto es lo primero que llega en el HTML del servidor, y una CSP sin
 * `'unsafe-inline'` bloquea ese atributo (C2.8); sin él el esqueleto colapsaba.
 * Un alto nuevo es una fila aquí; sin ella, no compila.
 */
const ALTO_ESQUELETO = {
  56: "h-[56px]",
  84: "h-[84px]",
  96: "h-[96px]",
  140: "h-[140px]",
  150: "h-[150px]",
  160: "h-[160px]",
  164: "h-[164px]",
  180: "h-[180px]",
  192: "h-[192px]",
  200: "h-[200px]",
  220: "h-[220px]",
  260: "h-[260px]",
  300: "h-[300px]",
  320: "h-[320px]",
  340: "h-[340px]",
  350: "h-[350px]",
  360: "h-[360px]",
  380: "h-[380px]",
  400: "h-[400px]",
  420: "h-[420px]",
  480: "h-[480px]",
  560: "h-[560px]",
} as const;

export type AltoEsqueleto = keyof typeof ALTO_ESQUELETO;

/**
 * Los tres estados de un panel de datos, con el alto del contenido real para
 * que la página no salte cuando llega el dato.
 */
export function PanelLoading({ height = 260, className }: { height?: AltoEsqueleto; className?: string }) {
  return <Skeleton className={cn("w-full rounded-md", ALTO_ESQUELETO[height], className)} />;
}

/**
 * «No hay nada»: qué falta y, si ayuda, qué hacer. Sin baldosa de icono
 * tintada ni caja de borde discontinuo; si hace falta un icono, pequeño, gris y
 * en línea con el título.
 *
 * El texto tiene que ser concreto («Ningún CPV con adjudicaciones en el ámbito
 * actual. Amplía las fechas.»), no «Sin datos».
 */
export function PanelEmpty({
  title,
  hint,
  icon: Icono,
  action,
  size = "md",
  muestra,
  height,
  className,
}: {
  /** Qué falta, en una línea. */
  title?: React.ReactNode;
  /** Por qué, o qué hacer. */
  hint?: React.ReactNode;
  icon?: LucideIcon;
  /** Un `Button` (outline `sm`; primario solo si es el primer paso). */
  action?: React.ReactNode;
  /**
   * `md` (por defecto) para un panel o una página; `sm` dentro de una lista;
   * `linea` cuando lo normal es que no haya nada: una frase bajo el título, sin
   * reservar alto; `pagina` cuando el vacío es la pantalla entera: alineado a la
   * izquierda, con titular y su siguiente paso en `action`.
   */
  size?: "linea" | "sm" | "md" | "pagina";
  /**
   * Solo con `pagina`: lo que se verá aquí cuando haya datos, con los nombres
   * reales de las columnas o de las fases y una línea que explica cada una.
   */
  muestra?: ReadonlyArray<{ titulo: string; descripcion: string }>;
  height?: number;
  className?: string;
}) {
  const enLinea = size === "linea";
  const dePagina = size === "pagina";
  const icono = Icono ? <Icono className="text-muted-foreground h-4 w-4 flex-none" aria-hidden="true" /> : null;
  const vacio = (
    <div
      // `status` y no un div mudo: pasar de «cargando» a «no hay nada» es un
      // cambio de estado que el lector de pantalla tiene que oír.
      role="status"
      className={cn(
        dePagina && "px-5 py-8 md:px-8 md:py-12",
        !enLinea && !dePagina && "grid place-items-center px-4 text-center",
        !enLinea && !dePagina && (size === "sm" ? "py-5" : "py-9"),
        className,
      )}
      style={height ? { minHeight: height } : undefined}
    >
      <div className={enLinea ? "flex flex-wrap items-baseline gap-x-2" : "max-w-[420px]"}>
        {title && (
          <p
            className={cn(
              "text-foreground inline-flex items-center gap-1.5",
              dePagina ? "font-display text-tf-title font-semibold text-balance" : "text-tf-body font-medium",
            )}
          >
            {icono}
            {title}
          </p>
        )}
        {hint && (
          <p
            className={cn(
              dePagina ? "text-tf-body" : "text-tf-meta",
              "text-muted-foreground",
              title && !enLinea && "mt-1",
              !title && icono && "inline-flex items-center gap-1.5",
            )}
          >
            {!title && icono}
            {hint}
          </p>
        )}
        {action && <div className={cn("flex", dePagina ? "mt-5" : "mt-3 justify-center")}>{action}</div>}
      </div>
    </div>
  );
  if (!muestra) return vacio;
  // Fuera del `status`: el aviso que oye el lector de pantalla es el de arriba.
  return (
    <div>
      {vacio}
      <dl
        aria-label="Lo que verás aquí"
        className="grid gap-x-6 gap-y-3 px-5 pb-8 md:grid-cols-[repeat(auto-fit,minmax(9rem,1fr))] md:px-8 md:pb-12"
      >
        {muestra.map(({ titulo, descripcion }) => (
          <div key={titulo} className="border-divider flex flex-col border-t pt-3">
            <dt className="text-tf-meta font-semibold">{titulo}</dt>
            <dd className="text-muted-foreground text-tf-micro mt-0.5">{descripcion}</dd>
            {/* Huecos, no filas de ejemplo: un dato inventado se tomaría por real (ADR-014). */}
            <dd aria-hidden="true" className="mt-auto hidden gap-2 pt-4 md:grid">
              <span className="bg-muted h-3 w-5/6 rounded-sm" />
              <span className="bg-muted h-3 w-3/5 rounded-sm opacity-60" />
              <span className="bg-muted h-3 w-2/3 rounded-sm opacity-30" />
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

/**
 * Un fallo en línea: mensaje humano, «Reintentar» y el «Detalle técnico»
 * plegado. **Un solo aviso por fallo**: la consulta cuyo error se pinta aquí
 * lleva `meta: META_ERROR_EN_LINEA` (`lib/query-feedback`) para no lanzar
 * además el toast.
 *
 * - `error`: lo que lanzó la consulta. Da el mensaje visible
 *   (`getErrorMessage`) y el detalle técnico (estado, método y ruta).
 * - `message`: el mensaje visible, si el llamador tiene uno mejor.
 * - `detail`: el detalle técnico explícito. Nunca se enseña abierto: rutas,
 *   códigos y `error.message` crudos van plegados, para soporte.
 * - `variant="inline"`: sin caja, para cuando ya está dentro de un `Panel`.
 */
export function PanelError({
  title = "No se pudo cargar",
  error,
  message,
  detail,
  onRetry,
  action,
  variant = "bloque",
  height,
  className,
}: {
  title?: React.ReactNode;
  error?: unknown;
  message?: React.ReactNode;
  detail?: React.ReactNode;
  onRetry?: () => void;
  /** La salida cuando reintentar no basta: el enlace a la lista de la que cuelga. */
  action?: React.ReactNode;
  variant?: "bloque" | "inline";
  height?: number;
  className?: string;
}) {
  const hayError = error !== undefined && error !== null;
  const texto = message ?? (hayError ? getErrorMessage(error) : undefined);
  const tecnico = detail ?? (hayError ? detalleTecnico(error) : undefined);
  return (
    <div
      role="alert"
      className={cn(
        variant === "inline"
          ? "py-3"
          : "border-destructive/40 bg-card grid place-items-center rounded-xl border px-6 py-5",
        className,
      )}
      style={height ? { minHeight: height } : undefined}
    >
      <div className="max-w-[520px] min-w-0">
        <div className="flex items-start gap-2">
          <CircleAlert className="text-destructive mt-px h-4 w-4 flex-none" aria-hidden="true" />
          <div className="min-w-0">
            <p className="text-tf-body text-foreground font-semibold">{title}</p>
            {texto && <p className="text-tf-meta text-muted-foreground mt-0.5">{texto}</p>}
          </div>
        </div>
        {(onRetry || action) && (
          <div className="mt-3 ml-6 flex flex-wrap items-center gap-x-4 gap-y-2">
            {onRetry && (
              <Button type="button" variant="outline" size="sm" onClick={onRetry}>
                <RotateCcw aria-hidden="true" />
                Reintentar
              </Button>
            )}
            {action}
          </div>
        )}
        {tecnico && (
          <details className="text-tf-meta text-muted-foreground mt-2.5 ml-6">
            <summary className="hover:text-foreground w-fit cursor-pointer rounded-sm select-none">
              Detalle técnico
            </summary>
            <p className="text-tf-micro mt-1.5 font-mono break-all">{tecnico}</p>
          </details>
        )}
      </div>
    </div>
  );
}

/* ── Avisos: `Aviso` vive en `./aviso` (ver allí por qué) y se reexporta arriba. ── */

/* ── Enlace «ir a» ────────────────────────────────────────────────────── */

type EnlaceIrProps = Omit<React.ComponentProps<typeof Link>, "children" | "className"> & {
  children: React.ReactNode;
  className?: string;
};

/**
 * «Ir a» dentro de TenderFlow: texto en primario con `ArrowRight` detrás. El
 * hover solo cambia el color (se ve decenas de veces al día: no se desplaza
 * nada). La flecha es un icono con `aria-hidden`; nunca un «→» en el texto, que
 * el lector de pantalla leería. Para salir de la app, `ExternalLink`. Con el
 * dedo recibe el toque en 44 px de alto (`diana-tactil`): pintado mide 16.
 */
export function EnlaceIr({ children, className, ...props }: EnlaceIrProps) {
  return (
    <Link
      {...props}
      className={cn(
        "diana-tactil text-tf-meta text-primary hover:text-foreground inline-flex items-center gap-1 font-medium transition-colors",
        className,
      )}
    >
      {children}
      <ArrowRight className="h-3.5 w-3.5 flex-none" aria-hidden="true" />
    </Link>
  );
}

/* ── Pestañas y conmutadores ──────────────────────────────────────────── */

// `clasePestana`, `claseContador` y `useTeclasPestanas` viven en `./pestanas` y se
// reexportan arriba: el login los usa sin cargar el resto de este módulo.

/** Los ids que unen una pestaña con su panel (`aria-controls`/`aria-labelledby`). */
function idsDePestana(idBase: string, key: string) {
  return { tab: `${idBase}-tab-${key}`, panel: `${idBase}-panel-${key}` };
}

/**
 * Los atributos del panel de la pestaña activa, cuando `PanelTabs` recibe
 * `idBase`: el lector de pantalla anuncia de qué pestaña es el contenido y
 * `aria-controls` tiene adónde apuntar.
 */
export function panelDePestana(idBase: string, key: string) {
  const ids = idsDePestana(idBase, key);
  return { role: "tabpanel", id: ids.panel, "aria-labelledby": ids.tab, tabIndex: 0 } as const;
}

/**
 * Cortes de un panel: las pestañas que sustituyen a apilar nueve gráficos uno
 * debajo de otro. Mismo gesto que el conmutador de vistas del espacio, un nivel
 * más abajo.
 *
 * Teclado del patrón de pestañas de WAI-ARIA: solo la activa está en el orden
 * de tabulación, y las flechas, Inicio y Fin mueven entre ellas y la activan.
 */
export function PanelTabs<T extends string>({
  tabs,
  value,
  onChange,
  label,
  idBase,
  className,
}: {
  tabs: { key: T; label: string; badge?: React.ReactNode }[];
  value: T;
  onChange: (next: T) => void;
  label: string;
  /** Con él, cada pestaña apunta a su panel (`panelDePestana`). */
  idBase?: string;
  className?: string;
}) {
  const claves = React.useMemo(() => tabs.map((tab) => tab.key), [tabs]);
  const { ref, onKeyDown } = useTeclasPestanas(claves, value, onChange);

  return (
    <div
      ref={ref}
      role="tablist"
      aria-label={label}
      className={cn("border-divider flex flex-wrap items-center gap-0.5 border-b pb-2", className)}
    >
      {tabs.map((tab) => {
        const on = tab.key === value;
        const ids = idBase ? idsDePestana(idBase, tab.key) : null;
        return (
          <button
            key={tab.key}
            type="button"
            role="tab"
            id={ids?.tab}
            // Solo la activa: las otras no tienen panel montado, y un
            // `aria-controls` que apunta a un id inexistente es un error.
            aria-controls={on ? ids?.panel : undefined}
            aria-selected={on}
            tabIndex={on ? 0 : -1}
            onKeyDown={onKeyDown}
            onClick={() => onChange(tab.key)}
            className={clasePestana(on)}
          >
            {tab.label}
            {/* El espacio separa etiqueta y recuento en el nombre accesible
                («Cola 3», no «Cola3»); en un flex no ocupa sitio. */}
            {tab.badge != null && (
              <>
                {" "}
                <span className={claseContador(on)}>{tab.badge}</span>
              </>
            )}
          </button>
        );
      })}
    </div>
  );
}

/** Una opción de `Segmented`. */
export interface OpcionSegmented<T extends string> {
  value: T;
  label: React.ReactNode;
  /** Recuento junto a la etiqueta; forma parte del nombre accesible. */
  count?: number | string;
}

/**
 * Conmutador de modo o filtro (Cómoda/Compacta, Búsqueda/Preguntar, los
 * segmentos del Radar): botones con `aria-pressed` y la misma piel que
 * `PanelTabs`. Para pestañas con panel, `PanelTabs`; esto no promete el
 * teclado de un `tablist`, cada opción es una parada de Tab.
 */
export function Segmented<T extends string>({
  value,
  onChange,
  options,
  "aria-label": ariaLabel,
  size = "sm",
  className,
}: {
  value: T;
  onChange: (next: T) => void;
  options: readonly OpcionSegmented<T>[];
  "aria-label": string;
  /** `sm` (28 px en escritorio, por defecto) o `xs` (24 px, barras densas). */
  size?: "sm" | "xs";
  className?: string;
}) {
  return (
    <div role="group" aria-label={ariaLabel} className={cn("inline-flex flex-wrap items-center gap-0.5", className)}>
      {options.map((opcion) => {
        const on = opcion.value === value;
        return (
          <button
            key={opcion.value}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(opcion.value)}
            className={cn(clasePestana(on), size === "xs" && "text-tf-micro h-6 px-2 md:h-6")}
          >
            {opcion.label}
            {opcion.count != null && (
              <>
                {" "}
                <span className={claseContador(on)}>{opcion.count}</span>
              </>
            )}
          </button>
        );
      })}
    </div>
  );
}
