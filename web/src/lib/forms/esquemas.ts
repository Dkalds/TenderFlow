/**
 * Esquemas de los seis formularios con validación (S7.2): acceso, reglas de
 * seguimiento, perfil de scoring, equipo, oportunidad y webhooks.
 *
 * Todos salen de `esquemaDeDto`, así que sus claves son las del DTO generado y
 * cada clave del DTO que el formulario no rellena está declarada en
 * `omitidas` con su motivo. `CONTRATOS_DE_FORMULARIO` los reúne para el test
 * de deriva contra `src/generated/api.d.ts`.
 *
 * Los límites repiten los del backend (se cita el modelo Pydantic en cada
 * uno); los textos de error son de esta capa y no prometen nada que el backend
 * no haga.
 *
 * Los del acceso están en `esquemas-acceso.ts` y `/login` los importa de allí:
 * este módulo entra entero en el bundle de quien lo importa, y la pantalla de
 * login no tiene por qué cargar los esquemas de las demás. Aquí solo se
 * recogen sus contratos, para el test de deriva.
 */

import * as z from "zod/mini";
import type { components } from "@/generated/api";
import { MOTIVOS_PERDIDA, MOTIVOS_RETIRADA, type MotivoCierre } from "@/lib/motivos-perdida";
import { esquemaDeDto, type ContratoDto } from "./dto-schema";
import { acceso, contrasenaConPolitica, registro } from "./esquemas-acceso";
import { correo, enteroOpcional, importeDeTexto, importeOpcional, rangoDelDerecho, textoOpcional } from "./valores";

type Schemas = components["schemas"];

/* ------------------------------------------------------------------ Reglas */

const FRECUENCIAS = [
  "immediate",
  "daily",
  "weekly",
] as const satisfies readonly Schemas["WatchlistRuleBody"]["frequency"][];
const BANDAS = ["Caliente", "Atractiva", "Tibia", "Descarte"] as const satisfies readonly NonNullable<
  Schemas["WatchlistRuleBody"]["banda_min"]
>[];

/**
 * Criterios de una regla (`api/routes/watchlist_rules.py::WatchlistRuleBody`)
 * tal y como los edita el panel lateral. Vacío es «este criterio no filtra».
 */
export const regla = esquemaDeDto("WatchlistRuleBody")(
  {
    keyword: textoOpcional(200),
    cpv: textoOpcional(20),
    min_importe: importeOpcional,
    ccaa: z.string(),
    frequency: z.enum(FRECUENCIAS),
    tecnologia: z.string(),
    organo: textoOpcional(200),
    procedimiento: z.string(),
    tipo_contrato: z.string(),
    banda_min: z.union([z.literal(""), z.enum(BANDAS)]),
    plazo_min_dias: enteroOpcional(0, 365),
    max_importe: importeOpcional,
    provincia: z.string(),
    // `AAAA-MM-DD` o vacío, que es lo que da un `<input type="date">`.
    cierre_desde: z.string(),
    cierre_hasta: z.string(),
  },
  // `nombre` se deriva del primer criterio con texto; `active` lo decide el
  // switch de la tarjeta, no el formulario; organización y visibilidad son las
  // del ámbito activo; listas multi-valor y webhook se gestionan aparte.
  [
    "nombre",
    "active",
    "organization_id",
    "visibility",
    "ccaas",
    "provincias",
    "cpvs",
    "tecnologias",
    "excluir_organos",
    "excluir_cpvs",
    "webhook_id",
  ],
);

/** Con los rangos del derecho, como los exige `WatchlistRuleBody`: al revés, la regla no avisaría nunca. */
export const reglaFormulario = regla.esquema.check(
  z.refine((v) => rangoDelDerecho(importeDeTexto(v.min_importe), importeDeTexto(v.max_importe)), {
    path: ["max_importe"],
    message: "El máximo no puede ser menor que el mínimo.",
  }),
  z.refine((v) => rangoDelDerecho(v.cierre_desde || null, v.cierre_hasta || null), {
    path: ["cierre_hasta"],
    message: "La fecha final no puede ser anterior a la inicial.",
  }),
);

