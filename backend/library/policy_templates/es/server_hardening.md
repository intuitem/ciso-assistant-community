---
title: Política de Hardening de Equipos y Servidores
description: Línea base de estándares de seguridad para la configuración y protección de equipos, servidores y endpoints de la organización
---

# Política de Hardening de Equipos y Servidores

## 1. Objetivo

Esta política establece la línea base de estándares de seguridad para todos los equipos, servidores, estaciones de trabajo y endpoints propiedad de, u operados por, [Nombre de la organización]. Su propósito es minimizar accesos no autorizados, prevenir pérdidas, daños y compromiso de los activos de información, garantizando la continuidad de las actividades del negocio, conforme a ISO/IEC 27001:2022, NIST CSF y CIS Critical Controls.

## 2. Alcance

Esta política se aplica a:

- Todos los servidores, estaciones de trabajo, portátiles, dispositivos móviles y equipos de red de propiedad de, o gestionados por, [Nombre de la organización], incluidos entornos cloud, híbridos y on-premise.
- Los sistemas operativos, aplicaciones y servicios instalados en dichos equipos.
- Todo el personal que administre, opere o utilice los equipos y servidores de la organización.

## 3. Roles y Responsabilidades

### 3.1 Responsable de Seguridad de la Información (CISO / ISO)
- Definir y mantener los estándares de hardening y línea base de seguridad de equipos y servidores.
- Aprobar las configuraciones de seguridad y las excepciones documentadas.
- Revisar anualmente la política y los informes de conformidad.

### 3.2 Equipo de Operaciones e Infraestructura (IT Operations)
- Implementar y mantener los estándares de hardening en todos los equipos y servidores bajo su administración.
- Aplicar parches de seguridad y actualizaciones conforme a la política de gestión de vulnerabilidades y parches.
- Monitorear el estado de seguridad de los equipos y reportar desviaciones.

### 3.3 Administradores de Sistemas
- Configurar los equipos y servidores conforme a la línea base de seguridad aprobada.
- No deshabilitar controles de seguridad (antivirus, firewall, auditoría) sin autorización documentada.
- Mantener un inventario actualizado de hardware, software y versiones instaladas.

### 3.4 Todos los usuarios
- Utilizar los equipos conforme a la política de uso aceptable.
- No instalar software no autorizado en equipos corporativos.
- Reportar cualquier anomalía o incidente de seguridad en los equipos asignados.

## 4. Directrices y Normas Específicas

### 4.1 Propiedad y responsabilidades de los equipos

- Cada equipo de la organización debe tener un propietario (custodio) asignado y documentado responsable de su cuidado y uso adecuado.
- Los equipos deben identificarse con un nombre único y estar incluidos en el inventario de activos de la organización.
- Los equipos que salgan de las instalaciones deben estar protegidos contra robo y acceso no autorizado, y contar con cifrado de disco completo cuando sean portátiles.

### 4.2 Línea base de configuración general

- Todos los equipos deben configurarse conforme a la guía de configuración general aprobada por la organización, basada en estándares reconocidos (CIS Benchmarks, guías del fabricante).
- Se deben desactivar o eliminar servicios, puertos y aplicaciones innecesarios que no sean requeridos para la función del equipo.
- Las cuentas predeterminadas (default accounts) deben deshabilitarse o, si se conservan, tener su contraseña cambiada inmediatamente tras la instalación. Renombrarlas es una medida adicional que no sustituye a las anteriores.
- Los equipos deben contar con contraseñas de administrador locales seguras y únicas, gestionadas mediante una solución de gestión de contraseñas privilegiadas cuando sea posible.

### 4.3 Suministro eléctrico y protección física de equipos

- Los equipos críticos (servidores, equipos de red) deben alojarse en entornos controlados con niveles adecuados de temperatura y humedad.
- Se deben utilizar sistemas de alimentación ininterrumpida (SAI/UPS) para proteger los sistemas críticos frente a fallos del suministro eléctrico.
- El cableado eléctrico y de telecomunicaciones debe protegerse contra interceptación y daños.
- Los equipos críticos deben contar con mantenimiento preventivo conforme a las especificaciones del fabricante.

### 4.4 Monitoreo de equipos

- Todos los equipos deben enviar sus eventos de seguridad y operativos a la plataforma centralizada de monitoreo y logs (SIEM).
- Se debe monitorear el uso de recursos, la disponibilidad y los eventos de seguridad de los equipos críticos de forma continua.
- Las alertas generadas deben tratarse conforme al procedimiento de monitoreo de alertas y acciones de la organización.

### 4.5 Conformidad y excepciones

- Cualquier equipo que no cumpla con la línea base de seguridad debe ser clasificado como no conforme y corregido en el menor tiempo posible.
- Las excepciones a los estándares de hardening deben ser aprobadas por escrito por el Responsable de Seguridad de la Información, documentadas con justificación empresarial, evaluación de riesgos y controles compensatorios, y revisadas al menos trimestralmente.
- Está prohibido desactivar, modificar o eludir los controles de seguridad instalados en los equipos sin autorización documentada.

### 4.6 Eliminación segura de equipos

- Los equipos que contengan soportes de almacenamiento deben borrarse de forma segura o destruirse antes de su eliminación o reutilización.
- La eliminación de equipos que contengan información sensible debe documentarse mediante certificados de destrucción.
- Los equipos retirados de servicio deben tener sus credenciales y accesos revocados de inmediato.

### 4.7 Equipos fuera de las instalaciones y dispositivos móviles

- Los equipos utilizados fuera de las instalaciones deben protegerse contra robos y accesos no autorizados.
- Los portátiles y dispositivos móviles deben utilizar cifrado de disco completo y autenticación fuerte.
- Los equipos no deben dejarse sin supervisión en lugares públicos o no seguros.
- Los dispositivos móviles corporativos deben estar inscritos en el programa de gestión de dispositivos móviles (MDM) de la organización.

## 5. Cumplimiento y Sanciones

- El incumplimiento de esta política podrá dar lugar a medidas disciplinarias, que pueden incluir restricción de acceso a los sistemas y, en último término, la rescisión del contrato laboral.
- Las actividades delictivas relacionadas con el acceso no autorizado a equipos o servidores serán remitidas a las autoridades encargadas de hacer cumplir la ley.
- La organización realizará auditorías periódicas para verificar el cumplimiento de los estándares de hardening, alineados con ISO/IEC 27001:2022, NIST CSF, CIS Controls y PCI-DSS cuando corresponda.

## 6. Revisión y Mantenimiento

- Esta política se revisará al menos una vez al año, o ante cambios significativos en la infraestructura, el entorno de amenazas o los requisitos normativos.
- Los estándares de hardening serán actualizados conforme a nuevas versiones de los sistemas operativos, aplicaciones y mejores prácticas de la industria.
- Cualquier modificación a esta política debe ser aprobada por el Responsable de Seguridad de la Información y la alta dirección.
