# QalyWork

Demostración académica del Release 01 (Sprints 1 y 2) de QalyWork, alineada con el informe del curso Ingeniería de Software I.

## Inicio en Windows, macOS o Linux

Requiere Python 3.10 o superior. No requiere instalar paquetes externos.

1. Clonar el repositorio: `git clone https://github.com/aaronlp20/QalyWork-main.git`
2. Entrar: `cd QalyWork-main`
3. Crear las empresas y cuentas: `python app.py setup` (en Windows también puede usarse `py`).
4. Iniciar: `python app.py`
5. Abrir http://127.0.0.1:8080/

En Windows basta con ejecutar `iniciar_windows.bat`.

**Desde el celular:** iniciar con `python app.py --red`, conectar el celular a la misma red Wi-Fi y abrir `http://<IP-de-la-computadora>:8080/`. Puede ser necesario permitir Python en el firewall de Windows.

**Desde otro lugar (pruebas con el equipo):** con la aplicación iniciada, ejecutar `abrir_tunel.bat` y compartir el enlace `https://...trycloudflare.com` que aparece. El enlace es temporal y cambia cada vez.

## Cuentas de demostración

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

La base de datos sigue el diagrama del informe (Figura 5.23): tablas `empresa`, `usuario`, `reporte`, `evidencia` y `revision_reporte`. Las fotos se guardan en la carpeta `evidencias/` y la base guarda su referencia.

## Estructura del proyecto

| Archivo | Contenido |
|---|---|
| `app.py` | Servidor y API REST: acceso por empresa, reportes, evidencias, revisiones y usuarios |
| `index.html` | Página de la interfaz (estructura HTML) |
| `static/estilos.css` | Estilos y diseño adaptable a celulares (media query al final) |
| `static/app.js` | Lógica de la interfaz: cola sin conexión, lista, detalle, foto, registro, usuarios y sesión |
| `test_app.py` | Pruebas de aceptación |
| `ver_reportes.py` | Muestra los reportes guardados y dónde está cada foto |
| `iniciar_windows.bat` | Crea las cuentas e inicia la aplicación en Windows |
| `abrir_tunel.bat` | Abre un túnel HTTPS temporal (Cloudflare) para probar desde otros lugares |

## Pruebas de aceptación

```
python -m unittest -v test_app
```

Son 22 pruebas: una por cada escenario de aceptación de las historias anteriores, más las de permisos y el tiempo de respuesta menor a 500 ms (Definition of Done). Usan una base de datos temporal y no tocan los datos de la demostración.

## Notas

La aplicación está pensada para una exposición local, no para producción: corre en el servidor HTTP de Python, sin HTTPS. No publicar datos reales, contraseñas, fotografías sensibles ni bases de datos.
