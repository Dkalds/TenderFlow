const DE = "\\s+(?:de los |de las |de la |de l'|del |de |do |d')";
/** Cargos y órganos unipersonales o colegiados: nunca son el nombre de la entidad. */
const CARGO = new RegExp(
  `^(?:(?:vice)?presiden(?:cia|te|ta)(?: ejecutiv[oa])?|alcald(?:e|esa|[ií]a)(?:-presiden(?:cia|te|ta))?|rector(?:ado|a)?|pleno|asamblea general|delegad[oa]|(?:consejer[oa]|consejer[ií]a|concejal[ií]a) delegad[oa]|consejo rector|consejo de administraci[oó]n(?:-comi(?:té|te) de inversiones)?|director(?:a)?[ -]gerente|comi(?:t[eé]|si[oó]n)(?: central)?(?: ejecutiv[oa]| de compras| de contrataci[oó]n)|compras|[oó]rgano de contrataci[oó]n|junta de (?:gobierno(?: local)?|contrataci[oó]n)|xunta de goberno|mesa(?: de contrataci[oó]n)?)${DE}`,
  "i",
);
/** El área que firma dentro de una administración local: se la conoce por el ayuntamiento. */
const AREA_LOCAL =
  /^(?:Tenien|Concej|Consej(?:er|o de Gobierno)|[ÁA]rea|Comisi).*?\s+(?:de la|del?)\s+(?=Ayuntamiento|Ajuntament|Cabildo|Concello|Diputaci|Mancomuni)/;
/** Direcciones y gerencias: solo sobran delante de una entidad con nombre propio («Dirección General de Tributos» lo es). */
const DIRECCION = new RegExp(
  `^(?:(?:Subd|D)irecci[oó]n(?: General| Gerencia| Gerente)?(?: Econ[oó]mico-Financiera)?|Gerencia|Secretar[ií]a General)${DE}(?=Agencia|Aguas|Autoridad|Ayuntamiento|Ajuntament|Concello|Consorci|Diputaci|Empresa|Entidad|Fraternidad|Fundaci|Hospital|Institut|Mutua|Renfe|Servicio|Sociedad|Universi|[A-ZÁÉÍÓÚÑ.]{3})`,
);
/** El cargo detrás del guion, a la vasca: «Ayuntamiento de Tolosa-Alcaldía». */
const CARGO_FINAL =
  /\s*-\s*(?:alcald|comi(?:t[eé]|si[oó]n)|concejal[ií]a|direcci[oó]n|director|diputad|consejo|consejer|viceconsejer|mesa del|junta|presiden|geren|pleno|secretar).*$/i;
/** De la forma jurídica en adelante: «, S.A., S.M.E.», «SAU», « S.A. - EPICSA». */
const FORMA_JURIDICA = /,?\s+S\.\s?[AL]\..*$|,?\s+S\.?[AL]\.?U?\.?$/;

const CON_EL =
  /^(?:[ÁÀ]rea|Administrador|Ayuntamiento|Ajuntament|Banco|Cabildo|Canal|Centr[eo]|Comité|Concello|Congreso|Consejo|Consell|Consorcio?|Departamento?|Director|Ens|Ferrocarril|Fondo|Gobierno|Govern|Grupo|Hospital|Instituto?|Ministerio|Museo|Organisme?|Organismo|Parlamento?|Parque|Patronato|Puerto|Servei|Servicio|Servizo|Teatr[eo]|Tribunal)(?=\s|$)/;
const CON_LA =
  /^(?:Agencia|Agència|Axencia|Associació|Autoridad|Cámara|Ciudad|Comarca|Comisión|Compañía|Comunidad|Concejalía|Confederación|Conseller[ií]a|Consejería|Corporaci(?:ón?)|Delegación|Diputaci(?:ón?)|Dirección|Directora|Empresa|Entidad|Fábrica|Fundaci(?:ón?)|Generalitat|Gerencia|Jefatura|Junta|Mancomuni(?:dad|tat)|Oficina|Secretaría|Sindicatura|Sociedad|Societat|Subdirección|Tesorería|Universi(?:dade?|tat)|Xunta)(?=\s|$)/;

/** El órgano detrás de «de», con su artículo si lo lleva: «del Ayuntamiento de Vigo», «de la Universidad de León», «de ENAIRE». */
export const deOrgano = (corto: string) =>
  `${CON_EL.test(corto) ? "del" : CON_LA.test(corto) ? "de la" : "de"} ${corto}`;

/**
 * El nombre de un órgano tal como se le conoce, para un rótulo donde no cabe el
 * oficial: «Presidencia de la Autoridad Portuaria de Barcelona (PORT DE
 * BARCELONA)» es «PORT DE BARCELONA». Solo quita: el cargo que firma, la forma
 * jurídica y la coletilla. Donde se use tiene que quedar cerca el nombre entero.
 */
export function nombreCortoOrgano(organo: string): string {
  // En un ayuntamiento o una subdirección lo de entre paréntesis es la provincia o la materia.
  const siglas = /^(?!Ay|Aj|Subd).*\(([A-ZÁÉÍÓÚÑ]{3}[A-ZÁÉÍÓÚÑ .-]*)\)/.exec(organo);
  let nombre = siglas ? siglas[1] : organo;
  for (let previo = ""; previo !== nombre;) {
    previo = nombre;
    nombre = nombre
      .replace(/^(?:el|la|los|las)\s+/i, "")
      .replace(AREA_LOCAL, "")
      .replace(CARGO, "")
      .replace(DIRECCION, "");
  }
  const corto = nombre
    .replace(CARGO_FINAL, "")
    .replace(FORMA_JURIDICA, "")
    // «Aena. Presidencia», «Servizo Galego de Saúde. Área Sanitaria de Ferrol»; no «E.F.E.».
    .replace(/(?<=\p{L}{4})\.(?:\s.*)?$/u, "")
    .replace(/\s+-\s+M[uú]tua\s.*$|,.*$/, "")
    .replace(/^(.+?)\s*-\s*\1$/, "$1")
    .trim();
  return corto ? corto[0].toUpperCase() + corto.slice(1) : organo;
}
