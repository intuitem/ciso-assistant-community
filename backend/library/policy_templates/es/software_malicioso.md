---
titulo: Política de Prevención contra Software Malicioso
descripción: Controles para la prevención, detección y respuesta ante software malicioso (virus, gusanos, troyanos, spyware, ransomware) en los activos de la organización
---

# Política de Prevención contra Software Malicioso

## 1. Objetivo

Esta política define los lineamientos para proteger los sistemas, redes y datos de [Nombre de la organización] frente al software malicioso (malware), incluyendo virus, gusanos informáticos, programas troyanos, spyware, ransomware y código malicioso en general. Su objetivo es prevenir infecciones, detectarlas oportunamente y responder de manera eficaz para minimizar el impacto en la operación del negocio, conforme a ISO/IEC 27001:2022, NIST CSF y CIS Critical Controls.

## 2. Alcance

Esta política se aplica a:

- Todas las estaciones de trabajo, servidores, portátiles, dispositivos móviles y equipos de propiedad de, o gestionados por, [Nombre de la organización], incluidos entornos cloud, híbridos y on-premise.
- Todos los sistemas operativos, aplicaciones y dispositivos de red que puedan ser afectados por software malicioso.
- Todo el personal, contratistas y terceros que utilicen los recursos de TI de la organización.
- Dispositivos personales que accedan a los recursos de la organización, cuando estén autorizados y gestionados bajo el programa de administración de dispositivos móviles (MDM).

## 3. Roles y Responsabilidades

### 3.1 Responsable de Seguridad de la Información (CISO / ISO)
- Definir y mantener la política de prevención contra software malicioso.
- Seleccionar y aprobar las soluciones antivirus/antimalware y las herramientas de detección de intrusiones.
- Revisar anualmente la política y los informes de incidentes de malware.

### 3.2 Equipo de Seguridad de TI
- Implementar, configurar y mantener los motores antivirus/antimalware en servidores y estaciones.
- Monitorear las alertas de software malicioso y coordinar la respuesta ante incidentes.
- Mantener actualizadas las firmas y definiciones de malware.

### 3.3 Administradores de Sistemas
- Instalar y mantener el software antivirus en los equipos bajo su administración.
- No deshabilitar ni excluir del escaneo los equipos o carpetas sin autorización documentada.
- Aplicar parches de seguridad a los sistemas operativos y aplicaciones para reducir la superficie de ataque.

### 3.4 Todos los usuarios
- Instalar y mantener activo el software antivirus en los dispositivos autorizados.
- No descargar, abrir ni ejecutar archivos adjuntos, enlaces o software de origen desconocido o no confiable.
- Reportar de inmediato cualquier sospecha de infección por software malicioso al equipo de seguridad de TI.
- No conectar dispositivos de almacenamiento extraíbles (USB, discos externos) sin haber sido escaneados y autorizados.

### 3.5 Recursos Humanos
- Incluir la concienciación sobre software malicioso en el programa de inducción y capacitación anual de seguridad.

## 4. Directrices y Normas Específicas

### 4.1 Protección por software antivirus/antimalware

- Todos los servidores y estaciones de trabajo deben contar con una solución de antivirus/antimalware aprobada, instalada, activada y actualizada.
- Las definiciones de virus y firmas de malware deben actualizarse al menos una vez al día, o automáticamente tan pronto estén disponibles.
- Se deben realizar escaneos completos del sistema con una frecuencia mínima semanal, y escaneos rápidos en acceso en tiempo real.
- Los dispositivos móviles gestionados deben contar con protección antimalware cuando el sistema operativo lo permita.

### 4.2 Detección de intrusiones y prevención

- Se debe implementar un Sistema de Detección de Intrusiones (IDS) o Sistema de Prevención de Intrusiones (IPS) en los puntos críticos de la red, especialmente en el perímetro y en segmentos que manejen datos sensibles.
- Las alertas del IDS/IPS deben integrarse en la plataforma central de monitoreo de seguridad (SIEM) para su análisis y correlación.

### 4.3 Equipos externos y almacenamiento extraíble

- Los equipos externos (portátiles de visitantes, dispositivos de terceros) no deben conectarse directamente a la red interna de la organización sin pasar por un segmento aislado o de invitados, y sin haber sido verificados.
- El uso de medios de almacenamiento extraíbles (USB, discos duros externos, CDs/DVDs) debe estar restringido y requiere autorización previa del equipo de seguridad de TI.
- Todo medio extraíble debe ser escaneado en busca de software malicioso antes de su uso.

### 4.4 Registro de software antivirus

- Se debe mantener un inventario actualizado de todos los equipos protegidos, incluyendo versión del software antivirus, estado de las definiciones de virus y fecha del último escaneo completo.
- Cualquier equipo sin protección antivirus activa o con definiciones desactualizadas por más de 7 días debe considerarse no conforme y ser aislado de la red hasta su remediación.

### 4.5 Prácticas prohibidas

- Está prohibido deshabilitar, desinstalar o configurar exclusiones en el software antivirus sin autorización escrita del Responsable de Seguridad de la Información.
- Está prohibido descargar o instalar software no autorizado, pirateado o de origen no verificado.
- Está prohibido abrir archivos adjuntos o hacer clic en enlaces de correos electrónicos sospechosos o no solicitados.
- Está prohibido desactivar el firewall personal o los controles de seguridad del endpoint.

### 4.6 Respuesta ante infección por software malicioso

- Ante la detección de software malicioso, el equipo afectado debe aislarse de la red de inmediato para evitar la propagación.
- El equipo de seguridad de TI debe realizar el análisis forense, la erradicación del malware y la restauración desde copias de seguridad limpias.
- Los incidentes de software malicioso deben registrarse y gestionarse conforme a la política de respuesta ante incidentes de la organización.
- Los incidentes críticos (ransomware, malware en sistemas críticos, filtración de datos asociada) deben notificarse a la alta dirección y, cuando corresponda, a las autoridades reguladoras dentro de los plazos legales.

## 5. Cumplimiento y Sanciones

- El incumplimiento de esta política se considera una falta grave y podrá dar lugar a medidas disciplinarias, incluyendo restricción de acceso a los sistemas y, en casos reincidentes o graves, la rescisión del contrato laboral.
- Los proveedores y terceros que no cumplan con los requisitos de protección contra software malicioso podrán ser sujetos a acciones correctivas o rescisión de contrato.
- Las actividades ilícitas relacionadas con la creación, distribución o introducción intencional de software malicioso serán remitidas a las autoridades encargadas de hacer cumplir la ley.

## 6. Revisión y Mantenimiento

- Esta política se revisará al menos una vez al año, o ante la aparición de nuevas amenazas de software malicioso, cambios en el entorno tecnológico o modificaciones en los requisitos normativos.
- Las soluciones de protección contra malware serán evaluadas periódicamente para asegurar su efectividad frente al panorama de amenazas actual.
- Los informes de incidentes de software malicioso serán analizados para identificar tendencias y aplicar mejoras a los controles preventivos.
