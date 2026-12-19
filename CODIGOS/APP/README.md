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
| RECEPCIONISTA | médicos por especialidad, costos y descuentos, calcular costo, pacientes, agendar, atención sin cita, llegada, cancelar, cargar servicios, finalizar y facturar |
| ADMINISTRADOR | todo lo anterior + modificar costos de consulta y descuentos/beneficios de convenios + reportes |
| DIRECCION | reportes: servicios y especialidades, citas de un paciente, ingresos mensuales por servicios adicionales, estadísticas |

## Supuestos y pendientes (para revisar en equipo)
- **Ocupación de médicos** = citas no canceladas × 30 min / minutos de horario semanal × semanas del periodo (`MINUTOS_POR_CITA` en `app.py`).
- El descuento del convenio se aplica solo al costo de la consulta (como en la vista `v_factura`) y solo si el convenio está vigente en la fecha de la cita.
- Falta: editar/eliminar pacientes, CRUD de médicos/horarios/catálogos, registrar el pago de una deuda, protección CSRF (p. ej. Flask-WTF) y evitar turnos duplicados bajo concurrencia.
