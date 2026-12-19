"""Aplicación Flask – Centro Médico "Salud Vital".
Sin ORM: SQL escrito a mano, siempre parametrizado (psycopg2)."""
import os
from datetime import date
from decimal import Decimal

from dotenv import load_dotenv
from flask import Flask, flash, redirect, render_template, request, session, url_for
from psycopg2 import errors
from werkzeug.security import check_password_hash

import db
from auth import login_required, roles_required

load_dotenv()
app = Flask(__name__)
app.secret_key = os.environ["SECRET_KEY"]

DIAS = {1: "Lunes", 2: "Martes", 3: "Miércoles", 4: "Jueves", 5: "Viernes", 6: "Sábado", 7: "Domingo"}
RECEP = ("RECEPCIONISTA", "ADMINISTRADOR")
REPORTES = ("DIRECCION", "ADMINISTRADOR")
MINUTOS_POR_CITA = 30  # supuesto para el % de ocupación (ver README)


# ---------- utilidades ----------
def campo(name, label, type="text", options=None, required=True, **extra):
    d = {"name": name, "label": label, "type": type, "required": required, **extra}
    if options is not None:
        d["options"] = options
    return d


def catalogo(sql, k, l):
    return [(r[k], r[l]) for r in db.fetch_all(sql)]


def tipos_consulta():
    return catalogo("SELECT id_tipo, nombre FROM tipo_consulta ORDER BY id_tipo", "id_tipo", "nombre")


def medicos():
    return catalogo(
        "SELECT id_medico, primer_nombre || ' ' || primer_apellido AS nombre FROM medico ORDER BY primer_apellido",
        "id_medico", "nombre")


def especialidades():
    return catalogo("SELECT id_especialidad, nombre FROM especialidad ORDER BY nombre", "id_especialidad", "nombre")


def medico_disponible(id_medico, fecha, hora):
    """True si el médico tiene un horario laboral que cubre fecha y hora."""
    return db.fetch_one(
        "SELECT 1 FROM horario WHERE id_medico = %s "
        "AND dia_semana = EXTRACT(ISODOW FROM %s::date) "
        "AND %s::time >= hora_inicio AND %s::time < hora_fin",
        (id_medico, fecha, hora, hora),
    )


SQL_COSTO_PACIENTE = """
    SELECT p.cedula, p.primer_nombre || ' ' || p.primer_apellido AS paciente,
           p.tipo_paciente, tc.nombre AS consulta, tc.costo,
           COALESCE(cv.descuento, 0) AS pct_descuento
    FROM paciente p
    CROSS JOIN tipo_consulta tc
    LEFT JOIN conveniado cn ON cn.cedula = p.cedula
    LEFT JOIN convenio cv ON cv.id_convenio = cn.id_convenio
         AND %(fecha)s::date BETWEEN cv.fecha_inicio AND cv.fecha_fin
    WHERE p.cedula = %(cedula)s AND tc.id_tipo = %(tipo)s
"""


# ---------- sesión ----------
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = db.fetch_one(
            "SELECT u.username, u.password_hash, r.nombre AS rol "
            "FROM usuario u JOIN rol r ON r.id_rol = u.id_rol "
            "WHERE u.username = %s AND u.activo",
            (request.form["username"],),
        )
        if u and check_password_hash(u["password_hash"], request.form["password"]):
            session.clear()
            session["user"], session["rol"] = u["username"], u["rol"]
            return redirect(url_for("index"))
        flash("Usuario o contraseña incorrectos.")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def index():
    return render_template("index.html")


