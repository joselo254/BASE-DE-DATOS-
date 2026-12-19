# App – Centro Médico "Salud Vital"

Flask + PostgreSQL con `psycopg2` (sin ORM). Todo el SQL está escrito a mano en `app.py` y siempre parametrizado (`cur.execute(sql, params)`).

## Puesta en marcha
```bash
# 1. Base de datos (PostgreSQL 15+)
createdb salud_vital
psql -d salud_vital -f ../DDL/01_esquema.sql
psql -d salud_vital -f ../DDL/02_usuarios.sql
psql -d salud_vital -f ../DATOS_PRUEBA/01_datos.sql
psql -d salud_vital -f ../DATOS_PRUEBA/02_roles.sql

# 2. App
python -m venv venv && source venv/bin/activate      # en Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # y editar credenciales
python crear_usuario.py recep RECEPCIONISTA           # pide la contraseña por consola
python crear_usuario.py admin ADMINISTRADOR
python crear_usuario.py direccion DIRECCION
python app.py
```

## Perfiles
| Perfil | Puede |
|---|---|
| RECEPCIONISTA | médicos por especialidad, costos y descuentos, calcular costo, CRUD de pacientes, agendar / reprogramar / cancelar, atención sin cita (turnos), llegada, cargar servicios, finalizar y facturar, deudas y abonos |
| ADMINISTRADOR | todo lo anterior + costos y convenios + CRUD de médicos (especialidades y horarios) + catálogos (especialidades, aseguradoras, tipos de consulta, servicios, convenios) + reportes |
| DIRECCION | reportes: servicios y especialidades, citas de un paciente, ingresos mensuales por servicios adicionales, estadísticas (ocupación, más solicitados, tasa de cancelación) |

## Prueba de humo
Con una base **de prueba** (no la real) cargada con los 4 scripts:
```bash
DB_NAME=salud_vital_test DB_PASSWORD=... SECRET_KEY=x python smoke_test.py
```

## Supuestos y pendientes (para revisar en equipo)
- **Ocupación de médicos** = citas no canceladas × 30 min / minutos de horario semanal × semanas del periodo (`MINUTOS_POR_CITA` en `app.py`).
- El descuento del convenio se aplica solo al costo de la consulta (como en la vista `v_factura`) y solo si el convenio está vigente en la fecha de la cita.
- Seguridad: CSRF propio por sesión, contraseñas con hash y consultas parametrizadas. No hay bloqueo por intentos fallidos de login ni HTTPS (usar un proxy en producción).
- Falta (decisión del equipo): administrar usuarios desde la interfaz (hoy se crean con `crear_usuario.py`), gestionar estados de cita, y paginación en listados grandes.
