"use strict";

const canvas = document.querySelector("canvas");
const selectionBox = document.getElementById("selection-box");
const teamColors = [
    [1,.03,.03], [.1,.32,1], [.1,.88,.76], [.55,.15,.8], [1,.92,.12], [1,.52,.08],
    [.16,.87,.12], [1,.52,.75], [.65,.65,.65], [.56,.8,1], [.03,.52,.32], [.55,.29,.14]
];
let gl, bridge, grid, camera, floor, points, frame = 0;
let cx = 0, cy = 0, cz = 0, azimuth = -Math.PI/2, elevation = 0.92, distance = 35;
let clipDistance = 480;
let active = false, mode = "pan", brushSize = 1, square = false, hover;
let firstFrameSent = false;
let pointer = null, lastCell = "", lastEdit = 0, requestTimer, requested;
let lastViewSignature = "";
let places = [];
let layers = {terrain:true, water:true, doodads:true, units:true, lighting:true, grid:false};
const models = new Map();

function from64(value) {
    return Uint8Array.from(atob(value), char => char.charCodeAt(0));
}

function schedule() {
    if (active && !frame) frame = requestAnimationFrame(draw);
}

function markModelReady(key, model) {
    if (!model || model.readySent || model.loading.size) return;
    model.readySent = true;
    bridge.modelReady(key);
}

function shader(type, source) {
    const compiled = gl.createShader(type);
    gl.shaderSource(compiled, source);
    gl.compileShader(compiled);
    if (!gl.getShaderParameter(compiled, gl.COMPILE_STATUS)) {
        throw new Error(gl.getShaderInfoLog(compiled));
    }
    return compiled;
}