# ---------- recepcionista ----------
@app.route("/medicos")
@roles_required(*RECEP)
def lista_medicos():
    esp = request.args.get("especialidad") or None
    filas = db.fetch_all(
        "SELECT m.id_medico, m.primer_nombre || ' ' || m.primer_apellido AS medico, "
        "       e.nombre AS especialidad, h.dia_semana, h.hora_inicio, h.hora_fin "
        "FROM medico m "
        "JOIN medico_especialidad me ON me.id_medico = m.id_medico "
        "JOIN especialidad e ON e.id_especialidad = me.id_especialidad "
        "JOIN horario h ON h.id_medico = m.id_medico "
        "WHERE (%(esp)s::int IS NULL OR e.id_especialidad = %(esp)s::int) "
        "ORDER BY e.nombre, m.primer_apellido, h.dia_semana",
        {"esp": esp},
    )
    filas = [[f["medico"], f["especialidad"], DIAS[f["dia_semana"]], f["hora_inicio"], f["hora_fin"]] for f in filas]
    filtros = [campo("especialidad", "Especialidad", options=especialidades(), required=False, value=esp)]
    return render_template("tabla.html", titulo="Médicos disponibles por especialidad", filtros=filtros,
                           tablas=[{"columnas": ["Médico", "Especialidad", "Día", "Desde", "Hasta"], "filas": filas}])


@app.route("/costos")
@roles_required(*RECEP)
def costos():
    t = db.fetch_all("SELECT nombre, costo FROM tipo_consulta ORDER BY id_tipo")
    c = db.fetch_all("SELECT nombre_empresa, descuento, beneficios, fecha_inicio, fecha_fin FROM convenio ORDER BY nombre_empresa")
    return render_template("tabla.html", titulo="Costos de consulta y descuentos de convenios", filtros=[], tablas=[
        {"titulo": "Costo por tipo de consulta", "columnas": ["Tipo", "Costo"], "filas": [[x["nombre"], x["costo"]] for x in t]},
        {"titulo": "Convenios", "columnas": ["Empresa", "Descuento %", "Beneficios", "Inicio", "Fin"],
         "filas": [[x["nombre_empresa"], x["descuento"], x["beneficios"], x["fecha_inicio"], x["fecha_fin"]] for x in c]},
    ])


@app.route("/calcular", methods=["GET", "POST"])
@roles_required(*RECEP)
def calcular():
    resultado = None
    if request.method == "POST":
        r = db.fetch_one(SQL_COSTO_PACIENTE, {"cedula": request.form["cedula"], "tipo": request.form["id_tipo"],
                                              "fecha": date.today()})
        if not r:
            flash("No existe un paciente con esa cédula.")
        else:
            desc = (r["costo"] * r["pct_descuento"] / 100).quantize(Decimal("0.01"))
            resultado = [("Paciente", r["paciente"]), ("Categoría", r["tipo_paciente"]), ("Consulta", r["consulta"]),
                         ("Costo base", r["costo"]), ("Descuento %", r["pct_descuento"]),
                         ("Descuento $", desc), ("Total consulta", r["costo"] - desc)]
    campos = [campo("cedula", "Cédula del paciente"), campo("id_tipo", "Tipo de consulta", options=tipos_consulta())]
    return render_template("form.html", titulo="Calcular costo de una consulta", campos=campos,
                           accion=url_for("calcular"), resultado=resultado)


@app.route("/pacientes")
@roles_required(*RECEP)
def pacientes():
    f = db.fetch_all(
        "SELECT p.cedula, p.primer_nombre || ' ' || p.primer_apellido AS nombre, p.tipo_paciente, p.correo_electronico, p.ciudad "
        "FROM paciente p ORDER BY p.primer_apellido, p.primer_nombre")
    return render_template("tabla.html", titulo="Pacientes", filtros=[], enlace=("Nuevo paciente", url_for("paciente_nuevo")),
                           tablas=[{"columnas": ["Cédula", "Nombre", "Categoría", "Correo", "Ciudad"],
                                    "filas": [[x["cedula"], x["nombre"], x["tipo_paciente"], x["correo_electronico"], x["ciudad"]] for x in f]}])


