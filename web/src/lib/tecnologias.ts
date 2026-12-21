/**
 * Nombre legible de cada código de tecnología.
 *
 * Copia de `TECH_CATEGORIAS` (`config/keywords.py`), que es la que manda:
 * `tests/test_unit_nombres_tecnologia_web.py` falla si se separan. El código
 * sigue siendo lo que viaja en la URL y en los filtros.
 */
const NOMBRES: Record<string, string> = {
  SAP: "SAP",
  SALESFORCE: "Salesforce",
  ORACLE: "Oracle",
  MICROSOFT: "Microsoft Dynamics / Azure",
  SERVICENOW: "ServiceNow",
  WORKDAY: "Workday",
  IBM: "IBM",
  OPENTEXT: "OpenText",
  UNIT4: "Unit4",
  META4: "Meta4",
  SOPRA: "Sopra",
  SAGE: "Sage",
  INFOR: "Infor",
  ERP: "ERP (genérico)",
  CRM: "CRM (genérico)",
  CLOUD_INFRA: "Infraestructura, cloud y redes",
  CIBERSEGURIDAD: "Ciberseguridad",
  DATOS_IA: "Datos e IA",
  DESARROLLO: "Desarrollo de software",
  GIS: "GIS y geoinformación",
  SANIDAD_DIGITAL: "Sanidad digital",
  ADMIN_ELECTRONICA: "Administración electrónica",
  RRHH_NOMINA: "RRHH y nómina",
  GESTION_DOCUMENTAL: "Gestión documental",
  PUESTO_TRABAJO: "Puesto de trabajo y soporte",
};

/** Un código que no está en la lista (o un nombre que ya lo es) pasa tal cual. */
export function nombreTecnologia(codigo: string): string;
export function nombreTecnologia(codigo: string | null | undefined): string | null;
export function nombreTecnologia(codigo: string | null | undefined): string | null {
  if (!codigo) return null;
  return NOMBRES[codigo] ?? codigo;
}
