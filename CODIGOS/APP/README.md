# App – Centro Médico "Salud Vital"

Flask + PostgreSQL con `psycopg2` (sin ORM). Todo el SQL está escrito a mano en `app.py` y siempre parametrizado (`cur.execute(sql, params)`).

## Puesta en marcha (PowerShell)
Ejecuta los comandos desde `CODIGOS\APP`. PostgreSQL debe estar iniciado.

```powershell
# Crear y preparar la base de datos
createdb salud_vital
psql -d salud_vital -f ..\DDL\01_esquema.sql
psql -d salud_vital -f ..\DDL\02_usuarios.sql
psql -d salud_vital -f ..\DATOS_PRUEBA\01_datos.sql
psql -d salud_vital -f ..\DATOS_PRUEBA\02_roles.sql

# Preparar y ejecutar la aplicación
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Edita .env con las credenciales de PostgreSQL y una SECRET_KEY propia
python crear_usuario.py med1 MEDICO 1
python crear_usuario.py recep RECEPCIONISTA
python crear_usuario.py admin ADMINISTRADOR
python crear_usuario.py direccion DIRECCION
python app.py
```

## Perfiles
| Perfil | Puede |
|---|---|
| RECEPCIONISTA | médicos por especialidad, costos y descuentos, calcular costo, CRUD de pacientes, agendar / reprogramar / cancelar, marcar inasistencia, atención sin cita (turnos), llegada, cargar servicios, consultar detalle de facturas, deudas y abonos |
| ADMINISTRADOR | todo lo anterior + costos y convenios + CRUD de médicos (especialidades y horarios) + catálogos (especialidades, aseguradoras, tipos de consulta, servicios, convenios) + reportes |
| DIRECCION | reportes: servicios y especialidades, citas de un paciente, ingresos mensuales por tipo de servicio y periodo, estadísticas (ocupación, 10 servicios más solicitados, tasa de cancelación) |
| MEDICO | consulta sus citas asignadas en la sección Mis citas |

## Prueba de humo
Con una base de prueba recién creada (nunca la real) y cargada con los 4 scripts:
```powershell
$env:DB_NAME="salud_vital_test"
$env:SECRET_KEY="x"
python smoke_test.py
```

## Supuestos y pendientes (para revisar en equipo)
- **Ocupación de médicos** = citas no canceladas ni ausentes × 30 min / minutos de horario registrado en el periodo (`MINUTOS_POR_CITA` en `app.py`).
- Cada cita reservada ocupa 30 minutos; las reservas y reprogramaciones rechazan cualquier horario que se cruce con otro. La aplicación bloquea la agenda del médico y la fecha durante la validación para evitar choques por solicitudes simultáneas.
- Los turnos de atención sin cita se asignan consecutivamente por día para todo el centro, sin reiniciarse por médico.
- El descuento del convenio se aplica solo al costo de la consulta (como en la vista `v_factura`) y solo si el convenio está vigente en la fecha de la cita.
- Cada servicio cargado guarda el precio vigente en `cargo_servicio.valor_unitario`; las facturas y el reporte de ingresos usan ese precio histórico. La factura se puede consultar al finalizar o desde el menú Facturas.
- Una cita solo se puede marcar como `NO_ASISTIO` cuando su hora programada terminó hace al menos 30 minutos.
- Seguridad: CSRF propio por sesión, contraseñas con hash y consultas parametrizadas. No hay bloqueo por intentos fallidos de login ni HTTPS (usar un proxy en producción).
- Los ingresos mensuales se pueden filtrar por fechas y se agrupan por mes, categoría y servicio. Las citas canceladas conservan su hora en el historial y liberan el espacio para otra reserva.
- Los usuarios se crean con `crear_usuario.py`; no se administran desde la interfaz. Los listados no tienen paginación.