@app.route("/pacientes/nuevo", methods=["GET", "POST"])
@roles_required(*RECEP)
def paciente_nuevo():
    if request.method == "POST":
        f = request.form
        tipo = f["tipo_paciente"]
        try:
            with db.cursor(commit=True) as cur:
                cur.execute(
                    "INSERT INTO paciente (cedula, primer_nombre, segundo_nombre, primer_apellido, segundo_apellido, "
                    "correo_electronico, ciudad, barrio, calle, num_casa, tipo_paciente) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (f["cedula"], f["primer_nombre"], f.get("segundo_nombre") or None, f["primer_apellido"],
                     f.get("segundo_apellido") or None, f.get("correo_electronico") or None, f["ciudad"],
                     f.get("barrio") or None, f.get("calle") or None, f.get("num_casa") or None, tipo))
                if tipo == "PARTICULAR":
                    cur.execute("INSERT INTO particular (cedula) VALUES (%s)", (f["cedula"],))
                elif tipo == "AFILIADO":
                    cur.execute("INSERT INTO afiliado (cedula, num_afiliacion, id_aseguradora) VALUES (%s,%s,%s)",
                                (f["cedula"], f["num_afiliacion"], f["id_aseguradora"]))
                else:
                    cur.execute("INSERT INTO conveniado (cedula, id_convenio) VALUES (%s,%s)",
                                (f["cedula"], f["id_convenio"]))
                if f.get("telefono"):
                    cur.execute("INSERT INTO paciente_telefono (cedula, telefono) VALUES (%s,%s)", (f["cedula"], f["telefono"]))
            flash("Paciente registrado.")
            return redirect(url_for("pacientes"))
        except errors.UniqueViolation:
            flash("Ya existe un paciente con esa cédula, correo o número de afiliación.")
        except (errors.NotNullViolation, errors.ForeignKeyViolation, errors.CheckViolation):
            flash("Datos incompletos o inválidos para la categoría elegida.")
    asegs = catalogo("SELECT id_aseguradora, nombre FROM aseguradora ORDER BY nombre", "id_aseguradora", "nombre")
    convs = catalogo("SELECT id_convenio, nombre_empresa FROM convenio ORDER BY nombre_empresa", "id_convenio", "nombre_empresa")
    campos = [
        campo("cedula", "Cédula"), campo("primer_nombre", "Primer nombre"),
        campo("segundo_nombre", "Segundo nombre", required=False), campo("primer_apellido", "Primer apellido"),
        campo("segundo_apellido", "Segundo apellido", required=False),
        campo("correo_electronico", "Correo", type="email", required=False),
        campo("telefono", "Teléfono", required=False), campo("ciudad", "Ciudad"),
        campo("barrio", "Barrio", required=False), campo("calle", "Calle", required=False),
        campo("num_casa", "Número de casa", required=False),
        campo("tipo_paciente", "Categoría", options=[("PARTICULAR", "Particular"), ("AFILIADO", "Afiliado"), ("CONVENIADO", "Conveniado")]),
        campo("num_afiliacion", "N.º de afiliación (solo afiliados)", required=False),
        campo("id_aseguradora", "Aseguradora (solo afiliados)", options=asegs, required=False),
        campo("id_convenio", "Convenio (solo conveniados)", options=convs, required=False),
    ]
    return render_template("form.html", titulo="Nuevo paciente", campos=campos, accion=url_for("paciente_nuevo"))


@app.route("/citas")
@roles_required(*RECEP)
def citas():
    dia = request.args.get("fecha") or str(date.today())
    f = db.fetch_all(
        "SELECT ci.id_cita, ci.fecha, COALESCE(ci.hora_programada::text, 'Turno ' || ci.numero_turno) AS cuando, "
        "       p.primer_nombre || ' ' || p.primer_apellido AS paciente, p.cedula, "
        "       m.primer_nombre || ' ' || m.primer_apellido AS medico, tc.nombre AS tipo, e.nombre AS estado "
        "FROM cita_medica ci JOIN paciente p ON p.cedula = ci.cedula JOIN medico m ON m.id_medico = ci.id_medico "
        "JOIN tipo_consulta tc ON tc.id_tipo = ci.id_tipo JOIN estado_cita e ON e.id_estado = ci.id_estado "
        "WHERE ci.fecha = %s ORDER BY ci.hora_programada NULLS LAST, ci.numero_turno",
        (dia,))
    servicios = catalogo("SELECT id_servicio, nombre FROM servicio_extra ORDER BY nombre", "id_servicio", "nombre")
    return render_template("citas.html", citas=f, fecha=dia, servicios=servicios)


