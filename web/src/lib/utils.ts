import { type ClassValue, clsx } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

/**
 * `twMerge` con los tamaños propios de `globals.css`: la escala tipográfica
 * (`--text-tf-*`) y el de los campos de formulario (`--text-campo`).
 *
 * Sin configurar, tailwind-merge solo reconoce como tamaño los de Tailwind
 * (`text-xs`, `text-sm`…) y toma cualquier otro `text-*` por un color. Veía
 * `cn("text-tf-body", "text-muted-foreground")` como dos colores en conflicto y
 * se quedaba con el último: el tamaño desaparecía y el texto heredaba el del
 * padre. Le pasaba a todo sitio donde el tamaño compartía `cn()` con un color:
 * el path de fases, las cifras de la ficha y de la tarjeta del tablero, las
 * listas de /empresas. Declarados como tamaños, conviven con el color y se
 * resuelven contra `text-sm` y compañía como cualquier otro tamaño: gana el
 * último. Es lo que deja que el tamaño que un llamador pasa a `Input` o
 * `Textarea` sustituya a su `text-campo`.
 *
 * Un tamaño nuevo en la hoja tiene que entrar también aquí; el test de `cn`
 * lee `globals.css` y falla si falta alguno.
 */
const twMerge = extendTailwindMerge({
  extend: {
    theme: {
      // eslint-disable-next-line no-restricted-syntax -- es la talla `--text-tf-display`, no la clase retirada `tf-display`
      text: ["tf-micro", "tf-meta", "tf-body", "tf-lede", "tf-title", "tf-display", "tf-hero", "campo"],
    },
  },
});

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/**
 * Marcador único de "sin dato" para todos los formateadores.
 *
 * Era `"-"` (guion) aquí y `"—"` (raya) en los cuatro formateadores locales que
 * duplicaban estas funciones, así que la misma condición se dibujaba de dos
 * formas distintas según la pantalla. La raya es la convención tipográfica para
 * un valor ausente en una tabla; el guion es un signo menos.
 */
export const EMPTY = "—";

/**
 * Un número que no se puede pintar. `NaN` y los infinitos no llegan de la API
 * (JSON no los tiene), pero una división en el cliente los fabrica —`0 / 0`
 * con un total a cero—, y sin esta guarda acababan en pantalla como «NaN%» o
 * «∞ €». Son «sin dato», igual que `null`.
 */
function sinDato(value: number | null | undefined): value is null | undefined {
  return value == null || !Number.isFinite(value);
}

const numberFormatCache = new Map<string, Intl.NumberFormat>();

function getNumberFormat(key: string, locale: string, options?: Intl.NumberFormatOptions): Intl.NumberFormat {
  let formatter = numberFormatCache.get(key);
  if (!formatter) {
    formatter = new Intl.NumberFormat(locale, options);
    numberFormatCache.set(key, formatter);
  }
  return formatter;
}

/**
 * Format a number as currency (EUR by default).
 */
export function formatCurrency(value: number | null | undefined, locale = "es-ES", currency = "EUR"): string {
  if (sinDato(value)) return EMPTY;
  return getNumberFormat(`cur:${locale}:${currency}`, locale, {
    style: "currency",
    currency,
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  }).format(value);
}

/**
 * Format a currency value compactly, for KPI chrome where the full figure
 * doesn't fit (`1,2 M €` instead of `1.234.567 €`).
 *
 * Delegates the abbreviation to `Intl` on purpose. A hand-rolled version used
 * to divide by 1e9 and append `"B €"`, which reads as *billón* (10¹²) to a
 * Spanish speaker — the KPI claimed a figure a thousand times the real one.
 * It also mixed separators: `.toFixed(1)` emits a decimal point in the same
 * bar where `formatNumber` emits points as thousands separators.
 */
export function formatCompactCurrency(value: number | null | undefined, locale = "es-ES", currency = "EUR"): string {
  if (sinDato(value)) return EMPTY;
  // CLDR `es` escribe 10⁹–10¹⁰ como «2922,8 M €» y a partir de 10¹⁰ como
  // «11 mil M €»: en una misma lista salían las dos formas. Desde 10⁹, siempre
  // «mil M €».
  if (locale.startsWith("es") && currency === "EUR" && Math.abs(value) >= 1e9) {
    const milMillones = getNumberFormat(`compact-bn:${locale}`, locale, {
      maximumFractionDigits: 1,
    }).format(value / 1e9);
    return `${milMillones} mil M €`;
  }
  return getNumberFormat(`compact:${locale}:${currency}`, locale, {
    style: "currency",
    currency,
    notation: "compact",
    maximumFractionDigits: 1,
    // Sin este mínimo explícito, `compact` fija también el mínimo en 1 y saca
    // "2500,0 M €" / "0,0 €" — un decimal que no aporta a una cifra abreviada.
    minimumFractionDigits: 0,
  }).format(value);
}

