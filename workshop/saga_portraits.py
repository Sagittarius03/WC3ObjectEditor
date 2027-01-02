"""Render map models through ModelPreview with their own MDX portrait camera."""
import base64
import json
import math
import struct
import sys
import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from ui.model_preview import ModelPreview
from utils.settings import AppSettings


def camera(path):
    data = path.read_bytes()
    pos = 4
    while pos + 8 <= len(data):
        tag, size = struct.unpack_from('<4sI', data, pos)
        pos += 8
        if tag == b'CAMS' and size >= 120:
            x, y, z, fov, _, _, a, b, c = struct.unpack_from('<9f', data, pos + 84)
            distance = math.dist((x,y,z), (a,b,c))
            if distance > 1 and 0 < fov < math.pi:
                return [a,b,c], math.atan2(y-b,x-a), math.asin((z-c)/distance), distance, fov
        pos += size


def render(source, project, output, ids, archives, progress=None):
    app = QApplication.instance()
    panel = ModelPreview(source, archives, snapshot_only=True)
    panel.setAttribute(Qt.WA_DontShowOnScreen)
    panel.resize(440,440)
    panel.show()
    output.mkdir(parents=True,exist_ok=True)
    reply = []
    panel.snapshot_ready.connect(reply.append)
    def wait():
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline:
            app.processEvents()
            if reply:
                return reply.pop()
            time.sleep(.01)
        raise TimeoutError(path)
    models={o['id']:source/o['fields']['umdl'] for o in project['objects'] if o['table']=='w3u'}
    for i,raw in enumerate(ids):
        if progress and not progress(i,raw):break
        path = models[raw]
        if not path.resolve().is_relative_to(source.resolve()) or not path.is_file():continue
        portrait = path.with_name(path.stem+'_Portrait.mdx')
        if portrait.resolve().is_relative_to(source.resolve()) and portrait.is_file() and camera(portrait):
            path = portrait
        cam = camera(path)
        if not cam:
            if sys.stdout:print('Нет камеры',raw,path.name,flush=True)
            continue
        panel.load(str(path.relative_to(source)),snapshot=True)
        if not wait():continue
        target, yaw, pitch, distance, fov = cam
        # Match the native camera in the square editor viewport, including the FOV.
        data = path.read_bytes()
        if b'SEQS' not in data:continue
        start = data.index(b'SEQS')
        labels=[data[k:k+80].split(b'\0')[0].lower() for k in range(start+8,start+8+struct.unpack_from('<I',data,start+4)[0],132)]
        sequence = next((i for i,l in enumerate(labels) if l.startswith(b'portrait') and b'talk' not in l),next((i for i,l in enumerate(labels) if l.startswith(b'stand')),0))
        if path.stem.lower()=='mammothravagernew':
            target,yaw,pitch,distance,fov=[26,0,119],-.32,.18,140,.86
        if path.stem.lower().startswith(('wintermage','femaletaurenchieftain','hero_grida')):
            fov *= .80
        js = f"""(() => {{
          cancelAnimationFrame(frame); playing=false; frame=0;
          renderer.setSequence({sequence}); renderer.update(180); center={json.dumps(target)}; azimuth={yaw}; elevation={pitch};
          zoom={distance}/(3.2*radius); objectScale={math.tan(math.pi/8)/math.tan(fov/2)};
          renderer.setLightPosition([center[0]+150,center[1]-80,center[2]+120]);
          renderer.setLightColor([1.35,1.35,1.35]);
          draw(performance.now());
          return canvas.toDataURL("image/png").split(",")[1];
        }})()"""
        panel._view.page().runJavaScript(js, reply.append)
        (output/(raw+'.png')).write_bytes(base64.b64decode(wait()))
        if sys.stdout:print(raw,path.name,flush=True)
    panel.close()
    panel.deleteLater()


if __name__=='__main__':
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app=QApplication([])
    root=Path(sys.argv[1])
    project=json.loads((root/'Faction/project.json').read_text('utf-8-sig'))
    render(root/'Source',project,root/'Voiced/Portraits',sys.argv[2:],AppSettings().discovered_game_mpqs())