@app.route("/citas/nueva", methods=["GET", "POST"])
@roles_required(*RECEP)
def cita_nueva():
    if request.method == "POST":
        f = request.form
        if not medico_disponible(f["id_medico"], f["fecha"], f["hora"]):
            flash("El médico no atiende en ese día y hora.")
        else:
            try:
                db.execute(
                    "INSERT INTO cita_medica (cedula, id_tipo, id_estado, id_medico, fecha, tipo_atencion, hora_programada) "
                    "VALUES (%s, %s, (SELECT id_estado FROM estado_cita WHERE nombre = 'PROGRAMADA'), %s, %s, 'PROGRAMADA', %s)",
                    (f["cedula"], f["id_tipo"], f["id_medico"], f["fecha"], f["hora"]))
                flash("Cita agendada.")
                return redirect(url_for("citas", fecha=f["fecha"]))
            except errors.UniqueViolation:
                flash("Ese médico ya tiene una cita a esa hora.")
            except errors.ForeignKeyViolation:
                flash("La cédula no corresponde a un paciente registrado.")
    campos = [campo("cedula", "Cédula del paciente"), campo("id_tipo", "Tipo de consulta", options=tipos_consulta()),
              campo("id_medico", "Médico", options=medicos()), campo("fecha", "Fecha", type="date"),
              campo("hora", "Hora", type="time")]
    return render_template("form.html", titulo="Agendar cita", campos=campos, accion=url_for("cita_nueva"))


@app.route("/citas/sin-cita", methods=["GET", "POST"])
@roles_required(*RECEP)
def cita_sin_cita():
    if request.method == "POST":
        f = request.form
        hoy = date.today()
        ahora = db.fetch_one("SELECT LOCALTIME(0)::text AS h")["h"]
        if not medico_disponible(f["id_medico"], hoy, ahora):
            flash("El médico no está en horario de atención en este momento.")
        else:
            try:
                with db.cursor(commit=True) as cur:
                    cur.execute("SELECT COALESCE(MAX(numero_turno), 0) + 1 AS t FROM cita_medica "
                                "WHERE id_medico = %s AND fecha = %s", (f["id_medico"], hoy))
                    turno = cur.fetchone()["t"]
                    cur.execute(
                        "INSERT INTO cita_medica (cedula, id_tipo, id_estado, id_medico, fecha, tipo_atencion, numero_turno, hora_llegada) "
                        "VALUES (%s, %s, (SELECT id_estado FROM estado_cita WHERE nombre = 'EN_CURSO'), %s, %s, 'SIN_CITA', %s, LOCALTIME(0))",
                        (f["cedula"], f["id_tipo"], f["id_medico"], hoy, turno))
                flash(f"Atención sin cita registrada. Turno n.º {turno}.")
                return redirect(url_for("citas"))
            except errors.ForeignKeyViolation:
                flash("La cédula no corresponde a un paciente registrado.")
    campos = [campo("cedula", "Cédula del paciente"), campo("id_tipo", "Tipo de consulta", options=tipos_consulta()),
              campo("id_medico", "Médico", options=medicos())]
    return render_template("form.html", titulo="Atención sin cita previa", campos=campos, accion=url_for("cita_sin_cita"))


@app.post("/citas/<int:id_cita>/llegada")
@roles_required(*RECEP)
def llegada(id_cita):
    n = db.execute(
        "UPDATE cita_medica SET id_estado = (SELECT id_estado FROM estado_cita WHERE nombre = 'EN_CURSO'), "
        "hora_llegada = LOCALTIME(0) "
        "WHERE id_cita = %s AND id_estado = (SELECT id_estado FROM estado_cita WHERE nombre = 'PROGRAMADA')", (id_cita,))
    flash("Llegada registrada: cita en curso." if n else "La cita no está en estado PROGRAMADA.")
    return redirect(request.referrer or url_for("citas"))


@app.post("/citas/<int:id_cita>/cancelar")
@roles_required(*RECEP)
def cancelar(id_cita):
    n = db.execute(
        "UPDATE cita_medica SET id_estado = (SELECT id_estado FROM estado_cita WHERE nombre = 'CANCELADA') "
        "WHERE id_cita = %s AND id_estado = (SELECT id_estado FROM estado_cita WHERE nombre = 'PROGRAMADA')", (id_cita,))
    flash("Cita cancelada." if n else "Solo se pueden cancelar citas PROGRAMADAS.")
    return redirect(request.referrer or url_for("citas"))


