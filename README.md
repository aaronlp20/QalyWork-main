# QalyWork

Demostración  del Release 01 (Sprints 1 y 2) de QalyWork, alineada con el informe del curso Ingeniería de Software I.

`setup` crea dos empresas, para demostrar que cada una solo ve su información (HU01, escenario 3), y pide una contraseña nueva de al menos 12 caracteres para cada cuenta. Las contraseñas no se muestran ni se guardan en el repositorio.

| Correo | Rol | Empresa |
|---|---|---|
| aaron@andina.pe | Trabajador de campo | Constructora Andina S.A.C. |
| fiorella@andina.pe | Trabajador de campo | Constructora Andina S.A.C. |
| daniel@andina.pe | Trabajador de campo | Constructora Andina S.A.C. |
| eduardo@andina.pe | Supervisor SST | Constructora Andina S.A.C. |
| matias@minerasur.pe | Trabajador de campo | Minera del Sur S.A. |
| gianfranco@minerasur.pe | Supervisor SST | Minera del Sur S.A. |

## Alcance (historias del informe)

| Historia | Funcionalidad |
|---|---|
| HU01 | Inicio de sesión con correo; cada usuario solo accede a los datos de su empresa. |
| HU02 | Registro de incidentes, accidentes y condiciones inseguras con tipo, área, descripción y fecha. |
| HU03 | Fotografía JPG o PNG y prioridad; se rechazan otros archivos. |
| HU04 | Lista de reportes de la empresa, del más reciente al más antiguo, y detalle con la foto. |
| HU05 | Sin conexión, el reporte se guarda en el dispositivo con la hora real del evento. |
| HU06 | Sincronización automática sin duplicados (identificador único por reporte). |
| HU07 | El trabajador consulta el estado de sus reportes y el comentario del supervisor. |
| HU16 | Filtros por tipo, prioridad y estado, búsqueda y orden por prioridad. |
| HU23 | Validaciones: descripción de al menos 20 caracteres, fecha no futura y aviso de posible duplicado. |
| HU24 | Fotos de más de 500 KB se redimensionan (1600 px) y comprimen; miniatura para la lista. |
| HU25 | El supervisor revisa el reporte y cambia su estado; el comentario es obligatorio para "Atendido". |
| HU26 | El supervisor registra usuarios de su empresa, les asigna un rol y los desactiva. |

## Pruebas de aceptación

```
python -m unittest -v test_app
```
