---
titulo: Política de control de acceso
descripción: Políticas que regulan el acceso a los sistemas de información y a los datos, incluyendo administración de cuentas, contraseñas, autenticación multifactor y acceso privilegiado
---

# Política de control de acceso

## 1. Objetivo

Esta política establece los requisitos para controlar el acceso a los sistemas de información, las aplicaciones y los datos de la organización. Garantiza que el acceso se conceda en función de las necesidades del negocio y de los principios de privilegio mínimo, cubriendo desde la incorporación hasta la desvinculación de recursos humanos y terceros, así como la administración de cuentas, claves/credenciales de acceso, usuarios especiales, restricciones y controles de acceso.

## 2. Alcance

Esta política se aplica a todos y cada uno de los recursos humanos y terceros de la organización, y su alcance comprende desde su incorporación a la empresa hasta su desvinculación. Aquellas responsabilidades que se refieren exclusivamente a la confidencialidad de la información subsisten trascendiendo su desvinculación.

Se considera una responsabilidad implícita de los niveles jerárquicos de la organización no solo la difusión y adhesión a esta política, sino también supervisar su cumplimiento. Ningún recurso humano afectado por el presente puede argumentar el desconocimiento de esta política.

## 3. Roles y Responsabilidades

### 3.1 Responsable de Seguridad de la Información (CISO / ISO)
- Administra (agregar, eliminar y modificar) las cuentas de usuario.
- Revisa anualmente esta política y realiza los ajustes necesarios cuando lo requiera.
- Define los estándares de autenticación y control de acceso.

### 3.2 Responsables de negocio / Gerentes
- Solicitan accesos (alta y modificación) para los miembros de su equipo.
- Supervisan el cumplimiento de esta política por parte de su personal.
- Autorizan el acceso y las bajas de sus equipos.

### 3.3 Área de Recursos Humanos
- Notifica al Responsable de Seguridad de la Información sobre altas, modificaciones de rol y desvinculaciones de personal.
- Garantiza que la política se difunda en el proceso de incorporación (onboarding).

### 3.4 Todos los usuarios
- Confirman su adhesión a esta política.
- Reportan cualquier violación real o presunta de las pautas de control de acceso.
- Son responsables de sus credenciales de acceso y del uso de sus cuentas.

## 4. Administración de cuentas de usuario

### 4.1 Composición de los IDs de usuarios
- Cada usuario debe contar con un identificador único.
- Se prohíben las cuentas genéricas o compartidas, salvo en casos en los que sean técnicamente necesarias y cuenten con la debida aprobación.

### 4.2 Cuentas de usuarios estándares
- Las cuentas solo se crean previa solicitud autorizada por parte del responsable del usuario.
- Los derechos de acceso se otorgan bajo el principio de menor privilegio y necesidad de conocer.

### 4.3 Cuentas de usuarios que desarrollan tareas en el área de Desarrollo
- Los desarrolladores no deben tener acceso directo de escritura a los sistemas de producción.
- El acceso a entornos de producción debe estar restringido y sujeto a auditoría.

### 4.4 Cuentas de usuarios especiales
- Las cuentas con privilegios deben estar inventariadas y asignadas a personas específicas.
- El acceso privilegiado solo debe utilizarse cuando sea necesario y durante el tiempo mínimo indispensable.
- Todas las acciones realizadas con privilegios deben registrarse y supervisarse.

### 4.5 Cuentas de usuarios externos
- Los terceros (proveedores, contratistas, consultores) deben contar con cuentas individuales y temporales.
- El acceso de terceros debe revisarse y revocarse al finalizar la relación contractual.

### 4.6 Restricciones adicionales
- Las cuentas inactivas deben deshabilitarse tras 90 días sin actividad.
- Los derechos de acceso deben modificarse cuando cambie el rol de un usuario.
- El acceso debe revocarse de inmediato al finalizar la relación laboral.

## 5. Administración de claves/credenciales de acceso

### 5.1 Características de las claves de acceso
- Las contraseñas deben cumplir con requisitos mínimos de complejidad (ver Anexo de reglas de autenticación sólida y contraseñas complejas).
- Las contraseñas deben cambiarse periódicamente.
- Se debe restringir la reutilización de contraseñas.
- Las contraseñas predeterminadas deben cambiarse inmediatamente tras la implementación.

### 5.2 Generación de contraseñas
- Las contraseñas deben generarse de forma segura, evitando patrones predecibles.
- Se recomienda el uso de gestores de contraseñas aprobados.

### 5.3 Autogestión de contraseñas
- Los usuarios pueden restablecer sus propias contraseñas mediante un sistema automático de control de acceso aprobado.
- El sistema de autogestión debe verificar la identidad del usuario antes de permitir el restablecimiento.

## 6. Autenticación

### 6.1 Autenticación multifactor (MFA)
- Se requiere autenticación multifactor (MFA) para el acceso remoto.
- Se requiere MFA para las cuentas con privilegios.
- Se requiere MFA para acceder a sistemas y datos sensibles.

## 7. Compromiso del usuario

- Cada usuario es responsable de dar aviso de acuerdo con las definiciones realizadas en la Norma de Tratamiento de Incidentes de Seguridad ante cualquier ocurrencia o práctica que no cumpla con las pautas, controles implementados o procedimientos formalizados, inherentes a la seguridad.
- Los usuarios no deben compartir credenciales ni permitir que terceros utilicen sus cuentas.
- Las estaciones de trabajo deben bloquearse cuando el usuario se ausente.
- Se debe utilizar un protector de pantalla con bloqueo automático tras un período de inactividad.

## 8. Uso de sistema automático de control de acceso de usuarios

- El acceso a los sistemas debe gestionarse mediante un sistema automático de control de acceso que registre altas, modificaciones y bajas.
- Todas las solicitudes de acceso deben quedar documentadas (formularios de solicitud de accesos).
- Los accesos deben autorizarse formalmente antes de ser otorgados.

## 9. Administración de perfiles de cuenta

### 9.1 Solicitud de accesos (alta y modificación)
- Toda solicitud de acceso debe incluir la descripción de los recursos a los que se requiere acceso.
- El responsable del negocio debe autorizar la solicitud antes de su implementación.

### 9.2 Descripción de recursos
- Se debe mantener un inventario de recursos y sus niveles de sensibilidad para fundamentar las solicitudes de acceso.

### 9.3 Autorización de acceso/bajas
- El acceso debe ser autorizado por el Responsable de Seguridad de la Información o su delegado.
- Las bajas (revocación de acceso) deben procesarse de inmediato al finalizar la relación laboral o contractual.

## 10. Consideraciones adicionales

- El uso de cualquier recurso informático o información de la organización para propósitos ilegales o fines inapropiados para un ambiente de trabajo bien controlado, está estrictamente prohibido.
- Las violaciones a esta política por parte de los empleados pueden motivar medidas disciplinarias y/o legales.
- Las violaciones efectuadas por terceras partes constituyen una falta grave y pueden dar motivo a las acciones legales que correspondan.

## 11. Cumplimiento y Sanciones

- El incumplimiento de esta política se considera una falta seria, que puede dar lugar a la aplicación de medidas disciplinarias, establecidas de acuerdo a la gravedad del caso.
- Toda persona incluida en el alcance de esta política debe aceptar sus términos.

## 12. Revisión y Mantenimiento

- Esta política debe revisarse al menos una vez al año, o bien cuando se requieran ajustes significativos.
- Cualquier modificación a esta política debe ser aprobada por el Responsable de Seguridad de la Información.