/**
 * Format a number with thousands separators.
 *
 * Con `decimales`, fija ese número exacto de decimales (`4.25` con 1 →
 * "4,3"). Sustituye al `toFixed(n).replace(".", ",")` hecho a mano, que no
 * agrupa miles y deja el punto si alguien olvida el `replace`.
 */
export function formatNumber(
  value: number | null | undefined,
  locale = "es-ES",
  { agruparSiempre = false, decimales }: { agruparSiempre?: boolean; decimales?: number } = {},
): string {
  if (sinDato(value)) return EMPTY;
  // `es-ES` no agrupa los números de cuatro dígitos (`minimumGroupingDigits` es
  // 2 en este locale), así que "1038" y "417.182" salen con formatos distintos.
  // Correcto en prosa; malo cuando las cifras se leen como una serie, que es lo
  // que pasa en la franja de la portada: parecen de familias distintas. Se pide
  // explícitamente donde estorba, en vez de cambiarlo para toda la aplicación.
  const opciones: Intl.NumberFormatOptions = agruparSiempre ? { useGrouping: "always" } : {};
  if (decimales !== undefined) {
    opciones.minimumFractionDigits = decimales;
    opciones.maximumFractionDigits = decimales;
  }
  const cacheKey = `num:${locale}:${agruparSiempre ? "1" : "0"}:${decimales ?? ""}`;
  return getNumberFormat(cacheKey, locale, opciones).format(value);
}

/**
 * Tamaño de fichero legible en castellano: «830 B», «12 KB», «1,5 MB».
 *
 * Potencias de 1024, que es como mide el servidor sus topes (25 MiB son
 * 26 214 400 bytes): con potencias de mil, el máximo anunciado y el de un
 * fichero rechazado por poco no cuadrarían. Se rotula KB/MB, que es lo que
 * enseñan el explorador de ficheros y el gestor de descargas.
 */
export function formatTamano(bytes: number | null | undefined): string {
  if (sinDato(bytes)) return EMPTY;
  if (bytes < 1024) return `${bytes} B`;
  const unidades = ["KB", "MB", "GB"];
  let valor = bytes / 1024;
  let i = 0;
  while (valor >= 1024 && i < unidades.length - 1) {
    valor /= 1024;
    i += 1;
  }
  const maxFrac = valor < 10 ? 1 : 0;
  const cifra = getNumberFormat(`tam:${maxFrac}`, "es-ES", { maximumFractionDigits: maxFrac }).format(valor);
  return `${cifra} ${unidades[i]}`;
}

/**
 * Format a percentage.
 */
export function formatPercent(value: number | null | undefined, decimals = 1): string {
  if (sinDato(value)) return EMPTY;
  // El valor entra ya como porcentaje (12.5 → "12,5%"), no como fracción.
  // `toFixed` siempre emite el punto como separador decimal; lo pasamos a coma
  // (convención es-ES) conservando los mismos decimales y el sufijo %.
  return `${value.toFixed(decimals).replace(".", ",")}%`;
}

/**
 * Mes «YYYY-MM» en su forma abreviada castellana: «2026-07» → «jul».
 *
 * Con `withYear`, «jul 2026» — hace falta cuando se comparan dos meses de años
 * distintos y «ene vs dic» no dice cuál es cuál. El punto que `Intl` añade en
 * castellano («jul.») se quita: en una etiqueta de 10 px se lee como final de
 * frase. Una cadena que no tenga la forma esperada se devuelve tal cual.
 */
export function formatMonth(mes: string, withYear = false, locale = "es-ES"): string {
  const [year, month] = mes.split("-");
  const date = new Date(Number(year), Number(month) - 1, 1);
  if (!year || !month || isNaN(date.getTime())) return mes;
  const label = new Intl.DateTimeFormat(locale, { month: "short" }).format(date).replace(".", "");
  return withYear ? `${label} ${year}` : label;
}

