import hmac
import io
import os
import re
import unicodedata
from datetime import datetime
from functools import wraps

import pymysql
import pymysql.cursors
from flask import (Flask, Response, jsonify, redirect, render_template, request,
                   session, url_for)

app = Flask(__name__)

# ---------------------------------------------------------------------
# Modo administrador
#   ADMIN_PASSWORD: contraseña para entrar como admin (por defecto "admin",
#                   cámbiala con la variable de entorno antes de usarla en serio)
#   SECRET_KEY:     llave con la que Flask firma la sesión
# ---------------------------------------------------------------------
app.secret_key = os.environ.get("SECRET_KEY", "cambia-esta-llave-en-produccion")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin")

# Escala de calificación guardada en la tabla respuesta (RF-12: de 1 a 5)
ESCALA_MIN = 1
ESCALA_MAX = 5


@app.context_processor
def datos_para_plantillas():
    return {"es_admin": bool(session.get("admin"))}


def solo_admin(vista):
    @wraps(vista)
    def envoltura(*args, **kwargs):
        if not session.get("admin"):
            return redirect(url_for("admin_login", siguiente=request.full_path.rstrip("?")))
        return vista(*args, **kwargs)
    return envoltura

# ---------------------------------------------------------------------
# Conexión a MySQL (se puede cambiar con variables de entorno)
#   DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME
# ---------------------------------------------------------------------
CONFIG_DB = {
    "host": os.environ.get("DB_HOST", "localhost"),
    "port": int(os.environ.get("DB_PORT", "3306")),
    "user": os.environ.get("DB_USER", "root"),
    "password": os.environ.get("DB_PASSWORD", "root"),
    "database": os.environ.get("DB_NAME", "evaluacion_encuestas"),
    "charset": "utf8mb4",
    "cursorclass": pymysql.cursors.DictCursor,
    "autocommit": True,
}


def conexion():
    return pymysql.connect(**CONFIG_DB)


def consultar(sql, params=()):
    """SELECT: regresa una lista de diccionarios."""
    con = conexion()
    try:
        with con.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()
    finally:
        con.close()


def ejecutar(sql, params=()):
    """INSERT / DELETE: regresa el número de filas afectadas."""
    con = conexion()
    try:
        with con.cursor() as cur:
            return cur.execute(sql, params)
    finally:
        con.close()


def guardar_encuesta(id_asignacion, comentario, respuestas):
    """Guarda la encuesta y sus respuestas en una sola transacción:
    o se guardan las 12 respuestas o no se guarda nada."""
    con = conexion()
    try:
        con.begin()
        with con.cursor() as cur:
            cur.execute(
                "INSERT INTO encuesta (id_asignacion, comentario) VALUES (%s, %s)",
                (id_asignacion, comentario or None),
            )
            id_encuesta = cur.lastrowid
            cur.executemany(
                "INSERT INTO respuesta (id_encuesta, numero_pregunta, valor) VALUES (%s, %s, %s)",
                [(id_encuesta, numero, valor) for numero, valor in respuestas],
            )
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


# ---------------------------------------------------------------------
# Utilidades de validación (mismas reglas que el JavaScript de las pantallas)
# ---------------------------------------------------------------------
CLAVE_GRUPO = re.compile(r"^[A-Z]{4}[0-9]{3}$")
SOLO_DIGITOS = re.compile(r"^[0-9]+$")
PATRON_NOMBRE = re.compile(
    r"^[A-ZÁÉÍÓÚÑ][a-záéíóúüñ]+(\s(de|del|la|las|los|y|[A-ZÁÉÍÓÚÑ][a-záéíóúüñ]+))*$"
)
CORREO = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
TEXTO_PREGUNTA = re.compile(r"^[A-Z][a-záéíóúñ\s\W]+$")
PARTICULAS = {"de", "del", "la", "las", "los", "y"}

NIVELES = ("TSU", "Ingeniería")
PERIODOS = ("Enero-Abril", "Mayo-Agosto", "Septiembre-Diciembre")


def texto(datos, campo):
    return str(datos.get(campo, "")).strip()


def contar_apellidos(valor):
    return len([p for p in valor.split() if p.lower() not in PARTICULAS])


def solo_letras_del_nombre(nombre):
    sin_acentos = unicodedata.normalize("NFD", nombre)
    sin_acentos = "".join(c for c in sin_acentos if not unicodedata.combining(c))
    return re.sub(r"[^A-Z]", "", sin_acentos.upper())


