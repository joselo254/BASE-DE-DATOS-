
CREATE TABLE aseguradora (
    id_aseguradora  SERIAL       PRIMARY KEY,
    nombre          VARCHAR(80)  NOT NULL UNIQUE
);

CREATE TABLE convenio (
    id_convenio     SERIAL        PRIMARY KEY,
    nombre_empresa  VARCHAR(100)  NOT NULL,
    beneficios      VARCHAR(300),
    descuento       NUMERIC(5,2)  NOT NULL DEFAULT 0
                    CHECK (descuento BETWEEN 0 AND 100),
    fecha_inicio    DATE          NOT NULL,
    fecha_fin       DATE          NOT NULL,
    CONSTRAINT ck_convenio_fechas CHECK (fecha_fin >= fecha_inicio)
);

CREATE TABLE tipo_consulta (
    id_tipo   SERIAL         PRIMARY KEY,
    nombre    VARCHAR(40)    NOT NULL UNIQUE,
    costo     NUMERIC(12,2)  NOT NULL CHECK (costo >= 0)
);

CREATE TABLE estado_cita (
    id_estado SERIAL        PRIMARY KEY,
    nombre    VARCHAR(30)   NOT NULL UNIQUE
);

CREATE TABLE especialidad (
    id_especialidad SERIAL       PRIMARY KEY,
    nombre          VARCHAR(60)  NOT NULL UNIQUE
);

CREATE TABLE servicio_extra (
    id_servicio  SERIAL         PRIMARY KEY,
    nombre       VARCHAR(80)    NOT NULL UNIQUE,
    tipo         VARCHAR(20)    NOT NULL
                 CHECK (tipo IN ('LABORATORIO','FISIOTERAPIA','RAYOS_X','VACUNACION','OTRO')),
    descripcion  VARCHAR(200),
    costo        NUMERIC(12,2)  NOT NULL CHECK (costo >= 0)
);

CREATE TABLE paciente (
    cedula            VARCHAR(15)  PRIMARY KEY,
    primer_nombre     VARCHAR(30)  NOT NULL,
    segundo_nombre    VARCHAR(30),
    primer_apellido   VARCHAR(30)  NOT NULL,
    segundo_apellido  VARCHAR(30),
    correo_electronico VARCHAR(100) UNIQUE
                      CHECK (correo_electronico LIKE '%_@_%._%'),
    fecha_nacimiento   DATE,
    cedula_codeudor    VARCHAR(15),
    ciudad            VARCHAR(50)  NOT NULL,
    barrio            VARCHAR(50),
    calle             VARCHAR(50),
    num_casa          VARCHAR(15),
    tipo_paciente     VARCHAR(12)  NOT NULL
                      CHECK (tipo_paciente IN ('PARTICULAR','AFILIADO','CONVENIADO')),
   
    CONSTRAINT uq_paciente_tipo UNIQUE (cedula, tipo_paciente),
    CONSTRAINT fk_paciente_codeudor FOREIGN KEY (cedula_codeudor)
        REFERENCES paciente(cedula) ON DELETE SET NULL,
    CONSTRAINT ck_codeudor_distinto CHECK (cedula_codeudor IS NULL OR cedula_codeudor <> cedula)
);

CREATE TABLE paciente_telefono (            
    cedula    VARCHAR(15)  NOT NULL REFERENCES paciente(cedula) ON DELETE CASCADE,
    telefono  VARCHAR(20)  NOT NULL,
    PRIMARY KEY (cedula, telefono)
);

CREATE TABLE particular (
    cedula         VARCHAR(15)  PRIMARY KEY,
    tipo_paciente  VARCHAR(12)  NOT NULL DEFAULT 'PARTICULAR'
                   CHECK (tipo_paciente = 'PARTICULAR'),
    FOREIGN KEY (cedula, tipo_paciente) REFERENCES paciente(cedula, tipo_paciente)
        ON DELETE CASCADE
);