function program(vertex, fragment, names) {
    const result = gl.createProgram();
    const shaders = [shader(gl.VERTEX_SHADER, vertex), shader(gl.FRAGMENT_SHADER, fragment)];
    for (const item of shaders) gl.attachShader(result, item);
    gl.linkProgram(result);
    for (const item of shaders) gl.deleteShader(item);
    if (!gl.getProgramParameter(result, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(result));
    return { program: result, uniforms: Object.fromEntries(
        names.map(name => [name, gl.getUniformLocation(result, name)])) };
}

function bindFloats(vao, buffer, location, size, stride, offset) {
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.enableVertexAttribArray(location);
    gl.vertexAttribPointer(location, size, gl.FLOAT, false, stride, offset);
    gl.bindVertexArray(null);
}

function initGround() {
    const result = program(`#version 300 es
        layout(location=0) in vec3 point;
        layout(location=1) in float opacity;
        uniform mat4 view, projection;
        out vec3 world;
        out float wetness;
        void main() {
            world = point;
            wetness = opacity;
            gl_Position = projection * view * vec4(point, 1.0);
        }`, `#version 300 es
        precision highp float;
        precision highp int;
        precision highp sampler2DArray;
        precision highp usampler2D;
        in vec3 world;
        in float wetness;
        uniform sampler2DArray art;
        uniform int wideAtlases, missingAtlases;
        uniform usampler2D tileData;
        uniform ivec2 origin, dimensions;
        uniform vec2 pointer;
        uniform float radius;
        uniform bool square, waterLayer, lighting, gridLines;
        out vec4 outputColor;
        vec4 atlasColor(int layer, int mask, int variation, vec2 uv) {
            bool extended = (wideAtlases & (1 << layer)) != 0;
            int slot = mask;
            int halfOffset = 0;
            if (mask == 15 && extended && variation < 16) {
                slot = variation;
                halfOffset = 4;
            } else if (mask == 15 && extended && variation > 16) {
                slot = 0;
            }
            vec2 atlasCell = vec2(float(slot % 4 + halfOffset), float(slot / 4));
            return texture(art, vec3((atlasCell + mix(vec2(.017),vec2(.983),uv)) / vec2(8.,4.), float(layer)));
        }
        uvec4 tileAt(ivec2 cell) {
            return texelFetch(tileData, clamp(cell, ivec2(0), dimensions-1), 0);
        }
        vec3 groundColor(ivec2 cell, vec2 position) {
            uvec4 sw = tileAt(cell);
            int nw = int(tileAt(cell+ivec2(0,1)).r);
            int ne = int(tileAt(cell+ivec2(1,1)).r);
            int se = int(tileAt(cell+ivec2(1,0)).r);
            int south = int(sw.r);
            int base = min(min(nw,ne),min(south,se));
            vec2 uv = vec2(position.x,1.0-position.y);
            vec3 color = atlasColor(base,15,int(sw.g),uv).rgb;
            for (int layer = base+1; layer <= max(max(nw,ne),max(south,se)); layer++) {
                if (layer != nw && layer != ne && layer != south && layer != se) continue;
                int mask = (nw >= layer ? 8 : 0) + (ne >= layer ? 4 : 0)
                         + (south >= layer ? 2 : 0) + (se >= layer ? 1 : 0);
                vec4 over = atlasColor(layer,mask,int(sw.g),uv);
                if ((missingAtlases & (1 << layer)) != 0) {
                    over.a = mix(mix(south >= layer ? 1. : 0.,se >= layer ? 1. : 0.,position.x),
                                 mix(nw >= layer ? 1. : 0.,ne >= layer ? 1. : 0.,position.x),position.y);
                }
                color = mix(color,over.rgb,over.a);
            }
            return color;
        }
        void main() {
            vec2 p = world.xy - vec2(origin);
            ivec2 cell = ivec2(floor(p));
            vec3 color = waterLayer ? vec3(0.) : groundColor(cell,fract(p));
            vec3 normal = normalize(cross(dFdx(world), dFdy(world)));
            if (lighting) color *= .58 + .42 * max(0.0, dot(normal, normalize(vec3(-.43,-.55,1))));
            if (waterLayer) {
                if (wetness <= .005) discard;
                float depth = smoothstep(.025,.48,wetness);
                float wave = .5 + .25*sin(world.x*6.3 + world.y*9.7)
                                 + .25*sin(world.x*8.9 - world.y*4.1);
                vec3 shallows = vec3(.20,.39,.53);
                vec3 deepWater = vec3(.12,.15,.72);
                color = mix(shallows,deepWater,depth);
                color += vec3(.055,.075,.15) * (wave-.5);
            }
            if (!waterLayer) {
                uint mask = texelFetch(tileData, clamp(cell, ivec2(0), dimensions-1), 0).a;
                if ((mask & 2u) != 0u) color = mix(color, vec3(.96,.17,.31), .37);
                if ((mask & 4u) != 0u) color = mix(color, vec3(.25,.69,.94), .34);
                if ((mask & 8u) != 0u) color = mix(color, vec3(1.,.66,.19), .34);
            }
            if (gridLines && !waterLayer) {
                vec2 line = abs(fract(world.xy-.5)-.5) / max(fwidth(world.xy), vec2(.0001));
                color = mix(color, vec3(.76,.82,.83), (1.0-min(1.0,min(line.x,line.y)))*.43);
            }
            vec2 offset = abs(world.xy - pointer);
            float range = square ? max(offset.x,offset.y) : length(offset);
            float edge = max(.035, fwidth(range)*1.3);
            float ring = 1.0-smoothstep(edge, edge*2.7, abs(range-radius));
            if (radius > 0.0) color = mix(color, vec3(1.,.81,.37), ring*.92);
            float waterOpacity = mix(.48,.92,smoothstep(.015,.46,wetness));
            outputColor = vec4(color, waterLayer ? waterOpacity : 1.);
        }`, ["view","projection","art","tileData","origin","dimensions","pointer","radius","square","waterLayer","lighting","gridLines","wideAtlases","missingAtlases"]);
    result.art = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D_ARRAY, result.art);
    gl.texStorage3D(gl.TEXTURE_2D_ARRAY, 1, gl.RGBA8, 512, 256, 16);
    result.wideAtlases = 0;
    result.missingAtlases = 0;
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    result.tiles = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, result.tiles);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);

    result.ground = {}, result.water = {};
    for (const mesh of [result.ground, result.water]) {
        mesh.vao = gl.createVertexArray();
        mesh.buffer = gl.createBuffer();
        mesh.count = 0;
        bindFloats(mesh.vao, mesh.buffer, 0, 3, 16, 0);
        bindFloats(mesh.vao, mesh.buffer, 1, 1, 16, 12);
    }
    return result;
}

