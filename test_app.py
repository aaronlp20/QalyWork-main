"""Pruebas de aceptación de QalyWork (Release 01).

Cada prueba corresponde a un escenario Dado / Cuando / Entonces del informe.
Ejecutar con:  python -m unittest -v test_app
No requiere instalar paquetes: usa una base de datos y una carpeta de evidencias temporales.
"""

import base64
import http.client
import json
import os
import tempfile
import threading
import time
import unittest
import uuid
from datetime import datetime, timedelta, timezone

_TMP = tempfile.mkdtemp(prefix="qalywork_test_")
os.environ["QALYWORK_DB"] = os.path.join(_TMP, "test.db")
os.environ["QALYWORK_EVIDENCIAS"] = os.path.join(_TMP, "evidencias")
os.environ["QALYWORK_SILENCIO"] = "1"

import app  # noqa: E402  (importar después de configurar las rutas temporales)

CLAVE = "clave-de-prueba-123"
# JPEG mínimo válido (1x1 px) y PNG mínimo válido (1x1 px)
JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/"
    "wAALCAABAAEBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AKp//2Q=="
)
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
FOTO = "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()
MINI = "data:image/png;base64," + base64.b64encode(PNG).decode()


class Cliente:
    def __init__(self, puerto):
        self.puerto, self.cookie = puerto, ""

    def pedir(self, metodo, ruta, datos=None, origen=True):
        c = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=10)
        cab = {"Host": "127.0.0.1:%d" % self.puerto}
        if self.cookie:
            cab["Cookie"] = self.cookie
        cuerpo = None
        if datos is not None:
            cuerpo = json.dumps(datos).encode()
            cab["Content-Type"] = "application/json"
            if origen:
                cab["Origin"] = "http://127.0.0.1:%d" % self.puerto
        inicio = time.perf_counter()
        c.request(metodo, ruta, body=cuerpo, headers=cab)
        r = c.getresponse()
        ms = (time.perf_counter() - inicio) * 1000
        raw = r.read()
        c.close()
        if r.getheader("Set-Cookie", "").startswith("qaly_session="):
            self.cookie = r.getheader("Set-Cookie").split(";")[0]
        tipo = r.getheader("Content-Type", "")
        cuerpo = json.loads(raw) if tipo.startswith("application/json") else raw
        return r.status, cuerpo, ms

    def login(self, correo):
        s, b, _ = self.pedir("POST", "/api/login", {"correo": correo, "contrasena": CLAVE})
        assert s == 200, b
        return b


def reporte(**extra):
    base = {
        "id": str(uuid.uuid4()),
        "tipo": "CONDICION_INSEGURA",
        "area": "Área %s" % uuid.uuid4().hex[:6],
        "descripcion": "Andamio sin barandas en el tercer nivel del bloque B.",
        "prioridad": "ALTA",
    }
    base.update(extra)
    return base