def abreviatura_valida(abrev, nombre):
    """La abreviatura sale de letras del nombre, en el mismo orden."""
    letras = solo_letras_del_nombre(nombre)
    pos = 0
    for c in abrev:
        pos = letras.find(c, pos)
        if pos == -1:
            return False
        pos += 1
    return True


def error(mensaje, campo=None, codigo=400):
    return jsonify({"ok": False, "error": mensaje, "campo": campo}), codigo


def error_integridad(e, duplicado, campo=None):
    """Traduce los errores de MySQL a mensajes entendibles."""
    codigo = e.args[0] if e.args else 0
    detalle = e.args[1] if len(e.args) > 1 else str(e)
    if codigo == 1062:
        return error(duplicado, campo, 409)
    if codigo == 1452:
        return error("La carrera seleccionada no existe en la base de datos.", "carrera")
    return error("La base de datos rechazó el dato: " + str(detalle), campo)


@app.errorhandler(pymysql.MySQLError)
def error_base_datos(e):
    mensaje = ("No se pudo usar la base de datos. Revisa que MySQL esté encendido "
               "y que los datos de conexión de app.py sean correctos.")
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "error": mensaje, "campo": None}), 500
    return mensaje, 500


# ---------------------------------------------------------------------
# Pantallas
# ---------------------------------------------------------------------
@app.route("/")
def menu():
    return render_template("menu.html")


@app.route("/grupos")
def grupos():
    carreras = consultar("SELECT id_carrera, nombre FROM carrera ORDER BY nombre")
    lista = consultar(
        "SELECT g.clave, g.nivel, c.nombre AS carrera, g.cuatrimestre, g.periodo "
        "FROM grupo g JOIN carrera c ON c.id_carrera = g.id_carrera "
        "ORDER BY g.clave"
    )
    return render_template("grupos.html", carreras=carreras, grupos=lista)


@app.route("/materias")
def materias():
    lista = consultar("SELECT clave, nombre FROM materia ORDER BY clave")
    return render_template("materias.html", materias=lista)


@app.route("/profesores")
def profesores():
    carreras = consultar("SELECT id_carrera, nombre FROM carrera ORDER BY nombre")
    lista = consultar(
        "SELECT p.clave, p.nombre, p.ap_paterno, p.ap_materno, p.correo, "
        "c.nombre AS carrera "
        "FROM profesor p JOIN carrera c ON c.id_carrera = p.id_carrera "
        "ORDER BY p.clave"
    )
    return render_template("profesores.html", carreras=carreras, profesores=lista)


@app.route("/preguntas")
def preguntas():
    lista = consultar("SELECT numero, texto FROM pregunta ORDER BY numero")
    return render_template("preguntas.html", preguntas=lista)


# ---------------------------------------------------------------------
# API: guardan en MySQL lo que ya validó el JavaScript (se vuelve a validar
# aquí porque el servidor no debe confiar solo en el navegador)
# ---------------------------------------------------------------------
@app.route("/api/grupos", methods=["POST"])
def api_grupos():
    d = request.get_json(silent=True) or {}
    clave = texto(d, "grupo").upper()
    nivel = texto(d, "nivel")
    id_carrera = texto(d, "id_carrera")
    cuatri = texto(d, "cuatrimestre")
    periodo = texto(d, "periodo")

    if not CLAVE_GRUPO.match(clave):
        return error("La clave del grupo debe tener 4 letras seguidas de 3 números. Ejemplo: GTID242.", "grupo")
    if nivel not in NIVELES:
        return error("Selecciona un nivel.", "nivel")
    if not SOLO_DIGITOS.match(id_carrera):
        return error("Selecciona una carrera.", "carrera")
    if not SOLO_DIGITOS.match(cuatri):
        return error("El cuatrimestre debe ser un número entero válido.", "cuatrimestre")
    if not 1 <= int(cuatri) <= 11:
        return error("El cuatrimestre debe estar entre 1 y 11.", "cuatrimestre")
    if periodo not in PERIODOS:
        return error("Selecciona un periodo.", "periodo")

    try:
        ejecutar(
            "INSERT INTO grupo (clave, nivel, id_carrera, cuatrimestre, periodo) "
            "VALUES (%s, %s, %s, %s, %s)",
            (clave, nivel, int(id_carrera), int(cuatri), periodo),
        )
    except pymysql.IntegrityError as e:
        return error_integridad(e, "Ya existe un grupo con la clave " + clave + ".", "grupo")
    return jsonify({"ok": True})


