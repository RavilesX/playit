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
from demucs_install_worker import linux_venv_steps
from platform_utils import IS_LINUX, get_cuda_pytorch_install_cmd, get_linux_venv_python


class CudaInstallWorker(BaseInstallWorker):
    def get_commands(self):
        if IS_LINUX:
            # Mismo venv que Demucs, y con Demucs dentro: torch+CUDA suelto en
            # otro Python no lo usaría nadie
            pip = [str(get_linux_venv_python()), '-m', 'pip']
            return linux_venv_steps() + [
                {
                    'cmd': get_cuda_pytorch_install_cmd(pip),
                    'error_msg': tr('Error instalando PyTorch con CUDA'),
                    'timeout': 3600,
                },
                {
                    'cmd': [*pip, 'install', 'demucs', 'numpy'],
                    'error_msg': tr('Error instalando Demucs'),
                    'timeout': 3600,
                },
            ]
        return [
            {
                'cmd': get_cuda_pytorch_install_cmd(),
                'error_msg': tr('Error instalando PyTorch con CUDA'),
                'timeout': 600,
            },
        ]
