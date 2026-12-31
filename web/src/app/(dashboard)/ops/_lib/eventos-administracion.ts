/**
 * Nombres en castellano de lo que registra `GET /admin/auditoria`: las familias
 * `user`, `acceso`, `email`, `configuracion` y `operacion` de
 * `shared/audit_events.py`, más las claves revocadas desde esta pantalla. Un tipo sin nombre aquí se
 * enseña tal cual, igual que en el rastro del equipo.
 */
const ETIQUETAS: Record<string, string> = {
  "user.admin_changed": "Cambió el rol de administrador",
  "user.deactivate": "Desactivó una cuenta",
  "user.reactivate": "Reactivó una cuenta",
  "user.anonymize": "Anonimizó una cuenta",
  "solicitud_acceso.estado": "Atendió una solicitud de acceso",
  "access_grant.granted": "Concedió acceso",
  "access_grant.revoked": "Retiró un acceso",
  "access_grant.notified": "Reenvió el aviso de acceso",
  "email.suppressed": "Suspendió el correo a una dirección",
  "email.suppression_lifted": "Volvió a permitir el correo a una dirección",
  "api_key.revoked": "Revocó una clave de API",
  "feature_flag.set": "Cambió un feature flag",
  "tecnologias_keyword.added": "Añadió una palabra al diccionario",
  "tecnologias_keyword.removed": "Retiró una palabra del diccionario",
  "tecnologias_keyword.seeded": "Añadió las palabras de serie",
  "empresa.review_resolved": "Decidió sobre una empresa",
  "dedupe.review_resolved": "Decidió sobre un duplicado",
  "organo.review_resolved": "Decidió sobre un órgano",
  "reporte_dato.review_resolved": "Cerró un aviso de dato erróneo",
  "model.activated": "Cambió la versión de un modelo",
  "dlq.requeued": "Reencoló un error de la ingesta",
  "dlq.discarded": "Descartó un error de la ingesta",
  "audit_chain.acknowledged": "Dio por revisada una rotura de la auditoría",
  "user.viewed": "Abrió la ficha de una persona",
  "user.password_link_sent": "Mandó un enlace de contraseña", // pragma: allowlist secret -- texto de pantalla
  "user.sessions_revoked": "Cerró las sesiones de una persona",
  "user.login_unlocked": "Quitó un bloqueo de entrada",
  "user.totp_removed": "Quitó una verificación en dos pasos",
  "task.launched": "Lanzó una tarea automática",
};

export function etiquetaAccion(eventType: string): string {
  return ETIQUETAS[eventType] ?? eventType;
}

/** El detalle que se guardó como JSON, en «clave: valor»; el resto, tal cual. */
export function detalleLegible(detalle: string): string {
  if (!detalle.startsWith("{")) return detalle;
  try {
    return Object.entries(JSON.parse(detalle) as Record<string, unknown>)
      .map(([clave, valor]) => `${clave}: ${typeof valor === "string" ? valor : JSON.stringify(valor)}`)
      .join(" · ");
  } catch {
    // La escritura recorta el JSON largo: a medias no se puede interpretar.
    return detalle;
  }
}
