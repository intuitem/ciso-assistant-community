---
titulo: Política de Criptografía y Gestión de Claves Criptográficas
descripción: Estándares de cifrado y controles del ciclo de vida de las claves criptográficas, incluidas claves de PIN, claves maestras y claves de sesión en entornos de tarjetas de pago y sistemas críticos
---

# Política de Criptografía y Gestión de Claves Criptográficas

## Tabla de contenidos

1. [Objetivo](#1-objetivo)
2. [Alcance](#2-alcance)
3. [Roles y responsabilidades](#3-roles-y-responsabilidades)
4. [Estándares de cifrado](#4-estándares-de-cifrado)
5. [Gestión del ciclo de vida de las claves](#5-gestión-del-ciclo-de-vida-de-las-claves)
6. [Gestión de certificados](#6-gestión-de-certificados)
7. [Prácticas prohibidas](#7-prácticas-prohibidas)
8. [Cumplimiento y sanciones](#8-cumplimiento-y-sanciones)
9. [Revisión y mantenimiento](#9-revisión-y-mantenimiento)

## 1. Objetivo

Esta política define los requisitos para el uso de controles criptográficos y la gestión segura del ciclo de vida completo de las claves en [Nombre de la organización]. Abarca claves maestras (MK), claves de sesión (SK), claves de cifrado de datos, claves de PIN y claves utilizadas en dispositivos de punto de interacción (POI/PED), módulos de seguridad de hardware (HSM) y sistemas de carga de claves (SKI).

Sus propósitos son:

- Proteger la **confidencialidad, integridad, disponibilidad y autenticidad** de la información y de las claves criptográficas.
- Cumplir con **ISO/IEC 27001:2022, NIST CSF, CIS Controls**.

## 2. Alcance

Esta política se aplica a:

- **Sistemas y datos:** todos los sistemas, aplicaciones y datos propiedad de [Nombre de la organización] o gestionados por ella, en reposo, en tránsito y en uso.
- **Claves:** todas las claves generadas, utilizadas, almacenadas, transmitidas o destruidas, incluidas las de cifrado, autenticación, firma digital y protección de datos de tarjetas de pago.
- **Infraestructura de claves:** HSM, dispositivos de carga de claves (SKI 9000 o equivalentes), servidores de gestión de claves, bases de datos que almacenan claves cifradas y dispositivos PED/POI (PinPad, terminales de punto de venta).
- **Personas:** todo el personal, custodios de claves, administradores de sistemas, desarrolladores y terceros que intervengan en el tratamiento de datos o en el ciclo de vida de las claves.
- **Entornos:** cloud, híbridos y on-premise donde se utilicen claves para proteger información sensible o datos de tarjetas de pago.

## 3. Roles y responsabilidades

### 3.1 Responsable de Seguridad de la Información (CISO / ISO)

- Definir y mantener esta política.
- Aprobar los estándares de cifrado, algoritmos, longitudes de clave, períodos de validez y procedimientos de generación y destrucción.
- Revisar anualmente la política y los informes de auditoría del sistema de claves.

### 3.2 Encargado de Seguridad de la Información

- Supervisar la implementación del sistema de gestión de claves y del SKI.
- Autorizar el acceso de usuarios al sistema de claves y a los HSM.
- Revisar periódicamente que no exista compromiso de claves y gestionar el proceso ante un compromiso detectado.

### 3.3 Equipo de seguridad de TI

- Definir los estándares de cifrado para su aprobación por el CISO.
- Gestionar la infraestructura de claves.
- Realizar revisiones de cumplimiento.

### 3.4 Custodios de claves (*Key Custodians*)

- Custodiar los componentes físicos y lógicos de las claves (sobres sellados, componentes de clave MFK, tarjetas de activación).
- Participar en las ceremonias de generación, carga y destrucción conforme al procedimiento establecido.
- Mantener la custodia física de los componentes en la Sala Segura cuando corresponda.

### 3.5 Administradores de sistemas e infraestructura

- Implementar y mantener el cifrado en los sistemas y la infraestructura de gestión de claves (HSM, servidores de claves, dispositivos SKI).
- Configurar el almacenamiento seguro de claves (cifrado, bóvedas de claves) y los accesos restringidos.
- Realizar copias de seguridad de los sistemas de claves y proteger los medios de respaldo.

### 3.6 Desarrolladores y equipo de producto

- Aplicar los estándares de cifrado durante el desarrollo y garantizar un manejo seguro de las claves.
- No incluir claves en el código fuente ni en repositorios de control de versiones.
- Utilizar las claves únicamente a través de las interfaces aprobadas del sistema de gestión de claves.
- Integrar las aplicaciones con el sistema de claves conforme a los estándares criptográficos aprobados.

### 3.7 Todo el personal y usuarios con acceso a claves

- Cumplir los requisitos de cifrado para el tratamiento de datos y el uso de dispositivos.
- Utilizar las claves exclusivamente para los fines autorizados.
- No divulgar, transferir ni almacenar componentes de clave fuera de los procedimientos aprobados.
- Reportar de inmediato cualquier sospecha de compromiso, pérdida o uso no autorizado.

## 4. Estándares de cifrado

### 4.1 Algoritmos y protocolos

| Uso | Estándar |
|---|---|
| Cifrado simétrico | AES-256 |
| Cifrado asimétrico | RSA de 2048 bits o superior |
| Comunicaciones web y de API | TLS 1.2 o superior |
| Protocolos prohibidos | SSL, TLS 1.0, TLS 1.1 |

> Las longitudes de clave deben cumplir o superar las recomendaciones actuales de la industria y los requisitos de PCI DSS.

### 4.2 Datos en reposo

- Todos los datos sensibles y confidenciales almacenados en servidores, bases de datos y medios de almacenamiento deben estar cifrados.
- Se debe habilitar el cifrado de disco completo en todos los dispositivos finales (portátiles, estaciones de trabajo, dispositivos móviles).

### 4.3 Datos en tránsito

- Toda comunicación de red que transmita datos sensibles debe utilizar canales cifrados.
- Las conexiones VPN para acceso remoto deben utilizar estándares de cifrado aprobados.

### 4.4 Datos en uso

- Siempre que sea técnicamente viable, se debe emplear cifrado a nivel de aplicación para el procesamiento de datos sensibles.
- Se debe aplicar cifrado a nivel de campo en bases de datos para los campos altamente sensibles (credenciales de autenticación, datos financieros).

## 5. Gestión del ciclo de vida de las claves

### 5.1 Generación

- Las claves deben generarse con generadores de números aleatorios aprobados y validados (por ejemplo, HSM).
- La generación debe realizarse en una **ceremonia controlada con doble control** (al menos dos custodios autorizados presentes) y quedar documentada.

### 5.2 Almacenamiento y protección

- Las claves privadas y secretas **nunca** deben almacenarse en texto plano.
- Las claves maestras, las claves de cifrado de claves y demás claves críticas deben protegerse mediante HSM o servicios de gestión de claves equivalentes aprobados.
- El acceso a las claves debe restringirse exclusivamente al personal autorizado, con autenticación multifactor (MFA) y control de acceso basado en roles.
- Los componentes físicos de clave (overheads, tarjetas, sobres) deben custodiarse en un entorno seguro (Sala Segura o caja fuerte) con acceso restringido y registro de entrada y salida.

### 5.3 Distribución y carga

- La distribución debe realizarse mediante canales cifrados y autenticados, con protocolos de distribución de claves seguros.
- La carga en dispositivos PED/POI y en el SKI debe seguir un procedimiento documentado, con verificación de integridad previa (por ejemplo, *checksums* o firmas digitales).
- Las claves de adquirentes (HOST) y las claves empresariales deben cargarse y administrarse conforme a los procedimientos y formularios aprobados.

### 5.4 Rotación y caducidad

- Las claves de cifrado deben rotarse según un calendario definido, basado en una evaluación de riesgos y en los requisitos de PCI DSS (por ejemplo, al menos anualmente para claves de cifrado de datos de tarjetas, o antes si se sospecha compromiso).
- Cada clave debe tener un período de validez documentado y su uso debe cesar al expirar.
- Las claves comprometidas o bajo sospecha deben revocarse y reemplazarse de inmediato.
- Las claves caducadas deben archivarse de forma segura o destruirse conforme a los requisitos de retención.

### 5.5 Revocación y destrucción

- Las claves que ya no sean necesarias deben revocarse de forma segura mediante métodos aprobados.
- La destrucción debe quedar documentada y ser auditable, incluyendo **fecha, responsable y método**.
- Las claves almacenadas en dispositivos que se desechen o reutilicen deben borrarse de forma segura antes de su eliminación o reutilización.

### 5.6 Compromiso de claves

Ante la sospecha o confirmación de compromiso:

1. Revocar inmediatamente la clave afectada y notificar al Responsable de Seguridad de la Información.
2. Evaluar el impacto, incluidos los datos protegidos por la clave.
3. Determinar si es necesario notificar a titulares de tarjetas, marcas de pago o autoridades reguladoras, conforme a PCI DSS y la normativa aplicable.
4. Generar una nueva clave en reemplazo y volver a cifrar los datos protegidos con la anterior cuando sea necesario.

### 5.7 Copias de seguridad y recuperación

- Se deben realizar copias de seguridad periódicas de los sistemas de gestión de claves (HSM, servidores de claves, configuración del SKI).
- Las copias que contengan claves deben cifrarse y almacenarse en un sitio seguro y segregado, con acceso restringido.
- Los procedimientos de recuperación deben probarse periódicamente para asegurar su efectividad ante un incidente.

### 5.8 Registro y auditoría

- Todas las operaciones sobre claves (generación, carga, uso, rotación, revocación, destrucción y acceso) deben registrarse en logs de auditoría inmutables.
- Los logs deben revisarse periódicamente para detectar accesos no autorizados u operaciones anómalas.
- Se deben auditar periódicamente el SKI y los HSM, incluyendo la revisión de logs y la verificación de no compromiso de claves.

## 6. Gestión de certificados

- Los certificados digitales deben ser emitidos por autoridades de certificación de confianza.
- Se debe realizar seguimiento de su caducidad y completar la renovación antes del vencimiento.
- Los certificados autofirmados están prohibidos en entornos de producción.

## 7. Prácticas prohibidas

Está prohibido:

- Incluir claves de cifrado en el código fuente (*hardcoding*) o en scripts de aplicación.
- Transmitir claves de cifrado por canales no cifrados.
- Almacenar componentes de clave en dispositivos o medios no autorizados (USB, correo electrónico, almacenamiento en la nube no aprobado).
- Deshabilitar o eludir controles criptográficos sin autorización documentada del Responsable de Seguridad de la Información.
- Utilizar algoritmos propietarios o no validados (por ejemplo, no aprobados por NIST o no conformes con PCI DSS).

## 8. Cumplimiento y sanciones

- El incumplimiento puede dar lugar a medidas disciplinarias, incluida la restricción de acceso a los sistemas de claves y, en casos graves, la rescisión del contrato laboral.
- El incumplimiento puede exponer a la organización a sanciones legales y regulatorias. En el caso de PCI DSS, además, a multas, sanciones de las marcas de pago y restricciones para procesar tarjetas.
- Las actividades ilícitas relacionadas con el robo, divulgación o uso no autorizado de claves serán remitidas a las autoridades competentes.
- El cumplimiento se verificará mediante auditorías periódicas del sistema de claves, alineadas con ISO/IEC 27001:2022, NIST CSF, CIS Controls y PCI DSS.

## 9. Revisión y mantenimiento

- Esta política se revisará al menos una vez al año, o ante cambios significativos en la infraestructura de claves, el entorno tecnológico, el panorama de amenazas o los requisitos normativos (incluidas las actualizaciones de PCI DSS).
- Los estándares de algoritmos, longitudes de clave y períodos de validez se actualizarán conforme a las recomendaciones de la industria y de los fabricantes de HSM.
- Toda modificación debe ser aprobada por el Responsable de Seguridad de la Información y la alta dirección.