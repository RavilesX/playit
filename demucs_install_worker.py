# PlayIt - Reproductor de audio de escritorio con separación de pistas
# Copyright (C) 2025-2026  Ricardo Aviles Sanders
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

from base_worker import BaseInstallWorker
from i18n import tr
from platform_utils import (
    get_pip_cmd, get_python_cmd, IS_MAC, IS_LINUX, run_silent, get_apt_install_cmd,
    get_mac_venv_dir, get_mac_venv_python, get_mac_venv_create_cmd,
    get_linux_venv_dir, get_linux_venv_python,
)


def linux_venv_steps() -> list[dict]:
    """Pasos que dejan listo el venv propio de Linux (ver get_linux_venv_dir)."""
    steps = []
    # Mint/Ubuntu separan ensurepip en python3-venv; sin él el venv sale sin pip
    if run_silent(['python3', '-c', 'import ensurepip'], timeout=15).returncode != 0:
        steps.append({
            'cmd': get_apt_install_cmd('python3-venv'),
            'error_msg': tr('Error instalando Python'),
            'timeout': 300,
        })
    # Se repite sin problema sobre un venv existente y repara uno a medias
    steps.append({
        'cmd': ['python3', '-m', 'venv', str(get_linux_venv_dir())],
        'error_msg': tr('No se pudo crear el entorno Python para Demucs'),
        'timeout': 120,
    })
    return steps


class DemucsInstallWorker(BaseInstallWorker):
    def get_commands(self):
        commands = []

        if IS_MAC:
            # Demucs necesita torch con MPS funcional: se instala en un venv
            # dedicado arm64 nativo, aislado de cualquier python3 x86_64/Rosetta
            # que gane en el PATH (p. ej. Anaconda).
            python = str(get_mac_venv_python())
            if not get_mac_venv_dir().exists():
                venv_cmd = get_mac_venv_create_cmd()
                if not venv_cmd:
                    raise RuntimeError(tr(
                        "No se encontró un Python arm64 nativo de Homebrew para crear "
                        "el entorno de Demucs. Instale Python desde el menú primero."
                    ))
                commands.append({
                    'cmd': venv_cmd,
                    'error_msg': tr('No se pudo crear el entorno Python nativo (arm64) para Demucs'),
                    'timeout': 120,
                })
            pip = [python, '-m', 'pip']
            demucs_pkgs = ['torch', 'torchaudio', 'demucs']
        elif IS_LINUX:
            commands += linux_venv_steps()
            python = str(get_linux_venv_python())
            pip = [python, '-m', 'pip']
            demucs_pkgs = ['demucs']
        else:
            python = get_python_cmd()
            pip = get_pip_cmd()
            demucs_pkgs = ['demucs']

        commands += [
            {
                # numpy explícito: demucs 4.1.0 lo importa pero ya no lo declara
                # (antes llegaba vía openunmix); sin él falla al cargar el modelo.
                'cmd': [*pip, 'install', *demucs_pkgs, 'numpy'],
                'error_msg': tr('Error instalando Demucs'),
                # En Linux torch arrastra las librerías NVIDIA (varios GB)
                'timeout': 3600 if IS_LINUX else 600,
            },
            {
                'cmd': [python, '-m', 'demucs', '--help'],
                'error_msg': tr('No se pudo ejecutar demucs después de la instalación'),
                'timeout': 30,
                'optional': True,
            },
            {
                'cmd': [python, '-c',
                        'from demucs import pretrained; pretrained.get_model("htdemucs_ft")'],
                'error_msg': tr('Error descargando el modelo htdemucs_ft'),
                'timeout': 600,
            },
        ]
        return commands