@app.route("/api/profesores", methods=["POST"])
def api_profesores():
    d = request.get_json(silent=True) or {}
    clave = texto(d, "clave")
    nombre = texto(d, "nombre")
    paterno = texto(d, "ap_paterno")
    materno = texto(d, "ap_materno")
    correo = texto(d, "correo")
    id_carrera = texto(d, "id_carrera")

    if not SOLO_DIGITOS.match(clave) or len(clave) > 10:
        return error("La clave del profesor solo debe contener números (máximo 10). Ejemplo: 12345", "clave")
    if not PATRON_NOMBRE.match(nombre) or len(nombre) > 40:
        return error("El nombre solo debe llevar letras y cada palabra debe iniciar con mayúscula.", "nombre")
    for valor, campo, etiqueta in ((paterno, "ap_paterno", "paterno"), (materno, "ap_materno", "materno")):
        if not PATRON_NOMBRE.match(valor) or len(valor) > 30:
            return error("El apellido %s solo debe llevar letras y debe iniciar con mayúscula." % etiqueta, campo)
        if contar_apellidos(valor) > 1:
            return error("Escribe solo un apellido en el apellido %s." % etiqueta, campo)
    if not CORREO.match(correo) or len(correo) > 60:
        return error("Escribe un correo válido. Ejemplo: profesor@correo.com", "correo")
    if not SOLO_DIGITOS.match(id_carrera):
        return error("Selecciona una carrera.", "carrera")

    try:
        ejecutar(
            "INSERT INTO profesor (clave, nombre, ap_paterno, ap_materno, correo, id_carrera) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (clave, nombre, paterno, materno, correo, int(id_carrera)),
        )
    except pymysql.IntegrityError as e:
        if "correo" in str(e).lower():
            return error_integridad(e, "Ya existe un profesor con el correo " + correo + ".", "correo")
        return error_integridad(e, "Ya existe un profesor con la clave " + clave + ".", "clave")
    return jsonify({"ok": True})


@app.route("/api/materias", methods=["POST"])
def api_materias():
    d = request.get_json(silent=True) or {}
    clave = texto(d, "clave")
    nombre = texto(d, "nombre")

    if clave == "" or nombre == "":
        return error("La clave y el nombre de la materia son obligatorios.", "clave")
    if nombre[0].islower():
        return error("El nombre de la materia no puede iniciar con minúscula. Ejemplo: Cálculo Integral", "nombre")
    if len(nombre) > 100:
        return error("El nombre de la materia no debe pasar de 100 caracteres.", "nombre")
    if clave[:4].lower() != "cve-":
        return error('La clave debe iniciar con "Cve-". Ejemplo: Cve-CI', "clave")
    abrev = clave[4:].upper()
    if not re.match(r"^[A-Z]{2,6}$", abrev):
        return error('Después de "Cve-" escribe una abreviatura de 2 a 6 letras, sin espacios ni números. Ejemplo: Cve-CI', "clave")
    if not abreviatura_valida(abrev, nombre):
        return error('La abreviatura "%s" no corresponde al nombre "%s". Usa letras del nombre.' % (abrev, nombre), "clave")

    clave = "Cve-" + abrev
    try:
        ejecutar("INSERT INTO materia (clave, nombre) VALUES (%s, %s)", (clave, nombre))
    except pymysql.IntegrityError as e:
        return error_integridad(e, "Ya existe una materia con la clave " + clave + ".", "clave")
    return jsonify({"ok": True, "clave": clave})


@app.route("/api/materias/<clave>", methods=["DELETE"])
def api_quitar_materia(clave):
    try:
        filas = ejecutar("DELETE FROM materia WHERE clave = %s", (clave,))
    except pymysql.IntegrityError as e:
        if e.args and e.args[0] == 1451:
            return error("No se puede quitar la materia " + clave + " porque está asignada a un grupo.", None, 409)
        raise
    if filas == 0:
        return error("La materia " + clave + " ya no existe.", None, 404)
    return jsonify({"ok": True})