function initPoints() {
    const result = program(`#version 300 es
        layout(location=0) in vec3 point;
        layout(location=1) in vec3 color;
        layout(location=2) in float size;
        uniform mat4 view, projection;
        out vec3 tint;
        void main() {
            tint = color;
            gl_Position = projection * view * vec4(point, 1.0);
            gl_PointSize = size;
        }`, `#version 300 es
        precision mediump float;
        in vec3 tint;
        out vec4 outputColor;
        void main() {
            float d = length(gl_PointCoord - vec2(.5));
            if (d > .49) discard;
            outputColor = vec4(tint * (d > .32 ? .68 : 1.0), 1.0);
        }`, ["view","projection"]);
    result.vao = gl.createVertexArray();
    result.buffer = gl.createBuffer();
    bindFloats(result.vao, result.buffer, 0, 3, 28, 0);
    bindFloats(result.vao, result.buffer, 1, 3, 28, 12);
    bindFloats(result.vao, result.buffer, 2, 1, 28, 24);
    return result;
}

function uploadTile(index, color, encoded, extended) {
    let pixels = encoded ? from64(encoded) : null;
    const missing = pixels?.length !== 512*256*4;
    if (missing) {
        const rgba = [1,3,5].map(offset => parseInt(color.slice(offset,offset+2),16));
        rgba.push(255);
        pixels = new Uint8Array(512*256*4);
        for (let i=0; i<pixels.length; i+=4) pixels.set(rgba,i);
    }
    const bit = 1 << index;
    floor.wideAtlases = (floor.wideAtlases & ~bit) | (extended ? bit : 0);
    floor.missingAtlases = (floor.missingAtlases & ~bit) | (missing ? bit : 0);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D_ARRAY, floor.art);
    gl.texSubImage3D(gl.TEXTURE_2D_ARRAY, 0, 0, 0, index, 512, 256, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
    schedule();
}

function meshData(waterLayer) {
    const {x, y, w, h, elevation: ground, water, cells} = grid;
    const out = new Float32Array((w-1)*(h-1)*24);
    let next = 0;
    const corners = [[0,0],[1,0],[0,1],[1,0],[1,1],[0,1]];
    for (let row=0; row<h-1; row++) {
        for (let col=0; col<w-1; col++) {
            const i = row*w+col;
            let surface = 0;
            if (waterLayer) {
                const wet = [i,i+1,i+w,i+w+1].filter(v => cells[v*4+2]);
                if (!wet.some(v => water[v] > ground[v])) continue;
                surface = wet.reduce((sum,v) => sum+water[v],0) / wet.length;
            }
            for (const [dx,dy] of corners) {
                const vertex = i + dy*w + dx;
                const wet = cells[vertex*4+2] !== 0;
                const z = waterLayer ? (wet ? water[vertex] : surface) : ground[vertex];
                const depth = waterLayer && wet ? z-ground[vertex] : 0;
                out[next++] = x+col+dx;
                out[next++] = y+row+dy;
                out[next++] = z;
                out[next++] = Math.max(0, Math.min(.63, depth*1.28));
            }
        }
    }
    return out.subarray(0,next);
}

function loadGrid(json) {
    const data = JSON.parse(json);
    grid = {
        ...data, elevation: new Float32Array(from64(data.elevation).buffer),
        water: new Float32Array(from64(data.water).buffer), cells: from64(data.cells)
    };
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, floor.tiles);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8UI, grid.w, grid.h, 0, gl.RGBA_INTEGER, gl.UNSIGNED_BYTE, grid.cells);
    for (const [mesh,isWater] of [[floor.ground,false],[floor.water,true]]) {
        const vertices = meshData(isWater);
        gl.bindBuffer(gl.ARRAY_BUFFER,mesh.buffer);
        gl.bufferData(gl.ARRAY_BUFFER,vertices,gl.DYNAMIC_DRAW);
        mesh.count = vertices.length/4;
    }
    schedule();
    bridge.sceneReady();
}

