---
titulo: Política de clasificación de datos
descripción: Marco para la clasificación y el tratamiento de los datos de la organización en función de su sensibilidad, confidencialidad, integridad y disponibilidad
---

# Política de clasificación de datos

## 1. Objetivo

Esta política establece un marco para clasificar los datos de la organización en función de su sensibilidad, valor y criticidad, garantizando que la privacidad, confidencialidad, integridad y disponibilidad de la información se mantengan a lo largo de todo su ciclo de vida. Una clasificación adecuada asegura que los datos reciban el nivel de protección necesario y cumplan con los marcos normativos aplicables (ISO/IEC 27001:2022, NIST CSF, CIS Controls y obligaciones de protección de datos personales, incluida la Ley de Habeas Data cuando corresponda).

## 2. Alcance

Esta política se aplica a toda la información creada, recibida, almacenada, procesada, transmitida, entregada y descartada por la organización, independientemente de su formato (digital o físico) o de su ubicación de almacenamiento. Incluye:

- Toda la información relativa a las actividades del negocio, independientemente de su estado y naturaleza, que se encuentre almacenada, en procesamiento o en tránsito en activos de la empresa, de terceros, o no pertenecientes a la empresa pero sí a sus empleados, colaboradores y asociados permanentes o eventuales.
- Todos los empleados, contratistas, consultores, temporarios, empresas de servicios y terceros que accedan o manejen información de la organización.
- Los entornos cloud, híbridos y on-premise donde se procese o almacene información de la organización.

## 3. Roles y Responsabilidades

### 3.1 Dueño de Datos (Data Owner)
- Es responsable de la clasificación y la administración de la información, en especial la perteneciente al área de negocio.
- Clasifica los datos conforme a las definiciones establecidas en esta política.
- Revisa las clasificaciones periódicamente (al menos una vez al año) junto con el Responsable de Seguridad de la Información.
- Aprueba el acceso a los datos bajo su responsabilidad.
- Garantiza un tratamiento adecuado durante todo el ciclo de vida de los datos.
- Debe confirmar su adhesión a esta política y reportar cualquier violación real o presunta.

### 3.2 Custodio de los Datos (Data Custodian)
- Implementa controles técnicos adecuados al nivel de clasificación.
- Gestiona el almacenamiento, las copias de seguridad y la recuperación de los datos clasificados.
- Informa sobre cualquier acceso o tratamiento no autorizado de datos clasificados.

### 3.3 Responsable de Seguridad de la Información (CISO / ISO)
- Revisa anualmente esta política y realiza los ajustes necesarios cuando lo requiera, conjuntamente con el Dueño de Datos.
- Define los niveles de clasificación y los requisitos de manejo.
- Supervisa el cumplimiento de la política y coordina la respuesta ante incidentes de clasificación incorrecta.

### 3.4 Todos los usuarios
- Tratan los datos de acuerdo con su nivel de clasificación.
- Informan sobre cualquier sospecha de clasificación incorrecta o tratamiento inadecuado.
- Aplican las etiquetas y marcas correspondientes a los datos.
- Reportan cualquier ocurrencia o práctica que no cumpla con las pautas de seguridad.

## 4. Niveles de clasificación

### 4.1 Nivel 0 - Público
- Información destinada a su divulgación pública.
- Su divulgación no conlleva consecuencias negativas.
- Ejemplos: materiales de marketing, informes publicados, contenido de sitios web públicos.

### 4.2 Nivel 1 - Interno
- Información destinada al uso general dentro de la organización.
- Su divulgación externa conlleva un impacto menor.
- Ejemplos: anuncios internos, organigramas, procedimientos generales.

### 4.3 Nivel 2 - Confidencial
- Información empresarial sensible que requiere acceso restringido.
- Su divulgación a terceros no autorizados conlleva un impacto significativo.
- Ejemplos: datos financieros, planes de negocio, registros de empleados, contratos, datos sensibles de tarjetahabiente.

### 4.4 Nivel 3 - Secreto (Restringido)
- Información altamente sensible que requiere los controles más estrictos.
- Su divulgación conlleva un impacto grave, incluyendo daños legales, financieros o de reputación.
- Ejemplos: secretos comerciales, información de identificación personal (PII) o de salud (PHI), credenciales de autenticación, claves de cifrado.

## 5. Requisitos de tratamiento