@app.route("/api/preguntas", methods=["POST"])
def api_preguntas():
    d = request.get_json(silent=True) or {}
    numero = texto(d, "numero")
    pregunta = str(d.get("texto", "")).strip()

    if not SOLO_DIGITOS.match(numero):
        return error("El número de pregunta debe contener solo números enteros.", "numero")
    if not 1 <= int(numero) <= 12:
        return error("El número de pregunta debe estar entre 1 y 12.", "numero")
    if not TEXTO_PREGUNTA.match(pregunta):
        return error("La primera letra debe ser mayúscula y el resto minúsculas. Se permiten signos de puntuación y espacios.", "texto")
    if len(pregunta) > 200:
        return error("El texto de la pregunta no debe pasar de 200 caracteres.", "texto")

    try:
        ejecutar("INSERT INTO pregunta (numero, texto) VALUES (%s, %s)", (int(numero), pregunta))
    except pymysql.IntegrityError as e:
        return error_integridad(e, "Ya existe la pregunta número " + numero + ".", "numero")
    return jsonify({"ok": True})


# ---------------------------------------------------------------------
# Asignación de profesores a grupos (grupo + materia + profesor)
# ---------------------------------------------------------------------
def lista_asignaciones():
    filas = consultar(
        "SELECT a.id_asignacion, a.clave_grupo, m.clave AS clave_materia, "
        "m.nombre AS materia, p.clave AS clave_profesor, p.nombre, p.ap_paterno, p.ap_materno "
        "FROM asignacion a "
        "JOIN materia m ON m.clave = a.clave_materia "
        "JOIN profesor p ON p.clave = a.clave_profesor "
        "ORDER BY a.clave_grupo, m.nombre"
    )
    for f in filas:
        f["profesor"] = "%s %s %s" % (f["nombre"], f["ap_paterno"], f["ap_materno"])
    return filas


@app.route("/asignaciones")
def asignaciones():
    return render_template(
        "asignaciones.html",
        grupos=consultar("SELECT clave FROM grupo ORDER BY clave"),
        materias=consultar("SELECT clave, nombre FROM materia ORDER BY nombre"),
        profesores=consultar(
            "SELECT clave, nombre, ap_paterno, ap_materno FROM profesor ORDER BY ap_paterno, nombre"
        ),
        asignaciones=lista_asignaciones(),
    )


@app.route("/api/asignaciones", methods=["POST"])
def api_asignaciones():
    d = request.get_json(silent=True) or {}
    grupo = texto(d, "clave_grupo")
    materia = texto(d, "clave_materia")
    profesor = texto(d, "clave_profesor")

    if grupo == "":
        return error("Selecciona un grupo.", "grupo")
    if materia == "":
        return error("Selecciona una materia.", "materia")
    if profesor == "":
        return error("Selecciona un profesor.", "profesor")

    try:
        ejecutar(
            "INSERT INTO asignacion (clave_grupo, clave_materia, clave_profesor) VALUES (%s, %s, %s)",
            (grupo, materia, profesor),
        )
    except pymysql.IntegrityError as e:
        codigo = e.args[0] if e.args else 0
        if codigo == 1452:
            return error("El grupo, la materia o el profesor ya no existe.", None)
        return error_integridad(e, "El grupo " + grupo + " ya tiene asignada la materia " + materia + ".", "materia")
    return jsonify({"ok": True})


@app.route("/api/asignaciones/<int:id_asignacion>", methods=["DELETE"])
def api_quitar_asignacion(id_asignacion):
    try:
        filas = ejecutar("DELETE FROM asignacion WHERE id_asignacion = %s", (id_asignacion,))
    except pymysql.IntegrityError as e:
        if e.args and e.args[0] == 1451:
            return error("No se puede quitar la asignación porque ya tiene encuestas contestadas.", None, 409)
        raise
    if filas == 0:
        return error("La asignación ya no existe.", None, 404)
    return jsonify({"ok": True})


# ---------------------------------------------------------------------
# Evaluación (encuesta anónima)
# ---------------------------------------------------------------------
@app.route("/evaluar")
def evaluar():
    if session.get("admin"):
        return resultados()
    lista = lista_asignaciones()
    datos = [
        {
            "id": a["id_asignacion"],
            "grupo": a["clave_grupo"],
            "clave_materia": a["clave_materia"],
            "materia": a["materia"],
            "profesor": a["profesor"],
        }
        for a in lista
    ]
    grupos_con_asignacion = sorted({a["grupo"] for a in datos})
    return render_template(
        "evaluar.html",
        preguntas=consultar("SELECT numero, texto FROM pregunta ORDER BY numero"),
        asignaciones=datos,
        grupos=grupos_con_asignacion,
    )