function groundHeight(x,y) {
    if (!grid) return;
    const px=x-grid.x, py=y-grid.y, col=Math.floor(px), row=Math.floor(py);
    if (col<0 || row<0 || col>=grid.w-1 || row>=grid.h-1) return;
    const i=row*grid.w+col, fx=px-col, fy=py-row;
    const z=grid.elevation;
    if (fx+fy <= 1) return z[i]*(1-fx-fy)+z[i+1]*fx+z[i+grid.w]*fy;
    return z[i+1]*(1-fy)+z[i+grid.w]*(1-fx)+z[i+grid.w+1]*(fx+fy-1);
}

function cameraFor(aspect) {
    const ca=Math.cos(azimuth), sa=Math.sin(azimuth);
    const ce=Math.cos(elevation), se=Math.sin(elevation);
    const right=[-sa,ca,0], up=[-se*ca,-se*sa,ce], back=[ce*ca,ce*sa,se];
    const eye=[cx+distance*back[0],cy+distance*back[1],cz+distance*back[2]];
    const f=1/Math.tan(Math.PI/7), near=.06, far=clipDistance;
    const projection = new Float32Array([f/aspect,0,0,0,0,f,0,0,0,0,
        (far+near)/(near-far),-1,0,0,2*far*near/(near-far),0]);
    const sh=Math.sin(azimuth/2), ch=Math.cos(azimuth/2), sv=Math.sin(elevation/2), cv=Math.cos(elevation/2);
    return {right,up,back,eye,projection,aspect,f,quaternion:[sh*sv,-ch*sv,sh*cv,ch*cv]};
}

function viewMatrix(x=0,y=0,z=0,scale=1,angle=0) {
    const {right,up,back,eye}=camera;
    const rel=[x-eye[0],y-eye[1],z-eye[2]], c=Math.cos(angle), s=Math.sin(angle);
    const u=[c*scale,s*scale,0], v=[-s*scale,c*scale,0];
    return new Float32Array([
        dot(right,u),dot(up,u),dot(back,u),0, dot(right,v),dot(up,v),dot(back,v),0,
        right[2]*scale,up[2]*scale,back[2]*scale,0,
        dot(right,rel),dot(up,rel),dot(back,rel),1
    ]);
}

function drawTerrain(waterLayer) {
    const {uniforms:u}=floor;
    gl.disable(gl.CULL_FACE);
    gl.useProgram(floor.program);
    gl.uniformMatrix4fv(u.view,false,viewMatrix());
    gl.uniformMatrix4fv(u.projection,false,camera.projection);
    gl.uniform2i(u.origin,grid.x,grid.y);
    gl.uniform2i(u.dimensions,grid.w,grid.h);
    gl.uniform1i(u.waterLayer,waterLayer);
    gl.uniform1i(u.lighting,layers.lighting);
    gl.uniform1i(u.gridLines,layers.grid);
    gl.uniform1i(u.wideAtlases,floor.wideAtlases);
    gl.uniform1i(u.missingAtlases,floor.missingAtlases);
    gl.uniform2f(u.pointer,...(hover || [-1000,-1000]));
    const editable = hover && !["pan","select","move","place"].includes(mode);
    gl.uniform1f(u.radius,editable ? brushSize-.5 : 0);
    gl.uniform1i(u.square,square);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D_ARRAY,floor.art);
    gl.uniform1i(u.art,0);
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D,floor.tiles);
    gl.uniform1i(u.tileData,1);
    const mesh=waterLayer ? floor.water : floor.ground;
    gl.bindVertexArray(mesh.vao);
    gl.drawArrays(gl.TRIANGLES,0,mesh.count);
    gl.bindVertexArray(null);
}

function loadModel(key,encoded,replacementId,replacementPath) {
    try {
        const model = parseModel(from64(encoded));
        bindStaticGeometry(model);
        applyModelTextures(model,replacementId,replacementPath);
        if (!model.Sequences.length) model.Sequences.push({Name:"", Interval:[0,1]});
        const index = model.Sequences.findIndex(item => /^stand(?:\s+\d+)?$/i.test(item.Name.trim()));
        const renderer = new war3model.ModelRenderer(model);
        renderer.initGL(gl);
        renderer.setSequence(Math.max(0,index));
        renderer.update(0);
        const bounds = modelBounds(model);
        renderer.setLightPosition([-450,-620,1100]);
        const paths=[...new Set(model.Textures.map(texture=>texture.Image).filter(Boolean))];
        const instance={renderer,bounds,loading:new Set(paths),readySent:false};
        models.set(key,instance);
        if (paths.length) bridge.texturesNeeded(key,paths);
        else markModelReady(key,instance);
    } catch (error) {
        console.warn(String(error));
        bridge.modelFailed(key, String(error));
    }
    schedule();
}

