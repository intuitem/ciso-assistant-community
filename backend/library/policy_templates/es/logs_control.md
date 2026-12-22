---
title: Política de Auditoría de Sistemas y Gestión de Logs
description: Requisitos para la auditoría, registro, centralización y retención de eventos de seguridad de sistemas e infraestructura
---

# Política de Auditoría de Sistemas y Gestión de Logs

## 1. Objetivo

Esta política establece los requisitos para la auditoría, el registro, la centralización, el análisis y la retención de eventos de seguridad generados por los sistemas, aplicaciones, redes y componentes de infraestructura de [Nombre de la organización]. Su propósito es garantizar la visibilidad de las actividades de seguridad, la detección oportuna de incidentes y la disponibilidad de evidencia de auditoría conforme a ISO/IEC 27001:2022, NIST CSF y CIS Critical Controls.

## 2. Alcance

Esta política se aplica a:

- Todos los sistemas operativos, bases de datos, aplicaciones, dispositivos de red, firewalls, servidores y endpoints propiedad de, o gestionados por, [Nombre de la organización], incluidos entornos cloud, híbridos y on-premise.
- Todos los registros de auditoría (logs) de acceso, autenticación, cambios de configuración, eventos de seguridad y actividad de usuarios privilegiados.
- Todo el personal, contratistas y terceros que administren, operen o den soporte a los sistemas y la infraestructura de la organización.

## 3. Roles y Responsabilidades

### 3.1 Responsable de Seguridad de la Información (CISO / ISO)
- Definir y mantener la política de auditoría y gestión de logs.
- Aprobar los eventos a registrar, los tiempos de retención y los niveles de protección de los registros.
- Revisar los informes de auditoría y coordinar la respuesta ante hallazgos críticos.

### 3.2 Equipo de Operaciones e Infraestructura (IT Operations)
- Configurar y mantener los agentes de recolección de logs y las herramientas de centralización (SIEM, EventLog Manager, syslog centralizado).
- Garantizar la integridad, disponibilidad y sincronización horaria (NTP) de los sistemas de registro.
- Aplicar parches y actualizaciones a las herramientas de auditoría y logging.

### 3.3 Administradores de Sistemas y Bases de Datos
- Habilitar el registro de eventos de seguridad en los sistemas y aplicaciones bajo su responsabilidad.
- No deshabilitar ni alterar los controles de auditoría sin autorización documentada.
- Proteger los logs contra modificación o eliminación no autorizada.

### 3.4 Equipo de Seguridad (SOC / Seguridad de la Información)
- Monitorear de forma continua los eventos de seguridad y las alertas generadas.
- Investigar los incidentes detectados a partir del análisis de logs.
- Conservar la cadena de custodia de la evidencia digital cuando sea requerida.

### 3.5 Todos los usuarios
- Reportar cualquier anomalía o actividad sospechosa observada en los sistemas.
- No intentar eliminar, modificar u ocultar registros de auditoría propios o de terceros.

## 4. Directrices y Normas Específicas

### 4.1 Eventos a registrar

Como mínimo, los sistemas deben registrar los siguientes eventos de seguridad:

- Eventos de autenticación: inicios de sesión exitosos y fallidos, cambios de contraseña, bloqueos de cuenta, uso de cuentas privilegiadas.
- Eventos de acceso: acceso a archivos, carpetas, bases de datos y recursos sensibles; intento de acceso denegado.
- Eventos de administración: creación, modificación y eliminación de cuentas de usuario; cambios de permisos y roles; cambios de configuración de seguridad.
- Eventos de seguridad: detecciones de antivirus/antimalware, alertas de IDS/IPS, bloqueos de firewall, conexiones rechazadas, actividad de software malicioso.
- Eventos de integridad: modificación, eliminación o creación de archivos críticos del sistema y de configuración.
- Eventos de sesión: inicio y cierre de sesión, tiempo de inactividad, desconexiones forzadas, acceso remoto.

### 4.2 Recolección y centralización de logs