CREATE TABLE afiliado (
    cedula          VARCHAR(15)  PRIMARY KEY,
    tipo_paciente   VARCHAR(12)  NOT NULL DEFAULT 'AFILIADO'
                    CHECK (tipo_paciente = 'AFILIADO'),
    num_afiliacion  VARCHAR(30)  NOT NULL UNIQUE,
    id_aseguradora  INT          NOT NULL REFERENCES aseguradora(id_aseguradora),
    FOREIGN KEY (cedula, tipo_paciente) REFERENCES paciente(cedula, tipo_paciente)
        ON DELETE CASCADE
);

CREATE TABLE conveniado (
    cedula         VARCHAR(15)  PRIMARY KEY,
    tipo_paciente  VARCHAR(12)  NOT NULL DEFAULT 'CONVENIADO'
                   CHECK (tipo_paciente = 'CONVENIADO'),
    id_convenio    INT          NOT NULL REFERENCES convenio(id_convenio),
    FOREIGN KEY (cedula, tipo_paciente) REFERENCES paciente(cedula, tipo_paciente)
        ON DELETE CASCADE
);

CREATE TABLE medico (
    id_medico         SERIAL       PRIMARY KEY,
    primer_nombre     VARCHAR(30)  NOT NULL,
    segundo_nombre    VARCHAR(30),
    primer_apellido   VARCHAR(30)  NOT NULL,
    segundo_apellido  VARCHAR(30),
    id_supervisor     INT,
    CONSTRAINT fk_medico_supervisor FOREIGN KEY (id_supervisor)
        REFERENCES medico(id_medico) ON DELETE SET NULL,
    CONSTRAINT ck_supervisor_distinto CHECK (id_supervisor IS NULL OR id_supervisor <> id_medico)
);

CREATE TABLE medico_especialidad (          
    id_medico        INT NOT NULL REFERENCES medico(id_medico) ON DELETE CASCADE,
    id_especialidad  INT NOT NULL REFERENCES especialidad(id_especialidad),
    PRIMARY KEY (id_medico, id_especialidad)
);

CREATE TABLE horario (                     
    id_medico    INT       NOT NULL REFERENCES medico(id_medico) ON DELETE CASCADE,
    id_horario   INT       NOT NULL,
    dia_semana   SMALLINT  NOT NULL CHECK (dia_semana BETWEEN 1 AND 7), 
    hora_inicio  TIME      NOT NULL,
    hora_fin     TIME      NOT NULL,
    PRIMARY KEY (id_medico, id_horario),
    CONSTRAINT ck_horario_horas CHECK (hora_fin > hora_inicio)
);

CREATE TABLE cita_medica (
    id_cita          SERIAL       PRIMARY KEY,
    cedula           VARCHAR(15)  NOT NULL REFERENCES paciente(cedula),
    id_tipo          INT          NOT NULL REFERENCES tipo_consulta(id_tipo),
    id_estado        INT          NOT NULL REFERENCES estado_cita(id_estado),
    id_medico        INT          NOT NULL REFERENCES medico(id_medico),
    fecha            DATE         NOT NULL,
    tipo_atencion    VARCHAR(12)  NOT NULL DEFAULT 'PROGRAMADA'
                     CHECK (tipo_atencion IN ('PROGRAMADA','SIN_CITA')),
    hora_programada  TIME,
    hora_cancelada   TIME,
    hora_llegada     TIME,
    numero_turno     INT          CHECK (numero_turno > 0),
    
    CONSTRAINT ck_cita_programada CHECK (
        tipo_atencion <> 'PROGRAMADA' OR hora_programada IS NOT NULL OR hora_cancelada IS NOT NULL
    ),
    CONSTRAINT ck_cita_una_hora CHECK (hora_programada IS NULL OR hora_cancelada IS NULL),
    CONSTRAINT ck_cita_sin_cita   CHECK (tipo_atencion <> 'SIN_CITA'   OR numero_turno IS NOT NULL)
);


CREATE UNIQUE INDEX uq_medico_fecha_hora
    ON cita_medica (id_medico, fecha, hora_programada)
    WHERE hora_programada IS NOT NULL;
CREATE UNIQUE INDEX uq_turno_fecha
    ON cita_medica (fecha, numero_turno)
    WHERE numero_turno IS NOT NULL;

