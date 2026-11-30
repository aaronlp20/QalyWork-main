import base64
import getpass
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
DB = Path(os.environ.get("QALYWORK_DB", ROOT / "qalywork.db"))
EVIDENCIAS = Path(os.environ.get("QALYWORK_EVIDENCIAS", ROOT / "evidencias"))
PORT = int(os.environ.get("QALYWORK_PORT", "8080"))
SESSION_TTL = 8 * 3600
SESSIONS = {}
SESSIONS_LOCK = threading.Lock()
ITERACIONES = 600_000

TIPOS = ("INCIDENTE", "ACCIDENTE", "CONDICION_INSEGURA")
PRIORIDADES = ("ALTA", "MEDIA", "BAJA")
ESTADOS = ("REGISTRADO", "EN_REVISION", "ATENDIDO")
ROLES = ("TRABAJADOR_CAMPO", "PREVENCIONISTA", "SUPERVISOR_SST")
DESC_MIN, DESC_MAX = 20, 2000  # HU23 · Escenario 1
FOTO_MAX = 500 * 1024  # HU24: tamaño objetivo de 500 KB
MINIATURA_MAX = 60 * 1024
VENTANA_DUPLICADO = timedelta(minutes=10)  # HU23 · Escenario 3
TOLERANCIA_RELOJ = timedelta(minutes=5)  # HU23 · Escenario 2 (desfase del reloj del celular)

# Empresas y cuentas que crea "python app.py setup" (dos empresas para demostrar HU01 · Escenario 3).
EMPRESAS = (
    ("Constructora Andina S.A.C.", "20601234561", "2025-03-01"),
    ("Minera del Sur S.A.", "20509876542", "2024-08-15"),
)
CUENTAS = (
    ("Constructora Andina S.A.C.", "Aaron Lurita", "aaron@andina.pe", "TRABAJADOR_CAMPO"),
    ("Constructora Andina S.A.C.", "Fiorella Portillo", "fiorella@andina.pe", "TRABAJADOR_CAMPO"),
    ("Constructora Andina S.A.C.", "Daniel Riveros", "daniel@andina.pe", "TRABAJADOR_CAMPO"),
    ("Constructora Andina S.A.C.", "Eduardo Valverde", "eduardo@andina.pe", "SUPERVISOR_SST"),
    ("Minera del Sur S.A.", "Matias Solorzano", "matias@minerasur.pe", "TRABAJADOR_CAMPO"),
    ("Minera del Sur S.A.", "Gianfranco Romero", "gianfranco@minerasur.pe", "SUPERVISOR_SST"),
)


class ErrorValidacion(ValueError):
    def __init__(self, mensaje, campos=()):
        super().__init__(mensaje)
        self.campos = list(campos)


