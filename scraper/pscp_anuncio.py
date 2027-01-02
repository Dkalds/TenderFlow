"""Las condiciones del anuncio de licitación de la PSCP: criterios, solvencia, garantía y lotes.

El dataset de Socrata (``scraper/connectors/pscp.py``) no los trae; el JSON de
``detall-publicacio-expedient``, que la pasada de documentos ya descarga
(``scraper/documentos_plataforma.py``), sí. Todo cuelga de
``dades.publicacio.dadesPublicacioLot``, una entrada por lote o una sola si el
contrato no se divide. La forma está comprobada sobre los 66 anuncios abiertos
de CPV 72 publicados en diciembre de 2026.

Lo que sale de aquí va a las mismas tablas que CODICE (``db/upsert.py``). Los
textos se guardan en catalán, como los publica el órgano.
"""

from __future__ import annotations

import re

from db.upsert import (
    ClaseSolvencia,
    CondicionesCodice,
    CondicionesDeAviso,
    ContactoOrgano,
    CriterioAdjudicacion,
    GarantiaExigida,
    Lote,
    RequisitoSolvencia,
)

# `_escala_pct` es la regla que decide si un peso es un porcentaje: la misma
# para CODICE, para eForms y para la PSCP.
from scraper.codice_parser import _escala_pct, peso_precio_de_criterios
from shared.fondos_ue import CON_FONDOS_UE, SIN_FONDOS_UE
from shared.numeric import importes_en_texto, numero_publicado
from shared.texto import sin_controles

#: Procedimiento de la PSCP → código CODICE (``shared/procedimientos.py``). Los
#: quince valores del dataset (2026-12-25); uno nuevo se guarda crudo, que la
#: UI enseña sin traducir.
_PROCEDIMIENTOS = {
    "obert": "1",
    "restringit": "2",
    "negociat sense publicitat": "3",
    "negociat amb publicitat": "4",
    "diàleg competitiu": "5",
    "contracte menor": "6",
    "concurs de projectes": "8",
    "obert simplificat": "9",
    "associació per a la innovació": "10",
    "específic de sistema dinàmic d'adquisició": "12",
    "licitació amb negociació": "13",
    "obert simplificat abreujat": "14",
    "altres procediments segons instruccions internes": "100",
    "adjudicacions directes no menors": "999",
    "tramitacio amb mesures de gestió eficient": "999",
}

#: ``criteri.id`` → tipo y subtipo CODICE: el precio, las demás fórmulas y el
#: juicio de valor. Los mismos códigos que PLACSP, porque de ellos salen los
#: indicios (``services/condiciones_oficiales.py``).
_CRITERI_PREU = 1008427
_TIPOS_CRITERIO: dict[object, tuple[str, str | None]] = {
    _CRITERI_PREU: ("OBJ", "1"),
    1008428: ("OBJ", "2"),
    1008429: ("SUBJ", None),
}

#: ``criteriSolvencia.id`` → código CODICE: volumen anual de negocios y seguro.
#: Lo demás es «otros» (``ZZZ``) y no nulo: sin tipo, el checklist Go/No-Go lo
#: compararía con la facturación.
_TIPOS_ECONOMICA: dict[object, str] = {1008218: "5", 1008219: "3"}
_OTRO_REQUISITO = "ZZZ"

_GARANTIAS = (
    ("Provisional", "Garantía provisional"),
    ("Definitiva", "Garantía definitiva"),
    ("Complementaria", "Garantía complementaria"),
)

#: La cifra que abre un texto, sola o con su moneda.
_CIFRA_INICIAL = re.compile(r"([\d.,]*\d)\s*(€|euros?\b|eur\b|$)", re.IGNORECASE)
#: Una cifra sin moneda solo es un importe a partir de aquí: el campo trae
#: también «3.00» trabajos, «1,5» veces el presupuesto o un año.
_MINIMO_SIN_MONEDA = 3_000
_GRUPO = re.compile(r"Grup ([A-Z])\)")
_SUBGRUPO = re.compile(r"Subgrup (\d+)")
_CATEGORIA = re.compile(r"Categoria (\d)")

_Nodo = dict[str, object]


def codigo_procedimiento(texto: str | None) -> str | None:
    """El código CODICE del procedimiento, o el texto tal cual si no está en la lista."""
    limpio = (texto or "").strip().replace("\u2019", "'")
    return _PROCEDIMIENTOS.get(limpio.casefold(), limpio) or None


def _nodo(valor: object) -> _Nodo:
    return valor if isinstance(valor, dict) else {}


def _lista(padre: _Nodo, clave: str) -> list[_Nodo]:
    valor = padre.get(clave)
    return [n for n in valor if isinstance(n, dict)] if isinstance(valor, list) else []


def _texto(padre: _Nodo, clave: str) -> str | None:
    """Un campo de texto: suelto o envuelto en ``{"text": …}``."""
    valor = padre.get(clave)
    if isinstance(valor, dict):
        valor = valor.get("text")
    return sin_controles(str(valor)).strip() or None if valor is not None else None


