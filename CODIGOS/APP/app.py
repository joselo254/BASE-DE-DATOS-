"""Aplicación Flask – Centro Médico "Salud Vital".
Sin ORM: SQL escrito a mano, siempre parametrizado (psycopg2)."""
import os
import secrets
from datetime import date, time
from decimal import Decimal

from dotenv import load_dotenv
from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from markupsafe import Markup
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
ADMIN = ("ADMINISTRADOR",)


# ---------- protección CSRF ----------
@app.before_request
def csrf_protect():
    if request.method == "POST":
        esperado = session.get("csrf", "")
        recibido = request.form.get("csrf_token", "")
        if not esperado or not secrets.compare_digest(esperado, recibido):
            abort(400)


@app.context_processor
def inyectar_csrf():
    def csrf_input():
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        return Markup('<input type="hidden" name="csrf_token" value="%s">' % session["csrf"])
    return {"csrf_input": csrf_input}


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


def bloquear_agenda(cur, id_medico, fecha):
    cur.execute(
        "SELECT pg_advisory_xact_lock(%(id_medico)s::int, (%(fecha)s::date - DATE '2000-01-01'))",
        {"id_medico": id_medico, "fecha": fecha},
    )


def medico_disponible(id_medico, fecha, hora, excluir_cita=None, cur=None):
    """True si el médico tiene horario para la cita y no hay otro turno que se cruce."""
    sql = (
        "SELECT 1 FROM horario WHERE id_medico = %(id_medico)s "
        "AND dia_semana = EXTRACT(ISODOW FROM %(fecha)s::date) "
        "AND %(fecha)s::date + %(hora)s::time >= %(fecha)s::date + hora_inicio "
        "AND %(fecha)s::date + %(hora)s::time + INTERVAL '30 minutes' <= %(fecha)s::date + hora_fin "
        "AND NOT EXISTS (SELECT 1 FROM cita_medica ci "
        "                JOIN estado_cita ec ON ec.id_estado = ci.id_estado "
        "                WHERE ci.id_medico = %(id_medico)s AND ci.fecha = %(fecha)s::date "
        "                  AND ci.fecha + COALESCE(ci.hora_programada, ci.hora_llegada) < %(fecha)s::date + %(hora)s::time + INTERVAL '30 minutes' "
        "                  AND ci.fecha + COALESCE(ci.hora_programada, ci.hora_llegada) + INTERVAL '30 minutes' > %(fecha)s::date + %(hora)s::time "
        "                  AND ec.nombre NOT IN ('CANCELADA', 'NO_ASISTIO') "
        "                  AND (%(excluir_cita)s::int IS NULL OR ci.id_cita <> %(excluir_cita)s::int))"
    )
    params = {
        "id_medico": id_medico,
        "fecha": fecha,
        "hora": hora,
        "excluir_cita": excluir_cita,
    }
    if cur is not None:
        cur.execute(sql, params)
        return cur.fetchone()
    return db.fetch_one(sql, params)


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
            "SELECT u.username, u.password_hash, r.nombre AS rol, u.id_medico "
            "FROM usuario u JOIN rol r ON r.id_rol = u.id_rol "
            "WHERE u.username = %s AND u.activo",
            (request.form["username"],),
        )
        if u and check_password_hash(u["password_hash"], request.form["password"]):
            session.clear()
            session["user"], session["rol"] = u["username"], u["rol"]
            session["id_medico"] = u["id_medico"]
            session["csrf"] = secrets.token_hex(16)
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
    especialidad = request.args.get("especialidad")
    try:
        esp = int(especialidad) if especialidad else None
    except ValueError:
        abort(400, description="Especialidad inválida.")
    if esp is not None and esp <= 0:
        abort(400, description="Especialidad inválida.")
    fecha = _fecha_param("fecha", None)
    hora = _hora_param("hora")
    if bool(fecha) != bool(hora):
        flash("Para consultar disponibilidad por hora, indica también la fecha.")
    registros = db.fetch_all(
        "SELECT m.id_medico, m.primer_nombre || ' ' || m.primer_apellido AS medico, "
        "       e.nombre AS especialidad, h.dia_semana, h.hora_inicio, h.hora_fin "
        "FROM medico m "
        "JOIN medico_especialidad me ON me.id_medico = m.id_medico "
        "JOIN especialidad e ON e.id_especialidad = me.id_especialidad "
        "JOIN horario h ON h.id_medico = m.id_medico "
        "WHERE (%(esp)s::int IS NULL OR e.id_especialidad = %(esp)s::int) "
        "AND (%(fecha)s::date IS NULL OR h.dia_semana = EXTRACT(ISODOW FROM %(fecha)s::date)) "
        "AND (%(fecha)s::date IS NULL OR %(hora)s::time IS NULL OR "
        "     (%(fecha)s::date + %(hora)s::time >= %(fecha)s::date + h.hora_inicio "
        "      AND %(fecha)s::date + %(hora)s::time + INTERVAL '30 minutes' <= %(fecha)s::date + h.hora_fin)) "
        "AND (%(fecha)s::date IS NULL OR %(hora)s::time IS NULL OR NOT EXISTS ("
        "    SELECT 1 FROM cita_medica ci JOIN estado_cita ec ON ec.id_estado = ci.id_estado "
        "    WHERE ci.id_medico = m.id_medico AND ci.fecha = %(fecha)s::date "
        "    AND ci.fecha + COALESCE(ci.hora_programada, ci.hora_llegada) < %(fecha)s::date + %(hora)s::time + INTERVAL '30 minutes' "
        "    AND ci.fecha + COALESCE(ci.hora_programada, ci.hora_llegada) + INTERVAL '30 minutes' > %(fecha)s::date + %(hora)s::time "
        "    AND ec.nombre NOT IN ('CANCELADA', 'NO_ASISTIO'))) "
        "ORDER BY e.nombre, m.primer_apellido, h.dia_semana",
        {"esp": esp, "fecha": fecha, "hora": hora},
    )
    filas = [[f["medico"], f["especialidad"], DIAS[f["dia_semana"]], f["hora_inicio"], f["hora_fin"]]
             for f in registros]
    filtros = [
        campo("especialidad", "Especialidad", options=especialidades(), required=False, value=esp),
        campo("fecha", "Fecha", type="date", required=False, value=fecha),
        campo("hora", "Hora", type="time", required=False, value=hora),
    ]
    acciones = []
    for r in registros:
        acciones.append([{"label": "Agendar", "url": url_for(
            "cita_nueva", id_medico=r["id_medico"], fecha=fecha or "", hora=hora or ""
        )}])
    return render_template("tabla.html", titulo="Médicos disponibles por especialidad", filtros=filtros,
                           tablas=[{"columnas": ["Médico", "Especialidad", "Día", "Desde", "Hasta"],
                                    "filas": filas, "acciones": acciones}])


