/**
 * Avisos: por dónde sale cada uno y el dibujo de las dos semanas que han pasado
 * y las dos que vienen.
 *
 * La API guarda una frecuencia por canal. Aquí se elige una sola cosa por aviso,
 * dónde lo ves: el correo al momento, el del resumen, solo la campana o nada.
 */

import type { NotificationPreference, NotificationPreferencesResult, Schemas } from "@/lib/api-types";
import { formatDia, formatNumber } from "@/lib/utils";
import { LIENZO, type Sitio } from "./mar";

export type Repaso = Schemas["RepasoAvisos"];
export type Entrega = Schemas["EntregaDeAvisos"];
export type TipoDeAviso = Schemas["NotificationTypeOut"];
type Canal = Schemas["NotificationChannelOut"];
type Frecuencia = Canal["defecto"];

/** «8 de enero»: aquí el año se sobreentiende. */
export const DIA_Y_MES = { day: "numeric", month: "long" } as const;

// ── La frase ────────────────────────────────────────────────────────────────

export function fraseDeAvisos({ total, al_momento, en_resumen, solo_en_la_app, correos }: Repaso) {
  // «Nada al momento» se leería como «lo tienes apagado», y es que no ha salido ninguna.
  if (total === 0) return { primera: "Ninguna nueva para ti", segunda: "en dos semanas." };
  const primera =
    al_momento === 0
      ? "Nada al momento."
      : `${formatNumber(al_momento)} ${al_momento === 1 ? "aviso" : "avisos"} al momento.`;
  const resto = en_resumen || solo_en_la_app;
  if (!resto) return { primera, segunda: "Y ningún resumen." };
  const cuantos =
    al_momento > 0 ? `${formatNumber(resto)} más` : resto === 1 ? "El único" : `Los ${formatNumber(resto)}`;
  const donde =
    en_resumen > 0 ? `en ${formatNumber(correos)} ${correos === 1 ? "correo" : "correos"}` : "solo en la app";
  return { primera, segunda: `${cuantos}, ${donde}.` };
}

// ── Por dónde sale cada aviso ───────────────────────────────────────────────

export type Salida = "momento" | "resumen" | "app" | "nada";

/** De la que más interrumpe a la que menos. */
export const SALIDAS: readonly { valor: Salida; texto: string }[] = [
  { valor: "momento", texto: "Al momento" },
  { valor: "resumen", texto: "Resumen" },
  { valor: "app", texto: "En la app" },
  { valor: "nada", texto: "Nada" },
];

const POR_CANAL: Record<Salida, { email: Frecuencia; in_app: Frecuencia }> = {
  momento: { email: "immediate", in_app: "immediate" },
  resumen: { email: "daily", in_app: "immediate" },
  app: { email: "off", in_app: "immediate" },
  nada: { email: "off", in_app: "off" },
};

const canalDe = (tipo: TipoDeAviso, canal: Canal["canal"]) => tipo.canales.find((c) => c.canal === canal);

/** La fijada por la persona o, si nadie la tocó, el defecto de ese aviso en ese canal. */
export function frecuenciaDe(
  prefs: NotificationPreferencesResult,
  tipo: TipoDeAviso,
  canal: Canal["canal"],
): Frecuencia {
  return (
    prefs.items?.find((p) => p.tipo === tipo.tipo && p.canal === canal && p.organization_id == null)?.frecuencia ??
    canalDe(tipo, canal)?.defecto ??
    "off"
  );
}

/** Las que ese aviso puede tener: solo lo que la API dice que tiene efecto. */
export function salidasDe(tipo: TipoDeAviso): Salida[] {
  const correo = canalDe(tipo, "email")?.frecuencias ?? [];
  return SALIDAS.map(({ valor }) => valor).filter((salida) => {
    if (salida === "momento") return correo.includes("immediate");
    if (salida === "resumen") return correo.includes("daily");
    return salida === "nada" || canalDe(tipo, "in_app") !== undefined;
  });
}