# ------------------------------------------------------------------ base de datos
@contextmanager
def db():
    """Abre una conexión, confirma los cambios si todo salió bien (o los revierte) y siempre la cierra."""
    c = sqlite3.connect(DB, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        yield c
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()


def init():
    EVIDENCIAS.mkdir(parents=True, exist_ok=True)
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS empresa (
          id_empresa TEXT PRIMARY KEY,
          razon_social TEXT NOT NULL,
          ruc TEXT NOT NULL UNIQUE CHECK(length(ruc) = 11),
          fecha_inicio_operacion TEXT NOT NULL,
          estado TEXT NOT NULL DEFAULT 'ACTIVO' CHECK(estado IN ('ACTIVO','INACTIVO'))
        );
        CREATE TABLE IF NOT EXISTS usuario (
          id_usuario TEXT PRIMARY KEY,
          id_empresa TEXT NOT NULL REFERENCES empresa(id_empresa),
          nombre TEXT NOT NULL,
          correo TEXT NOT NULL UNIQUE,
          contrasena_hash TEXT NOT NULL,
          rol TEXT NOT NULL CHECK(rol IN ('TRABAJADOR_CAMPO','PREVENCIONISTA','SUPERVISOR_SST')),
          estado TEXT NOT NULL DEFAULT 'ACTIVO' CHECK(estado IN ('ACTIVO','INACTIVO'))
        );
        CREATE TABLE IF NOT EXISTS reporte (
          id_reporte TEXT PRIMARY KEY,
          id_empresa TEXT NOT NULL REFERENCES empresa(id_empresa),
          id_usuario TEXT NOT NULL REFERENCES usuario(id_usuario),
          tipo TEXT NOT NULL CHECK(tipo IN ('INCIDENTE','ACCIDENTE','CONDICION_INSEGURA')),
          descripcion TEXT NOT NULL,
          area TEXT NOT NULL,
          prioridad TEXT NOT NULL CHECK(prioridad IN ('ALTA','MEDIA','BAJA')),
          estado TEXT NOT NULL DEFAULT 'REGISTRADO' CHECK(estado IN ('REGISTRADO','EN_REVISION','ATENDIDO')),
          fecha_hora TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS evidencia (
          id_evidencia TEXT PRIMARY KEY,
          id_reporte TEXT REFERENCES reporte(id_reporte),
          url TEXT NOT NULL,
          url_miniatura TEXT,
          tamano_kb INTEGER NOT NULL,
          fecha_carga TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS revision_reporte (
          id_revision TEXT PRIMARY KEY,
          id_reporte TEXT NOT NULL REFERENCES reporte(id_reporte),
          id_usuario TEXT NOT NULL REFERENCES usuario(id_usuario),
          estado TEXT NOT NULL CHECK(estado IN ('REGISTRADO','EN_REVISION','ATENDIDO')),
          comentario TEXT,
          fecha_hora TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS ix_reporte_empresa_fecha ON reporte(id_empresa, fecha_hora DESC);
        """)


def ahora():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------ contraseñas
def cifrar(contrasena):
    sal = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", contrasena.encode(), bytes.fromhex(sal), ITERACIONES).hex()
    return "pbkdf2_sha256$%d$%s$%s" % (ITERACIONES, sal, h)


def verificar(contrasena, almacenado):
    try:
        _, iteraciones, sal, h = almacenado.split("$")
        calculado = hashlib.pbkdf2_hmac(
            "sha256", contrasena.encode(), bytes.fromhex(sal), int(iteraciones)
        ).hex()
        return hmac.compare_digest(calculado, h)
    except (ValueError, AttributeError):
        return False


HASH_FICTICIO = cifrar(secrets.token_hex(8))  # iguala el tiempo de respuesta cuando el correo no existe


# ------------------------------------------------------------------ alta de empresas y usuarios
def crear_empresa(c, razon_social, ruc, fecha_inicio):
    fila = c.execute("SELECT id_empresa FROM empresa WHERE ruc=?", (ruc,)).fetchone()
    if fila:
        return fila["id_empresa"]
    id_empresa = str(uuid.uuid4())
    c.execute(
        "INSERT INTO empresa (id_empresa, razon_social, ruc, fecha_inicio_operacion) VALUES (?,?,?,?)",
        (id_empresa, razon_social, ruc, fecha_inicio),
    )
    return id_empresa


def crear_usuario(c, id_empresa, nombre, correo, rol, contrasena):
    nombre = str(nombre or "").strip()
    correo = str(correo or "").strip().lower()
    campos = []
    if not 2 <= len(nombre) <= 120:
        campos.append("nombre")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", correo) or len(correo) > 120:
        campos.append("correo")
    if rol not in ROLES:
        campos.append("rol")
    if not isinstance(contrasena, str) or len(contrasena) < 12:
        campos.append("contrasena")
    if campos:
        raise ErrorValidacion(
            "Revisa los datos del usuario (la contraseña debe tener al menos 12 caracteres).", campos
        )
    if c.execute("SELECT 1 FROM usuario WHERE correo=?", (correo,)).fetchone():
        raise ErrorValidacion("El correo ya está en uso.", ["correo"])  # HU26 · Escenario 2
    id_usuario = str(uuid.uuid4())
    c.execute(
        "INSERT INTO usuario (id_usuario, id_empresa, nombre, correo, contrasena_hash, rol) VALUES (?,?,?,?,?,?)",
        (id_usuario, id_empresa, nombre, correo, cifrar(contrasena), rol),
    )
    return id_usuario


def setup():
    init()
    print("Cuentas locales de demostración. Las contraseñas se guardan cifradas, nunca en texto plano.")
    with db() as c:
        ids = {razon: crear_empresa(c, razon, ruc, fecha) for razon, ruc, fecha in EMPRESAS}
    for razon, nombre, correo, rol in CUENTAS:
        with db() as c:
            if c.execute("SELECT 1 FROM usuario WHERE correo=?", (correo,)).fetchone():
                print(correo + ": ya existe; se conserva.")
                continue
        while True:
            clave = getpass.getpass("Nueva contraseña para %s (%s, mínimo 12 caracteres): " % (correo, rol))
            if len(clave) >= 12 and clave == getpass.getpass("Confirmar: "):
                break
            print("Contraseña demasiado corta o no coincide.")
        with db() as c:
            crear_usuario(c, ids[razon], nombre, correo, rol, clave)
    print("Configuración terminada.")


# ------------------------------------------------------------------ evidencias (HU03 y HU24)
def decodificar_imagen(dato, limite, campo):
    m = re.fullmatch(r"data:image/(jpeg|png);base64,([A-Za-z0-9+/=]+)", str(dato))
    if not m:
        raise ErrorValidacion("La evidencia debe ser una imagen JPG o PNG.", [campo])  # HU03 · Escenario 2
    crudo = base64.b64decode(m.group(2), validate=True)
    firma_ok = (
        crudo.startswith(b"\xff\xd8\xff") if m.group(1) == "jpeg" else crudo.startswith(b"\x89PNG\r\n\x1a\n")
    )
    if not firma_ok:
        raise ErrorValidacion("El archivo no es una imagen válida.", [campo])
    if len(crudo) > limite:
        raise ErrorValidacion(
            "La imagen supera el tamaño permitido; vuelve a adjuntarla para optimizarla.", [campo]
        )
    return crudo, ("jpg" if m.group(1) == "jpeg" else "png")


def guardar_archivo(crudo, extension, sufijo=""):
    nombre = "%s%s.%s" % (uuid.uuid4(), sufijo, extension)
    (EVIDENCIAS / nombre).write_bytes(crudo)
    return nombre


# ------------------------------------------------------------------ utilidades de consulta
def fila_reporte(r, c):
    ev = c.execute(
        "SELECT id_evidencia, url_miniatura, tamano_kb FROM evidencia WHERE id_reporte=?", (r["id_reporte"],)
    ).fetchone()
    rev = c.execute(
        "SELECT comentario, fecha_hora FROM revision_reporte WHERE id_reporte=? ORDER BY fecha_hora DESC, rowid DESC LIMIT 1",
        (r["id_reporte"],),
    ).fetchone()
    return {
        "id": r["id_reporte"],
        "tipo": r["tipo"],
        "descripcion": r["descripcion"],
        "area": r["area"],
        "prioridad": r["prioridad"],
        "estado": r["estado"],
        "fecha_hora": r["fecha_hora"],
        "registrado_por": r["nombre"],
        "evidencia": ev["id_evidencia"] if ev else None,
        "tiene_miniatura": bool(ev and ev["url_miniatura"]),
        "ultimo_comentario": rev["comentario"] if rev else None,
    }


def leer_fecha(texto):
    """HU23 · Escenario 2: la fecha del evento no puede ser futura. Devuelve la fecha en UTC."""
    if not texto:
        return ahora()
    try:
        dt = datetime.fromisoformat(str(texto).replace("Z", "+00:00"))
    except ValueError:
        raise ErrorValidacion("La fecha y hora del evento no son válidas.", ["fecha_hora"])
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    if dt > ahora() + TOLERANCIA_RELOJ:
        raise ErrorValidacion("La fecha del evento no puede ser futura.", ["fecha_hora"])
    return dt


# ------------------------------------------------------------------ servidor HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "QalyWork"

    def log_message(self, formato, *args):
        if os.environ.get("QALYWORK_SILENCIO") != "1":
            super().log_message(formato, *args)

    # -- respuestas
    def reply(self, status, data, cookie=None):
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def archivo(self, datos, tipo):
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Cache-Control", "private, max-age=300")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    # -- sesión
    def token(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except Exception:
            return ""
        return cookie["qaly_session"].value if "qaly_session" in cookie else ""

    def user(self):
        token = self.token()
        with SESSIONS_LOCK:
            item = SESSIONS.get(token)
            if not item or item[1] < time.time():
                SESSIONS.pop(token, None)
                return None
        with db() as c:
            u = c.execute(
                """SELECT u.*, e.razon_social FROM usuario u JOIN empresa e ON e.id_empresa=u.id_empresa
                             WHERE u.id_usuario=?""",
                (item[0],),
            ).fetchone()
        if not u or u["estado"] != "ACTIVO":  # HU26 · Escenario 3: un usuario desactivado pierde el acceso
            with SESSIONS_LOCK:
                SESSIONS.pop(token, None)
            return None
        return u

    @staticmethod
    def publico(u):
        return {
            "id": u["id_usuario"],
            "nombre": u["nombre"],
            "correo": u["correo"],
            "rol": u["rol"],
            "empresa": {"id": u["id_empresa"], "razon_social": u["razon_social"]},
        }

    # -- GET
    # Archivos de la interfaz que el servidor entrega al navegador.
    PAGINAS = {
        "/": ("index.html", "text/html; charset=utf-8"),
        "/index.html": ("index.html", "text/html; charset=utf-8"),
        "/static/estilos.css": ("static/estilos.css", "text/css; charset=utf-8"),
        "/static/app.js": ("static/app.js", "text/javascript; charset=utf-8"),
    }

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in self.PAGINAS:
            return self.pagina(*self.PAGINAS[path])
        if not path.startswith("/api/"):
            return self.reply(404, {"error": "Ruta inexistente."})
        u = self.user()
        if not u:
            return self.reply(401, {"error": "Inicia sesión."})
        partes = path.strip("/").split("/")[1:]
        try:
            if partes == ["me"]:
                return self.reply(200, self.publico(u))
            if partes == ["reportes"]:
                return self.listar_reportes(u)
            if len(partes) == 2 and partes[0] == "reportes":
                return self.detalle_reporte(u, partes[1])
            if len(partes) == 2 and partes[0] == "evidencias":
                return self.enviar_evidencia(u, partes[1])
            if partes == ["usuarios"]:
                return self.listar_usuarios(u)
        except sqlite3.Error:
            return self.reply(500, {"error": "Error interno al consultar los datos."})
        return self.reply(404, {"error": "Ruta inexistente."})

    def pagina(self, nombre, tipo):
        datos = (ROOT / nombre).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    @staticmethod
    def puede_ver(u, id_empresa, id_autor):
        """HU01 · Escenario 3: solo se ve lo de la propia empresa; el trabajador, solo lo suyo."""
        if id_empresa != u["id_empresa"]:
            return False
        return u["rol"] == "SUPERVISOR_SST" or id_autor == u["id_usuario"]

    # HU04 y HU07: lista de reportes
    def listar_reportes(self, u):
        sql = """SELECT r.*, us.nombre FROM reporte r
                 JOIN usuario us ON us.id_usuario = r.id_usuario
                 WHERE r.id_empresa = ? {} ORDER BY r.fecha_hora DESC"""
        with db() as c:
            if u["rol"] == "SUPERVISOR_SST":
                filas = c.execute(sql.format(""), (u["id_empresa"],)).fetchall()
            else:
                filas = c.execute(
                    sql.format("AND r.id_usuario = ?"), (u["id_empresa"], u["id_usuario"])
                ).fetchall()
            return self.reply(200, [fila_reporte(r, c) for r in filas])

    # HU04 · Escenario 2, HU07 y HU25: detalle con su historial de revisiones
    def detalle_reporte(self, u, id_reporte):
        with db() as c:
            r = c.execute(
                """SELECT r.*, us.nombre FROM reporte r
                             JOIN usuario us ON us.id_usuario = r.id_usuario
                             WHERE r.id_reporte = ?""",
                (id_reporte,),
            ).fetchone()
            if not r:
                return self.reply(404, {"error": "El reporte no existe."})
            if not self.puede_ver(u, r["id_empresa"], r["id_usuario"]):
                return self.reply(403, {"error": "No tienes acceso a este reporte."})
            datos = fila_reporte(r, c)
            revisiones = c.execute(
                """SELECT rv.estado, rv.comentario, rv.fecha_hora, us.nombre AS supervisor
                                      FROM revision_reporte rv
                                      JOIN usuario us ON us.id_usuario = rv.id_usuario
                                      WHERE rv.id_reporte = ?
                                      ORDER BY rv.fecha_hora, rv.rowid""",
                (id_reporte,),
            ).fetchall()
            datos["revisiones"] = [dict(x) for x in revisiones]
        return self.reply(200, datos)

    # HU03, HU24 · Escenario 3 y HU25 · Escenario 1: foto completa o miniatura
    def enviar_evidencia(self, u, id_evidencia):
        with db() as c:
            ev = c.execute(
                """SELECT ev.*, r.id_empresa, r.id_usuario FROM evidencia ev
                              JOIN reporte r ON r.id_reporte = ev.id_reporte
                              WHERE ev.id_evidencia = ?""",
                (id_evidencia,),
            ).fetchone()
        if not ev:
            return self.reply(404, {"error": "La evidencia no existe."})
        if not self.puede_ver(u, ev["id_empresa"], ev["id_usuario"]):
            return self.reply(403, {"error": "No tienes acceso a esta evidencia."})
        quiere_miniatura = "miniatura=1" in (urlsplit(self.path).query or "")
        nombre = ev["url_miniatura"] if quiere_miniatura and ev["url_miniatura"] else ev["url"]
        ruta = (EVIDENCIAS / nombre).resolve()
        if ruta.parent != EVIDENCIAS.resolve() or not ruta.exists():  # evita salir de la carpeta
            return self.reply(404, {"error": "La evidencia no existe."})
        tipo = "image/png" if nombre.endswith(".png") else "image/jpeg"
        return self.archivo(ruta.read_bytes(), tipo)

    # HU26: usuarios de la empresa
    def listar_usuarios(self, u):
        if u["rol"] != "SUPERVISOR_SST":
            return self.reply(403, {"error": "Solo el supervisor gestiona usuarios."})
        with db() as c:
            filas = c.execute(
                """SELECT id_usuario, nombre, correo, rol, estado FROM usuario
                                 WHERE id_empresa = ? ORDER BY nombre""",
                (u["id_empresa"],),
            ).fetchall()
        return self.reply(200, [dict(x) for x in filas])

    # -- POST
    def do_POST(self):
        # Solo se aceptan peticiones de la propia página (mismo origen): en la red local (http) o a través
        # de un túnel con HTTPS, como Cloudflare Tunnel (https).
        # El túnel puede cambiar la cabecera Host por "localhost:8080"; en ese caso vale la cabecera
        # Sec-Fetch-Site que pone el propio navegador (una página ajena no puede falsificarla).
        origen = self.headers.get("Origin")
        hosts = {h for h in (self.headers.get("Host", ""), self.headers.get("X-Forwarded-Host", "")) if h}
        mismo_host = any(origen in ("http://" + h, "https://" + h) for h in hosts)
        mismo_sitio = self.headers.get("Sec-Fetch-Site") == "same-origin"
        if not origen or not (mismo_host or mismo_sitio):
            return self.reply(403, {"error": "Origen no permitido."})
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self.reply(415, {"error": "Se requiere JSON."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > 1_200_000:
                raise ErrorValidacion("Solicitud demasiado grande o vacía.")
            d = json.loads(self.rfile.read(length))
            if not isinstance(d, dict):
                raise ErrorValidacion("Solicitud inválida.")
            path = urlsplit(self.path).path
            if path == "/api/login":
                return self.login(d)
            if path == "/api/logout":
                with SESSIONS_LOCK:
                    SESSIONS.pop(self.token(), None)
                return self.reply(
                    200, {"ok": True}, "qaly_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"
                )
            u = self.user()
            if not u:
                return self.reply(401, {"error": "Inicia sesión."})
            partes = path.strip("/").split("/")[1:]
            if partes == ["reportes"]:
                return self.registrar_reporte(u, d)
            if len(partes) == 3 and partes[0] == "reportes" and partes[2] == "revision":
                return self.revisar(u, partes[1], d)
            if partes == ["usuarios"]:
                return self.alta_usuario(u, d)
            if len(partes) == 3 and partes[0] == "usuarios" and partes[2] == "estado":
                return self.cambiar_estado_usuario(u, partes[1], d)
            return self.reply(404, {"error": "Ruta inexistente."})
        except ErrorValidacion as e:
            return self.reply(400, {"error": str(e), "campos": e.campos})
        except (ValueError, TypeError, KeyError):
            return self.reply(400, {"error": "Solicitud inválida."})
        except Exception:
            return self.reply(500, {"error": "Error interno. No se confirmó el guardado."})

    # HU01: acceso vinculado a la empresa
    def login(self, d):
        correo = str(d.get("correo", "")).strip().lower()
        clave = str(d.get("contrasena", ""))
        with db() as c:
            u = c.execute(
                """SELECT u.*, e.razon_social FROM usuario u JOIN empresa e ON e.id_empresa=u.id_empresa
                             WHERE u.correo=?""",
                (correo,),
            ).fetchone()
        valido = verificar(clave, u["contrasena_hash"] if u else HASH_FICTICIO)
        if not u or not valido or u["estado"] != "ACTIVO":
            return self.reply(401, {"error": "Correo o contraseña incorrectos."})  # HU01 · Escenario 2
        token = secrets.token_urlsafe(32)
        with SESSIONS_LOCK:
            SESSIONS[token] = (u["id_usuario"], time.time() + SESSION_TTL)
        return self.reply(
            200,
            self.publico(u),
            "qaly_session=" + token + "; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800",
        )

    # HU02, HU03, HU05, HU06, HU23 y HU24
    def registrar_reporte(self, u, d):
        if u["rol"] not in ("TRABAJADOR_CAMPO", "PREVENCIONISTA"):
            return self.reply(403, {"error": "Solo el personal de campo registra reportes."})
        rid = str(uuid.UUID(str(d.get("id", ""))))
        tipo, prioridad = d.get("tipo"), d.get("prioridad")
        descripcion = str(d.get("descripcion") or "").strip()
        area = str(d.get("area") or "").strip()
        campos = []
        if tipo not in TIPOS:
            campos.append("tipo")
        if not descripcion:
            campos.append("descripcion")
        if not area or len(area) > 100:
            campos.append("area")
        if prioridad not in PRIORIDADES:
            campos.append("prioridad")
        if campos:
            raise ErrorValidacion("Completa los campos obligatorios.", campos)  # HU02 · Escenario 2
        if not DESC_MIN <= len(descripcion) <= DESC_MAX:  # HU23 · Escenario 1
            mensaje = "La descripción debe tener al menos %d caracteres." % DESC_MIN
            raise ErrorValidacion(mensaje, ["descripcion"])
        fecha = leer_fecha(d.get("fecha_hora"))  # HU05: se conserva la hora del registro

        with db() as c:
            existente = c.execute("SELECT id_usuario FROM reporte WHERE id_reporte=?", (rid,)).fetchone()
            if existente:  # HU06 · Escenario 2: reintento idempotente
                if existente["id_usuario"] != u["id_usuario"]:
                    return self.reply(409, {"error": "Identificador en conflicto."})
                return self.reply(200, {"id": rid, "ok": True, "ya_existia": True})
            if not d.get("confirmar_duplicado"):  # HU23 · Escenario 3
                desde, hasta = iso(fecha - VENTANA_DUPLICADO), iso(fecha + VENTANA_DUPLICADO)
                if c.execute(
                    """SELECT 1 FROM reporte WHERE id_usuario=? AND tipo=? AND lower(area)=lower(?)
                                AND fecha_hora BETWEEN ? AND ?""",
                    (u["id_usuario"], tipo, area, desde, hasta),
                ).fetchone():
                    mensaje = (
                        "Ya registraste un reporte del mismo tipo y área en los últimos 10 minutos. "
                        "¿Es el mismo evento?"
                    )
                    return self.reply(409, {"error": mensaje, "posible_duplicado": True})
            foto = mini = None
            if d.get("foto"):
                foto = decodificar_imagen(d["foto"], FOTO_MAX, "foto")
                if d.get("miniatura"):
                    mini = decodificar_imagen(d["miniatura"], MINIATURA_MAX, "foto")
            c.execute(
                """INSERT INTO reporte (id_reporte, id_empresa, id_usuario, tipo, descripcion, area, prioridad, fecha_hora)
                         VALUES (?,?,?,?,?,?,?,?)""",
                (rid, u["id_empresa"], u["id_usuario"], tipo, descripcion, area, prioridad, iso(fecha)),
            )
            if foto:
                url = guardar_archivo(*foto)
                url_mini = guardar_archivo(mini[0], mini[1], "_mini") if mini else None
                c.execute(
                    "INSERT INTO evidencia (id_evidencia, id_reporte, url, url_miniatura, tamano_kb, fecha_carga) VALUES (?,?,?,?,?,?)",
                    (str(uuid.uuid4()), rid, url, url_mini, max(1, round(len(foto[0]) / 1024)), iso(ahora())),
                )
        return self.reply(201, {"id": rid, "ok": True, "fecha_hora": iso(fecha)})

    # HU25: revisión del supervisor
    def revisar(self, u, id_reporte, d):
        if u["rol"] != "SUPERVISOR_SST":
            return self.reply(403, {"error": "Solo el supervisor revisa reportes."})
        estado = d.get("estado")
        comentario = str(d.get("comentario") or "").strip()[:1000]
        if estado not in ("EN_REVISION", "ATENDIDO"):
            raise ErrorValidacion("Estado inválido.", ["estado"])
        if estado == "ATENDIDO" and not comentario:
            raise ErrorValidacion(
                "El comentario es obligatorio para marcar el reporte como atendido.", ["comentario"]
            )  # HU25 · Escenario 3
        with db() as c:
            r = c.execute("SELECT id_empresa FROM reporte WHERE id_reporte=?", (id_reporte,)).fetchone()
            if not r:
                return self.reply(404, {"error": "El reporte no existe."})
            if r["id_empresa"] != u["id_empresa"]:
                return self.reply(403, {"error": "No tienes acceso a este reporte."})
            c.execute("UPDATE reporte SET estado=? WHERE id_reporte=?", (estado, id_reporte))
            c.execute(
                "INSERT INTO revision_reporte (id_revision, id_reporte, id_usuario, estado, comentario, fecha_hora) VALUES (?,?,?,?,?,?)",
                (str(uuid.uuid4()), id_reporte, u["id_usuario"], estado, comentario or None, iso(ahora())),
            )
        return self.reply(200, {"ok": True, "estado": estado})

    # HU26: gestión de usuarios de la empresa
    def alta_usuario(self, u, d):
        if u["rol"] != "SUPERVISOR_SST":
            return self.reply(403, {"error": "Solo el supervisor gestiona usuarios."})
        with db() as c:
            nuevo = crear_usuario(
                c, u["id_empresa"], d.get("nombre"), d.get("correo"), d.get("rol"), d.get("contrasena")
            )
        return self.reply(201, {"ok": True, "id": nuevo})

    def cambiar_estado_usuario(self, u, id_usuario, d):
        if u["rol"] != "SUPERVISOR_SST":
            return self.reply(403, {"error": "Solo el supervisor gestiona usuarios."})
        estado = d.get("estado")
        if estado not in ("ACTIVO", "INACTIVO"):
            raise ErrorValidacion("Estado inválido.", ["estado"])
        if id_usuario == u["id_usuario"]:
            raise ErrorValidacion("No puedes desactivar tu propia cuenta.")
        with db() as c:
            filas = c.execute(
                "UPDATE usuario SET estado=? WHERE id_usuario=? AND id_empresa=?",
                (estado, id_usuario, u["id_empresa"]),
            ).rowcount  # HU26 · Escenario 4
        if not filas:
            return self.reply(404, {"error": "El usuario no existe en tu empresa."})
        if estado == "INACTIVO":
            with SESSIONS_LOCK:
                for t in [t for t, v in SESSIONS.items() if v[0] == id_usuario]:
                    SESSIONS.pop(t, None)
        return self.reply(200, {"ok": True})


def main():
    init()
    if len(sys.argv) > 1 and sys.argv[1] == "setup":
        return setup()
    red = "--red" in sys.argv
    host = "0.0.0.0" if red else "127.0.0.1"
    print("QalyWork: http://127.0.0.1:%d/ (Ctrl+C para detener)" % PORT)
    if red:
        print(
            "Modo red: desde el celular, en la misma Wi-Fi, abre http://<IP-de-esta-computadora>:%d/" % PORT
        )
    ThreadingHTTPServer((host, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
