-- Usuarios y roles para el login por perfil.
-- Ejecutar después de 01_esquema.sql

CREATE TABLE rol (
    id_rol  SERIAL       PRIMARY KEY,
    nombre  VARCHAR(20)  NOT NULL UNIQUE
);

CREATE TABLE usuario (
    id_usuario     SERIAL        PRIMARY KEY,
    username       VARCHAR(40)   NOT NULL UNIQUE,
    password_hash  VARCHAR(255)  NOT NULL,
    id_rol         INT           NOT NULL REFERENCES rol(id_rol),
    id_medico      INT           REFERENCES medico(id_medico) ON DELETE SET NULL,
    activo         BOOLEAN       NOT NULL DEFAULT TRUE
);

-- Roles disponibles: RECEPCIONISTA, ADMINISTRADOR, DIRECCION y MEDICO.