@app.post("/citas/<int:id_cita>/servicio")
@roles_required(*RECEP)
def cargar_servicio(id_cita):
    try:
        db.execute("INSERT INTO cita_servicio (id_cita, id_servicio, fecha, hora, cantidad) "
                   "SELECT %s, %s, CURRENT_DATE, LOCALTIME(0), %s "
                   "WHERE EXISTS (SELECT 1 FROM cita_medica ci JOIN estado_cita e ON e.id_estado = ci.id_estado "
                   "              WHERE ci.id_cita = %s AND e.nombre = 'EN_CURSO')",
                   (id_cita, request.form["id_servicio"], request.form.get("cantidad", 1), id_cita, ))
        flash("Servicio cargado a la cuenta (solo aplica si la cita está EN_CURSO).")
    except (errors.UniqueViolation, errors.CheckViolation):
        flash("No se pudo cargar el servicio (¿repetido en el mismo segundo o cantidad inválida?).")
    return redirect(request.referrer or url_for("citas"))


@app.post("/citas/<int:id_cita>/finalizar")
@roles_required(*RECEP)
def finalizar(id_cita):
    pagado = request.form.get("pagado") == "si"
    with db.cursor(commit=True) as cur:
        cur.execute(
            "SELECT tc.costo, COALESCE(cv.descuento, 0) AS pct "
            "FROM cita_medica ci JOIN tipo_consulta tc ON tc.id_tipo = ci.id_tipo "
            "LEFT JOIN conveniado cn ON cn.cedula = ci.cedula "
            "LEFT JOIN convenio cv ON cv.id_convenio = cn.id_convenio AND ci.fecha BETWEEN cv.fecha_inicio AND cv.fecha_fin "
            "WHERE ci.id_cita = %s AND ci.id_estado = (SELECT id_estado FROM estado_cita WHERE nombre = 'EN_CURSO')", (id_cita,))
        c = cur.fetchone()
        if not c:
            flash("Solo se pueden finalizar citas EN_CURSO.")
            return redirect(request.referrer or url_for("citas"))
        descuento = (c["costo"] * c["pct"] / 100).quantize(Decimal("0.01"))
        cur.execute("UPDATE cita_medica SET id_estado = (SELECT id_estado FROM estado_cita WHERE nombre = 'FINALIZADA') "
                    "WHERE id_cita = %s", (id_cita,))
        cur.execute("INSERT INTO factura (id_cita, costo_consulta, descuento, estado_pago) VALUES (%s, %s, %s, %s) "
                    "RETURNING id_factura", (id_cita, c["costo"], descuento, "PAGADA" if pagado else "PENDIENTE"))
        id_factura = cur.fetchone()["id_factura"]
        cur.execute("SELECT total FROM v_factura WHERE id_factura = %s", (id_factura,))
        total = cur.fetchone()["total"]
        if not pagado:
            cur.execute("INSERT INTO deuda (id_factura, id_deuda, saldo_pendiente) VALUES (%s, 1, %s)", (id_factura, total))
    flash(f"Factura #{id_factura} generada. Total: {total}" + ("" if pagado else " (registrada como deuda)."))
    return redirect(request.referrer or url_for("citas"))


# ---------- administrador ----------
@app.route("/admin/costos", methods=["GET", "POST"])
@roles_required("ADMINISTRADOR")
def admin_costos():
    if request.method == "POST":
        try:
            db.execute("UPDATE tipo_consulta SET costo = %s WHERE id_tipo = %s", (request.form["costo"], request.form["id_tipo"]))
            flash("Costo actualizado.")
        except errors.CheckViolation:
            flash("El costo no puede ser negativo.")
    campos = [campo("id_tipo", "Tipo de consulta", options=tipos_consulta()),
              campo("costo", "Nuevo costo", type="number", step="0.01", min="0")]
    return render_template("form.html", titulo="Modificar costo de consulta", campos=campos, accion=url_for("admin_costos"))


