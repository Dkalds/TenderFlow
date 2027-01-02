"""El texto fijo de los documentos administrativos del kit (CU-46).

Aquí está **todo** lo que dicen el DEUC, la declaración responsable, la oferta
económica y la solicitud de acceso al expediente que descarga el licitador, para
que se pueda revisar de una lectura.
Nada lo redacta un modelo (D33): son estas frases y los datos de la empresa.

Tres reglas:

* **Lo que declara la empresa no lo contestamos nosotros.** Los motivos de
  exclusión y cada declaración van con su casilla en blanco.
* **Lo que falta se marca** con ``[Completar: …]`` y se apunta en
  :attr:`Redaccion.huecos`, que es la lista que la pantalla enseña antes de
  descargar. El fichero y la pantalla no pueden discrepar: salen de lo mismo.
* **Lo que ayuda y no forma parte del documento** va en el estilo «Guía».

Fuentes, consultadas el 2026-12-27:

* **DEUC**: anexo 2 del Reglamento de Ejecución (UE) 2016/7, en español, DO L 3 de
  6.1.2016, pp. 22 a 34 (CELEX 32016R0007). En el Diario Oficial el formulario es
  una imagen: se transcribió de https://www.boe.es/doue/2016/003/L00016-00034.pdf
  y se copian sus partes, secciones, numeración y enunciados. No se copian sus
  notas al pie; sus recuadros de instrucciones van resumidos como guía.
* **Declaración responsable y oferta económica**: Ley 9/2017 (LCSP), artículos
  71, 75.2, 139.4, 140.1, 141.1 y 159.4.c, texto consolidado con la última
  actualización publicada el 21/11/2026,
  https://www.boe.es/buscar/act.php?id=BOE-A-2017-12902.
* **Solicitud de acceso al expediente**: LCSP, artículo 52, y Ley 39/2015, artículo
  53.1.a, textos consolidados consultados el 2027-01-02.

Quien cambie un título o un enunciado lo hace contra esas fuentes y pone la fecha.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from db.repositories.organization_capabilities import Certificacion, PerfilCapacidad
from services.docx_minimo import hueco, parrafo, tabla
from services.kit_presentacion import TipoPlantilla
from shared.dto import DatosLicitador, RecursoAdjudicacion
from shared.identidad_placsp import expediente_natural
from shared.numeric import formatear_euros

NOMBRE_PLANTILLA: dict[TipoPlantilla, str] = {
    "deuc": "Documento Europeo Único de Contratación (DEUC)",
    "declaracion_responsable": "Declaración responsable",
    "oferta_economica": "Oferta económica",
}
#: Los del kit y el escrito que se presenta después de perder: no lo pide ningún
#: pliego, así que no es una plantilla del kit.
TipoDocumento = Literal[TipoPlantilla, "acceso_expediente"]
NOMBRE_DOCUMENTO: dict[TipoDocumento, str] = {
    "deuc": NOMBRE_PLANTILLA["deuc"],
    "declaracion_responsable": NOMBRE_PLANTILLA["declaracion_responsable"],
    "oferta_economica": NOMBRE_PLANTILLA["oferta_economica"],
    "acceso_expediente": "Solicitud de acceso al expediente",
}

#: Dónde se arregla un hueco: en los datos de la organización, en su perfil de
#: capacidad, en su identidad fiscal, en la oportunidad o a mano en el documento.
LugarDelDato = Literal["organizacion", "capacidad", "identidad_fiscal", "oportunidad", "documento"]


class HuecoDocumento(BaseModel):
    """Un dato que sale marcado en el documento."""

    model_config = ConfigDict(extra="forbid")

    campo: str
    donde: LugarDelDato


@dataclass(frozen=True)
class DatosDocumento:
    """Lo que se sabe para rellenar. ``None`` es «falta», nunca un valor supuesto."""

    licitacion_id: str
    titulo: str
    organo: str | None
    #: «Lote 2 — Soporte»; ``None`` si la oportunidad es del expediente entero.
    lote: str | None
    #: Precio de la oferta, sin IVA.
    precio: Decimal | None
    iva_pct: Decimal | None
    razon_social: str | None
    nif: str | None
    licitador: DatosLicitador
    capacidad: PerfilCapacidad
    hoy: date
    #: Lo que el pliego exige, citado: «…» [pliego.pdf p. 12].
    solvencia_economica: list[str] = field(default_factory=list)
    solvencia_tecnica: list[str] = field(default_factory=list)
    certificaciones_exigidas: list[str] = field(default_factory=list)
    #: Solo para pedir el expediente: de qué recurso sale el derecho a verlo.
    recurso: RecursoAdjudicacion | None = None


@dataclass
class Redaccion:
    """El documento a medio componer, con los huecos que va dejando."""

    cuerpo: list[str] = field(default_factory=list)
    huecos: list[HuecoDocumento] = field(default_factory=list)

    def falta(self, campo: str, donde: LugarDelDato = "documento") -> str:
        """Apunta un hueco, una vez aunque salga varias, y devuelve su marca."""
        apunte = HuecoDocumento(campo=campo, donde=donde)
        if apunte not in self.huecos:
            self.huecos.append(apunte)
        return hueco(campo)

    def dato(self, valor: str | None, campo: str, donde: LugarDelDato = "documento") -> str:
        return valor or self.falta(campo, donde)

    def p(self, texto: str, estilo: str = "Normal") -> None:
        self.cuerpo.append(parrafo(texto, estilo))

    def guia(self, texto: str) -> None:
        self.p(texto, "Guia")

    def ficha(self, *filas: tuple[str, str]) -> None:
        """Tabla de pregunta y respuesta, como las del formulario."""
        self.cuerpo.append(tabla(filas, (4536, 4536)))


_SI_NO = "☐ Sí / ☐ No"
_AVISO = (
    "Lo que va en este formato es guía: bórralo antes de presentar. Lo resaltado en amarillo "
    "falta por completar. Si el pliego trae su propio modelo, usa el del pliego."
)
_AVISO_ACCESO = (
    "Lo que va en este formato es guía: bórralo antes de presentar. Lo resaltado en amarillo "
    "falta por completar. Preséntalo en el registro o la sede electrónica del órgano: Outvey no lo "
    "envía."
)
_AVISO_DEUC = (
    "Sigue el formulario normalizado del DEUC (anexo 2 del Reglamento de Ejecución (UE) 2016/7), "
    "sin sus notas al pie. Si el órgano pide el DEUC en su servicio electrónico o en XML, traslada "
    "allí estas respuestas."
)

# ── Enunciados del DEUC, por parte y sección ─────────────────────────────────

_EN_FORMATO_ELECTRONICO = (
    "Si la documentación pertinente está disponible en formato electrónico, sírvase indicar "
    "(dirección de la página web, autoridad u organismo expedidor, referencia exacta de la "
    "documentación):",
    "",
)
_AFIRMATIVO = ("En caso afirmativo, especifíquese:", "")
_AUTOCORRECCION = (
    ("En caso afirmativo, ¿ha adoptado el operador económico medidas autocorrectoras?", _SI_NO),
    ("Si lo ha hecho, descríbanse las medidas adoptadas:", ""),
)
_SOLO_SI_SE_EXIGE = (
    "Solo se rellena lo que exijan el anuncio o los pliegos: borra los puntos que no pidan."
)

#: Parte III, A: los motivos del artículo 57.1 de la Directiva 2014/24/UE. El
#: formulario los enumera y hace una sola pregunta por todos.
_CONDENAS = (
    "Participación en una organización delictiva",
    "Corrupción",
    "Fraude",
    "Delitos de terrorismo o delitos ligados a las actividades terroristas",
    "Blanqueo de capitales o financiación del terrorismo",
    "Trabajo infantil y otras formas de trata de seres humanos",
)
_III_A = (
    (
        "¿Ha sido el propio operador económico, o cualquier persona que sea miembro de su órgano "
        "de administración, de dirección o de supervisión o que tenga poderes de representación, "
        "decisión o control en él, objeto, por alguno de los motivos enumerados más arriba, de "
        "una condena en sentencia firme que se haya dictado, como máximo, en los cinco años "
        "anteriores o en la que se haya establecido directamente un período de exclusión que siga "
        "siendo aplicable?",
        _SI_NO,
    ),
    _EN_FORMATO_ELECTRONICO,
    (
        "En caso afirmativo, indíquese: a) Fecha de la condena, especificando de cuál de los "
        "puntos 1 a 6 se trata y las razones de la misma:",
        "",
    ),
    ("b) Identificación de la persona condenada:", ""),
    (
        "c) En la medida en que se establezca directamente en la condena: duración del período de "
        "exclusión y puntos de que se trate:",
        "",
    ),
    (
        "En caso de condena, ¿ha adoptado el operador económico medidas para demostrar su "
        "credibilidad pese a la existencia de un motivo pertinente de exclusión "
        "(«autocorrección»)?",
        _SI_NO,
    ),
    ("En caso afirmativo, descríbanse las medidas adoptadas:", ""),
)
_III_B = (
    "¿Ha cumplido el operador económico todas sus obligaciones relativas al pago de impuestos o "
    "de cotizaciones a la seguridad social, tanto en el país en el que está establecido como en "
    "el Estado miembro del poder adjudicador o la entidad adjudicadora, si no coincide con su "
    "país de establecimiento?",
    _SI_NO,
)
#: Pregunta, impuestos y cotizaciones sociales.
_III_B_EN_CASO_NEGATIVO = (
    ("En caso negativo, indíquese:", "Impuestos", "Cotizaciones sociales"),
    ("a) País o Estado miembro de que se trate", "", ""),
    ("b) ¿A cuánto asciende el importe en cuestión?", "", ""),
    (
        "c) ¿De qué manera ha quedado establecido ese incumplimiento? 1) A través de una "
        "resolución administrativa o judicial:",
        _SI_NO,
        _SI_NO,
    ),
    ("— ¿Es esta resolución firme y vinculante?", _SI_NO, _SI_NO),
    ("— Indíquese la fecha de la condena o resolución.", "", ""),
    (
        "— En caso de condena, y siempre que se establezca directamente en ella, duración del "
        "período de exclusión.",
        "",
        "",
    ),
    ("2) Por otros medios. Especifíquese.", "", ""),
    (
        "d) ¿Ha cumplido el operador económico sus obligaciones mediante pago o acuerdo vinculante "
        "con vistas al pago de los impuestos o las cotizaciones a la seguridad social que adeude, "
        "incluidos, en su caso, los intereses devengados o las multas impuestas? En caso "
        "afirmativo, especifíquese:",
        _SI_NO,
        _SI_NO,
    ),
)
_III_C = (
    (
        "Según su leal saber y entender, ¿ha incumplido el operador económico sus obligaciones en "
        "los ámbitos de la legislación laboral, social y medioambiental?",
        _SI_NO,
    ),
    (
        "En caso afirmativo, ¿ha adoptado el operador económico medidas para demostrar su "
        "credibilidad pese a la existencia de ese motivo de exclusión («autocorrección»)?",
        _SI_NO,
    ),
    ("Si lo ha hecho, descríbanse las medidas adoptadas:", ""),
    (
        "¿Se encuentra el operador económico en alguna de las siguientes situaciones? a) En "
        "quiebra; b) Sometido a un procedimiento de insolvencia o liquidación; c) Ha celebrado un "
        "convenio con sus acreedores; d) En cualquier situación análoga resultante de un "
        "procedimiento de la misma naturaleza vigente en las disposiciones legales y "
        "reglamentarias nacionales; e) Sus activos están siendo administrados por un liquidador o "
        "por un tribunal; f) Sus actividades empresariales han sido suspendidas",
        _SI_NO,
    ),
    _AFIRMATIVO,
    (
        "Indíquense los motivos por los cuales el operador es, no obstante, capaz de ejecutar el "
        "contrato, teniendo en cuenta las disposiciones y medidas nacionales aplicables en lo "
        "referente a la continuación de la actividad en tales circunstancias:",
        "",
    ),
    _EN_FORMATO_ELECTRONICO,
    ("¿Se ha declarado al operador económico culpable de una falta profesional grave?", _SI_NO),
    _AFIRMATIVO,
    *_AUTOCORRECCION,
    (
        "¿Ha celebrado el operador económico acuerdos con otros operadores económicos destinados a "
        "falsear la competencia?",
        _SI_NO,
    ),
    _AFIRMATIVO,
    *_AUTOCORRECCION,
    (
        "¿Tiene el operador económico conocimiento de algún conflicto de intereses debido a su "
        "participación en el procedimiento de contratación?",
        _SI_NO,
    ),
    _AFIRMATIVO,
    (
        "¿Ha asesorado el operador económico o alguna empresa relacionada con él al poder "
        "adjudicador o la entidad adjudicadora o ha intervenido de otra manera en la preparación "
        "del procedimiento de contratación?",
        _SI_NO,
    ),
    _AFIRMATIVO,
    (
        "¿Ha experimentado el operador económico la rescisión anticipada de un contrato público "
        "anterior, un contrato anterior con una entidad adjudicadora o un contrato de concesión "
        "anterior o la imposición de daños y perjuicios u otras sanciones comparables en relación "
        "con ese contrato anterior?",
        _SI_NO,
    ),
    _AFIRMATIVO,
    *_AUTOCORRECCION,
    (
        "¿Puede el operador económico confirmar que: a) no ha sido declarado culpable de falsedad "
        "grave al proporcionar la información exigida para verificar la inexistencia de motivos de "
        "exclusión o el cumplimiento de los criterios de selección, b) no ha ocultado tal "
        "información, c) ha podido presentar sin demora los documentos justificativos exigidos por "
        "el poder adjudicador o la entidad adjudicadora, y d) no ha intentado influir "
        "indebidamente en el proceso de toma de decisiones del poder adjudicador o la entidad "
        "adjudicadora, obtener información confidencial que pueda conferirle ventajas indebidas en "
        "el procedimiento de contratación, o proporcionar por negligencia información engañosa que "
        "pueda tener una influencia importante en las decisiones relativas a la exclusión, "
        "selección o adjudicación?",
        _SI_NO,
    ),
)
_III_D = (
    (
        "¿Son aplicables los motivos de exclusión puramente nacionales que se especifican en el "
        "anuncio pertinente o los pliegos de la contratación?",
        _SI_NO,
    ),
    (
        "Si la documentación exigida en el anuncio pertinente o los pliegos de la contratación está "
        "disponible en formato electrónico, sírvase indicar (dirección de la página web, autoridad "
        "u organismo expedidor, referencia exacta de la documentación):",
        "",
    ),
    (
        "En el caso de que sea aplicable cualquiera de los motivos de exclusión puramente "
        "nacionales, ¿ha adoptado el operador económico medidas autocorrectoras?",
        _SI_NO,
    ),
    ("Si lo ha hecho, descríbanse las medidas adoptadas:", ""),
)
_IV_A = (
    (
        "1) Figura inscrito en un registro profesional o mercantil en su Estado miembro de "
        "establecimiento:",
        "",
    ),
    _EN_FORMATO_ELECTRONICO,
    (
        "2) Cuando se trate de contratos de servicios: ¿Es preciso disponer de una autorización "
        "específica o estar afiliado a una determinada organización para poder prestar el servicio "
        "de que se trate en el país de establecimiento del operador económico?",
        _SI_NO,
    ),
    (
        "En caso afirmativo, especifíquese qué autorización o afiliación e indíquese si el "
        "operador económico cumple este requisito:",
        _SI_NO,
    ),
    _EN_FORMATO_ELECTRONICO,
)
_IV_B_1A = (
    "1a) Su volumen de negocios anual («general») durante el número de ejercicios exigido en el "
    "anuncio pertinente o los pliegos de la contratación es el siguiente:"
)
_IV_B_RESTO = (
    (
        "Y/o 1b) Su volumen de negocios anual medio durante el número de ejercicios exigido en el "
        "anuncio pertinente o los pliegos de la contratación es el siguiente:",
        "",
    ),
    _EN_FORMATO_ELECTRONICO,
    (
        "2a) Su volumen de negocios anual («específico») durante el número de ejercicios exigido "
        "en el ámbito de actividad cubierto por el contrato y que se especifica en el anuncio "
        "pertinente o los pliegos de la contratación es el siguiente:",
        "",
    ),
    (
        "Y/o 2b) Su volumen de negocios anual medio en el ámbito y durante el número de ejercicios "
        "exigidos en el anuncio pertinente o los pliegos de la contratación es el siguiente:",
        "",
    ),
    _EN_FORMATO_ELECTRONICO,
    (
        "3) Si no se dispone de la información sobre el volumen de negocios (general o específico) "
        "en relación con todo el período considerado, indíquese la fecha de creación de la empresa "
        "o de inicio de las actividades del operador económico:",
        "",
    ),
    (
        "4) En relación con las ratios financieras que se especifican en el anuncio pertinente o "
        "los pliegos de la contratación, el operador económico declara que el valor real de la(s) "
        "ratio(s) requerida(s) es el siguiente:",
        "",
    ),
    _EN_FORMATO_ELECTRONICO,
    (
        "5) El importe asegurado en el seguro de indemnización por riesgos profesionales del "
        "operador económico es el siguiente:",
        "",
    ),
    _EN_FORMATO_ELECTRONICO,
    (
        "6) En relación con los demás requisitos económicos o financieros que, en su caso, se "
        "especifiquen en el anuncio pertinente o los pliegos de la contratación, el operador "
        "económico declara que:",
        "",
    ),
    _EN_FORMATO_ELECTRONICO,
)
_IV_C_1A = (
    (
        "1a) Únicamente cuando se trate de contratos públicos de obras: Durante el período de "
        "referencia, el operador económico ha ejecutado las siguientes obras del tipo especificado "
        "(número de años y obras):",
        "",
    ),
    (
        "Si la documentación pertinente relativa a la ejecución y conclusión satisfactorias de las "
        "obras más importantes está disponible en formato electrónico, sírvase indicar (dirección "
        "de la página web, autoridad u organismo expedidor, referencia exacta de la "
        "documentación):",
        "",
    ),
)
_IV_C_1B = (
    "1b) Únicamente cuando se trate de contratos públicos de suministros o contratos públicos de "
    "servicios: Durante el período de referencia, el operador económico ha realizado las "
    "siguientes principales entregas del tipo especificado o prestado los siguientes principales "
    "servicios del tipo especificado (importes, fechas y destinatarios, públicos o privados):"
)
_IV_C_2 = (
    "2) Puede recurrir al personal técnico o los organismos técnicos siguientes, especialmente los "
    "responsables del control de la calidad:"
)
_IV_C_RESTO = (
    (
        "En el caso de los contratos públicos de obras, el operador económico podrá recurrir al "
        "personal técnico o los organismos técnicos siguientes para ejecutar la obra:",
        "",
    ),
    (
        "3) Emplea las siguientes instalaciones técnicas y medidas para garantizar la calidad y "
        "dispone de los siguientes medios de estudio e investigación:",
        "",
    ),
    (
        "4) Podrá aplicar los siguientes sistemas de gestión de la cadena de suministro y "
        "seguimiento durante la ejecución del contrato:",
        "",
    ),
    (
        "5) Cuando los productos o servicios que se vayan a suministrar sean complejos o, "
        "excepcionalmente, en el caso de productos o servicios que sean necesarios para un fin "
        "particular: ¿Autorizará el operador económico que se verifiquen su capacidad de "
        "producción o su capacidad técnica y, en su caso, los medios de estudio e investigación de "
        "que dispone, así como las medidas de control de la calidad que aplicará?",
        _SI_NO,
    ),
    (
        "6) Quienes a continuación se indican poseen los siguientes títulos de estudios y "
        "profesionales: a) el propio proveedor de servicios o contratista y/o (dependiendo de los "
        "requisitos fijados en el anuncio pertinente o los pliegos de la contratación)",
        "",
    ),
    ("b) su personal directivo:", ""),
    (
        "7) El operador económico podrá aplicar las siguientes medidas de gestión medioambiental "
        "al ejecutar el contrato:",
        "",
    ),
    (
        "8) La plantilla media anual del operador económico y el número de directivos durante los "
        "tres últimos años fueron los siguientes:",
        "",
    ),
    (
        "9) El operador económico dispondrá de la maquinaria, el material y el equipo técnico "
        "siguientes para ejecutar el contrato:",
        "",
    ),
    (
        "10) El operador económico tiene eventualmente el propósito de subcontratar la siguiente "
        "parte (es decir, porcentaje) del contrato:",
        "",
    ),
    (
        "11) Cuando se trate de contratos públicos de suministros: El operador económico "
        "facilitará las muestras, descripciones o fotografías requeridas de los productos que se "
        "deban suministrar, sin necesidad de adjuntar certificados de autenticidad.",
        _SI_NO,
    ),
    (
        "Cuando proceda, el operador económico declara asimismo que facilitará los certificados de "
        "autenticidad requeridos.",
        _SI_NO,
    ),
    _EN_FORMATO_ELECTRONICO,
    (
        "12) Cuando se trate de contratos públicos de suministros: ¿Puede el operador económico "
        "presentar los oportunos certificados expedidos por institutos o servicios oficiales "
        "encargados del control de calidad, de competencia reconocida, que acrediten la "
        "conformidad de los productos perfectamente detallada mediante referencias a las "
        "especificaciones o normas técnicas, conforme a lo previsto en el anuncio pertinente o los "
        "pliegos de la contratación?",
        _SI_NO,
    ),
    (
        "Si la respuesta es negativa, sírvase explicar por qué e indicar qué otros medios de "
        "prueba pueden aportarse.",
        "",
    ),
    _EN_FORMATO_ELECTRONICO,
)
_IV_D = (
    (
        "¿Podrá el operador económico presentar certificados expedidos por organismos "
        "independientes que acrediten que cumple las normas de aseguramiento de la calidad "
        "requeridas, en particular en materia de accesibilidad para personas con discapacidad?",
        _SI_NO,
    ),
    (
        "Si la respuesta es negativa, sírvase explicar por qué y especificar de qué otros medios "
        "de prueba sobre el sistema de aseguramiento de la calidad se dispone.",
        "",
    ),
    _EN_FORMATO_ELECTRONICO,
    (
        "¿Podrá el operador económico presentar certificados expedidos por organismos "
        "independientes que acrediten que aplica los sistemas o normas de gestión medioambiental "
        "requeridos?",
        _SI_NO,
    ),
    (
        "Si la respuesta es negativa, sírvase explicar por qué y especificar de qué otros medios "
        "de prueba sobre los sistemas o normas de gestión medioambiental se dispone.",
        "",
    ),
    _EN_FORMATO_ELECTRONICO,
)
_V = (
    (
        "Cumple los criterios o normas objetivos y no discriminatorios que se aplicarán para "
        "limitar el número de candidatos de la siguiente manera:",
        "",
    ),
    (
        "En el supuesto de que se requieran ciertos certificados u otros tipos de pruebas "
        "documentales, indíquese en relación con cada uno de ellos si el operador económico "
        "dispone de los documentos necesarios.",
        _SI_NO,
    ),
    (
        "Si algunos de estos certificados u otros tipos de pruebas documentales están disponibles "
        "en formato electrónico, sírvase indicar respecto de cada uno de ellos (dirección de la "
        "página web, autoridad u organismo expedidor, referencia exacta de la documentación):",
        "",
    ),
)

#: Declaración responsable. Cada una, con el precepto de la LCSP que la pide.
_DECLARACIONES = (
    # 140.1.a).1.º
    "La sociedad está válidamente constituida y, conforme a su objeto social, puede presentarse "
    "a la licitación.",
    # 140.1.a).1.º y 159.4.c)
    "Quien firma ostenta la debida representación para la presentación de la proposición y de esta "
    "declaración.",
    # 140.1.a).2.º y 159.4.c)
    "Cuenta con la correspondiente clasificación, en su caso, o cumple los requisitos de solvencia "
    "económica, financiera y técnica o profesional exigidos, en las condiciones que establece el "
    "pliego.",
    # 140.1.a).3.º
    "No está incursa en prohibición de contratar por sí misma ni por extensión como consecuencia "
    "de la aplicación del artículo 71.3 de la Ley 9/2017, de Contratos del Sector Público.",
    # 71.1.d), primer párrafo
    "Está al corriente en el cumplimiento de las obligaciones tributarias y de Seguridad Social "
    "impuestas por las disposiciones vigentes.",
    # 71.1.d): estas dos se acreditan precisamente con esta declaración
    "Si tiene 50 o más trabajadores: al menos el 2 por ciento de sus empleados son trabajadores "
    "con discapacidad, en los términos del artículo 71.1.d) de la Ley 9/2017.",
    "Si tiene 50 o más trabajadores: cuenta con un plan de igualdad conforme al artículo 45 de la "
    "Ley Orgánica 3/2007.",
    # 159.4.c)
    "Cuenta con las autorizaciones necesarias para ejercer la actividad.",
    # 159.4.c) y 75.2
    "Si recurre a las capacidades de otras entidades: existe el compromiso por escrito de dichas "
    "entidades a que se refiere el artículo 75.2 de la Ley 9/2017.",
    # 140.1.f)
    "Si es una empresa extranjera y el contrato va a ejecutarse en España: se somete a la "
    "jurisdicción de los juzgados y tribunales españoles de cualquier orden, para todas las "
    "incidencias que de modo directo o indirecto pudieran surgir del contrato, con renuncia, en su "
    "caso, al fuero jurisdiccional extranjero que pudiera corresponderle.",
)


def _centimos(importe: Decimal) -> Decimal:
    return importe.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _eur(importe: Decimal | float) -> str:
    return formatear_euros(importe, decimales=2)


def _decimal_corto(valor: Decimal | float) -> str:
    """«21», «5,5»: sin ceros de más."""
    return f"{Decimal(str(valor)).normalize():f}".replace(".", ",")


def _fecha(dia: date) -> str:
    return dia.strftime("%d/%m/%Y")


def _con_vigencia(certificacion: Certificacion) -> str:
    hasta = certificacion["vigente_hasta"]
    vigencia = f"vigente hasta el {_fecha(hasta)}" if hasta else "sin caducidad declarada"
    return f"{certificacion['nombre']} ({vigencia})"


def _de_tipo(datos: DatosDocumento, *tipos: str, ambito: str = "company") -> list[Certificacion]:
    """Las del perfil de ese tipo que no han caducado."""
    return [
        c
        for c in datos.capacidad["certificaciones"]
        if c["tipo"] in tipos
        and c["ambito"] == ambito
        and (c["vigente_hasta"] is None or c["vigente_hasta"] >= datos.hoy)
    ]


def _exige_el_pliego(doc: Redaccion, citas: list[str]) -> None:
    for cita in citas:
        doc.guia(f"El pliego dice: {cita}")


def _identidad(doc: Redaccion, datos: DatosDocumento) -> tuple[str, str]:
    return (
        doc.dato(datos.razon_social, "razón social", "identidad_fiscal"),
        doc.dato(datos.nif, "NIF", "identidad_fiscal"),
    )


def _firma(doc: Redaccion, datos: DatosDocumento) -> None:
    doc.p(f"En {doc.falta('lugar de la firma')}, a {doc.falta('fecha de la firma')}.")
    doc.p("Firma:")
    doc.p("")
    doc.p(doc.dato(datos.licitador.firmante_nombre, "nombre de quien firma", "organizacion"))
    doc.p(doc.dato(datos.licitador.firmante_cargo, "cargo de quien firma", "organizacion"))


def _encabezado(doc: Redaccion, plantilla: TipoDocumento, datos: DatosDocumento) -> None:
    doc.p(NOMBRE_DOCUMENTO[plantilla], "Title")
    doc.p(datos.titulo, "Subtitle")
    doc.guia(_AVISO_ACCESO if plantilla == "acceso_expediente" else _AVISO)


# ── DEUC ─────────────────────────────────────────────────────────────────────


def _deuc_parte_1(doc: Redaccion, datos: DatosDocumento) -> None:
    doc.p(
        "Parte I: Información sobre el procedimiento de contratación y el poder adjudicador o la "
        "entidad adjudicadora",
        "Heading1",
    )
    doc.ficha(
        (
            "Referencia del anuncio pertinente publicado en el Diario Oficial de la Unión Europea "
            "(DOUE S número, fecha, página y número del anuncio en el DO S) o, si su publicación "
            "no es obligatoria, otros datos que permitan identificar inequívocamente el "
            "procedimiento de contratación:",
            doc.falta("anuncio en el DOUE o, si no lo hay, el de la plataforma de contratación"),
        )
    )
    doc.p("Información sobre el procedimiento de contratación", "Heading2")
    doc.ficha(
        ("Identidad del contratante. Nombre:", doc.dato(datos.organo, "órgano de contratación")),
        ("Título o breve descripción de la contratación:", datos.titulo),
        (
            "Número de referencia del expediente asignado por el poder adjudicador o la entidad "
            "adjudicadora (en su caso):",
            datos.licitacion_id,
        ),
    )
    doc.guia(
        "Comprueba que el número de expediente es el del pliego: aquí va el de la fuente donde se "
        "publicó."
    )


def _deuc_parte_2(doc: Redaccion, datos: DatosDocumento) -> None:
    licitador = datos.licitador
    doc.p("Parte II: Información sobre el operador económico", "Heading1")

    doc.p("A: Información sobre el operador económico", "Heading2")
    razon_social, nif = _identidad(doc, datos)
    doc.ficha(
        ("Nombre:", razon_social),
        (
            "Número de IVA, en su caso. Si no se dispone de un número de IVA, indíquese, en su "
            "caso, cuando se exija, otro número de identificación nacional.",
            nif,
        ),
        ("Dirección postal:", doc.dato(licitador.domicilio, "domicilio", "organizacion")),
        (
            "Persona o personas de contacto:",
            doc.dato(licitador.persona_contacto, "persona de contacto", "organizacion"),
        ),
        ("Teléfono:", doc.dato(licitador.telefono, "teléfono", "organizacion")),
        ("Correo electrónico:", doc.dato(licitador.email, "correo electrónico", "organizacion")),
        ("Dirección internet (dirección de la página web) (en su caso):", ""),
    )
    pyme = (
        doc.falta("si es microempresa, pequeña o mediana empresa", "organizacion")
        if licitador.pyme is None
        else "☒ Sí / ☐ No"
        if licitador.pyme
        else "☐ Sí / ☒ No"
    )
    inscripciones = _de_tipo(datos, "rolece", "clasificacion_empresarial")
    doc.ficha(
        (
            "¿Es el operador económico una microempresa, una pequeña o una mediana empresa?",
            pyme,
        ),
        (
            "Únicamente en caso de contratación reservada: el operador económico ¿es un taller "
            "protegido o una empresa social o prevé que el contrato se ejecute en el marco de "
            "programas de empleo protegido?",
            _SI_NO,
        ),
        (
            "Si la respuesta es afirmativa, ¿cuál es el correspondiente porcentaje de trabajadores "
            "discapacitados o desfavorecidos?",
            "",
        ),
        (
            "En caso necesario, especifíquese a qué categoría o categorías pertenecen los "
            "trabajadores discapacitados o desfavorecidos de que se trate.",
            "",
        ),
        (
            "En su caso, ¿figura el operador económico inscrito en una lista oficial de "
            "operadores económicos autorizados o tiene un certificado equivalente (por ejemplo, "
            "en el marco de un sistema nacional de (pre)clasificación)?",
            f"{'☒' if inscripciones else '☐'} Sí / ☐ No / ☐ No procede",
        ),
        (
            "En caso afirmativo: a) Indíquense el nombre de la lista o certificado y el número de "
            "inscripción o certificación pertinente:",
            f"{'; '.join(_con_vigencia(c) for c in inscripciones)}. "
            f"{doc.falta('número de inscripción en la lista oficial')}"
            if inscripciones
            else "",
        ),
        (
            "b) Si el certificado de inscripción o la certificación están disponibles en formato "
            "electrónico, sírvase indicar (dirección de la página web, autoridad u organismo "
            "expedidor, referencia exacta de la documentación):",
            "",
        ),
        (
            "c) Indíquense las referencias en las que se basa la inscripción o certificación y, en "
            "su caso, la clasificación obtenida en la lista oficial:",
            "",
        ),
        (
            "d) ¿Abarca la inscripción o certificación todos los criterios de selección exigidos? "
            "En caso negativo, sírvase consignar, además, la información que falte en la parte IV, "
            "secciones A, B, C o D, según proceda.",
            _SI_NO,
        ),
        (
            "ÚNICAMENTE cuando así lo exijan el anuncio pertinente o los pliegos de la "
            "contratación: e) ¿Podrá el operador económico presentar un certificado con respecto "
            "al pago de las cotizaciones a la seguridad social y los impuestos o facilitar "
            "información que permita al poder adjudicador o la entidad adjudicadora obtenerlo "
            "directamente a través de una base de datos nacional de cualquier Estado miembro que "
            "pueda consultarse gratuitamente?",
            _SI_NO,
        ),
        _EN_FORMATO_ELECTRONICO,
        (
            "Forma de participación: ¿Está participando el operador económico en el procedimiento "
            "de contratación junto con otros?",
            _SI_NO,
        ),
        (
            "En caso afirmativo: a) Indíquese la función del operador económico dentro del grupo "
            "(responsable principal, responsable de cometidos específicos, etc.):",
            "",
        ),
        (
            "b) Identifíquese a los demás operadores económicos que participan en el procedimiento "
            "de contratación conjuntamente:",
            "",
        ),
        ("c) En su caso, nombre del grupo participante:", ""),
        (
            "Lotes: En su caso, indicación del lote o lotes respecto a los cuales el operador "
            "económico desee presentar una oferta:",
            datos.lote or doc.falta("lotes a los que te presentas, o «no procede»"),
        ),
    )
    doc.guia("Si participas con otros, cada uno presenta su propio DEUC.")

    doc.p("B: Información sobre los representantes del operador económico", "Heading2")
    contacto = "dirección, teléfono y correo de quien representa a la empresa"
    doc.ficha(
        (
            "Nombre y apellidos;",
            doc.dato(licitador.firmante_nombre, "nombre de quien firma", "organizacion"),
        ),
        ("junto con la fecha y lugar de nacimiento, si procede:", ""),
        (
            "Cargo/Capacidad en la que actúa:",
            doc.dato(licitador.firmante_cargo, "cargo de quien firma", "organizacion"),
        ),
        ("Dirección postal:", doc.falta(contacto)),
        ("Teléfono:", doc.falta(contacto)),
        ("Correo electrónico:", doc.falta(contacto)),
        (
            "En caso necesario, facilítese información detallada sobre la representación (sus "
            "formas, alcance, finalidad…).",
            "",
        ),
    )

    doc.p("C: Información sobre el recurso a la capacidad de otras entidades", "Heading2")
    doc.ficha(
        (
            "¿Se basa el operador económico en la capacidad de otras entidades para satisfacer los "
            "criterios de selección contemplados en la parte IV y los criterios y normas (en su "
            "caso) contemplados en la parte V, más abajo?",
            _SI_NO,
        )
    )
    doc.guia(
        "Si contestas que sí, cada una de esas entidades cumplimenta y firma su propio DEUC, con "
        "las secciones A y B de esta parte y la parte III."
    )

    doc.p(
        "D: Información relativa a los subcontratistas en cuya capacidad no se basa el operador "
        "económico",
        "Heading2",
    )
    doc.guia("Solo se cumplimenta si el órgano exige expresamente esta información.")
    doc.ficha(
        (
            "¿Tiene el operador económico la intención de subcontratar alguna parte del contrato "
            "a terceros?",
            _SI_NO,
        ),
        (
            "En caso afirmativo y en la medida en que se conozca este dato, enumérense los "
            "subcontratistas previstos:",
            "",
        ),
    )
    doc.p(doc.falta("casillas de la parte II que siguen sin marcar"))


def _deuc_parte_3(doc: Redaccion, datos: DatosDocumento) -> None:
    doc.p("Parte III: Motivos de exclusión", "Heading1")
    doc.p(doc.falta("respuestas de la parte III, motivos de exclusión"))
    doc.guia("Las contesta la empresa bajo su responsabilidad: salen todas sin marcar.")
    doc.p("A: Motivos referidos a condenas penales", "Heading2")
    doc.p(
        "El artículo 57, apartado 1, de la Directiva 2014/24/UE establece los siguientes motivos "
        "de exclusión:"
    )
    for numero, motivo in enumerate(_CONDENAS, 1):
        doc.p(f"{numero}. {motivo}")
    doc.ficha(*_III_A)
    doc.p(
        "B: Motivos referidos al pago de impuestos o de cotizaciones a la seguridad social",
        "Heading2",
    )
    doc.ficha(_III_B)
    doc.cuerpo.append(tabla(_III_B_EN_CASO_NEGATIVO, (4536, 2268, 2268)))
    doc.ficha(
        (
            "Si la documentación pertinente relativa al pago de impuestos o de cotizaciones "
            "sociales está disponible en formato electrónico, sírvase indicar (dirección de la "
            "página web, autoridad u organismo expedidor, referencia exacta de la documentación):",
            "",
        )
    )
    al_corriente = _de_tipo(datos, "corriente_aeat", "corriente_seguridad_social")
    if al_corriente:
        doc.guia(
            "En el perfil de tu organización constan: "
            f"{'; '.join(_con_vigencia(c) for c in al_corriente)}."
        )
    doc.p(
        "C: Motivos referidos a la insolvencia, los conflictos de intereses o la falta profesional",
        "Heading2",
    )
    doc.ficha(*_III_C)
    doc.p(
        "D: Otros motivos de exclusión que pueden estar previstos en la legislación nacional del "
        "Estado miembro del poder adjudicador o de la entidad adjudicadora",
        "Heading2",
    )
    doc.ficha(*_III_D)


def _deuc_parte_4(doc: Redaccion, datos: DatosDocumento) -> None:
    capacidad = datos.capacidad
    doc.p("Parte IV: Criterios de selección", "Heading1")
    # Alfa escrita por su nombre: la letra suelta se confunde con una «a» al leer el código.
    alfa = "\N{GREEK SMALL LETTER ALPHA}"
    doc.p(
        f"En relación con los criterios de selección (sección {alfa} o secciones A a D de la "
        "presente parte), el operador económico declara que:"
    )
    doc.p(f"{alfa}: Indicación global relativa a todos los criterios de selección", "Heading2")
    doc.guia(
        "Si el anuncio o los pliegos permiten limitarse a esta casilla, basta con ella y se borran "
        "las secciones A a D."
    )
    doc.ficha(("Cumple los criterios de selección requeridos:", _SI_NO))
    doc.p(doc.falta("respuestas de la parte IV, criterios de selección"))

    doc.p("A: Idoneidad", "Heading2")
    doc.guia(_SOLO_SI_SE_EXIGE)
    doc.ficha(*_IV_A)

    doc.p("B: Solvencia económica y financiera", "Heading2")
    doc.guia(_SOLO_SI_SE_EXIGE)
    _exige_el_pliego(doc, datos.solvencia_economica)
    facturacion = [
        (f"Ejercicio {f['ejercicio']}", _eur(f["importe_eur"]))
        for f in capacidad["facturacion"]
        if f["importe_eur"] is not None
    ]
    doc.p(_IV_B_1A)
    if facturacion:
        doc.ficha(*facturacion)
        doc.guia("Sale del perfil de tu organización: deja solo los ejercicios que pida el pliego.")
    else:
        doc.p(doc.falta("volumen de negocios por ejercicio", "capacidad"))
    doc.ficha(*_IV_B_RESTO)

    doc.p("C: Capacidad técnica y profesional", "Heading2")
    doc.guia(_SOLO_SI_SE_EXIGE)
    _exige_el_pliego(doc, datos.solvencia_tecnica)
    doc.ficha(*_IV_C_1A)
    doc.p(_IV_C_1B)
    if capacidad["referencias"]:
        doc.cuerpo.append(
            tabla(
                [
                    ("Descripción", "Importes", "Fechas", "Destinatarios"),
                    *(
                        (
                            doc.falta("descripción de cada servicio o suministro"),
                            _eur(r["importe_eur"])
                            if r["importe_eur"] is not None
                            else doc.falta("importe de las referencias sin él", "capacidad"),
                            str(r["anio"]),
                            r["organo"],
                        )
                        for r in capacidad["referencias"]
                    ),
                ],
                (3072, 1900, 1000, 3100),
            )
        )
        doc.guia("Comprueba si el importe de cada referencia lleva IVA: el perfil no lo dice.")
    else:
        doc.p(doc.falta("principales servicios o suministros realizados", "capacidad"))
    equipo = [
        f"{p['rol']}: {p['cantidad']} ({_decimal_corto(p['anios'])} años de experiencia)"
        if p["anios"]
        else f"{p['rol']}: {p['cantidad']}"
        for p in capacidad["perfiles_equipo"]
    ]
    equipo += [_con_vigencia(c) for c in _de_tipo(datos, "certificacion_tecnica", ambito="team")]
    doc.ficha((_IV_C_2, "; ".join(equipo)), *_IV_C_RESTO)

    doc.p(
        "D: Sistemas de aseguramiento de la calidad y normas de gestión medioambiental", "Heading2"
    )
    doc.guia(_SOLO_SI_SE_EXIGE)
    _exige_el_pliego(doc, datos.certificaciones_exigidas)
    doc.ficha(*_IV_D)
    certificados = _de_tipo(datos, "certificacion_tecnica")
    if certificados:
        # No es del formulario: son los certificados con los que se contesta a lo anterior.
        doc.ficha(*(("Certificado", _con_vigencia(c)) for c in certificados))
    else:
        doc.p(doc.falta("certificados de calidad y medio ambiente, o «no procede»", "capacidad"))
    caducadas = [
        f"{c['nombre']} (hasta el {_fecha(c['vigente_hasta'])})"
        for c in capacidad["certificaciones"]
        if c["vigente_hasta"] is not None and c["vigente_hasta"] < datos.hoy
    ]
    if caducadas:
        doc.guia(f"Caducados en tu perfil, no se han incluido: {'; '.join(caducadas)}.")


def _deuc_parte_5(doc: Redaccion) -> None:
    doc.p("Parte V: Reducción del número de candidatos cualificados", "Heading1")
    doc.guia(
        "Solo en los procedimientos restringidos, los de licitación con negociación, los de "
        "diálogo competitivo y las asociaciones para la innovación. En los demás, bórrala."
    )
    doc.p("El operador económico declara que:")
    doc.ficha(*_V)


def _deuc_parte_6(doc: Redaccion, datos: DatosDocumento) -> None:
    doc.p("Parte VI: Declaraciones finales", "Heading1")
    doc.p(
        "El/los abajo firmante(s) declara(n) formalmente que la información comunicada en las "
        "partes II \N{EN DASH} V es exacta y veraz y ha sido facilitada con pleno conocimiento de "
        "las consecuencias de una falsa declaración de carácter grave."
    )
    doc.p(
        "El/los abajo firmante(s) declara(n) formalmente que podrá(n) aportar los certificados y "
        "otros tipos de pruebas documentales contemplados sin tardanza, cuando se le(s) soliciten, "
        "salvo en caso de que:"
    )
    doc.p(
        "a) el poder adjudicador o la entidad adjudicadora tengan la posibilidad de obtener los "
        "documentos justificativos de que se trate directamente, accediendo a una base de datos "
        "nacional de cualquier Estado miembro que pueda consultarse de forma gratuita, o"
    )
    doc.p(
        "b) a partir del 18 de octubre de 2018 a más tardar, el poder adjudicador o la entidad "
        "adjudicadora ya posean los documentos en cuestión."
    )
    doc.p(
        "El/los abajo firmante(s) formalmente consiente(n) en que "
        f"{doc.dato(datos.organo, 'órgano de contratación')} tenga acceso a los documentos "
        "justificativos de la información que se ha facilitado en "
        f"{doc.falta('partes del DEUC a cuyos justificantes das acceso')} del presente Documento "
        f"Europeo Único de Contratación, a efectos de «{datos.titulo}» (expediente "
        f"{datos.licitacion_id})."
    )
    _firma(doc, datos)


def _deuc(doc: Redaccion, datos: DatosDocumento) -> None:
    doc.guia(_AVISO_DEUC)
    _deuc_parte_1(doc, datos)
    _deuc_parte_2(doc, datos)
    _deuc_parte_3(doc, datos)
    _deuc_parte_4(doc, datos)
    _deuc_parte_5(doc)
    _deuc_parte_6(doc, datos)


# ── Declaración responsable y oferta económica ───────────────────────────────


def _comparecencia(doc: Redaccion, datos: DatosDocumento) -> str:
    """Quién firma, por quién y para qué contrato."""
    licitador = datos.licitador
    razon_social, nif = _identidad(doc, datos)
    contrato = f"«{datos.titulo}», expediente {expediente_natural(datos.licitacion_id)}"
    if datos.lote:
        contrato += f", {datos.lote}"
    return (
        f"{doc.dato(licitador.firmante_nombre, 'nombre de quien firma', 'organizacion')}, con DNI "
        f"{doc.falta('DNI de quien firma')}, como "
        f"{doc.dato(licitador.firmante_cargo, 'cargo de quien firma', 'organizacion')} de "
        f"{razon_social}, con NIF {nif} y domicilio en "
        f"{doc.dato(licitador.domicilio, 'domicilio', 'organizacion')}, en relación con el "
        f"contrato {contrato}, convocado por {doc.dato(datos.organo, 'órgano de contratación')},"
    )


def _declaracion_responsable(doc: Redaccion, datos: DatosDocumento) -> None:
    doc.guia(
        "El modelo lo fija el pliego (artículo 141.1 de la Ley 9/2017): en el procedimiento "
        "abierto es el DEUC, y en el abierto simplificado, el que venga como anexo (artículo "
        "159.4.c). Este recoge lo que piden los artículos 71.1.d, 140.1 y 159.4.c."
    )
    doc.p(_comparecencia(doc, datos))
    doc.p("DECLARA BAJO SU RESPONSABILIDAD que la empresa a la que representa:", "Heading2")
    for declaracion in _DECLARACIONES:
        doc.p(f"☐ {declaracion}")
    doc.p(doc.falta("marca las declaraciones que correspondan"))
    doc.guia(
        "Quien firma marca cada declaración; borra las que no pida el pliego o no sean tu caso. En "
        "una unión temporal, cada empresa presenta la suya, más el compromiso de constituirla. Si "
        "recurres a la solvencia de otra empresa, ella también presenta la suya."
    )
    doc.p(
        "Dirección de correo electrónico que se designa para las notificaciones: "
        f"{doc.dato(datos.licitador.email, 'correo electrónico', 'organizacion')}."
    )
    _firma(doc, datos)


def _oferta_economica(doc: Redaccion, datos: DatosDocumento) -> None:
    doc.guia(
        "Si hay más de un sobre, va solo en el de la oferta económica: adelantar el precio en otro "
        "puede dejar fuera la oferta."
    )
    doc.p(_comparecencia(doc, datos))
    doc.p(
        "SE COMPROMETE a ejecutar el contrato con sujeción a los pliegos que lo rigen, por el "
        "precio siguiente:",
        "Heading2",
    )
    precio, tipo = datos.precio, datos.iva_pct
    iva = _centimos(precio * tipo / 100) if precio is not None and tipo is not None else None
    # Con el tipo puesto, la cuota y el total salen solos al guardar el precio.
    calculo: LugarDelDato = "documento" if tipo is None else "oportunidad"
    doc.ficha(
        (
            "Precio, IVA excluido",
            _eur(precio)
            if precio is not None
            else doc.falta("precio de la oferta, sin IVA", "oportunidad"),
        ),
        (
            "Tipo de IVA",
            f"{_decimal_corto(tipo)} %" if tipo is not None else doc.falta("tipo de IVA"),
        ),
        # Como partida independiente: artículo 139.4 de la LCSP.
        (
            "Importe del IVA, como partida independiente",
            _eur(iva) if iva is not None else doc.falta("importe del IVA", calculo),
        ),
        (
            "Precio total, IVA incluido",
            _eur(precio + iva)
            if precio is not None and iva is not None
            else doc.falta("precio total, IVA incluido", calculo),
        ),
    )
    doc.guia(
        "Si el pliego pide el importe en letra, precios unitarios u otros criterios con fórmula, "
        "añádelos aquí con su mismo desglose."
    )
    _firma(doc, datos)


_LCSP_52 = "artículo 52 de la Ley 9/2017, de 8 de noviembre, de Contratos del Sector Público"
_LPAC_53 = (
    "artículo 53.1.a de la Ley 39/2015, de 1 de octubre, del Procedimiento Administrativo Común de "
    "las Administraciones Públicas"
)


def _acceso_expediente(doc: Redaccion, datos: DatosDocumento) -> None:
    """Pedir ver el expediente antes de decidir si se recurre la adjudicación."""
    recurso = datos.recurso
    especial = recurso is not None and recurso.clase == "especial"
    # Sin saber si cabe el recurso especial, se pide por las dos vías.
    solo_interesado = recurso is not None and recurso.clase in ("ordinario", "foral")
    fecha = (
        _fecha(recurso.notificada_el)
        if recurso is not None and recurso.notificada_el is not None
        else doc.falta("fecha de la notificación de la adjudicación", "oportunidad")
    )
    doc.p(f"A: {doc.dato(datos.organo, 'órgano de contratación')}")
    doc.p(_comparecencia(doc, datos))
    doc.p("EXPONE", "Heading2")
    doc.p("Que la empresa a la que representa presentó oferta en este procedimiento.")
    doc.p(f"Que el {fecha} se le notificó la adjudicación del contrato a otra empresa.")
    doc.p(
        "Que necesita examinar el expediente para valorar si interpone "
        + ("el recurso especial en materia de contratación." if especial else "recurso.")
    )
    doc.p("SOLICITA", "Heading2")
    base = _LPAC_53 if solo_interesado else _LCSP_52
    if not solo_interesado and not especial:
        base += f", y del {_LPAC_53}"
    plazo = (
        "" if solo_interesado else ", en los cinco días hábiles siguientes a recibir esta solicitud"
    )
    doc.p(
        f"Al amparo del {base}, que se le dé acceso al expediente de contratación{plazo}, y copia "
        "de los documentos que contiene, en particular:"
    )
    for documento in _DEL_EXPEDIENTE:
        doc.p(f"- {documento}")
    doc.p(
        "Dirección de correo electrónico para responder a esta solicitud: "
        f"{doc.dato(datos.licitador.email, 'correo electrónico', 'organizacion')}."
    )
    doc.guia(
        "Borra los documentos que no te interesen. El órgano puede no enseñarte lo que otra empresa "
        "haya declarado confidencial. Pedir el expediente no para el plazo para recurrir: "
        "preséntalo cuanto antes."
    )
    _firma(doc, datos)


#: Lo que hace falta para saber por qué no se ganó.
_DEL_EXPEDIENTE = (
    "Las actas de la mesa de contratación.",
    "Los informes de valoración de las ofertas, con las puntuaciones de cada criterio.",
    "La oferta de la empresa adjudicataria, salvo lo que haya declarado confidencial.",
    "La justificación de las ofertas anormalmente bajas y su informe, si los hubo.",
    "La resolución de adjudicación.",
)


def redactar(plantilla: TipoDocumento, datos: DatosDocumento) -> Redaccion:
    """El documento con sus huecos marcados y la lista de lo que falta."""
    doc = Redaccion()
    _encabezado(doc, plantilla, datos)
    if plantilla == "deuc":
        _deuc(doc, datos)
    elif plantilla == "declaracion_responsable":
        _declaracion_responsable(doc, datos)
    elif plantilla == "acceso_expediente":
        _acceso_expediente(doc, datos)
    else:
        _oferta_economica(doc, datos)
    return doc