CREATE INDEX ix_cita_paciente ON cita_medica (cedula);
CREATE INDEX ix_cita_fecha    ON cita_medica (fecha);


CREATE TABLE cargo_servicio (
    id_cita         INT            NOT NULL REFERENCES cita_medica(id_cita) ON DELETE CASCADE,
    id_cargo        INT            NOT NULL,
    id_servicio     INT            NOT NULL REFERENCES servicio_extra(id_servicio),
    fecha           DATE           NOT NULL,
    hora            TIME           NOT NULL,
    cantidad        INT            NOT NULL DEFAULT 1 CHECK (cantidad > 0),
    valor_unitario  NUMERIC(12,2)  NOT NULL CHECK (valor_unitario >= 0),
    PRIMARY KEY (id_cita, id_cargo)
);

CREATE TABLE factura (
    id_factura     SERIAL         PRIMARY KEY,
    id_cita        INT            NOT NULL UNIQUE REFERENCES cita_medica(id_cita),
    fecha_factura  DATE           NOT NULL DEFAULT CURRENT_DATE,
    costo_consulta NUMERIC(12,2)  NOT NULL CHECK (costo_consulta >= 0),
    descuento      NUMERIC(12,2)  NOT NULL DEFAULT 0 CHECK (descuento >= 0),
    estado_pago    VARCHAR(10)    NOT NULL DEFAULT 'PENDIENTE'
                   CHECK (estado_pago IN ('PAGADA','PENDIENTE'))
);

CREATE TABLE deuda (                       
    id_factura       INT            NOT NULL REFERENCES factura(id_factura) ON DELETE CASCADE,
    id_deuda         INT            NOT NULL,
    fecha_registro   DATE           NOT NULL DEFAULT CURRENT_DATE,
    saldo_pendiente  NUMERIC(12,2)  NOT NULL CHECK (saldo_pendiente >= 0),
    estado           VARCHAR(10)    NOT NULL DEFAULT 'ABIERTA'
                     CHECK (estado IN ('ABIERTA','PAGADA')),
    PRIMARY KEY (id_factura, id_deuda)
);
CREATE VIEW v_factura AS
SELECT f.id_factura,
       f.id_cita,
       f.fecha_factura,
       f.costo_consulta,
       COALESCE(SUM(cs.valor_unitario * cs.cantidad), 0) AS total_servicios,
       f.descuento,
       f.costo_consulta + COALESCE(SUM(cs.valor_unitario * cs.cantidad), 0) - f.descuento AS total,
       f.estado_pago
FROM factura f
LEFT JOIN cargo_servicio cs ON cs.id_cita = f.id_cita
GROUP BY f.id_factura, f.id_cita, f.fecha_factura, f.costo_consulta,
         f.descuento, f.estado_pago;

CREATE TABLE convenio_beneficio (
    id_convenio  INT          NOT NULL REFERENCES convenio(id_convenio) ON DELETE CASCADE,
    beneficio    VARCHAR(200) NOT NULL,
    PRIMARY KEY (id_convenio, beneficio)
);

CREATE TABLE tarifa_tipo_consulta (
    id_historial   SERIAL         PRIMARY KEY,
    id_tipo        INT            NOT NULL REFERENCES tipo_consulta(id_tipo),
    costo_anterior NUMERIC(12,2)  CHECK (costo_anterior >= 0),
    costo_nuevo    NUMERIC(12,2)  NOT NULL CHECK (costo_nuevo >= 0),
    fecha_cambio   TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX ix_tarifa_tipo_fecha ON tarifa_tipo_consulta(id_tipo, fecha_cambio DESC);

CREATE FUNCTION registrar_cambio_tarifa_consulta()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.costo IS DISTINCT FROM OLD.costo THEN
        INSERT INTO tarifa_tipo_consulta(id_tipo, costo_anterior, costo_nuevo)
        VALUES (OLD.id_tipo, OLD.costo, NEW.costo);
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_tarifa_tipo_consulta
AFTER UPDATE OF costo ON tipo_consulta
FOR EACH ROW EXECUTE FUNCTION registrar_cambio_tarifa_consulta();