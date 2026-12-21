"""Prueba de humo; usar solo en una base de prueba recién creada y cargada.
En PowerShell:
    $env:DB_NAME="salud_vital_test"; $env:SECRET_KEY="x"; python smoke_test.py
"""
import os
import sys
from datetime import date, time, timedelta

os.environ.setdefault("SECRET_KEY", "x")
sys.path.insert(0, os.path.dirname(__file__))
import db  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402

for u, r in [("recep", "RECEPCIONISTA"), ("admin", "ADMINISTRADOR"), ("dir", "DIRECCION")]:
    db.execute("INSERT INTO usuario (username, password_hash, id_rol) SELECT %s, %s, id_rol FROM rol WHERE nombre = %s "
               "ON CONFLICT (username) DO NOTHING", (u, generate_password_hash("clave123"), r))
db.execute(
    "INSERT INTO usuario (username, password_hash, id_rol, id_medico) "
    "SELECT 'med1', %s, id_rol, 1 FROM rol WHERE nombre = 'MEDICO' "
    "ON CONFLICT (username) DO NOTHING",
    (generate_password_hash("clave123"),),
)
from app import app  # noqa: E402

fallos = []


def sesion(u):
    c = app.test_client()
    c.get("/login")
    with c.session_transaction() as s:
        tok = s["csrf"]
    r = c.post("/login", data={"username": u, "password": "clave123", "csrf_token": tok})
    assert r.status_code == 302, u
    with c.session_transaction() as s:
        c.tok = s["csrf"]
    return c


def ok(c, path, method="get", data=None, txt=None, status=200):
    if method == "post":
        data = {**(data or {}), "csrf_token": c.tok}
    r = getattr(c, method)(path, data=data, follow_redirects=True) if status == 200 else getattr(c, method)(path, data=data)
    body = r.get_data(as_text=True)
    bien = r.status_code == status and (txt is None or txt in body)
    print("OK  " if bien else "FAIL", method.upper(), path, "" if bien else (r.status_code, body[:300]))
    if not bien:
        fallos.append(path)
    return body


def una(sql, p=None):
    return db.fetch_one(sql, p)


r = sesion("recep")
for p in ["/", "/medicos", "/medicos?especialidad=2", "/costos", "/calcular", "/pacientes", "/pacientes/nuevo", "/citas",
          "/citas/nueva", "/citas/sin-cita", "/facturas", "/deudas",
          "/reportes/citas-paciente?cedula=2222222222"]:
    ok(r, p)
deuda_ejemplo = una(
    "SELECT d.saldo_pendiente, vf.total FROM deuda d JOIN factura f USING (id_factura) "
    "JOIN v_factura vf USING (id_factura) WHERE f.id_cita = 4"
)
assert deuda_ejemplo and deuda_ejemplo["saldo_pendiente"] == deuda_ejemplo["total"]
ok(r, "/calcular", "post", {"cedula": "3333333333", "id_tipo": "1"}, "Total consulta")
# CSRF: un POST sin token debe rechazarse
assert r.post("/pacientes/1111111111/eliminar", data={}).status_code == 400, "CSRF no protege"
print("OK   CSRF rechaza POST sin token")
# pacientes: crear, editar, duplicado, eliminar
nuevo = {"cedula": "4444444444", "primer_nombre": "Ana", "primer_apellido": "Ruiz", "ciudad": "Tuluá",
         "tipo_paciente": "AFILIADO", "num_afiliacion": "AF-9", "id_aseguradora": "2", "telefono": "3150000000, 3160000000"}