@app.route("/api/encuestas", methods=["POST"])
def api_encuestas():
    if session.get("admin"):
        return error("El administrador no contesta encuestas; solo consulta los resultados.", None, 403)
    d = request.get_json(silent=True) or {}
    id_asignacion = texto(d, "id_asignacion")
    comentario = str(d.get("comentario", "")).strip()
    enviadas = d.get("respuestas")
    if not isinstance(enviadas, dict):
        enviadas = {}

    if not SOLO_DIGITOS.match(id_asignacion):
        return error("Elige grupo, materia y profesor.", "grupo")

    numeros = [p["numero"] for p in consultar("SELECT numero FROM pregunta ORDER BY numero")]
    if len(numeros) != 12:
        return error("El catálogo de preguntas debe tener las 12 preguntas antes de poder evaluar.", None, 409)

    faltan = []
    respuestas = []
    for n in numeros:
        valor = str(enviadas.get(str(n), "")).strip()
        if not re.match(r"^[1-5]$", valor):
            faltan.append(n)
        else:
            respuestas.append((n, int(valor)))
    if faltan:
        return error("Faltan por contestar las preguntas: " + ", ".join(str(n) for n in faltan) + ".", "preguntas")

    if len(comentario) > 200:
        return error("El comentario no debe pasar de 200 caracteres.", "comentario")

    try:
        guardar_encuesta(int(id_asignacion), comentario, respuestas)
    except pymysql.IntegrityError as e:
        if e.args and e.args[0] == 1452:
            return error("La asignación elegida ya no existe.", "grupo")
        return error_integridad(e, "No se pudo guardar la encuesta.", None)
    return jsonify({"ok": True})



# ---------------------------------------------------------------------
# Login / logout del administrador
# ---------------------------------------------------------------------
def destino_seguro(ruta):
    """Solo se permite regresar a rutas internas del sitio."""
    if ruta and ruta.startswith("/") and not ruta.startswith("//"):
        return ruta
    return url_for("evaluar")


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    siguiente = request.values.get("siguiente", "")
    mensaje = ""
    if request.method == "POST":
        clave = request.form.get("password", "")
        if hmac.compare_digest(clave.encode("utf-8"), ADMIN_PASSWORD.encode("utf-8")):
            session["admin"] = True
            return redirect(destino_seguro(siguiente))
        mensaje = "Contraseña incorrecta."
    return render_template("admin_login.html", mensaje=mensaje, siguiente=siguiente)


@app.route("/admin/logout", methods=["POST", "GET"])
def admin_logout():
    session.pop("admin", None)
    return redirect(url_for("menu"))


# ---------------------------------------------------------------------
# Resultados (solo administrador): estadísticas de las calificaciones
# ---------------------------------------------------------------------
def resumen_asignaciones():
    """Una fila por asignación con número de encuestas y promedio general."""
    filas = consultar(
        "SELECT a.id_asignacion, a.clave_grupo, m.nombre AS materia, "
        "CONCAT(p.nombre, ' ', p.ap_paterno, ' ', p.ap_materno) AS profesor, "
        "COUNT(DISTINCT e.id_encuesta) AS encuestas, "
        "AVG(r.valor) AS promedio "
        "FROM asignacion a "
        "JOIN materia m ON m.clave = a.clave_materia "
        "JOIN profesor p ON p.clave = a.clave_profesor "
        "LEFT JOIN encuesta e ON e.id_asignacion = a.id_asignacion "
        "LEFT JOIN respuesta r ON r.id_encuesta = e.id_encuesta "
        "GROUP BY a.id_asignacion, a.clave_grupo, m.nombre, p.nombre, p.ap_paterno, p.ap_materno "
        "ORDER BY a.clave_grupo, m.nombre"
    )
    for f in filas:
        f["promedio"] = round(float(f["promedio"]), 2) if f["promedio"] is not None else None
    return filas


