-- =====================================================================
-- Sistema de encuestas de evaluación docente
-- Script de creación de la base de datos (MySQL 8.0.19 o superior)
-- Basado en el diccionario de datos (sección 2) y el MER (sección 4)
-- =====================================================================

DROP DATABASE IF EXISTS evaluacion_encuestas;
CREATE DATABASE evaluacion_encuestas
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;
USE evaluacion_encuestas;

-- ---------------------------------------------------------------------
-- CARRERA: catálogo de carreras (antes se repetían como texto)
-- ---------------------------------------------------------------------
CREATE TABLE carrera (
  id_carrera SMALLINT     NOT NULL AUTO_INCREMENT,
  nombre     VARCHAR(70)  NOT NULL,
  CONSTRAINT pk_carrera        PRIMARY KEY (id_carrera),
  CONSTRAINT uq_carrera_nombre UNIQUE (nombre)
) ENGINE = InnoDB;

-- ---------------------------------------------------------------------
-- GRUPO
-- ---------------------------------------------------------------------
CREATE TABLE grupo (
  clave        CHAR(7)      NOT NULL,
  nivel        VARCHAR(10)  NOT NULL,
  id_carrera   SMALLINT     NOT NULL,
  cuatrimestre TINYINT      NOT NULL,
  periodo      VARCHAR(20)  NOT NULL,
  CONSTRAINT pk_grupo PRIMARY KEY (clave),
  CONSTRAINT fk_grupo_carrera FOREIGN KEY (id_carrera)
    REFERENCES carrera (id_carrera)
    ON UPDATE CASCADE ON DELETE RESTRICT,
  -- RF-02: 4 letras mayúsculas + 3 números (ej. GTID242)
  CONSTRAINT ck_grupo_clave
    CHECK (REGEXP_LIKE(clave, '^[A-Z]{4}[0-9]{3}$', 'c')),
  CONSTRAINT ck_grupo_nivel
    CHECK (nivel IN ('TSU', 'Ingeniería')),
  -- RF-03
  CONSTRAINT ck_grupo_cuatri
    CHECK (cuatrimestre BETWEEN 1 AND 11),
  CONSTRAINT ck_grupo_periodo
    CHECK (periodo IN ('Enero-Abril', 'Mayo-Agosto', 'Septiembre-Diciembre'))
) ENGINE = InnoDB;

-- ---------------------------------------------------------------------
-- PROFESOR
-- ---------------------------------------------------------------------
CREATE TABLE profesor (
  clave       VARCHAR(10)  NOT NULL,
  nombre      VARCHAR(40)  NOT NULL,
  ap_paterno  VARCHAR(30)  NOT NULL,
  ap_materno  VARCHAR(30)  NOT NULL,
  correo      VARCHAR(60)  NOT NULL,
  id_carrera  SMALLINT     NOT NULL,
  CONSTRAINT pk_profesor        PRIMARY KEY (clave),
  CONSTRAINT uq_profesor_correo UNIQUE (correo),
  CONSTRAINT fk_profesor_carrera FOREIGN KEY (id_carrera)
    REFERENCES carrera (id_carrera)
    ON UPDATE CASCADE ON DELETE RESTRICT,
  -- RF-05: la clave solo lleva dígitos
  CONSTRAINT ck_profesor_clave
    CHECK (REGEXP_LIKE(clave, '^[0-9]+$')),
  -- RF-06: formato usuario@dominio.ext
  CONSTRAINT ck_profesor_correo
    CHECK (REGEXP_LIKE(correo, '^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}$'))
) ENGINE = InnoDB;

-- ---------------------------------------------------------------------
-- MATERIA
-- ---------------------------------------------------------------------
CREATE TABLE materia (
  clave   VARCHAR(10)  NOT NULL,
  nombre  VARCHAR(100) NOT NULL,
  CONSTRAINT pk_materia PRIMARY KEY (clave),
  -- RF-07: "Cve-" + 2 a 6 letras
  CONSTRAINT ck_materia_clave
    CHECK (REGEXP_LIKE(clave, '^Cve-[A-Za-z]{2,6}$', 'c')),
  -- RF-08: el nombre no inicia con minúscula
  CONSTRAINT ck_materia_nombre
    CHECK (REGEXP_LIKE(nombre, '^[^a-záéíóúñ]', 'c'))
) ENGINE = InnoDB;

-- ---------------------------------------------------------------------
-- PREGUNTA
-- ---------------------------------------------------------------------
CREATE TABLE pregunta (
  numero  TINYINT      NOT NULL,
  texto   VARCHAR(200) NOT NULL,
  CONSTRAINT pk_pregunta PRIMARY KEY (numero),
  -- RF-09
  CONSTRAINT ck_pregunta_numero CHECK (numero BETWEEN 1 AND 12)
) ENGINE = InnoDB;

