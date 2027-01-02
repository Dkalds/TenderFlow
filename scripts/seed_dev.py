"""Seed de datos de desarrollo para Outvey.

Inserta datos mínimos para que el entorno local arranque sin errores 404 en la UI:
  - Schema inicializado (alembic upgrade head o init_db)
  - ~20 licitaciones de ejemplo vía upsert_licitaciones_with_history (camino real)
  - Adjudicaciones de ejemplo vía replace_adjudicaciones_batch
  - Usuario demo (demo@outvey.dev / demo1234!) + API key (impresa en stdout)
  - Usuario admin (admin@outvey.dev / admin1234!) con is_admin activo
  - Con --with-predicciones: filas sintéticas en predicciones_baja (marca demo=True)

Uso:
    python scripts/seed_dev.py
    python scripts/seed_dev.py --with-predicciones
    python scripts/seed_dev.py --with-predicciones --con-comparables  # capturas de la portada
    python scripts/seed_dev.py --reset   # trunca datos de seed previos primero

Las licitaciones de seed se identifican por fuente='seed' y llevan el prefijo
'SEED-' en id_externo, por lo que son fácilmente eliminables.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    # Solo para anotar: el import real va dentro de cada paso, tras ajustar sys.path.
    from db.database import Adjudicacion, Licitacion

# Asegurar que el package root está en sys.path cuando se corre como script
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


# ── Datos de ejemplo ──────────────────────────────────────────────────────────


def _dia(offset: int) -> str:
    """Fecha ISO a ``offset`` días de hoy (negativo = pasado).

    Las fechas del seed eran literales fijos, escritos cuando "hoy" era
    principios de julio de 2026: los 12 expedientes ``ADM`` tenían entonces
    plazo futuro y los 3 ``ADJ`` plazo pasado, que es la forma que documenta
    ``web/e2e/fixtures.ts`` ("12 en ADM —puntuables— y 3 en ADJ, que el ranking
    descarta por cerrados").

    Mientras el Radar filtraba solo por estado eso daba igual. Desde que
    ``scoring_candidates`` exige además plazo vivo, cada literal que vence saca
    un expediente del ranking: el 2026-08-11 se cayó ``SEED-2026-008`` y con él
    el E2E que lo busca, y el 2026-08-26 se habría quedado vacío del todo.

    Los offsets reproducen exactamente los intervalos originales respecto a
    aquel "hoy", así que el corpus mantiene su forma —mismo orden, misma
    separación entre publicación y plazo— y deja de caducar.

    En UTC y no en hora local, como el resto del fichero: si no, sembrar y
    comprobar a distinta hora del día podría dar días distintos según la zona
    de quien lo ejecute.
    """
    return (datetime.now(UTC).date() + timedelta(days=offset)).isoformat()


_SAMPLE_LICITACIONES = [
    {
        "id_externo": "SEED-2026-001",
        "titulo": "Suministro de equipos informáticos para administración pública",
        "descripcion": "Adquisición de ordenadores, monitores y periféricos para oficinas.",
        "organo_contratacion": "Ministerio de Hacienda",
        "importe": 485000.00,
        "cpv": "30213000",
        "tipo_contrato": "Suministro",
        "estado": "ADM",
        "fecha_publicacion": _dia(-34),
        "fecha_limite": _dia(10),
        "ccaa": "Madrid",
        "provincia": "Madrid",
        "tecnologia": "hardware",
        "ml_proba": 0.82,
    },
    {
        "id_externo": "SEED-2026-002",
        "titulo": "Desarrollo y mantenimiento de plataforma de gestión documental",
        "descripcion": "Servicio de desarrollo de software para gestión de expedientes.",
        "organo_contratacion": "Junta de Andalucía",
        "importe": 1200000.00,
        "cpv": "72212000",
        "tipo_contrato": "Servicios",
        "estado": "ADM",
        "fecha_publicacion": _dia(-30),
        "fecha_limite": _dia(15),
        "ccaa": "Andalucía",
        "provincia": "Sevilla",
        "tecnologia": "software",
        "ml_proba": 0.91,
    },
    {
        "id_externo": "SEED-2026-003",
        "titulo": "Consultoría de transformación digital y cloud",
        "descripcion": "Asesoramiento estratégico para migración a infraestructura cloud.",
        "organo_contratacion": "Generalitat de Catalunya",
        "importe": 750000.00,
        "cpv": "72220000",
        "tipo_contrato": "Servicios",
        "estado": "ADM",
        "fecha_publicacion": _dia(-25),
        "fecha_limite": _dia(20),
        "ccaa": "Cataluña",
        "provincia": "Barcelona",
        "tecnologia": "cloud",
        "ml_proba": 0.87,
    },
    {
        "id_externo": "SEED-2026-004",
        "titulo": "Servicios de ciberseguridad y auditoría de sistemas",
        "descripcion": "Auditoría de seguridad, pentesting y gestión de vulnerabilidades.",
        "organo_contratacion": "Ayuntamiento de Madrid",
        "importe": 320000.00,
        "cpv": "72315000",
        "tipo_contrato": "Servicios",
        "estado": "ADJ",
        "fecha_publicacion": _dia(-51),
        "fecha_limite": _dia(-5),
        "ccaa": "Madrid",
        "provincia": "Madrid",
        "tecnologia": "seguridad",
        "ml_proba": 0.95,
    },
    {
        "id_externo": "SEED-2026-005",
        "titulo": "Mantenimiento de infraestructura de red y comunicaciones",
        "descripcion": "Gestión, monitorización y soporte de redes corporativas.",
        "organo_contratacion": "Diputación de Valencia",
        "importe": 180000.00,
        "cpv": "32412000",
        "tipo_contrato": "Servicios",
        "estado": "ADM",
        "fecha_publicacion": _dia(-20),
        "fecha_limite": _dia(27),
        "ccaa": "Comunitat Valenciana",
        "provincia": "Valencia",
        "tecnologia": "redes",
        "ml_proba": 0.76,
    },
    {
        "id_externo": "SEED-2026-006",
        "titulo": "Licencias de software de oficimática y productividad",
        "descripcion": "Adquisición de licencias corporativas para suite ofimática.",
        "organo_contratacion": "Gobierno de Aragón",
        "importe": 95000.00,
        "cpv": "48310000",
        "tipo_contrato": "Suministro",
        "estado": "ADM",
        "fecha_publicacion": _dia(-15),
        "fecha_limite": _dia(26),
        "ccaa": "Aragón",
        "provincia": "Zaragoza",
        "tecnologia": "software",
        "ml_proba": 0.68,
    },
    {
        "id_externo": "SEED-2026-007",
        "titulo": "Servicio de soporte técnico y helpdesk TIC",
        "descripcion": "Atención a usuarios, resolución de incidencias y gestión de activos TIC.",
        "organo_contratacion": "Comunidad de Madrid",
        "importe": 420000.00,
        "cpv": "72611000",
        "tipo_contrato": "Servicios",
        "estado": "ADM",
        "fecha_publicacion": _dia(-17),
        "fecha_limite": _dia(23),
        "ccaa": "Madrid",
        "provincia": "Madrid",
        "tecnologia": "soporte",
        "ml_proba": 0.79,
    },
    {
        "id_externo": "SEED-2026-008",
        "titulo": "Implantación de sistema ERP para gestión municipal",
        "descripcion": "Despliegue, configuración y formación en plataforma ERP.",
        "organo_contratacion": "Ayuntamiento de Bilbao",
        "importe": 890000.00,
        "cpv": "72263000",
        "tipo_contrato": "Servicios",
        "estado": "ADM",
        "fecha_publicacion": _dia(-13),
        "fecha_limite": _dia(36),
        "ccaa": "País Vasco",
        "provincia": "Vizcaya",
        "tecnologia": "ERP",
        "ml_proba": 0.88,
    },
    {
        "id_externo": "SEED-2026-009",
        "titulo": "Adquisición de servidores y almacenamiento para CPD",
        "descripcion": "Hardware para centro de procesamiento de datos regional.",
        "organo_contratacion": "Xunta de Galicia",
        "importe": 1100000.00,
        "cpv": "48820000",
        "tipo_contrato": "Suministro",
        "estado": "ADJ",
        "fecha_publicacion": _dia(-46),
        "fecha_limite": _dia(-10),
        "ccaa": "Galicia",
        "provincia": "A Coruña",
        "tecnologia": "infraestructura",
        "ml_proba": 0.93,
    },
    {
        "id_externo": "SEED-2026-010",
        "titulo": "Desarrollo de app móvil para servicios ciudadanos",
        "descripcion": "Aplicación iOS/Android para trámites y notificaciones administrativas.",
        "organo_contratacion": "Ajuntament de Barcelona",
        "importe": 340000.00,
        "cpv": "72212460",
        "tipo_contrato": "Servicios",
        "estado": "ADM",
        "fecha_publicacion": _dia(-10),
        "fecha_limite": _dia(31),
        "ccaa": "Cataluña",
        "provincia": "Barcelona",
        "tecnologia": "móvil",
        "ml_proba": 0.84,
    },
    {
        "id_externo": "SEED-2026-011",
        "titulo": "Servicios de impresión y gestión documental centralizada",
        "descripcion": "Renting de equipos multifunción y software de gestión de impresión.",
        "organo_contratacion": "Junta de Extremadura",
        "importe": 145000.00,
        "cpv": "79810000",
        "tipo_contrato": "Servicios",
        "estado": "ADM",
        "fecha_publicacion": _dia(-7),
        "fecha_limite": _dia(34),
        "ccaa": "Extremadura",
        "provincia": "Badajoz",
        "tecnologia": "impresion",
        "ml_proba": 0.61,
        # Uno abierto: sin ninguno, Licitaciones no ofrece «Marcos y SDA».
        "sistema_contratacion": "marco",
    },
    {
        "id_externo": "SEED-2026-012",
        "titulo": "Plataforma de videoconferencia y colaboración remota",
        "descripcion": "Licencias y soporte para herramientas de trabajo en remoto.",
        "organo_contratacion": "Govern de les Illes Balears",
        "importe": 78000.00,
        "cpv": "64216000",
        "tipo_contrato": "Servicios",
        "estado": "ADM",
        "fecha_publicacion": _dia(-5),
        "fecha_limite": _dia(41),
        "ccaa": "Illes Balears",
        "provincia": "Palma",
        "tecnologia": "comunicaciones",
        "ml_proba": 0.72,
    },
    {
        "id_externo": "SEED-2026-013",
        "titulo": "Auditoría y certificación ISO 27001 de sistemas de información",
        "descripcion": "Proceso de certificación de seguridad de la información.",
        "organo_contratacion": "Ministerio de Defensa",
        "importe": 62000.00,
        "cpv": "79212200",
        "tipo_contrato": "Servicios",
        "estado": "ADJ",
        "fecha_publicacion": _dia(-41),
        "fecha_limite": _dia(-15),
        "ccaa": "Madrid",
        "provincia": "Madrid",
        "tecnologia": "seguridad",
        "ml_proba": 0.97,
    },
    {
        "id_externo": "SEED-2026-014",
        "titulo": "Solución de backup y recuperación ante desastres",
        "descripcion": "Infraestructura y software de backup para continuidad de negocio.",
        "organo_contratacion": "Gobierno de Canarias",
        "importe": 230000.00,
        "cpv": "72253200",
        "tipo_contrato": "Servicios",
        "estado": "ADM",
        "fecha_publicacion": _dia(-4),
        "fecha_limite": _dia(46),
        "ccaa": "Canarias",
        "provincia": "Las Palmas",
        "tecnologia": "backup",
        "ml_proba": 0.81,
        # La ficha de CU-35 (`web/e2e/recorrido-ficha-decidir.spec.ts`) necesita
        # un requisito publicado: sin él, Requisitos solo enseña su estado vacío.
        # El volumen pedido es 2 veces el valor estimado, por encima del tope
        # del art. 87.1.a) LCSP, así que también da el indicio.
        "valor_estimado": 230000.00,
        "solvencia": [
            {
                "orden": 1,
                "clase": "economica",
                "tipo_codigo": "5",
                "descripcion": "Volumen anual de negocios del mejor ejercicio de los tres últimos",
                "umbral_importe": 460000.00,
                "moneda": "EUR",
            }
        ],
    },
    {
        "id_externo": "SEED-2026-015",
        "titulo": "Formación en ciberseguridad para empleados públicos",
        "descripcion": "Cursos online y presenciales de concienciación en seguridad TIC.",
        "organo_contratacion": "Instituto Nacional de Administración Pública",
        "importe": 55000.00,
        "cpv": "80533100",
        "tipo_contrato": "Servicios",
        "estado": "ADM",
        "fecha_publicacion": _dia(-2),
        "fecha_limite": _dia(51),
        "ccaa": "Madrid",
        "provincia": "Madrid",
        "tecnologia": "formacion",
        "ml_proba": 0.69,
    },
]

# Las fechas van en `_dia()` por el mismo motivo que las de las licitaciones,
# y además por uno propio: cada adjudicación pertenece a uno de los tres
# expedientes ``ADJ``, cuyo plazo ya se mueve con el calendario. Dejarlas fijas
# las descolgaba de su licitación un día más cada día, hasta el absurdo de
# adjudicar un contrato antes de que cerrara su propio plazo de presentación
# (el 2026-08-12 ya iban 37, 31 y 33 días por delante). Los offsets conservan
# la separación original entre plazo y adjudicación: +1, +7 y +5 días.
_SAMPLE_ADJUDICACIONES = [
    # ADJ-004 — plazo en _dia(-5)
    {
        "licitacion_id": "SEED-2026-004",
        "adjudicatario": "SecureTech Solutions S.L.",
        "importe": 310000.00,
        "fecha": _dia(-4),
    },
    # ADJ-009 — plazo en _dia(-10)
    {
        "licitacion_id": "SEED-2026-009",
        "adjudicatario": "Servidores Ibéricos S.A.",
        "importe": 1050000.00,
        "fecha": _dia(-3),
    },
    # ADJ-013 — plazo en _dia(-15)
    {
        "licitacion_id": "SEED-2026-013",
        "adjudicatario": "CertISO Consultoría",
        "importe": 58000.00,
        "fecha": _dia(-10),
    },
]

# Contratos de ERP ya adjudicados, comparables con SEED-2026-008: los siembra solo
# `--con-comparables`, porque el E2E cuenta con que el seed normal trae quince.
# Cada fila: (órgano, provincia, presupuesto, baja %, ofertas recibidas,
# adjudicataria, días desde la adjudicación). Las empresas llevan «Demo» en el
# nombre: salen en las capturas de la portada y no deben parecer reales.
_CAPTURA = "SEED-2026-008"
_ERP = "Implantación de sistema ERP para gestión municipal"
_COMPARABLES_ERP = [
    # El contrato anterior de Bilbao: de ahí sale «quién lo tiene hoy».
    ("Ayuntamiento de Bilbao", "Vizcaya", 610000, 11.5, 4, "Demo Cantábrico Software S.L.", 690),
    ("Ayuntamiento de Getxo", "Vizcaya", 240000, 14.2, 5, "Demo Cantábrico Software S.L.", 60),
    ("Ayuntamiento de Barakaldo", "Vizcaya", 318000, 9.8, 3, "Demo Cantábrico Software S.L.", 130),
    ("Diputación Foral de Bizkaia", "Vizcaya", 720000, 12.6, 4, "Demo Norte Sistemas S.A.", 175),
    ("Ayuntamiento de Vitoria-Gasteiz", "Álava", 405000, 16.4, 6, "Demo Norte Sistemas S.A.", 220),
    ("Diputación Foral de Álava", "Álava", 350000, 8.1, 2, "Demo Ebro Consultoría S.L.", 265),
    ("Ayuntamiento de Irun", "Guipúzcoa", 188000, 17.3, 5, "Demo Ebro Consultoría S.L.", 310),
    ("Ayuntamiento de Donostia", "Guipúzcoa", 460000, 13.0, 4, "Demo Norte Sistemas S.A.", 355),
    ("Ayuntamiento de Eibar", "Guipúzcoa", 126000, 6.5, 1, "Demo Meseta Integración S.L.", 400),
    ("Ayuntamiento de Durango", "Vizcaya", 142000, 15.1, 3, "Demo Meseta Integración S.L.", 445),
    ("Ayuntamiento de Basauri", "Vizcaya", 205000, 12.0, 4, "Demo Cantábrico Software S.L.", 500),
    ("Ayuntamiento de Tolosa", "Guipúzcoa", 98000, 10.4, 2, "Demo Litoral Servicios S.L.", 560),
]
# Relleno abierto: por debajo de 50 importes vivos el Radar avisa de que compara
# contra el histórico (`_MIN_IMPORTES_UNIVERSO`).
_ABIERTOS = 40
_TITULOS_ABIERTOS = [
    ("Mantenimiento de la plataforma de tramitación electrónica", "72267000"),
    ("Suministro de licencias de ofimática en la nube", "48310000"),
    ("Servicio de soporte a usuarios y puesto de trabajo", "72611000"),
    ("Renovación de la electrónica de red", "32420000"),
    ("Migración del portal institucional", "72413000"),
    ("Servicio gestionado de copias de seguridad", "72910000"),
    ("Desarrollo de cuadros de mando para dirección", "72212482"),
]
_ORGANOS_ABIERTOS = [
    ("Ayuntamiento de Zaragoza", "Aragón", "Zaragoza"),
    ("Ayuntamiento de Sevilla", "Andalucía", "Sevilla"),
    ("Ayuntamiento de Valencia", "Comunitat Valenciana", "Valencia"),
    ("Ayuntamiento de Vigo", "Galicia", "Pontevedra"),
    ("Ayuntamiento de Valladolid", "Castilla y León", "Valladolid"),
]


# ── Helpers ───────────────────────────────────────────────────────────────────


def _build_licitacion(d: dict[str, Any]) -> Licitacion:
    from db.database import CondicionesCodice, Licitacion, RequisitoSolvencia

    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    solvencia = [RequisitoSolvencia(**r) for r in d.get("solvencia", [])]
    return Licitacion(
        valor_estimado=d.get("valor_estimado"),
        # `None` y no condiciones vacías: así el upsert no toca las de las que
        # no traen ninguna, como un conector que no lee CODICE.
        condiciones=CondicionesCodice(solvencia=solvencia) if solvencia else None,
        id_externo=d["id_externo"],
        titulo=d["titulo"],
        descripcion=d.get("descripcion"),
        organo_contratacion=d.get("organo_contratacion"),
        importe=d.get("importe"),
        cpv=d.get("cpv"),
        tipo_contrato=d.get("tipo_contrato"),
        sistema_contratacion=d.get("sistema_contratacion"),
        estado=d.get("estado"),
        fecha_publicacion=d.get("fecha_publicacion"),
        fecha_limite=d.get("fecha_limite"),
        ccaa=d.get("ccaa"),
        provincia=d.get("provincia"),
        tecnologia=d.get("tecnologia"),
        ml_proba=d.get("ml_proba"),
        fuente="seed",
        fecha_extraccion=now,
    )


def _build_adjudicacion(d: dict[str, Any]) -> Adjudicacion:
    from db.database import Adjudicacion

    # Los nombres del dict de ejemplo (`adjudicatario`, `importe`, `fecha`) no
    # son los de la dataclass: se traducen aquí en vez de renombrar los datos,
    # que es como los lee quien edita el seed.
    return Adjudicacion(
        licitacion_id=d["licitacion_id"],
        nombre=d["adjudicatario"],
        importe_adjudicado=d.get("importe"),
        fecha_adjudicacion=d.get("fecha"),
    )


# ── Pasos del seed ────────────────────────────────────────────────────────────


def step_init_db() -> None:
    """Inicializa el schema (idempotente)."""
    from db.database import init_db

    init_db()
    print("[seed] Schema inicializado (init_db OK)")


def step_reset(verbose: bool = True) -> None:
    """Elimina datos de seed previos (fuente='seed' + predicciones demo)."""
    from db.semillas import borrar_semilla_dev

    borrar_semilla_dev()
    if verbose:
        print("[seed] Datos de seed previos eliminados")


def step_licitaciones() -> int:
    """Upsert de licitaciones de ejemplo usando el camino real."""
    from db.database import upsert_licitaciones_with_history

    items = [_build_licitacion(d) for d in _SAMPLE_LICITACIONES]
    result = upsert_licitaciones_with_history(items, "seed")
    # `inserted`/`modified`/`unchanged` son listas de id_externo, no conteos:
    # sumarlas concatenaba y el mensaje escupía los 15 ids tres veces.
    nuevas, actualizadas, iguales = (
        len(result.inserted),
        len(result.modified),
        len(result.unchanged),
    )
    total = nuevas + actualizadas + iguales
    print(
        f"[seed] Licitaciones: {nuevas} nuevas, "
        f"{actualizadas} actualizadas, {iguales} sin cambios ({total} total)"
    )
    return total


def step_adjudicaciones() -> None:
    """Inserta adjudicaciones de ejemplo usando replace_adjudicaciones_batch."""
    from db.database import replace_adjudicaciones_batch

    by_licitacion: dict[str, list[Adjudicacion]] = {}
    for d in _SAMPLE_ADJUDICACIONES:
        adj = _build_adjudicacion(d)
        by_licitacion.setdefault(str(d["licitacion_id"]), []).append(adj)
    replace_adjudicaciones_batch(by_licitacion)
    total = sum(len(v) for v in by_licitacion.values())
    print(f"[seed] Adjudicaciones: {total} insertadas")


def step_superficie_publica() -> int:
    """Refresca `licitaciones_canonicas` para que la superficie pública exista.

    Es una **vista materializada** (`v94`), no una vista: sembrar filas en
    `licitaciones` no la cambia. En producción la refresca el paso
    `aggregates_precompute` al final de cada pasada de ingesta, pero el seed no
    ejecuta pipeline, así que hasta ahora dejaba la superficie pública vacía.

    Lo que eso significaba: `/licitaciones` llamaba a `notFound()` —«un índice
    sin nada que indexar es contenido delgado»— y las seis páginas públicas se
    servían como 404 sobre una base recién sembrada. Nadie lo notó porque el
    E2E que recorre esa superficie se saltaba en las PR; la primera vez que
    corrió de verdad (2026-09-08) falló justo ahí, diciendo «el índice público
    no lista ninguna CCAA», que era exactamente el caso.

    Devuelve las filas publicables. Si sale 0 con licitaciones sembradas, el
    problema es el umbral de sustancia de la vista, no este paso — y el número
    lo dice en vez de callarlo.
    """
    from db.repositories.publico import refrescar_vista_canonicas

    filas = refrescar_vista_canonicas()
    print(f"[seed] Superficie pública: {filas} licitaciones canónicas publicables")
    return filas


def step_usuario_demo() -> tuple[int, str]:
    """Crea usuario demo y devuelve (user_id, raw_api_key).

    Idempotente: si el usuario ya existe lo reutiliza.
    """
    import argon2

    from db.users import create_user, get_user_by_email

    email = "demo@outvey.dev"
    existing = get_user_by_email(email)
    if existing:
        user_id: int = int(existing["id"])
        print(f"[seed] Usuario demo ya existe (id={user_id})")
    else:
        ph = argon2.PasswordHasher()
        password_hash = ph.hash("demo1234!")
        user_id = create_user(
            email=email,
            password_hash=password_hash,
            display_name="Demo User",
        )
        print(f"[seed] Usuario demo creado (id={user_id}, email={email})")

    # Crear API key. Por `create_api_key`, el único camino que emite claves:
    # el INSERT a mano que había aquí la dejaba sin dueño y sin caducidad, y
    # con SHA-256 plano, que no casa si `API_HMAC_SECRET` está definido. El
    # scope `*` es el que le daba el default de la columna.
    from api.auth import create_api_key

    raw_key = create_api_key("seed-demo-key", user_id=user_id, scopes="*")
    print(f"[seed] API key demo: {raw_key}")
    return user_id, raw_key


def step_usuario_admin() -> int:
    """Crea el usuario admin de desarrollo y devuelve su ``user_id``.

    Los tests E2E necesitan un usuario con ``is_admin`` para ejercitar las rutas
    de administración por el camino de éxito: el usuario demo no es admin, así
    que sin este segundo usuario esas páginas solo se pueden verificar en su
    estado "Acceso restringido". El fuzzer del contrato API usa la misma cuenta
    como dueña de su clave para alcanzar los endpoints con scope ``admin``.

    Idempotente: si el usuario ya existe lo reutiliza y se limita a re-aplicar
    el flag.
    """
    import argon2

    from db.users import create_user, get_user_by_email, set_admin_by_email

    email = "admin@outvey.dev"
    existing = get_user_by_email(email)
    if existing:
        user_id: int = int(existing["id"])
        print(f"[seed] Usuario admin ya existe (id={user_id})")
    else:
        ph = argon2.PasswordHasher()
        user_id = create_user(
            email=email,
            password_hash=ph.hash("admin1234!"),
            display_name="Admin User",
        )
        print(f"[seed] Usuario admin creado (id={user_id}, email={email})")

    set_admin_by_email(email, is_admin=True)
    return user_id


def step_predicciones(licitacion_ids: list[str]) -> None:
    """Inserta filas sintéticas en predicciones_baja para los ids dados."""
    from db.database import now_utc_iso
    from db.semillas import upsert_predicciones_demo

    now = now_utc_iso()
    rows = [
        (lid, 0.05 + i * 0.03, 0.12 + i * 0.03, 0.22 + i * 0.03, 0, now)
        for i, lid in enumerate(licitacion_ids)
    ]
    upsert_predicciones_demo(rows)
    print(f"[seed] Predicciones demo insertadas: {len(rows)} filas")


def step_comparables(user_id: int) -> None:
    """Lo que le falta al seed para que el Radar y la ficha salgan sin avisos.

    Histórico del CPV de SEED-2026-008 y su fórmula de precio, relleno abierto,
    señal técnica y el perfil del usuario demo. Es el estado que enseñan las
    capturas de la portada (`web/e2e/capturas-landing.spec.ts`).
    """
    from db.database import (
        Adjudicacion,
        now_utc_iso,
        replace_adjudicaciones_batch,
        upsert_licitaciones_with_history,
    )
    from db.repositories.ml_dataset import guardar_scores_tecnologia
    from db.repositories.organizations import OrganizationRepository
    from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
    from db.repositories.user_profiles import upsert_user_profile
    from db.semillas import upsert_predicciones_demo
    from services.rag.fact_sheet import EXTRACTION_VERSION
    from shared.tender_facts import EvidenceRef, PriceFormulaFact, TenderFactSheet

    licitaciones: list[Licitacion] = []
    adjudicaciones: dict[str, list[Adjudicacion]] = {}
    for i, (organo, provincia, importe, baja, ofertas, empresa, dias) in enumerate(
        _COMPARABLES_ERP, start=1
    ):
        id_externo = f"SEED-COMP-{i:03d}"
        licitaciones.append(
            _build_licitacion(
                {
                    "id_externo": id_externo,
                    "titulo": _ERP,
                    "descripcion": "ERP económico-financiero para entidades locales.",
                    "organo_contratacion": organo,
                    "importe": importe,
                    "cpv": "72263000",
                    "tipo_contrato": "Servicios",
                    "estado": "ADJ",
                    "fecha_publicacion": _dia(-dias - 75),
                    "fecha_limite": _dia(-dias - 45),
                    "ccaa": "País Vasco",
                    "provincia": provincia,
                    "tecnologia": "ERP",
                    "ml_proba": 0.88,
                }
            )
        )
        adjudicaciones[id_externo] = [
            Adjudicacion(
                licitacion_id=id_externo,
                nombre=empresa,
                importe_adjudicado=round(importe * (1 - baja / 100), 2),
                fecha_adjudicacion=_dia(-dias),
                n_ofertas_recibidas=ofertas,
            )
        ]
    for i in range(_ABIERTOS):
        titulo, cpv = _TITULOS_ABIERTOS[i % len(_TITULOS_ABIERTOS)]
        organo, ccaa, provincia = _ORGANOS_ABIERTOS[i % len(_ORGANOS_ABIERTOS)]
        licitaciones.append(
            _build_licitacion(
                {
                    "id_externo": f"SEED-ABIERTO-{i + 1:03d}",
                    "titulo": titulo,
                    "descripcion": titulo,
                    "organo_contratacion": organo,
                    "importe": 45000 + 17500 * (i % 23),
                    "cpv": cpv,
                    "tipo_contrato": "Servicios",
                    "estado": "PUB",
                    "fecha_publicacion": _dia(-3 - i % 12),
                    "fecha_limite": _dia(8 + i % 25),
                    "ccaa": ccaa,
                    "provincia": provincia,
                    "tecnologia": "software",
                    "ml_proba": 0.7,
                }
            )
        )
    # `ADM` no es un estado de la fuente: la ficha lo enseñaría en crudo.
    licitaciones += [
        _build_licitacion({**d, "estado": "PUB"})
        for d in _SAMPLE_LICITACIONES
        if d["estado"] == "ADM"
    ]
    # Las bajas solo se comparan entre presupuestos que dicen ser sin IVA.
    for lic in licitaciones:
        lic.importe_tipo, lic.importe_base_sin_iva = "sin_iva", lic.importe
    upsert_licitaciones_with_history(licitaciones, "seed")
    replace_adjudicaciones_batch(adjudicaciones)
    guardar_scores_tecnologia(
        scores=[
            (lic.id_externo, lic.tecnologia, lic.ml_proba, 0.5)
            for lic in licitaciones
            if lic.tecnologia and lic.ml_proba is not None
        ],
        sin_score=[],
    )
    # En línea con las bajas de arriba; la del seed normal es una escalera por posición.
    upsert_predicciones_demo([(_CAPTURA, 0.068, 0.124, 0.181, 0, now_utc_iso())])
    # La fórmula de precio que el simulador necesita para dar puntos.
    formula = PriceFormulaFact(
        description="El precio se puntúa en proporción a la baja mayor",
        confidence=1,
        formula_type="proporcional_inversa",
        max_points=40,
        umbral_temeridad=0.25,
        umbral_temeridad_sobre="presupuesto",
        # Sin una cita que escriba sus cifras, el simulador no las usa.
        evidence=[
            EvidenceRef(
                documento_id=1,
                page_number=1,
                quote="Precio: hasta 40 puntos. Temeraria: baja superior al 25 %.",
            )
        ],
    )
    TenderFactSheetsRepository().upsert(
        licitacion_id=_CAPTURA,
        status="extracted",
        extraction_version=EXTRACTION_VERSION,
        model=None,
        facts=TenderFactSheet(price_formula=[formula]).model_dump(mode="json"),
        field_count=1,
        evidence_count=0,
    )
    organizacion = OrganizationRepository().ensure_personal_organization(user_id)
    upsert_user_profile(
        {"cpvs": ["72263000"], "afinidad_keywords": ["ERP", "gestión municipal"]},
        organizacion["id"],
        user_id=user_id,
    )
    print(
        f"[seed] Comparables: {len(adjudicaciones)} contratos adjudicados, "
        f"{_ABIERTOS} abiertos, señal técnica y perfil"
    )


# ── Entry point ───────────────────────────────────────────────────────────────


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed de datos de desarrollo")
    parser.add_argument(
        "--with-predicciones",
        action="store_true",
        help="Insertar filas sintéticas en predicciones_baja (mata el 404 de la UI)",
    )
    parser.add_argument(
        "--con-comparables",
        action="store_true",
        help="Añadir histórico, señal técnica y perfil (para las capturas de la portada)",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Eliminar datos de seed previos antes de insertar",
    )
    args = parser.parse_args()

    print("== Outvey seed_dev ==\n")

    try:
        step_init_db()

        if args.reset:
            step_reset()

        n = step_licitaciones()
        step_adjudicaciones()
        user_id, _ = step_usuario_demo()
        step_usuario_admin()

        if args.with_predicciones:
            ids = [str(d["id_externo"]) for d in _SAMPLE_LICITACIONES]
            step_predicciones(ids)
        if args.con_comparables:
            step_comparables(user_id)
        # Después de insertar y antes de dar el seed por bueno: la vista es
        # materializada y sin refrescarla la superficie pública no existe.
        step_superficie_publica()

        print(
            f"\n[seed] Completado: {n} licitaciones de ejemplo listas.\n"
            "       Arranca la API con `make api` y accede a http://localhost:8080/docs"
        )
        if args.with_predicciones:
            print("       Predicciones demo disponibles en /api/v1/predicciones/baja")
        return 0

    except Exception as exc:
        print(f"\n[seed] ERROR: {exc}", file=sys.stderr)
        import traceback

        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