function retireModels(keys) {
    for (const key of keys) {
        const model = models.get(key);
        if (!model) continue;
        models.delete(key);
        const renderer = model.renderer;
        for (const texture of Object.values(renderer.rendererData.textures)) gl.deleteTexture(texture);
        for (const field of ["vertexBuffer","normalBuffer","texCoordBuffer","groupBuffer",
            "tangentBuffer","indexBuffer","skinWeightBuffer","wireframeIndexBuffer"]) {
            for (const buffer of renderer[field] || []) if (buffer) gl.deleteBuffer(buffer);
        }
        renderer.destroy();
    }
    schedule();
}

function loadTexture(key,path,encoded) {
    const model=models.get(key);
    if (!model) return;
    if (!encoded) {
        const placeholder=new ImageData(new Uint8ClampedArray([150,158,168,255]),1,1);
        model.renderer.setTextureImageData(path,[placeholder]);
        model.loading.delete(path);
        markModelReady(key,model);
        schedule();
        return;
    }
    const image=new Image();
    image.onload=()=>{
        if (models.get(key)!==model) return;
        model.renderer.setTextureImage(path,image);
        model.loading.delete(path);
        markModelReady(key,model);
        schedule();
    };
    image.onerror=()=>loadTexture(key,path,"");
    image.src="data:image/png;base64,"+encoded;
}

function projectionPoint(x,y,z) {
    const relative=[x-camera.eye[0],y-camera.eye[1],z-camera.eye[2]];
    const depth=-dot(relative,camera.back);
    if (depth<.06) return;
    return [dot(relative,camera.right)*camera.f/(depth*camera.aspect),
        dot(relative,camera.up)*camera.f/depth,depth];
}

function drawObjects() {
    const markers=[];
    const visible = [];
    for (const entry of places) {
        const [x,y,z,,id] = entry;
        if (!layers[id.startsWith("d") ? "doodads" : "units"]) continue;
        const p = projectionPoint(x,y,z+.1);
        if (p && Math.abs(p[0])<=1.38 && Math.abs(p[1])<=1.38) visible.push([entry,p[2]]);
    }
    // Retain nearest models at the draw limit, then blend from far to near.
    visible.sort((a,b)=>a[1]-b[1]);
    for (let index=visible.length-1; index>=0; index--) {
        const [[x,y,z,key,,,owner,degrees,size,selected],depth] = visible[index];
        const color=teamColors[owner] || [.75,.77,.71];
        const model=models.get(key);
        if (!model || model.loading.size) {
            markers.push(x,y,z+.12,...(selected?[1,.77,.24]:color),selected?10:5);
            continue;
        }
        const {renderer}=model;
        try {
            const scale=size/128, angle=degrees*Math.PI/180;
            const cos=Math.cos(angle),sin=Math.sin(angle);
            const dx=camera.eye[0]-x,dy=camera.eye[1]-y;
            renderer.setTeamColor(color);
            renderer.setCamera([(dx*cos+dy*sin)/scale,(-dx*sin+dy*cos)/scale,
                (camera.eye[2]-z)/scale],camera.quaternion);
            renderer.setLightColor(selected ? [1.17,1.08,.75] : [1,1,1]);
            renderer.render(viewMatrix(x,y,z,scale,angle),camera.projection,{});
            if (selected) markers.push(x,y,z+.1,1,.77,.24,11);
        } catch (error) {
            console.warn(String(error));
            retireModels([key]);
        }
    }
    if (!markers.length) return;
    gl.disable(gl.BLEND);
    gl.depthMask(true);
    gl.useProgram(points.program);
    gl.uniformMatrix4fv(points.uniforms.view,false,viewMatrix());
    gl.uniformMatrix4fv(points.uniforms.projection,false,camera.projection);
    gl.bindBuffer(gl.ARRAY_BUFFER,points.buffer);
    gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(markers),gl.DYNAMIC_DRAW);
    gl.bindVertexArray(points.vao);
    gl.drawArrays(gl.POINTS,0,markers.length/7);
    gl.bindVertexArray(null);
}