ok(r, "/pacientes/nuevo", "post", nuevo, "Paciente registrado")
ok(r, "/pacientes/nuevo", "post", nuevo, "Ya existe")
ok(r, "/pacientes/4444444444/editar", txt="3150000000")
ok(r, "/pacientes/4444444444/editar", "post", {**nuevo, "ciudad": "Buga", "telefono": "3170000000"}, "Paciente actualizado")
assert una("SELECT ciudad FROM paciente WHERE cedula='4444444444'")["ciudad"] == "Buga"
ok(r, "/pacientes/2222222222/eliminar", "post", txt="tiene citas")
# citas
proximo_lunes = date.today() + timedelta(days=(7 - date.today().weekday()) % 7 or 7)
lunes = proximo_lunes.isoformat()
martes = (proximo_lunes + timedelta(days=1)).isoformat()
otro_lunes = (proximo_lunes + timedelta(days=7)).isoformat()
base = {"cedula": "4444444444", "id_tipo": "1", "id_medico": "1", "hora": "09:00"}
ok(r, f"/medicos?especialidad=1&fecha={lunes}&hora=09:00", txt="Agendar")
ok(r, "/citas/nueva", "post", {**base, "fecha": lunes}, "Cita agendada")
ok(r, f"/medicos?especialidad=1&fecha={lunes}&hora=09:00", txt="Sin resultados")
ok(r, "/citas/nueva", "post", {**base, "fecha": lunes}, "no está disponible")
ok(r, "/citas/nueva", "post", {**base, "fecha": lunes, "hora": "09:01"}, "no está disponible")
ok(r, "/citas/nueva", "post", {**base, "fecha": martes}, "no está disponible")
cid = una("SELECT MAX(id_cita) AS i FROM cita_medica")["i"]
ok(r, f"/citas/{cid}/no-asistio", "post", txt="hora ya pasó")
ok(r, f"/citas/{cid}/reprogramar", txt="Reprogramar")
ok(r, f"/citas/{cid}/reprogramar", "post", {"id_medico": "1", "fecha": otro_lunes, "hora": "10:00"}, "reprogramada")
db.execute("UPDATE cita_medica SET fecha = CURRENT_DATE WHERE id_cita = %s", (cid,))
ok(r, f"/citas/{cid}/llegada", "post", txt="Llegada registrada")
ok(r, f"/citas/{cid}/servicio", "post", {"id_servicio": "1", "cantidad": "2"}, "Servicio cargado")
db.execute("UPDATE servicio_extra SET costo = 99000 WHERE id_servicio = 1")
ok(r, f"/citas/{cid}/finalizar", "post", {}, "Factura #")
f = una("SELECT d.id_factura, d.saldo_pendiente FROM deuda d JOIN factura f USING (id_factura) WHERE f.id_cita = %s", (cid,))
snapshot = una(
    "SELECT cs.valor_unitario, vf.total_servicios, vf.total FROM cargo_servicio cs "
    "JOIN v_factura vf ON vf.id_cita = cs.id_cita WHERE cs.id_cita = %s LIMIT 1",
    (cid,),
)
assert snapshot == {"valor_unitario": 25000, "total_servicios": 50000, "total": 100000}, snapshot
factura_antigua = una(
    "SELECT vf.total FROM v_factura vf JOIN factura f USING (id_factura) WHERE f.id_cita = 1"
)
assert factura_antigua["total"] == 75000, factura_antigua
ok(r, f"/facturas/{f['id_factura']}", txt="Detalle de cargos")
ok(r, "/facturas", txt="Facturas")
ok(r, "/deudas", txt="Deudas pendientes")
ok(r, f"/deudas/{f['id_factura']}/1/abonar", "post", {"monto": "999999999"}, "no superar")
ok(r, f"/deudas/{f['id_factura']}/1/abonar", "post", {"monto": "40000"}, "Abono registrado")
ok(r, f"/deudas/{f['id_factura']}/1/abonar", "post", {"monto": str(f["saldo_pendiente"] - 40000)}, "saldada")
assert una("SELECT estado_pago FROM factura WHERE id_factura=%s", (f["id_factura"],))["estado_pago"] == "PAGADA"
# Una cita pendiente de ayer se puede marcar como inasistencia.
with db.cursor(commit=True) as cur:
    cur.execute(
        "INSERT INTO cita_medica (cedula, id_tipo, id_estado, id_medico, fecha, tipo_atencion, hora_programada) "
        "VALUES ('1111111111', 1, (SELECT id_estado FROM estado_cita WHERE nombre='PROGRAMADA'), "
        "1, CURRENT_DATE - 1, 'PROGRAMADA', '09:00') RETURNING id_cita"
    )
    no_asistio_id = cur.fetchone()["id_cita"]
ok(r, f"/citas/{no_asistio_id}/no-asistio", "post", txt="NO_ASISTIO")
assert una("SELECT e.nombre AS estado FROM cita_medica ci JOIN estado_cita e USING (id_estado) "
           "WHERE ci.id_cita=%s", (no_asistio_id,))["estado"] == "NO_ASISTIO"
# La cancelación libera el horario sin borrar la hora de la cita cancelada.
slot_cancelar = {**base, "fecha": otro_lunes, "hora": "11:00"}
ok(r, "/citas/nueva", "post", slot_cancelar, "Cita agendada")
cancel_id = una("SELECT id_cita FROM cita_medica WHERE cedula=%s AND fecha=%s AND hora_programada='11:00'",
                ("4444444444", otro_lunes))["id_cita"]
ok(r, f"/citas/{cancel_id}/cancelar", "post", txt="Cita cancelada")
assert una("SELECT hora_programada, hora_cancelada FROM cita_medica WHERE id_cita=%s", (cancel_id,)) == {
    "hora_programada": None, "hora_cancelada": time(11, 0)
}
ok(r, "/citas/nueva", "post", slot_cancelar, "Cita agendada")
# sin cita: turnos consecutivos para todos los médicos durante el día
db.execute("INSERT INTO horario (id_medico, id_horario, dia_semana, hora_inicio, hora_fin) "
           "SELECT m.id_medico, 99, EXTRACT(ISODOW FROM CURRENT_DATE), '00:00', '24:00' "
           "FROM (VALUES (1), (2)) AS m(id_medico) ON CONFLICT DO NOTHING")
