import { Badge } from "@/components/ui/badge";
import type { PursuitDecision, PursuitOutcome, PursuitStatus } from "@/hooks/use-pursuits";
import {
  cn,
  daysLeft,
  formatDate as formatDateBase,
  formatFechaExpediente,
  formatHoraMinuto,
  ZONA_ES,
} from "@/lib/utils";

const statusCopy: Record<PursuitStatus, string> = {
  identified: "Identificada",
  qualifying: "En cualificación",
  go_no_go: "Decisión",
  preparing: "Preparando oferta",
  submitted: "Presentada",
  won: "Ganada",
  lost: "Perdida",
  withdrawn: "Retirada",
};

const decisionCopy: Record<PursuitDecision, string> = {
  pending: "Pendiente",
  go: "GO",
  no_go: "NO-GO",
};

const outcomeCopy: Record<PursuitOutcome, string> = {
  pending: "Sin cerrar",
  won: "Ganada",
  lost: "Perdida",
  // El backend casa `cancelled` con el estado `withdrawn` uno a uno
  // (`_TERMINAL_OUTCOME`): es la misma cosa, y la acción que la produce se
  // llama «Retirar». «Cancelada» junto a una fase «Retirada» parecían dos.
  cancelled: "Retirada",
};

export function statusLabel(status: PursuitStatus): string {
  return statusCopy[status];
}

export function decisionLabel(decision: PursuitDecision): string {
  return decisionCopy[decision];
}

export function outcomeLabel(outcome: PursuitOutcome): string {
  return outcomeCopy[outcome];
}

/**
 * Igual que `formatDate` de `lib/utils.ts`, pero con el copy de dominio para el
 * caso vacío: aquí la fecha es siempre un plazo de presentación, así que "Sin
 * fecha límite" dice más que la raya genérica.
 */
export function formatDate(value: string | null | undefined): string {
  if (!value) return "Sin fecha límite";
  return formatDateBase(value);
}

// Una fecha sola también puede llegar como medianoche sin zona desde el DTO.
export function tieneHora(value: string): boolean {
  return /T\d{2}:\d{2}.*(?:Z|[+-]\d{2}:?\d{2})$/.test(value);
}

export function daysUntil(value: string | null | undefined, ahora: number = Date.now()): string | null {
  return plazoVisual(value, ahora)?.texto ?? null;
}

function textoDePlazo(difference: number, vencido: boolean): string {
  if (difference < 0) return `Vencida hace ${Math.abs(difference)} d`;
  if (difference === 0) return vencido ? "Venció hoy" : "Vence hoy";
  return `${difference} d para cierre`;
}

/**
 * El plazo en la tarjeta del tablero, donde es lo primero que se lee: una frase
 * entera, sin abreviar. `daysUntil` es la forma corta de tablas y fichas.
 */
export function plazoEnFrase(dias: number): string {
  if (dias < -1) return `Venció hace ${-dias} días`;
  if (dias === -1) return "Venció ayer";
  if (dias === 0) return "Cierra hoy";
  if (dias === 1) return "Cierra mañana";
  return `Cierra en ${dias} días`;
}

/** Cuándo toca la próxima acción, para leerse detrás de ella: «Convocar comité · mañana». */
export function cuandoToca(dias: number): string {
  if (dias < -1) return `hace ${-dias} días`;
  if (dias === -1) return "ayer";
  if (dias === 0) return "hoy";
  if (dias === 1) return "mañana";
  return `en ${dias} días`;
}

export function PursuitStatusBadge({ status }: { status: PursuitStatus }) {
  const variant =
    status === "won"
      ? "success"
      : status === "lost" || status === "withdrawn"
        ? "destructive"
        : status === "submitted"
          ? "info"
          : status === "go_no_go"
            ? "warning"
            : "secondary";
  return <Badge variant={variant}>{statusLabel(status)}</Badge>;
}

/**
 * Identidad del lote de una oportunidad, o `null` si es del expediente entero.
 *
 * Desde la revisión `v110` un mismo expediente puede tener una oportunidad por
 * lote, con precio, responsable y decisión propios. Sin esta etiqueta, dos
 * tarjetas del mismo expediente son indistinguibles en el tablero.
 *
 * `lote_numero` es el dato duradero; `lote_id` y `lote_titulo` los resuelve la
 * API contra `lotes` en cada lectura y vienen vacíos si el pliego dejó de
 * publicar ese lote — la oportunidad sigue diciendo para cuál se abrió.
 */
export function loteEtiqueta(pursuit: PursuitConLote): string | null {
  if (!pursuit.lote_numero) return null;
  const numero = `Lote ${pursuit.lote_numero}`;
  return pursuit.lote_titulo ? `${numero} · ${pursuit.lote_titulo}` : numero;
}

export interface PursuitConLote {
  lote_numero?: string | null;
  lote_titulo?: string | null;
}

export function PursuitLoteBadge({ pursuit }: { pursuit: PursuitConLote }) {
  const etiqueta = loteEtiqueta(pursuit);
  if (!etiqueta) return null;
  return (
    <Badge variant="outline" size="sm">
      {etiqueta}
    </Badge>
  );
}