@app.route("/costos")
@roles_required(*RECEP)
def costos():
    t = db.fetch_all("SELECT nombre, costo FROM tipo_consulta ORDER BY id_tipo")
    c = db.fetch_all(
        "SELECT cv.nombre_empresa, cv.descuento, "
        "       COALESCE(STRING_AGG(cb.beneficio, ', ' ORDER BY cb.beneficio), '') AS beneficios, "
        "       cv.fecha_inicio, cv.fecha_fin FROM convenio cv "
        "LEFT JOIN convenio_beneficio cb ON cb.id_convenio = cv.id_convenio "
        "WHERE CURRENT_DATE BETWEEN cv.fecha_inicio AND cv.fecha_fin "
        "GROUP BY cv.id_convenio, cv.nombre_empresa, cv.descuento, cv.fecha_inicio, cv.fecha_fin "
        "ORDER BY cv.nombre_empresa",
    )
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
    acc = [[{"label": "Editar", "url": url_for("paciente_form", cedula=x["cedula"])},
            {"label": "Eliminar", "url": url_for("paciente_eliminar", cedula=x["cedula"]), "post": True,
             "confirm": "¿Eliminar a este paciente?"}] for x in f]
    return render_template("tabla.html", titulo="Pacientes", filtros=[], enlace=("Nuevo paciente", url_for("paciente_form")),
                           tablas=[{"columnas": ["Cédula", "Nombre", "Categoría", "Correo", "Ciudad"],
                                    "filas": [[x["cedula"], x["nombre"], x["tipo_paciente"], x["correo_electronico"], x["ciudad"]] for x in f],
                                    "acciones": acc}])


def _vacio(v):
    v = (v or "").strip()
    return v or None


def _fecha_param(nombre, defecto):
    valor = request.args.get(nombre)
    if not valor:
        return defecto
    try:
        return date.fromisoformat(valor)
    except ValueError:
        abort(400, description=f"Fecha inválida en el parámetro {nombre}.")


def _hora_param(nombre):
    valor = request.args.get(nombre)
    if not valor:
        return None
    try:
        return time.fromisoformat(valor)
    except ValueError:
        abort(400, description=f"Hora inválida en el parámetro {nombre}.")