/**
 * Clave de trimestre `AAAA-QN` para una fecha (p. ej. `2026-Q4`), usada para
 * consultar o comparar con `prevision_trimestral`. Devuelve `""` ante una fecha
 * nula o inválida para evitar `"NaN-QNaN"` y comparaciones falsas con retraso.
 */
export function trimestreDe(fecha: Date | null | undefined): string {
  if (!fecha || Number.isNaN(fecha.getTime())) return "";
  return `${fecha.getFullYear()}-Q${Math.floor(fecha.getMonth() / 3) + 1}`;
}

/**
 * Format a date for display.
 * Handles ISO (YYYY-MM-DD) and legacy DD/MM/YYYY formats from the CODICE parser.
 *
 * NOTE (temporal — defensa en profundidad): the CODICE parser now normalises
 * every date to ISO at the ingestion boundary (RFC norm-fechas, 2026-06-16)
 * and the DB rejects non-ISO via CHECK GLOB. This safety net only matters for
 * legacy rows older than migration v22 that the backfill has not yet rewritten.
 * Remove the DD/MM/YYYY branch once the backfill (step 5 of the RFC, gated by
 * human approval) has run in production.
 */
export function formatDate(
  date: string | Date | null | undefined,
  locale = "es-ES",
  /**
   * Zona en la que interpretar el instante. Por defecto, la del runtime.
   *
   * Importa en lo que se renderiza en servidor: ahí el runtime es UTC, así que
   * un instante de las 00:30 en Madrid se pinta con la fecha del día anterior
   * para un lector español. Los componentes cliente no lo necesitan —el
   * navegador ya está en la zona del usuario— pero los Server Components de la
   * superficie pública sí, y su público es de un solo país.
   */
  timeZone?: string,
): string {
  if (!date) return EMPTY;
  let d: Date;
  if (typeof date === "string") {
    // Handle DD/MM/YYYY or DD-MM-YYYY (legacy CODICE format)
    const dmy = date.match(/^(\d{2})[/\-](\d{2})[/\-](\d{4})$/);
    if (dmy) {
      d = new Date(`${dmy[3]}-${dmy[2]}-${dmy[1]}`);
    } else {
      d = new Date(date);
    }
  } else {
    d = date;
  }
  // Un texto que no es fecha se devuelve tal cual: se ve el dato crudo. Un
  // `Date` inválido no tiene dato crudo que enseñar —su `toString()` es
  // literalmente «Invalid Date»—, así que es la raya, como en el resto de
  // formateadores de fecha.
  if (isNaN(d.getTime())) return typeof date === "string" ? date : EMPTY;
  return d.toLocaleDateString(locale, {
    year: "numeric",
    month: "short",
    day: "numeric",
    ...(timeZone ? { timeZone } : {}),
  });
}

/**
 * Zona horaria del dominio: la contratación pública española.
 *
 * Se pasa explícitamente en lo que se renderiza en servidor. Sin ella el
 * runtime de Next (UTC) decide la fecha, y en la franja de horas nocturnas eso
 * significa publicar el día anterior al que el visitante tiene en el reloj.
 */
export const ZONA_ES = "Europe/Madrid";

/**
 * El día de una fecha del expediente, en Madrid. Las de licitación que el
 * servidor pinta en la consola van con esta: con `formatDate` a secas, un plazo
 * a medianoche de Madrid sale con un día en el HTML y con otro en el navegador
 * (React #418), y no cuadra con los días que cuenta `daysLeft`.
 */
export function formatFechaExpediente(date: string | Date | null | undefined): string {
  return formatDate(date, "es-ES", ZONA_ES);
}

/**
 * El día (`AAAA-MM-DD`) de un instante en Madrid. `toISOString().slice(0, 10)`
 * da el día UTC: entre las 00:00 y las 01:00 o 02:00 de Madrid es todavía
 * ayer, y «cierran hoy» o «vencen en 48 h» se calculaban con un día de menos.
 */
export function diaISO(instante: number | Date = Date.now(), timeZone = ZONA_ES): string {
  // `en-CA` formatea la fecha como AAAA-MM-DD.
  return new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).format(
    instante,
  );
}

/** Milisegundos desde el epoch del día `AAAA-MM-DD`, a medianoche UTC: aritmética de calendario sin cambio de hora. */
const epochDelDia = (dia: string) => Date.parse(`${dia}T00:00:00Z`);

