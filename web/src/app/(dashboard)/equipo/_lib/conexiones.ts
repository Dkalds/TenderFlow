/** Conexiones: en qué estado está cada una, por qué no responde, de qué avisa y cuánto le queda a cada llave. */
import type { WebhookDelivery, WebhookOut } from "@/hooks/use-webhooks";
import type { ClaveDeOrganizacion } from "@/hooks/use-ajustes";
import type { Schemas } from "@/lib/api-types";
import { formatNumber } from "@/lib/utils";

/* ── A qué se conecta ─────────────────────────────────────────────────── */

export type Formato = NonNullable<Schemas["WebhookOut"]["formato"]>;

/** Cada formato es un programa: es lo que se elige al conectar. */
export const PROGRAMAS: Record<Formato, { nombre: string; enlace: string; ayuda: string }> = {
  slack_blocks: {
    nombre: "Slack",
    enlace: "Enlace que te da Slack",
    ayuda: "En Slack, crea un webhook entrante para el canal y pega aquí su enlace.",
  },
  teams_adaptive_card: {
    nombre: "Teams",
    enlace: "Enlace que te da Teams",
    ayuda: "En el canal de Teams, crea un webhook entrante y pega aquí su enlace.",
  },
  json: {
    nombre: "Otro programa",
    enlace: "Dirección que recibe los avisos",
    ayuda: "Empieza por https:// y te la da quien lleva ese programa.",
  },
};

export const nombreConexion = ({ name, id }: Pick<WebhookOut, "name" | "id">) => name || `Conexión ${id}`;

/** Debajo del nombre: el canal, o el dominio de un programa propio. */
export function dondeLlega({ formato, url }: Pick<WebhookOut, "formato" | "url">): string {
  if (formato !== "json") return `Canal de ${PROGRAMAS[formato].nombre}`;
  return URL.canParse(url) ? new URL(url).host : url;
}

/* ── Cómo está ────────────────────────────────────────────────────────── */

export type Estado = "bien" | "sinProbar" | "rota" | "parada" | "pausa";

export const ESTADO: Record<Estado, string> = {
  bien: "Responde",
  sinProbar: "Sin probar",
  rota: "No responde",
  parada: "Parada",
  pausa: "En pausa",
};

/**
 * `parada`: apagada y lo último no llegó. La API apaga sola la que falla muchas veces
 * seguidas y no guarda si fue ella o una persona, así que no se dice quién la paró.
 */
export function estadoDe({ active, last_status: ultimo }: WebhookOut): Estado {
  const fallo = ultimo != null && (ultimo < 200 || ultimo > 299);
  if (!active) return fallo ? "parada" : "pausa";
  return ultimo == null ? "sinProbar" : fallo ? "rota" : "bien";
}

export const falla = (conexion: WebhookOut) => ["rota", "parada"].includes(estadoDe(conexion));

/** Qué contesta el otro lado y quién puede arreglarlo: cambiar la clave, el enlace, o solo esperar. */
export function porQueFalla({ last_status: codigo, formato }: Pick<WebhookOut, "last_status" | "formato">): {
  dice: string;
  remedio: string;
  arreglo: "clave" | "enlace" | null;
} {
  const canal = formato !== "json";
  if (codigo === 401 || codigo === 403)
    return canal
      ? { dice: "contesta que el enlace ya no vale", remedio: "Crea otro allí y pégalo aquí.", arreglo: "enlace" }
      : { dice: "contesta que no nos conoce", remedio: "Cambia la clave, ponla allí y prueba.", arreglo: "clave" };
  if (codigo === 404 || codigo === 410)
    return { dice: "contesta que esa dirección no existe", remedio: "Revísala y prueba.", arreglo: "enlace" };
  if (codigo === 429)
    return { dice: "contesta que recibe demasiado a la vez", remedio: "Prueba dentro de un rato.", arreglo: null };
  if (codigo != null && codigo >= 500)
    return { dice: `falla por dentro (error ${codigo})`, remedio: "Avisa a quien lo lleva y prueba.", arreglo: null };
  if (codigo != null && codigo >= 300 && codigo < 400)
    return { dice: "se ha mudado a otra dirección", remedio: "Pon la nueva y prueba.", arreglo: "enlace" };
  if (codigo)
    return { dice: `rechaza los avisos (error ${codigo})`, remedio: "Revisa allí qué espera.", arreglo: null };
  return { dice: "no contesta", remedio: "Mira que esté en marcha y prueba.", arreglo: null };
}