| Requisito | Público (Nivel 0) | Interno (Nivel 1) | Confidencial (Nivel 2) | Secreto/Restringido (Nivel 3) |
|-----------|-------------------|-------------------|------------------------|-------------------------------|
| Cifrado en reposo | Opcional | Opcional | Obligatorio | Obligatorio |
| Cifrado en tránsito | Opcional | Recomendado | Obligatorio | Obligatorio |
| Control de acceso | Ninguno | Básico | Basado en roles | Según necesidad de acceso |
| Etiquetado | No requerido | Recomendado | Obligatorio | Obligatorio |
| Compartir externamente | Permitido | Con precaución | Con acuerdo de confidencialidad (NDA)/aprobación | Prohibido sin aprobación ejecutiva |
| Eliminación | Estándar | Estándar | Borrado seguro | Destrucción certificada |

## 6. Privacidad de los datos

- Los datos personales deben tratarse conforme a las obligaciones especiales según la normativa de protección de datos personales aplicable (por ejemplo, Ley de Habeas Data en Uruguay).
- Se debe minimizar la recopilación y almacenamiento de datos personales a lo estrictamente necesario para fines comerciales, legales o reglamentarios.
- Los derechos de los titulares de los datos (acceso, rectificación, supresión, oposición) deben respetarse y poder ejercerse mediante procedimientos definidos.

## 7. Confidencialidad e integridad de la información

### 7.1 Confidencialidad
- Garantizar que la información solo sea accesible para personas autorizadas.
- El acceso a la información se concede bajo el principio de "necesidad de conocer".
- Los derechos de acceso de los usuarios deben revisarse periódicamente.

### 7.2 Integridad de los datos
- Salvaguardar la exactitud e integridad de la información y de los métodos de procesamiento.
- Se deben implementar controles para detectar y prevenir modificaciones no autorizadas de los datos.

### 7.3 Integridad de archivos críticos
- Se debe implementar supervisión de la integridad de archivos críticos del sistema.
- Cualquier modificación no autorizada de archivos críticos debe generar una alerta inmediata y ser investigada.

## 8. Etiquetado y marcado

- Los datos clasificados como Confidenciales o Secretos/Restringidos deben estar claramente etiquetados con su nivel de clasificación.
- Los documentos electrónicos deben incluir su clasificación en el encabezado o pie de página.
- Los correos electrónicos que contengan datos Confidenciales o Secretos/Restringidos deben incluir su clasificación en la línea de asunto.
- Los documentos físicos deben estar marcados en cada página.

## 9. Ciclo de vida de los datos

### 9.1 Creación
- Los datos deben clasificarse en el momento de su creación.
- La clasificación predeterminada es "Interno", a menos que se determine lo contrario.

### 9.2 Almacenamiento
- Los datos deben almacenarse en ubicaciones aprobadas y adecuadas para su nivel de clasificación.
- Los datos Secretos/Restringidos no deben almacenarse en dispositivos portátiles sin cifrado.

### 9.3 Transmisión
- Los datos deben transmitirse utilizando métodos adecuados para su nivel de clasificación.
- Los datos Confidenciales y Secretos/Restringidos deben cifrarse durante su transmisión.

### 9.4 Retención
- Los datos deben conservarse de acuerdo con el calendario de retención de datos.
- La clasificación puede cambiar con el tiempo; esto debe abordarse mediante revisiones periódicas.

### 9.5 Eliminación
- Los datos deben eliminarse utilizando métodos adecuados para su nivel de clasificación.
- Los datos Secretos/Restringidos deben eliminarse mediante métodos de destrucción certificados.
- Se deben mantener registros de la eliminación de datos.

## 10. Excepciones

Las excepciones a esta política deben ser aprobadas por escrito por el Responsable de Seguridad de la Información y documentadas incluyendo:
- Justificación empresarial.
- Evaluación de riesgos.
- Controles compensatorios.
- Fecha de revisión.

## 11. Cumplimiento y Sanciones

- El incumplimiento de esta política se considera una falta seria y puede dar lugar a la aplicación de medidas disciplinarias, establecidas de acuerdo a la gravedad del caso.
- Todas las personas incluidas en el alcance de esta política deben aceptar sus términos.
- Las violaciones efectuadas por terceras partes constituyen una falta grave y pueden dar motivo a las acciones legales que correspondan.

## 12. Revisión y Mantenimiento

- Esta política debe revisarse al menos una vez al año, o bien cuando se produzcan cambios significativos en los requisitos normativos, las necesidades empresariales o el panorama de amenazas.
- Los niveles de clasificación y los requisitos de manejo deben actualizarse para reflejar dichos cambios.
- Cualquier modificación a esta política debe ser aprobada por el Responsable de Seguridad de la Información y la alta dirección.