def _numero(padre: _Nodo, clave: str) -> float | None:
    return numero_publicado(str(padre.get(clave)))


def _criterios(datos_lote: _Nodo, lote: str | None) -> list[CriterioAdjudicacion]:
    """Los tres bloques del anuncio (precio, fórmulas, juicio de valor) con su desglose.

    El bloque lleva el peso y su desglose suma lo mismo (234 de 234). El anuncio
    trae siempre los tres: el que no se usa pesa 0 y no se guarda.
    """
    criterios: list[CriterioAdjudicacion] = []
    raices: list[CriterioAdjudicacion] = []
    for bloque in _lista(datos_lote, "criterisAdjudicacio"):
        peso, partes = _numero(bloque, "ponderacio"), _lista(bloque, "desglossament")
        if not peso and not partes:
            continue
        codigo = _nodo(bloque.get("criteri")).get("id")
        tipo, subtipo = _TIPOS_CRITERIO.get(codigo, (None, None))
        nombre = _texto(bloque, "criteri")
        raiz = CriterioAdjudicacion(
            orden=len(criterios) + 1,
            lote_numero=lote,
            descripcion=nombre,
            nota=_texto(bloque, "observacions"),
            peso=peso,
            es_precio=codigo == _CRITERI_PREU,
            tipo_codigo=tipo,
            subtipo_codigo=subtipo,
        )
        criterios.append(raiz)
        raices.append(raiz)
        textos = [_texto(p, "descripcioCriteri") or _texto(p, "tipusCriteri") for p in partes]
        if textos == [nombre]:
            # «Preu» desglosado en un único «Preu» del mismo peso no añade nada.
            continue
        criterios += [
            CriterioAdjudicacion(
                orden=raiz.orden + n,
                padre_orden=raiz.orden,
                lote_numero=lote,
                descripcion=texto,
                peso=_numero(parte, "puntuacio"),
                es_precio=raiz.es_precio,
                tipo_codigo=tipo,
                subtipo_codigo=subtipo,
            )
            for n, (parte, texto) in enumerate(zip(partes, textos, strict=True), start=1)
        ]
    factor = _escala_pct([r.peso for r in raices if r.peso is not None])
    if factor is not None:
        for raiz in raices:
            if raiz.peso is not None and raiz.peso >= 0:
                raiz.peso_pct = round(raiz.peso * factor, 4)
    return criterios


def _umbral(valor: str | None) -> float | None:
    """El importe mínimo, si es lo que el órgano escribió en el campo.

    Es texto libre: «132906.28», «45.000 euros» o «170.000,00 €, referit a l'any
    de major volum…», pero también una frase entera. Solo cuenta la cifra que
    abre el texto; la que va dentro de una frase se queda en la descripción.
    """
    cifra = _CIFRA_INICIAL.match(valor or "")
    if cifra is None:
        return None
    importe = next(iter(importes_en_texto(f"{cifra[1]} €")), None)
    if not importe or (not cifra[2] and importe < _MINIMO_SIN_MONEDA):
        return None
    return importe


def _codigo_clasificacion(clasificacion: _Nodo) -> str | None:
    """``V5-2``, como lo publica PLACSP: grupo, subgrupo y categoría."""
    partes = [
        patron.search(_texto(clasificacion, f"{campo}ClassificacioEmpresarial") or "")
        for patron, campo in ((_GRUPO, "grup"), (_SUBGRUPO, "subgrup"), (_CATEGORIA, "categoria"))
    ]
    if not partes[0]:
        return None
    grupo, subgrupo, categoria = (m[1] if m else "*" for m in partes)
    return f"{grupo}{subgrupo}-{categoria}"


def _solvencia(datos_lote: _Nodo, lote: str | None) -> list[RequisitoSolvencia]:
    requisitos: list[RequisitoSolvencia] = []
    familias: tuple[tuple[str, ClaseSolvencia], ...] = (
        ("solvenciesEconomiques", "economica"),
        ("solvenciesTecniques", "tecnica"),
    )
    for clave, clase in familias:
        for nodo in _lista(datos_lote, clave):
            minimo = _texto(nodo, "valorMinimExigit")
            umbral = _umbral(minimo)
            detalle = [_texto(nodo, "descripcioCriteriSolvencia")]
            if umbral is None or not _CIFRA_INICIAL.fullmatch(minimo or ""):
                detalle.append(minimo)
            descripcion = ": ".join(
                t
                for t in (_texto(nodo, "criteriSolvencia"), " · ".join(filter(None, detalle)))
                if t
            )
            if not descripcion:
                continue
            codigo = _nodo(nodo.get("criteriSolvencia")).get("id")
            requisitos.append(
                RequisitoSolvencia(
                    orden=len(requisitos) + 1,
                    clase=clase,
                    lote_numero=lote,
                    tipo_codigo=_TIPOS_ECONOMICA.get(codigo, _OTRO_REQUISITO)
                    if clase == "economica"
                    else None,
                    descripcion=descripcion,
                    umbral_importe=umbral,
                    moneda="EUR" if umbral is not None else None,
                )
            )
    for nodo in _lista(datos_lote, "classificacionsEmpresarials"):
        if clasificacion := _codigo_clasificacion(nodo):
            requisitos.append(
                RequisitoSolvencia(
                    orden=len(requisitos) + 1,
                    clase="clasificacion",
                    lote_numero=lote,
                    tipo_codigo=clasificacion,
                    descripcion=_texto(nodo, "subgrupClassificacioEmpresarial"),
                )
            )
    return requisitos