/* ── Plazo: la rampa de urgencia como dato, no como adorno ─────────── */

export type BandaPlazo = "pasado" | "critico" | "alto" | "medio" | "holgado";

/**
 * Clases estáticas por banda. El JIT de Tailwind no ve una clase compuesta en
 * tiempo de ejecución, así que la tabla se escribe entera aunque se repita.
 */
const PLAZO_CLASES: Record<BandaPlazo, { texto: string }> = {
  pasado: { texto: "text-muted-foreground" },
  critico: { texto: "text-[hsl(var(--urgency-critical))]" },
  alto: { texto: "text-[hsl(var(--urgency-high))]" },
  medio: { texto: "text-[hsl(var(--urgency-medium))]" },
  holgado: { texto: "text-[hsl(var(--urgency-low))]" },
};

export interface PlazoVisual {
  dias: number;
  fecha: string;
  hora: string | null;
  banda: BandaPlazo;
  /** Relleno de la barra, 0–100: cuanto más cerca el plazo, más llena. */
  pct: number;
  texto: string;
  clases: { texto: string };
}

/**
 * El plazo de presentación como algo que se ve de un vistazo.
 *
 * Los cortes son los de la rampa `--urgency-*` de `globals.css`, no unos
 * nuevos: crítico hasta 3 días, alto hasta 7, medio hasta 21 y holgado a partir
 * de ahí. La barra se llena contra una ventana de 60 días, que es el horizonte
 * típico de un anuncio; más allá el relleno se queda en su mínimo y lo que
 * informa es el texto.
 *
 * El color nunca va solo: la banda acompaña siempre al texto con los días, que
 * es lo que lee quien no distingue los tonos de la rampa.
 */
export function plazoVisual(value: string | null | undefined, ahora: number = Date.now()): PlazoVisual | null {
  if (!value) return null;
  const conHora = tieneHora(value);
  const fecha = conHora ? value : value.slice(0, 10);
  const dias = daysLeft(fecha, ahora);
  if (dias === null) return null;
  const vencido = dias < 0 || (conHora && Date.parse(value) <= ahora);
  const banda: BandaPlazo = vencido
    ? "pasado"
    : dias <= 3
      ? "critico"
      : dias <= 7
        ? "alto"
        : dias <= 21
          ? "medio"
          : "holgado";
  const pct = vencido ? 0 : Math.max(6, Math.round(((60 - Math.min(dias, 60)) / 60) * 100));
  return {
    dias,
    fecha: formatFechaExpediente(fecha),
    hora: conHora ? formatHoraMinuto(value, "es-ES", ZONA_ES) : null,
    banda,
    pct,
    texto: textoDePlazo(dias, vencido),
    clases: PLAZO_CLASES[banda],
  };
}

// En oscuro el rojo sobre su tinte baja de 4,5:1: borde y texto, como el
// `Badge` destructivo.
const CHIP_ROJO =
  "bg-[hsl(var(--urgency-critical)/0.1)] text-[hsl(var(--urgency-critical))] dark:border-[hsl(var(--urgency-critical)/0.4)] dark:bg-transparent";
const CHIP_NEUTRO = "bg-secondary text-foreground";

/**
 * La misma regla que `CHIP_PLAZO`, para el plazo suelto: la única de color de
 * plazos de licitaciones y oportunidades. `neutro` es el tono de lo que no
 * aprieta: gris en una tabla o en una barra, donde la tinta pesaría más que el rojo.
 */
export function tonoPlazo({ banda }: Pick<PlazoVisual, "banda">, neutro = "text-foreground"): string {
  return banda === "medio" || banda === "holgado" ? neutro : PLAZO_CLASES[banda].texto;
}

/** Color solo en la última semana: con toda la rampa, el tablero entero iba en ámbar. */
const CHIP_PLAZO: Record<BandaPlazo, string> = {
  pasado: CHIP_ROJO,
  critico: CHIP_ROJO,
  alto: "bg-warning/10 text-warning",
  medio: CHIP_NEUTRO,
  holgado: CHIP_NEUTRO,
};

/** El plazo en frase dentro de un chip: el tablero y las publicaciones de una cuenta. */
export function ChipPlazo({ plazo }: { plazo: PlazoVisual }) {
  return (
    <Badge size="sm" className={cn("tf-tnum border-transparent font-semibold", CHIP_PLAZO[plazo.banda])}>
      {plazo.banda === "pasado" && plazo.dias === 0
        ? `Venció hoy a las ${plazo.hora}`
        : `${plazoEnFrase(plazo.dias)}${plazo.hora && plazo.banda !== "pasado" ? ` a las ${plazo.hora}` : ""}`}
    </Badge>
  );
}

/**
 * Iniciales para el avatar del responsable. Sin nombre devuelve la raya del
 * resto de la consola, que es lo que significa "nadie lo tiene asignado".
 */
export function iniciales(nombre: string | null | undefined): string {
  if (!nombre?.trim()) return "\u2014";
  const letras = nombre
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((parte) => parte[0]?.toLocaleUpperCase("es") ?? "")
    .join("");
  return letras || "\u2014";
}
