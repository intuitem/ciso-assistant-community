---
title: Política de respuesta ante incidentes
description: Procedimientos para la detección, respuesta y recuperación ante incidentes de seguridad, incluyendo clasificación, manejo inicial y guías de manejo por tipo de incidente
---

# Política de respuesta ante incidentes

## 1. Objetivo

Esta política establece el marco para identificar, gestionar y resolver incidentes de seguridad de la información. Garantiza un enfoque coherente y eficaz para el tratamiento de incidentes, minimizando su impacto y facilitando una recuperación rápida, conforme a ISO/IEC 27001:2022, NIST CSF y CIS Critical Controls.

## 2. Alcance

Esta política abarca todos los incidentes de seguridad de la información que afecten a los sistemas, datos, personal u operaciones de la organización, incluyendo, entre otros:

- Acceso no autorizado a sistemas o datos
- Infecciones por software malicioso (malware)
- Filtraciones o pérdida de datos
- Ataques de denegación de servicio (DoS/DDoS)
- Ataques de ingeniería social
- Fallos en la seguridad física que afecten a los activos de información
- Pérdida de dispositivos o medios móviles

## 3. Roles y Responsabilidades

### 3.1 Equipo de Respuesta a Incidentes de Seguridad (CIRT / CSIRT)
- Liderar la investigación y la coordinación ante incidentes.
- Tomar decisiones sobre la contención y la erradicación.
- Elaborar informes sobre incidentes y recomendaciones.
- Definir la estructura organizacional, el flujo de información y los roles y responsabilidades del equipo (Encargado de seguridad, Responsable de Monitoreo - Infraestructura, Especialistas de Tecnología, Empleados).

### 3.2 Encargado de seguridad
- Supervisar la respuesta ante incidentes y coordinar con las áreas involucradas.
- Autorizar comunicaciones externas y con el regulador cuando sea necesario.

### 3.3 Responsable de Monitoreo - Infraestructura
- Monitorear sistemas y redes en busca de indicadores de compromiso.
- Analizar alertas para determinar el alcance y la gravedad.

### 3.4 Todos los empleados
- Informar de inmediato sobre cualquier incidente sospechoso.
- Colaborar en las investigaciones de incidentes.
- Seguir las instrucciones del equipo de respuesta ante incidentes.

### 3.5 Dirección
- Proporcionar recursos y apoyo para la respuesta ante incidentes.
- Tomar decisiones empresariales relacionadas con el impacto del incidente.
- Aprobar las comunicaciones dirigidas a partes externas.

## 4. Clasificación de incidentes

### 4.1 Niveles de gravedad

| Nivel | Descripción | Ejemplos |
|-------|-------------|----------|
| Crítico | Impacto significativo en las operaciones comerciales o en los datos | Filtración de datos, ransomware, interrupción total del sistema |
| Alto | Impacto importante que requiere atención inmediata | Acceso no autorizado a datos confidenciales, interrupción parcial |
| Medio | Impacto moderado con alcance limitado | Malware en un único sistema, incumplimiento de políticas |
| Bajo | Impacto menor, sin pérdida de datos | Intento de intrusión fallido, desviación menor de las políticas |

### 4.2 Definición y declaración de incidentes
- Un incidente de seguridad es todo evento o suceso que afecte la confidencialidad, integridad y disponibilidad de la información o sistema.
- Cualquier usuario que sospeche un incidente debe declararlo de inmediato al equipo de seguridad.

## 5. Fases de respuesta ante incidentes

### 5.1 Preparación (Prevención)
- Mantener un equipo de respuesta ante incidentes con roles y responsabilidades definidos.
- Asegurar que los miembros del equipo estén capacitados y realizar ejercicios periódicos.
- Mantener listas de contacto y procedimientos de escalada actualizados.
- Implementar y mantener herramientas de detección y monitoreo.

### 5.2 Detección y análisis
- Monitorear sistemas y redes en busca de indicadores de compromiso.
- Analizar alertas para determinar el alcance y la gravedad.
- Documentar los hallazgos iniciales y clasificar el incidente.
- Notificar a las partes interesadas pertinentes según la gravedad.