def _garantias(datos_lote: _Nodo, lote: str | None) -> list[GarantiaExigida]:
    """Las garantías marcadas como exigidas, con su porcentaje.

    shortcut: ``importGarantia*`` no se lee. El único relleno de 96 era «5», un
    porcentaje en la casilla del importe; leerlo si aparece un importe de verdad.
    """
    exigidas = [(c, r) for c, r in _GARANTIAS if datos_lote.get(f"garantia{c}") is True]
    return [
        GarantiaExigida(
            orden=orden,
            lote_numero=lote,
            porcentaje=_numero(datos_lote, f"percentatgeGarantia{campo}") or None,
            descripcion=rotulo,
        )
        for orden, (campo, rotulo) in enumerate(exigidas, start=1)
    ]


def _lote(datos_lote: _Nodo, id_externo: str, numero: str) -> Lote:
    cpv = _nodo(datos_lote.get("cpvPrincipal")).get("codi")
    presupuesto = _numero(datos_lote, "pressupostLicitacio")
    return Lote(
        licitacion_id=id_externo,
        numero=numero,
        titulo=_texto(datos_lote, "titol") or _texto(datos_lote, "descripcio"),
        cpv=str(cpv).split("-")[0] if cpv else None,
        # Presupuesto base sin IVA, no el valor estimado (ADR-032).
        importe=presupuesto,
        importe_tipo="sin_iva" if presupuesto is not None else None,
    )


def marco_referenciado(publicacion: _Nodo) -> str | None:
    """El ``id_externo`` del marco o SDA que cita un contrato basado, en cualquier fase.

    Va en los datos básicos o en cada lote, según el expediente (muestra del
    2026-12-31: 24 de 26 basados lo traen, los agregados nunca). Si los lotes citan
    marcos distintos no hay uno que sea el del expediente.
    """
    nodos = (
        _nodo(publicacion.get("dadesBasiquesPublicacio")),
        *_lista(publicacion, "dadesPublicacioLot"),
    )
    marcos = {
        f"pscp:{ficha.lower()}:{codigo}"
        for nodo in nodos
        if (ficha := _texto(nodo, "expedientIdReferencia"))
        and (codigo := _texto(nodo, "codiExpedientReferencia"))
    }
    return marcos.pop() if len(marcos) == 1 else None


def leer_anuncio(id_externo: str, publicacion: _Nodo) -> CondicionesDeAviso:
    """Lo que ``dades.publicacio`` de un anuncio dice de cómo presentarse.

    Sin división en lotes, las condiciones son las del expediente y no se
    escriben lotes, que es como lo publica PLACSP; con ella, cada una lleva el
    número de su lote.
    """
    con_lotes = publicacion.get("teLots") is True
    condiciones = CondicionesCodice()
    lotes: list[Lote] = []
    for datos_lote in _lista(publicacion, "dadesPublicacioLot"):
        numero = _texto(datos_lote, "numeroLot") if con_lotes else None
        if con_lotes and numero is None:
            continue
        condiciones.criterios += _criterios(datos_lote, numero)
        condiciones.solvencia += _solvencia(datos_lote, numero)
        condiciones.garantias += _garantias(datos_lote, numero)
        if numero is not None:
            lotes.append(_lote(datos_lote, id_externo, numero))
    return CondicionesDeAviso(
        id_externo=id_externo,
        condiciones=condiciones,
        lotes=lotes,
        procedimiento=codigo_procedimiento(
            _texto(_nodo(publicacion.get("dadesBasiquesPublicacio")), "procedimentAdjudicacio")
        ),
        # Con lotes hay un reparto por lote y ninguno es el del expediente.
        peso_precio_pct=None
        if con_lotes
        else peso_precio_de_criterios(
            (c.peso, c.es_precio) for c in condiciones.criterios if c.padre_orden is None
        ),
        fondos_codigos=_fondos(publicacion),
    )


def _fondos(publicacion: _Nodo) -> str | None:
    """Si el anuncio dice que hay fondos europeos, que no, o nada. El programa lo da el dataset."""
    datos = _nodo(publicacion.get("dadesPublicacio"))
    dicho = datos.get("contracteRelacionatFinanciatFonsUnioEuropea")
    if not isinstance(dicho, bool):
        return None
    return CON_FONDOS_UE if dicho else SIN_FONDOS_UE


def contacto_del_organo(organ: object) -> ContactoOrgano:
    """El correo y el teléfono de ``dades.organ``, los generales del órgano.

    ``personesContacte`` trae además el nombre, el cargo y el correo de una persona: no se lee.
    """
    datos = _nodo(organ)
    return ContactoOrgano(email=_texto(datos, "email"), telefono=_texto(datos, "telefon"))