export function salidaDe(prefs: NotificationPreferencesResult, tipo: TipoDeAviso): Salida {
  const correo = frecuenciaDe(prefs, tipo, "email");
  if (correo !== "off") return correo === "immediate" ? "momento" : "resumen";
  return frecuenciaDe(prefs, tipo, "in_app") === "off" ? "nada" : "app";
}

/** Lo que se guarda para llevar un aviso ahí: solo lo que cambia, para no fijar defectos que nadie eligió. */
export function cambiosHacia(
  prefs: NotificationPreferencesResult,
  tipo: TipoDeAviso,
  salida: Salida,
): NotificationPreference[] {
  return (["email", "in_app"] as const)
    .filter((canal) => canalDe(tipo, canal) && frecuenciaDe(prefs, tipo, canal) !== POR_CANAL[salida][canal])
    .map((canal) => ({
      tipo: tipo.tipo,
      canal,
      frecuencia: POR_CANAL[salida][canal],
      organization_id: null,
    }));
}

/** Si un aviso no puede salir por ahí, la siguiente que interrumpe menos. */
const laQuePuede = (tipo: TipoDeAviso, salida: Salida): Salida => {
  const puede = salidasDe(tipo);
  return SALIDAS.slice(SALIDAS.findIndex((s) => s.valor === salida)).find((s) => puede.includes(s.valor))!.valor;
};

export interface Grupo {
  nombre: string;
  tipos: TipoDeAviso[];
}

/** Los avisos de «Lo demás», por grupo: los del perfil van aparte, y el webhook es del equipo. */
export function gruposDe(prefs: NotificationPreferencesResult): Grupo[] {
  const grupos = new Map<string, TipoDeAviso[]>();
  for (const tipo of prefs.tipos ?? []) {
    if (tipo.tipo in POR_UMBRAL || !tipo.canales.some((c) => c.canal !== "webhook")) continue;
    grupos.set(tipo.grupo, [...(grupos.get(tipo.grupo) ?? []), tipo]);
  }
  return [...grupos].map(([nombre, tipos]) => ({ nombre, tipos }));
}

/** Las que se ofrecen para el grupo entero: las que tenga alguno de los suyos. */
export function salidasDeGrupo({ tipos }: Grupo): Salida[] {
  return SALIDAS.map(({ valor }) => valor).filter((salida) => tipos.some((tipo) => salidasDe(tipo).includes(salida)));
}

/** La del grupo si todos van igual (los que no pueden, donde les toca), o `null`. */
export function salidaDeGrupo(prefs: NotificationPreferencesResult, grupo: Grupo): Salida | null {
  return (
    salidasDeGrupo(grupo).find((salida) =>
      grupo.tipos.every((tipo) => salidaDe(prefs, tipo) === laQuePuede(tipo, salida)),
    ) ?? null
  );
}

export function cambiosDeGrupo(prefs: NotificationPreferencesResult, { tipos }: Grupo, salida: Salida) {
  return tipos.flatMap((tipo) => cambiosHacia(prefs, tipo, laQuePuede(tipo, salida)));
}

// ── Lo nuevo que es para ti ─────────────────────────────────────────────────

export type Umbral = "calientes" | "todas" | "ninguna";

/** El correo de cada uno de los dos avisos del perfil. */
const POR_UMBRAL: Record<string, Record<Umbral, Frecuencia>> = {
  "perfil.caliente": { calientes: "immediate", todas: "immediate", ninguna: "daily" },
  "perfil.nueva": { calientes: "daily", todas: "immediate", ninguna: "daily" },
};

const delPerfil = (prefs: NotificationPreferencesResult) => (prefs.tipos ?? []).filter((t) => t.tipo in POR_UMBRAL);

