"""Qué hacer al perder: qué recurso cabe contra la adjudicación y hasta qué día.

Es cálculo puro sobre lo publicado del expediente y lo que dice la empresa. No
aconseja recurrir: dice qué vía hay, desde cuándo cuenta el plazo y de qué
artículo sale, y cuando un dato no consta lo dice en vez de suponerlo.

El plazo corre desde la notificación, que solo conoce la empresa. Mientras no la
ponga se cuenta desde la primera adjudicación publicada, marcado como estimación:
nadie notifica antes de adjudicar, así que no se pasa de tarde. De TED no se
estima: lo que da es la fecha en que se publicó el anuncio, posterior al aviso.

Fuentes, texto consolidado del BOE consultado el 2027-01-02:

* **LCSP** (Ley 9/2017, BOE-A-2017-12902): 44.1 umbrales; 44.4 la emergencia no
  tiene recurso especial; 44.5 y 44.6 qué queda cuando no cabe; 50.1.d, 15 días
  hábiles; 52 acceso al expediente; 53 suspensión; 59 contra la resolución, solo
  contencioso; disposición adicional 15.ª.1, el plazo cuenta desde el envío de la
  notificación si el acto se publicó ese día en el perfil de contratante.
* **Ley 39/2015** (BOE-A-2015-10565): 30 cómputo; 40.2 la notificación dice qué
  recurso cabe; 53.1.a acceso del interesado; 122 y 124, un mes para la alzada y
  la reposición.
* **Ley 29/1998** (BOE-A-1998-16718): 46.1, dos meses para el contencioso.
* **RDL 36/2020** (BOE-A-2020-17340): 58.1.a, 10 días naturales en los contratos del
  Plan de Recuperación tramitados por vía electrónica; 2.2 extiende su capítulo a
  FEDER, FSE+, FEADER y FEMP. El Tribunal Central (acuerdo de pleno del 27/01/2022)
  lo aplica solo al recurso contra la adjudicación.
* **RDL 3/2020** (BOE-A-2020-1651): 1, 5 y 119, la reclamación de quien contrata en
  agua, energía, transportes y servicios postales sin ser Administración; 121.1,
  con las reglas del recurso especial.
* **Ley 11/2023 de Aragón** (BOE-A-2023-10876): 118, el recurso especial de la
  legislación básica, sin un umbral más bajo.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Final, Literal

from pydantic import ValidationError

from services.condiciones_oficiales import (
    _DIAS_RECURSO,
    _DIAS_RECURSO_FONDOS_UE,
    _NUTS_NAVARRA,
    _UMBRAL_RECURSO,
    sumar_dias_habiles,
)
from services.plazos_pliego import HitoPliego
from services.renovaciones_prorroga import sumar_meses
from shared.dates import a_fecha
from shared.dto import RecursoAdjudicacion, RecursoCambio
from shared.fondos_ue import hay_fondos_ue
from shared.numeric import formatear_euros
from shared.procedimientos import codigo_tipo_contrato

_EMERGENCIA: Final = "3"
#: Basado en un acuerdo marco o en un sistema dinámico: lo que decide es el valor
#: del marco (art. 44.1.b), y la fila solo trae el del contrato basado.
_BASADOS: Final = frozenset({"basado_marco", "basado_sda"})

_ACCESO_ESPECIAL: Final = (
    "Puedes pedir el expediente antes de recurrir, dentro de ese mismo plazo. El órgano te lo "
    "tiene que enseñar en los 5 días hábiles siguientes, y pedirlo no para el plazo: hazlo cuanto "
    "antes (art. 52 LCSP)."
)
_ACCESO_INTERESADO: Final = (
    "Como te presentaste, puedes ver el expediente y pedir copia en cualquier momento. Pedirlo no "
    "para el plazo para recurrir (art. 53.1.a de la Ley 39/2015)."
)
_MIRA_LA_NOTIFICACION: Final = (
    "Lo dice tu notificación, al final: qué recurso cabe, ante quién y en qué plazo (art. 40.2 de "
    "la Ley 39/2015)."
)

#: Los fondos de los arts. 2.2 y 58 del RDL 36/2020 (``REU`` es del mismo
#: instrumento que el Plan de Recuperación).
_FONDOS_QUE_ACORTAN: Final = frozenset({"PRTR", "REU", "FEDER", "FSE+", "FEADER", "FEMP"})
_CON_FONDOS: Final = (
    "Lleva fondos europeos, y con ellos el plazo baja de 15 días hábiles a 10 naturales (art. 58 "
    "del RDL 36/2020)."
)
_CON_OTROS_FONDOS: Final = (
    "Lleva fondos europeos, pero no consta que sean de los que acortan el plazo (art. 58 del RDL "
    "36/2020). Por si lo son, se cuentan 10 días naturales y no 15 hábiles: míralo en tu "
    "notificación."
)
_FONDOS_NO_CONSTAN: Final = (
    "No consta si lo pagan fondos europeos. Si es así, el plazo baja a 10 días naturales (art. 58 "
    "del RDL 36/2020): míralo en tu notificación."
)
_TED_NO_SIRVE: Final = (
    "La única fecha publicada es la del anuncio en el Diario Oficial de la UE, que sale después de "
    "la notificación: con ella no se puede estimar el último día."
)
#: Desde qué valor alcanza el RDL 3/2020 a un contrato (art. 1): obras y
#: concesiones, y lo demás. En servicios sociales es un millón.
_UMBRAL_SECTORES_OBRAS: Final = 5_404_000.0
_UMBRAL_SECTORES: Final = 432_000.0


#: Se cerró como perdida sin que otra empresa ganara a esta: sin adjudicación o
#: sin haber concurrido no hay nada que recurrir.
_SIN_ADJUDICACION_AJENA: Final = frozenset({"no_presentada", "desierto_o_anulado"})


def perdida_ante_otra(
    status: str, motivo: str | None, resultado_sugerido: Literal["won", "lost"] | None
) -> bool:
    """Si cabe plantearse recurrir: cerrada como perdida, o presentada y adjudicada a otra."""
    if status == "submitted":
        return resultado_sugerido == "lost"
    return status == "lost" and motivo not in _SIN_ADJUDICACION_AJENA


def estado_guardado(payload: object) -> RecursoCambio:
    """Lo último que dijo la empresa, o el estado vacío si no dijo nada."""
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            payload = None
    try:
        return RecursoCambio.model_validate(payload or {})
    except ValidationError:
        return RecursoCambio()


def recurso_contra_adjudicacion(
    *,
    tipo_contrato: str | None,
    valor_estimado: float | None,
    nuts_code: str | None,
    tramitacion: str | None,
    sistema_contratacion: str | None,
    fondos_codigos: str | None,
    fuente: str | None,
    adjudicada_el: date | None,
    estado: RecursoCambio,
    hoy: date,
) -> RecursoAdjudicacion:
    """El recurso que cabe y su plazo. Sin base de datos.

    ``adjudicada_el`` es la primera adjudicación publicada, no la última: con la
    última la estimación podría acabar después que el plazo.

    shortcut: se da por hecho que quien contrata es poder adjudicador, que es a
    quien alcanza el art. 44; subirlo si el maestro de órganos llega a decir la
    naturaleza de cada uno.
    """
    solo_ted = fuente == "ted" and adjudicada_el is not None and estado.notificada_el is None
    desde = None if solo_ted else estado.notificada_el or adjudicada_el

    def componer(
        *, nombre: str, explicacion: str, base_legal: str, acceso: str, **resto: object
    ) -> RecursoAdjudicacion:
        campos = RecursoAdjudicacion.model_validate(
            {
                "nombre": nombre,
                "explicacion": f"{explicacion} {_TED_NO_SIRVE}"
                if solo_ted and "plazo" in resto
                else explicacion,
                "base_legal": base_legal,
                "acceso": acceso,
                "desde": desde,
                "estimado": desde is not None and estado.notificada_el is None,
                "fecha_adjudicacion": adjudicada_el,
                "notificada_el": estado.notificada_el,
                "descartado": estado.descartado,
                **resto,
            }
        )
        return campos.model_copy(
            update={"vencido": campos.vence is not None and campos.vence < hoy}
        )

    if (nuts_code or "").upper().startswith(_NUTS_NAVARRA):
        return componer(
            clase="foral",
            nombre="Reclamación de la ley foral de Navarra",
            explicacion=(
                "En Navarra rige la Ley Foral 2/2018, con su propia reclamación y su propio plazo, "
                f"que aquí no se calcula y puede ser más corto. {_MIRA_LA_NOTIFICACION}"
            ),
            base_legal="Ley Foral 2/2018, de Contratos Públicos.",
            acceso=_ACCESO_INTERESADO,
        )

    con_fondos = hay_fondos_ue(fondos_codigos)
    if con_fondos:
        # Si acaba en inhábil no se pasa al siguiente (art. 30.5 de la Ley 39/2015):
        # mejor un día antes que uno tarde.
        especial = desde + timedelta(days=_DIAS_RECURSO_FONDOS_UE) if desde else None
        plazo_especial = f"{_DIAS_RECURSO_FONDOS_UE} días naturales"
        norma_del_plazo = "50.1.d LCSP y art. 58 del RDL 36/2020"
        conocidos = _FONDOS_QUE_ACORTAN & set((fondos_codigos or "").split(","))
        nota_fondos = f" {_CON_FONDOS if conocidos else _CON_OTROS_FONDOS}"
    else:
        especial = sumar_dias_habiles(desde, _DIAS_RECURSO) if desde else None
        plazo_especial = f"{_DIAS_RECURSO} días hábiles"
        norma_del_plazo = "50.1.d LCSP"
        nota_fondos = f" {_FONDOS_NO_CONSTAN}" if con_fondos is None else ""
    umbral = _UMBRAL_RECURSO.get(codigo_tipo_contrato(tipo_contrato) or "")
    emergencia = tramitacion == _EMERGENCIA
    if not emergencia and umbral is not None and valor_estimado and valor_estimado > umbral:
        sectores = _UMBRAL_SECTORES if umbral < _UMBRAL_SECTORES else _UMBRAL_SECTORES_OBRAS
        nota_sectores = (
            " Si quien contrata no es una Administración y se dedica al agua, la energía, los "
            "transportes o los servicios postales, el recurso se llama reclamación y solo cabe desde "
            f"{formatear_euros(sectores)} (RDL 3/2020)."
            if valor_estimado < sectores
            else ""
        )
        return componer(
            clase="especial",
            nombre="Recurso especial en materia de contratación",
            explicacion=(
                f"Cabe porque el valor estimado, {formatear_euros(valor_estimado)}, pasa de "
                f"{formatear_euros(umbral)}. Es voluntario y gratuito. Al recurrir la adjudicación, "
                "el contrato no se firma hasta que se resuelva, salvo si se basa en un acuerdo "
                "marco o en un sistema dinámico. Contra lo que se resuelva solo queda el "
                f"contencioso-administrativo.{nota_fondos}{nota_sectores}"
            ),
            base_legal=(
                f"Arts. 44, 53, 59 y {norma_del_plazo}: {plazo_especial} desde el día siguiente a la "
                "notificación de la adjudicación."
            ),
            acceso=_ACCESO_ESPECIAL,
            plazo=plazo_especial,
            vence=especial,
        )

    if emergencia or (
        umbral is not None and valor_estimado and sistema_contratacion not in _BASADOS
    ):
        motivo = (
            "Los contratos de emergencia no tienen recurso especial."
            if emergencia
            else (
                f"El valor estimado, {formatear_euros(valor_estimado)}, no pasa de "
                f"{formatear_euros(umbral)}, así que no cabe el recurso especial."
            )
        )
        return componer(
            clase="ordinario",
            nombre="Recurso administrativo ordinario",
            explicacion=(
                f"{motivo} Lo normal es que quepa alzada o reposición, en un mes, o ir al "
                "contencioso-administrativo, en dos, si la resolución agota la vía administrativa. "
                f"{_MIRA_LA_NOTIFICACION} Si quien contrata no es una Administración (una empresa "
                "pública, una fundación), se recurre ante la Administración de la que depende."
            ),
            base_legal=(
                "Arts. 44.4 y 44.6 LCSP; arts. 30.4, 122 y 124 de la Ley 39/2015: un mes desde el "
                "día siguiente a la notificación; art. 46 de la Ley 29/1998."
            ),
            acceso=_ACCESO_INTERESADO,
            plazo="un mes",
            vence=_un_mes_despues(desde) if desde else None,
        )

    if sistema_contratacion in _BASADOS:
        motivo = (
            "Es un contrato basado en un acuerdo marco o en un sistema dinámico: si cabe el "
            "recurso especial depende del valor de aquel, que aquí no consta."
        )
    elif umbral is None:
        motivo = "Con el tipo de contrato publicado no se sabe si cabe el recurso especial."
    else:
        motivo = (
            "No consta el valor estimado del contrato, que es lo que decide si cabe el recurso "
            "especial."
        )
    return componer(
        clase="sin_determinar",
        nombre="Recurso por confirmar",
        explicacion=(
            f"{motivo} {_MIRA_LA_NOTIFICACION} Mientras tanto se cuenta el plazo más corto, el del "
            f"recurso especial.{nota_fondos}"
        ),
        base_legal=(
            f"Arts. 44 y {norma_del_plazo}: {plazo_especial} si cabe el recurso especial; si no, "
            "arts. 122 y 124 de la Ley 39/2015: un mes."
        ),
        acceso=_ACCESO_ESPECIAL,
        plazo=plazo_especial,
        vence=especial,
    )


def _un_mes_despues(desde: date) -> date:
    """El mismo día del mes siguiente, o el primero hábil si cae en inhábil (art. 30.4 y 30.5)."""
    fin = a_fecha(sumar_meses(desde.isoformat(), 1)) or desde
    return sumar_dias_habiles(fin - timedelta(days=1), 1)


def hito_de_recurso(recurso: RecursoAdjudicacion) -> HitoPliego | None:
    """El plazo como fila de la agenda, o ``None`` si no hay nada que recordar."""
    if recurso.descartado or recurso.vencido or recurso.vence is None or recurso.desde is None:
        return None
    desde = (
        f"la adjudicación publicada ({recurso.desde:%d/%m/%Y}). Es una estimación: pon en la "
        "oportunidad la fecha de tu notificación."
        if recurso.estimado
        else f"la notificación ({recurso.desde:%d/%m/%Y})."
    )
    plazo = (recurso.plazo or "").capitalize()
    return HitoPliego(
        clave="recurso_adjudicacion",
        tipo="recurso",
        nombre="Fin del plazo para recurrir",
        texto=recurso.nombre,
        fecha=recurso.vence,
        origen_fecha="calculada",
        explicacion=(
            f"{plazo} desde {desde} Orientativa: no tiene en cuenta los festivos autonómicos ni "
            "locales."
            # El aviso se lee sin abrir la oportunidad, y esto adelanta la fecha.
            + (f" {_FONDOS_NO_CONSTAN}" if _FONDOS_NO_CONSTAN in recurso.explicacion else "")
        ),
        cita=None,
    )
