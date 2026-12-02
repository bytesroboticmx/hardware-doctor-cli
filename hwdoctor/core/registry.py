from __future__ import annotations

from types import ModuleType

from ..collectors import battery, cpu, gpu, identity, memory, network, pci, storage, thermal

COMPONENTS: list[ModuleType] = [
    identity,
    cpu,
    memory,
    storage,
    thermal,
    battery,
    gpu,
    network,
    pci,
]


def all_components() -> list[ModuleType]:
    return list(COMPONENTS)


def component_ids() -> list[str]:
    return [module.ID for module in COMPONENTS]
