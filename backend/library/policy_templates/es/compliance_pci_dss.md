---
title: Política de Gestión y Cumplimiento PCI-DSS
description: Marco integral para la protección de datos de titulares de tarjetas de pago y el cumplimiento del estándar PCI-DSS en el entorno de transacciones con tarjetas
---

# Política de Gestión y Cumplimiento PCI-DSS

## 1. Objetivo

Esta política establece el marco para asegurar la protección de los datos de titulares de tarjetas de pago y garantizar el cumplimiento del estándar PCI-DSS (Payment Card Industry Data Security Standard) en el entorno de transacciones con tarjetas de [Nombre de la organización]. Su objetivo es promover una cultura de ciberseguridad, sensibilizar al personal sobre la importancia del cumplimiento normativo y proteger la información confidencial del cliente, conforme a ISO/IEC 27001:2022, NIST CSF y los requisitos del PCI Security Standards Council.

## 2. Alcance

Esta política se aplica a:

- Todos los sistemas, aplicaciones, procesos y personas que procesen, almacenen o transmitan datos de titulares de tarjetas de pago (PAN, datos de autenticación sensible, código de verificación, etc.) dentro de [Nombre de la organización].
- El entorno de datos del titular de la tarjeta (CDE, Cardholder Data Environment) y todos los sistemas conectados o que puedan impactar la seguridad del CDE.
- Todo el personal, contratistas y terceros involucrados en el procesamiento de transacciones con tarjetas de pago.
- Entornos cloud, híbridos y on-premise que alberguen o interactúen con datos de tarjetas de pago.

## 3. Roles y Responsabilidades

### 3.1 Alta Dirección
- Aprobar y promover la política de cumplimiento PCI-DSS.
- Asignar los recursos necesarios para lograr y mantener el cumplimiento del estándar.
- Revisar periódicamente el estado de cumplimiento y los riesgos asociados al entorno de tarjetas de pago.

### 3.2 Responsable de Seguridad de la Información (CISO / ISO)
- Definir y mantener los controles de seguridad requeridos por PCI-DSS.
- Coordinar la evaluación anual de cumplimiento y la interacción con el Qualified Security Assessor (QSA) cuando sea requerido.
- Supervisar la implementación de acciones correctivas derivadas de auditorías y evaluaciones de vulnerabilidades.

### 3.3 Equipo de Seguridad de TI y Operaciones
- Implementar y mantener los controles técnicos de PCI-DSS (firewalls, cifrado, control de accesos, monitoreo, registro de eventos).
- Realizar escaneos de vulnerabilidades internas y externas con la frecuencia exigida por el estándar.
- Gestionar la respuesta ante incidentes de seguridad que afecten datos de titulares de tarjetas.

### 3.4 Área Legal y Cumplimiento Normativo
- Revisar los contratos con proveedores y terceros que manejen datos de tarjetas de pago, asegurando cláusulas de seguridad y cumplimiento PCI-DSS.
- Gestionar las notificaciones regulatorias y a los titulares de tarjetas en caso de brecha de seguridad de datos de pago.

### 3.5 Todos los usuarios que manejen datos de tarjetas
- Almacenar la menor cantidad posible de datos de titulares de tarjetas, solo lo requerido para fines comerciales, legales o reglamentarios.
- Nunca almacenar datos de autenticación sensible (datos de la banda magnética, código CVV, datos del PIN) tras la autorización de la transacción.
- Reportar de inmediato cualquier incidente o sospecha de compromiso de datos de tarjetas.

## 4. Directrices y Normas Específicas

### 4.1 Protección de datos de titulares de tarjetas

- Se debe almacenar la menor cantidad posible de datos de titulares de tarjetas, y solo el tiempo necesario para fines comerciales, legales o reglamentarios, documentado en una política de retención y disposición de datos.
- Los datos de autenticación sensible (código CVV/CVC, datos de la banda magnética o chip, datos del PIN) nunca deben almacenarse después de la autorización de la transacción, incluso si están cifrados.
- El PAN (número de tarjeta) debe estar cifrado cuando se transmita a través de redes públicas o abiertas, utilizando criptografía fuerte (TLS 1.2 o superior).
- Los datos de titulares de tarjetas almacenados deben protegerse mediante cifrado, truncamiento o hash criptográfico con clave cuando el hash se utilice para volver ilegible el PAN.
- El enmascaramiento del PAN solo se aplica como control de visualización para ocultar dígitos en pantallas e informes; el PAN completo almacenado debe permanecer ilegible mediante cifrado, truncamiento o hash criptográfico con clave.

### 4.2 Gestión de vulnerabilidades y parches

