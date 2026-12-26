/** Lo que puede abrir una clave de API de la organización, en palabras de quien la crea. */
import type { OrganizationApiKeyCreate } from "@/lib/api-types";

export type PermisoDeClave = OrganizationApiKeyCreate["scopes"][number];

/** `Record` y no lista: un permiso nuevo en la API no compila hasta tener nombre. */
const ETIQUETAS: Record<PermisoDeClave, string> = {
  "data:read": "Licitaciones y Radar",
  "licitaciones:read": "Licitaciones y Radar",
  "analytics:read": "Análisis de mercado",
  "competitive:read": "Competidores",
  "empresas:read": "Empresas",
  "exports:read": "Exportaciones",
  "pursuits:read": "Ver las oportunidades del equipo",
  "pursuits:write": "Crear y cambiar oportunidades",
};

/** Los que se ofrecen: `licitaciones:read` abre lo mismo que `data:read`, y ver dos iguales confunde. */
export const PERMISOS_OFRECIDOS: readonly PermisoDeClave[] = [
  "data:read",
  "analytics:read",
  "competitive:read",
  "empresas:read",
  "exports:read",
  "pursuits:read",
  "pursuits:write",
];

export function etiquetaPermiso(scope: string): string {
  return ETIQUETAS[scope as PermisoDeClave] ?? scope;
}