function draw() {
    frame=0;
    if (!active) return;
    const ratio=Math.min(1.6,window.devicePixelRatio || 1);
    const width=Math.max(1,Math.round(canvas.clientWidth*ratio));
    const height=Math.max(1,Math.round(canvas.clientHeight*ratio));
    if (canvas.width!==width) canvas.width=width;
    if (canvas.height!==height) canvas.height=height;
    camera=cameraFor(width/height);
    sendViewBounds();
    gl.viewport(0,0,width,height);
    gl.enable(gl.DEPTH_TEST);
    gl.depthFunc(gl.LEQUAL);
    gl.depthMask(true);
    gl.disable(gl.BLEND);
    gl.clearColor(.09,.12,.16,1);
    gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
    if (!grid) return;
    if (layers.terrain) drawTerrain(false);
    drawObjects();
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
    gl.depthMask(false);
    if (layers.water) drawTerrain(true);
    gl.depthMask(true);
    gl.disable(gl.BLEND);
    if (!firstFrameSent) {
        firstFrameSent=true;
        bridge.firstFrame();
    }
}

function ndc(event) {
    const rect=canvas.getBoundingClientRect();
    return [(event.clientX-rect.left)*2/rect.width-1,1-(event.clientY-rect.top)*2/rect.height];
}

function pickGround(event) {
    if (!grid || !camera) return;
    const [x,y]=ndc(event);
    return pickGroundNdc(x,y);
}

function pickGroundNdc(x,y) {
    if (!grid || !camera) return;
    const dir=camera.back.map((value,i)=>-value+camera.right[i]*x*camera.aspect/camera.f+camera.up[i]*y/camera.f);
    const eye=camera.eye;
    const at=t=>eye.map((value,i)=>value+t*dir[i]);
    const above=t=>{
        const [px,py,pz]=at(t), height=groundHeight(px,py);
        return height===undefined ? undefined : pz-height;
    };
    let last=0;
    const max=Math.min(350,distance*4+20);
    for (let t=.08; t<max; t+=Math.max(.15,t*.026)) {
        const value=above(t);
        if (value===undefined) continue;
        if (value <= 0) {
            let lo=last,hi=t;
            for (let step=0;step<9;step++) {
                const mid=(lo+hi)/2, h=above(mid);
                if (h===undefined || h>0) lo=mid;
                else hi=mid;
            }
            return at(hi).slice(0,2);
        }
        last=t;
    }
}

function sendViewBounds() {
    if (!bridge || !grid || !camera) return;
    const signature=[cx,cy,cz,azimuth,elevation,distance,canvas.clientWidth,canvas.clientHeight].join("|");
    if (signature===lastViewSignature) return;
    lastViewSignature=signature;
    const points=[[-1,-1],[1,-1],[1,1],[-1,1]]
        .map(([x,y])=>pickGroundNdc(x,y)).filter(Boolean);
    if (points.length<2) {
        bridge.viewBounds("null");
        return;
    }
    const xs=points.map(point=>point[0]), ys=points.map(point=>point[1]);
    bridge.viewBounds(JSON.stringify([
        Math.min(...xs),Math.min(...ys),Math.max(...xs),Math.max(...ys)
    ]));
}

function pickObject(event) {
    const [nx,ny]=ndc(event);
    let best,bestDepth=Infinity;
    for (const entry of places) {
        const [x,y,z,id,key,,, ,size]=entry;
        if (!layers[key.startsWith("d") ? "doodads" : "units"]) continue;
        const model=models.get(id);
        const radius=model ? Math.min(3.1,model.bounds.radius*size/128) : .22;
        const point=projectionPoint(x,y,z+(model ? model.bounds.center[2]*size/128 : .1));
        if (!point || point[2]>=bestDepth) continue;
        const r=Math.max(7/canvas.clientHeight,radius*camera.f/point[2]);
        if (Math.hypot((nx-point[0])*camera.aspect,ny-point[1])>r) continue;
        const under=groundHeight(x,y);
        if (under!==undefined && z+radius<under) continue;
        best=entry;
        bestDepth=point[2];
    }
    return best;
}