def detalle_asignacion(id_asignacion):
    """Estadísticas de una asignación: promedio y distribución por pregunta, comentarios."""
    resumen = [f for f in resumen_asignaciones() if f["id_asignacion"] == id_asignacion]
    if not resumen:
        return None
    info = resumen[0]

    preguntas = consultar("SELECT numero, texto FROM pregunta ORDER BY numero")
    cuentas = consultar(
        "SELECT r.numero_pregunta AS numero, r.valor, COUNT(*) AS total "
        "FROM encuesta e JOIN respuesta r ON r.id_encuesta = e.id_encuesta "
        "WHERE e.id_asignacion = %s GROUP BY r.numero_pregunta, r.valor",
        (id_asignacion,),
    )
    por_pregunta = {}
    for c in cuentas:
        por_pregunta.setdefault(c["numero"], {})[c["valor"]] = c["total"]

    valores = list(range(ESCALA_MIN, ESCALA_MAX + 1))
    filas = []
    for p in preguntas:
        dist = por_pregunta.get(p["numero"], {})
        total = sum(dist.values())
        suma = sum(v * n for v, n in dist.items())
        filas.append({
            "numero": p["numero"],
            "texto": p["texto"],
            "total": total,
            "promedio": round(suma / total, 2) if total else None,
            "distribucion": [{"valor": v, "total": dist.get(v, 0)} for v in valores],
        })

    comentarios = consultar(
        "SELECT fecha, comentario FROM encuesta "
        "WHERE id_asignacion = %s AND comentario IS NOT NULL AND comentario <> '' "
        "ORDER BY fecha DESC",
        (id_asignacion,),
    )
    return {"info": info, "preguntas": filas, "comentarios": comentarios}


def resultados():
    resumen = resumen_asignaciones()
    elegida = request.args.get("asignacion", "").strip()
    detalle = None
    if SOLO_DIGITOS.match(elegida):
        detalle = detalle_asignacion(int(elegida))
    con_datos = [f for f in resumen if f["promedio"] is not None]
    total_encuestas = sum(f["encuestas"] for f in resumen)
    promedio_global = (round(sum(f["promedio"] for f in con_datos) / len(con_datos), 2)
                       if con_datos else None)
    return render_template(
        "resultados.html",
        resumen=resumen,
        detalle=detalle,
        elegida=elegida if detalle else "",
        total_encuestas=total_encuestas,
        promedio_global=promedio_global,
        escala_max=ESCALA_MAX,
    )


# ---------------------------------------------------------------------
# PDF de resultados (solo administrador)
# ---------------------------------------------------------------------
def color_promedio(promedio):
    from reportlab.lib import colors
    if promedio is None:
        return colors.HexColor("#999999")
    proporcion = (promedio - ESCALA_MIN) / float(ESCALA_MAX - ESCALA_MIN)
    if proporcion >= 0.8:
        return colors.HexColor("#1b7f3b")
    if proporcion >= 0.6:
        return colors.HexColor("#c98a00")
    return colors.HexColor("#b00020")


def barra(promedio, ancho=110, alto=9):
    from reportlab.graphics.shapes import Drawing, Rect
    from reportlab.lib import colors
    d = Drawing(ancho, alto)
    d.add(Rect(0, 0, ancho, alto, fillColor=colors.HexColor("#e9ecef"), strokeColor=None))
    if promedio is not None:
        llena = ancho * (promedio - ESCALA_MIN) / float(ESCALA_MAX - ESCALA_MIN)
        d.add(Rect(0, 0, max(llena, 0), alto, fillColor=color_promedio(promedio), strokeColor=None))
    return d


