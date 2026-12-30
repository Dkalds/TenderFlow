/**
 * Texto de la landing pública, como dato y no como JSX.
 *
 * Está separado del componente por dos razones. La primera es que el copy de
 * una landing se reescribe muchas más veces que su maquetación, y así una
 * revisión de texto no toca ni una línea de layout. La segunda es que el mismo
 * objeto alimenta el `<h1>`, los metadatos de la página y el JSON-LD de
 * `FAQPage`: si las preguntas visibles y las marcadas para Google salieran de
 * sitios distintos acabarían divergiendo, y marcar como FAQ algo que no está en
 * la página es exactamente lo que Google penaliza.
 *
 * REGLA AL EDITAR: cada afirmación de este fichero tiene que poder rastrearse a
 * código de este repositorio. No hay métricas de clientes, ni cifras de ahorro,
 * ni precios, ni testimonios, y no es un descuido: no existen en el producto, y
 * una landing es una declaración pública de una empresa real. Si algo suena
 * bien pero no se puede señalar dónde está implementado, no entra. Que se pueda
 * señalar es la regla de quien edita, no algo que se le diga al lector.
 *
 * SEGUNDA REGLA: **presupuesto**. La portada entera, con los anuncios y el
 * formulario, ronda las 1.100 palabras (medido el 2026-12-30). La jerga y el
 * método viven en las tres páginas de evidencia —/cobertura, /metodologia y
 * /seguridad—, que se enlazan desde aquí. Antes de añadir un párrafo, mira si su
 * sitio es una de ellas.
 *
 * TERCERA: **una sola voz**. Se tutea al lector de principio a fin, y se evitan
 * los gestos de plantilla: rayas de inciso, puntos medios y el «X, no Y».
 *
 * Al verificar una afirmación, la fuente es el código, no el README.
 */

import type { ContenidoLanding } from "./landing-tipos";

