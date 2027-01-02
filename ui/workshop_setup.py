"""Локальное развёртывание Мастерской. Никаких загрузок до согласия пользователя."""
from pathlib import Path
import ctypes, hashlib, json, os, re, shutil, socket, subprocess, sys, tempfile, time, urllib.request, zipfile
from datetime import datetime

ROOT = Path('F:/WC3-AI-Setup') if Path('F:/').is_dir() else Path(os.environ.get('LOCALAPPDATA', Path.home()))/'WC3-AI-Setup'
OFFLINE = ('Runtime', 'Assistant', 'Vulkan')
KIT = Path(__file__).resolve().parents[1] / 'workshop'
OLLAMA_URL = 'https://github.com/ollama/ollama/releases/download/v0.40.26/ollama-windows-amd64.zip'
SD_URL = 'https://huggingface.co/ByteDance/SDXL-Lightning/resolve/main/sdxl_lightning_4step.safetensors'
DIGESTS = {
    'Runtime': 'eb3bf3f319d5ebf923f545d35ddaa242a3fa3eefe96fb01d44fab836399a8735',
    'Assistant': '4912f7ad285d85fc65d58be1aded77510839ad02ccdf3c3b49622525ef485f29',
    'Vulkan': '8deed846e8ca3d3aff009f64bbde37b23719b9484e8fd091382640bfecce694a',
    'Ollama': '29af00634c3e9122d0c48bc4973b96b5a1fd62ce359b0a25043c36c522bfc891',
    'SDXL': 'e0d996ee0013e79d9d3561f50fcafb9a17e3ff07b780358e3b66d67932c4d490',
}
LABELS = {
    'Assistant': 'Мастерская, StormLib, редактор объектов и JASS',
    'Runtime': 'Python, PySide6 и библиотеки',
    'Ollama': 'Ollama  •  локальный сервер',
    'qwen3.5:4b': 'Qwen 3.5 4B  •  карты и изображения',
    'Vulkan': 'stable-diffusion.cpp  •  Vulkan',
    'SDXL': 'SDXL Lightning  •  рисунки и иконки',
    'gemma4:12b': 'Gemma 4 12B  •  дополнительная модель',
}
DOWNLOAD = {'Ollama': 1.82, 'qwen3.5:4b': 3.33, 'SDXL': 6.94, 'gemma4:12b': 8.03}

def supports(action, states):
    required = ['Assistant', 'Runtime']
    if action in ('chat','icons','faction'):
        required.extend(['Ollama','qwen3.5:4b'])
    if action == 'icons':
        required.extend(['Vulkan','SDXL'])
    return all(states[k] for k in required)


def runtime(root):
    v = root/'env'
    portable = root/'Runtime'
    for d, exe in [(portable, portable/'pythonw.exe'), (v, v/'Scripts/pythonw.exe')]:
        if not exe.is_file() or not exe.with_name("python.exe").is_file():
            continue
        if d == v:
            cfg = v/'pyvenv.cfg'
            if not cfg.exists():
                continue
            m = re.search(r'(?im)^home\s*=\s*(.+)$', cfg.read_text(encoding='utf8'))
            if not m or not (Path(m[1].strip())/'python313.dll').is_file():
                continue
        elif not (d/'python313.dll').is_file():
            continue
        if all((d/'Lib/site-packages'/n).exists() for n in (
                'PySide6/QtWidgets.pyd', 'shiboken6', 'PIL', 'requests', 'psutil', 'numpy',
                'openpyxl', 'docx', 'pypdf', 'texture2ddecoder')):
            return exe

def has_model(root, model):
    name, tag = model.split(':')
    try:
        manifest = json.loads((root/'models/manifests/registry.ollama.ai/library'/name/tag).read_bytes())
        def present(d):
            if not re.fullmatch(r'sha256:[0-9a-f]{64}', d['digest']):
                return False
            f = root/'models/blobs'/d['digest'].replace(':', '-')
            return f.stat().st_size == d['size']
        return bool(manifest['layers']) and all(present(d) for d in [manifest['config'], *manifest['layers']])
    except (OSError, ValueError, TypeError, KeyError):
        return False

def components(root=ROOT):
    art = root/'Graphics'
    def files(folder, names):
        return all((folder/n).is_file() and (folder/n).stat().st_size for n in names)
    def size(name, expected):
        p = art/name
        return p.is_file() and p.stat().st_size == expected
    try:
        brief = b"'brief'" in (root/'Assistant/care_ui.py').read_bytes()
    except OSError:
        brief = False
    return {
        'Assistant': brief and files(root/'Assistant', ('local_ai.py', 'assistant_engine.py', 'map_care.py', 'warcraft.py',
            'wc3_objects.py', 'factions.py', 'full_roster.py', 'designer.py', 'north.py', 'game.py', 'workspace_tools.py',
            'StormLib.dll', 'wc3_metadata.db', 'jass/pjass.exe', 'jass/Blizzard.j', 'jass/common.j', 'jass/TriggerData.txt',
            'jass/clijasshelper.exe', 'jass/sfmpq.dll', 'core/trigger_project.py', 'utils/blp.py',
            'care_ui.py', 'jass/jasshelper.conf', 'portrait_batch.py', 'frames/BTN.png', 'frames/DISBTN.png')),
        'Runtime': bool(runtime(root)),
        'Ollama': files(root/'Ollama', ['ollama.exe']) and (root/'Ollama/lib').is_dir(),
        'qwen3.5:4b': has_model(root, 'qwen3.5:4b'),
        'Vulkan': files(art, ('sd-cli.exe', 'ggml-vulkan.dll', 'stable-diffusion.dll', 'ggml.dll', 'ggml-base.dll')),
        'SDXL': size('Lightning-Q5.gguf', 3077832608) or size('sdxl_lightning_4step.safetensors', 6938040682),
        'gemma4:12b': has_model(root, 'gemma4:12b'),
    }