def construir_pdf(id_asignacion=None):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    estilos = getSampleStyleSheet()
    titulo = ParagraphStyle("t", parent=estilos["Title"], fontSize=18, textColor=colors.HexColor("#2c3e50"))
    sub = ParagraphStyle("s", parent=estilos["Heading2"], fontSize=12, textColor=colors.HexColor("#2c3e50"))
    normal = ParagraphStyle("n", parent=estilos["Normal"], fontSize=9, leading=11)
    chico = ParagraphStyle("c", parent=normal, fontSize=8, textColor=colors.HexColor("#555555"))

    def p(texto, estilo=normal):
        return Paragraph(escape(str(texto)), estilo)

    def tabla(datos, anchos):
        t = Table(datos, colWidths=anchos, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#070708")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cccccc")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8f9fa")]),
        ]))
        return t

    def cab(texto):
        return Paragraph("<font color='white'><b>%s</b></font>" % escape(texto), normal)

    def numero(valor):
        return "%.2f" % valor if valor is not None else "Sin datos"

    historia = []
    ahora = datetime.now().strftime("%d/%m/%Y %H:%M")
    ancho_util = letter[0] - 3 * cm

    if id_asignacion is None:
        resumen = resumen_asignaciones()
        historia.append(Paragraph("Resultados de la evaluación docente", titulo))
        historia.append(p("Resumen general · Generado el " + ahora, chico))
        historia.append(Spacer(1, 10))
        con_datos = [f for f in resumen if f["promedio"] is not None]
        promedio_global = (sum(f["promedio"] for f in con_datos) / len(con_datos)) if con_datos else None
        historia.append(p("Encuestas contestadas: %d · Promedio global: %s (escala de %d a %d)" % (
            sum(f["encuestas"] for f in resumen), numero(promedio_global), ESCALA_MIN, ESCALA_MAX)))
        historia.append(Spacer(1, 10))
        filas = [[cab("Grupo"), cab("Materia"), cab("Profesor"), cab("Encuestas"), cab("Promedio"), cab("")]]
        for f in resumen:
            filas.append([p(f["clave_grupo"]), p(f["materia"]), p(f["profesor"]),
                          str(f["encuestas"]), numero(f["promedio"]), barra(f["promedio"], 70)])
        if len(filas) == 1:
            historia.append(p("Todavía no hay asignaciones registradas."))
        else:
            historia.append(tabla(filas, [1.9 * cm, 4.6 * cm, 4.6 * cm, 1.8 * cm, 1.9 * cm, 2.9 * cm]))
        nombre = "resultados_generales.pdf"
    else:
        d = detalle_asignacion(id_asignacion)
        if d is None:
            return None, None
        i = d["info"]
        historia.append(Paragraph("Resultados de la evaluación docente", titulo))
        historia.append(p("Generado el " + ahora, chico))
        historia.append(Spacer(1, 10))
        historia.append(p("Grupo: %s" % i["clave_grupo"]))
        historia.append(p("Materia: %s" % i["materia"]))
        historia.append(p("Profesor: %s" % i["profesor"]))
        historia.append(p("Encuestas contestadas: %d · Promedio general: %s (escala de %d a %d)" % (
            i["encuestas"], numero(i["promedio"]), ESCALA_MIN, ESCALA_MAX)))
        historia.append(Spacer(1, 12))
        historia.append(Paragraph("Promedio por pregunta", sub))
        valores = list(range(ESCALA_MIN, ESCALA_MAX + 1))
        filas = [[cab("Pregunta"), cab("Prom."), cab("")] + [cab(str(v)) for v in valores]]
        for q in d["preguntas"]:
            filas.append([p("%d. %s" % (q["numero"], q["texto"])), numero(q["promedio"]),
                          barra(q["promedio"], 60)] + [str(x["total"]) for x in q["distribucion"]])
        extra = len(valores)
        anchos = [ancho_util - 2.0 * cm - 2.3 * cm - extra * 0.9 * cm, 2.0 * cm, 2.3 * cm] + [0.9 * cm] * extra
        historia.append(tabla(filas, anchos))
        historia.append(p("Las columnas %s son cuántos alumnos eligieron cada calificación." % "–".join(
            [str(valores[0]), str(valores[-1])]), chico))
        if d["comentarios"]:
            historia.append(Spacer(1, 12))
            historia.append(Paragraph("Comentarios (anónimos)", sub))
            for c in d["comentarios"]:
                fecha = c["fecha"].strftime("%d/%m/%Y") if hasattr(c["fecha"], "strftime") else str(c["fecha"])
                historia.append(p("• [%s] %s" % (fecha, c["comentario"])))
                historia.append(Spacer(1, 3))
        nombre = "resultados_%s_%s.pdf" % (i["clave_grupo"], re.sub(r"[^A-Za-z0-9]+", "_", unicodedata.normalize("NFD", i["materia"]).encode("ascii", "ignore").decode()).strip("_"))

    buffer = io.BytesIO()
    SimpleDocTemplate(buffer, pagesize=letter, leftMargin=1.5 * cm, rightMargin=1.5 * cm,
                      topMargin=1.5 * cm, bottomMargin=1.5 * cm,
                      title="Resultados de la evaluación docente").build(historia)
    return buffer.getvalue(), nombre


@app.route("/evaluar/pdf")
@solo_admin
def resultados_pdf():
    elegida = request.args.get("asignacion", "").strip()
    if elegida and not SOLO_DIGITOS.match(elegida):
        return "Asignación no válida.", 400
    contenido, nombre = construir_pdf(int(elegida) if elegida else None)
    if contenido is None:
        return "La asignación no existe.", 404
    return Response(contenido, mimetype="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="%s"' % nombre})