export const CONTENIDO: ContenidoLanding = {
  // La marca no va delante: "TenderFlow" no tiene volumen de búsqueda y gastaría
  // los caracteres de más peso. La página usa `title.absolute`, así que este
  // título llega tal cual al resultado de búsqueda, sin el sufijo de la
  // plantilla del layout raíz.
  metaTitle: "Licitaciones TI del sector público: decidir dónde pujar",
  metaDescription:
    "Radar de licitaciones públicas de tecnología enterprise en España: scoring " +
    "de oportunidad, baja de referencia por segmento y competencia por órgano.",

  eyebrow: "Licitaciones de tecnología del sector público español",

  // 56 caracteres: la keyword de búsqueda y las tres decisiones, que son la
  // promesa entera del producto.
  h1: "Licitaciones TI: dónde pujar, a qué precio, contra quién",
  // Nombra al destinatario con las familias que el clasificador reconoce de
  // verdad (`landing-familias.ts`) en vez de volver a describir el producto.
  subtitulo:
    "Un radar de concursos públicos de tecnología en España, para equipos que " +
    "venden SAP, Salesforce, Microsoft o ServiceNow a la administración.",

  // Descalificar arriba es un favor: quien no encaja se ahorra la página entera,
  // y nosotros una solicitud que no se podría atender.
  heroAcotacion: "Si vendes obra pública, sanidad o suministros generales, esto no te sirve.",

  // En producción el alta solo vale para un correo con el acceso concedido
  // (`POST /auth/register` responde 403 `access_not_granted` a los demás), y el
  // login con Google aplica la misma regla. Un "crea tu cuenta gratis" sería
  // una promesa que acaba en error: primero se pide el acceso.
  ctaPrimario: "Solicita acceso",
  ctaSecundario: "Cómo funciona",

  // «A diario» y no «cada cuatro horas»: es el cron pedido, pero GitHub lo
  // retrasa y se salta pasadas (de una a cinco al día en diciembre de 2026).
  // Las cinco entran en cada pasada de `scrape-daily.yml`.
  notaFuentes:
    "Fuentes oficiales, a diario: la Plataforma de Contratación del Sector Público, la de " +
    "Cataluña, TED y los canales de Galicia y Euskadi.",

  mapaEnPlazo: "Concursos en plazo",

  ultimosTitulo: "Últimos anuncios publicados",
  ultimosFecha: "El más reciente:",
  ultimosEnlace: "Explorar los anuncios por comunidad autónoma",

  ctaIntermedioTitulo: "¿Te sirve para tus concursos?",
  // «Normalmente»: la regla (`services/concesion_automatica.py`) tiene topes
  // diarios y se puede apagar. Lo mismo en las preguntas y en la página de gracias.
  ctaIntermedioTexto: "Con un correo de empresa, el acceso se concede normalmente sin esperar a nadie.",

  publicoCierreTitulo: "Esto es solo la parte pública",
  publicoCierreTexto:
    "Aquí está el anuncio tal y como lo publica la fuente. Dentro, cada expediente " +
    "llega con su score de oportunidad, la baja de referencia de su segmento y quién " +
    "se lleva normalmente ese tipo de contrato.",

  pilaresTitulo: "Tres decisiones sobre un mismo mercado",
  capturaNota:
    "Las pantallas son las del producto. Los expedientes y las empresas que aparecen en ellas son datos de demostración.",
  pilares: [
    {
      titulo: "Dónde pujar",
      texto:
        "Los concursos abiertos, ordenados cada día por lo que encajan contigo, y al lado " +
        "de dónde sale la puntuación de cada uno. Los pesos son tuyos, y lo que descartas " +
        "no vuelve a aparecer.",
      captura: "radar",
      capturaEtiqueta: "Radar",
      capturaAlt:
        "Radar de TenderFlow: concursos abiertos ordenados por score, con banda, órgano, " +
        "tecnología, importe y plazo, y el panel de detalle con las seis dimensiones que " +
        "componen la puntuación.",
    },
    {
      titulo: "A qué precio",
      texto:
        "Cuánto se ha bajado en contratos parecidos y cuántos puntos de precio te daría " +
        "cada baja con la fórmula del pliego.",
      captura: "precio",
      capturaEtiqueta: "Ficha del expediente: precio",
      capturaAlt:
        "Baja esperada de un expediente, con su mediana y su intervalo, y la tabla de " +
        "puntos de precio que corresponden a bajas del 5 % al 25 %.",
    },
    {
      titulo: "Contra quién",
      texto:
        "Quién tiene hoy el contrato, quién se lleva los de ese tipo y con qué cuota, con " +
        "las uniones temporales resueltas.",
      captura: "rivales",
      capturaEtiqueta: "Ficha del expediente: competencia",
      capturaAlt:
        "Competencia de un expediente: el adjudicatario actual, y cinco empresas con sus " +
        "contratos ganados, su cuota y su baja mediana.",
    },
  ],

  // La enumeración está en `landing-familias.ts` (canon: config/keywords.py); los
  // CPV, en `CPV_PREFIXES_UNIVERSO`.
  familiasTitulo:
    "Se reconocen también en catalán, euskera y gallego. Los servicios TI, el software y las " +
    "telecomunicaciones (CPV 72, 48 y 32) entran aunque no nombren a ninguna.",

  franjaEnPlazo: "Concursos que todavía admiten ofertas",
  franjaExpedientes: "Anuncios publicados, contando los ya cerrados",
  franjaComunidades: "Comunidades autónomas con índice propio",
  franjaCpv: "Códigos CPV con volumen suficiente",
  franjaActualizado: "Último expediente incorporado",
  franjaNota:
    "Cifras de la parte pública, con hasta una hora de retraso. Solo cuentan los " +
    "expedientes con señal de tecnología. Entre los cerrados están los contratos menores " +
    "que Cataluña publica ya concluidos.",

  flujo: {
    h2: "Del pliego a la oferta, sin salir del expediente",
    parrafos: [
      "Los pliegos se leen a diario, y lo que todavía no está leído se dice. Desde ahí, cada concurso que decides trabajar tiene responsable, tareas y precio ofertado.",
    ],
    funciones: [
      {
        nombre: "Preguntas al pliego",
        texto:
          "Cada respuesta cita el fragmento de donde sale y, si consta, la página. Si no puede respaldarla, lo dice.",
      },
      {
        nombre: "Rectificaciones",
        texto: "Las cláusulas añadidas, quitadas y modificadas, con el antes y el después.",
      },
      {
        nombre: "Memoria técnica",
        texto:
          "Un documento de Word con un apartado por criterio, lo que el pliego pide en cada uno y el hueco para que lo redactes tú.",
      },
      {
        nombre: "Comité",
        texto:
          "Importe, plazo, requisitos, rivales y precio en una sola presentación, donde queda guardada la decisión y su motivo.",
      },
      {
        nombre: "Renovaciones",
        texto: "Los contratos que vencen, con su riesgo de cambio de proveedor.",
      },
      {
        nombre: "Alertas",
        texto: "Por palabra, CPV, importe y comunidad, con vista previa antes de guardarlas.",
      },
    ],
    enlaces: [{ texto: "Controles de acceso y tratamiento de datos", href: "/seguridad" }],
  },

  dato: {
    h2: "Cada número dice de dónde sale",
    parrafos: [
      "Solo entra el expediente con señal de tecnología, marcado con el motivo por el que entró. Comparar precios y rivales exige un mercado acotado: mezclado con obras o limpieza, no significa nada.",
      "El orden del día suma seis dimensiones, y cada expediente enseña qué aportó cada una y cuál no tenía dato. Cuando faltan adjudicaciones comparables, el producto responde que la muestra es insuficiente.",
      "Los datos son oficiales y se reutilizan al amparo de la Ley 37/2007. Lo que la fuente no publica queda vacío. Antes de presentar una oferta, consulta siempre el anuncio original.",
    ],
    enlaces: [
      { texto: "Qué entra en TenderFlow y qué queda fuera", href: "/cobertura" },
      { texto: "Cómo se calcula cada señal", href: "/metodologia" },
    ],
  },

  faqTitulo: "Preguntas frecuentes",
  // Solo lo que el cuerpo de la página no responde, y en menos de sesenta
  // palabras cada una. Las dos últimas son las que todo comprador pregunta: que
  // no haya precio publicado ni plazo comprometido no es motivo para omitirlas.
  faq: [
    {
      pregunta: "¿Me dice la probabilidad de ganar un concurso?",
      respuesta:
        "No, y es deliberado. Lo que hay es comportamiento histórico: cuánto se ha bajado en adjudicaciones comparables y con qué dispersión.",
    },
    {
      pregunta: "¿Puedo crearme una cuenta yo mismo?",
      respuesta:
        "Primero se pide el acceso, con el formulario de abajo. Cuando se concede te llega un enlace para crear la cuenta, y desde entonces entras con contraseña o con Google. Lo normal es que valga solo para esa dirección, no para toda tu empresa.",
    },
    {
      pregunta: "¿Qué pasa con mis datos y con lo que guardo dentro?",
      respuesta:
        "Los datos de mercado son comunes; tu perfil, tus reglas, tus favoritos y tus oportunidades quedan asociados a tu usuario y a tu organización. Puedes exportarlo todo y eliminar la cuenta desde tu propia pantalla de cuenta.",
    },
    {
      pregunta: "¿Cuánto cuesta?",
      respuesta:
        "No hay tarifa publicada, ni planes, ni pago en línea: pedir acceso no te cobra nada. Las condiciones se hablan contigo directamente.",
    },
    {
      pregunta: "¿Cuánto tarda la respuesta?",
      respuesta:
        "Con un correo de empresa, normalmente no hay que esperar a nadie: se comprueba el dominio y te llega el enlace. Con uno personal, como Gmail, la solicitud la revisa una persona y no hay plazo comprometido. Si tienes cerca una fecha de presentación, dilo en el mensaje.",
    },
  ],

  explorarTitulo: "Explora los concursos publicados",
  explorarTexto: "Los anuncios son públicos y no piden cuenta.",
  explorarCcaa: "Por comunidad autónoma",
  explorarCpv: "Por código CPV",

  cierreTitulo: "Compruébalo sobre tus propios concursos",
  cierreTexto: "Pide acceso y pruébalo con los expedientes que te interesan.",
  cierreNota: "Pídelo con tu correo de empresa. Con uno personal, la solicitud la revisa una persona y tarda más.",

  responsablePrefijo: "Responsable del sitio:",

  formEmail: "Email de trabajo",
  formEmpresa: "Empresa",
  formMensaje: "¿Qué quieres mirar? (opcional)",
  formConsentimiento: "Acepto que TenderFlow guarde estos datos para responder a esta solicitud de acceso, según el",
  formAvisoLegal: "aviso legal",
  formEnviar: "Enviar solicitud",
  formTrampa: "No rellenes este campo",
};