/** `null` si alguno de los dos correos está apagado: ninguna de las tres lo describe. */
export function umbralDe(prefs: NotificationPreferencesResult): Umbral | null {
  return (
    (["calientes", "todas", "ninguna"] as const).find((umbral) =>
      delPerfil(prefs).every((tipo) => frecuenciaDe(prefs, tipo, "email") === POR_UMBRAL[tipo.tipo][umbral]),
    ) ?? null
  );
}

export function cambiosDeUmbral(prefs: NotificationPreferencesResult, umbral: Umbral): NotificationPreference[] {
  return delPerfil(prefs)
    .filter((tipo) => frecuenciaDe(prefs, tipo, "email") !== POR_UMBRAL[tipo.tipo][umbral])
    .map((tipo) => ({
      tipo: tipo.tipo,
      canal: "email",
      frecuencia: POR_UMBRAL[tipo.tipo][umbral],
      organization_id: null,
    }));
}

/** Qué pasa con lo que no llega al momento. */
export function destinoDelResto(umbral: Umbral | null, hayResumen: boolean): string {
  if (umbral === null)
    return "Has apagado parte de estos correos: lo que falta está solo en la app. Elige una opción para recibirlo.";
  if (umbral === "todas") return "No queda nada para el resumen.";
  const quien = umbral === "ninguna" ? "Todas te esperan" : "El resto te espera";
  return hayResumen ? `${quien} en el resumen por correo.` : `${quien} solo en la app: no has elegido días de resumen.`;
}

// ── El dibujo ───────────────────────────────────────────────────────────────

const DIAS = 33;
/** La altura de la superficie: encima, lo que interrumpe; debajo, lo que espera. */
export const SUPERFICIE_Y = 98;
const TECHO = 12;
const FONDO = 240;

/** `d` son días desde hoy, negativos hacia atrás. */
export const xDeDia = (d: number) => ((d + 16.5) / DIAS) * LIENZO.ancho;
export const diasDesde = (hoy: string, dia: string) => Math.round((Date.parse(dia) - Date.parse(hoy)) / 86_400_000);

export interface Marca extends Sitio {
  clase: "momento" | "espera" | "plazo";
  texto: string;
}

/** Si el plazo cae en la pausa y hay quien la releve. */
const loRecibeElRelevo = (repaso: Repaso, dia: string, pausa: number, relevo: string | null) =>
  relevo !== null && diasDesde(repaso.hoy, dia) < pausa;

/** Los avisos, apilados por día a cada lado de la superficie, y los plazos sobre ella. */
export function marcasDe(repaso: Repaso, pausa = 0, relevo: string | null = null): Marca[] {
  const puestos = new Map<string, number>();
  const avisos = (repaso.avisos ?? []).map((aviso) => {
    const clase = aviso.salida === "al_momento" ? "momento" : "espera";
    const clave = `${clase}${aviso.dia}`;
    const puesto = (puestos.get(clave) ?? 0) + 1;
    puestos.set(clave, puesto);
    return { aviso, clase, puesto } as const;
  });
  const maximo = (clase: Marca["clase"]) => Math.max(1, ...avisos.map((a) => (a.clase === clase ? a.puesto : 0)));
  // Un día con muchos se aprieta en vez de salirse del dibujo.
  const subida = Math.min(17, (SUPERFICIE_Y - TECHO) / maximo("momento"));
  const bajada = Math.min(15, (FONDO - SUPERFICIE_Y - 6) / maximo("espera"));
  return [
    ...avisos.map(({ aviso, clase, puesto }) => ({
      clase,
      x: xDeDia(diasDesde(repaso.hoy, aviso.dia)),
      y: clase === "momento" ? SUPERFICIE_Y - subida * puesto : SUPERFICIE_Y + 6 + bajada * puesto,
      texto: `${aviso.organo_contratacion ?? aviso.titulo ?? aviso.id_externo}, ${Math.round(aviso.score)} puntos, el ${formatDia(aviso.dia, DIA_Y_MES)}`,
    })),
    ...(repaso.plazos ?? []).map((plazo) => ({
      clase: "plazo" as const,
      x: xDeDia(diasDesde(repaso.hoy, plazo.dia)),
      y: SUPERFICIE_Y,
      texto: `${plazo.organo_contratacion ?? plazo.titulo ?? plazo.id_externo}, plazo el ${formatDia(plazo.dia, DIA_Y_MES)}${loRecibeElRelevo(repaso, plazo.dia, pausa, relevo) ? `, para ${relevo}` : ""}`,
    })),
  ];
}

