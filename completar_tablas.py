"""Lectura de data/all.bytes, para los demas scripts."""
import gzip
import json
import struct
from datetime import datetime


def leer_tablas():
    with gzip.open("data/all.bytes") as f:
        datos = f.read()
    pos, tablas = 0, {}

    def bloque():
        nonlocal pos
        largo = struct.unpack_from("<Q", datos, pos)[0]
        pos += 8 + largo
        return datos[pos - largo:pos]

    while pos < len(datos):
        nombre, contenido = bloque().decode(), bloque()
        tablas[nombre] = contenido
    return tablas


TABLAS = leer_tablas()
AHORA = datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def tabla(nombre):
    return json.loads(TABLAS[nombre])["data"] if nombre in TABLAS else []


def unir(ids):
    return "|".join(str(i) for i in ids)
