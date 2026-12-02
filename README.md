# hwdoctor

Diagnóstico de hardware defectuoso para talleres, en Linux y **solo lectura**.
Recolecta señales de DMI/BIOS, CPU, memoria, almacenamiento (SMART SATA/NVMe y
eMMC), temperatura, batería, GPU, red y bus PCI/USB; aplica umbrales por perfil
y produce un veredicto con evidencia y recomendaciones.

## Requisitos

- Python >= 3.11
- Herramientas del sistema opcionales: `smartctl`, `lspci`, `lsusb`, `sensors`,
  `dmidecode`, `ethtool`, `iw`, `upower`, `journalctl`. Si faltan, los checks
  correspondientes se marcan como `UNAVAILABLE` en lugar de fallar.

## Instalación

```sh
python -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

## Uso

```sh
hwd doctor                          # comprobar la propia instalación
hwd scan                            # diagnóstico rápido (modo quick)
hwd scan -m full --all              # mostrar también los checks correctos
hwd scan --json informe.json --html informe.html
hwd scan --profile google-treeya    # forzar un perfil
hwd tui                             # panel interactivo (requiere TTY)
hwd history -n 10                   # últimas ejecuciones guardadas
hwd report [ID] -f json -o informe.json
hwd compare ID_ANTERIOR ID_POSTERIOR
hwd profiles                        # perfiles disponibles
hwd catalog                         # componentes y herramientas detectadas
```

Cada ejecución se guarda en `~/.local/share/hwdoctor/hwdoctor.db` (respeta
`XDG_DATA_HOME`). Usa `--no-save` para no persistirla.

### Veredictos y códigos de salida

| Veredicto | Significado | Código |
| --- | --- | --- |
| `APTO` | Todos los check computables pasan | 0 |
| `APTO_CON_AVISOS` | Solo avisos (`WARN`) | 0 |
| `REVISAR` | Fallos de severidad baja/media | 2 |
| `NO_APTO` | Fallo de severidad alta/crítica | 2 |
| `INCOMPLETO` | Demasiados checks no disponibles | 3 |

La puntuación (0-100) pondera la severidad de cada check; los estados
`UNAVAILABLE`/`SKIP` no penalizan, pero reducen la completitud.

## Perfiles

Los perfiles YAML ajustan umbrales y pueden declarar problemas conocidos. Se
buscan en `hwdoctor/profiles/` y en `~/.config/hwdoctor/profiles/`. El perfil
más específico que coincida con vendor/modelo/placa gana; también se puede
forzar con `--profile`. Consulta [docs/profiles.md](docs/profiles.md).

## Tests

```sh
.venv/bin/python -m pytest
```

## Limitaciones

Es una inspección pasiva: no ejecuta `badblocks`, `memtester` ni pruebas de
estrés. Un resultado `APTO` no sustituye esas pruebas ni el criterio de un
técnico. Algunos checks requieren `root` para leer `dmesg`, SMART o DMI.