/**
 * El día de Madrid que cae `dias` días naturales después (o antes, si es
 * negativo) del de `ahora`. Restar `N × 24 h` al instante y tomar su día se
 * desvía uno en la madrugada siguiente al cambio de hora: cuenta días de
 * calendario, no bloques de 24 h.
 */
export function diaISOEnDias(dias: number, ahora: number | Date = Date.now()): string {
  return new Date(epochDelDia(diaISO(ahora)) + dias * 86400000).toISOString().slice(0, 10);
}

/**
 * Días naturales hasta una fecha ISO, negativo si ya pasó: cuenta días de
 * calendario de Madrid, no bloques de 24 h, así que un cierre de hoy a las
 * 14:00 es 0 a cualquier hora de hoy. Es la cuenta del Radar y la de las
 * oportunidades: si cada pantalla redondea a su manera, la misma licitación
 * «vence hoy» en una y «en 1 d» en la otra. En Madrid y no en la zona del
 * navegador porque los plazos son los del órgano: quien abre la consola desde
 * Canarias o de viaje vería un día de más o de menos cerca de la medianoche.
 */
export function daysLeft(iso: string | null | undefined, ahora: number = Date.now()): number | null {
  if (!iso) return null;
  const target = new Date(iso);
  if (Number.isNaN(target.getTime())) return null;
  // Una fecha sin hora es ya el día del órgano; leerla como instante la
  // llevaría al día anterior en zonas al oeste de UTC.
  const diaObjetivo = /^\d{4}-\d{2}-\d{2}$/.test(iso) ? iso : diaISO(target);
  return Math.round((epochDelDia(diaObjetivo) - epochDelDia(diaISO(ahora))) / 86400000);
}

/** Si un plazo se publicó con su hora. Una fecha sola también puede llegar como medianoche sin zona desde el DTO. */
export function tieneHora(value: string): boolean {
  return /T\d{2}:\d{2}.*(?:Z|[+-]\d{2}:?\d{2})$/.test(value);
}

/**
 * Una ventana de días en palabras («del 1 ene 2027 al 31 dic 2027», «hasta el
 * 3 mar 2027»), o `null` si no acota por ningún lado.
 */
export function formatVentana(desde: string | null | undefined, hasta: string | null | undefined): string | null {
  if (desde && hasta) {
    return desde === hasta ? `el ${formatDate(desde)}` : `del ${formatDate(desde)} al ${formatDate(hasta)}`;
  }
  if (desde) return `desde el ${formatDate(desde)}`;
  if (hasta) return `hasta el ${formatDate(hasta)}`;
  return null;
}

/**
 * Fecha + hora ("12 ago 2026, 14:30").
 *
 * Faltaba en este módulo, y por eso media docena de componentes se escribían su
 * propio `Intl.DateTimeFormat`/`toLocaleString` con estilos distintos: la misma
 * marca temporal se veía diferente según la pantalla. Para fecha sin hora usa
 * `formatDate`; para "hace X", `formatRelativeTime`.
 */
export function formatDateTime(date: string | Date | null | undefined, locale = "es-ES"): string {
  if (!date) return EMPTY;
  const d = typeof date === "string" ? new Date(date) : date;
  if (isNaN(d.getTime())) return typeof date === "string" ? date : EMPTY;
  return d.toLocaleString(locale, { dateStyle: "medium", timeStyle: "short" });
}

/**
 * Día de la semana y hora ("lunes, 09:00"), en el horario del navegador.
 *
 * Para lo que se repite todas las semanas a la misma hora y cuya fecha exacta
 * no dice nada: la programación del informe semanal (T6) se guarda en UTC y
 * hay que enseñarla en el horario de quien la lee, pero «17 ago 2026, 09:00»
 * haría pensar que es un envío único.
 */
export function formatDiaYHora(date: string | Date | null | undefined, locale = "es-ES"): string {
  if (!date) return EMPTY;
  const d = typeof date === "string" ? new Date(date) : date;
  if (isNaN(d.getTime())) return EMPTY;
  return d.toLocaleString(locale, { weekday: "long", hour: "2-digit", minute: "2-digit" });
}

