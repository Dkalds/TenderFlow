"""Qué hacer al perder: qué recurso cabe contra la adjudicación y hasta qué día.

Es cálculo puro sobre lo publicado del expediente y lo que dice la empresa. No
aconseja recurrir: dice qué vía hay, desde cuándo cuenta el plazo y de qué
artículo sale, y cuando un dato no consta lo dice en vez de suponerlo.

El plazo corre desde la notificación, que solo conoce la empresa. Mientras no la
ponga se cuenta desde la adjudicación publicada, marcado como estimación: nadie
notifica antes de adjudicar, así que esa fecha nunca se pasa de tarde.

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
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Final, Literal

from pydantic import ValidationError

from services.condiciones_oficiales import (
    _DIAS_RECURSO,
    _NUTS_NAVARRA,
    _UMBRAL_RECURSO,
    sumar_dias_habiles,
)
from services.plazos_pliego import HitoPliego
from services.renovaciones_prorroga import sumar_meses
from shared.dates import a_fecha
from shared.dto import RecursoAdjudicacion, RecursoCambio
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
    adjudicada_el: date | None,
    estado: RecursoCambio,
    hoy: date,
) -> RecursoAdjudicacion:
    """El recurso que cabe y su plazo. Sin base de datos.

    shortcut: se da por hecho que quien contrata es poder adjudicador, que es a
    quien alcanza el art. 44; subirlo si el maestro de órganos llega a decir la
    naturaleza de cada uno.
    """
    desde = estado.notificada_el or adjudicada_el

    def componer(
        *, nombre: str, explicacion: str, base_legal: str, acceso: str, **resto: object
    ) -> RecursoAdjudicacion:
        campos = RecursoAdjudicacion.model_validate(
            {
                "nombre": nombre,
                "explicacion": explicacion,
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

    especial = sumar_dias_habiles(desde, _DIAS_RECURSO) if desde else None
    plazo_especial = f"{_DIAS_RECURSO} días hábiles"
    umbral = _UMBRAL_RECURSO.get(codigo_tipo_contrato(tipo_contrato) or "")
    emergencia = tramitacion == _EMERGENCIA
    if not emergencia and umbral is not None and valor_estimado and valor_estimado > umbral:
        return componer(
            clase="especial",
            nombre="Recurso especial en materia de contratación",
            explicacion=(
                f"Cabe porque el valor estimado, {formatear_euros(valor_estimado)}, pasa de "
                f"{formatear_euros(umbral)}. Es voluntario y gratuito. Al recurrir la adjudicación, "
                "el contrato no se firma hasta que se resuelva, salvo si se basa en un acuerdo "
                "marco o en un sistema dinámico. Contra lo que se resuelva solo queda el "
                "contencioso-administrativo."
            ),
            base_legal=(
                "Arts. 44, 50.1.d, 53 y 59 LCSP: 15 días hábiles desde el día siguiente a la "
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
            "recurso especial."
        ),
        base_legal=(
            "Arts. 44 y 50.1.d LCSP: 15 días hábiles si cabe el recurso especial; si no, arts. 122 "
            "y 124 de la Ley 39/2015: un mes."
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
        ),
        cita=None,
    )