function requestRegion(force=false) {
    if (!grid) return;
    const half=Math.max(18,Math.ceil(distance*.94));
    if (!force && requested && Math.abs(requested[0]-cx)<9
        && Math.abs(requested[1]-cy)<9 && Math.abs(requested[2]-half)<10) return;
    clearTimeout(requestTimer);
    requestTimer=setTimeout(()=>{
        requested=[cx,cy,half];
        bridge.region(cx,cy,half);
    },75);
}

function applyBrush(event,begin) {
    const point=pickGround(event);
    if (!point) return;
    hover=point;
    const cell=point.map(Math.floor).join(",");
    if (!begin && cell===lastCell) return;
    if (!begin && performance.now()-lastEdit<25) return;
    lastEdit=performance.now();
    lastCell=cell;
    bridge.editTerrain(point[0],point[1],begin || !pointer.started);
    pointer.started=true;
}

function navigation(event) {
    const dx=event.clientX-pointer.x,dy=event.clientY-pointer.y;
    pointer.x=event.clientX;
    pointer.y=event.clientY;
    if (pointer.orbit) {
        azimuth-=dx*.008;
        elevation=Math.max(.31,Math.min(1.50,elevation+dy*.008));
    } else {
        const step=distance*.96/Math.max(1,canvas.clientHeight);
        panCamera(-dx*step, -dy*step/Math.sin(elevation));
    }
}

function panCamera(right, forward) {
    cx+=right*camera.right[0]+forward*Math.cos(azimuth);
    cy+=right*camera.right[1]+forward*Math.sin(azimuth);
    if (grid) {
        cx=Math.max(.01,Math.min(grid.bounds[0]-.01,cx));
        cy=Math.max(.01,Math.min(grid.bounds[1]-.01,cy));
        cz=groundHeight(cx,cy) ?? cz;
    }
    requestRegion();
    schedule();
}

canvas.tabIndex=0;
canvas.addEventListener("keydown",event=>{
    if (!active || !camera) return;
    const step=distance*(event.shiftKey ? .12 : .045);
    const direction={
        ArrowLeft:[-step,0], ArrowRight:[step,0],
        ArrowUp:[0,step], ArrowDown:[0,-step],
    }[event.key];
    if (!direction) return;
    event.preventDefault();
    panCamera(...direction);
});

