/**
 * Por qué una regla decidió lo que decidió, dicho para quien lo revisa.
 *
 * Las claves son las de `services/dedupe_revision.py`,
 * `services/organos_revision.py` y `services/reportes_dato.py`. Una regla que
 * aquí no se conozca se enseña tal cual: mejor su nombre que callarla.
 */

/** Lo que coincide en las dos filas de un par; la regla las une con «+». */
const SENALES: Record<string, string> = {
  expediente: "el expediente",
  importe: "el importe",
  adjudicatario: "el adjudicatario",
  fecha_limite: "la fecha límite",
  titulo: "el título",
  cpv: "el CPV",
  fecha_publicacion: "la fecha de publicación",
};

const REGLAS_DUPLICADO: Record<string, string> = {
  expediente_distinto: "son expedientes distintos",
  adjudicatario_distinto: "se adjudicaron a empresas distintas",
  importe_distinto: "los importes no se parecen",
  importe_adjudicado_distinto: "se adjudicaron por importes distintos",
  relanzamiento: "se volvió a convocar después de cerrarse",
  canonica_no_publicable: "la otra fila no saldría en los listados",
  adjudicada_solo_la_duplicada: "parecen el mismo, pero la fila que se queda todavía no tiene la adjudicación",
  sin_evidencia: "no hay datos suficientes para juntarlas",
};

const REGLAS_ORGANO: Record<string, string> = {
  dir3: "tienen el mismo código DIR3",
  dir3_distinto: "tienen códigos DIR3 distintos",
  id_plataforma: "comparten perfil del contratante",
  id_plataforma_distinto: "tienen perfiles del contratante distintos",
  mismo_nombre: "es el mismo nombre escrito de otra forma",
  sin_evidencia: "no hay datos suficientes para juntarlos",
};

const REGLAS_REPORTE: Record<string, string> = {
  la_fuente_dice_otra_cosa: "la fuente publica otro dato y ya se ha guardado",
  la_fuente_dice_lo_mismo: "la fuente publica lo mismo",
  la_fuente_no_lo_publica: "la fuente no publica este dato",
  intentos_agotados: "en una semana no ha llegado nada que lo aclare",
  expediente_retirado: "el expediente ya no está en la base",
  duplicado_confirmado: "era un duplicado y ya no sale en los listados",
  duplicado_descartado: "se comprobó que no es un duplicado",
};

const LISTA = new Intl.ListFormat("es", { type: "conjunction" });

export function motivoDuplicado(regla: string): string {
  if (REGLAS_DUPLICADO[regla]) return REGLAS_DUPLICADO[regla];
  const senales = regla.split("+").map((clave) => SENALES[clave]);
  return senales.every(Boolean) ? `coinciden ${LISTA.format(senales)}` : regla;
}

export const motivoOrgano = (regla: string): string => REGLAS_ORGANO[regla] ?? regla;

export const motivoReporte = (regla: string): string => REGLAS_REPORTE[regla] ?? regla;
