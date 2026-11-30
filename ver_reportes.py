"""Muestra los reportes guardados en qalywork.db y dónde está la foto de cada uno.
Solo lee la base de datos (no la modifica). Uso:  python ver_reportes.py
"""

import os
import sqlite3
import sys

DB = os.environ.get("QALYWORK_DB", "qalywork.db")
EVIDENCIAS = os.environ.get("QALYWORK_EVIDENCIAS", "evidencias")
if not os.path.exists(DB):
    sys.exit("No se encontró %s. Ejecuta este script dentro de la carpeta QalyWork-main." % DB)

con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
filas = con.execute("""
    SELECT r.fecha_hora, e.razon_social, u.nombre, u.correo, r.tipo, r.prioridad, r.estado,
           r.area, r.descripcion, ev.url, ev.tamano_kb
    FROM reporte r
    JOIN usuario u ON u.id_usuario = r.id_usuario
    JOIN empresa e ON e.id_empresa = r.id_empresa
    LEFT JOIN evidencia ev ON ev.id_reporte = r.id_reporte
    ORDER BY r.fecha_hora
""").fetchall()
con.close()

print("Base de datos: %s" % os.path.abspath(DB))
print("Carpeta de fotos: %s" % os.path.abspath(EVIDENCIAS))
print("Reportes guardados: %d\n" % len(filas))
for i, (fecha, empresa, nombre, correo, tipo, prio, estado, area, desc, url, kb) in enumerate(filas, 1):
    print("%d. %s | %s" % (i, fecha, empresa))
    print("   Autor:  %s (%s)" % (nombre, correo))
    print("   %s | prioridad %s | estado %s | área: %s" % (tipo, prio, estado, area))
    print("   Descripción: %s" % (desc if len(desc) <= 90 else desc[:87] + "..."))
    if url:
        print("   Foto: %s (%d KB)" % (os.path.abspath(os.path.join(EVIDENCIAS, url)), kb))
    else:
        print("   Foto: sin foto")
    print()