### 5.3 Contención, erradicación y recuperación
- Implementar medidas de contención a corto plazo para limitar los daños inmediatos.
- Preservar evidencias para el análisis forense.
- Implementar medidas de contención a largo plazo según sea necesario.
- Identificar y eliminar la causa raíz.
- Eliminar el malware, los accesos no autorizados u otras amenazas.
- Aplicar parches a las vulnerabilidades que fueron explotadas.
- Verificar que la amenaza haya sido eliminada por completo.
- Restaurar los sistemas afectados a partir de copias de seguridad limpias.
- Verificar la integridad de los sistemas antes de devolverlos a producción.
- Monitorear los sistemas restaurados en busca de signos de problemas recurrentes.

### 5.4 Comunicación a todas las partes interesadas
- La comunicación con todas las partes interesadas, con los miembros de la organización y con el regulador debe coordinarse a través de portavoces autorizados.
- Se deben mantener y actualizar periódicamente las plantillas de comunicación.

### 5.5 Revisión posterior al incidente
- Realizar una revisión posterior al incidente en un plazo de 5 días hábiles.
- Documentar las lecciones aprendidas y las recomendaciones.
- Actualizar políticas, procedimientos y controles según sea necesario.
- Compartir los hallazgos relevantes con los equipos correspondientes.

## 6. Guías de manejo de incidentes

### 6.1 Manejo inicial de un incidente
- Registrar el incidente, asignar un identificador único y clasificar su gravedad.
- Asignar al equipo de respuesta correspondiente.
- Iniciar la cadena de custodia de la evidencia.

### 6.2 Manejo de incidentes de denegación de servicio (DoS) o denegación de servicio distribuida (DDoS)
- Identificar el origen del tráfico malicioso.
- Aplicar filtros de tráfico y reglas de firewall para mitigar el ataque.
- Coordinar con el proveedor de servicios de Internet (ISP) si es necesario.

### 6.3 Manejo de incidentes de pérdida de dispositivos o medios móviles
- Revocar el acceso del dispositivo perdido o robado de inmediato.
- Borrar de forma remota los datos del dispositivo si es posible.
- Registrar el incidente y evaluar la exposición de datos.

### 6.4 Manejo de incidentes de códigos maliciosos
- Aislar el sistema infectado de la red de inmediato.
- Realizar análisis forense y erradicación del malware.
- Restaurar desde copias de seguridad limpias.

### 6.5 Manejo de incidentes de acceso no autorizado a los datos y sistemas
- Revocar los accesos comprometidos de inmediato.
- Investigar el alcance del acceso no autorizado.
- Notificar a los afectados y a las autoridades reguladoras conforme a los plazos legales.

## 7. Requisitos de notificación

- Todos los incidentes sospechosos deben notificarse al equipo de seguridad de inmediato.
- Los incidentes de gravedad crítica o alta deben notificarse a la alta dirección en un plazo de 4 horas.
- Las notificaciones a los organismos reguladores deben realizarse dentro de los plazos exigidos por la ley.
- Las personas afectadas deben ser notificadas conforme a lo estipulado por la ley.
- Cuando se trate de datos de tarjetas de pago, se debe notificar a las marcas de pago y a los adquirentes dentro de los plazos que estos establezcan.

## 8. Gestión de pruebas

- Las pruebas deben recopilarse y preservarse siguiendo las mejores prácticas forenses.
- Se debe mantener y documentar la cadena de custodia.
- Las pruebas deben almacenarse de forma segura y conservarse conforme a los requisitos legales.

## 9. Cumplimiento y Sanciones

- El incumplimiento de esta política puede dar lugar a medidas disciplinarias, que pueden incluir la rescisión del contrato laboral.
- Las actividades delictivas serán remitidas a las autoridades encargadas de hacer cumplir la ley.

## 10. Revisión de la política

- Esta política debe revisarse al menos una vez al año y tras cada incidente de seguridad importante.
- El plan de respuesta ante incidentes debe ponerse a prueba mediante ejercicios de simulación (tabletop exercises) al menos dos veces al año.
- Cuando la organización opere sistemas de carga de claves criptográficas, el plan de respuesta ante incidentes de dichos sistemas debe revisarse conforme a los requisitos de PCI PIN Security.