@app.route("/admin/convenios", methods=["GET", "POST"])
@roles_required("ADMINISTRADOR")
def admin_convenios():
    if request.method == "POST":
        f = request.form
        try:
            db.execute("UPDATE convenio SET descuento = %s, beneficios = COALESCE(NULLIF(%s, ''), beneficios) "
                       "WHERE id_convenio = %s", (f["descuento"], f.get("beneficios", ""), f["id_convenio"]))
            flash("Convenio actualizado.")
        except errors.CheckViolation:
            flash("El descuento debe estar entre 0 y 100.")
    convs = catalogo("SELECT id_convenio, nombre_empresa FROM convenio ORDER BY nombre_empresa", "id_convenio", "nombre_empresa")
    campos = [campo("id_convenio", "Convenio", options=convs),
              campo("descuento", "Descuento (%)", type="number", step="0.01", min="0", max="100"),
              campo("beneficios", "Beneficios (vacío = no cambiar)", required=False)]
    return render_template("form.html", titulo="Definir descuentos y beneficios de convenios", campos=campos,
                           accion=url_for("admin_convenios"))


# ---------- reportes ----------
@app.route("/reportes/servicios")
@roles_required(*REPORTES)
def rep_servicios():
    s = db.fetch_all("SELECT nombre, tipo, descripcion, costo FROM servicio_extra ORDER BY tipo, nombre")
    e = db.fetch_all("SELECT e.nombre AS especialidad, m.primer_nombre || ' ' || m.primer_apellido AS medico "
                     "FROM especialidad e LEFT JOIN medico_especialidad me ON me.id_especialidad = e.id_especialidad "
                     "LEFT JOIN medico m ON m.id_medico = me.id_medico ORDER BY e.nombre, m.primer_apellido")
    return render_template("tabla.html", titulo="Servicios y especialidades disponibles", filtros=[], tablas=[
        {"titulo": "Servicios adicionales", "columnas": ["Servicio", "Tipo", "Descripción", "Costo"],
         "filas": [[x["nombre"], x["tipo"], x["descripcion"], x["costo"]] for x in s]},
        {"titulo": "Especialidades y médicos", "columnas": ["Especialidad", "Médico"],
         "filas": [[x["especialidad"], x["medico"] or "—"] for x in e]},
    ])


@app.route("/reportes/citas-paciente")
@roles_required(*REPORTES, "RECEPCIONISTA")
def rep_citas_paciente():
    ced = request.args.get("cedula", "").strip()
    filas = []
    if ced:
        filas = db.fetch_all(
            "SELECT ci.fecha, COALESCE(ci.hora_programada::text, 'Turno ' || ci.numero_turno) AS cuando, "
            "       m.primer_nombre || ' ' || m.primer_apellido AS medico, tc.nombre AS tipo, e.nombre AS estado "
            "FROM cita_medica ci JOIN medico m ON m.id_medico = ci.id_medico "
            "JOIN tipo_consulta tc ON tc.id_tipo = ci.id_tipo JOIN estado_cita e ON e.id_estado = ci.id_estado "
            "WHERE ci.cedula = %s ORDER BY ci.fecha DESC, ci.hora_programada DESC", (ced,))
    return render_template("tabla.html", titulo="Citas de un paciente", filtros=[campo("cedula", "Cédula", value=ced)],
                           tablas=[{"columnas": ["Fecha", "Hora/Turno", "Médico", "Consulta", "Estado"],
                                    "filas": [[x["fecha"], x["cuando"], x["medico"], x["tipo"], x["estado"]] for x in filas]}])


@app.route("/reportes/ingresos-mensuales")
@roles_required(*REPORTES)
def rep_ingresos():
    anio = request.args.get("anio") or date.today().year
    f = db.fetch_all(
        "SELECT to_char(cs.fecha, 'YYYY-MM') AS mes, SUM(se.costo * cs.cantidad) AS ingresos, SUM(cs.cantidad) AS unidades "
        "FROM cita_servicio cs JOIN servicio_extra se ON se.id_servicio = cs.id_servicio "
        "WHERE EXTRACT(YEAR FROM cs.fecha) = %s GROUP BY 1 ORDER BY 1", (anio,))
    return render_template("tabla.html", titulo="Ingresos mensuales por servicios adicionales",
                           filtros=[campo("anio", "Año", type="number", value=anio)],
                           tablas=[{"columnas": ["Mes", "Ingresos", "Unidades"],
                                    "filas": [[x["mes"], x["ingresos"], x["unidades"]] for x in f]}])