/**
 * Alta rápida de «Nueva regla»: seis campos, ninguno obligatorio por sí solo.
 * Que haya al menos un criterio lo comprueba quien envía (`tieneCriterio`),
 * porque cuentan también los que trae el prefill sin campo aquí. El resto de
 * los criterios se afinan después en el panel de edición.
 */
export const nuevaRegla = esquemaDeDto("WatchlistRuleBody")(
  {
    keyword: textoOpcional(200),
    tecnologia: z.string(),
    cpv: textoOpcional(20),
    min_importe: importeOpcional,
    ccaa: z.string(),
    frequency: z.enum(FRECUENCIAS),
  },
  [
    "nombre",
    "active",
    "organization_id",
    "visibility",
    "organo",
    "procedimiento",
    "tipo_contrato",
    "banda_min",
    "plazo_min_dias",
    "max_importe",
    "provincia",
    "cierre_desde",
    "cierre_hasta",
    "ccaas",
    "provincias",
    "cpvs",
    "tecnologias",
    "excluir_organos",
    "excluir_cpvs",
    "webhook_id",
  ],
);

/* ------------------------------------------------------------------ Perfil */

// `MAX_KEYWORDS_AFINIDAD` y `MAX_LONGITUD_KEYWORD` (`services/analytics/affinity.py`).
const palabras = z
  .array(z.string().check(z.maxLength(60, "Una palabra tiene como máximo 60 caracteres.")))
  .check(z.maxLength(50, "Máximo 50 palabras."));

/** `api/routes/_me_profile.py::UserProfileBody`. */
const perfil = esquemaDeDto("UserProfileBody")(
  {
    weights: z.record(z.string(), z.int().check(z.minimum(0), z.maximum(100))),
    afinidad_keywords: palabras,
    excluidas: palabras,
    // `_CPV_RE` y `_MAX_CPVS` del backend.
    cpvs: z
      .array(z.string().check(z.regex(/^\d{4,8}$/, "Un CPV son entre 4 y 8 dígitos.")))
      .check(z.maxLength(50, "Máximo 50 CPVs por perfil.")),
    // Se eligen en el mapa: no se teclean.
    ccaa: z.array(z.string()),
    // Los pone un deslizador: ya son números.
    importe_min: z.nullable(z.number()),
    importe_max: z.nullable(z.number()),
    visibility: z.enum(["private", "organization"]),
  },
  // Siempre la organización activa: no es un campo que se edite aquí.
  ["organization_id"],
);

/**
 * Un rango al revés no puntúa nada dentro: todo contrato caería «fuera de
 * rango». El backend lo guardaría igual, así que se para aquí.
 */
export const perfilFormulario = perfil.esquema.check(
  z.refine((valores) => rangoDelDerecho(valores.importe_min, valores.importe_max), {
    path: ["importe_max"],
    message: "El máximo no puede ser menor que el mínimo.",
  }),
);

/* ------------------------------------------------------------------ Equipo */

/** `shared/dto.py::OrganizationCreate` (`min_length=1, max_length=200`). */
export const organizacion = esquemaDeDto("OrganizationCreate")(
  {
    name: z.string().check(z.trim(), z.minLength(1, "Escribe un nombre."), z.maxLength(200, "Máximo 200 caracteres.")),
  },
  [],
);

const ROLES_INVITABLES = [
  "admin",
  "member",
  "viewer",
] as const satisfies readonly Schemas["OrganizationMemberInvite"]["role"][];

/** `shared/dto.py::OrganizationMemberInvite`. */
export const invitacion = esquemaDeDto("OrganizationMemberInvite")(
  { email: correo, role: z.enum(ROLES_INVITABLES) },
  [],
);

/**
 * F4.1 — `shared/dto.py::OrganizationSettings.probabilidades_etapa`: un
 * entero 0-100 por etapa (`_valida_probabilidades`). Vacío es «usar el valor
 * por defecto» y no viaja: el backend aplica `PROBABILIDADES_ETAPA_DEFAULT` a
 * lo que falta, y así el formulario no congela una copia de los defaults.
 * Las etapas válidas no se enumeran aquí: las trae la respuesta
 * (`probabilidades_etapa_default`).
 */