def spawn(args, **kwargs):
    # Don't pass PyInstaller's private Qt/Python DLL search path to a separate Python.
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT='1', PYTHONUTF8='1')
    for key in ('PYTHONHOME','PYTHONPATH','QT_PLUGIN_PATH','QT_QPA_PLATFORM_PLUGIN_PATH'):
        env.pop(key, None)
    env.update(kwargs.pop('env', {}))
    frozen = getattr(sys, 'frozen', False)
    try:
        if frozen:
            ctypes.windll.kernel32.SetDllDirectoryW(None)
        return subprocess.Popen([str(a) for a in args], env=env, creationflags=0x08000000, **kwargs)
    finally:
        if frozen:
            ctypes.windll.kernel32.SetDllDirectoryW(str(sys._MEIPASS))

def verify(path, label):
    with path.open('rb') as f:
        digest = hashlib.file_digest(f, 'sha256').hexdigest()
    if digest != DIGESTS[label]:
        raise ValueError('Не совпала контрольная сумма пакета ' + label + '. Установка прервана.')

def download(url, path, label, status):
    if path.is_file():
        try:
            verify(path, label)
            return path
        except ValueError:
            pass
    temp = path.with_suffix('.part')
    for attempt in range(4):
        try:
            start = temp.stat().st_size if temp.exists() else 0
            request = urllib.request.Request(url, headers={'Range': f'bytes={start}-'} if start else {})
            with urllib.request.urlopen(request, timeout=100) as r:
                if r.status != 206:
                    start = 0
                if start and not r.headers.get('Content-Range','').startswith(f'bytes {start}-'):
                    raise ValueError('Сервер вернул неверную часть файла')
                with temp.open('ab' if start else 'wb') as f:
                    while data := r.read(2**20):
                        f.write(data)
                        if f.tell()//2**20 % 16 == 0:
                            status(f'{label}   •   {f.tell()/1e9:.2f} ГБ')
            verify(temp, label)
            temp.replace(path)
            return path
        except ValueError:
            temp.unlink(missing_ok=True)
            raise
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2)

def install_pack(root, key, archive, status):
    status('Проверка и распаковка  •  ' + key)
    verify(archive, key)
    target = root / {'Assistant':'', 'Runtime':'Runtime', 'Vulkan':'Graphics', 'Ollama':'Ollama'}[key]
    target.mkdir(exist_ok=True)
    backup = root/'Backups'/('setup_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    with tempfile.TemporaryDirectory(dir=root/'Temp') as tmp, zipfile.ZipFile(archive) as z:
        z.extractall(tmp)
        for p in Path(tmp).rglob('*'):
            if not p.is_file():
                continue
            out = target/p.relative_to(tmp)
            if not out.resolve().is_relative_to(root.resolve()):
                raise ValueError('Выход за пределы каталога установки')
            out.parent.mkdir(parents=True, exist_ok=True)
            if out.exists():
                old = backup/out.relative_to(root)
                old.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(out, old)
            p.replace(out)

def pull(root, models, status):
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        host = '127.0.0.1:'+str(s.getsockname()[1])
    env = dict(OLLAMA_MODELS=str(root/'models'), OLLAMA_HOST=host, OLLAMA_NO_CLOUD='1')
    exe = root/'Ollama/ollama.exe'
    with (root/'Temp/setup-ollama.log').open('ab') as log:
        proc = spawn([exe, 'serve'], env=env, stdout=log, stderr=log, cwd=exe.parent)
        try:
            for _ in range(120):
                if proc.poll() is not None:
                    raise RuntimeError('Не запустился сервер установки Ollama.')
                try:
                    with socket.create_connection(('127.0.0.1', int(host.split(':')[1])), timeout=1):
                        break
                except OSError:
                    time.sleep(.5)
            else:
                raise TimeoutError('Ollama не отвечает.')
            for model in models:
                status('Загрузка через Ollama  •  '+model)
                with spawn([exe, 'pull', model], env=env, stdout=log, stderr=log, cwd=exe.parent) as task:
                    if task.wait() or not has_model(root,model):
                        raise RuntimeError('Загрузка не завершена. Журнал в '+str(log.name))
        finally:
            proc.terminate()
            proc.wait(timeout=30)

def install(selected, status, root=ROOT, kit=KIT):
    root.mkdir(exist_ok=True, parents=True)
    for d in ('Temp','Workspace','Images','Chats','Backups','models','Graphics'):
        (root/d).mkdir(exist_ok=True)
    missing = [k for k,v in components(root).items() if not v and k in selected]
    if shutil.disk_usage(root).free < (1+sum(DOWNLOAD.get(k,0) for k in missing)+(4.5 if 'Ollama' in missing else 0))*1e9:
        raise RuntimeError('Недостаточно места на диске '+root.drive)
    for key in ('Runtime','Assistant','Vulkan','Ollama'):
        if key in missing:
            archive = download(OLLAMA_URL, root/'Temp/Ollama.zip', key, status) if key=='Ollama' else kit/(key+'.zip')
            install_pack(root, key, archive, status)
    models = [k for k in missing if ':' in k]
    if models:
        pull(root, models, status)
    if 'SDXL' in missing:
        download(SD_URL, root/'Graphics/sdxl_lightning_4step.safetensors', 'SDXL', status)
    failed = [k for k,v in components(root).items() if k in selected and not v]
    if failed:
        raise RuntimeError('Не удалось установить ' + ', '.join(failed))
    status('Компоненты проверены. Можно открыть Мастерскую.')