class AceptacionRelease01(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.init()
        with app.db() as c:
            a = app.crear_empresa(c, "Constructora Andina S.A.C.", "20601234561", "2025-03-01")
            b = app.crear_empresa(c, "Minera del Sur S.A.", "20509876542", "2024-08-15")
            app.crear_usuario(c, a, "Trabajador A", "trabajador@andina.pe", "TRABAJADOR_CAMPO", CLAVE)
            app.crear_usuario(c, a, "Supervisor A", "supervisor@andina.pe", "SUPERVISOR_SST", CLAVE)
            app.crear_usuario(c, b, "Trabajador B", "trabajador@minerasur.pe", "TRABAJADOR_CAMPO", CLAVE)
            app.crear_usuario(c, b, "Supervisor B", "supervisor@minerasur.pe", "SUPERVISOR_SST", CLAVE)
        cls.servidor = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.puerto = cls.servidor.server_address[1]
        threading.Thread(target=cls.servidor.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.servidor.shutdown()
        cls.servidor.server_close()

    def cliente(self, correo=None):
        c = Cliente(self.puerto)
        if correo:
            c.login(correo)
        return c

    # ---------------------------------------------------------- HU01
    def test_HU01_E1_acceso_exitoso_con_contexto_de_empresa(self):
        b = self.cliente().login("supervisor@andina.pe")
        self.assertEqual(b["empresa"]["razon_social"], "Constructora Andina S.A.C.")
        self.assertEqual(b["rol"], "SUPERVISOR_SST")

    def test_HU01_E2_credenciales_invalidas_sin_revelar_el_dato(self):
        c = self.cliente()
        s1, b1, _ = c.pedir(
            "POST", "/api/login", {"correo": "supervisor@andina.pe", "contrasena": "incorrecta-123"}
        )
        s2, b2, _ = c.pedir("POST", "/api/login", {"correo": "noexiste@andina.pe", "contrasena": CLAVE})
        self.assertEqual((s1, s2), (401, 401))
        self.assertEqual(b1["error"], b2["error"])

    def test_HU01_E3_aislamiento_por_empresa(self):
        trab_b = self.cliente("trabajador@minerasur.pe")
        r = reporte()
        self.assertEqual(trab_b.pedir("POST", "/api/reportes", r)[0], 201)
        sup_a = self.cliente("supervisor@andina.pe")
        s, _, _ = sup_a.pedir("GET", "/api/reportes/" + r["id"])
        self.assertEqual(s, 403)
        _, lista, _ = sup_a.pedir("GET", "/api/reportes")
        self.assertNotIn(r["id"], [x["id"] for x in lista])

    def test_sin_sesion_y_origen_ajeno(self):
        c = self.cliente()
        self.assertEqual(c.pedir("GET", "/api/reportes")[0], 401)
        c.login("trabajador@andina.pe")
        self.assertEqual(c.pedir("POST", "/api/reportes", reporte(), origen=False)[0], 403)

    def test_origen_https_de_un_tunel_y_origen_ajeno(self):
        c = self.cliente("trabajador@andina.pe")
        base = {"Content-Type": "application/json", "Cookie": c.cookie}
        for origen, esperado in (
            ("https://demo.trycloudflare.com", 201),
            ("https://sitio-malicioso.com", 403),
        ):
            con = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=10)
            con.request(
                "POST",
                "/api/reportes",
                body=json.dumps(reporte()).encode(),
                headers=dict(base, Host="demo.trycloudflare.com", Origin=origen),
            )
            r = con.getresponse()
            r.read()
            con.close()
            self.assertEqual(r.status, esperado, origen)
        # Túnel que reescribe Host a localhost: vale si el navegador indica mismo origen.
        for sitio, esperado in (("same-origin", 201), ("cross-site", 403)):
            con = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=10)
            con.request(
                "POST",
                "/api/reportes",
                body=json.dumps(reporte()).encode(),
                headers=dict(
                    base,
                    Host="localhost:8080",
                    Origin="https://demo.trycloudflare.com",
                    **{"Sec-Fetch-Site": sitio}
                ),
            )
            r = con.getresponse()
            r.read()
            con.close()
            self.assertEqual(r.status, esperado, sitio)

    # ---------------------------------------------------------- HU02
    def test_interfaz_pagina_estilos_y_script(self):
        anonimo = Cliente(self.puerto)
        for ruta, tipo in (
            ("/", "text/html"),
            ("/static/estilos.css", "text/css"),
            ("/static/app.js", "text/javascript"),
        ):
            c = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=10)
            c.request("GET", ruta)
            r = c.getresponse()
            cuerpo = r.read()
            c.close()
            self.assertEqual(r.status, 200, ruta)
            self.assertTrue(r.getheader("Content-Type").startswith(tipo), ruta)
            self.assertGreater(len(cuerpo), 100, ruta)
        self.assertEqual(anonimo.pedir("GET", "/static/../app.py")[0], 404)

    def test_HU02_E1_registro_exitoso(self):
        c = self.cliente("trabajador@andina.pe")
        s, b, _ = c.pedir("POST", "/api/reportes", reporte())
        self.assertEqual(s, 201)
        self.assertIn("fecha_hora", b)

    def test_HU02_E2_campos_obligatorios(self):
        c = self.cliente("trabajador@andina.pe")
        s, b, _ = c.pedir("POST", "/api/reportes", reporte(tipo="", descripcion=""))
        self.assertEqual(s, 400)
        self.assertEqual(set(b["campos"]), {"tipo", "descripcion"})

    # ---------------------------------------------------------- HU03
    def test_HU03_E1_evidencia_y_prioridad_asociadas(self):
        c = self.cliente("trabajador@andina.pe")
        r = reporte(prioridad="MEDIA", foto=FOTO, miniatura=MINI)
        self.assertEqual(c.pedir("POST", "/api/reportes", r)[0], 201)
        sup = self.cliente("supervisor@andina.pe")
        _, d, _ = sup.pedir("GET", "/api/reportes/" + r["id"])
        self.assertEqual(d["prioridad"], "MEDIA")
        s, img, _ = sup.pedir("GET", "/api/evidencias/" + d["evidencia"])
        self.assertEqual((s, img), (200, JPEG))

    def test_HU03_E2_archivo_no_valido(self):
        c = self.cliente("trabajador@andina.pe")
        texto = "data:text/plain;base64," + base64.b64encode(b"hola").decode()
        s, b, _ = c.pedir("POST", "/api/reportes", reporte(foto=texto))
        self.assertEqual(s, 400)
        self.assertIn("foto", b["campos"])
        falso = "data:image/jpeg;base64," + base64.b64encode(b"no es una imagen").decode()
        self.assertEqual(c.pedir("POST", "/api/reportes", reporte(foto=falso))[0], 400)

    # ---------------------------------------------------------- HU04
    def test_HU04_E1_lista_de_la_empresa_mas_reciente_primero(self):
        c = self.cliente("trabajador@andina.pe")
        antiguo = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
        c.pedir("POST", "/api/reportes", reporte(fecha_hora=antiguo))
        c.pedir("POST", "/api/reportes", reporte())
        _, lista, ms = self.cliente("supervisor@andina.pe").pedir("GET", "/api/reportes")
        fechas = [x["fecha_hora"] for x in lista]
        self.assertEqual(fechas, sorted(fechas, reverse=True))
        self.assertTrue(all(x["registrado_por"] != "Trabajador B" for x in lista))
        self.assertLess(ms, 500)  # Definition of Done

    def test_HU04_E2_detalle(self):
        c = self.cliente("trabajador@andina.pe")
        r = reporte(foto=FOTO)
        c.pedir("POST", "/api/reportes", r)
        _, d, _ = self.cliente("supervisor@andina.pe").pedir("GET", "/api/reportes/" + r["id"])
        for campo in ("tipo", "descripcion", "fecha_hora", "prioridad", "evidencia", "estado", "area"):
            self.assertTrue(d[campo], campo)

    # ---------------------------------------------------------- HU05 y HU06
    def test_HU05_conserva_la_hora_del_registro_sin_conexion(self):
        c = self.cliente("trabajador@andina.pe")
        hora = (datetime.now(timezone.utc) - timedelta(hours=2)).replace(microsecond=0)
        r = reporte(fecha_hora=hora.isoformat())
        _, b, _ = c.pedir("POST", "/api/reportes", r)
        self.assertEqual(datetime.fromisoformat(b["fecha_hora"]), hora)

    def test_HU06_E2_reintento_idempotente(self):
        c = self.cliente("trabajador@andina.pe")
        r = reporte()
        self.assertEqual(c.pedir("POST", "/api/reportes", r)[0], 201)
        s, b, _ = c.pedir("POST", "/api/reportes", r)
        self.assertEqual(s, 200)
        self.assertTrue(b["ya_existia"])
        _, lista, _ = c.pedir("GET", "/api/reportes")
        self.assertEqual([x["id"] for x in lista].count(r["id"]), 1)

    # ---------------------------------------------------------- HU07
    def test_HU07_trabajador_ve_estado_de_sus_reportes_y_no_los_ajenos(self):
        t1 = self.cliente("trabajador@andina.pe")
        r = reporte()
        t1.pedir("POST", "/api/reportes", r)
        _, d, _ = t1.pedir("GET", "/api/reportes/" + r["id"])
        self.assertEqual(d["estado"], "REGISTRADO")
        tb = self.cliente("trabajador@minerasur.pe")
        self.assertEqual(tb.pedir("GET", "/api/reportes/" + r["id"])[0], 403)

    # ---------------------------------------------------------- HU23
    def test_HU23_E1_descripcion_insuficiente(self):
        s, b, _ = self.cliente("trabajador@andina.pe").pedir(
            "POST", "/api/reportes", reporte(descripcion="Muy corto")
        )
        self.assertEqual(s, 400)
        self.assertEqual(b["campos"], ["descripcion"])

    def test_HU23_E2_fecha_futura(self):
        futura = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        s, b, _ = self.cliente("trabajador@andina.pe").pedir(
            "POST", "/api/reportes", reporte(fecha_hora=futura)
        )
        self.assertEqual(s, 400)
        self.assertEqual(b["campos"], ["fecha_hora"])

    def test_HU23_E3_posible_duplicado(self):
        c = self.cliente("trabajador@andina.pe")
        r1 = reporte(area="Almacén central")
        c.pedir("POST", "/api/reportes", r1)
        r2 = reporte(area="almacén central")
        s, b, _ = c.pedir("POST", "/api/reportes", r2)
        self.assertEqual(s, 409)
        self.assertTrue(b["posible_duplicado"])
        r2["confirmar_duplicado"] = True
        self.assertEqual(c.pedir("POST", "/api/reportes", r2)[0], 201)

    # ---------------------------------------------------------- HU24
    def test_HU24_imagen_mayor_a_500_kb_se_rechaza_en_el_servidor(self):
        grande = "data:image/jpeg;base64," + base64.b64encode(JPEG + b"0" * (510 * 1024)).decode()
        s, b, _ = self.cliente("trabajador@andina.pe").pedir("POST", "/api/reportes", reporte(foto=grande))
        self.assertEqual(s, 400)

    def test_HU24_E3_miniatura(self):
        c = self.cliente("trabajador@andina.pe")
        r = reporte(foto=FOTO, miniatura=MINI)
        c.pedir("POST", "/api/reportes", r)
        sup = self.cliente("supervisor@andina.pe")
        _, lista, _ = sup.pedir("GET", "/api/reportes")
        item = next(x for x in lista if x["id"] == r["id"])
        self.assertTrue(item["tiene_miniatura"])
        s, img, _ = sup.pedir("GET", "/api/evidencias/%s?miniatura=1" % item["evidencia"])
        self.assertEqual((s, img), (200, PNG))

    # ---------------------------------------------------------- HU25
    def test_HU25_revision_y_comentario_obligatorio(self):
        r = reporte()
        self.cliente("trabajador@andina.pe").pedir("POST", "/api/reportes", r)
        sup = self.cliente("supervisor@andina.pe")
        ruta = "/api/reportes/%s/revision" % r["id"]
        self.assertEqual(sup.pedir("POST", ruta, {"estado": "ATENDIDO", "comentario": ""})[0], 400)
        self.assertEqual(
            sup.pedir("POST", ruta, {"estado": "EN_REVISION", "comentario": "Se coordina con obra."})[0], 200
        )
        self.assertEqual(
            sup.pedir("POST", ruta, {"estado": "ATENDIDO", "comentario": "Barandas instaladas."})[0], 200
        )
        _, d, _ = self.cliente("trabajador@andina.pe").pedir("GET", "/api/reportes/" + r["id"])
        self.assertEqual(d["estado"], "ATENDIDO")
        self.assertEqual(d["ultimo_comentario"], "Barandas instaladas.")
        self.assertEqual(len(d["revisiones"]), 2)
        sup_b = self.cliente("supervisor@minerasur.pe")
        self.assertEqual(sup_b.pedir("POST", ruta, {"estado": "EN_REVISION", "comentario": "x"})[0], 403)

    # ---------------------------------------------------------- HU26
    def test_HU26_alta_duplicado_desactivacion_y_aislamiento(self):
        sup = self.cliente("supervisor@andina.pe")
        datos = {
            "nombre": "Nuevo Trabajador",
            "correo": "nuevo@andina.pe",
            "rol": "TRABAJADOR_CAMPO",
            "contrasena": CLAVE,
        }
        s, b, _ = sup.pedir("POST", "/api/usuarios", datos)
        self.assertEqual(s, 201)
        nuevo = b["id"]
        s, b, _ = sup.pedir("POST", "/api/usuarios", datos)
        self.assertEqual((s, b["campos"]), (400, ["correo"]))
        sesion_nuevo = self.cliente("nuevo@andina.pe")
        self.assertEqual(sup.pedir("POST", "/api/usuarios/%s/estado" % nuevo, {"estado": "INACTIVO"})[0], 200)
        self.assertEqual(sesion_nuevo.pedir("GET", "/api/me")[0], 401)
        s, _, _ = Cliente(self.puerto).pedir(
            "POST", "/api/login", {"correo": "nuevo@andina.pe", "contrasena": CLAVE}
        )
        self.assertEqual(s, 401)
        sup_b = self.cliente("supervisor@minerasur.pe")
        self.assertEqual(sup_b.pedir("POST", "/api/usuarios/%s/estado" % nuevo, {"estado": "ACTIVO"})[0], 404)
        _, lista, _ = sup_b.pedir("GET", "/api/usuarios")
        self.assertNotIn("nuevo@andina.pe", [u["correo"] for u in lista])
        self.assertEqual(self.cliente("trabajador@andina.pe").pedir("GET", "/api/usuarios")[0], 403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