export const probabilidadesEtapa = esquemaDeDto("OrganizationSettings")(
  {
    probabilidades_etapa: z.record(z.string(), enteroOpcional(0, 100)),
  },
  // El resto de la configuración (tecnologías, ámbito de mercado F6.1) no se
  // edita aquí ni viaja en el PUT: el backend lo deja como está.
  [
    "tecnologias",
    "cpvs",
    "ccaas",
    "importe_min",
    "importe_max",
    "tipos_organo",
    "procedimientos_excluidos",
    // Se fija en Dirección, junto a la cifra que se compara con él.
    "objetivo_anual_eur",
    // Tiene su propia tarjeta en Equipo › Organización.
    "datos_licitador",
  ],
);

/** Datos con los que se rellenan los documentos del kit (`shared/dto/organizaciones.py::DatosLicitador`). */
export const datosLicitador = esquemaDeDto("DatosLicitador")(
  {
    domicilio: textoOpcional(300),
    persona_contacto: textoOpcional(200),
    telefono: textoOpcional(40),
    email: z.union([z.literal(""), correo], "Ese correo no parece válido."),
    // Vacío es «sin declarar», que no es lo mismo que «no».
    pyme: z.enum(["", "si", "no"]),
    firmante_nombre: textoOpcional(200),
    firmante_cargo: textoOpcional(200),
  },
  [],
);

/* -------------------------------------------------------------- Oportunidad */

type PursuitUpdate = Schemas["PursuitUpdate"];

const ESTADOS = [
  "identified",
  "qualifying",
  "go_no_go",
  "preparing",
  "submitted",
  "won",
  "lost",
  "withdrawn",
] as const satisfies readonly NonNullable<PursuitUpdate["status"]>[];
const DECISIONES = ["pending", "go", "no_go"] as const satisfies readonly NonNullable<PursuitUpdate["decision"]>[];
// También los de retirada: el formulario de una retirada carga su código, y sin
// admitirlo no se podría guardar ningún otro campo.
const CODIGOS_MOTIVO_CIERRE = [...MOTIVOS_PERDIDA, ...MOTIVOS_RETIRADA].map((motivo) => motivo.codigo) as [
  MotivoCierre,
  ...MotivoCierre[],
];
const RESULTADOS = ["pending", "won", "lost", "cancelled"] as const satisfies readonly NonNullable<
  PursuitUpdate["outcome"]
>[];

/** `shared/dto.py::PursuitUpdate`, en lo que edita la ficha de la oportunidad. */
export const oportunidad = esquemaDeDto("PursuitUpdate")(
  {
    status: z.enum(ESTADOS),
    responsible_user_id: z.string().check(z.regex(/^\d*$/, "Elige una persona de la lista.")),
    decision: z.enum(DECISIONES),
    decision_reason: textoOpcional(4000),
    offer_price_eur: importeOpcional,
    outcome: z.enum(RESULTADOS),
    awarded_amount_eur: importeOpcional,
    outcome_reason: textoOpcional(4000),
    // F3.1: vacío = sin elegir. La regla «perdida exige motivo» cruza campos y
    // vive en `errorDeCierre` (lib/motivos-perdida.ts), que el editor aplica
    // al guardar.
    outcome_reason_code: z.union([z.enum(CODIGOS_MOTIVO_CIERRE), z.literal("")]),
    // `AAAA-MM-DD` o vacío. Que no sean futuras ni estén cambiadas de orden cruza
    // campos y vive en `errorDeFechas` (lib/fechas-cierre.ts).
    fecha_presentacion: z.string(),
    fecha_cierre: z.string(),
  },
  // `expected_version` sale de la versión cargada, no de un campo; la próxima
  // acción no se edita en este formulario, y la fila del acta se confirma en la
  // tarjeta de adjudicación.
  ["expected_version", "fila_acta", "next_action", "next_action_due"],
);

