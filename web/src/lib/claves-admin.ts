/**
 * Claves de React Query que solo usa la consola (`/ops`).
 *
 * Aparte de `query-keys.ts` porque Turbopack no recorta los exports que no se usan:
 * dentro del registro viajaban en todas las pantallas, y cada clave nueva de la consola
 * acercaba a las demás a su techo (`web/bundle-budget.json`). El registro las reexporta.
 */
export const adminKeys = {
  users: ["admin-users"] as const,
  health: ["health"] as const,
  solicitudes: {
    all: ["admin-solicitudes-acceso"] as const,
    vista: (vista: "pendiente" | "historico") => ["admin-solicitudes-acceso", vista] as const,
  },
  /** Bajo `solicitudes.all`: atender una solicitud también puede dar acceso a un invitado. */
  invitadosSinAcceso: ["admin-solicitudes-acceso", "invitados"] as const,
  accessGrants: ["admin-access-grants"] as const,
  /** Claves de API de toda la instancia (`/admin/api-keys`), no las de quien mira. */
  apiKeys: ["admin-api-keys"] as const,
  clientErrors: (origen: "api" | "navegador") => ["admin-client-errors", origen] as const,
  cspViolations: ["admin-csp-violations"] as const,
  ejecuciones: ["admin-ejecuciones"] as const,
  dlq: {
    all: ["admin", "dlq"] as const,
    estado: (estado: "abiertas" | "agotadas") => ["admin", "dlq", estado] as const,
  },
  /** Colas de revisión del dato y panel de verdad (`/admin/revision/*`). */
  revision: {
    all: ["admin", "revision"] as const,
    duplicados: ["admin", "revision", "duplicados"] as const,
    organos: ["admin", "revision", "organos"] as const,
    verdad: ["admin", "revision", "verdad"] as const,
    reportes: ["admin", "revision", "reportes"] as const,
  },
  /** Qué hicieron los administradores de la plataforma (`/admin/auditoria`). */
  auditoria: ["admin", "auditoria"] as const,
  /** Votos sobre las respuestas del asistente (`/feedback/asistente/*`). */
  votosAsistente: (dias: number) => ["admin", "votos-asistente", dias] as const,
  /** Diccionario de tecnologías con sus keywords (`/tecnologias/keywords`). */
  diccionario: ["admin", "diccionario-tecnologias"] as const,
  /** La ficha de una persona. Cuelga de `users`: lo que refresca la tabla la refresca también. */
  fichaUsuario: (userId: number) => ["admin-users", "ficha", userId] as const,
  /** Por qué a esa persona se le avisó, o no, de un expediente. */
  avisoDeExpediente: (userId: number, expediente: string) => ["admin", "aviso", userId, expediente] as const,
  /** Avisos del último healthcheck y lo avisado por correo (`/admin/avisos`). */
  avisos: ["admin", "avisos"] as const,
  /** Tamaño de la base y de sus tablas (`/admin/base-datos`). */
  baseDatos: ["admin", "base-datos"] as const,
  /** Licitaciones nuevas por fuente y día (`/admin/altas`). */
  altas: ["admin", "altas"] as const,
  /** Correos enviados, fallidos y en espera (`/admin/correos`). */
  correos: ["admin", "correos"] as const,
  /** Tareas automáticas y versiones servidas (`/admin/tareas`). */
  tareas: ["admin", "tareas"] as const,
  /** Documentos y fichas de lo que está en plazo (`/admin/pliegos`). */
  pliegos: ["admin", "pliegos"] as const,
  /** Qué ha pasado con un expediente (`/admin/expedientes/{id}`). */
  expediente: (id: string) => ["admin", "expediente", id] as const,
  /** Gasto de la IA, topes y modelo de cada tarea (`/admin/ia`). */
  ia: ["admin", "ia"] as const,
  /** En qué paso está cada organización y cómo va el piloto (`/admin/organizaciones`). */
  organizaciones: ["admin", "organizaciones"] as const,
};

/** Lista de feature flags del backend. */
export const featureFlagKeys = {
  all: ["feature-flags"] as const,
  list: ["feature-flags", "list"] as const,
};
