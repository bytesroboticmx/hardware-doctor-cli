# Perfiles de hardware

Un perfil es un archivo YAML (o JSON) con esta estructura:

```yaml
id: mi-portatil
description: Portatil de ejemplo
match:                      # expresiones regulares, ignoran mayusculas
  vendor: "^Fabrico$"
  model: "Modelo X"
  board: "Placa"            # opcional
thresholds:
  cpu_temp_warn: 85
  cpu_temp_fail: 100
  expect_fan: true
  fan_min_rpm: 200
  expect_battery: true
known_issues:
  - "El sensor de bateria no expone ciclos en este modelo."
```

## Resolución

- Se cargan los perfiles de `hwdoctor/profiles/` y de
  `~/.config/hwdoctor/profiles/` (configurable con `XDG_CONFIG_HOME`).
- `match` contiene patrones para `vendor`, `model` y `board`. Un perfil sin
  `match` no se selecciona automáticamente: sirve como plantilla o para usar con
  `hwd scan --profile <id>`.
- Si varios perfiles coinciden, gana el que tenga más claves en `match`.
- Los umbrales se fusionan con los de `default`; solo hay que declarar los que
  se cambian.
- `known_issues` se incluye en el informe terminal y HTML como
  "Problemas conocidos del perfil".

## Umbrales disponibles

| Clave | Uso |
| --- | --- |
| `cpu_temp_warn` / `cpu_temp_fail` | Temperatura máxima de CPU (°C) |
| `gpu_temp_warn` / `gpu_temp_fail` | Temperatura máxima de GPU (°C) |
| `disk_temp_warn` / `disk_temp_fail` | Temperatura de discos (°C) |
| `disk_realloc_warn` / `disk_realloc_fail` | Sectores reasignados |
| `disk_crc_warn` | Errores CRC de interfaz |
| `battery_health_warn` / `battery_health_fail` | Salud de batería (%) |
| `battery_cycles_warn` / `battery_cycles_fail` | Ciclos de batería |
| `ram_available_warn_pct` | RAM disponible mínima (%) |
| `expect_fan` / `fan_check_temp_c` / `fan_min_rpm` | Comportamiento esperado de ventiladores |
| `expect_battery` | Si el perfil espera una batería presente |
| `net_error_warn` / `net_drop_warn` | Errores y descartes de red |