turno_inicial = una("SELECT COALESCE(MAX(numero_turno), 0) AS turno FROM cita_medica WHERE fecha = CURRENT_DATE")["turno"]
ok(r, "/citas/sin-cita", "post", {"cedula": "1111111111", "id_tipo": "4", "id_medico": "1"}, "Turno n")
ok(r, "/citas/sin-cita", "post", {"cedula": "1111111111", "id_tipo": "4", "id_medico": "2"}, "Turno n")
turnos = [x["numero_turno"] for x in db.fetch_all(
    "SELECT numero_turno FROM cita_medica WHERE fecha = CURRENT_DATE AND numero_turno IS NOT NULL ORDER BY numero_turno")]
assert turnos[-2:] == [turno_inicial + 1, turno_inicial + 2], turnos
print("403 recep en admin/reportes:", r.get("/admin/costos").status_code, r.get("/reportes/estadisticas").status_code)
# administrador
a = sesion("admin")
ok(a, "/admin/costos", "post", {"id_tipo": "1", "costo": "55000"}, "Costo actualizado")
beneficios_antes = db.fetch_all(
    "SELECT beneficio FROM convenio_beneficio WHERE id_convenio = 1 ORDER BY beneficio"
)
assert beneficios_antes, "El convenio de prueba debe tener al menos un beneficio"
ok(a, "/admin/convenios", "post", {"id_convenio": "1", "descuento": "25", "beneficios": ""}, "Convenio actualizado")
assert db.fetch_all(
    "SELECT beneficio FROM convenio_beneficio WHERE id_convenio = 1 ORDER BY beneficio"
) == beneficios_antes, "Un campo vacío no debe borrar beneficios desde /admin/convenios"
ok(a, "/admin/catalogos/convenios/1/editar", "post", {
    "nombre_empresa": "Ingenio Riopaila", "beneficios": "", "descuento": "25",
    "fecha_inicio": "2026-01-01", "fecha_fin": "2026-12-31",
}, "Registro guardado.")
assert db.fetch_all(
    "SELECT beneficio FROM convenio_beneficio WHERE id_convenio = 1 ORDER BY beneficio"
) == beneficios_antes, "Un campo vacío no debe borrar beneficios desde el catálogo"
ok(a, "/admin/medicos", txt="Médicos")
ok(a, "/admin/medicos/nuevo", "post", {"primer_nombre": "Rosa", "primer_apellido": "Luna", "especialidades": ["1", "3"]}, "Médico guardado")
mid = una("SELECT MAX(id_medico) AS i FROM medico")["i"]
ok(a, f"/admin/medicos/{mid}/editar", txt="Rosa")
ok(a, f"/admin/medicos/{mid}/editar", "post", {"primer_nombre": "Rosa", "primer_apellido": "Luna", "especialidades": ["3"]}, "Médico guardado")
ok(a, f"/admin/medicos/{mid}/horarios", "post", {"dia_semana": "2", "hora_inicio": "08:00", "hora_fin": "12:00"}, "Horario agregado")
ok(a, f"/admin/medicos/{mid}/horarios", "post", {"dia_semana": "2", "hora_inicio": "12:00", "hora_fin": "08:00"}, "posterior")
ok(a, f"/admin/medicos/{mid}/horarios/1/eliminar", "post", txt="Horario eliminado")
ok(a, "/admin/medicos/1/eliminar", "post", txt="tiene citas")
ok(a, f"/admin/medicos/{mid}/eliminar", "post", txt="Médico eliminado")
ok(a, "/admin/catalogos", txt="Catálogos")
for k, d in {"especialidades": {"nombre": "Dermatología"}, "aseguradoras": {"nombre": "Salud Total"},
             "tipos-consulta": {"nombre": "Control", "costo": "30000"},
             "servicios": {"nombre": "Ecografía", "tipo": "OTRO", "descripcion": "", "costo": "90000"},
             "convenios": {"nombre_empresa": "Acme", "beneficios": "", "descuento": "10", "fecha_inicio": "2026-01-01", "fecha_fin": "2026-12-31"}}.items():
    ok(a, f"/admin/catalogos/{k}", txt="Nuevo registro")
    ok(a, f"/admin/catalogos/{k}/nuevo", "post", d, "Registro guardado")
    ok(a, f"/admin/catalogos/{k}/nuevo", "post", d, "Registro guardado" if k == "convenios" else "Ya existe")
ok(a, "/admin/catalogos/especialidades/1/eliminar", "post", txt="en uso")
ok(a, "/admin/catalogos/tipos-consulta/1/eliminar", "post", txt="en uso")
ok(a, "/admin/catalogos/inexistente", status=404)
# dirección
d = sesion("dir")
for p in ["/reportes/servicios", "/reportes/citas-paciente?cedula=2222222222",
          "/reportes/ingresos-mensuales?desde=2026-01-01&hasta=2026-12-31",
          "/reportes/estadisticas", "/reportes/estadisticas?desde=2026-12-01&hasta=2026-12-31"]:
    ok(d, p)
print("dirección -> /citas (esperado 403):", d.get("/citas").status_code, "| sin login (302):", app.test_client().get("/").status_code)
# médico
m = sesion("med1")
ok(m, "/mis-citas", txt="Mis citas")
print("\nFALLOS:", fallos or "ninguno")
sys.exit(1 if fallos else 0)