@app.route("/pacientes/nuevo", methods=["GET", "POST"])
@app.route("/pacientes/<cedula>/editar", methods=["GET", "POST"])
@roles_required(*RECEP)
def paciente_form(cedula=None):
    editando = cedula is not None
    actual = None
    if editando:
        actual = db.fetch_one(
            "SELECT p.*, a.num_afiliacion, a.id_aseguradora, cn.id_convenio, "
            "       (SELECT STRING_AGG(t.telefono, ', ' ORDER BY t.telefono) FROM paciente_telefono t WHERE t.cedula = p.cedula) AS telefono "
            "FROM paciente p LEFT JOIN afiliado a ON a.cedula = p.cedula LEFT JOIN conveniado cn ON cn.cedula = p.cedula "
            "WHERE p.cedula = %s", (cedula,))
        if not actual:
            abort(404)
    if request.method == "POST":
        f = request.form
        tipo = actual["tipo_paciente"] if editando else f["tipo_paciente"]
        ced = cedula if editando else f["cedula"].strip()
        datos = (f["primer_nombre"], _vacio(f.get("segundo_nombre")), f["primer_apellido"], _vacio(f.get("segundo_apellido")),
                 _vacio(f.get("correo_electronico")), _vacio(f.get("fecha_nacimiento")), _vacio(f.get("cedula_codeudor")),
                 f["ciudad"], _vacio(f.get("barrio")), _vacio(f.get("calle")), _vacio(f.get("num_casa")))
        try:
            with db.cursor(commit=True) as cur:
                if editando:
                    cur.execute(
                        "UPDATE paciente SET primer_nombre=%s, segundo_nombre=%s, primer_apellido=%s, segundo_apellido=%s, "
                        "correo_electronico=%s, fecha_nacimiento=%s, cedula_codeudor=%s, ciudad=%s, barrio=%s, calle=%s, num_casa=%s WHERE cedula=%s", datos + (ced,))
                else:
                    cur.execute(
                        "INSERT INTO paciente (primer_nombre, segundo_nombre, primer_apellido, segundo_apellido, correo_electronico, "
                        "fecha_nacimiento, cedula_codeudor, ciudad, barrio, calle, num_casa, tipo_paciente, cedula) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        datos + (tipo, ced))
                    if tipo == "PARTICULAR":
                        cur.execute("INSERT INTO particular (cedula) VALUES (%s)", (ced,))
                    elif tipo == "AFILIADO":
                        cur.execute("INSERT INTO afiliado (cedula, num_afiliacion, id_aseguradora) VALUES (%s,%s,%s)",
                                    (ced, _vacio(f.get("num_afiliacion")), _vacio(f.get("id_aseguradora"))))
                    else:
                        cur.execute("INSERT INTO conveniado (cedula, id_convenio) VALUES (%s,%s)", (ced, _vacio(f.get("id_convenio"))))
                if editando and tipo == "AFILIADO":
                    cur.execute("UPDATE afiliado SET num_afiliacion=%s, id_aseguradora=%s WHERE cedula=%s",
                                (_vacio(f.get("num_afiliacion")), _vacio(f.get("id_aseguradora")), ced))
                if editando and tipo == "CONVENIADO":
                    cur.execute("UPDATE conveniado SET id_convenio=%s WHERE cedula=%s", (_vacio(f.get("id_convenio")), ced))
                cur.execute("DELETE FROM paciente_telefono WHERE cedula = %s", (ced,))
                for tel in {t.strip() for t in (f.get("telefono") or "").split(",") if t.strip()}:
                    cur.execute("INSERT INTO paciente_telefono (cedula, telefono) VALUES (%s,%s)", (ced, tel))
            flash("Paciente actualizado." if editando else "Paciente registrado.")
            return redirect(url_for("pacientes"))
        except errors.UniqueViolation:
            flash("Ya existe un paciente con esa cédula, correo o número de afiliación.")
        except (errors.NotNullViolation, errors.ForeignKeyViolation, errors.CheckViolation):
            flash("Datos incompletos o inválidos para la categoría elegida.")
        actual = dict(f)
        actual["tipo_paciente"] = tipo
    asegs = catalogo("SELECT id_aseguradora, nombre FROM aseguradora ORDER BY nombre", "id_aseguradora", "nombre")
    convs = catalogo("SELECT id_convenio, nombre_empresa FROM convenio ORDER BY nombre_empresa", "id_convenio", "nombre_empresa")
    codeudores = catalogo("SELECT cedula, primer_nombre || ' ' || primer_apellido AS nombre FROM paciente ORDER BY primer_apellido, primer_nombre", "cedula", "nombre")
    v = (lambda k: (actual or {}).get(k))
    campos = []
    if not editando:
        campos.append(campo("cedula", "Cédula", value=v("cedula")))
    campos += [
        campo("primer_nombre", "Primer nombre", value=v("primer_nombre")),
        campo("segundo_nombre", "Segundo nombre", required=False, value=v("segundo_nombre")),
        campo("primer_apellido", "Primer apellido", value=v("primer_apellido")),
        campo("segundo_apellido", "Segundo apellido", required=False, value=v("segundo_apellido")),
        campo("correo_electronico", "Correo", type="email", required=False, value=v("correo_electronico")),
        campo("telefono", "Teléfonos (separados por coma)", required=False, value=v("telefono")),
        campo("ciudad", "Ciudad", value=v("ciudad")), campo("barrio", "Barrio", required=False, value=v("barrio")),
        campo("calle", "Calle", required=False, value=v("calle")), campo("num_casa", "Número de casa", required=False, value=v("num_casa")),
    ]
    if not editando:
        campos.append(campo("tipo_paciente", "Categoría", value=v("tipo_paciente"),
                            options=[("PARTICULAR", "Particular"), ("AFILIADO", "Afiliado"), ("CONVENIADO", "Conveniado")]))
    tipo_actual = (actual or {}).get("tipo_paciente")
    if not editando or tipo_actual == "AFILIADO":
        campos += [campo("num_afiliacion", "N.º de afiliación (solo afiliados)", required=False, value=v("num_afiliacion")),
                   campo("id_aseguradora", "Aseguradora (solo afiliados)", options=asegs, required=False, value=v("id_aseguradora"))]
    if not editando or tipo_actual == "CONVENIADO":
        campos.append(campo("id_convenio", "Convenio (solo conveniados)", options=convs, required=False, value=v("id_convenio")))
    campos += [
        campo("fecha_nacimiento", "Fecha de nacimiento", type="date", required=False, value=v("fecha_nacimiento")),
        campo("cedula_codeudor", "Codeudor", options=[("", "Sin codeudor")] + codeudores, required=False, value=v("cedula_codeudor")),
    ]
    return render_template("form.html", titulo=("Editar paciente " + cedula) if editando else "Nuevo paciente",
                           campos=campos, accion=request.path)



@app.post("/pacientes/<cedula>/eliminar")
@roles_required(*RECEP)
def paciente_eliminar(cedula):
    try:
        n = db.execute("DELETE FROM paciente WHERE cedula = %s", (cedula,))
        flash("Paciente eliminado." if n else "El paciente no existe.")
    except errors.ForeignKeyViolation:
        flash("No se puede eliminar: el paciente tiene citas registradas.")
    return redirect(url_for("pacientes"))


@app.route("/citas")
@roles_required(*RECEP)
def citas():
    dia = _fecha_param("fecha", date.today())
    f = db.fetch_all(
        "SELECT ci.id_cita, ci.fecha, COALESCE(ci.hora_programada::text, ci.hora_cancelada::text, "
        "       'Turno ' || ci.numero_turno) AS cuando, "
        "       p.primer_nombre || ' ' || p.primer_apellido AS paciente, p.cedula, "
        "       m.primer_nombre || ' ' || m.primer_apellido AS medico, tc.nombre AS tipo, e.nombre AS estado "
        "FROM cita_medica ci JOIN paciente p ON p.cedula = ci.cedula JOIN medico m ON m.id_medico = ci.id_medico "
        "JOIN tipo_consulta tc ON tc.id_tipo = ci.id_tipo JOIN estado_cita e ON e.id_estado = ci.id_estado "
        "WHERE ci.fecha = %s ORDER BY COALESCE(ci.hora_programada, ci.hora_cancelada) NULLS LAST, ci.numero_turno",
        (dia,))
    servicios = catalogo("SELECT id_servicio, nombre FROM servicio_extra ORDER BY nombre", "id_servicio", "nombre")
    return render_template("citas.html", citas=f, fecha=dia, servicios=servicios)


@app.route("/citas/nueva", methods=["GET", "POST"])
@roles_required(*RECEP)
def cita_nueva():
    if request.method == "POST":
        f = request.form
        try:
            with db.cursor(commit=True) as cur:
                bloquear_agenda(cur, id_medico=f["id_medico"], fecha=f["fecha"])
                if not medico_disponible(
                    id_medico=f["id_medico"], fecha=f["fecha"], hora=f["hora"], cur=cur
                ):
                    disponible = False
                else:
                    disponible = True
                    cur.execute(
                        "INSERT INTO cita_medica (cedula, id_tipo, id_estado, id_medico, fecha, tipo_atencion, hora_programada) "
                        "VALUES (%(cedula)s, %(id_tipo)s, (SELECT id_estado FROM estado_cita WHERE nombre = 'PROGRAMADA'), "
                        "%(id_medico)s, %(fecha)s, 'PROGRAMADA', %(hora)s)",
                        {
                            "cedula": f["cedula"],
                            "id_tipo": f["id_tipo"],
                            "id_medico": f["id_medico"],
                            "fecha": f["fecha"],
                            "hora": f["hora"],
                        },
                    )
            if not disponible:
                flash("El médico no está disponible en ese horario de 30 minutos.")
            else:
                flash("Cita agendada.")
                return redirect(url_for("citas", fecha=f["fecha"]))
        except errors.UniqueViolation:
            flash("El médico ya tiene una cita que se cruce con ese horario.")
        except errors.ForeignKeyViolation:
            flash("La cédula, tipo de consulta o médico no corresponde a un registro.")
    campos = [campo("cedula", "Cédula del paciente"), campo("id_tipo", "Tipo de consulta", options=tipos_consulta()),
              campo("id_medico", "Médico", options=medicos(), value=request.args.get("id_medico")),
              campo("fecha", "Fecha", type="date", value=request.args.get("fecha")),
              campo("hora", "Hora", type="time", value=request.args.get("hora"))]
    return render_template("form.html", titulo="Agendar cita", campos=campos, accion=url_for("cita_nueva"))


@app.route("/citas/sin-cita", methods=["GET", "POST"])
@roles_required(*RECEP)
def cita_sin_cita():
    if request.method == "POST":
        f = request.form
        hoy = date.today()
        try:
            with db.cursor(commit=True) as cur:
                bloquear_agenda(cur, id_medico=f["id_medico"], fecha=hoy)
                cur.execute("SELECT LOCALTIME(0)::text AS h")
                ahora = cur.fetchone()["h"]
                if not medico_disponible(
                    id_medico=f["id_medico"], fecha=hoy, hora=ahora, cur=cur
                ):
                    disponible = False
                else:
                    disponible = True
                    # El turno es consecutivo para todo el centro durante el día.
                    cur.execute(
                        "SELECT pg_advisory_xact_lock(0, (%(fecha)s::date - DATE '2000-01-01'))",
                        {"fecha": hoy},
                    )
                    cur.execute("SELECT COALESCE(MAX(numero_turno), 0) + 1 AS t FROM cita_medica "
                                "WHERE fecha = %(fecha)s", {"fecha": hoy})
                    turno = cur.fetchone()["t"]
                    cur.execute(
                        "INSERT INTO cita_medica (cedula, id_tipo, id_estado, id_medico, fecha, tipo_atencion, numero_turno, hora_llegada) "
                        "VALUES (%(cedula)s, %(id_tipo)s, (SELECT id_estado FROM estado_cita WHERE nombre = 'EN_CURSO'), "
                        "%(id_medico)s, %(fecha)s, 'SIN_CITA', %(turno)s, LOCALTIME(0))",
                        {
                            "cedula": f["cedula"],
                            "id_tipo": f["id_tipo"],
                            "id_medico": f["id_medico"],
                            "fecha": hoy,
                            "turno": turno,
                        },
                    )
            if not disponible:
                flash("El médico no está disponible en este momento.")
            else:
                flash(f"Atención sin cita registrada. Turno n.º {turno}.")
                return redirect(url_for("citas"))
        except errors.ForeignKeyViolation:
            flash("La cédula, tipo de consulta o médico no corresponde a un registro.")
    campos = [campo("cedula", "Cédula del paciente"), campo("id_tipo", "Tipo de consulta", options=tipos_consulta()),
              campo("id_medico", "Médico", options=medicos())]
    return render_template("form.html", titulo="Atención sin cita previa", campos=campos, accion=url_for("cita_sin_cita"))


@app.post("/citas/<int:id_cita>/llegada")
@roles_required(*RECEP)
def llegada(id_cita):
    n = db.execute(
        "UPDATE cita_medica SET id_estado = (SELECT id_estado FROM estado_cita WHERE nombre = 'EN_CURSO'), "
        "hora_llegada = LOCALTIME(0) "
        "WHERE id_cita = %s AND fecha = CURRENT_DATE "
        "AND id_estado = (SELECT id_estado FROM estado_cita WHERE nombre = 'PROGRAMADA')", (id_cita,))
    flash("Llegada registrada: cita en curso." if n else "La cita no está en estado PROGRAMADA.")
    return redirect(request.referrer or url_for("citas"))


@app.post("/citas/<int:id_cita>/no-asistio")
@roles_required(*RECEP)
def no_asistio(id_cita):
    n = db.execute(
        "UPDATE cita_medica SET id_estado = (SELECT id_estado FROM estado_cita WHERE nombre = 'NO_ASISTIO') "
        "WHERE id_cita = %s "
        "AND id_estado = (SELECT id_estado FROM estado_cita WHERE nombre = 'PROGRAMADA') "
        "AND fecha + hora_programada + INTERVAL '30 minutes' <= LOCALTIMESTAMP",
        (id_cita,),
    )
    flash("Cita marcada como NO_ASISTIO." if n else
          "Solo se puede marcar como NO_ASISTIO una cita PROGRAMADA cuya hora ya pasó.")
    return redirect(request.referrer or url_for("citas"))


@app.post("/citas/<int:id_cita>/cancelar")
@roles_required(*RECEP)
def cancelar(id_cita):
    n = db.execute(
        "UPDATE cita_medica SET id_estado = (SELECT id_estado FROM estado_cita WHERE nombre = 'CANCELADA'), "
        "hora_cancelada = hora_programada, hora_programada = NULL "
        "WHERE id_cita = %s AND id_estado = (SELECT id_estado FROM estado_cita WHERE nombre = 'PROGRAMADA')", (id_cita,))
    flash("Cita cancelada." if n else "Solo se pueden cancelar citas PROGRAMADAS.")
    return redirect(request.referrer or url_for("citas"))


@app.post("/citas/<int:id_cita>/servicio")
@roles_required(*RECEP)
def cargar_servicio(id_cita):
    try:
        cantidad = int(request.form.get("cantidad", 1))
        if cantidad <= 0:
            raise ValueError
    except ValueError:
        flash("La cantidad debe ser un entero mayor que cero.")
        return redirect(request.referrer or url_for("citas"))
    try:
        with db.cursor(commit=True) as cur:
            cur.execute(
                "WITH siguiente AS (SELECT COALESCE(MAX(id_cargo), 0) + 1 AS id_cargo "
                "FROM cargo_servicio WHERE id_cita = %s), se AS ("
                "SELECT se.id_servicio, se.costo FROM servicio_extra se "
                "WHERE EXISTS (SELECT 1 FROM cita_medica ci JOIN estado_cita e ON e.id_estado = ci.id_estado "
                "              WHERE ci.id_cita = %s AND e.nombre = 'EN_CURSO') "
                "AND se.id_servicio = %s) "
                "INSERT INTO cargo_servicio (id_cita, id_cargo, id_servicio, fecha, hora, cantidad, valor_unitario) "
                "SELECT %s, siguiente.id_cargo, se.id_servicio, CURRENT_DATE, LOCALTIME(0), %s, se.costo "
                "FROM siguiente CROSS JOIN se",
                (id_cita, id_cita, request.form["id_servicio"], id_cita, cantidad),
            )
            agregado = cur.rowcount > 0
        flash("Servicio cargado a la cuenta." if agregado else "Solo se pueden cargar servicios a citas EN_CURSO.")
    except (errors.UniqueViolation, errors.CheckViolation):
        flash("No se pudo cargar el servicio. Revisa la cantidad ingresada.")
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
    return redirect(url_for("factura_detalle", id_factura=id_factura))


@app.route("/facturas")
@roles_required(*RECEP)
def facturas():
    filas = db.fetch_all(
        "SELECT vf.id_factura, vf.fecha_factura, p.cedula, "
        "p.primer_nombre || ' ' || p.primer_apellido AS paciente, vf.total, vf.estado_pago "
        "FROM v_factura vf JOIN cita_medica ci ON ci.id_cita = vf.id_cita "
        "JOIN paciente p ON p.cedula = ci.cedula "
        "ORDER BY vf.fecha_factura DESC, vf.id_factura DESC"
    )
    acciones = [[{"label": "Ver detalle", "url": url_for("factura_detalle", id_factura=f["id_factura"])}]
                for f in filas]
    return render_template(
        "tabla.html",
        titulo="Facturas",
        filtros=[],
        tablas=[{
            "columnas": ["Factura", "Fecha", "Cédula", "Paciente", "Total", "Estado"],
            "filas": [[f["id_factura"], f["fecha_factura"], f["cedula"], f["paciente"], f["total"], f["estado_pago"]]
                      for f in filas],
            "acciones": acciones,
        }],
    )


@app.route("/facturas/<int:id_factura>")
@roles_required(*RECEP)
def factura_detalle(id_factura):
    factura = db.fetch_one(
        "SELECT vf.*, ci.fecha AS fecha_cita, ci.hora_programada, ci.hora_llegada, "
        "p.cedula, p.primer_nombre || ' ' || p.primer_apellido AS paciente, "
        "m.primer_nombre || ' ' || m.primer_apellido AS medico, tc.nombre AS consulta "
        "FROM v_factura vf JOIN cita_medica ci ON ci.id_cita = vf.id_cita "
        "JOIN paciente p ON p.cedula = ci.cedula "
        "JOIN medico m ON m.id_medico = ci.id_medico "
        "JOIN tipo_consulta tc ON tc.id_tipo = ci.id_tipo "
        "WHERE vf.id_factura = %s",
        (id_factura,),
    )
    if not factura:
        abort(404)
    servicios = db.fetch_all(
        "SELECT se.nombre, se.tipo, cs.fecha, cs.hora, cs.cantidad, cs.valor_unitario, "
        "cs.cantidad * cs.valor_unitario AS subtotal "
        "FROM cargo_servicio cs JOIN servicio_extra se ON se.id_servicio = cs.id_servicio "
        "WHERE cs.id_cita = %s ORDER BY cs.fecha, cs.hora, se.nombre",
        (factura["id_cita"],),
    )
    deuda = db.fetch_one(
        "SELECT saldo_pendiente, estado FROM deuda WHERE id_factura = %s "
        "ORDER BY id_deuda DESC LIMIT 1",
        (id_factura,),
    )
    return render_template("factura.html", factura=factura, servicios=servicios, deuda=deuda)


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
            with db.cursor(commit=True) as cur:
                cur.execute("UPDATE convenio SET descuento = %s WHERE id_convenio = %s",
                            (f["descuento"], f["id_convenio"]))
                beneficios_texto = f.get("beneficios", "").strip()
                if beneficios_texto:
                    cur.execute("DELETE FROM convenio_beneficio WHERE id_convenio = %s", (f["id_convenio"],))
                    for beneficio in {b.strip() for b in beneficios_texto.split(";") if b.strip()}:
                        cur.execute("INSERT INTO convenio_beneficio (id_convenio, beneficio) VALUES (%s,%s)",
                                    (f["id_convenio"], beneficio))
            flash("Convenio actualizado.")
        except errors.CheckViolation:
            flash("El descuento debe estar entre 0 y 100.")
    convs = catalogo("SELECT id_convenio, nombre_empresa FROM convenio ORDER BY nombre_empresa", "id_convenio", "nombre_empresa")
    campos = [campo("id_convenio", "Convenio", options=convs),
              campo("descuento", "Descuento (%)", type="number", step="0.01", min="0", max="100"),
              campo("beneficios", "Beneficios (vacío = no cambiar)", required=False)]
    return render_template("form.html", titulo="Definir descuentos y beneficios de convenios", campos=campos,
                           accion=url_for("admin_convenios"))


# ---------- reprogramar cita ----------
@app.route("/citas/<int:id_cita>/reprogramar", methods=["GET", "POST"])
@roles_required(*RECEP)
def reprogramar(id_cita):
    c = db.fetch_one("SELECT ci.id_medico, ci.fecha, ci.hora_programada::text AS hora FROM cita_medica ci "
                     "JOIN estado_cita e ON e.id_estado = ci.id_estado WHERE ci.id_cita = %s AND e.nombre = 'PROGRAMADA'", (id_cita,))
    if not c:
        flash("Solo se pueden reprogramar citas PROGRAMADAS.")
        return redirect(url_for("citas"))
    if request.method == "POST":
        f = request.form
        try:
            with db.cursor(commit=True) as cur:
                bloquear_agenda(cur, id_medico=f["id_medico"], fecha=f["fecha"])
                if not medico_disponible(
                    id_medico=f["id_medico"],
                    fecha=f["fecha"],
                    hora=f["hora"],
                    excluir_cita=id_cita,
                    cur=cur,
                ):
                    disponible = False
                else:
                    disponible = True
                    cur.execute(
                        "UPDATE cita_medica SET id_medico = %(id_medico)s, fecha = %(fecha)s, "
                        "hora_programada = %(hora)s, hora_cancelada = NULL "
                        "WHERE id_cita = %(id_cita)s "
                        "AND id_estado = (SELECT id_estado FROM estado_cita WHERE nombre = 'PROGRAMADA')",
                        {
                            "id_medico": f["id_medico"],
                            "fecha": f["fecha"],
                            "hora": f["hora"],
                            "id_cita": id_cita,
                        },
                    )
                    actualizada = cur.rowcount > 0
            if not disponible:
                flash("El médico no está disponible en ese horario de 30 minutos.")
            elif not actualizada:
                flash("La cita ya no está disponible para reprogramar.")
            else:
                flash("Cita reprogramada.")
                return redirect(url_for("citas", fecha=f["fecha"]))
        except errors.UniqueViolation:
            flash("El médico ya tiene una cita que se cruza con ese horario.")
    campos = [campo("id_medico", "Médico", options=medicos(), value=c["id_medico"]),
              campo("fecha", "Fecha", type="date", value=c["fecha"]),
              campo("hora", "Hora", type="time", value=(c["hora"] or "")[:5])]
    return render_template("form.html", titulo="Reprogramar cita", campos=campos, accion=request.path)


# ---------- deudas ----------
@app.route("/deudas")
@roles_required(*RECEP)
def deudas():
    f = db.fetch_all(
        "SELECT d.id_factura, d.id_deuda, p.cedula, p.primer_nombre || ' ' || p.primer_apellido AS paciente, "
        "       d.fecha_registro, d.saldo_pendiente "
        "FROM deuda d JOIN factura f ON f.id_factura = d.id_factura JOIN cita_medica ci ON ci.id_cita = f.id_cita "
        "JOIN paciente p ON p.cedula = ci.cedula WHERE d.estado = 'ABIERTA' ORDER BY d.fecha_registro, d.id_factura")
    return render_template("deudas.html", deudas=f)


@app.post("/deudas/<int:id_factura>/<int:id_deuda>/abonar")
@roles_required(*RECEP)
def abonar(id_factura, id_deuda):
    try:
        monto = Decimal(request.form["monto"])
    except Exception:
        flash("Monto inválido.")
        return redirect(url_for("deudas"))
    with db.cursor(commit=True) as cur:
        cur.execute("SELECT saldo_pendiente FROM deuda WHERE id_factura = %s AND id_deuda = %s AND estado = 'ABIERTA' FOR UPDATE",
                    (id_factura, id_deuda))
        d = cur.fetchone()
        if not d:
            flash("La deuda no existe o ya está pagada.")
        elif monto <= 0 or monto > d["saldo_pendiente"]:
            flash("El abono debe ser mayor que 0 y no superar el saldo pendiente.")
        else:
            nuevo = d["saldo_pendiente"] - monto
            cur.execute("UPDATE deuda SET saldo_pendiente = %s, estado = CASE WHEN %s = 0 THEN 'PAGADA' ELSE 'ABIERTA' END "
                        "WHERE id_factura = %s AND id_deuda = %s", (nuevo, nuevo, id_factura, id_deuda))
            if nuevo == 0:
                cur.execute("UPDATE factura SET estado_pago = 'PAGADA' WHERE id_factura = %s", (id_factura,))
            flash("Deuda saldada." if nuevo == 0 else f"Abono registrado. Saldo pendiente: {nuevo}")
    return redirect(url_for("deudas"))


# ---------- administrador: médicos, especialidades y horarios ----------
@app.route("/admin/medicos")
@roles_required(*ADMIN)
def admin_medicos():
    f = db.fetch_all(
        "SELECT m.id_medico, m.primer_nombre || ' ' || m.primer_apellido || COALESCE(' ' || m.segundo_apellido, '') AS medico, "
        "       COALESCE(STRING_AGG(e.nombre, ', ' ORDER BY e.nombre), '—') AS especialidades "
        "FROM medico m LEFT JOIN medico_especialidad me ON me.id_medico = m.id_medico "
        "LEFT JOIN especialidad e ON e.id_especialidad = me.id_especialidad "
        "GROUP BY m.id_medico ORDER BY m.primer_apellido, m.primer_nombre")
    acc = [[{"label": "Editar", "url": url_for("medico_form", id_medico=x["id_medico"])},
            {"label": "Horarios", "url": url_for("medico_horarios", id_medico=x["id_medico"])},
            {"label": "Eliminar", "url": url_for("medico_eliminar", id_medico=x["id_medico"]), "post": True,
             "confirm": "¿Eliminar a este médico?"}] for x in f]
    return render_template("tabla.html", titulo="Médicos", filtros=[], enlace=("Nuevo médico", url_for("medico_form")),
                           tablas=[{"columnas": ["Médico", "Especialidades"], "filas": [[x["medico"], x["especialidades"]] for x in f],
                                    "acciones": acc}])


@app.route("/admin/medicos/nuevo", methods=["GET", "POST"])
@app.route("/admin/medicos/<int:id_medico>/editar", methods=["GET", "POST"])
@roles_required(*ADMIN)
def medico_form(id_medico=None):
    actual = None
    if id_medico:
        actual = db.fetch_one("SELECT * FROM medico WHERE id_medico = %s", (id_medico,))
        if not actual:
            abort(404)
        actual["especialidades"] = [r["id_especialidad"] for r in db.fetch_all(
            "SELECT id_especialidad FROM medico_especialidad WHERE id_medico = %s", (id_medico,))]
    if request.method == "POST":
        f = request.form
        esp = f.getlist("especialidades")
        if not esp:
            flash("Selecciona al menos una especialidad.")
        else:
            datos = (f["primer_nombre"], _vacio(f.get("segundo_nombre")), f["primer_apellido"], _vacio(f.get("segundo_apellido")), _vacio(f.get("id_supervisor")))
            with db.cursor(commit=True) as cur:
                if id_medico:
                    cur.execute("UPDATE medico SET primer_nombre=%s, segundo_nombre=%s, primer_apellido=%s, segundo_apellido=%s, id_supervisor=%s "
                                "WHERE id_medico=%s", datos + (id_medico,))
                    cur.execute("DELETE FROM medico_especialidad WHERE id_medico = %s", (id_medico,))
                    destino = id_medico
                else:
                    cur.execute("INSERT INTO medico (primer_nombre, segundo_nombre, primer_apellido, segundo_apellido, id_supervisor) "
                                "VALUES (%s,%s,%s,%s,%s) RETURNING id_medico", datos)
                    destino = cur.fetchone()["id_medico"]
                for e in esp:
                    cur.execute("INSERT INTO medico_especialidad (id_medico, id_especialidad) VALUES (%s,%s)", (destino, e))
            flash("Médico guardado.")
            return redirect(url_for("admin_medicos"))
        actual = {**(actual or {}), **{k: f.get(k) for k in ("primer_nombre", "segundo_nombre", "primer_apellido", "segundo_apellido")},
                  "especialidades": [int(x) for x in esp]}
    v = (lambda k: (actual or {}).get(k))
    campos = [campo("primer_nombre", "Primer nombre", value=v("primer_nombre")),
              campo("segundo_nombre", "Segundo nombre", required=False, value=v("segundo_nombre")),
              campo("primer_apellido", "Primer apellido", value=v("primer_apellido")),
              campo("segundo_apellido", "Segundo apellido", required=False, value=v("segundo_apellido")),
              campo("especialidades", "Especialidades (Ctrl para varias)", options=especialidades(),
                    multiple=True, value=v("especialidades") or [])]
    supervisores = [m for m in medicos() if id_medico is None or m[0] != id_medico]
    campos.append(campo("id_supervisor", "Supervisor", options=[("", "Sin supervisor")] + supervisores, required=False, value=v("id_supervisor")))
    return render_template("form.html", titulo="Editar médico" if id_medico else "Nuevo médico", campos=campos, accion=request.path)


@app.post("/admin/medicos/<int:id_medico>/eliminar")
@roles_required(*ADMIN)
def medico_eliminar(id_medico):
    try:
        n = db.execute("DELETE FROM medico WHERE id_medico = %s", (id_medico,))
        flash("Médico eliminado." if n else "El médico no existe.")
    except errors.ForeignKeyViolation:
        flash("No se puede eliminar: el médico tiene citas registradas.")
    return redirect(url_for("admin_medicos"))


@app.route("/admin/medicos/<int:id_medico>/horarios", methods=["GET", "POST"])
@roles_required(*ADMIN)
def medico_horarios(id_medico):
    m = db.fetch_one("SELECT primer_nombre || ' ' || primer_apellido AS nombre FROM medico WHERE id_medico = %s", (id_medico,))
    if not m:
        abort(404)
    if request.method == "POST":
        f = request.form
        try:
            db.execute("INSERT INTO horario (id_medico, id_horario, dia_semana, hora_inicio, hora_fin) "
                       "SELECT %s, COALESCE(MAX(id_horario), 0) + 1, %s, %s, %s FROM horario WHERE id_medico = %s",
                       (id_medico, f["dia_semana"], f["hora_inicio"], f["hora_fin"], id_medico))
            flash("Horario agregado.")
        except errors.CheckViolation:
            flash("La hora final debe ser posterior a la inicial.")
    h = db.fetch_all("SELECT id_horario, dia_semana, hora_inicio, hora_fin FROM horario WHERE id_medico = %s "
                     "ORDER BY dia_semana, hora_inicio", (id_medico,))
    campos = [campo("dia_semana", "Día", options=list(DIAS.items())), campo("hora_inicio", "Desde", type="time"),
              campo("hora_fin", "Hasta", type="time")]
    acc = [[{"label": "Eliminar", "url": url_for("horario_eliminar", id_medico=id_medico, id_horario=x["id_horario"]),
             "post": True, "confirm": "¿Eliminar este horario?"}] for x in h]
    return render_template("form.html", titulo="Horarios de " + m["nombre"], campos=campos, accion=request.path,
                           tablas=[{"columnas": ["Día", "Desde", "Hasta"],
                                    "filas": [[DIAS[x["dia_semana"]], x["hora_inicio"], x["hora_fin"]] for x in h], "acciones": acc}])


@app.post("/admin/medicos/<int:id_medico>/horarios/<int:id_horario>/eliminar")
@roles_required(*ADMIN)
def horario_eliminar(id_medico, id_horario):
    db.execute("DELETE FROM horario WHERE id_medico = %s AND id_horario = %s", (id_medico, id_horario))
    flash("Horario eliminado.")
    return redirect(url_for("medico_horarios", id_medico=id_medico))


# ---------- administrador: catálogos (SQL estático por entidad, sin construir consultas) ----------
TIPOS_SERVICIO = [(t, t.replace("_", " ").title()) for t in ("LABORATORIO", "FISIOTERAPIA", "RAYOS_X", "VACUNACION", "OTRO")]
CATALOGOS = {
    "especialidades": dict(
        titulo="Especialidades", columnas=["Nombre"],
        campos=[campo("nombre", "Nombre")],
        listar="SELECT id_especialidad AS id, nombre FROM especialidad ORDER BY nombre",
        obtener="SELECT nombre FROM especialidad WHERE id_especialidad = %(id)s",
        insertar="INSERT INTO especialidad (nombre) VALUES (%(nombre)s)",
        actualizar="UPDATE especialidad SET nombre = %(nombre)s WHERE id_especialidad = %(id)s",
        eliminar="DELETE FROM especialidad WHERE id_especialidad = %(id)s"),
    "aseguradoras": dict(
        titulo="Aseguradoras", columnas=["Nombre"],
        campos=[campo("nombre", "Nombre")],
        listar="SELECT id_aseguradora AS id, nombre FROM aseguradora ORDER BY nombre",
        obtener="SELECT nombre FROM aseguradora WHERE id_aseguradora = %(id)s",
        insertar="INSERT INTO aseguradora (nombre) VALUES (%(nombre)s)",
        actualizar="UPDATE aseguradora SET nombre = %(nombre)s WHERE id_aseguradora = %(id)s",
        eliminar="DELETE FROM aseguradora WHERE id_aseguradora = %(id)s"),
    "tipos-consulta": dict(
        titulo="Tipos de consulta", columnas=["Nombre", "Costo"],
        campos=[campo("nombre", "Nombre"), campo("costo", "Costo", type="number", step="0.01", min="0")],
        listar="SELECT id_tipo AS id, nombre, costo FROM tipo_consulta ORDER BY id_tipo",
        obtener="SELECT nombre, costo FROM tipo_consulta WHERE id_tipo = %(id)s",
        insertar="INSERT INTO tipo_consulta (nombre, costo) VALUES (%(nombre)s, %(costo)s)",
        actualizar="UPDATE tipo_consulta SET nombre = %(nombre)s, costo = %(costo)s WHERE id_tipo = %(id)s",
        eliminar="DELETE FROM tipo_consulta WHERE id_tipo = %(id)s"),
    "servicios": dict(
        titulo="Servicios adicionales", columnas=["Nombre", "Tipo", "Descripción", "Costo"],
        campos=[campo("nombre", "Nombre"), campo("tipo", "Tipo", options=TIPOS_SERVICIO),
                campo("descripcion", "Descripción", required=False), campo("costo", "Costo", type="number", step="0.01", min="0")],
        listar="SELECT id_servicio AS id, nombre, tipo, descripcion, costo FROM servicio_extra ORDER BY tipo, nombre",
        obtener="SELECT nombre, tipo, descripcion, costo FROM servicio_extra WHERE id_servicio = %(id)s",
        insertar="INSERT INTO servicio_extra (nombre, tipo, descripcion, costo) VALUES (%(nombre)s, %(tipo)s, %(descripcion)s, %(costo)s)",
        actualizar="UPDATE servicio_extra SET nombre = %(nombre)s, tipo = %(tipo)s, descripcion = %(descripcion)s, costo = %(costo)s "
                   "WHERE id_servicio = %(id)s",
        eliminar="DELETE FROM servicio_extra WHERE id_servicio = %(id)s"),
    "convenios": dict(
        titulo="Convenios", columnas=["Empresa", "Beneficios", "Descuento %", "Inicio", "Fin"],
        campos=[campo("nombre_empresa", "Empresa"), campo("beneficios", "Beneficios separados por punto y coma", required=False),
                campo("descuento", "Descuento (%)", type="number", step="0.01", min="0", max="100"),
                campo("fecha_inicio", "Inicio", type="date"), campo("fecha_fin", "Fin", type="date")],
        listar="SELECT cv.id_convenio AS id, cv.nombre_empresa, COALESCE(STRING_AGG(cb.beneficio, '; ' ORDER BY cb.beneficio), '') AS beneficios, cv.descuento, cv.fecha_inicio, cv.fecha_fin FROM convenio cv LEFT JOIN convenio_beneficio cb ON cb.id_convenio=cv.id_convenio GROUP BY cv.id_convenio ORDER BY cv.nombre_empresa",
        obtener="SELECT cv.nombre_empresa, COALESCE(STRING_AGG(cb.beneficio, '; ' ORDER BY cb.beneficio), '') AS beneficios, cv.descuento, cv.fecha_inicio, cv.fecha_fin FROM convenio cv LEFT JOIN convenio_beneficio cb ON cb.id_convenio=cv.id_convenio WHERE cv.id_convenio=%(id)s GROUP BY cv.id_convenio",
        insertar="INSERT INTO convenio (nombre_empresa, descuento, fecha_inicio, fecha_fin) VALUES (%(nombre_empresa)s, %(descuento)s, %(fecha_inicio)s, %(fecha_fin)s) RETURNING id_convenio",
        actualizar="UPDATE convenio SET nombre_empresa=%(nombre_empresa)s, descuento=%(descuento)s, fecha_inicio=%(fecha_inicio)s, fecha_fin=%(fecha_fin)s WHERE id_convenio=%(id)s",
        eliminar="DELETE FROM convenio WHERE id_convenio = %(id)s"),
}



def _cat(clave):
    if clave not in CATALOGOS:
        abort(404)
    return CATALOGOS[clave]


@app.route("/admin/catalogos")
@roles_required(*ADMIN)
def catalogos_indice():
    return render_template("catalogos.html", catalogos=[(k, v["titulo"]) for k, v in CATALOGOS.items()])


@app.route("/admin/catalogos/<clave>")
@roles_required(*ADMIN)
def catalogo_lista(clave):
    c = _cat(clave)
    f = db.fetch_all(c["listar"])
    acc = [[{"label": "Editar", "url": url_for("catalogo_form", clave=clave, id=x["id"])},
            {"label": "Eliminar", "url": url_for("catalogo_eliminar", clave=clave, id=x["id"]), "post": True,
             "confirm": "¿Eliminar este registro?"}] for x in f]
    return render_template("tabla.html", titulo=c["titulo"], filtros=[], enlace=("Nuevo registro", url_for("catalogo_form", clave=clave)),
                           tablas=[{"columnas": c["columnas"], "filas": [[v for k, v in x.items() if k != "id"] for x in f], "acciones": acc}])


@app.route("/admin/catalogos/<clave>/nuevo", methods=["GET", "POST"])
@app.route("/admin/catalogos/<clave>/<int:id>/editar", methods=["GET", "POST"])
@roles_required(*ADMIN)
def catalogo_form(clave, id=None):
    c = _cat(clave)
    actual = None
    if id is not None:
        actual = db.fetch_one(c["obtener"], {"id": id})
        if not actual:
            abort(404)
    if request.method == "POST":
        datos = {k["name"]: _vacio(request.form.get(k["name"])) for k in c["campos"]}
        try:
            if clave == "convenios":
                with db.cursor(commit=True) as cur:
                    if id is None:
                        cur.execute("INSERT INTO convenio (nombre_empresa, descuento, fecha_inicio, fecha_fin) VALUES (%(nombre_empresa)s, %(descuento)s, %(fecha_inicio)s, %(fecha_fin)s) RETURNING id_convenio", datos)
                        destino = cur.fetchone()["id_convenio"]
                    else:
                        cur.execute("UPDATE convenio SET nombre_empresa=%(nombre_empresa)s, descuento=%(descuento)s, fecha_inicio=%(fecha_inicio)s, fecha_fin=%(fecha_fin)s WHERE id_convenio=%(id)s", {**datos, "id": id})
                        destino = id
                    beneficios_texto = (datos.get("beneficios") or "").strip()
                    if beneficios_texto:
                        cur.execute("DELETE FROM convenio_beneficio WHERE id_convenio=%s", (destino,))
                        for beneficio in {b.strip() for b in beneficios_texto.split(";") if b.strip()}:
                            cur.execute("INSERT INTO convenio_beneficio (id_convenio, beneficio) VALUES (%s,%s)", (destino, beneficio))
            else:
                db.execute(c["actualizar"] if id is not None else c["insertar"], {**datos, "id": id})
            flash("Registro guardado.")
            return redirect(url_for("catalogo_lista", clave=clave))
        except errors.UniqueViolation:
            flash("Ya existe un registro con ese nombre.")
        except (errors.CheckViolation, errors.NotNullViolation):
            flash("Datos inválidos (revisa rangos y campos obligatorios).")
        actual = datos
    campos = [{**k, "value": (actual or {}).get(k["name"])} for k in c["campos"]]
    return render_template("form.html", titulo=("Editar – " if id is not None else "Nuevo – ") + c["titulo"],
                           campos=campos, accion=request.path)


@app.post("/admin/catalogos/<clave>/<int:id>/eliminar")
@roles_required(*ADMIN)
def catalogo_eliminar(clave, id):
    c = _cat(clave)
    try:
        n = db.execute(c["eliminar"], {"id": id})
        flash("Registro eliminado." if n else "El registro no existe.")
    except errors.ForeignKeyViolation:
        flash("No se puede eliminar: está en uso por otros registros.")
    return redirect(url_for("catalogo_lista", clave=clave))


# ---------- reportes ----------
@app.route("/reportes/servicios")
@roles_required(*REPORTES)
def rep_servicios():
    s = db.fetch_all("SELECT nombre, tipo, descripcion, costo FROM servicio_extra ORDER BY tipo, nombre")
    e = db.fetch_all("SELECT e.nombre AS especialidad, m.primer_nombre || ' ' || m.primer_apellido AS medico FROM especialidad e LEFT JOIN medico_especialidad me ON me.id_especialidad=e.id_especialidad LEFT JOIN medico m ON m.id_medico=me.id_medico ORDER BY e.nombre, m.primer_apellido")
    return render_template("tabla.html", titulo="Servicios y especialidades disponibles", filtros=[], tablas=[
        {"titulo": "Servicios adicionales", "columnas": ["Servicio", "Tipo", "Descripción", "Costo"], "filas": [[x["nombre"], x["tipo"], x["descripcion"], x["costo"]] for x in s]},
        {"titulo": "Especialidades y médicos", "columnas": ["Especialidad", "Médico"], "filas": [[x["especialidad"], x["medico"] or "—"] for x in e]},
    ])


@app.route("/reportes/citas-paciente")
@roles_required(*REPORTES, "RECEPCIONISTA")
def rep_citas_paciente():
    ced = request.args.get("cedula", "").strip()
    filas = []
    if ced:
        filas = db.fetch_all("SELECT ci.fecha, COALESCE(ci.hora_programada::text, ci.hora_cancelada::text, 'Turno ' || ci.numero_turno) AS cuando, m.primer_nombre || ' ' || m.primer_apellido AS medico, tc.nombre AS tipo, e.nombre AS estado FROM cita_medica ci JOIN medico m ON m.id_medico=ci.id_medico JOIN tipo_consulta tc ON tc.id_tipo=ci.id_tipo JOIN estado_cita e ON e.id_estado=ci.id_estado WHERE ci.cedula=%s ORDER BY ci.fecha DESC, ci.hora_programada DESC", (ced,))
    return render_template("tabla.html", titulo="Citas de un paciente", filtros=[campo("cedula", "Cédula", value=ced)], tablas=[{"columnas": ["Fecha", "Hora/Turno", "Médico", "Consulta", "Estado"], "filas": [[x["fecha"], x["cuando"], x["medico"], x["tipo"], x["estado"]] for x in filas]}])


@app.route("/reportes/ingresos-mensuales")
@roles_required(*REPORTES)
def rep_ingresos():
    hoy = date.today()
    ini = _fecha_param("desde", hoy.replace(month=1, day=1))
    fin = _fecha_param("hasta", hoy)
    if ini > fin:
        abort(400, description="La fecha inicial no puede ser posterior a la fecha final.")
    f = db.fetch_all("SELECT to_char(cs.fecha, 'YYYY-MM') AS mes, se.tipo, se.nombre, SUM(cs.valor_unitario * cs.cantidad) AS ingresos, SUM(cs.cantidad) AS unidades FROM cargo_servicio cs JOIN servicio_extra se ON se.id_servicio=cs.id_servicio WHERE cs.fecha BETWEEN %s AND %s GROUP BY 1, se.tipo, se.nombre ORDER BY 1, se.tipo, se.nombre", (ini, fin))
    return render_template("tabla.html", titulo="Ingresos mensuales por servicios adicionales", filtros=[campo("desde", "Desde", type="date", value=ini), campo("hasta", "Hasta", type="date", value=fin)], tablas=[{"columnas": ["Mes", "Tipo", "Servicio", "Ingresos", "Unidades"], "filas": [[x["mes"], x["tipo"], x["nombre"], x["ingresos"], x["unidades"]] for x in f]}])


@app.route("/reportes/estadisticas")
@roles_required(*REPORTES)
def rep_estadisticas():
    hoy = date.today()
    ini = _fecha_param("desde", hoy.replace(day=1))
    fin = _fecha_param("hasta", hoy)
    if ini > fin:
        abort(400, description="La fecha inicial no puede ser posterior a la fecha final.")
    p = {"ini": ini, "fin": fin, "slot": MINUTOS_POR_CITA}
    ocup = db.fetch_all("SELECT m.primer_nombre || ' ' || m.primer_apellido AS medico, COALESCE(c.citas, 0) AS citas, ROUND(100.0 * COALESCE(c.citas, 0) * %(slot)s / NULLIF(h.min_periodo, 0), 1) AS ocupacion FROM medico m LEFT JOIN (WITH dias AS (SELECT dias.fecha::date AS fecha FROM generate_series(%(ini)s::date, %(fin)s::date, INTERVAL '1 day') AS dias(fecha)) SELECT h.id_medico, SUM(EXTRACT(EPOCH FROM (h.hora_fin-h.hora_inicio))/60) AS min_periodo FROM horario h JOIN dias d ON h.dia_semana=EXTRACT(ISODOW FROM d.fecha) GROUP BY h.id_medico) h ON h.id_medico=m.id_medico LEFT JOIN (SELECT ci.id_medico, COUNT(*) AS citas FROM cita_medica ci JOIN estado_cita e ON e.id_estado=ci.id_estado WHERE ci.fecha BETWEEN %(ini)s AND %(fin)s AND e.nombre NOT IN ('CANCELADA','NO_ASISTIO') GROUP BY ci.id_medico) c ON c.id_medico=m.id_medico ORDER BY ocupacion DESC NULLS LAST", p)
    top = db.fetch_all("SELECT se.nombre, SUM(cs.cantidad) AS veces FROM cargo_servicio cs JOIN servicio_extra se ON se.id_servicio=cs.id_servicio WHERE cs.fecha BETWEEN %(ini)s AND %(fin)s GROUP BY se.nombre ORDER BY veces DESC, se.nombre LIMIT 10", p)
    cons = db.fetch_all("SELECT tc.nombre, COUNT(*) AS veces FROM cita_medica ci JOIN tipo_consulta tc ON tc.id_tipo=ci.id_tipo WHERE ci.fecha BETWEEN %(ini)s AND %(fin)s GROUP BY tc.nombre ORDER BY veces DESC, tc.nombre", p)
    canc = db.fetch_one("SELECT COUNT(*) AS total, COUNT(*) FILTER (WHERE e.nombre='CANCELADA') AS canceladas, ROUND(100.0*COUNT(*) FILTER (WHERE e.nombre='CANCELADA')/NULLIF(COUNT(*),0),1) AS tasa FROM cita_medica ci JOIN estado_cita e ON e.id_estado=ci.id_estado WHERE ci.fecha BETWEEN %(ini)s AND %(fin)s", p)
    filtros=[campo("desde", "Desde", type="date", value=ini), campo("hasta", "Hasta", type="date", value=fin)]
    return render_template("tabla.html", titulo="Estadísticas del centro médico", filtros=filtros, tablas=[
        {"titulo": f"Ocupación de médicos (cita = {MINUTOS_POR_CITA} min)", "columnas": ["Médico", "Citas atendidas/programadas", "Ocupación %"], "filas": [[x["medico"], x["citas"], x["ocupacion"] if x["ocupacion"] is not None else "—"] for x in ocup]},
        {"titulo": "10 servicios adicionales más solicitados", "columnas": ["Servicio", "Unidades"], "filas": [[x["nombre"], x["veces"]] for x in top]},
        {"titulo": "Tipos de consulta más solicitados", "columnas": ["Consulta", "Citas"], "filas": [[x["nombre"], x["veces"]] for x in cons]},
        {"titulo": "Tasa de cancelación", "columnas": ["Citas", "Canceladas", "Tasa %"], "filas": [[canc["total"], canc["canceladas"], canc["tasa"] if canc["tasa"] is not None else "—"]]},
    ])


@app.route("/mis-citas")
@roles_required("MEDICO")
def mis_citas():
    id_medico = session.get("id_medico")
    if not id_medico:
        abort(403)
    filas = db.fetch_all("SELECT ci.id_cita, ci.fecha, COALESCE(ci.hora_programada::text, ci.hora_llegada::text, 'Turno ' || ci.numero_turno) AS cuando, p.primer_nombre || ' ' || p.primer_apellido AS paciente, tc.nombre AS consulta, e.nombre AS estado FROM cita_medica ci JOIN paciente p ON p.cedula=ci.cedula JOIN tipo_consulta tc ON tc.id_tipo=ci.id_tipo JOIN estado_cita e ON e.id_estado=ci.id_estado WHERE ci.id_medico=%s ORDER BY ci.fecha DESC, ci.hora_programada DESC NULLS LAST", (id_medico,))
    return render_template("tabla.html", titulo="Mis citas", filtros=[], tablas=[{"columnas": ["Fecha", "Hora/Turno", "Paciente", "Consulta", "Estado"], "filas": [[f["fecha"], f["cuando"], f["paciente"], f["consulta"], f["estado"]] for f in filas]}])


if __name__ == "__main__":
    app.run(debug=True)