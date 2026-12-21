# R33A y R33B · Sesiones experimentales

En la rama de desarrollo con MinaCalc 527 ya configurado, ejecuta `python scripts/desktop_dev.py --experimental` y abre **sessions**. La interfaz usa el perfil de Settings y la base de datos del lanzador. El lanzador usa una BD separada por defecto; para reutilizar una existente especifica --db con su ruta absoluta. El modo empaquetado todavía no incluye los motores experimentales. No se modifica la clasificación predeterminada.

## Lista rápida para practicar

Desde **sessions**, pulsa **Lista rápida** al terminar una auditoría o cuando no haya otra sesión activa. Se reutiliza la última búsqueda R33 cerrada del perfil actual. Se dejan fuera las familias de la lista anterior. Puedes jugar en cualquier orden y pulsar **Omitir** para ver otra opción. Los cambios de esta vista son temporales. No se modifica el tema ni se registra una sesión. El rating y la biblioteca pueden haber cambiado desde aquella búsqueda. Si no quedan candidatos disponibles, prepara una sesión nueva para actualizar los datos.

## Flujo para medir resultados

1. Pulsa **Empezar calentamiento** y juega libremente. También puedes omitir el calentamiento y pasar directamente a la captura. Cierra Etterna para guardar el perfil. Mantén el Tracker abierto.
2. Pulsa **Etterna cerrado · Preparar captura**. Se actualiza el perfil en Tracker y se instala temporalmente el exportador en el tema Rebirth. Espera a que termine. Se guarda una copia del archivo original. Si cancelas, usa **Restaurar tema y volver**.
3. Abre el mismo perfil en Etterna y permanece en selección de música sin jugar. Pulsa **Revisar y filtrar**. El proceso espera la exportación, restaura el tema, comprueba el inventario, revalida geometrías, calcula R32A y genera la selección R32B. Revisa los candidatos y pulsa **Confirmar e iniciar**. También puedes usar **Iniciar sin revisar** para mantener el flujo directo. Puede durar varios minutos. Espera a ver **Sesión en curso**.
4. Haz un intento por mapa al rate indicado. **Jugado** es provisional. La comprobación de scores determina si el intento se completó o falló. Si no hay score, usa **Omitido** (no iniciado), **Abandono** o **Fallo sin score**. Otro clic en la marca la deshace. Las marcas son borradores persistentes y se sellan en el cierre. El score único guardado tiene prioridad.
5. Cierra Etterna y pulsa **Comprobar scores**. Corrige los pendientes. No se cierra con scores ajenos, duplicados, fuera de ventana o sin correspondencia. Si la sesión es irrecuperable, **Archivar sin auditar** conserva los artefactos y deja el panel disponible para una nueva sesión.
6. Pulsa **Cerrar sesión** y confirma. Para obtener el informe prepara la captura final, abre Etterna en selección sin jugar y pulsa **Restaurar y auditar**. El resultado muestra la variación de Overall y la ruta del JSON.

## Filtros opcionales de la selección final

Mantén Etterna en selección de música sin jugar mientras revisas. Deja los campos vacíos para conservar la lista sin restricciones nuevas. **Aplicar filtros** vuelve a ordenar los candidatos admitidos por R32B con el mismo turno de estrategias, hasta 12 familias. La lista puede quedar más corta. **Restablecer lista y filtros** deshace también las retiradas. Los filtros solo afectan a la vista actual y se registran con la selección confirmada.

- La duración en segundos ya incluye el rate. Los tiempos visibles se redondean al segundo. Puedes filtrar por duración, MSD general, rate y número de mapas.
- **Omitir** descarta esa familia solo en la lista provisional y busca un reemplazo. Una vez iniciada la sesión experimental, **Omitido** queda registrado en el cierre.

La búsqueda original se conserva en candidates.json. El informe y el manifiesto finales registran el modo manual_preview_v1, los filtros y las familias retiradas. Separa estas sesiones de las comparaciones sin intervención manual. No se modifica el cálculo de rating.

## Datos y recuperación

Las sesiones se almacenan en `r33/<id>` junto a la base de datos del escritorio. El estado se publica en `r33/current.json`. No borres esos archivos ni las exportaciones de Save. Si se cierra la interfaz, vuelve a la pestaña para consultar el estado. Si el exportador sigue instalado, restáuralo desde la pestaña antes de cambiar de tema o instalación. Si el perfil cambia después de la captura inicial, restaura el tema, cierra Etterna y repite la captura. Nunca edites el manifiesto o los hashes.

El experimento requiere los informes R23 a R31, la caché R28, el analizador y `pruebasgpt/mina-live-geometry` existentes. Las rutas predeterminadas corresponden al experimento de diciembre. Si cambian los nombres, puedes definir un JSON local `pruebasgpt/r33-inputs.json` con las claves de INPUTS en `scripts/native_mina_r33.py` y rutas relativas a pruebasgpt. La clave opcional `local-cache` evita buscar la caché por su SHA-256. Se conservan las validaciones de origen.

La interfaz no arranca ni detiene el juego. El control de proceso comprueba el nombre Etterna.exe bajo Windows. No juegues mapas de calentamiento después de la captura. El protocolo usa una ventana de sesión y no prueba de manera independiente los intentos sin score. No cambia las estrategias del modelo ni activa recomendaciones en producción.

## Pruebas

Desde la raíz ejecuta `python -m unittest discover -s tests -p "test_desktop_sessions.py" -v`. En frontend, con dependencias instaladas, usa `npm run build`. Comprueba el flujo de Rebirth y la restauración del tema en Windows antes de usar los resultados en una validación nueva.