/* -------------------------------------------- Claves de API de la organización */

const PERMISOS_DE_CLAVE = [
  "analytics:read",
  "competitive:read",
  "data:read",
  "empresas:read",
  "exports:read",
  "licitaciones:read",
  "pursuits:read",
  "pursuits:write",
] as const satisfies readonly Schemas["OrganizationApiKeyCreate"]["scopes"][number][];

/** `api/routes/organization_api_keys.py::OrganizationApiKeyCreate`. */
export const claveDeOrganizacion = esquemaDeDto("OrganizationApiKeyCreate")(
  {
    name: z.string().check(z.trim(), z.minLength(1, "Escribe un nombre."), z.maxLength(100, "Máximo 100 caracteres.")),
    scopes: z.array(z.enum(PERMISOS_DE_CLAVE)).check(z.minLength(1, "Elige al menos un permiso.")),
    expires_days: z.number(),
  },
  [],
);

/* ---------------------------------------------------------------- Webhooks */

const FORMATOS = ["json", "slack_blocks", "teams_adaptive_card"] as const satisfies readonly NonNullable<
  Schemas["WebhookCreate"]["formato"]
>[];

/** `api/routes/webhooks.py::WebhookCreate`. */
export const webhook = esquemaDeDto("WebhookCreate")(
  {
    name: z.string().check(z.trim(), z.minLength(1, "Escribe un nombre."), z.maxLength(100, "Máximo 100 caracteres.")),
    url: z
      .string()
      .check(
        z.trim(),
        z.minLength(1, "Escribe la URL de destino."),
        z.startsWith("https://", "La URL debe empezar por https://"),
        z.maxLength(500, "Máximo 500 caracteres."),
      ),
    event_types: z.array(z.string()).check(z.minLength(1, "Elige al menos un aviso.")),
    formato: z.enum(FORMATOS),
  },
  // La organización es la que se está mirando en la consola.
  ["organization_id"],
);

/* ------------------------------------------------------------------ Cuenta */

/** `api/routes/_me_cuenta.py::MyAccountUpdate`. */
export const misDatos = esquemaDeDto("MyAccountUpdate")(
  {
    display_name: z
      .string()
      .check(z.trim(), z.minLength(1, "Escribe tu nombre."), z.maxLength(100, "Máximo 100 caracteres.")),
    cargo: textoOpcional(100),
  },
  [],
);

/* ---------------------------------------------------- Cambio de contraseña */

/**
 * `api/routes/auth.py::PasswordChangeRequest` (Mi perfil › Mi cuenta). La nueva
 * con la misma política que el alta; si la actual es buena lo dice solo el
 * backend.
 */
export const cambioContrasena = esquemaDeDto("PasswordChangeRequest")(
  {
    current_password: z.string().check(z.minLength(1, "Escribe tu contraseña actual.")),
    new_password: contrasenaConPolitica(),
  },
  [],
);

/** El formulario añade la confirmación, que no viaja. */
export const cambioContrasenaFormulario = z.extend(cambioContrasena.esquema, { confirmacion: z.string() }).check(
  z.refine((valores) => valores.new_password === valores.confirmacion, {
    path: ["confirmacion"],
    message: "Las contraseñas no coinciden.",
  }),
);

/** Todos los contratos, para el test de deriva contra el OpenAPI generado. */
export const CONTRATOS_DE_FORMULARIO: Readonly<Record<string, ContratoDto>> = {
  acceso: acceso.contrato,
  registro: registro.contrato,
  regla: regla.contrato,
  nuevaRegla: nuevaRegla.contrato,
  perfil: perfil.contrato,
  organizacion: organizacion.contrato,
  misDatos: misDatos.contrato,
  claveDeOrganizacion: claveDeOrganizacion.contrato,
  invitacion: invitacion.contrato,
  probabilidadesEtapa: probabilidadesEtapa.contrato,
  datosLicitador: datosLicitador.contrato,
  oportunidad: oportunidad.contrato,
  webhook: webhook.contrato,
  cambioContrasena: cambioContrasena.contrato,
};
