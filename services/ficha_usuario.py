"""La ficha de una persona para el administrador: si puede entrar, qué tiene y qué se le mandó.

Solo recuentos, fechas y estados. No sale de aquí contenido de oportunidades, ni la
IP de una sesión, ni el correo que tecleó quien falló al entrar.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel

from db.events import envios_por_correo
from db.mcp_oauth import listar_sesiones_usuario
from db.notifications import ultimo_aviso
from db.repositories.audit import AuditRepository
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuits import PursuitRepository
from db.repositories.watchlist import WatchlistRepository
from db.repositories.watchlist_rules import reglas_que_recibe
from db.sessions import list_active_sessions
from db.totp import has_confirmed_totp
from db.users import UsuarioPorId
from observability.mailer import MotivoSupresion
from services.access_grants import acceso_oauth_permitido
from shared.events import CATALOGO

#: Cuántos intentos fallidos y correos enseña la ficha.
_ULTIMOS = 5

#: Días de resúmenes por correo que enseña la ficha.
_DIAS_DE_RESUMENES = 14

_PROVEEDORES = {"google": "Google", "microsoft": "Microsoft"}

_FALLOS = {
    "bad_password": "Contraseña incorrecta",  # pragma: allowlist secret -- texto de pantalla
    "email_not_verified": "Correo sin verificar",
    "access_not_granted": "Sin acceso concedido",
    "email_not_allowed": "Sin acceso concedido",
    "account_deactivated": "Cuenta desactivada",
    "account_other_provider": "La cuenta entra con otro proveedor",
}


class MotivoDeEntrada(BaseModel):
    """Algo que le impide entrar, o que le cierra una de las dos vías."""

    codigo: Literal[
        "desactivada",
        "sin_acceso",
        "sin_credencial",
        "sin_verificar",
        "en_pausa",
        "segundo_factor_bloqueado",
        "correo_suspendido",
    ]
    texto: str


class DiagnosticoDeEntrada(BaseModel):
    """Si hoy puede iniciar sesión con lo que tiene, y lo que conviene saber."""

    puede_entrar: bool
    motivos: list[MotivoDeEntrada]


class IntentoFallido(BaseModel):
    cuando: str
    texto: str


class OrganizacionDeFicha(BaseModel):
    id: int
    nombre: str
    personal: bool
    rol: str
    tiene_tecnologias: bool
    tiene_cpv: bool


class CorreoEnviado(BaseModel):
    cuando: str
    texto: str


class ResumenPorCorreo(BaseModel):
    """Expedientes que se encolaron un día para su correo de alertas."""

    dia: str
    frecuencia: str
    expedientes: int
    pendientes: int


class FichaUsuario(BaseModel):
    """Lo que hace falta para contestar «no entro» o «no me llega nada»."""

    entrada: DiagnosticoDeEntrada
    intentos_fallidos: list[IntentoFallido]
    verificacion_dos_pasos: bool
    sesiones_abiertas: int
    ultimo_uso_de_sesion: str | None
    conexiones_mcp: int
    organizaciones: list[OrganizacionDeFicha]
    reglas_activas: int
    reglas_en_pausa: int
    #: Estado de la oportunidad → cuántas, sumando sus organizaciones.
    oportunidades: dict[str, int]
    ultimo_aviso_en_campana: str | None
    #: Avisos de eventos mandados al momento. Los de contraseña, invitación y
    #: acceso no dejan rastro por persona y no están aquí.
    ultimos_correos: list[CorreoEnviado]
    resumenes: list[ResumenPorCorreo]
    avisos_pendientes: int


def diagnosticar_entrada(
    *,
    activa: bool,
    es_admin: bool,
    concedido: bool,
    con_contrasena: bool,
    proveedor: str | None,
    verificada: bool,
    pausa_s: float,
    segundo_factor_s: float,
    correo_suspendido: MotivoSupresion | None,
) -> DiagnosticoDeEntrada:
    """Las reglas del login, todas a la vez y no la primera que falla.

    ``concedido`` viene de :func:`services.access_grants.acceso_oauth_permitido`, la
    misma función que decide el login. Un administrador entra con contraseña sin
    concesión, pero Google y Microsoft sí se la piden; y a ellos no se les pide que
    el correo esté verificado, porque lo acredita el proveedor.
    """
    if not activa:
        texto = "La cuenta está desactivada. Reactívala para que pueda entrar."
        return DiagnosticoDeEntrada(
            puede_entrar=False, motivos=[MotivoDeEntrada(codigo="desactivada", texto=texto)]
        )
    marca = _PROVEEDORES.get(proveedor or "", proveedor)
    con_acceso = concedido or es_admin
    por_contrasena = con_contrasena and con_acceso and verificada and pausa_s <= 0
    por_proveedor = bool(proveedor) and concedido
    motivos: list[MotivoDeEntrada] = []
    if not con_acceso:
        motivos.append(
            MotivoDeEntrada(
                codigo="sin_acceso",
                texto="Su correo no tiene acceso concedido. Dáselo en «Dar acceso sin solicitud», "
                "en Accesos y claves.",
            )
        )
    elif proveedor and not concedido:
        motivos.append(
            MotivoDeEntrada(
                codigo="sin_acceso",
                texto=f"Su correo no tiene acceso concedido y con {marca} no puede entrar: "
                "como administrador, solo con contraseña.",
            )
        )
    if not con_contrasena and not proveedor:
        motivos.append(
            MotivoDeEntrada(
                codigo="sin_credencial",
                texto="No tiene contraseña ni ha entrado nunca con Google o Microsoft. Mándale "
                "el enlace para crear una contraseña, o que entre con uno de los dos si su "
                "correo es de ahí.",
            )
        )
    if con_contrasena and not verificada:
        motivos.append(
            MotivoDeEntrada(
                codigo="sin_verificar",
                texto="No ha verificado su correo, y sin eso la contraseña no le vale. El enlace "
                "de contraseña también lo verifica.",
            )
        )
    if con_contrasena and pausa_s > 0:
        motivos.append(
            MotivoDeEntrada(
                codigo="en_pausa",
                texto="Hay tantos intentos fallidos con su correo que, desde una red en la que no "
                f"haya entrado antes, tiene que esperar entre intentos (ahora, {_espera(pausa_s)}).",
            )
        )
    if segundo_factor_s > 0:
        motivos.append(
            MotivoDeEntrada(
                codigo="segundo_factor_bloqueado",
                texto="Ha fallado varias veces el código de la verificación en dos pasos. Podrá "
                f"volver a probar en {_espera(segundo_factor_s)}.",
            )
        )
    if correo_suspendido:
        porque = "marcó un correo como no deseado" if correo_suspendido == "queja" else "rebotó"
        motivos.append(
            MotivoDeEntrada(
                codigo="correo_suspendido",
                texto=f"No se le escribe porque su dirección {porque}. No le impide entrar, "
                "pero no le llegan los avisos.",
            )
        )
    return DiagnosticoDeEntrada(
        puede_entrar=(por_contrasena or por_proveedor) and segundo_factor_s <= 0, motivos=motivos
    )


def _espera(segundos: float) -> str:
    return f"{int(segundos)} s" if segundos < 60 else f"{round(segundos / 60)} min"


def _fallo_en_claro(motivo: str | None, proveedor: str | None) -> str:
    texto = _FALLOS.get(motivo or "", "Motivo sin registrar")
    return f"{texto} (con {_PROVEEDORES.get(proveedor, proveedor)})" if proveedor else texto


def componer_ficha(
    user: UsuarioPorId,
    *,
    pausa_s: float,
    segundo_factor_s: float,
    correo_suspendido: MotivoSupresion | None,
) -> FichaUsuario:
    """Reúne lo de cada tabla. Las esperas las calcula la ruta: son reglas del login."""
    user_id = user["id"]
    repo_org = OrganizationRepository()
    organizaciones = []
    for org in repo_org.list_for_user_con_personal(user_id)[0]:
        ajustes = repo_org.get_settings(org["id"])
        organizaciones.append(
            OrganizacionDeFicha(
                id=org["id"],
                nombre=org["name"],
                personal=bool(org["is_personal"]),
                rol=org["role"],
                tiene_tecnologias=bool(ajustes.get("tecnologias")),
                tiene_cpv=bool(ajustes.get("cpvs")),
            )
        )
    reglas = reglas_que_recibe(user_id)
    activas = sum(1 for regla in reglas if regla["active"])
    # Las caducadas salen si su dispositivo aún recibe avisos, pero no están abiertas.
    ahora = datetime.now(UTC).isoformat()
    sesiones = [s for s in list_active_sessions(user_id) if str(s["expires_at"]) > ahora]
    dos_pasos = has_confirmed_totp(user_id)
    desde = (datetime.now(UTC) - timedelta(days=_DIAS_DE_RESUMENES)).isoformat()
    resumenes = [
        ResumenPorCorreo(**fila)
        for fila in WatchlistRepository().resumenes_por_dia(user_id, desde=desde)
    ]
    return FichaUsuario(
        entrada=diagnosticar_entrada(
            activa=user["deactivated_at"] is None,
            es_admin=bool(user["is_admin"]),
            concedido=acceso_oauth_permitido(user["email"] or ""),
            con_contrasena=bool(user["password_hash"]),
            proveedor=user["oauth_provider"],
            verificada=user["email_verified_at"] is not None,
            pausa_s=pausa_s,
            # Sin el alta confirmada, el login no pide el código: fallarlo no deja a nadie fuera.
            segundo_factor_s=segundo_factor_s if dos_pasos else 0.0,
            correo_suspendido=correo_suspendido,
        ),
        intentos_fallidos=[
            IntentoFallido(
                cuando=fallo["cuando"], texto=_fallo_en_claro(fallo["motivo"], fallo["proveedor"])
            )
            for fallo in AuditRepository().fallos_de_entrada(user_id, limit=_ULTIMOS)
        ],
        verificacion_dos_pasos=dos_pasos,
        sesiones_abiertas=len(sesiones),
        ultimo_uso_de_sesion=max((str(s["last_seen_at"]) for s in sesiones), default=None),
        conexiones_mcp=len(listar_sesiones_usuario(user_id)),
        organizaciones=organizaciones,
        reglas_activas=activas,
        reglas_en_pausa=len(reglas) - activas,
        oportunidades=PursuitRepository().recuento_por_estado([o.id for o in organizaciones]),
        ultimo_aviso_en_campana=ultimo_aviso(user_id),
        ultimos_correos=[
            CorreoEnviado(
                cuando=envio["cuando"],
                texto=CATALOGO[envio["tipo"]].titulo
                if envio["tipo"] in CATALOGO
                else envio["tipo"],
            )
            for envio in envios_por_correo(user_id, limit=_ULTIMOS)
        ],
        resumenes=resumenes,
        avisos_pendientes=sum(r.pendientes for r in resumenes),
    )
