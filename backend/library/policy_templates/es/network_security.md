---
title: Política de Seguridad en Comunicaciones y Redes
description: Controles para el diseño, implementación y operación segura de redes de comunicación, conexiones internas, externas, remotas, inalámbricas y VPN
---

# Política de Seguridad en Comunicaciones y Redes

## 1. Objetivo

Esta política define los requisitos para el diseño, implementación, operación y monitoreo seguro de las redes de comunicación y los canales de transmisión de datos de [Nombre de la organización]. Su propósito es evitar la exposición o el acceso no autorizado a la información, garantizando la confidencialidad, integridad y disponibilidad de los datos en tránsito, conforme a ISO/IEC 27001:2022, NIST CSF y CIS Critical Controls.

## 2. Alcance

Esta política se aplica a:

- Todas las redes de comunicación de la organización, incluidas redes locales (LAN), redes de área amplia (WAN), redes inalámbricas, redes privadas virtuales (VPN) y conexiones a Internet.
- Todas las conexiones internas, externas, remotas y de terceros a los sistemas y datos de la organización.
- Los entornos cloud, híbridos y on-premise que interconectan la infraestructura tecnológica de la organización.
- Todos los dispositivos de red (routers, firewalls, switches, puntos de acceso, concentradores VPN) y todo el personal que administre o utilice las comunicaciones de red.

## 3. Roles y Responsabilidades

### 3.1 Responsable de Seguridad de la Información (CISO / ISO)
- Definir y mantener la política de seguridad de comunicaciones y redes.
- Aprobar la arquitectura de red, la segmentación, los diseños de firewall y las reglas de tráfico.
- Revisar anualmente la política y los informes de auditoría de red.

### 3.2 Equipo de Infraestructura y Redes (NetOps)
- Implementar y mantener los dispositivos de red, firewalls, routers y dispositivos VPN conforme a los estándares aprobados.
- Configurar y gestionar la segmentación de red, las VLAN, los DMZ y los controles de tráfico.
- Mantener actualizada la documentación técnica de la red y los diagramas de arquitectura.

### 3.3 Equipo de Seguridad de TI
- Monitorear el tráfico de red y las alertas de los dispositivos de seguridad perimetral.
- Realizar revisiones periódicas de las reglas de firewall y auditorías de vulnerabilidades de red.
- Investigar incidentes de seguridad relacionados con comunicaciones y redes.

### 3.4 Todos los usuarios
- Utilizar únicamente los canales de comunicación y redes autorizados por la organización.
- No conectar dispositivos no autorizados a la red corporativa.
- Reportar cualquier anomalía en la conectividad o sospecha de acceso no autorizado a la red.

## 4. Directrices y Normas Específicas

### 4.1 Diseño y segmentación de red

- La red de la organización debe segmentarse en zonas lógicas o físicas según la criticidad de los servicios y la sensibilidad de la información (por ejemplo, zona de usuarios, zona de servidores, zona DMZ, zona de tarjetas de pago).
- Los sistemas que procesan, almacenan o transmiten datos de tarjetas de pago deben estar aislados en un segmento dedicado (entorno CDE conforme a PCI-DSS).
- El tráfico entre segmentos debe estar controlado por firewalls y reglas de acceso basadas en el principio de mínimo privilegio.
- Se debe mantener una topología de red documentada y actualizada, incluyendo todos los dispositivos, conexiones y puntos de interconexión con redes externas.

### 4.2 Conexiones internas y externas

- Las conexiones internas entre segmentos deben restringirse al tráfico necesario para el funcionamiento del negocio.
- Las conexiones externas a Internet deben filtrarse a través de firewalls perimetrales y proxies/web gateways aprobados.
- Está prohibido establecer conexiones externas no autorizadas (túneles, módems, enlaces inalámbricos no gestionados) que eviten los controles de seguridad de la organización.

### 4.3 Firewalls

- Todos los perímetros de red deben estar protegidos por firewalls aprobados, configurados con una política de denegar por defecto (deny-all) y permitir únicamente el tráfico explícitamente autorizado.
- Las reglas de firewall deben revisarse al menos cada seis meses y cada vez que haya un cambio significativo en la infraestructura.
- Las reglas de firewall inactivas o sin uso deben eliminarse de forma periódica.
- El acceso administrativo a los firewalls debe restringirse a administradores autorizados, utilizar autenticación multifactor (MFA) y registrarse en los logs de auditoría.