export interface RotuloDePlazo {
  dia: string;
  d: number;
  titulo: string;
  detalle: string;
  /** Altura a la que cabe sin pisar al de al lado; `null` si no cabe. */
  fila: 0 | 1 | null;
}

/** Días que ocupa un rótulo en el ancho de escritorio. */
const ANCHO_ROTULO = 5;

/** Un rótulo por día con plazos. En pausa, para quién es; si no, la fecha. */
export function rotulosDePlazos(repaso: Repaso, pausa: number, relevo: string | null): RotuloDePlazo[] {
  const porDia = new Map<string, Schemas["PlazoProximo"][]>();
  for (const plazo of repaso.plazos ?? []) porDia.set(plazo.dia, [...(porDia.get(plazo.dia) ?? []), plazo]);
  const hasta = [-Infinity, -Infinity];
  return [...porDia].map(([dia, plazos]) => {
    const d = diasDesde(repaso.hoy, dia);
    const cuando = loRecibeElRelevo(repaso, dia, pausa, relevo) ? `para ${relevo}` : formatDia(dia, DIA_Y_MES);
    const [unico] = plazos;
    const fila = hasta[0] <= d ? 0 : hasta[1] <= d ? 1 : null;
    if (fila !== null) hasta[fila] = d + ANCHO_ROTULO;
    return {
      dia,
      d,
      titulo:
        plazos.length > 1 ? `${plazos.length} plazos` : (unico.organo_contratacion ?? unico.titulo ?? unico.id_externo),
      detalle: plazos.length > 1 ? cuando : `plazo, ${cuando}`,
      fila,
    };
  });
}

/** La superficie: más movida el día que salió mucho, y en calma mientras dura la pausa. */
export function superficieDe(repaso: Repaso | undefined, pausa: number): string {
  const nuevas = new Map<number, number>();
  for (const { dia } of repaso?.avisos ?? []) {
    const d = diasDesde(repaso!.hoy, dia);
    nuevas.set(d, (nuevas.get(d) ?? 0) + 1);
  }
  const puntos = Array.from({ length: 301 }, (_, i) => {
    const x = (i / 300) * LIENZO.ancho;
    const d = Math.floor((x / LIENZO.ancho) * DIAS - 16);
    const altura = d >= 0 ? (d < pausa ? 0 : 2.6) : 1.6 + Math.min(6, (nuevas.get(d) ?? 0) * 0.9);
    return `${x.toFixed(1)} ${(SUPERFICIE_Y + altura * Math.sin(x / 11)).toFixed(1)}`;
  });
  return `M${puntos.join("L")}`;
}

// ── La pausa ────────────────────────────────────────────────────────────────

export const PAUSAS = [
  { dias: 0, texto: "Sin pausa" },
  { dias: 1, texto: "Hasta mañana" },
  { dias: 7, texto: "Una semana" },
  { dias: 14, texto: "Dos semanas" },
] as const;

export function textoDePausa(hoy: string, pausaHasta: string | null): string {
  if (!pausaHasta) return "Para vacaciones o un día de foco. Vuelven solos.";
  const vuelta = diasDesde(hoy, pausaHasta) === 1 ? "mañana" : `el ${formatDia(pausaHasta, DIA_Y_MES)}`;
  return `Los avisos vuelven ${vuelta}. Lo que salga mientras tanto te espera en un solo resumen.`;
}
