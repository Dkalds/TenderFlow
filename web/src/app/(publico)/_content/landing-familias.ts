/**
 * Las familias que enumeran la portada y /cobertura (`MuroFamilias`), en su
 * propio módulo para que `landing.ts` quepa en las 300 líneas de `src/app/**`.
 *
 * Es la única enumeración de las familias en la superficie pública. El canon es
 * `config/keywords.py` (`TECH_CATEGORIAS`): trece fabricantes y doce
 * categorías, con su etiqueta legible. Si cambia allí, cambia aquí y el conteo
 * de `familiasTitulo` en `landing.ts`.
 */

export const FABRICANTES_LANDING: string[] = [
  "SAP",
  "Salesforce",
  "Oracle",
  "Microsoft",
  "ServiceNow",
  "Workday",
  "IBM",
  "OpenText",
  "Unit4",
  "Meta4",
  "Sopra",
  "Sage",
  "Infor",
];

export const CATEGORIAS_LANDING: string[] = [
  "ERP",
  "CRM",
  "Infraestructura, cloud y redes",
  "Ciberseguridad",
  "Datos e IA",
  "Desarrollo de software",
  "GIS y geoinformación",
  "Sanidad digital",
  "Administración electrónica",
  "RRHH y nómina",
  "Gestión documental",
  "Puesto de trabajo y soporte",
];