@app.route("/reportes/estadisticas")
@roles_required(*REPORTES)
def rep_estadisticas():
    hoy = date.today()
    ini = request.args.get("desde") or str(hoy.replace(day=1))
    fin = request.args.get("hasta") or str(hoy)
    p = {"ini": ini, "fin": fin, "slot": MINUTOS_POR_CITA}
    ocup = db.fetch_all(
        "SELECT m.primer_nombre || ' ' || m.primer_apellido AS medico, COALESCE(c.citas, 0) AS citas, "
        "  ROUND(100.0 * COALESCE(c.citas, 0) * %(slot)s / "
        "        NULLIF(h.min_sem * GREATEST(((%(fin)s::date - %(ini)s::date) + 1) / 7.0, 1), 0), 1) AS ocupacion "
        "FROM medico m "
        "LEFT JOIN (SELECT id_medico, SUM(EXTRACT(EPOCH FROM (hora_fin - hora_inicio)) / 60) AS min_sem "
        "           FROM horario GROUP BY id_medico) h ON h.id_medico = m.id_medico "
        "LEFT JOIN (SELECT ci.id_medico, COUNT(*) AS citas FROM cita_medica ci "
        "           JOIN estado_cita e ON e.id_estado = ci.id_estado "
        "           WHERE ci.fecha BETWEEN %(ini)s AND %(fin)s AND e.nombre NOT IN ('CANCELADA', 'NO_ASISTIO') "
        "           GROUP BY ci.id_medico) c ON c.id_medico = m.id_medico "
        "ORDER BY ocupacion DESC NULLS LAST", p)
    top = db.fetch_all(
        "SELECT se.nombre, SUM(cs.cantidad) AS veces FROM cita_servicio cs "
        "JOIN servicio_extra se ON se.id_servicio = cs.id_servicio "
        "WHERE cs.fecha BETWEEN %(ini)s AND %(fin)s GROUP BY se.nombre ORDER BY veces DESC, se.nombre", p)
    cons = db.fetch_all(
        "SELECT tc.nombre, COUNT(*) AS veces FROM cita_medica ci JOIN tipo_consulta tc ON tc.id_tipo = ci.id_tipo "
        "WHERE ci.fecha BETWEEN %(ini)s AND %(fin)s GROUP BY tc.nombre ORDER BY veces DESC, tc.nombre", p)
    canc = db.fetch_one(
        "SELECT COUNT(*) AS total, COUNT(*) FILTER (WHERE e.nombre = 'CANCELADA') AS canceladas, "
        "ROUND(100.0 * COUNT(*) FILTER (WHERE e.nombre = 'CANCELADA') / NULLIF(COUNT(*), 0), 1) AS tasa "
        "FROM cita_medica ci JOIN estado_cita e ON e.id_estado = ci.id_estado "
        "WHERE ci.fecha BETWEEN %(ini)s AND %(fin)s", p)
    filtros = [campo("desde", "Desde", type="date", value=ini), campo("hasta", "Hasta", type="date", value=fin)]
    return render_template("tabla.html", titulo="Estadísticas del centro médico", filtros=filtros, tablas=[
        {"titulo": f"Ocupación de médicos (cita = {MINUTOS_POR_CITA} min)", "columnas": ["Médico", "Citas atendidas/programadas", "Ocupación %"],
         "filas": [[x["medico"], x["citas"], x["ocupacion"] if x["ocupacion"] is not None else "—"] for x in ocup]},
        {"titulo": "Servicios adicionales más solicitados", "columnas": ["Servicio", "Unidades"],
         "filas": [[x["nombre"], x["veces"]] for x in top]},
        {"titulo": "Tipos de consulta más solicitados", "columnas": ["Consulta", "Citas"],
         "filas": [[x["nombre"], x["veces"]] for x in cons]},
        {"titulo": "Tasa de cancelación", "columnas": ["Citas", "Canceladas", "Tasa %"],
         "filas": [[canc["total"], canc["canceladas"], canc["tasa"] if canc["tasa"] is not None else "—"]]},
    ])


if __name__ == "__main__":
    app.run(debug=True)
