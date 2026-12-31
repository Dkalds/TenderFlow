"""Quién usa el producto, quién se ha parado y cómo va el piloto (vista Clientes de Ops).

Recuentos, fechas y estados: ni el contenido de una oportunidad ni el texto de un
descarte. La única lectura de uso son las sesiones y lo que cada
organización escribe; ``uso_diario`` se guarda sin organización y aquí no se toca.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from config.settings import settings
from db.connection import lecturas_agrupadas
from db.repositories.organizations import OrganizationRepository, ResumenOrganizacion
from db.repositories.product_metrics import AccionesSemana, PersonaFila, ProductMetricsRepository
from services.organizations import ajustes_guardados
from services.pursuits_metricas import MINIMO_PERDIDAS_POR_MOTIVO, SIN_CODIFICAR
from shared.dates import hoy_peninsular, instante_utc
from shared.tenant_context import tenant_scope

DIAS_ACTIVA = 7
#: Dos semanas laborables: una semana de vacaciones o un puente no son una alarma.
DIAS_PARADA = 14
DIAS_AVISOS = 30
#: Casi uno por día laborable del mes: a ese ritmo, no usar ninguno es que la alerta sobra.
AVISOS_MUCHOS = 20

#: Criterio de salida del piloto (docs/plans/2026-10-plan-foco-piloto.md §5): «al menos
#: cinco organizaciones cumplen la métrica norte durante cuatro semanas seguidas».
PILOTO_ORGANIZACIONES = 5
PILOTO_SEMANAS = 4
SEMANAS_VISTAS = 8

#: shortcut: se leen todas y se recorta al responder, paginar en SQL con miles de organizaciones.
MAX_ORGANIZACIONES = 200

#: Lo primero que le falta a cada una, en el orden en que se recorre.
Paso = Literal["sin_entrar", "sin_tecnologias", "sin_avisos", "sin_oportunidades", "en_uso"]


class PersonaCliente(BaseModel):
    user_id: int
    #: Nombre visible o, si no puso ninguno, su correo.
    nombre: str | None
    rol: str | None
    ultimo_uso: str | None


class OportunidadesCliente(BaseModel):
    abiertas: int = Field(default=0, ge=0)
    presentadas: int = Field(default=0, ge=0)
    ganadas: int = Field(default=0, ge=0)
    perdidas: int = Field(default=0, ge=0)
    retiradas: int = Field(default=0, ge=0)


class MotivoRetirada(BaseModel):
    #: Código del catálogo de retiradas, o ``sin_codificar``.
    motivo: str
    n: int = Field(ge=1)


class OrganizacionCliente(BaseModel):
    id: int
    nombre: str
    personal: bool
    #: Su propietario administra la plataforma: ni cuenta en los totales ni lleva señales.
    interna: bool
    propietario_id: int | None
    propietario: str | None
    miembros: list[PersonaCliente]
    invitaciones: int = Field(ge=0)
    #: Sin la de los administradores de la plataforma, salvo si es ``interna``.
    ultima_actividad: str | None
    paso: Paso
    #: Frases con su dato; vacía si nada llama la atención.
    senales: list[str]
    tiene_ambito: bool
    reglas_activas: int = Field(ge=0)
    #: Licitaciones que sus alertas dejaron en la campana, y cuántas se abrieron o se descartaron.
    avisos: int = Field(ge=0)
    avisos_usados: int = Field(ge=0)
    oportunidades: OportunidadesCliente
    retiradas_por_motivo: list[MotivoRetirada]
    #: Acciones de valor de cada semana de ``piloto.semanas``, con la misma salvedad que el uso.
    acciones: list[int]


class ResumenClientes(BaseModel):
    total: int = Field(ge=0)
    activas: int = Field(ge=0)
    paradas: int = Field(ge=0)
    dias_activa: int = DIAS_ACTIVA
    dias_parada: int = DIAS_PARADA
    dias_avisos: int = DIAS_AVISOS


class SemanaPiloto(BaseModel):
    #: Lunes de la semana.
    desde: date
    organizaciones: int = Field(ge=0)


class PilotoClientes(BaseModel):
    esta_semana: int = Field(ge=0)
    organizaciones_objetivo: int = PILOTO_ORGANIZACIONES
    #: Semanas seguidas con las mismas organizaciones, al menos las del objetivo.
    racha: int = Field(ge=0)
    semanas_objetivo: int = PILOTO_SEMANAS
    #: De la más antigua a la que está en curso.
    semanas: list[SemanaPiloto]


class PanelClientes(BaseModel):
    resumen: ResumenClientes
    piloto: PilotoClientes
    organizaciones: list[OrganizacionCliente]
    #: Tope de ``organizaciones``; el resumen y el piloto cuentan siempre todas.
    limite: int = MAX_ORGANIZACIONES
    truncado: bool
    #: Cuentas sin ninguna organización: se crea al abrir la consola por primera vez.
    sin_abrir: list[PersonaCliente]
    #: Cuentas cerradas y espacios personales sin oportunidades de quien ya está en un equipo.
    omitidas: int = Field(ge=0)
    generado_at: str


def _paso(
    *, ultima: datetime | None, tiene_ambito: bool, reglas_activas: int, oportunidades: int
) -> Paso:
    if ultima is None:
        return "sin_entrar"
    if not tiene_ambito:
        return "sin_tecnologias"
    if not reglas_activas:
        return "sin_avisos"
    return "en_uso" if oportunidades else "sin_oportunidades"


def _dias_sin_entrar(ultima: datetime | None, creada: datetime | None, ahora: datetime) -> int:
    """Días sin que entre nadie; sin acceso registrado, desde el alta.

    Sin registro no se puede afirmar más de lo que ``access_log`` conserva; con
    el ajuste a 0 no se borra nada y no hay tope.
    """
    dias = (ahora - (ultima or creada or ahora)).days
    conservados = settings.RETENTION_ACCESS_LOG_DAYS
    return min(dias, conservados) if conservados > 0 else dias


def _senales(
    fila: ResumenOrganizacion, oportunidades: Counter[str], dias: int, ahora: datetime
) -> list[str]:
    senales = []
    if dias >= DIAS_PARADA:
        senales.append(f"{dias} días sin que entre nadie")
    retiradas, total = oportunidades["retiradas"], oportunidades.total()
    # El mismo suelo que el reparto por motivo: con menos cierres es una anécdota.
    if retiradas >= MINIMO_PERDIDAS_POR_MOTIVO and retiradas * 2 >= total:
        senales.append(f"retiró {retiradas} de {total} oportunidades")
    if fila["avisos"] >= AVISOS_MUCHOS and not fila["avisos_usados"]:
        senales.append(f"{fila['avisos']} avisos en {DIAS_AVISOS} días y no usó ninguno")
    activa_desde = instante_utc(fila["regla_activa_desde"])
    # La campana guarda cada licitación una vez por persona, quizá a nombre de otra organización.
    sin_avisos = not fila["avisos"] and not fila["algun_miembro_avisado"]
    if sin_avisos and activa_desde and (ahora - activa_desde).days >= DIAS_AVISOS:
        senales.append(f"tiene alertas activas y ningún aviso en {DIAS_AVISOS} días")
    return senales


#: Fase de la oportunidad → casilla del panel. Lo que no está aquí sigue abierto.
_CASILLA = {
    "submitted": "presentadas",
    "won": "ganadas",
    "lost": "perdidas",
    "withdrawn": "retiradas",
}


def _racha(semanas: Sequence[set[int]]) -> int:
    """Semanas seguidas, hacia atrás desde la última, con las mismas organizaciones.

    El plan pide que cinco organizaciones cumplan cuatro semanas seguidas: cinco
    distintas cada semana no son un piloto que se sostiene.
    """
    racha, comunes = 0, None
    for activas in reversed(semanas):
        comunes = activas if comunes is None else comunes & activas
        if len(comunes) < PILOTO_ORGANIZACIONES:
            break
        racha += 1
    return racha


def _piloto(por_semana: Mapping[date, set[int]], lunes: Sequence[date]) -> PilotoClientes:
    semanas = [por_semana.get(dia, set()) for dia in lunes]
    return PilotoClientes(
        esta_semana=len(semanas[-1]),
        # La semana en curso suma si ya cumple y, si aún no, no rompe la racha.
        racha=max(_racha(semanas), _racha(semanas[:-1])),
        semanas=[
            SemanaPiloto(desde=dia, organizaciones=len(activas))
            for dia, activas in zip(lunes, semanas, strict=True)
        ],
    )


def _persona(fila: PersonaFila) -> PersonaCliente:
    return PersonaCliente(
        user_id=fila["user_id"],
        nombre=fila["nombre"],
        rol=fila["role"],
        ultimo_uso=fila["ultimo_uso"],
    )


def _lunes(ahora: datetime) -> list[date]:
    """Los lunes de las semanas que se enseñan, de la más antigua a la actual."""
    hoy = hoy_peninsular(ahora)
    actual = hoy - timedelta(days=hoy.weekday())
    return [actual - timedelta(weeks=n) for n in reversed(range(SEMANAS_VISTAS))]


def componer(
    organizaciones: Sequence[ResumenOrganizacion],
    personas: Sequence[PersonaFila],
    oportunidades: Sequence[Mapping[str, Any]],  # Any: `pursuit_rows` no declara su fila
    acciones: Sequence[AccionesSemana],
    *,
    ahora: datetime,
) -> PanelClientes:
    """Junta las cuatro lecturas y juzga cada organización."""
    miembros: defaultdict[int | None, list[PersonaFila]] = defaultdict(list)
    for persona in personas:
        miembros[persona["organization_id"]].append(persona)
    fases: defaultdict[int, Counter[str]] = defaultdict(Counter)
    motivos: defaultdict[int, Counter[str]] = defaultdict(Counter)
    for op in oportunidades:
        # Sin `id`, la organización no tiene ninguna: es la fila vacía del LEFT JOIN.
        if op["id"] is None:
            continue
        casilla = _CASILLA.get(op["status"], "abiertas")
        fases[op["organization_id"]][casilla] += 1
        if casilla == "retiradas":
            motivos[op["organization_id"]][op["outcome_reason_code"] or SIN_CODIFICAR] += 1
    hechas = Counter(
        {
            (a["organization_id"], a["semana"], a["de_administrador"]): a["acciones"]
            for a in acciones
        }
    )
    en_equipo = {
        persona["user_id"]
        for org in organizaciones
        if not org["is_personal"]
        for persona in miembros[org["id"]]
    }

    lunes = _lunes(ahora)
    por_semana: defaultdict[date, set[int]] = defaultdict(set)
    lista: list[OrganizacionCliente] = []
    activas = paradas = omitidas = 0
    for org in organizaciones:
        gente, fase = miembros[org["id"]], fases[org["id"]]
        # Tener una alerta no cuenta como trabajo: al guardar tecnologías se crea sola.
        if not gente or (org["is_personal"] and not fase and org["owner_user_id"] in en_equipo):
            omitidas += 1
            continue
        propietario = next((p for p in gente if p["user_id"] == org["owner_user_id"]), None)
        interna = bool(propietario and propietario["is_admin"])
        usos = (instante_utc(p["ultimo_uso"]) for p in gente if interna or not p["is_admin"])
        ultima = max(filter(None, usos), default=None)
        dias = _dias_sin_entrar(ultima, instante_utc(org["created_at"]), ahora)
        ajustes = ajustes_guardados(org["settings"], org["id"])
        tiene_ambito = bool(ajustes.tecnologias or ajustes.cpvs)
        semanas = [
            hechas[org["id"], dia, False] + (hechas[org["id"], dia, True] if interna else 0)
            for dia in lunes
        ]
        if not interna:
            activas += ultima is not None and ahora - ultima < timedelta(days=DIAS_ACTIVA)
            paradas += dias >= DIAS_PARADA
            for dia, n in zip(lunes, semanas, strict=True):
                if n:
                    por_semana[dia].add(org["id"])
        lista.append(
            OrganizacionCliente(
                id=org["id"],
                nombre=org["name"],
                personal=org["is_personal"],
                interna=interna,
                propietario_id=propietario["user_id"] if propietario else None,
                propietario=propietario["nombre"] if propietario else None,
                miembros=[_persona(p) for p in gente],
                invitaciones=org["invitaciones"],
                ultima_actividad=ultima.isoformat() if ultima else None,
                paso=_paso(
                    ultima=ultima,
                    tiene_ambito=tiene_ambito,
                    reglas_activas=org["reglas_activas"],
                    oportunidades=fase.total(),
                ),
                senales=[] if interna else _senales(org, fase, dias, ahora),
                tiene_ambito=tiene_ambito,
                reglas_activas=org["reglas_activas"],
                avisos=org["avisos"],
                avisos_usados=org["avisos_usados"],
                oportunidades=OportunidadesCliente.model_validate(fase),
                retiradas_por_motivo=[
                    MotivoRetirada(motivo=motivo, n=n)
                    for motivo, n in motivos[org["id"]].most_common()
                ],
                acciones=semanas,
            )
        )

    # Las señales primero; las internas, que no son clientes, al final.
    lista.sort(key=lambda org: (org.interna, -len(org.senales), org.nombre.casefold()))
    return PanelClientes(
        resumen=ResumenClientes(
            total=sum(not org.interna for org in lista), activas=activas, paradas=paradas
        ),
        piloto=_piloto(por_semana, lunes),
        organizaciones=lista[:MAX_ORGANIZACIONES],
        truncado=len(lista) > MAX_ORGANIZACIONES,
        sin_abrir=[_persona(p) for p in miembros[None]],
        omitidas=omitidas,
        generado_at=ahora.isoformat(),
    )


def get_panel_clientes() -> PanelClientes:
    ahora = datetime.now(UTC)
    metricas = ProductMetricsRepository()
    # Cruza organizaciones a propósito (ADR-034 §D): sin esto, una petición acotada vería una.
    with tenant_scope(None), lecturas_agrupadas():
        return componer(
            OrganizationRepository().resumen_por_organizacion(dias_avisos=DIAS_AVISOS),
            metricas.personas(),
            metricas.pursuit_rows(),
            metricas.acciones_por_semana(_lunes(ahora)[0]),
            ahora=ahora,
        )