canvas.addEventListener("contextmenu",event=>event.preventDefault());
canvas.addEventListener("pointerdown",event=>{
    if (!active || !camera || pointer) return;
    canvas.focus({preventScroll:true});
    if (event.button===1) {
        event.preventDefault();
        azimuth=-Math.PI/2;
        elevation=.92;
        schedule();
        return;
    }
    canvas.setPointerCapture(event.pointerId);
    pointer={id:event.pointerId,button:event.button,
        orbit:(event.button===2 && event.ctrlKey) || (event.button===0 && event.shiftKey && mode!=="select"),
        x:event.clientX,y:event.clientY,startX:event.clientX,startY:event.clientY,
        additive:event.ctrlKey || event.shiftKey,selectRect:false,started:false};
    lastCell="";
    if (event.button!==0 || (event.shiftKey && mode!=="select") || mode==="pan") return;
    if (mode!=="select") applyBrush(event,true);
    schedule();
});
canvas.addEventListener("pointermove",event=>{
    if (!camera || !active) return;
    if (pointer && event.pointerId===pointer.id) {
        if (mode==="select" && pointer.button===0 && !pointer.orbit) {
            const dx=event.clientX-pointer.startX, dy=event.clientY-pointer.startY;
            if (Math.hypot(dx,dy)>4) {
                pointer.selectRect=true;
                const bounds=canvas.getBoundingClientRect();
                const left=Math.min(pointer.startX,event.clientX)-bounds.left;
                const top=Math.min(pointer.startY,event.clientY)-bounds.top;
                selectionBox.style.display="block";
                selectionBox.style.left=`${left}px`;
                selectionBox.style.top=`${top}px`;
                selectionBox.style.width=`${Math.abs(dx)}px`;
                selectionBox.style.height=`${Math.abs(dy)}px`;
            }
        } else if (mode==="move" && pointer.button===0 && !pointer.orbit) {
            const point=pickGround(event);
            if (point) bridge.editTerrain(...point,false);
        } else if (pointer.button!==0 || pointer.orbit || mode==="pan") {
            navigation(event);
        } else if (!["select","place","move"].includes(mode)) {
            applyBrush(event,false);
        }
    } else if (!pointer) {
        hover=pickGround(event);
        if (hover && performance.now()-lastEdit>75) {
            bridge.hoverTerrain(...hover);
            lastEdit=performance.now();
        }
        canvas.title=mode==="select" ? (pickObject(event)?.[5] || "") : "";
    }
    schedule();
});
function release(event, canceled=false) {
    if (pointer?.id!==event.pointerId) return;
    const current=pointer;
    if (!canceled && mode==="select" && current.button===0 && !current.orbit) {
        const additive=current.additive;
        if (current.selectRect) {
            const a=ndc({clientX:current.startX,clientY:current.startY});
            const b=ndc({clientX:event.clientX,clientY:event.clientY});
            const x0=Math.min(a[0],b[0]), x1=Math.max(a[0],b[0]);
            const y0=Math.min(a[1],b[1]), y1=Math.max(a[1],b[1]);
            const keys=[];
            for (const entry of places) {
                const [x,y,z,,key]=entry;
                if (!layers[key.startsWith("d") ? "doodads" : "units"]) continue;
                const p=projectionPoint(x,y,z+.1);
                if (p && p[0]>=x0 && p[0]<=x1 && p[1]>=y0 && p[1]<=y1) keys.push(key);
            }
            bridge.selectObjects(JSON.stringify(keys),additive);
        } else {
            const entry=pickObject(event);
            bridge.selectObjects(JSON.stringify(entry ? [entry[4]] : []),additive);
        }
    }
    selectionBox.style.display="none";
    pointer=null;
}
canvas.addEventListener("pointerup",event=>release(event));
canvas.addEventListener("pointercancel",event=>release(event,true));
canvas.addEventListener("lostpointercapture",event=>release(event,true));
canvas.addEventListener("dblclick",event=>{
    if (!active || mode!=="select") return;
    const entry=pickObject(event);
    if (entry) bridge.editObject(entry[4]);
});
canvas.addEventListener("pointerleave",()=>{ if (!pointer) { hover=undefined; schedule(); } });
canvas.addEventListener("wheel",event=>{
    if (!active || !camera) return;
    event.preventDefault();
    if (event.ctrlKey) {
        clipDistance=Math.max(distance+4,Math.min(640,clipDistance*Math.exp(event.deltaY*.002)));
    } else {
        distance=Math.max(4,Math.min(112,distance*Math.exp(event.deltaY*.001)));
        clipDistance=Math.max(clipDistance,distance+4);
        requestRegion();
    }
    schedule();
},{passive:false});
new ResizeObserver(schedule).observe(canvas);
canvas.addEventListener("webglcontextlost",event=>{
    event.preventDefault();
    active=false;
    bridge?.engineError("Контекст WebGL потерян.");
});
new QWebChannel(qt.webChannelTransport,channel=>{
    bridge=channel.objects.preview;
    try {
        gl=canvas.getContext("webgl2",{alpha:false,antialias:true});
        if (!gl) throw new Error("Требуется WebGL 2.");
        floor=initGround();
        points=initPoints();
        bridge.camera.connect((x,y,z)=>{
            cx=x; cy=y; cz=z; distance=35; requested=[x,y,34]; hover=undefined;
            schedule();
        });
        bridge.grid.connect(loadGrid);
        bridge.layers.connect(value=>{layers=JSON.parse(value);schedule();});
        bridge.tile.connect(uploadTile);
        bridge.placements.connect(json=>{places=JSON.parse(json);schedule();});
        bridge.controls.connect((tool,radius,isSquare)=>{
            mode=tool; brushSize=radius; square=isSquare;
            canvas.style.cursor=mode==="pan" ? "grab" : "crosshair";
            schedule();
        });
        bridge.visible.connect(value=>{active=value;schedule();});
        bridge.model.connect(loadModel);
        bridge.retire.connect(raw=>retireModels(JSON.parse(raw)));
        bridge.texture.connect(loadTexture);
        bridge.pageReady();
    } catch (error) {
        bridge.engineError(String(error));
    }
});