/** Solo la hora ("14:30:05"), para marcas de tiempo del mismo día. */
export function formatTime(date: string | Date | null | undefined, locale = "es-ES"): string {
  if (!date) return EMPTY;
  const d = typeof date === "string" ? new Date(date) : date;
  if (isNaN(d.getTime())) return EMPTY;
  return d.toLocaleTimeString(locale);
}

/** Día de la semana abreviado y número ("vie 9"): la cabecera de un día de agenda. */
export function formatDiaSemana(date: Date, locale = "es-ES"): string {
  if (isNaN(date.getTime())) return EMPTY;
  const dia = date.toLocaleDateString(locale, { weekday: "short" }).replace(/\.$/, "");
  return `${dia} ${date.getDate()}`;
}

/** Día de la semana, número y mes abreviados ("jue 15 oct"): la fecha de una fila de agenda. */
export function formatDiaCorto(date: Date, locale = "es-ES"): string {
  if (isNaN(date.getTime())) return EMPTY;
  return date.toLocaleDateString(locale, { weekday: "short", day: "numeric", month: "short" }).replace(/[.,]/g, "");
}

/** Hora y minutos ("09:05"), sin segundos: la hora de una publicación de hoy o de ayer. */
export function formatHoraMinuto(date: string | Date | null | undefined, locale = "es-ES", timeZone?: string): string {
  if (!date) return EMPTY;
  const d = typeof date === "string" ? new Date(date) : date;
  if (isNaN(d.getTime())) return EMPTY;
  return d.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit", timeZone });
}

/**
 * Format a past instant as relative time ("hace 3 h", "hace 2 días").
 *
 * `Intl.RelativeTimeFormat` instead of a hand-rolled ladder: it declines the
 * unit and picks "ayer"/"ahora" via `numeric: "auto"`. Two hand-rolled copies
 * used to live in `top-nav.tsx` and `sidebar.tsx` and could disagree on the
 * same instant.
 */
export function formatRelativeTime(date: string | Date | null | undefined, locale = "es-ES"): string {
  if (!date) return EMPTY;
  const d = typeof date === "string" ? new Date(date) : date;
  if (isNaN(d.getTime())) return EMPTY;
  return formatRelativeHours((Date.now() - d.getTime()) / 3_600_000, locale);
}

/**
 * Same output as `formatRelativeTime`, for endpoints that already report an
 * age in hours instead of a timestamp (`analytics/quality.last_scrape_hours_ago`).
 */
export function formatRelativeHours(hoursAgo: number | null | undefined, locale = "es-ES"): string {
  if (hoursAgo == null || !Number.isFinite(hoursAgo)) return EMPTY;
  const rtf = new Intl.RelativeTimeFormat(locale, { numeric: "auto" });
  const minutes = Math.round(hoursAgo * 60);
  if (minutes < 1) return rtf.format(0, "minute");
  if (minutes < 60) return rtf.format(-minutes, "minute");
  if (hoursAgo < 24) return rtf.format(-Math.round(hoursAgo), "hour");
  return rtf.format(-Math.round(hoursAgo / 24), "day");
}

/**
 * Truncate text with ellipsis.
 */
export function truncate(text: string | null | undefined, max = 80): string {
  if (!text) return "";
  if (text.length <= max) return text;
  // `slice` corta por unidades UTF-16 y un emoji ocupa dos: si el corte cae
  // entre ellas queda media pareja suelta, que el navegador pinta como «�».
  // Se corta una unidad antes y el carácter se queda fuera entero.
  const ultima = max > 0 ? text.charCodeAt(max - 1) : 0;
  const parteUnCaracter = ultima >= 0xd800 && ultima <= 0xdbff;
  return `${text.slice(0, parteUnCaracter ? max - 1 : max)}…`;
}

/**
 * Fold text for accent/case-insensitive matching:
 * foldText("Informática") === foldText("INFORMATICA").
 */
export function foldText(text: string): string {
  return text
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
}

/**
 * La ruta de la API con el `?organization_id=` del equipo dado, o tal cual si
 * es la personal. Sin ese valor el backend resuelve la personal: olvidarlo en
 * una ruta de equipo ya dio un 404 (`use-webhooks.ts`).
 */
export function conOrganizacion(
  url: string,
  organizationId: number | null | undefined,
  extra?: Record<string, string>,
): string {
  const params = new URLSearchParams(extra);
  if (organizationId != null) params.set("organization_id", String(organizationId));
  const query = params.toString();
  return query ? `${url}?${query}` : url;
}
