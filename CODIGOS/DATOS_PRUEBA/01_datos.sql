

INSERT INTO estado_cita (nombre) VALUES
 ('PROGRAMADA'),('EN_CURSO'),('FINALIZADA'),('CANCELADA'),('NO_ASISTIO');

INSERT INTO tipo_consulta (nombre, costo) VALUES
 ('General', 50000),('Especializada', 120000),('Odontológica', 80000),('Urgencias', 150000);

INSERT INTO especialidad (nombre) VALUES
 ('Medicina General'),('Cardiología'),('Pediatría'),('Odontología'),('Ortopedia');

INSERT INTO aseguradora (nombre) VALUES
 ('Sanitas'),('Nueva EPS'),('Sura'),('Coosalud');

INSERT INTO convenio (nombre_empresa, beneficios, descuento, fecha_inicio, fecha_fin) VALUES
 ('Ingenio Riopaila', 'Consulta general sin costo adicional de urgencias', 20, '2026-01-01', '2026-12-31'),
 ('Universidad del Valle', 'Descuento en odontología', 15, '2026-01-01', '2027-06-30');

INSERT INTO servicio_extra (nombre, tipo, descripcion, costo) VALUES
 ('Hemograma completo', 'LABORATORIO', 'Examen de sangre', 25000),
 ('Radiografía de tórax', 'RAYOS_X', 'Placa PA y lateral', 60000),
 ('Sesión de fisioterapia', 'FISIOTERAPIA', 'Sesión de 45 minutos', 45000),
 ('Vacuna influenza', 'VACUNACION', 'Dosis única', 35000);

INSERT INTO medico (primer_nombre, primer_apellido, segundo_apellido) VALUES
 ('Carlos','Ramírez','Gómez'),('Laura','Martínez','Ortiz'),
 ('Andrés','Cardona','Ruiz'),('Paula','Herrera','Díaz');

INSERT INTO medico_especialidad VALUES (1,1),(2,2),(2,1),(3,4),(4,3);

INSERT INTO horario (id_medico,id_horario,dia_semana,hora_inicio,hora_fin) VALUES
 (1,1,1,'08:00','12:00'),(1,2,3,'14:00','18:00'),
 (2,1,2,'08:00','16:00'),(3,1,4,'09:00','17:00'),(4,1,5,'08:00','13:00');

INSERT INTO paciente (cedula,primer_nombre,primer_apellido,segundo_apellido,correo_electronico,ciudad,barrio,calle,num_casa,tipo_paciente) VALUES
 ('1111111111','Juan','Pérez','Lozano','juan@correo.com','Tuluá','Centro','Calle 25','10-20','PARTICULAR'),
 ('2222222222','María','Gil','Soto','maria@correo.com','Tuluá','La Floresta','Cra 30','5-12','AFILIADO'),
 ('3333333333','Pedro','Vega','Mora','pedro@correo.com','Buga','San Pedro','Calle 10','8-44','CONVENIADO');

INSERT INTO paciente_telefono VALUES ('1111111111','3001112233'),('2222222222','3109998877'),('2222222222','3204445566');

INSERT INTO particular (cedula) VALUES ('1111111111');
INSERT INTO afiliado (cedula,num_afiliacion,id_aseguradora) VALUES ('2222222222','AF-0001',1);
INSERT INTO conveniado (cedula,id_convenio) VALUES ('3333333333',1);

INSERT INTO cita_medica (cedula,id_tipo,id_estado,id_medico,fecha,tipo_atencion,hora_programada,hora_llegada) VALUES
 ('1111111111',1,3,1,'2026-12-07','PROGRAMADA','08:30','08:25'),
 ('2222222222',2,3,2,'2026-12-08','PROGRAMADA','09:00','08:55'),
 ('3333333333',3,4,3,'2026-12-10','PROGRAMADA','10:00',NULL);
INSERT INTO cita_medica (cedula,id_tipo,id_estado,id_medico,fecha,tipo_atencion,numero_turno,hora_llegada) VALUES
 ('1111111111',4,3,1,'2026-12-11','SIN_CITA',1,'15:10');

INSERT INTO cargo_servicio (id_cita, id_cargo, id_servicio, fecha, hora, cantidad, valor_unitario) VALUES
 (1,1,1,'2026-12-07','09:00',1,25000),
 (2,1,2,'2026-12-08','10:00',1,60000),
 (2,2,4,'2026-12-08','10:30',1,35000);

INSERT INTO factura (id_cita,fecha_factura,costo_consulta,descuento,estado_pago) VALUES
 (1,'2026-12-07',50000,0,'PAGADA'),
 (2,'2026-12-08',120000,0,'PENDIENTE'),
 (4,'2026-12-11',150000,0,'PENDIENTE');

INSERT INTO deuda (id_factura,id_deuda,fecha_registro,saldo_pendiente,estado) VALUES (2,1,'2026-12-08',215000,'ABIERTA');

INSERT INTO deuda (id_factura, id_deuda, fecha_registro, saldo_pendiente, estado)
SELECT f.id_factura, 1, f.fecha_factura, vf.total, 'ABIERTA'
FROM factura f
JOIN cita_medica ci ON ci.id_cita = f.id_cita
JOIN v_factura vf ON vf.id_factura = f.id_factura
WHERE ci.id_cita = 4
  AND f.estado_pago = 'PENDIENTE';

INSERT INTO convenio_beneficio (id_convenio, beneficio) VALUES
 (1,'Consulta general sin costo adicional de urgencias'),
 (2,'Descuento en odontología');

UPDATE medico SET id_supervisor = 1 WHERE id_medico IN (2,3,4);
UPDATE paciente SET fecha_nacimiento='1990-05-12', cedula_codeudor='1111111111' WHERE cedula='2222222222';