export function fraseConexiones(conexiones: readonly WebhookOut[]): {
  primera: string;
  segunda: string;
  espera: boolean;
} {
  const con = (estado: Estado) => conexiones.filter((conexion) => estadoDe(conexion) === estado);
  const activas = conexiones.filter(({ active }) => active).length;
  const primera = !conexiones.length
    ? "Outvey todavía no avisa a ningún programa."
    : !activas
      ? "Ningún programa recibe avisos ahora."
      : `Outvey avisa a ${activas === 1 ? "un programa" : `${formatNumber(activas)} programas`}.`;
  if (!conexiones.length) return { primera, segunda: "Conecta Slack, Teams o el CRM.", espera: false };
  const [rotas, paradas, sinProbar, pausa] = [con("rota"), con("parada"), con("sinProbar"), con("pausa")];
  const malas = [...rotas, ...paradas];
  const segunda =
    malas.length > 1
      ? `${formatNumber(malas.length)} no responden.`
      : rotas[0]
        ? `${nombreConexion(rotas[0])} no responde.`
        : paradas[0]
          ? `${nombreConexion(paradas[0])} está parada: no respondía.`
          : sinProbar[0]
            ? `Falta probar ${sinProbar.length === 1 ? nombreConexion(sinProbar[0]) : `${formatNumber(sinProbar.length)}`}.`
            : pausa.length
              ? `${pausa.length === 1 ? nombreConexion(pausa[0]) : formatNumber(pausa.length)} en pausa.`
              : activas === 1
                ? "Lo último le ha llegado."
                : "Lo último les ha llegado.";
  return { primera, segunda, espera: malas.length > 0 };
}

/* ── De qué avisa ─────────────────────────────────────────────────────── */

export const TODO = "*";

/**
 * Los avisos del catálogo (`shared/events.py`) con nombre para un equipo. Los válidos los
 * sirve la API: el que ella no ofrezca no se enseña, y uno nuevo sin nombre aquí tampoco se ofrece.
 */
const AVISOS: Record<string, string> = {
  "pursuit.state_changed": "Cambia de fase, se gana o se pierde",
  "pursuit.decided": "Se decide si ir a por ella",
  "plazo.recordatorio": "Se acerca un cierre",
  "licitacion.cambiada": "Cambia un concurso que sigues",
  "pursuit.created": "Se abre una oferta",
  "pursuit.assigned": "Una oferta cambia de manos",
  "pursuit.commented": "Alguien escribe en una oferta",
  "pursuit.mentioned": "Mencionan a alguien",
  "pursuit.task_due": "Vence una tarea",
  "pursuit.cartera_vence": "Se acaba un contrato ganado",
  "licitacion.documento_nuevo": "Sale un documento nuevo",
  "licitacion.relanzada": "Parece que vuelve a salir uno que quedó desierto o se anuló",
  "adjudicacion.detectada": "Se adjudica un concurso",
  "ficha.extraida": "Se lee un pliego",
  "watchlist_rule.matched": "Una alerta encuentra concursos",
  "competidor.adjudicacion_en_mi_segmento": "Gana un competidor que vigilas",
  "cuenta.publicacion_nueva": "Publica un órgano que sigues",
  "cuenta.vencimiento_proximo": "Vence un contrato de un órgano que sigues",
  "renovacion.en_segmento": "Vencen contratos de tu segmento",
  "renovacion.en_ventana": "Un contrato se acerca a su renovación",
  "organizacion.documento_caduca": "Caduca un papel de la empresa",
};
/** Los que casi todo el mundo quiere; el resto se despliega. */
export const PRINCIPALES = Object.keys(AVISOS).slice(0, 4);