- Todos los sistemas y dispositivos de red deben enviar sus registros de seguridad a un servidor central de logs o plataforma SIEM aprobada.
- La recolección debe realizarse en tiempo real o con la menor latencia posible, según la criticidad del sistema.
- Los logs deben incluir timestamp sincronizado mediante protocolo NTP con fuente de hora autorizada.
- Los formatos de registro deben ser estandarizados para permitir su correlación y análisis.

### 4.3 Almacenamiento y retención de logs

- Los registros de auditoría deben almacenarse de forma protegida contra acceso no autorizado, modificación y eliminación.
- Los logs de seguridad críticos (autenticación, acceso privilegiado, eventos de seguridad, cambios de configuración) deben conservarse un mínimo de 12 meses, o el período exigido por la normativa aplicable (PCI-DSS, regulación local), el que sea mayor.
- Los logs de auditoria deben estar disponibles para análisis inmediato por un mínimo de 3 meses.
- Las copias de seguridad de los registros de auditoría deben incluirse en los procedimientos de backup y recuperación de la organización.

### 4.4 Acceso a los registros

- El acceso a los logs de auditoría está restringido al personal autorizado del equipo de seguridad, operaciones y auditoría interna.
- El acceso a los registros debe basarse en el principio de mínimo privilegio y necesidad de conocer.
- Todo acceso a los registros de auditoría debe quedar registrado (auditoría del auditor).
- Los registros de auditoría no deben ser accesibles para el personal que opera los sistemas que generan dichos registros, salvo autorización excepcional documentada.

### 4.5 Monitoreo y análisis de eventos de seguridad

- El equipo de seguridad debe revisar los eventos de seguridad de forma continua o con la frecuencia definida por la criticidad del activo (mínimo cada 2 horas para entornos críticos).
- Las alertas generadas deben clasificarse como legítimas (amenaza confirmada) o ilegítimas (falso positivo que requiere revisión), y tratarse según el procedimiento de monitoreo de alertas y acciones.
- Los eventos de gravedad crítica o alta deben escalarse al Responsable de Seguridad de la Información y a la alta dirección dentro de las 4 horas siguientes a su detección.

### 4.6 Integridad de archivos críticos

- Se debe implementar supervisión de la integridad de archivos (FIM) sobre archivos críticos del sistema, binarios de seguridad, configuraciones de firewall, servidores y bases de datos.
- Cualquier modificación no autorizada de archivos críticos debe generar una alerta inmediata y ser investigada.

### 4.7 Protección contra alteración de registros

- Los registros de auditoría deben escribirse en un medio de solo lectura o ser transmitidos a un servidor central separado para impedir su alteración local.
- Solo el equipo de seguridad autorizado puede eliminar o archivar registros cumplido el período de retención, y dicha acción debe quedar documentada.
- Está prohibido desactivar, desconfigurar o evadir los controles de auditoría y logging sin autorización escrita del Responsable de Seguridad de la Información.

## 5. Cumplimiento y Sanciones

- El incumplimiento de esta política será evaluado por el Responsable de Seguridad de la Información y podrá derivar en acciones correctivas, restricción de accesos o medidas disciplinarias conforme al reglamento interno de [Nombre de la organización], incluyendo, en casos graves, la rescisión del contrato laboral.
- Las actividades ilícitas relacionadas con la manipulación de registros de auditoría serán remitidas a las autoridades competentes.
- La organización realizará auditorías periódicas para verificar el cumplimiento de esta política y de los marcos normativos aplicables (ISO/IEC 27001:2022, NIST CSF, CIS Controls, PCI-DSS cuando corresponda).

## 6. Revisión y Mantenimiento

- Esta política se revisará al menos una vez al año, o ante cambios significativos en la infraestructura, el entorno de amenazas o los requisitos normativos.
- Los tiempos de retención, los eventos a registrar y las herramientas de auditoría serán evaluados periódicamente y ajustados según los resultados de evaluaciones de riesgo y auditorías internas o externas.
- Cualquier modificación a esta política debe ser aprobada por el Responsable de Seguridad de la Información y la alta dirección.
