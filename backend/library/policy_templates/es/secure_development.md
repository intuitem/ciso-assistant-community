---
title: Política del ciclo de vida de desarrollo seguro
description: Requisitos de seguridad para el desarrollo, pruebas y despliegue de software, incluyendo estándares de codificación segura, revisión de pares, modelado de amenazas y gestión de información crítica
---

# Política del ciclo de vida de desarrollo seguro

## 1. Objetivo

Esta política define los requisitos de seguridad que deben integrarse a lo largo del ciclo de vida de desarrollo de software en [Nombre de la organización], garantizando que las aplicaciones y los sistemas se diseñen, desarrollen, prueben y desplieguen de manera segura. Debe utilizarse tanto a nivel de desarrollo interno como por desarrolladores externos, y tiene como objetivo principal delinear las pautas de desarrollo seguro para crear aplicaciones que alcancen los requisitos de seguridad necesarios y eviten su uso indebido, cumpliendo con los requisitos de PCI-DSS cuando corresponda.

## 2. Alcance

Esta política se aplica a todas las actividades de desarrollo de software en [Nombre de la organización], incluyendo el desarrollo interno, el desarrollo subcontratado, la personalización de software comercial y las contribuciones a proyectos de código abierto.

## 3. Roles y Responsabilidades

### 3.1 Equipos de desarrollo
- Deben seguir estándares de programación segura, realizar revisiones de código y subsanar vulnerabilidades.
- No deben tener acceso directo de escritura a los sistemas de producción.
- El personal que realice las pruebas del código no podrá ser el mismo que lo diseñó y codificó.

### 3.2 Equipo de seguridad de TI
- Debe definir los requisitos de seguridad, proporcionar orientación, realizar evaluaciones de seguridad y gestionar las herramientas de pruebas de seguridad.

### 3.3 Gestores de proyectos
- Deben garantizar que las actividades relacionadas con la seguridad se incluyan en los planes y cronogramas de los proyectos.

### 3.4 Equipo de control de calidad (QA)
- Debe ejecutar casos de prueba de seguridad y validar la subsanación de los problemas detectados.
- Debe realizar pruebas de seguridad funcionales antes de la puesta en producción.

## 4. Metodología de desarrollo

### 4.1 Estándares de codificación
- Todo desarrollo debe seguir directrices reconocidas de codificación segura (por ejemplo, OWASP Top 10, SANS Top 25).
- Se debe aplicar la validación de entradas a todos los datos proporcionados por el usuario.
- Se deben utilizar consultas parametrizadas para prevenir la inyección SQL.
- Se debe aplicar la codificación de salidas (output encoding) adecuada al contexto en todo contenido que se muestre al usuario, para prevenir ataques como el cross-site scripting (XSS).
- Los datos sensibles (credenciales, claves, tokens) nunca deben estar integrados directamente en el código fuente (hardcoded).

### 4.2 Principios de diseño seguro
- **Menor privilegio**: los componentes deben operar con el mínimo nivel de privilegios necesario.
- **Economía y simplificación de mecanismos**: el diseño debe ser lo más simple posible para reducir la superficie de ataque.
- **Configuraciones por defecto seguras**: los sistemas deben enviarse con configuraciones seguras por defecto.
- **Diseño abierto**: la seguridad no debe depender del secreto del diseño (principio de Kerckhoffs).
- **Mantenga la seguridad simple**: los mecanismos de seguridad deben ser simples y fáciles de entender.
- **Manejo de errores**: los errores no deben revelar información sensible; deben manejarse de forma segura y registrarse para auditoría.
- **Modelado de amenazas**: debe realizarse para las aplicaciones que manejen datos sensibles o estén expuestas a redes externas.

### 4.3 Control de código fuente
- El acceso a los repositorios de código fuente debe estar controlado mediante permisos basados en roles.
- Se deben aplicar reglas de protección de ramas (branch protection) en las ramas principales (main) y en las ramas de lanzamiento (release).
- El acceso a los repositorios debe revisarse periódicamente; asimismo, se debe revocar el acceso al personal que haya dejado la organización.

