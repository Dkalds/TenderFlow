/** Qué dice la pantalla en cada situación, a dónde manda y con qué ficha abre. */
import { describe, expect, it } from "vitest";
import { SIN_ORGANO } from "../cierres";
import { titularDe, type Situacion, type Titular } from "../titular";
import { cierre, HOY } from "./cierre";

/** Una cuenta con historia, sin nada suyo en plazo y con mercado. */
const NADA_TUYO: Situacion = {
  hoy: HOY,
  enPlazo: 1234,
  cierranHoy: 17,
  proximoDia: 1,
  diaPico: 14,
  tuyas: [],
  despachadaHoy: false,
  otras: [],
  cuentaNueva: false,
  sinAgenda: false,
  conFiltros: false,
};

const deHoy = (cambios = {}) =>
  cierre({ id: "HOY", dias: 0, dia: HOY, hora: "14:00", href: "/oportunidades/9", ...cambios });
const LEON = { corto: "Universidad de León", organo: "Universidad de León" };
const recomendada = cierre({ id: "RADAR", clase: "parati", href: "/radar?fila=RADAR", ...LEON });
const otra = cierre({ id: "OTRA", clase: "otra", href: "/detalle?lic=OTRA", corto: "ENAIRE" });

const CASOS: [string, Partial<Situacion>, Titular][] = [
  [
    "hoy cierra una tuya que ya tiene el Go",
    { tuyas: [deHoy(), cierre()] },
    {
      lineas: ["Hoy cierran 17.", "Una es tuya."],
      hoyEsTuyo: true,
      texto: "Presenta la oferta del Ayuntamiento de Vigo antes de las 14:00.",
      boton: { texto: "Terminar la oferta", href: "/oportunidades/9" },
      seleccion: { tipo: "lic", id: "HOY" },
    },
  ],
  [
    "hoy cierra una tuya con el Go y sin hora publicada",
    { tuyas: [deHoy({ hora: null })] },
    {
      lineas: ["Hoy cierran 17.", "Una es tuya."],
      hoyEsTuyo: true,
      texto: "Presenta hoy la oferta del Ayuntamiento de Vigo.",
      boton: { texto: "Terminar la oferta", href: "/oportunidades/9" },
      seleccion: { tipo: "lic", id: "HOY" },
    },
  ],
  [
    "hoy cierran varias tuyas y la primera está por decidir",
    { tuyas: [deHoy({ porDecidir: true, ...LEON }), deHoy({ id: "B" }), cierre()] },
    {
      lineas: ["Hoy cierran 17.", "2 son tuyas."],
      hoyEsTuyo: true,
      texto: "Decide si te presentas a la de la Universidad de León: cierra hoy a las 14:00.",
      boton: { texto: "Decidir Go/No-Go", href: "/oportunidades/9" },
      seleccion: { tipo: "lic", id: "HOY" },
    },
  ],
  [
    "lo único que cierra hoy es tuyo, por decidir y sin hora",
    { cierranHoy: 1, tuyas: [deHoy({ porDecidir: true, hora: null })] },
    {
      lineas: ["Hoy cierra 1.", "Es tuya."],
      hoyEsTuyo: true,
      texto: "Decide si te presentas a la del Ayuntamiento de Vigo: cierra hoy.",
      boton: { texto: "Decidir Go/No-Go", href: "/oportunidades/9" },
      seleccion: { tipo: "lic", id: "HOY" },
    },
  ],
  [
    "el mercado no cuenta las que cierran hoy porque son republicaciones, pero son tuyas",
    { cierranHoy: 0, enPlazo: 0, tuyas: [deHoy(), deHoy({ id: "B" })] },
    {
      lineas: ["Hoy cierran 2.", "Son tuyas."],
      hoyEsTuyo: true,
      texto: "Presenta la oferta del Ayuntamiento de Vigo antes de las 14:00.",
      boton: { texto: "Terminar la oferta", href: "/oportunidades/9" },
      seleccion: { tipo: "lic", id: "HOY" },
    },
  ],
  [
    "la siguiente tuya es una y ya tiene el Go",
    { tuyas: [cierre({ hora: "14:00" }), cierre({ id: "B", dias: 20, dia: "2027-01-20" })] },
    {
      lineas: ["Hoy, nada tuyo.", "Quedan 8 días."],
      texto: "La del Ayuntamiento de Vigo cierra el viernes 8 de enero a las 14:00.",
      boton: { texto: "Abrir la oportunidad", href: "/oportunidades/1" },
      seleccion: { tipo: "lic", id: "EXP-1" },
      contar: "EXP-1",
    },
  ],
  [
    "la siguiente tuya cierra mañana y está por decidir",
    { tuyas: [cierre({ dias: 1, dia: "2027-01-01", porDecidir: true })] },
    {
      lineas: ["Hoy, nada tuyo.", "Queda 1 día."],
      texto: "La del Ayuntamiento de Vigo cierra el viernes 1 de enero y sigue sin Go/No-Go.",
      boton: { texto: "Decidir Go/No-Go", href: "/oportunidades/1" },
      seleccion: { tipo: "lic", id: "EXP-1" },
      contar: "EXP-1",
    },
  ],
  [
    "las siguientes tuyas son dos y ninguna está decidida",
    { tuyas: [cierre({ hora: "14:00", porDecidir: true }), cierre({ id: "B", porDecidir: true })] },
    {
      lineas: ["Hoy, nada tuyo.", "Quedan 8 días."],
      texto: "La del Ayuntamiento de Vigo y otra más cierran el viernes 8 de enero y siguen sin Go/No-Go.",
      boton: { texto: "Decidir Go/No-Go", href: "/oportunidades/1" },
      seleccion: { tipo: "lic", id: "EXP-1" },
      contar: "EXP-1",
    },
  ],
  [
    "las siguientes tuyas son tres y alguna ya tiene el Go",
    { tuyas: [cierre({ porDecidir: true }), cierre({ id: "B" }), cierre({ id: "C", porDecidir: true })] },
    {
      lineas: ["Hoy, nada tuyo.", "Quedan 8 días."],
      texto: "La del Ayuntamiento de Vigo y otras 2 cierran el viernes 8 de enero.",
      boton: { texto: "Decidir Go/No-Go", href: "/oportunidades/1" },
      seleccion: { tipo: "lic", id: "EXP-1" },
      contar: "EXP-1",
    },
  ],
  [
    "la siguiente tuya cierra este mismo mes: el mes no se repite",
    { hoy: "2026-12-10", tuyas: [cierre({ dias: 5, dia: "2026-12-15" })] },
    {
      lineas: ["Hoy, nada tuyo.", "Quedan 5 días."],
      texto: "La del Ayuntamiento de Vigo cierra el martes 15.",
      boton: { texto: "Abrir la oportunidad", href: "/oportunidades/1" },
      seleccion: { tipo: "lic", id: "EXP-1" },
      contar: "EXP-1",
    },
  ],
  [
    "a la siguiente tuya le faltan más de cien días y no publicó su órgano",
    {
      tuyas: [
        cierre({
          dias: 120,
          dia: "2027-04-30",
          organo: SIN_ORGANO,
          corto: SIN_ORGANO,
          titulo: "Servicio de mantenimiento de los sistemas de información de la sede",
        }),
      ],
    },
    {
      lineas: ["Hoy, nada tuyo.", "En 120 días."],
      texto: "La de «Servicio de mantenimiento de los sistemas de inf…» cierra el viernes 30 de abril.",
      boton: { texto: "Abrir la oportunidad", href: "/oportunidades/1" },
      seleccion: { tipo: "lic", id: "EXP-1" },
      contar: "EXP-1",
    },
  ],
  [
    "hoy hay cierres, nada tuyo y una recomendación",
    { otras: [recomendada, otra] },
    {
      lineas: ["Hoy cierran 17.", "Nada tuyo."],
      texto: "La que más encaja contigo es la de la Universidad de León: cierra el viernes 8 de enero.",
      boton: { texto: "Verla en el Radar", href: "/radar?fila=RADAR" },
      seleccion: { tipo: "lic", id: "RADAR" },
    },
  ],
  [
    "hoy cierra una sola, que no es tuya y es la recomendada",
    { cierranHoy: 1, otras: [{ ...recomendada, dias: 0, dia: HOY }] },
    {
      lineas: ["Hoy cierra 1.", "No es tuya."],
      texto: "La que más encaja contigo es la de la Universidad de León: cierra hoy.",
      boton: { texto: "Verla en el Radar", href: "/radar?fila=RADAR" },
      seleccion: { tipo: "lic", id: "RADAR" },
    },
  ],
  [
    "hoy hay cierres, nada tuyo y el Radar no recomienda nada",
    { otras: [otra] },
    {
      lineas: ["Hoy cierran 17.", "Nada tuyo."],
      texto: "Cada curva es un día más de plazo. Busca en el Radar la siguiente a la que presentarte.",
      boton: { texto: "Buscar en el Radar", href: "/radar" },
      seleccion: { tipo: "dia", dia: 0 },
    },
  ],
  [
    "lo tuyo de hoy ya está presentado o se pasó, y la siguiente es otro día: no dice que hoy no haya nada tuyo",
    { despachadaHoy: true, tuyas: [cierre({ hora: "14:00" })] },
    {
      lineas: ["Hoy, nada más.", "Quedan 8 días."],
      texto: "La del Ayuntamiento de Vigo cierra el viernes 8 de enero a las 14:00.",
      boton: { texto: "Abrir la oportunidad", href: "/oportunidades/1" },
      seleccion: { tipo: "lic", id: "EXP-1" },
      contar: "EXP-1",
    },
  ],
  [
    "lo único que cierra hoy es tuyo y ya está presentado o se pasó: ni que no es tuya ni que no quede cerrarla",
    { despachadaHoy: true, cierranHoy: 1, otras: [recomendada] },
    {
      lineas: ["Hoy cierra 1.", "Nada más tuyo."],
      texto: "La que más encaja contigo es la de la Universidad de León: cierra el viernes 8 de enero.",
      boton: { texto: "Verla en el Radar", href: "/radar?fila=RADAR" },
      seleccion: { tipo: "lic", id: "RADAR" },
    },
  ],
  [
    "un día tranquilo: hoy no cierra nada y los siguientes no tienen nombre",
    { cierranHoy: 0, proximoDia: 4, otras: [recomendada] },
    {
      lineas: ["Nada para hoy.", "Quedan 4 días."],
      texto: "Los siguientes cierres son el lunes 4 de enero.",
      boton: { texto: "Buscar en el Radar", href: "/radar" },
      seleccion: { tipo: "dia", dia: 4 },
    },
  ],
  [
    "hay pocas en plazo y la siguiente tiene nombre",
    {
      enPlazo: 3,
      cierranHoy: 0,
      proximoDia: 5,
      otras: [recomendada, { ...otra, dias: 5, dia: "2027-01-05", hora: "09:00" }],
    },
    {
      lineas: ["Nada para hoy.", "Quedan 5 días."],
      texto: "La siguiente es la de ENAIRE: cierra el martes 5 de enero a las 09:00.",
      boton: { texto: "Ver la licitación", href: "/detalle?lic=OTRA" },
      seleccion: { tipo: "lic", id: "OTRA" },
      contar: "OTRA",
    },
  ],
  [
    "todo lo que está en plazo cierra pasada la carta, y se sabe qué es",
    {
      enPlazo: 2,
      cierranHoy: 0,
      proximoDia: null,
      otras: [
        { ...otra, dias: 60, dia: "2027-03-01" },
        { ...recomendada, dias: 45, dia: "2027-02-14" },
      ],
    },
    {
      lineas: ["Nada para hoy.", "Quedan 45 días."],
      texto: "La siguiente es la de la Universidad de León: cierra el domingo 14 de febrero.",
      boton: { texto: "Ver la licitación", href: "/radar?fila=RADAR" },
      seleccion: { tipo: "lic", id: "RADAR" },
      contar: "RADAR",
    },
  ],
  [
    "todo lo que está en plazo cierra pasada la carta, y no se sabe qué es",
    { cierranHoy: 0, proximoDia: null },
    {
      lineas: ["Nada para hoy.", "Hay tiempo."],
      texto: "Ninguna licitación cierra en los próximos 30 días.",
      boton: { texto: "Buscar en el Radar", href: "/radar" },
      seleccion: null,
    },
  ],
  [
    "no hay nada en plazo",
    { enPlazo: 0, cierranHoy: 0, proximoDia: null, diaPico: null },
    {
      lineas: ["Nada en plazo."],
      texto: "Ahora mismo no hay ninguna licitación abierta.",
      boton: { texto: "Ver todas las licitaciones", href: "/detalle" },
      seleccion: null,
    },
  ],
  [
    "los filtros no dejan nada en plazo",
    { enPlazo: 0, cierranHoy: 0, proximoDia: null, diaPico: null, conFiltros: true, cuentaNueva: true },
    {
      lineas: ["Nada en plazo.", "Filtra menos."],
      texto: "Ninguna licitación abierta cumple los filtros que tienes puestos.",
      boton: { texto: "Quitar los filtros", accion: "quitar-filtros" },
      seleccion: null,
    },
  ],
  [
    "la agenda no se pudo cargar: no afirma que no haya nada tuyo",
    { sinAgenda: true, cuentaNueva: true, otras: [recomendada] },
    {
      lineas: ["Hoy cierran 17."],
      texto: "No se pudo cargar tu agenda, así que aquí falta lo tuyo.",
      boton: { texto: "Reintentar", accion: "reintentar" },
      seleccion: { tipo: "dia", dia: 14 },
    },
  ],
  [
    "la agenda no se pudo cargar y hoy no cierra nada",
    { sinAgenda: true, cierranHoy: 0, diaPico: null },
    {
      lineas: ["1234 en plazo."],
      texto: "No se pudo cargar tu agenda, así que aquí falta lo tuyo.",
      boton: { texto: "Reintentar", accion: "reintentar" },
      seleccion: null,
    },
  ],
  [
    "la cuenta acaba de empezar",
    { cuentaNueva: true, otras: [recomendada] },
    {
      lineas: ["1234 en plazo.", "Elige una."],
      texto: "La línea amarilla es hoy. Cuanto más lejos de ella, más días quedan para presentarte.",
      boton: { texto: "Elegir en el Radar", href: "/radar" },
      seleccion: { tipo: "dia", dia: 14 },
    },
  ],
];

describe("titularDe", () => {
  it.each(CASOS)("%s", (_caso, cambios, esperado) => {
    const titular = titularDe({ ...NADA_TUYO, ...cambios });
    expect(titular).toEqual(esperado);
    // Con más se escribiría sobre la orilla.
    expect((titular.lineas[1] ?? "").length).toBeLessThanOrEqual(15);
  });
});
