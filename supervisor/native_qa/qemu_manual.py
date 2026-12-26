"""Launch only a verified retained manual overlay."""
from .qemu import launch


def launch_retained(directory, state, vm, memory, state_path, platform="windows", bootstrap_port=None):
    return launch(directory, state, vm, memory, state_path, platform, bootstrap_port, retained=True)