### 4.4 Routers y conmutadores

- Los routers y switches deben configurarse con los estándares de hardening aprobados (desactivar servicios innecesarios, proteger puertos de administración, usar contraseñas seguras, etc.).
- Los protocolos de enrutamiento deben autenticarse para evitar suplantación de rutas.
- El acceso de gestión a los dispositivos de red debe realizarse únicamente a través de canales seguros (SSH, HTTPS) y desde una red de administración segregada.

### 4.5 VPN y acceso remoto

- El acceso remoto a los recursos internos de la organización debe realizarse únicamente a través de VPN aprobada con autenticación multifactor (MFA).
- Las conexiones VPN deben utilizar estándares de cifrado aprobados (TLS 1.2 o superior, IPsec).
- Los dispositivos utilizados para acceso remoto deben cumplir con el estándar de seguridad de endpoints (antimalware, parches, cifrado de disco) antes de ser autorizados.
- Las sesiones remotas inactivas deben cerrarse automáticamente tras un período de inactividad definido.

### 4.6 Tecnología inalámbrica

- Las redes inalámbricas corporativas deben utilizar cifrado WPA2-Enterprise o superior, con autenticación basada en certificados o credenciales corporativas.
- Se debe desactivar la transmisión del SSID en redes inalámbricas sensibles cuando sea posible.
- Las redes inalámbricas de invitados deben estar segmentadas de la red corporativa y tener acceso limitado a Internet únicamente.
- Se deben realizar escaneos periódicos de puntos de acceso inalámbricos no autorizados (rogue APs) en las instalaciones de la organización.

### 4.7 Tecnologías Bluetooth y conexiones de corto alcance

- El uso de Bluetooth en dispositivos corporativos debe restringirse a funciones necesarias y autorizadas.
- Los dispositivos con Bluetooth deben configurarse en modo no detectable cuando no se estén utilizando activamente.
- Está prohibido emparejar dispositivos corporativos con dispositivos personales no autorizados mediante Bluetooth u otras tecnologías de corto alcance.

### 4.8 Teléfonos móviles y comunicaciones de voz/datos

- Los dispositivos móviles corporativos que accedan a datos de la organización deben contar con código de acceso o autenticación biométrica, y cifrado de dispositivo.
- La pérdida o robo de dispositivos móviles debe notificarse de inmediato al equipo de seguridad de TI.

### 4.9 Proceso formal de actualización de documentación técnica

- Toda modificación en la arquitectura de red, configuración de firewalls, routers o VPN debe documentarse y aprobarse mediante el proceso de gestión de cambios de la organización.
- La documentación técnica de red debe revisarse y actualizarse al menos anualmente.

## 5. Cumplimiento y Sanciones

- El incumplimiento de esta política podrá derivar en acciones correctivas, restricción de acceso a la red o medidas disciplinarias conforme al reglamento interno de [Nombre de la organización], incluyendo, en casos graves, la rescisión del contrato laboral.
- Los proveedores y terceros que establezcan conexiones no autorizadas a la red podrán ser sujetos a rescisión de contrato.
- Las actividades ilícitas relacionadas con el acceso no autorizado a redes o la interceptación de comunicaciones serán remitidas a las autoridades competentes.
- La organización verificará el cumplimiento de esta política mediante auditorías periódicas y revisiones de configuración de red, alineadas con ISO/IEC 27001:2022, NIST CSF, CIS Controls y PCI-DSS cuando corresponda.

## 6. Revisión y Mantenimiento

- Esta política se revisará al menos una vez al año, o ante cambios significativos en la infraestructura de red, el entorno de amenazas o los requisitos normativos.
- Los estándares de configuración de firewalls, routers, VPN y redes inalámbricas serán actualizados conforme a las mejores prácticas de la industria y las recomendaciones de los fabricantes.
- Cualquier modificación a esta política debe ser aprobada por el Responsable de Seguridad de la Información y la alta dirección.
