/**
 * Claves de React Query de empresas y competencia.
 *
 * Aparte de `query-keys.ts`, que las reexporta, por lo mismo que
 * `claves-admin.ts`: dentro del registro viajaban en todas las pantallas.
 */

/** Organización de una clave con ámbito: `undefined` es «todavía no se sabe». */
type OrganizacionDeClave = number | null | undefined;

export const empresasKeys = {
  all: ["empresas"] as const,
  /**
   * Una página concreta del maestro. Lleva dentro los cuatro parámetros que la
   * definen —búsqueda, página, columna y sentido— porque el orden y la
   * paginación los resuelve el servidor: con la clave anterior (sólo la
   * búsqueda) pasar de página o cambiar de columna devolvía la página
   * cacheada, y la tabla se quedaba quieta como si el clic no existiera.
   */
  list: (search: string, page = 0, sort = "importe", order = "desc") =>
    ["empresas", search, page, sort, order] as const,
  stats: ["empresas-stats"] as const,
  reviews: ["empresa-reviews"] as const,
  detail: (empresaId: number | string) => ["empresa-detail", empresaId] as const,
  perfil: (empresaId: number | string) => ["empresa-perfil", empresaId] as const,
};

export const competitiveKeys = {
  all: ["competitive"] as const,
  companyProfile: (empresaId: number | string, scopeQuery: string) =>
    ["competitive-company-profile", empresaId, scopeQuery] as const,
  companyAwards: (empresaId: number | string, params: string | Record<string, string>) =>
    ["competitive-company-awards", empresaId, params] as const,
  /**
   * Cruces con un competidor (`GET /competitive/empresas/{key}/contra-mi`,
   * F3.2). Lleva la organización: son las oportunidades de ese equipo. Y el
   * grupo que se manda en `empresa_ids`, o `null` sin él: la ficha de una
   * identidad y la del grupo que la contiene son respuestas distintas.
   */
  contraMi: (empresaKey: string, organizationId: OrganizacionDeClave, meses: number, grupo: string | null = null) =>
    ["competitive", "contra-mi", empresaKey, organizationId, meses, grupo] as const,
  /** Socios de UTE de un segmento (`GET /competitive/partners`, F3.3). */
  partners: (cpv: string | null, ccaa: string | null, limite: number) =>
    ["competitive", "partners", cpv, ccaa, limite] as const,
  /**
   * Competencia esperada de un expediente
   * (`GET /licitaciones/{id}/competencia-esperada`). Lleva la organización: la
   * respuesta saca de los rivales a la que mira y declara su cuota aparte.
   */
  competenciaEsperada: (licitacionId: string, organizationId: OrganizacionDeClave) =>
    ["competitive", "competencia-esperada", licitacionId, organizationId] as const,
  /**
   * Movimientos de las empresas vigiladas en los últimos `dias`
   * (`GET /competitive/watchlist/movimientos`). Bajo la raíz `competitive`:
   * invalidarla los refresca con el resto de la competencia.
   */
  watchlistMovimientos: (dias: number) => ["competitive", "watchlist-movimientos", dias] as const,
};