-- ---------------------------------------------------------------------
-- ASIGNACION (carga académica): grupo + materia + profesor
-- ---------------------------------------------------------------------
CREATE TABLE asignacion (
  id_asignacion  INT         NOT NULL AUTO_INCREMENT,
  clave_grupo    CHAR(7)     NOT NULL,
  clave_materia  VARCHAR(10) NOT NULL,
  clave_profesor VARCHAR(10) NOT NULL,
  CONSTRAINT pk_asignacion PRIMARY KEY (id_asignacion),
  -- RF-11: un grupo no puede tener la misma materia dos veces
  CONSTRAINT uq_asignacion_grupo_materia UNIQUE (clave_grupo, clave_materia),
  CONSTRAINT fk_asignacion_grupo FOREIGN KEY (clave_grupo)
    REFERENCES grupo (clave)
    ON UPDATE CASCADE ON DELETE RESTRICT,
  -- RF-08: una materia asignada a un grupo no se puede quitar
  CONSTRAINT fk_asignacion_materia FOREIGN KEY (clave_materia)
    REFERENCES materia (clave)
    ON UPDATE CASCADE ON DELETE RESTRICT,
  CONSTRAINT fk_asignacion_profesor FOREIGN KEY (clave_profesor)
    REFERENCES profesor (clave)
    ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE = InnoDB;

-- ---------------------------------------------------------------------
-- ENCUESTA: una hoja contestada (anónima, sin dato del alumno)
-- ---------------------------------------------------------------------
CREATE TABLE encuesta (
  id_encuesta   INT          NOT NULL AUTO_INCREMENT,
  id_asignacion INT          NOT NULL,
  fecha         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  comentario    VARCHAR(200) NULL,
  CONSTRAINT pk_encuesta PRIMARY KEY (id_encuesta),
  -- No se borra una asignación que ya tiene encuestas
  CONSTRAINT fk_encuesta_asignacion FOREIGN KEY (id_asignacion)
    REFERENCES asignacion (id_asignacion)
    ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE = InnoDB;

-- ---------------------------------------------------------------------
-- RESPUESTA: una calificación por pregunta dentro de cada encuesta
-- ---------------------------------------------------------------------
CREATE TABLE respuesta (
  id_encuesta     INT      NOT NULL,
  numero_pregunta TINYINT  NOT NULL,
  valor           TINYINT  NOT NULL,
  -- La clave compuesta impide contestar dos veces la misma pregunta
  CONSTRAINT pk_respuesta PRIMARY KEY (id_encuesta, numero_pregunta),
  CONSTRAINT fk_respuesta_encuesta FOREIGN KEY (id_encuesta)
    REFERENCES encuesta (id_encuesta)
    ON UPDATE CASCADE ON DELETE CASCADE,
  CONSTRAINT fk_respuesta_pregunta FOREIGN KEY (numero_pregunta)
    REFERENCES pregunta (numero)
    ON UPDATE CASCADE ON DELETE RESTRICT,
  -- RF-12: calificación de 1 a 5
  CONSTRAINT ck_respuesta_valor CHECK (valor BETWEEN 1 AND 5)
) ENGINE = InnoDB;

-- ---------------------------------------------------------------------
-- VISTAS PARA RESULTADOS (RF-13)
-- ---------------------------------------------------------------------

-- Promedio por pregunta de cada asignación
CREATE VIEW v_promedio_pregunta AS
SELECT a.id_asignacion,
       r.numero_pregunta,
       p.texto,
       ROUND(AVG(r.valor), 2) AS promedio,
       COUNT(*)               AS respuestas
FROM asignacion a
JOIN encuesta  e ON e.id_asignacion  = a.id_asignacion
JOIN respuesta r ON r.id_encuesta    = e.id_encuesta
JOIN pregunta  p ON p.numero         = r.numero_pregunta
GROUP BY a.id_asignacion, r.numero_pregunta, p.texto;

-- Resumen por asignación: número de encuestas y promedio general
CREATE VIEW v_resumen_asignacion AS
SELECT a.id_asignacion,
       a.clave_grupo,
       m.clave  AS clave_materia,
       m.nombre AS materia,
       CONCAT(pr.nombre, ' ', pr.ap_paterno, ' ', pr.ap_materno) AS profesor,
       COUNT(DISTINCT e.id_encuesta) AS encuestas,
       ROUND(AVG(r.valor), 2)        AS promedio_general
FROM asignacion a
JOIN materia  m  ON m.clave  = a.clave_materia
JOIN profesor pr ON pr.clave = a.clave_profesor
LEFT JOIN encuesta  e ON e.id_asignacion = a.id_asignacion
LEFT JOIN respuesta r ON r.id_encuesta   = e.id_encuesta
GROUP BY a.id_asignacion, a.clave_grupo, m.clave, m.nombre,
         pr.nombre, pr.ap_paterno, pr.ap_materno;

-- ---------------------------------------------------------------------
-- DATOS INICIALES: las 11 carreras que usan las pantallas de grupos y profesores
-- ---------------------------------------------------------------------
INSERT INTO carrera (nombre) VALUES
  ('Ing. en Tecnologías de la Información e Innovación Digital'),
  ('Ing. Mecatrónica'),
  ('Negocios y Mercadotecnia'),
  ('Diseño Digital y Producción Audiovisual'),
  ('Gestión y Desarrollo Turístico'),
  ('Ing. en Energía y Desarrollo Sostenible'),
  ('Ing. Industrial'),
  ('Administración'),
  ('Contaduría'),
  ('Transversales'),
  ('Lengua Extranjera/Idiomas');
