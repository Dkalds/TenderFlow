/**
 * Lo que cambia en el equipo, contado en frases, y dónde se ve.
 *
 * Son los eventos del catálogo cerrado `shared/audit_events.py` que se escriben con la
 * organización como recurso. Un tipo que no esté aquí —anterior al catálogo, o uno
 * nuevo que aún no tiene frase— se enseña tal cual: inventarle una sería peor que el
 * identificador técnico.
 */
import type { OrganizationMember, OrganizationRole } from "@/hooks/use-organization";
import type { Schemas } from "@/lib/api-types";
import { formatNumber } from "@/lib/utils";
import { ROLE_LABELS } from "./etiquetas";
import { decimal } from "./metodo";
import { nombreCorto } from "./personas";

type EntradaAuditoria = Schemas["AuditEntryOut"];
type Detalle = Record<string, unknown>;
/** La pestaña de Equipo y su fragmento, como los pide `abrirPestana`. */
export type Destino = readonly [pestana: string, ancla?: string];

/** Lo que hace falta para contarlo: los datos del evento y cómo se llama cada quien. */
interface Contexto {
  d: Detalle;
  a: string;
  soloEl: boolean;
}

const PERSONAS: Destino = ["miembros"];
const CONEXIONES: Destino = ["integraciones"];
const BIBLIOTECA: Destino = ["organizacion", "#biblioteca"];

const suPapel = ({ d }: Contexto) => {
  const rol = ROLE_LABELS[d.role as OrganizationRole];
  return rol ? ` como «${rol}»` : "";
};
const llamada = (nombre: unknown) => (typeof nombre === "string" && nombre ? ` «${nombre}»` : "");

const FRASES: Record<string, readonly [que: string | ((contexto: Contexto) => string), destino?: Destino]> = {
  "org.created": ["creó la organización"],
  "org.deleted": ["borró la organización"],
  "org.settings_updated": ["cambió los ajustes del equipo"],
  "org.nifs_updated": ["cambió los NIF de la empresa", ["organizacion", "#nif"]],
  "org.capabilities_updated": ["cambió lo que acredita la empresa", ["organizacion"]],
  "org.member_added": [
    (c) => (c.soloEl ? `entró en el equipo${suPapel(c)}` : `añadió a ${c.a}${suPapel(c)}`),
    PERSONAS,
  ],
  "org.member_role_changed": [(c) => `puso a ${c.a}${suPapel(c) || " otro papel"}`, PERSONAS],
  "org.member_removed": [(c) => `sacó del equipo a ${c.a}`, PERSONAS],
  "org.mcp_client_connected": [({ d }) => `conectó un asistente${llamada(d.cliente)}`],
  "org.mcp_client_disconnected": [({ d }) => `desconectó un asistente${llamada(d.cliente)}`],
  "org.ownership_transferred": ["dejó la organización en manos de otra persona", PERSONAS],
  "org.left": ["salió del equipo", PERSONAS],
  "org.invitation_sent": [(c) => `invitó a alguien${suPapel(c)}`, PERSONAS],
  "org.invitation_resent": ["volvió a enviar una invitación", PERSONAS],
  "org.invitation_revoked": ["retiró una invitación", PERSONAS],
  "org.invitation_accepted": ["aceptó la invitación", PERSONAS],
  "org.document_uploaded": ["subió un documento a la biblioteca", BIBLIOTECA],
  "org.document_updated": ["corrigió un documento de la biblioteca", BIBLIOTECA],
  "org.document_deleted": ["borró un documento de la biblioteca", BIBLIOTECA],
  "api_key.created": [({ d }) => `creó la clave de API${llamada(d.name)}`, CONEXIONES],
  "api_key.rotated": ["cambió una clave de API por otra nueva", CONEXIONES],
  "api_key.revoked": ["anuló una clave de API", CONEXIONES],
  "export.downloaded": ["descargó un listado"],
  "go_no_go.weights_updated": [
    ({ d }) =>
      typeof d.umbral === "number"
        ? `cambió los pesos y dejó el corte en ${decimal(d.umbral)} de 5`
        : "cambió los pesos de la decisión",
    ["metodo", "#pesos"],
  ],
  "pursuit.imported": [
    ({ d }) =>
      typeof d.importadas === "number"
        ? `importó ${formatNumber(d.importadas)} ${d.importadas === 1 ? "oferta pasada" : "ofertas pasadas"} desde una hoja`
        : "importó ofertas pasadas desde una hoja",
  ],
  // Los del Radar, que no son los de la decisión: esos se cambian en Método.
  "pursuit.weights_proposal_applied": ["aplicó al Radar los pesos que proponía tu historial"],
  "pursuit_attachment.indexing_changed": ["cambió si un adjunto se puede citar"],
  "export.share_link_created": ["creó un enlace para el comité"],
  "watchlist_rule.created": ["creó una alerta"],
  "watchlist_rule.updated": ["cambió una alerta"],
  "watchlist_rule.deleted": ["borró una alerta"],
};

/** Los ajustes comparten evento: si solo se tocó uno, se dice cuál. */
const AJUSTES: Record<string, (typeof FRASES)[string]> = {
  plantilla_tareas: ["cambió las tareas de cada oferta", ["metodo", "#tareas"]],
  report_schedule: ["cambió el resumen semanal", ["metodo", "#informe"]],
};

function datosDe(detail: string): Detalle {
  try {
    const datos: unknown = JSON.parse(detail);
    return typeof datos === "object" && datos ? (datos as Detalle) : {};
  } catch {
    // Los más antiguos no son JSON.
    return {};
  }
}

export interface Cambio {
  quien: string;
  que: string;
  destino: Destino | undefined;
  /** El resultado cuando no es el normal: `db.audit.log_event` escribe `success` por defecto. */
  aviso: string | null;
}

/** `miembros` incluye a quien ya salió: su nombre sigue siendo el de lo que hizo. */
export function contarCambio(entrada: EntradaAuditoria, miembros: readonly OrganizationMember[]): Cambio {
  const nombre = (id: unknown) => {
    const persona = miembros.find(({ user_id }) => user_id === id);
    return persona ? nombreCorto(persona) : `Usuario ${String(id)}`;
  };
  const { event_type: tipo, actor_user_id: actor, outcome } = entrada;
  const d = datosDe(entrada.detail);
  const campos = Array.isArray(d.campos) ? d.campos : [];
  const [frase, destino] = (campos.length === 1 && AJUSTES[String(campos[0])]) || FRASES[tipo] || [tipo];
  const contexto = { d, a: d.user_id == null ? "alguien" : nombre(d.user_id), soloEl: d.user_id === actor };
  return {
    quien: actor == null ? "Sistema" : nombre(actor),
    que: typeof frase === "string" ? frase : frase(contexto),
    destino,
    aviso: outcome === "success" || outcome === "" ? null : outcome === "failure" ? "No se completó" : outcome,
  };
}
