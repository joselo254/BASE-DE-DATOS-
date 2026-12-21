-- Consultas principales del Centro Médico Salud Vital

-- Médicos disponibles por especialidad
SELECT m.*, e.nombre AS especialidad, h.dia_semana, h.hora_inicio, h.hora_fin
FROM medico m
JOIN medico_especialidad me ON me.id_medico=m.id_medico
JOIN especialidad e ON e.id_especialidad=me.id_especialidad
JOIN horario h ON h.id_medico=m.id_medico;

-- Citas de un paciente
SELECT ci.*, tc.nombre AS consulta, ec.nombre AS estado
FROM cita_medica ci
JOIN tipo_consulta tc ON tc.id_tipo=ci.id_tipo
JOIN estado_cita ec ON ec.id_estado=ci.id_estado
WHERE ci.cedula='2222222222';

-- Detalle de factura
SELECT vf.*, cs.id_cargo, cs.cantidad, cs.valor_unitario,
       cs.cantidad*cs.valor_unitario AS subtotal
FROM v_factura vf
LEFT JOIN cargo_servicio cs ON cs.id_cita=vf.id_cita
WHERE vf.id_factura=1;

-- Beneficios vigentes por convenio
SELECT cv.nombre_empresa, cv.descuento, cb.beneficio
FROM convenio cv
JOIN convenio_beneficio cb ON cb.id_convenio=cv.id_convenio
WHERE CURRENT_DATE BETWEEN cv.fecha_inicio AND cv.fecha_fin;

-- Historial de tarifas
SELECT tc.nombre, ht.costo_anterior, ht.costo_nuevo, ht.fecha_cambio
FROM tarifa_tipo_consulta ht
JOIN tipo_consulta tc ON tc.id_tipo=ht.id_tipo
ORDER BY ht.fecha_cambio DESC;

-- Médico y su supervisor
SELECT m.id_medico,
       m.primer_nombre || ' ' || m.primer_apellido AS medico,
       s.id_medico AS id_supervisor,
       s.primer_nombre || ' ' || s.primer_apellido AS supervisor
FROM medico m
LEFT JOIN medico s ON s.id_medico=m.id_supervisor
ORDER BY m.primer_apellido, m.primer_nombre;