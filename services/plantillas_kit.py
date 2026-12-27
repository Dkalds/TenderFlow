"""El texto fijo de los documentos administrativos del kit (CU-46).

Aquí está **todo** lo que dicen el DEUC, la declaración responsable y la oferta
económica que descarga el licitador, para que se pueda revisar de una lectura.
Nada lo redacta un modelo (D33): son estas frases y los datos de la empresa.

Tres reglas:

* **Lo que declara la empresa no lo contestamos nosotros.** Los motivos de
  exclusión y cada declaración van con su casilla en blanco.
* **Lo que falta se marca** con ``[Completar: …]`` y se apunta en
  :attr:`Redaccion.huecos`, que es la lista que la pantalla enseña antes de
  descargar. El fichero y la pantalla no pueden discrepar: salen de lo mismo.
* **Lo que ayuda y no forma parte del documento** va en el estilo «Guía».

La estructura del DEUC es la del formulario normalizado del Reglamento de
Ejecución (UE) 2016/7. La parte V (reducción del número de candidatos) queda
fuera y el documento lo dice.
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
from shared.dto import DatosLicitador

__all__ = [
    "NOMBRE_PLANTILLA",
    "DatosDocumento",
    "HuecoDocumento",
    "LugarDelDato",
    "Redaccion",
    "redactar",
]

NOMBRE_PLANTILLA: dict[TipoPlantilla, str] = {
    "deuc": "Documento Europeo Único de Contratación (DEUC)",
    "declaracion_responsable": "Declaración responsable",
    "oferta_economica": "Oferta económica",
}

#: Dónde se arregla un hueco: en los datos de la organización, en su identidad
#: fiscal, en la oportunidad o a mano en el propio documento.
LugarDelDato = Literal["organizacion", "identidad_fiscal", "oportunidad", "documento"]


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
_AVISO_DEUC = (
    "Sigue la estructura del formulario normalizado del DEUC (Reglamento de Ejecución (UE) "
    "2016/7). Contrástalo con el que facilite el órgano: si lo pide en su servicio electrónico o "
    "en XML, traslada allí estas respuestas."
)

#: Parte III, A: los seis motivos referidos a condenas penales.
_CONDENAS = (
    "Participación en una organización delictiva",
    "Corrupción",
    "Fraude",
    "Delitos de terrorismo o delitos ligados a las actividades terroristas",
    "Blanqueo de capitales o financiación del terrorismo",
    "Trabajo infantil y otras formas de trata de seres humanos",
)
#: Parte III, B.
_OBLIGACIONES = (
    "¿Ha cumplido el operador económico todas sus obligaciones relativas al pago de impuestos, "
    "en el país en el que está establecido y en el Estado miembro del poder adjudicador?",
    "¿Ha cumplido el operador económico todas sus obligaciones relativas al pago de "
    "cotizaciones a la seguridad social, en el país en el que está establecido y en el Estado "
    "miembro del poder adjudicador?",
)
#: Parte III, C.
_INSOLVENCIA_Y_CONDUCTA = (
    "¿Ha incumplido sus obligaciones en los ámbitos de la legislación medioambiental, social y "
    "laboral?",
    "¿Se encuentra en quiebra, en un procedimiento de insolvencia o liquidación, en concurso de "
    "acreedores o en otra situación análoga?",
    "¿Se ha declarado culpable de una falta profesional grave?",
    "¿Ha celebrado acuerdos con otros operadores económicos destinados a falsear la competencia?",
    "¿Tiene conocimiento de algún conflicto de intereses debido a su participación en el "
    "procedimiento de contratación?",
    "¿Ha asesorado al poder adjudicador, él o una empresa relacionada con él, o ha intervenido "
    "de otra manera en la preparación del procedimiento de contratación?",
    "¿Ha sufrido la resolución anticipada de un contrato público anterior, o la imposición de "
    "daños y perjuicios u otras sanciones comparables en relación con él?",
    "¿Puede confirmar que no ha sido declarado culpable de falsedad grave al proporcionar la "
    "información exigida, que no la ha ocultado, que puede presentar sin demora los documentos "
    "que se le pidan y que no ha tratado de influir indebidamente en el procedimiento?",
)
#: Declaración responsable: el contenido del artículo 140.1 de la LCSP.
_DECLARACIONES = (
    "La sociedad está válidamente constituida y, conforme a su objeto social, puede presentarse "
    "a la licitación.",
    "Quien firma tiene la debida representación para presentar la proposición y esta declaración.",
    "Cuenta con la clasificación correspondiente, en su caso, o cumple los requisitos de "
    "solvencia económica, financiera y técnica o profesional que exige el pliego.",
    "No está incursa en prohibición de contratar, por sí misma ni por extensión, conforme al "
    "artículo 71 de la Ley 9/2017, de Contratos del Sector Público.",
    "Está al corriente de sus obligaciones tributarias y con la Seguridad Social.",
    "Se somete, si es una empresa extranjera, a la jurisdicción de los juzgados y tribunales "
    "españoles para las incidencias que surjan del contrato.",
)


def _centimos(importe: Decimal) -> Decimal:
    return importe.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _eur(importe: Decimal | float) -> str:
    return f"{importe:,.2f} €".translate(str.maketrans(",.", ".,"))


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


def _encabezado(doc: Redaccion, plantilla: TipoPlantilla, datos: DatosDocumento) -> None:
    doc.p(NOMBRE_PLANTILLA[plantilla], "Title")
    doc.p(datos.titulo, "Subtitle")
    doc.guia(_AVISO)


# ── DEUC ─────────────────────────────────────────────────────────────────────


def _deuc_parte_1(doc: Redaccion, datos: DatosDocumento) -> None:
    doc.p("Parte I: Información sobre el procedimiento de contratación", "Heading1")
    doc.ficha(
        ("Identidad del contratante", doc.dato(datos.organo, "órgano de contratación")),
        ("Título o breve descripción de la contratación", datos.titulo),
        ("Número de referencia del expediente", datos.licitacion_id),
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
        ("Nombre", razon_social),
        ("NIF o número de IVA", nif),
        ("Dirección postal", doc.dato(licitador.domicilio, "domicilio", "organizacion")),
        (
            "Persona o personas de contacto",
            doc.dato(licitador.persona_contacto, "persona de contacto", "organizacion"),
        ),
        ("Teléfono", doc.dato(licitador.telefono, "teléfono", "organizacion")),
        ("Correo electrónico", doc.dato(licitador.email, "correo electrónico", "organizacion")),
        ("Dirección de internet (en su caso)", ""),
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
            "Únicamente en caso de contratación reservada: ¿es el operador económico un taller "
            "protegido o una empresa social, o va a ejecutar el contrato en el marco de "
            "programas de empleo protegido?",
            _SI_NO,
        ),
        (
            "En su caso, ¿figura el operador económico inscrito en una lista oficial de "
            "operadores económicos autorizados o tiene un certificado equivalente?",
            f"☒ Sí: {'; '.join(_con_vigencia(c) for c in inscripciones)}"
            if inscripciones
            else _SI_NO,
        ),
        (
            "¿Está participando el operador económico en el procedimiento de contratación junto "
            "con otros?",
            _SI_NO,
        ),
        (
            "Lotes: en su caso, indicación del lote o los lotes a los que se desea presentar "
            "una oferta",
            datos.lote or doc.falta("lotes a los que te presentas, o «no procede»"),
        ),
    )

    doc.p("B: Información sobre los representantes del operador económico", "Heading2")
    doc.ficha(
        (
            "Nombre y apellidos",
            doc.dato(licitador.firmante_nombre, "nombre de quien firma", "organizacion"),
        ),
        ("DNI", doc.falta("DNI de quien firma")),
        (
            "Cargo o capacidad en la que actúa",
            doc.dato(licitador.firmante_cargo, "cargo de quien firma", "organizacion"),
        ),
        ("Forma, alcance y finalidad de la representación, si hace falta detallarlos", ""),
    )

    doc.p("C: Información sobre el recurso a la capacidad de otras entidades", "Heading2")
    doc.ficha(
        (
            "¿Se basa el operador económico en la capacidad de otras entidades para satisfacer "
            "los criterios de selección de la parte IV?",
            _SI_NO,
        )
    )
    doc.guia("Si contestas que sí, cada una de esas entidades presenta su propio DEUC.")

    doc.p(
        "D: Información relativa a los subcontratistas en cuya capacidad no se basa el operador "
        "económico",
        "Heading2",
    )
    doc.ficha(
        (
            "¿Tiene el operador económico la intención de subcontratar alguna parte del contrato "
            "a terceros? En caso afirmativo, enuméralos en la medida en que se conozcan.",
            _SI_NO,
        )
    )
    doc.p(doc.falta("casillas de la parte II que siguen sin marcar"))


def _deuc_parte_3(doc: Redaccion, datos: DatosDocumento) -> None:
    doc.p("Parte III: Motivos de exclusión", "Heading1")
    doc.p(doc.falta("respuestas de la parte III, motivos de exclusión"))
    doc.guia("Las contesta la empresa bajo su responsabilidad: salen todas sin marcar.")
    doc.p("A: Motivos referidos a condenas penales", "Heading2")
    doc.p(
        "¿Ha sido el propio operador económico, o alguna persona de su órgano de administración, "
        "de dirección o de supervisión o con poderes de representación, decisión o control en él, "
        "objeto de una condena en sentencia firme por alguno de los motivos siguientes, en los "
        "cinco años anteriores o con un período de exclusión todavía aplicable?"
    )
    doc.ficha(*((motivo, _SI_NO) for motivo in _CONDENAS))
    doc.p(
        "B: Motivos referidos al pago de impuestos o de cotizaciones a la seguridad social",
        "Heading2",
    )
    doc.ficha(*((pregunta, _SI_NO) for pregunta in _OBLIGACIONES))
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
    doc.ficha(*((pregunta, _SI_NO) for pregunta in _INSOLVENCIA_Y_CONDUCTA))
    doc.p(
        "D: Otros motivos de exclusión que pueden estar previstos en la legislación nacional",
        "Heading2",
    )
    doc.ficha(
        (
            "¿Son de aplicación los motivos de exclusión puramente nacionales que se especifican "
            "en el anuncio o en los pliegos?",
            _SI_NO,
        )
    )
    doc.p("Si alguna respuesta es distinta de la esperada, medidas correctoras adoptadas:")
    doc.p("")


def _deuc_parte_4(doc: Redaccion, datos: DatosDocumento) -> None:
    capacidad = datos.capacidad
    doc.p("Parte IV: Criterios de selección", "Heading1")
    doc.guia(
        "Los datos salen del perfil de capacidad de tu organización. Deja solo los que pida el "
        "pliego, y del período que pida."
    )
    doc.p("Indicación global relativa a todos los criterios de selección", "Heading2")
    doc.ficha(("¿Cumple el operador económico los criterios de selección requeridos?", _SI_NO))
    doc.p(doc.falta("respuesta de la parte IV, criterios de selección"))

    doc.p("A: Idoneidad", "Heading2")
    doc.ficha(
        (
            "Figura inscrito en un registro profesional o mercantil en su Estado miembro de "
            "establecimiento",
            _SI_NO,
        )
    )

    doc.p("B: Solvencia económica y financiera", "Heading2")
    _exige_el_pliego(doc, datos.solvencia_economica)
    facturacion = [
        (f"Ejercicio {f['ejercicio']}", _eur(f["importe_eur"]))
        for f in capacidad["facturacion"]
        if f["importe_eur"] is not None
    ]
    doc.p("Volumen de negocios anual («general»):")
    if facturacion:
        doc.ficha(*facturacion)
    else:
        doc.p(doc.falta("volumen de negocios por ejercicio", "organizacion"))

    doc.p("C: Capacidad técnica y profesional", "Heading2")
    _exige_el_pliego(doc, datos.solvencia_tecnica)
    doc.p("Principales servicios o suministros del tipo especificado:")
    if capacidad["referencias"]:
        doc.cuerpo.append(
            tabla(
                [
                    ("Destinatario", "Año", "Importe"),
                    *(
                        (
                            r["organo"],
                            str(r["anio"]),
                            _eur(r["importe_eur"])
                            if r["importe_eur"] is not None
                            else doc.falta("importe de las referencias sin él", "organizacion"),
                        )
                        for r in capacidad["referencias"]
                    ),
                ],
                (5072, 1200, 2800),
            )
        )
        doc.guia("Comprueba si el importe de cada referencia lleva IVA: el perfil no lo dice.")
    else:
        doc.p(doc.falta("principales servicios o suministros realizados", "organizacion"))
    equipo = [
        (p["rol"], f"{p['cantidad']} ({_decimal_corto(p['anios'])} años de experiencia)")
        if p["anios"]
        else (p["rol"], str(p["cantidad"]))
        for p in capacidad["perfiles_equipo"]
    ]
    equipo += [
        ("Título o certificado del equipo", _con_vigencia(c))
        for c in _de_tipo(datos, "certificacion_tecnica", ambito="team")
    ]
    if equipo:
        doc.p("Personal técnico y titulación profesional:")
        doc.ficha(*equipo)

    doc.p(
        "D: Sistemas de aseguramiento de la calidad y normas de gestión medioambiental", "Heading2"
    )
    _exige_el_pliego(doc, datos.certificaciones_exigidas)
    certificados = _de_tipo(datos, "certificacion_tecnica")
    if certificados:
        doc.ficha(*(("Certificado", _con_vigencia(c)) for c in certificados))
    else:
        doc.p(doc.falta("certificados de calidad y medio ambiente, o «no procede»", "organizacion"))
    caducadas = [
        f"{c['nombre']} (hasta el {_fecha(c['vigente_hasta'])})"
        for c in capacidad["certificaciones"]
        if c["vigente_hasta"] is not None and c["vigente_hasta"] < datos.hoy
    ]
    if caducadas:
        doc.guia(f"Caducados en tu perfil, no se han incluido: {'; '.join(caducadas)}.")


def _deuc_parte_6(doc: Redaccion, datos: DatosDocumento) -> None:
    doc.guia(
        "La parte V (reducción del número de candidatos cualificados) no está aquí: solo se "
        "rellena en los procedimientos que limitan el número de candidatos, en el formulario del "
        "órgano."
    )
    doc.p("Parte VI: Declaraciones finales", "Heading1")
    doc.p(
        "El operador económico declara formalmente que la información comunicada en las partes II "
        "a V es exacta y veraz y ha sido facilitada con pleno conocimiento de las consecuencias "
        "de una falsa declaración de carácter grave."
    )
    doc.p(
        "El operador económico declara formalmente que podrá aportar los certificados y otros "
        "tipos de pruebas documentales contemplados sin tardanza, cuando se le soliciten, salvo "
        "en caso de que el poder adjudicador pueda obtenerlos directamente, accediendo a una base "
        "de datos nacional de cualquier Estado miembro que pueda consultarse de forma gratuita, o "
        "ya los posea."
    )
    doc.p(
        "El operador económico consiente formalmente en que "
        f"{doc.dato(datos.organo, 'órgano de contratación')} tenga acceso a los documentos "
        "justificativos de la información facilitada en "
        f"{doc.falta('partes del DEUC a cuyos justificantes das acceso')}, a efectos de "
        f"«{datos.titulo}» (expediente {datos.licitacion_id})."
    )
    _firma(doc, datos)


def _deuc(doc: Redaccion, datos: DatosDocumento) -> None:
    doc.guia(_AVISO_DEUC)
    _deuc_parte_1(doc, datos)
    _deuc_parte_2(doc, datos)
    _deuc_parte_3(doc, datos)
    _deuc_parte_4(doc, datos)
    _deuc_parte_6(doc, datos)


# ── Declaración responsable y oferta económica ───────────────────────────────


def _comparecencia(doc: Redaccion, datos: DatosDocumento) -> str:
    """Quién firma, por quién y para qué contrato."""
    licitador = datos.licitador
    razon_social, nif = _identidad(doc, datos)
    contrato = f"«{datos.titulo}», expediente {datos.licitacion_id}"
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
    doc.p(_comparecencia(doc, datos))
    doc.p("DECLARA BAJO SU RESPONSABILIDAD que la empresa a la que representa:", "Heading2")
    for declaracion in _DECLARACIONES:
        doc.p(f"☐ {declaracion}")
    doc.p(doc.falta("marca las declaraciones que correspondan"))
    doc.guia(
        "Recoge lo que pide el artículo 140.1 de la Ley 9/2017. Quien firma marca cada "
        "declaración; borra las que no pida el pliego."
    )
    doc.p(
        "Correo electrónico para las notificaciones: "
        f"{doc.dato(datos.licitador.email, 'correo electrónico', 'organizacion')}."
    )
    _firma(doc, datos)


def _oferta_economica(doc: Redaccion, datos: DatosDocumento) -> None:
    doc.guia(
        "Va solo en el sobre de la oferta económica: adelantar el precio en otro sobre puede "
        "dejar fuera la oferta."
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


def redactar(plantilla: TipoPlantilla, datos: DatosDocumento) -> Redaccion:
    """El documento con sus huecos marcados y la lista de lo que falta."""
    doc = Redaccion()
    _encabezado(doc, plantilla, datos)
    if plantilla == "deuc":
        _deuc(doc, datos)
    elif plantilla == "declaracion_responsable":
        _declaracion_responsable(doc, datos)
    else:
        _oferta_economica(doc, datos)
    return doc
