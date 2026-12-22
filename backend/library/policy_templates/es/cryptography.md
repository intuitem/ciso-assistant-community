---
title: Pol�tica de Criptograf�a y Gesti�n de Claves Criptogr�ficas
description: Est�ndares de cifrado y controles del ciclo de vida de las claves criptogr�ficas, incluidas claves de PIN, claves maestras y claves de sesi�n en entornos de tarjetas de pago y sistemas cr�ticos
---

# Pol�tica de Criptograf�a y Gesti�n de Claves Criptogr�ficas

## Tabla de contenidos

1. [Objetivo](#1-objetivo)
2. [Alcance](#2-alcance)
3. [Roles y responsabilidades](#3-roles-y-responsabilidades)
4. [Est�ndares de cifrado](#4-est�ndares-de-cifrado)
5. [Gesti�n del ciclo de vida de las claves](#5-gesti�n-del-ciclo-de-vida-de-las-claves)
6. [Gesti�n de certificados](#6-gesti�n-de-certificados)
7. [Pr�cticas prohibidas](#7-pr�cticas-prohibidas)
8. [Cumplimiento y sanciones](#8-cumplimiento-y-sanciones)
9. [Revisi�n y mantenimiento](#9-revisi�n-y-mantenimiento)

## 1. Objetivo

Esta pol�tica define los requisitos para el uso de controles criptogr�ficos y la gesti�n segura del ciclo de vida completo de las claves en [Nombre de la organizaci�n]. Abarca claves maestras (MK), claves de sesi�n (SK), claves de cifrado de datos, claves de PIN y claves utilizadas en dispositivos de punto de interacci�n (POI/PED), m�dulos de seguridad de hardware (HSM) y sistemas de carga de claves (SKI).

Sus prop�sitos son:

- Proteger la **confidencialidad, integridad, disponibilidad y autenticidad** de la informaci�n y de las claves criptogr�ficas.
- Cumplir con **ISO/IEC 27001:2022, NIST CSF, CIS Controls**.

## 2. Alcance

Esta pol�tica se aplica a:

- **Sistemas y datos:** todos los sistemas, aplicaciones y datos propiedad de [Nombre de la organizaci�n] o gestionados por ella, en reposo, en tr�nsito y en uso.
- **Claves:** todas las claves generadas, utilizadas, almacenadas, transmitidas o destruidas, incluidas las de cifrado, autenticaci�n, firma digital y protecci�n de datos de tarjetas de pago.
- **Infraestructura de claves:** HSM, dispositivos de carga de claves (SKI 9000 o equivalentes), servidores de gesti�n de claves, bases de datos que almacenan claves cifradas y dispositivos PED/POI (PinPad, terminales de punto de venta).
- **Personas:** todo el personal, custodios de claves, administradores de sistemas, desarrolladores y terceros que intervengan en el tratamiento de datos o en el ciclo de vida de las claves.
- **Entornos:** cloud, h�bridos y on-premise donde se utilicen claves para proteger informaci�n sensible o datos de tarjetas de pago.

## 3. Roles y responsabilidades

### 3.1 Responsable de Seguridad de la Informaci�n (CISO / ISO)

- Definir y mantener esta pol�tica.
- Aprobar los est�ndares de cifrado, algoritmos, longitudes de clave, per�odos de validez y procedimientos de generaci�n y destrucci�n.
- Revisar anualmente la pol�tica y los informes de auditor�a del sistema de claves.

### 3.2 Encargado de Seguridad de la Informaci�n

- Supervisar la implementaci�n del sistema de gesti�n de claves y del SKI.
- Autorizar el acceso de usuarios al sistema de claves y a los HSM.
- Revisar peri�dicamente que no exista compromiso de claves y gestionar el proceso ante un compromiso detectado.

### 3.3 Equipo de seguridad de TI

- Definir los est�ndares de cifrado para su aprobaci�n por el CISO.
- Gestionar la infraestructura de claves.
- Realizar revisiones de cumplimiento.

### 3.4 Custodios de claves (*Key Custodians*)

- Custodiar los componentes f�sicos y l�gicos de las claves (sobres sellados, componentes de clave MFK, tarjetas de activaci�n).
- Participar en las ceremonias de generaci�n, carga y destrucci�n conforme al procedimiento establecido.
- Mantener la custodia f�sica de los componentes en la Sala Segura cuando corresponda.

### 3.5 Administradores de sistemas e infraestructura

- Implementar y mantener el cifrado en los sistemas y la infraestructura de gesti�n de claves (HSM, servidores de claves, dispositivos SKI).
- Configurar el almacenamiento seguro de claves (cifrado, b�vedas de claves) y los accesos restringidos.
- Realizar copias de seguridad de los sistemas de claves y proteger los medios de respaldo.

### 3.6 Desarrolladores y equipo de producto

- Aplicar los est�ndares de cifrado durante el desarrollo y garantizar un manejo seguro de las claves.
- No incluir claves en el c�digo fuente ni en repositorios de control de versiones.
- Utilizar las claves �nicamente a trav�s de las interfaces aprobadas del sistema de gesti�n de claves.
- Integrar las aplicaciones con el sistema de claves conforme a los est�ndares criptogr�ficos aprobados.

### 3.7 Todo el personal y usuarios con acceso a claves

- Cumplir los requisitos de cifrado para el tratamiento de datos y el uso de dispositivos.
- Utilizar las claves exclusivamente para los fines autorizados.
- No divulgar, transferir ni almacenar componentes de clave fuera de los procedimientos aprobados.
- Reportar de inmediato cualquier sospecha de compromiso, p�rdida o uso no autorizado.

## 4. Est�ndares de cifrado

### 4.1 Algoritmos y protocolos

| Uso | Est�ndar |
|---|---|
| Cifrado sim�trico | AES-256 |
| Cifrado asim�trico | RSA de 2048 bits o superior |
| Comunicaciones web y de API | TLS 1.2 o superior |
| Protocolos prohibidos | SSL, TLS 1.0, TLS 1.1 |

> Las longitudes de clave deben cumplir o superar las recomendaciones actuales de la industria y los requisitos de PCI DSS.

### 4.2 Datos en reposo

- Todos los datos sensibles y confidenciales almacenados en servidores, bases de datos y medios de almacenamiento deben estar cifrados.
- Se debe habilitar el cifrado de disco completo en todos los dispositivos finales (port�tiles, estaciones de trabajo, dispositivos m�viles).

### 4.3 Datos en tr�nsito

- Toda comunicaci�n de red que transmita datos sensibles debe utilizar canales cifrados.
- Las conexiones VPN para acceso remoto deben utilizar est�ndares de cifrado aprobados.

### 4.4 Datos en uso

- Siempre que sea t�cnicamente viable, se debe emplear cifrado a nivel de aplicaci�n para el procesamiento de datos sensibles.
- Se debe aplicar cifrado a nivel de campo en bases de datos para los campos altamente sensibles (credenciales de autenticaci�n, datos financieros).

## 5. Gesti�n del ciclo de vida de las claves

### 5.1 Generaci�n

- Las claves deben generarse con generadores de n�meros aleatorios aprobados y validados (por ejemplo, HSM).
- La generaci�n debe realizarse en una **ceremonia controlada con doble control** (al menos dos custodios autorizados presentes) y quedar documentada.

### 5.2 Almacenamiento y protecci�n

- Las claves privadas y secretas **nunca** deben almacenarse en texto plano.
- Las claves maestras, las claves de cifrado de claves y dem�s claves cr�ticas deben protegerse mediante HSM o servicios de gesti�n de claves equivalentes aprobados.
- El acceso a las claves debe restringirse exclusivamente al personal autorizado, con autenticaci�n multifactor (MFA) y control de acceso basado en roles.
- Los componentes f�sicos de clave (overheads, tarjetas, sobres) deben custodiarse en un entorno seguro (Sala Segura o caja fuerte) con acceso restringido y registro de entrada y salida.

### 5.3 Distribuci�n y carga

- La distribuci�n debe realizarse mediante canales cifrados y autenticados, con protocolos de distribuci�n de claves seguros.
- La carga en dispositivos PED/POI y en el SKI debe seguir un procedimiento documentado, con verificaci�n de integridad previa (por ejemplo, *checksums* o firmas digitales).
- Las claves de adquirentes (HOST) y las claves empresariales deben cargarse y administrarse conforme a los procedimientos y formularios aprobados.

### 5.4 Rotaci�n y caducidad

- Las claves de cifrado deben rotarse seg�n un calendario definido, basado en una evaluaci�n de riesgos y en los requisitos de PCI DSS (por ejemplo, al menos anualmente para claves de cifrado de datos de tarjetas, o antes si se sospecha compromiso).
- Cada clave debe tener un per�odo de validez documentado y su uso debe cesar al expirar.
- Las claves comprometidas o bajo sospecha deben revocarse y reemplazarse de inmediato.
- Las claves caducadas deben archivarse de forma segura o destruirse conforme a los requisitos de retenci�n.

### 5.5 Revocaci�n y destrucci�n

- Las claves que ya no sean necesarias deben revocarse de forma segura mediante m�todos aprobados.
- La destrucci�n debe quedar documentada y ser auditable, incluyendo **fecha, responsable y m�todo**.
- Las claves almacenadas en dispositivos que se desechen o reutilicen deben borrarse de forma segura antes de su eliminaci�n o reutilizaci�n.

### 5.6 Compromiso de claves

Ante la sospecha o confirmaci�n de compromiso:

1. Revocar inmediatamente la clave afectada y notificar al Responsable de Seguridad de la Informaci�n.
2. Evaluar el impacto, incluidos los datos protegidos por la clave.
3. Determinar si es necesario notificar a titulares de tarjetas, marcas de pago o autoridades reguladoras, conforme a PCI DSS y la normativa aplicable.
4. Generar una nueva clave en reemplazo y volver a cifrar los datos protegidos con la anterior cuando sea necesario.

### 5.7 Copias de seguridad y recuperaci�n

- Se deben realizar copias de seguridad peri�dicas de los sistemas de gesti�n de claves (HSM, servidores de claves, configuraci�n del SKI).
- Las copias que contengan claves deben cifrarse y almacenarse en un sitio seguro y segregado, con acceso restringido.
- Los procedimientos de recuperaci�n deben probarse peri�dicamente para asegurar su efectividad ante un incidente.

### 5.8 Registro y auditor�a

- Todas las operaciones sobre claves (generaci�n, carga, uso, rotaci�n, revocaci�n, destrucci�n y acceso) deben registrarse en logs de auditor�a inmutables.
- Los logs deben revisarse peri�dicamente para detectar accesos no autorizados u operaciones an�malas.
- Se deben auditar peri�dicamente el SKI y los HSM, incluyendo la revisi�n de logs y la verificaci�n de no compromiso de claves.

## 6. Gesti�n de certificados

- Los certificados digitales deben ser emitidos por autoridades de certificaci�n de confianza.
- Se debe realizar seguimiento de su caducidad y completar la renovaci�n antes del vencimiento.
- Los certificados autofirmados est�n prohibidos en entornos de producci�n.

## 7. Pr�cticas prohibidas

Est� prohibido:

- Incluir claves de cifrado en el c�digo fuente (*hardcoding*) o en scripts de aplicaci�n.
- Transmitir claves de cifrado por canales no cifrados.
- Almacenar componentes de clave en dispositivos o medios no autorizados (USB, correo electr�nico, almacenamiento en la nube no aprobado).
- Deshabilitar o eludir controles criptogr�ficos sin autorizaci�n documentada del Responsable de Seguridad de la Informaci�n.
- Utilizar algoritmos propietarios o no validados (por ejemplo, no aprobados por NIST o no conformes con PCI DSS).

## 8. Cumplimiento y sanciones

- El incumplimiento puede dar lugar a medidas disciplinarias, incluida la restricci�n de acceso a los sistemas de claves y, en casos graves, la rescisi�n del contrato laboral.
- El incumplimiento puede exponer a la organizaci�n a sanciones legales y regulatorias. En el caso de PCI DSS, adem�s, a multas, sanciones de las marcas de pago y restricciones para procesar tarjetas.
- Las actividades il�citas relacionadas con el robo, divulgaci�n o uso no autorizado de claves ser�n remitidas a las autoridades competentes.
- El cumplimiento se verificar� mediante auditor�as peri�dicas del sistema de claves, alineadas con ISO/IEC 27001:2022, NIST CSF, CIS Controls y PCI DSS.

## 9. Revisi�n y mantenimiento

- Esta pol�tica se revisar� al menos una vez al a�o, o ante cambios significativos en la infraestructura de claves, el entorno tecnol�gico, el panorama de amenazas o los requisitos normativos (incluidas las actualizaciones de PCI DSS).
- Los est�ndares de algoritmos, longitudes de clave y per�odos de validez se actualizar�n conforme a las recomendaciones de la industria y de los fabricantes de HSM.
- Toda modificaci�n debe ser aprobada por el Responsable de Seguridad de la Informaci�n y la alta direcci�n.