export const nombreAviso = (tipo: string) => (tipo === "ping" ? "Prueba" : (AVISOS[tipo] ?? tipo));

export const avisosOfrecidos = (validos: readonly string[]) =>
  Object.keys(AVISOS).filter((tipo) => validos.includes(tipo));

/** Una suscripción puede ser «todo» o una familia entera (`pursuit.*`), no solo tipos sueltos. */
export const incluye = (suscripciones: readonly string[], tipo: string) =>
  suscripciones.some((otra) => otra === TODO || otra === tipo || otra === `${tipo.split(".")[0]}.*`);

/** Las suscripciones, una a una: lo que se edita. «Todo» se queda como está. */
export function desplegar(suscripciones: readonly string[]): string[] {
  if (suscripciones.includes(TODO)) return [TODO];
  const conocidos = Object.keys(AVISOS).filter((tipo) => incluye(suscripciones, tipo));
  return [...conocidos, ...suscripciones.filter((otra) => !otra.endsWith(".*") && !(otra in AVISOS))];
}

export function deQueAvisa(suscripciones: readonly string[]): string {
  const avisos = desplegar(suscripciones);
  return avisos[0] === TODO ? "De todo lo que pasa" : avisos.map(nombreAviso).join(" · ");
}

/* ── Qué ha llegado ───────────────────────────────────────────────────── */

export const RECIENTES = 10;

export type Llegada = "llego" | "cola" | "no";
/** `success` es la del primer intento: la que entró al reintentarse solo lo dice en `estado`. */
export const llegadaDe = ({ success, estado }: WebhookDelivery): Llegada =>
  estado === "pending" ? "cola" : success || estado === "delivered" ? "llego" : "no";

/** De la última hacia atrás, cuántas seguidas no han llegado. */
export function seguidasSinLlegar(entregas: readonly WebhookDelivery[]): number {
  const primera = entregas.findIndex((entrega) => llegadaDe(entrega) === "llego");
  return primera === -1 ? entregas.length : primera;
}

/** Las que agotaron sus intentos: una prueba no guarda el mensaje y no se puede reenviar. */
export const porReenviar = (entregas: readonly WebhookDelivery[]) =>
  entregas.filter(({ estado }) => estado === "failed").map(({ id }) => id);

/* ── Las llaves ───────────────────────────────────────────────────────── */

const DIA = 864e5;
/** Con menos de un mes, cambiarla es lo siguiente que toca. */
const PRONTO = 30;

export interface Llave {
  clave: ClaveDeOrganizacion;
  /** `null` si no caduca. */
  dias: number | null;
  urge: boolean;
}

/** Las que abren, con lo que pide atención primero, y las que ya no. */
export function repartirLlaves(claves: readonly ClaveDeOrganizacion[], ahora: number) {
  const abren: Llave[] = [];
  const cerradas: ClaveDeOrganizacion[] = [];
  for (const clave of claves) {
    const dias = clave.expires_at ? Math.ceil((Date.parse(clave.expires_at) - ahora) / DIA) : null;
    if (!clave.is_active || (dias != null && dias <= 0)) cerradas.push(clave);
    else abren.push({ clave, dias, urge: clave.creator_left || (dias != null && dias <= PRONTO) });
  }
  abren.sort((a, b) => Number(b.urge) - Number(a.urge) || (a.dias ?? Infinity) - (b.dias ?? Infinity));
  return { abren, cerradas };
}

export function tituloLlaves(abren: readonly Llave[]): string {
  const deQuienSeFue = abren.filter(({ clave }) => clave.creator_left).length;
  if (deQuienSeFue === 1) return "Una llave es de alguien que ya no lleva el equipo";
  if (deQuienSeFue) return `${formatNumber(deQuienSeFue)} llaves son de gente que ya no lleva el equipo`;
  const pronto = abren.filter(({ urge }) => urge).length;
  if (pronto) return pronto === 1 ? "A una llave le queda poco" : `A ${formatNumber(pronto)} llaves les queda poco`;
  return abren.length ? "Quién entra con llave" : "Nadie entra con llave todavía";
}