- Se deben instalar parches de seguridad críticos dentro de los plazos definidos por la política de gestión de vulnerabilidades y parches (máximo 30 días para parches críticos relacionados con el CDE).
- Se deben realizar escaneos de vulnerabilidades externos al menos trimestralmente, y escaneos internos con la frecuencia definida por el estándar y la política de la organización.
- Las vulnerabilidades identificadas deben remediarse según su gravedad, y los hallazgos críticos deben bloquear cambios en producción hasta su resolución.

### 4.3 Control de acceso y autenticación

- El acceso a los datos de titulares de tarjetas debe restringirse según el principio de mínimo privilegio y necesidad de conocer.
- Se debe implementar autenticación multifactor (MFA) para todo acceso al CDE, incluido el de usuarios no privilegiados desde la red interna, así como para todo acceso remoto y todo acceso privilegiado (administrativo) a sistemas que manejen datos de tarjetas. Las excepciones previstas expresamente en el requisito 8.4.2 de PCI DSS solo se admiten para accesos no administrativos al CDE.
- Cada usuario debe contar con un identificador único; están prohibidas las cuentas compartidas o genéricas para acceso al CDE.
- Los derechos de acceso deben revisarse al menos cada seis meses para usuarios con acceso al CDE.

### 4.4 Monitoreo y registro de eventos (logs)

- Se deben implementar registros de auditoría (logs) para todo acceso a los datos de titulares de tarjetas y para todas las actividades de administración de sistemas en el CDE.
- Los logs deben incluir la identidad del usuario, el tipo de evento, la fecha y hora (sincronizada por NTP), el origen y el resultado del evento.
- Los registros de auditoría deben conservarse al menos un año, con al menos tres meses disponibles para análisis inmediato.
- Los logs deben protegerse contra modificación, eliminación o acceso no autorizado.

### 4.5 Pruebas de seguridad de aplicaciones

- Se deben realizar pruebas de seguridad en el desarrollo de aplicaciones que manejen datos de tarjetas (revisión de código, pruebas estáticas y dinámicas).
- Se deben realizar pruebas de penetración al menos una vez al año y después de cambios significativos en la infraestructura del CDE.
- Las aplicaciones que procesen pagos deben seguir estándares de codificación segura (OWASP Top 10, PCI-DSS Req. 6).

### 4.6 Gestión de proveedores y terceros

- Todos los proveedores de servicios que procesen, almacenen o transmitan datos de tarjetas de pago en nombre de la organización deben cumplir con PCI-DSS y demostrarlo mediante Attestation of Compliance (AOC) vigente.
- Los contratos con proveedores deben incluir obligaciones de seguridad, notificación de incidentes, derecho a auditoría y requisitos de devolución o destrucción de datos al finalizar la relación.

### 4.7 Plan de respuesta ante incidentes

- Se debe mantener un plan de respuesta ante incidentes que incluya procedimientos específicos para brechas de seguridad de datos de titulares de tarjetas.
- Los incidentes de seguridad que afecten datos de tarjetas deben notificarse a las marcas de pago y a los adquirentes dentro de los plazos establecidos por estos y por la normativa aplicable.

### 4.8 Evaluación y reporte de cumplimiento

- La organización debe completar el cuestionario de autoevaluación (SAQ) o la evaluación en sitio (ROC) correspondiente, según el nivel de comerciante o proveedor de servicios.
- Se debe mantener un Attestation of Compliance (AOC) vigente y actualizado anualmente.
- Los informes de estado de cumplimiento PCI-DSS deben presentarse a la alta dirección al menos anualmente.

## 5. Cumplimiento y Sanciones

- El incumplimiento de esta política y de los requisitos PCI-DSS podrá derivar en medidas disciplinarias, restricción de acceso a sistemas que manejen datos de tarjetas y, en casos graves, rescisión del contrato laboral.
- El incumplimiento de PCI-DSS puede exponer a la organización a multas, sanciones de las marcas de pago, restricciones para procesar tarjetas y responsabilidad legal.
- Las actividades ilícitas relacionadas con el robo o fraude de datos de tarjetas de pago serán remitidas a las autoridades competentes.

## 6. Revisión y Mantenimiento

- Esta política se revisará al menos una vez al año, o ante cambios en el estándar PCI-DSS, en la infraestructura del CDE o en los requisitos normativos aplicables.
- El estado de cumplimiento PCI-DSS se evaluará periódicamente mediante auditorías internas y evaluaciones de terceros cuando sea necesario.
- Cualquier modificación a esta política debe ser aprobada por el Responsable de Seguridad de la Información y la alta dirección.
