---
titulo: Política de gestión de vulnerabilidades y parches
descripción: Requisitos para identificar, evaluar y remediar vulnerabilidades técnicas, incluyendo escaneos internos, ASV, pruebas de penetración y parches de seguridad
---

# Política de gestión de vulnerabilidades y parches

## 1. Objetivo

Esta política define los requisitos para identificar, evaluar, priorizar y remediar vulnerabilidades técnicas en los sistemas de información y la infraestructura de [Nombre de la organización], con el objetivo de mantener la disponibilidad e integridad de los componentes tecnológicos y aplicativos críticos para la continuidad del negocio.

## 2. Alcance

Esta política se aplica a todos los sistemas, aplicaciones, dispositivos de red y componentes de infraestructura que sean propiedad de [Nombre de la organización] o que estén gestionados por ella, incluidos los servicios alojados en la nube.

Es aplicable de forma mensual a todos los componentes de hardware y aplicaciones dentro del área de negocio.

## 3. Roles y Responsabilidades

### 3.1 Equipo de seguridad de TI
- Gestiona las herramientas de escaneo, analiza los resultados, define las prioridades de subsanación y realiza el seguimiento del progreso.
- Es responsable de la aplicación de este procedimiento, así como de revisar anualmente este documento y realizar los ajustes necesarios cuando lo requiera.

### 3.2 Administradores de sistemas
- Aplican los parches y llevan a cabo las medidas de subsanación dentro de los plazos establecidos.

### 3.3 Responsables de aplicaciones
- Garantizan que se aborden las vulnerabilidades de las aplicaciones y coordinan las acciones con los equipos de desarrollo.

### 3.4 Dirección
- Revisa los informes de vulnerabilidades y aprueba las excepciones cuando sea necesario.

## 4. Identificación de vulnerabilidades

### 4.1 Escaneos internos de vulnerabilidades
- Se realizarán escaneos automatizados de vulnerabilidades en todos los sistemas expuestos a Internet, al menos una vez por semana.
- Se realizarán escaneos de la red interna al menos una vez al mes.
- Los escaneos de seguridad de aplicaciones deberán integrarse en el ciclo de vida de desarrollo.

### 4.2 Escaneo de vulnerabilidad (ASV) y pruebas de penetración
- Se realizarán pruebas de penetración externas al menos una vez al año.
- Se realizarán pruebas de penetración internas al menos una vez al año o tras realizar cambios significativos en la infraestructura.
- Se utilizarán Proveedores de Escaneo Aprobados (ASV) para la realización de escaneos de vulnerabilidades cuando lo requiera el estándar PCI-DSS.
- Los hallazgos se gestionarán a través del proceso estándar de remediación.

### 4.3 Inteligencia sobre amenazas
- Se supervisarán de forma continua las fuentes de información sobre vulnerabilidades y los avisos emitidos por proveedores, equipos de respuesta ante emergencias informáticas (CERT) y otras fuentes del sector.
- Las vulnerabilidades de día cero (zero-day) que afecten a los sistemas de la organización deberán evaluarse inmediatamente tras su divulgación.

## 5. Clasificación de la gravedad

Las vulnerabilidades se clasificarán utilizando un sistema de puntuación estándar (por ejemplo, CVSS):

| Gravedad | Puntuación CVSS | Descripción |
|----------|---------------|-------------|
| Crítica | 9.0 - 10.0 | Riesgo inmediato de explotación con un impacto grave |
| Alta | 7.0 - 8.9 | Riesgo significativo que requiere atención urgente |
| Media | 4.0 - 6.9 | Riesgo moderado que requiere una remediación planificada |
| Baja | 0.1 - 3.9 | Riesgo menor que debe abordarse durante el mantenimiento rutinario |

## 6. Requisitos de remediación

### 6.1 Plazos
- **Crítica**: Remediación en un plazo de 48 horas. Si no es posible, aplicar controles compensatorios de inmediato.
- **Alta**: Remediación en un plazo de 7 días.
- **Media**: Subsanación en un plazo de 30 días.
- **Baja**: Subsanación en un plazo de 90 días o durante el siguiente ciclo de mantenimiento.

### 6.2 Gestión de parches
- Los parches de seguridad deben probarse en un entorno ajeno a la producción antes de su implementación.
- Los parches de emergencia para vulnerabilidades críticas pueden omitir el proceso estándar de gestión de cambios, siempre que exista una justificación documentada.
- Siempre que sea posible, se debe utilizar la implementación automatizada de parches para sistemas operativos y software estándar.

### 6.3 Controles compensatorios
- Cuando no sea posible aplicar un parche de inmediato, se deben documentar e implementar controles compensatorios.
- Los controles compensatorios deben revisarse periódicamente hasta que la vulnerabilidad haya sido totalmente subsanada.

## 7. Gestión de excepciones

- Para aquellas vulnerabilidades que no puedan subsanarse dentro de los plazos establecidos, deberá existir una excepción documentada.
- Las excepciones deben incluir una evaluación de riesgos, controles compensatorios y un plan de subsanación aprobado.
- Las excepciones deben ser aprobadas por el equipo de seguridad de TI y revisadas, al menos, trimestralmente.

## 8. Elaboración de informes

- Se deben presentar informes sobre el estado de las vulnerabilidades a la dirección, al menos, mensualmente.
- Los informes deben incluir el número total de vulnerabilidades, el progreso de la subsanación, los elementos pendientes fuera de plazo y un análisis de tendencias.
- Las vulnerabilidades críticas y altas deben comunicarse de inmediato a las partes interesadas pertinentes.

## 9. Cumplimiento

- La falta de subsanación de vulnerabilidades dentro de los plazos establecidos, sin contar con una excepción aprobada, puede dar lugar a una escalada del problema y a la aplicación de medidas disciplinarias.

## 10. Revisión de la política

- Esta política debe revisarse, al menos, anualmente o ante cambios significativos en el panorama de amenazas, la infraestructura o los requisitos normativos.
