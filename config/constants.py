"""Constantes de dominio del proyecto: URLs, prefijos CPV y campos de histórico.

Consumidores: ``scraper.atom_live``, ``scraper.bulk_downloader``, ``db.database``.
"""

from __future__ import annotations

# CPV codes relevantes (servicios TI / software). Corroboran las keywords
# ambiguas de la puerta tecnológica y son la población del clasificador: no
# se amplían sin reentrenar.
CPV_PREFIXES_TI = [
    "72",  # Servicios TI
    "48",  # Paquetes de software
]

# Universo de ingesta: un aviso con algún CPV de estas divisiones se guarda
# aunque el título no case con el diccionario (`cpv_ti_universe`, sin
# `tecnologia`), en todas las fuentes con CPV. La 32 (equipos de radio,
# televisión, comunicaciones y telecomunicaciones) entró el 2026-10-30; no
# corrobora keywords ambiguas, porque «seguridad perimetral» con CCTV
# (32323500) es justo el falso positivo que la regla evita.
CPV_PREFIXES_UNIVERSO = [
    *CPV_PREFIXES_TI,
    "32",  # Equipos de radio, TV, comunicaciones y telecomunicaciones
]

# Divisiones de otro sector. Un aviso cuyo CPV **principal** es de una de ellas no es
# tecnología aunque una palabra del título lo parezca: «desarrollo evolutivo» metía un
# avión de patrulla y «sistema de almacenamiento», contenedores de combustible nuclear
# (`scraper.puerta_tecnologica.es_de_otro_sector`). Fuera a propósito, porque llevan TI
# de verdad: 30-32, 33 salvo la 336, 35, 38, 44, 48, 500, 503, 504, 508, 51, 635, 64,
# 71-73, 75, 79, 80, 92 y 98. Salen como mucho 738 filas guardadas y 4.309 M€: es lo
# medido el 2027-01-02 con una regla que salvaba menos.
CPV_PREFIXES_OTRO_SECTOR = (
    "03",  # Agricultura y ganadería
    "09",  # Combustibles y electricidad
    "14",  # Minería
    "15",  # Alimentos
    "16",  # Maquinaria agrícola
    "18",  # Ropa
    "19",  # Textil y cuero
    "22",  # Impresos
    "24",  # Químicos
    "336",  # Medicamentos y reactivos
    "34",  # Vehículos y material de transporte
    "37",  # Deporte e instrumentos musicales
    "39",  # Mobiliario y limpieza
    "41",  # Agua
    "42",  # Maquinaria industrial
    "43",  # Maquinaria de obra
    "45",  # Obras
    "501",  # Mantenimiento de vehículos
    "502",  # Mantenimiento de aeronaves, trenes y carreteras
    "505",  # Mantenimiento de bombas, contadores y maquinaria
    "506",  # Mantenimiento de material de defensa
    "507",  # Mantenimiento de edificios
    "55",  # Hostelería
    "60",  # Transporte
    "631",  # Manipulación y almacenamiento de mercancías
    "637",  # Apoyo al transporte
    "65",  # Distribución de agua, gas y electricidad
    "66",  # Banca y seguros
    "70",  # Inmobiliario
    "76",  # Petróleo y gas
    "77",  # Agricultura y jardinería
    "85",  # Sanidad y asistencia social
    "90",  # Limpieza y residuos
)
# Dentro de esas divisiones, las que sí son informática: navegación aérea (3496), control
# del tráfico (3497), mando y control (4296), redes de telecomunicaciones (45314) y el
# arrendamiento financiero (66114), que en la base solo lleva ordenadores.
CPV_PREFIXES_OTRO_SECTOR_SALVO = ("3496", "3497", "4296", "45314", "66114")

# User agent identificable (buena práctica scraping ético)
USER_AGENT = "TenderflowBot/1.0"

# Feed ATOM en vivo — sindicación paginada de PLACE
PLACE_LIVE_ATOM_URL = (
    "https://contrataciondelsectorpublico.gob.es/sindicacion/sindicacion_643/"
    "licitacionesPerfilesContratanteCompleto3.atom"
)

# Campos clave para detección de cambios (historial)
HISTORY_TRACKED_FIELDS = (
    "importe",
    "estado",
    "fecha_fin",
    "fecha_inicio",
    "fecha_limite",
    "duracion_valor",
    "duracion_unidad",
    "titulo",
    "descripcion",
)