### 4.4 Revisiones de pares
- Todos los cambios en el código deben someterse a una revisión por pares antes de integrarse en las ramas principales.
- Se deben realizar revisiones centradas en la seguridad para aquellos cambios que afecten a la autenticación, la autorización, el manejo de datos y la criptografía.

### 4.5 Revisión de codificación segura
- Se deben integrar herramientas de análisis estático automatizado en el flujo de trabajo (pipeline) de desarrollo.
- Se debe realizar revisión de codificación segura para aplicaciones que manejen datos sensibles.

### 4.6 Manejo de información crítica en el desarrollo
- Los entornos de prueba no deben contener datos de producción, a menos que hayan sido anonimizados o enmascarados.
- Se deben gestionar de forma segura las variables de datos críticos en el área de desarrollo.
- Antes de la liberación de parches de seguridad, se debe seguir un proceso de creación y distribución seguro.

### 4.7 Tendencias y capacitación a los desarrolladores
- Se debe capacitar periódicamente a los desarrolladores en amenazas emergentes y técnicas de desarrollo seguro.
- Se deben monitorear tendencias de vulnerabilidades y aplicar las lecciones aprendidas.

## 5. Fuentes de vulnerabilidades

Se deben considerar y mitigar las siguientes fuentes de vulnerabilidades:

- Desbordamientos de búfer y falta de comprobaciones de sintaxis.
- Inyecciones SQL.
- Gestión defectuosa de autenticación.
- Defectuosa configuración de seguridad.
- Almacenamiento criptográfico inseguro.
- Referencias inseguras a objetos.
- Datos de entrada no validados.
- Falta de borrado seguro de los datos sensibles almacenados en las bases de datos.
- Características convenientes pero peligrosas del diseño del software.
- Invocaciones no controladas.
- Fallas en el software base.

## 6. Pruebas de seguridad

### 6.1 Pruebas de seguridad automatizadas
- Se deben integrar pruebas de seguridad automatizadas (SAST, DAST) en el flujo de trabajo de CI/CD.

### 6.2 Pruebas manuales y funcionales
- Se deben realizar pruebas de seguridad manuales en aplicaciones de alto riesgo antes de los lanzamientos importantes.
- Se deben realizar pruebas de seguridad funcionales antes de la puesta en producción.

### 6.3 Entornos de prueba
- Los entornos de prueba no deben contener datos de producción, a menos que hayan sido anonimizados o enmascarados.
- Los entornos de prueba deben estar aislados de los sistemas de producción.

### 6.4 Clasificación del impacto de vulnerabilidades detectadas
- Las vulnerabilidades detectadas deben clasificarse por su impacto y gestionarse a través del proceso estándar de remediación.

## 7. Seguridad en la implementación

- Las implementaciones en el entorno de producción deben seguir el proceso de gestión de cambios establecido.
- Los flujos de trabajo de implementación automatizados deben incluir controles de seguridad (verificación de que las pruebas han sido superadas y que no existen vulnerabilidades críticas).
- Se deben definir y probar procedimientos de reversión (rollback) para todas las implementaciones en producción.

## 8. Separación de entornos

- Los entornos de desarrollo, pruebas, preproducción (staging) y producción deben estar separados, ya sea lógica o físicamente.
- El acceso a los entornos de producción debe estar restringido y sujeto a auditoría.

## 9. Cumplimiento

- El incumplimiento de esta política puede conllevar el bloqueo de la implementación de código.
- La reincidencia en el incumplimiento puede dar lugar a medidas disciplinarias.
- Las correcciones exigidas por PCI-DSS deben aplicarse cuando corresponda.

## 10. Revisión de la política

- Esta política debe revisarse al menos una vez al año, o bien cuando se produzcan cambios significativos en las prácticas de desarrollo, en la pila tecnológica o en los requisitos normativos.
