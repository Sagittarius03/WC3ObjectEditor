"use strict";

const canvas = document.querySelector("canvas");
const renderCanvas = document.createElement("canvas");
const display = canvas.getContext("2d");
renderCanvas.className = "terrain-output";
let directOutput = false;
const selectionBox = document.getElementById("selection-box");
const teamColors = [
    [1,.03,.03], [.1,.32,1], [.1,.88,.76], [.55,.15,.8], [1,.92,.12], [1,.52,.08],
    [.16,.87,.12], [1,.52,.75], [.65,.65,.65], [.56,.8,1], [.03,.52,.32], [.55,.29,.14],
    [.61,0,0], [0,0,.76], [0,.92,1], [.75,0,1], [.92,.8,.53], [.97,.64,.55],
    [.75,1,.5], [.86,.73,.92], [.16,.16,.16], [.92,.94,1], [0,.47,.12], [.64,.44,.2]
];
const startRadius=235/128;
let gl, bridge, grid, camera, floor, points, editorBlocks, frame = 0;
let cx = 0, cy = 0, cz = 0, azimuth = -Math.PI/2, elevation = 0.92, distance = 35;
let savedCamera;
let clipDistance = 640;
const maxRegionRadius=192, baseRegionRadius=64;
let sceneHeight=0, sceneRoll=0, sceneFov=0, sceneFar=0;
let cinematicViewport = false, sceneTool = "", active = false, mode = "pan", brushSize = 1, square = false, hover;
let initialRenderRequested = false, initialFrameComplete = false;
let pointer = null, lastCell = "", lastEdit = 0, requestTimer, requested;
let lastViewSignature = "", lastBoundsUpdate = 0, lastHoverUpdate = 0;
let lastAnimationUpdate = 0, needsAnimationFrame = false, animationTimer = 0;
let lightCacheKey;
let interactiveUntil = 0, settleTimer;
let places = [];
let placesByKey = new Map();
let layers = {terrain:true, water:true, doodads:true, units:true, lighting:true, grid:false, blight:true, boundary:true};
const models = new Map();
const unavailableModels = new Set();

function from64(value) {
    if (Uint8Array.fromBase64) return Uint8Array.fromBase64(value);
    const bytes = atob(value);
    const result = new Uint8Array(bytes.length);
    for (let i = 0; i < bytes.length; i++) result[i] = bytes.charCodeAt(i);
    return result;
}

function schedule() {
    if (!active || frame || (!initialRenderRequested && !initialFrameComplete)) return;
    clearTimeout(animationTimer);
    animationTimer=0;
    frame = requestAnimationFrame(()=>{
        try {
            draw();
        } catch (error) {
            active=false;
            bridge.engineError(String(error));
        }
    });
}

function scheduleAnimation() {
    if (!layers.windows || pointer || performance.now()<interactiveUntil) {
        schedule();
        return;
    }
    if (!animationTimer) animationTimer=setTimeout(schedule,25);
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

function initEditorBlocks() {
    const result = program(`#version 300 es
        layout(location=0) in vec3 corner;
        layout(location=1) in vec2 faceUV;
        layout(location=2) in float faceLight;
        layout(location=3) in vec3 origin;
        layout(location=4) in vec3 size;
        layout(location=5) in vec2 rotation;
        layout(location=6) in float errorModel;
        uniform mat4 view, projection;
        out vec2 uv;
        flat out float light;
        flat out float failed;
        void main() {
            vec3 p = corner * size;
            p.xy = mat2(rotation.x, rotation.y, -rotation.y, rotation.x) * p.xy;
            gl_Position = projection * view * vec4(origin + p, 1.);
            uv = faceUV;
            light = faceLight;
            failed = errorModel;
        }`, `#version 300 es
        precision mediump float;
        in vec2 uv;
        flat in float light;
        flat in float failed;
        out vec4 color;
        void main() {
            vec2 cell = floor(clamp(uv, 0., .999) * 5.);
            bool dark = mod(cell.x + cell.y, 2.) > .5;
            vec3 pigment = failed > .5 ? vec3(.30, .94, .15) : vec3(.77, .19, .65);
            color = vec4((dark ? vec3(.065, .050, .075) : pigment) * light, failed > .5 ? 1. : .27);
        }`, ["view","projection"]);
    const vertices=[];
    for (const [axis,side,light] of [[0,0,.69],[0,1,.79],[1,0,.78],[1,1,.90],[2,0,.56],[2,1,1]]) {
        for (const [u,v] of [[0,0],[1,0],[1,1],[0,0],[1,1],[0,1]]) {
            const corner=[];
            corner[axis]=side;
            corner[(axis+1)%3]=u;
            corner[(axis+2)%3]=v;
            vertices.push(corner[0]-.5,corner[1]-.5,corner[2],u,v,light);
        }
    }
    result.vao=gl.createVertexArray();
    const mesh=gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER,mesh);
    gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(vertices),gl.STATIC_DRAW);
    bindFloats(result.vao,mesh,0,3,24,0);
    bindFloats(result.vao,mesh,1,2,24,12);
    bindFloats(result.vao,mesh,2,1,24,20);
    result.instances=gl.createBuffer();
    for (const [attribute,size,offset] of [[3,3,0],[4,3,12],[5,2,24],[6,1,32]]) {
        bindFloats(result.vao,result.instances,attribute,size,36,offset);
        gl.bindVertexArray(result.vao);
        gl.vertexAttribDivisor(attribute,1);
        gl.bindVertexArray(null);
    }
    return result;
}

function drawEditorBlocks(instances, transparent=false) {
    if (!instances.length) return;
    if (transparent) {
        gl.enable(gl.BLEND);
        gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
    } else gl.disable(gl.BLEND);
    gl.disable(gl.CULL_FACE);
    gl.depthMask(!transparent);
    gl.enable(gl.DEPTH_TEST);
    gl.useProgram(editorBlocks.program);
    gl.uniformMatrix4fv(editorBlocks.uniforms.view,false,viewMatrix());
    gl.uniformMatrix4fv(editorBlocks.uniforms.projection,false,camera.projection);
    gl.bindBuffer(gl.ARRAY_BUFFER,editorBlocks.instances);
    gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(instances),gl.DYNAMIC_DRAW);
    gl.bindVertexArray(editorBlocks.vao);
    gl.drawArraysInstanced(gl.TRIANGLES,0,36,instances.length/9);
    gl.depthMask(true);
    gl.disable(gl.BLEND);
    gl.bindVertexArray(null);
}

function initGround() {
    const result = program(`#version 300 es
        layout(location=0) in vec3 point;
        layout(location=1) in float opacity;
        layout(location=2) in vec2 gradient;
        out vec3 surfaceNormal;
        uniform mat4 view, projection;
        out vec3 world;
        out float wetness;
        void main() {
            surfaceNormal = vec3(-gradient, 1.0);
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
        in vec3 surfaceNormal;
        uniform sampler2DArray art;
        uniform sampler2D waterArt;
        uniform bool hasWaterArt;
        uniform int wideAtlases, missingAtlases;
        uniform usampler2D tileData, pathData;
        uniform vec3 sceneTint, sunDirection;
        uniform float daylight;
        uniform bool hasLightProfile;
        uniform vec3 skyAmbient, skySun;
        uniform int lightCount;
        uniform vec4 lightPosition[16], lightColor[16], lightAmbient[16], lightDirection[16];
        uniform ivec2 origin, dimensions;
        uniform vec2 pointer;
        uniform vec4 playable;
        uniform float radius;
        uniform bool square, waterLayer, lighting, gridLines, showBlight, showBoundary, showRamps, showPaths;
        out vec4 outputColor;
        vec2 atlasDx, atlasDy;
        vec4 atlasColor(int layer, int mask, int variation, vec2 uv) {
            bool extended = (wideAtlases & (1 << layer)) != 0;
            int slot = mask;
            int halfOffset = 0;
            if (mask == 15 && extended && variation < 16) {
                slot = variation;
                halfOffset = 4;
            } else if (mask == 15 && ((extended && variation > 16) || (!extended && variation == 0))) {
                slot = 0;
            }
            vec2 atlasCell = vec2(float(slot % 4 + halfOffset), float(slot / 4));
            // fract(world.xy) jumps at every tile edge. Use continuous gradients
            // and keep the footprint inside this 64 px cell, even on mip 3.
            float inset = clamp(max(length(atlasDx),length(atlasDy)), 1./64., 4./64.);
            vec2 coord = (atlasCell + clamp(uv, vec2(inset), vec2(1.-inset))) / vec2(8.,4.);
            return textureGrad(art, vec3(coord, float(layer)), atlasDx/vec2(8.,4.), atlasDy/vec2(8.,4.));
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
                int mask = (nw == layer ? 8 : 0) + (ne == layer ? 4 : 0)
                         + (south == layer ? 2 : 0) + (se == layer ? 1 : 0);
                vec4 over = atlasColor(layer,mask,int(sw.g),uv);
                if ((missingAtlases & (1 << layer)) != 0) {
                    over.a = mix(mix(south == layer ? 1. : 0.,se == layer ? 1. : 0.,position.x),
                                 mix(nw == layer ? 1. : 0.,ne == layer ? 1. : 0.,position.x),position.y);
                }
                color = mix(color,over.rgb,over.a);
            }
            return color;
        }
        void main() {
            vec2 p = world.xy - vec2(origin);
            // Evaluate before the per-pixel layer loop diverges.
            atlasDx = dFdx(world.xy) * vec2(1.,-1.);
            atlasDy = dFdy(world.xy) * vec2(1.,-1.);
            ivec2 cell = ivec2(floor(p));
            vec3 color = waterLayer ? vec3(0.) : groundColor(cell,fract(p));
            vec3 normal = normalize(surfaceNormal);
            if (lighting && !hasLightProfile) {
                float diffuse = max(0.0, dot(normal, sunDirection));
                color *= .68 + .32 * diffuse;
            }
            if (waterLayer) {
                if (wetness <= .005) discard;
                float depth = smoothstep(.025,.48,wetness);
                vec2 waves = world.xy * vec2(8.7, 13.1);
                float wave = .55*sin(waves.x + waves.y + 1.8*sin(waves.y*.37))
                           + .30*sin(waves.y*2.9 - waves.x*.51)
                           + .15*sin(waves.x*3.1 + waves.y*.73);
                vec3 shallows = vec3(.20,.39,.53);
                vec3 deepWater = vec3(.07,.12,.53);
                color = mix(shallows,deepWater,depth);
                if (hasWaterArt) {
                    vec3 surface = texture(waterArt, world.xy*.5).rgb;
                    float detail = dot(surface, vec3(.299,.587,.114));
                    color *= .72+.74*detail;
                } else {
                    color += vec3(.043,.062,.115) * wave;
                }
                float shore = smoothstep(.009,.033,wetness) * (1.-smoothstep(.048,.105,wetness));
                color = mix(color, vec3(.62,.72,.71), shore*(.23+.16*wave));
            }
            vec3 illumination = hasLightProfile
                ? skyAmbient + skySun * max(0., dot(normal,sunDirection)) : sceneTint * daylight;
            vec3 local = vec3(0.);
            for (int i=0; i<16; i++) {
                if (i >= lightCount) break;
                vec3 delta=lightPosition[i].xyz-world;
                float distanceToLight=length(delta);
                float fade=1.-smoothstep(lightColor[i].w,lightPosition[i].w,distanceToLight);
                vec3 direction=lightDirection[i].w > .5 ? lightDirection[i].xyz
                    : delta/max(distanceToLight,.001);
                local += (lightColor[i].rgb*max(0.,dot(normal,direction)) + lightAmbient[i].rgb)*fade;
            }
            local /= 1. + max(local.r,max(local.g,local.b));
            color *= clamp(illumination + local * (waterLayer ? .20 : 1.),0.,1.);
            if (!waterLayer) {
                uint terrainFlags = tileAt(cell).b;
                uint corners = terrainFlags | tileAt(cell+ivec2(1,0)).b
                    | tileAt(cell+ivec2(0,1)).b | tileAt(cell+ivec2(1,1)).b;
                if (showRamps && (corners & 16u) != 0u)
                    color = mix(color, vec3(.08,.84,.65), .45);
                if (showBlight && (terrainFlags & 32u) != 0u) color = mix(color, vec3(.48,.18,.58), .42);
                if (showBoundary && (terrainFlags & 128u) != 0u) color = mix(color, vec3(1.,.25,.08), .76);
                ivec2 subcell = clamp(ivec2(floor(p*4.)), ivec2(0), dimensions*4-1);
                uint mask = showPaths ? texelFetch(pathData, subcell, 0).r : 0u;
                if ((mask & 2u) != 0u) color = mix(color, vec3(.96,.17,.31), .37);
                if ((mask & 4u) != 0u) color = mix(color, vec3(.25,.69,.94), .34);
                if ((mask & 8u) != 0u) color = mix(color, vec3(1.,.66,.19), .34);
                if ((mask & 1u) != 0u) color = mix(color, vec3(.12,.96,.54), .62);
            }
            if (gridLines && !waterLayer) {
                vec2 line = abs(fract(world.xy-.5)-.5) / max(fwidth(world.xy), vec2(.0001));
                color = mix(color, vec3(.76,.82,.83), (1.0-min(1.0,min(line.x,line.y)))*.43);
            }
            vec2 playableEdge = min(world.xy-playable.xy, playable.zw-world.xy);
            color *= mix(.27, 1., smoothstep(-.09,.12,min(playableEdge.x, playableEdge.y)));
            vec2 offset = abs(world.xy - pointer);
            float range = square ? max(offset.x,offset.y) : length(offset);
            float edge = max(.035, fwidth(range)*1.3);
            float ring = 1.0-smoothstep(edge, edge*2.7, abs(range-radius));
            if (radius > 0.0) color = mix(color, vec3(1.,.81,.37), ring*.92);
            float waterOpacity = mix(.48,.92,smoothstep(.015,.46,wetness));
            outputColor = vec4(color, waterLayer ? waterOpacity : 1.);
        }`, ["view","projection","art","tileData","origin","dimensions","pointer","radius","square","waterLayer","lighting","gridLines","showBlight","showBoundary","showRamps","wideAtlases","missingAtlases","playable","waterArt","hasWaterArt","pathData","showPaths","sceneTint","sunDirection","daylight","hasLightProfile","skyAmbient","skySun",
            "lightCount","lightPosition","lightColor","lightAmbient","lightDirection"]);
    result.art = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D_ARRAY, result.art);
    gl.texStorage3D(gl.TEXTURE_2D_ARRAY, 4, gl.RGBA8, 512, 256, 16);
    result.wideAtlases = 0;
    result.missingAtlases = 0;
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MAX_LEVEL, 3);
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    result.tiles = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, result.tiles);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);

    result.paths = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, result.paths);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);

    result.waterArt = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, result.waterArt);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,1,1,0,gl.RGBA,gl.UNSIGNED_BYTE,
                  new Uint8Array([128,128,128,255]));
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR);
    gl.generateMipmap(gl.TEXTURE_2D);
    result.hasWaterArt = false;

    result.ground = {}, result.water = {};
    for (const mesh of [result.ground, result.water]) {
        mesh.vao = gl.createVertexArray();
        mesh.buffer = gl.createBuffer();
        mesh.count = 0;
        bindFloats(mesh.vao, mesh.buffer, 0, 3, 16, 0);
        bindFloats(mesh.vao, mesh.buffer, 1, 1, 16, 12);
    }
    result.ground.gradients = gl.createBuffer();
    bindFloats(result.ground.vao, result.ground.gradients, 2, 2, 8, 0);
    result.ground.indices = gl.createBuffer();
    gl.bindVertexArray(result.ground.vao);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,result.ground.indices);
    gl.bindVertexArray(null);
    return result;
}

function initPoints() {
    const result = program(`#version 300 es
        layout(location=0) in vec3 point;
        layout(location=1) in vec3 color;
        layout(location=2) in float size;
        uniform mat4 view, projection;
        out vec3 tint;
        flat out float ring;
        void main() {
            tint = color;
            ring = size < 0. ? 1. : 0.;
            gl_Position = projection * view * vec4(point, 1.0);
            gl_PointSize = abs(size);
        }`, `#version 300 es
        precision mediump float;
        in vec3 tint;
        flat in float ring;
        uniform bool shadows;
        out vec4 outputColor;
        void main() {
            vec2 uv=gl_PointCoord-vec2(.5);
            if (shadows) {
                float edge=length(vec2(uv.x,uv.y*1.65));
                if (edge>.49) discard;
                outputColor=vec4(.035,.027,.018,.29*(1.-smoothstep(.20,.49,edge)));
                return;
            }
            float d = length(uv);
            if (d > .49) discard;
            if (ring > .5) {
                vec2 offset = gl_PointCoord - vec2(.5);
                float rays = cos(atan(offset.y,offset.x)*8.);
                if (d < .31 || d > .41 + .075*rays) discard;
            }
            outputColor = vec4(tint * (d > .32 ? .68 : 1.0), 1.0);
        }`, ["view","projection","shadows"]);
    result.vao = gl.createVertexArray();
    result.buffer = gl.createBuffer();
    bindFloats(result.vao, result.buffer, 0, 3, 28, 0);
    bindFloats(result.vao, result.buffer, 1, 3, 28, 12);
    bindFloats(result.vao, result.buffer, 2, 1, 28, 24);
    return result;
}

function uploadWater(width,height,encoded) {
    gl.bindTexture(gl.TEXTURE_2D,floor.waterArt);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA8,width,height,0,gl.RGBA,gl.UNSIGNED_BYTE,from64(encoded));
    gl.generateMipmap(gl.TEXTURE_2D);
    floor.hasWaterArt=true;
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
    floor.refreshMipmaps = true;
    schedule();
}

// Central differences give neighbouring triangles a shared normal at each vertex.
function uploadGradients(left, bottom, width, height, full=false) {
    const {w,h,elevation}=grid;
    const values=new Float32Array(width*height*2);
    let i=0;
    for (let y=bottom;y<bottom+height;y++) {
        const south=Math.max(0,y-1), north=Math.min(h-1,y+1);
        for (let x=left;x<left+width;x++) {
            const west=Math.max(0,x-1), east=Math.min(w-1,x+1);
            values[i++]=(elevation[y*w+east]-elevation[y*w+west])/Math.max(1,east-west);
            values[i++]=(elevation[north*w+x]-elevation[south*w+x])/Math.max(1,north-south);
        }
    }
    gl.bindBuffer(gl.ARRAY_BUFFER,floor.ground.gradients);
    if (full) gl.bufferData(gl.ARRAY_BUFFER,values,gl.DYNAMIC_DRAW);
    else for (let row=0;row<height;row++) {
        gl.bufferSubData(gl.ARRAY_BUFFER,((bottom+row)*w+left)*8,
            values,row*width*2,width*2);
    }
}

function uploadGroundMesh() {
    const {x,y,w,h,elevation}=grid;
    const mesh=floor.ground;
    const vertices=new Float32Array(w*h*4);
    let offset=0;
    for (let row=0;row<h;row++) {
        for (let col=0;col<w;col++) {
            vertices[offset++]=x+col;
            vertices[offset++]=y+row;
            vertices[offset++]=elevation[row*w+col];
            offset++;
        }
    }
    gl.bindBuffer(gl.ARRAY_BUFFER,mesh.buffer);
    gl.bufferData(gl.ARRAY_BUFFER,vertices,gl.DYNAMIC_DRAW);
    if (mesh.width===w && mesh.height===h) return;
    const indices=new Uint32Array((w-1)*(h-1)*6);
    offset=0;
    for (let row=0;row<h-1;row++) {
        for (let col=0;col<w-1;col++) {
            const i=row*w+col;
            indices[offset++]=i;
            indices[offset++]=i+1;
            indices[offset++]=i+w;
            indices[offset++]=i+1;
            indices[offset++]=i+w+1;
            indices[offset++]=i+w;
        }
    }
    gl.bindVertexArray(mesh.vao);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,mesh.indices);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,indices,gl.STATIC_DRAW);
    gl.bindVertexArray(null);
    mesh.count=indices.length;
    mesh.width=w;
    mesh.height=h;
}

function uploadWaterMesh() {
    const {x,y,w,h,elevation,water,cells}=grid;
    const mesh=floor.water;
    const quads=[];
    const corners=[0,1,w,w+1];
    for (let row=0;row<h-1;row++) {
        for (let col=0;col<w-1;col++) {
            const i=row*w+col;
            let total=0, count=0, submerged=false;
            for (const corner of corners) {
                const v=i+corner;
                if (!(cells[v*4+2] & 64)) continue;
                total+=water[v];
                count++;
                submerged ||= water[v]>elevation[v];
            }
            if (submerged) quads.push(i,total/count);
        }
    }
    const vertices=new Float32Array(quads.length*12);
    const triangles=[0,1,w,1,w+1,w];
    let offset=0;
    for (let i=0;i<quads.length;i+=2) {
        const cell=quads[i], surface=quads[i+1];
        for (const corner of triangles) {
            const v=cell+corner, wet=(cells[v*4+2] & 64)!==0;
            vertices[offset++]=x+v%w;
            vertices[offset++]=y+Math.floor(v/w);
            vertices[offset++]=wet ? water[v] : surface;
            vertices[offset++]=wet ? Math.max(0,Math.min(.63,(water[v]-elevation[v])*1.28)) : 0;
        }
    }
    gl.bindBuffer(gl.ARRAY_BUFFER,mesh.buffer);
    gl.bufferData(gl.ARRAY_BUFFER,vertices,gl.DYNAMIC_DRAW);
    mesh.count=vertices.length/4;
}

function loadGrid(json) {
    if (floor.refreshMipmaps) {
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D_ARRAY, floor.art);
        gl.generateMipmap(gl.TEXTURE_2D_ARRAY);
        floor.refreshMipmaps = false;
    }
    const data = JSON.parse(json);
    grid = {
        ...data, paths: Boolean(data.paths), elevation: new Float32Array(from64(data.elevation).buffer),
        water: new Float32Array(from64(data.water).buffer), cells: from64(data.cells)
    };
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, floor.tiles);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8UI, grid.w, grid.h, 0, gl.RGBA_INTEGER, gl.UNSIGNED_BYTE, grid.cells);
    gl.activeTexture(gl.TEXTURE3);
    gl.bindTexture(gl.TEXTURE_2D, floor.paths);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8UI, data.paths ? grid.w*4 : 1,
                  data.paths ? grid.h*4 : 1, 0, gl.RED_INTEGER, gl.UNSIGNED_BYTE,
                  data.paths ? from64(data.paths) : new Uint8Array(1));
    uploadGradients(0,0,grid.w,grid.h,true);
    uploadGroundMesh();
    uploadWaterMesh();
    schedule();
    bridge.sceneReady();
}

function loadGridPatch(json) {
    if (!grid) return;
    const data=JSON.parse(json);
    const left=data.x-grid.x, bottom=data.y-grid.y;
    if (left<0 || bottom<0 || left+data.w>grid.w || bottom+data.h>grid.h) return;
    const elevation=new Float32Array(from64(data.elevation).buffer);
    const water=new Float32Array(from64(data.water).buffer);
    const cells=from64(data.cells);
    const vertices=new Float32Array(data.w*4);
    let waterChanged=false;
    gl.bindBuffer(gl.ARRAY_BUFFER,floor.ground.buffer);
    for (let row=0;row<data.h;row++) {
        const src=row*data.w, dst=(bottom+row)*grid.w+left;
        grid.elevation.set(elevation.subarray(src,src+data.w),dst);
        grid.water.set(water.subarray(src,src+data.w),dst);
        for (let i=0;i<data.w;i++) {
            waterChanged ||= !!((grid.cells[(dst+i)*4+2] | cells[(src+i)*4+2]) & 64);
            vertices[i*4]=data.x+i;
            vertices[i*4+1]=data.y+row;
            vertices[i*4+2]=elevation[src+i];
        }
        grid.cells.set(cells.subarray(src*4,(src+data.w)*4),dst*4);
        gl.bufferSubData(gl.ARRAY_BUFFER,dst*16,vertices);
    }
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D,floor.tiles);
    gl.texSubImage2D(gl.TEXTURE_2D,0,left,bottom,data.w,data.h,gl.RGBA_INTEGER,gl.UNSIGNED_BYTE,cells);
    gl.activeTexture(gl.TEXTURE3);
    gl.bindTexture(gl.TEXTURE_2D, floor.paths);
    if (data.paths && grid.paths)
        gl.texSubImage2D(gl.TEXTURE_2D, 0, left*4, bottom*4, data.w*4, data.h*4,
                         gl.RED_INTEGER, gl.UNSIGNED_BYTE, from64(data.paths));
    const x0=Math.max(0,left-1), y0=Math.max(0,bottom-1);
    uploadGradients(x0,y0,Math.min(grid.w,left+data.w+1)-x0,
        Math.min(grid.h,bottom+data.h+1)-y0);
    if (waterChanged) uploadWaterMesh();
    schedule();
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
    if (sceneRoll) {
        const c=Math.cos(sceneRoll), s=Math.sin(sceneRoll);
        for(let i=0;i<3;i++) [right[i],up[i]]=[right[i]*c+up[i]*s,up[i]*c-right[i]*s];
    }
    const eye=[cx+distance*back[0],cy+distance*back[1],cz+sceneHeight+distance*back[2]];
    const f=sceneFov ? aspect/Math.tan(sceneFov/2) : layers.player ? aspect/Math.tan(35*Math.PI/180) : 1/Math.tan(Math.PI/7), near=.06, far=sceneFar || clipDistance;
    const projection = new Float32Array([f/aspect,0,0,0,0,f,0,0,0,0,
        (far+near)/(near-far),-1,0,0,2*far*near/(near-far),0]);
    const sh=Math.sin(azimuth/2), ch=Math.cos(azimuth/2), sv=Math.sin(elevation/2), cv=Math.cos(elevation/2);
    return {right,up,back,eye,projection,aspect,f,quaternion:[sh*sv,-ch*sv,sh*cv,ch*cv]};
}

const worldAxes=[[1,0,0],[0,1,0],[0,0,1]];

function viewMatrix(x=0,y=0,z=0,axes=worldAxes) {
    const {right,up,back,eye}=camera;
    const rel=[x-eye[0],y-eye[1],z-eye[2]];
    const [u,v,w]=axes;
    return new Float32Array([
        dot(right,u),dot(up,u),dot(back,u),0, dot(right,v),dot(up,v),dot(back,v),0,
        dot(right,w),dot(up,w),dot(back,w),0,
        dot(right,rel),dot(up,rel),dot(back,rel),1
    ]);
}

let sceneLight, unitLight;
let terrainProfile, unitProfile;
let localLights = [];


function unitVector(values) {
    const length = Math.hypot(...values) || 1;
    return values.map(value=>value/length);
}

function sceneLighting(minutes, enabled) {
    if (!enabled) return {tint:[1,1,1], direction:[0,0,1], exposure:1, diffuse:false};
    const hour = ((minutes ?? 720)%1440)/60;
    const stops = [
        [0, [.67,.76,1], .45], [5, [.72,.81,1], .49], [6, [1,.78,.65], .73],
        [8, [1,.95,.86], .94], [12, [1,1,.96], 1], [16, [1,.95,.83], .95],
        [18, [1,.72,.59], .72], [19, [.73,.79,1], .55], [24, [.67,.76,1], .45],
    ];
    const end = stops.findIndex(([h]) => h > hour);
    const [a, b] = [stops[end-1], stops[end]];
    const t = (hour-a[0])/(b[0]-a[0]);
    const angle = (hour-12)*Math.PI/12;
    return {tint:a[1].map((c,i)=>c+(b[1][i]-c)*t),
        exposure:a[2]+(b[2]-a[2])*t,
        direction:unitVector([Math.sin(angle),-.55,Math.max(.22,Math.cos(angle))]),
        diffuse:true};
}

function openLightProfile(encoded) {
    if (!encoded) return null;
    const model = parseModel(from64(encoded));
    const light = model.Lights?.find(light=>light.LightType===1);
    if (!light) return null;
    if (!model.Sequences.length) model.Sequences.push({Name:"Stand", Interval:[0,1]});
    // Stock DNC sun rotations can reference a zero-duration global
    // sequence. Their keys use the authored Stand interval instead.
    for (const node of model.Nodes) {
        if (!node) continue;
        for (const track of Object.values(node))
            if (track?.Keys?.length && typeof track.GlobalSeqId === "number"
                    && !(model.GlobalSequences[track.GlobalSeqId] > 0))
                track.GlobalSeqId = null;
    }
    const renderer = new war3model.ModelRenderer(model);
    const sequence = idleSequence(model.Sequences, "");
    renderer.setSequence(sequence);
    return {renderer, light, interval:model.Sequences[sequence].Interval};
}

function lightRgb(renderer, value, intensity) {
    const rgb = value?.Keys ? renderer.interp.vec3([0,0,0],value) : value;
    const amount = Math.max(0, Math.min(64, intensity || 0));
    return rgb ? [rgb[2],rgb[1],rgb[0]].map(c=>Math.max(0,Number(c)||0)*amount) : [0,0,0];
}

function sampleProfile(profile, minutes, enabled) {
    const fallback = sceneLighting(minutes,enabled);
    if (!enabled || !profile) return fallback;
    const {renderer,light,interval:[start,end]} = profile;
    const fraction = ((minutes ?? 720)%1440)/1440;
    renderer.setFrame(start + (end-start)*fraction);
    for (const [index,duration] of renderer.model.GlobalSequences.entries())
        renderer.rendererData.globalSequencesFrames[index] = duration*fraction;
    renderer.updateNode(renderer.rendererData.rootNode);
    const matrix = renderer.rendererData.nodes[light.ObjectId]?.matrix;
    const interp = renderer.interp;
    return {...fallback, tint:[1,1,1], exposure:1,
        direction:matrix ? unitVector([matrix[8],matrix[9],matrix[10]]) : fallback.direction,
        ambient:lightRgb(renderer,light.AmbColor,interp.animVectorVal(light.AmbIntensity,0)),
        sun:lightRgb(renderer,light.Color,interp.animVectorVal(light.Intensity,1))};
}

function collectLocalLights() {
    const lights = [];
    for (const entry of places) {
        if (!visibleObject(entry)) continue;
        const model = models.get(entry[3]);
        if (!model?.readySent || !model.renderer.model.Lights?.length) continue;
        const {renderer} = model;
        const {scale,axes} = placementShape(entry,model);
        const [x,y,z] = entry;
        const interp = renderer.interp;
        for (const light of renderer.model.Lights) {
            const visibility = interp.animVectorVal(light.Visibility,1);
            if (visibility <= 0) continue;
            const pivot = light.PivotPoint || [0,0,0];
            const matrix = renderer.rendererData.nodes[light.ObjectId]?.matrix;
            const local = matrix ? [0,1,2].map(i=>matrix[i]*pivot[0]+matrix[i+4]*pivot[1]+
                matrix[i+8]*pivot[2]+matrix[i+12]) : pivot;
            const offset=transformOffset(axes,local);
            const position=[x+offset[0],y+offset[1],z+offset[2]];
            const size=Math.max(...scale.map(Math.abs));
            const end=Math.min(48,interp.animVectorVal(light.AttenuationEnd,0)*size);
            if (!Number.isFinite(end) || end<=0) continue;
            const start=Math.max(0,Math.min(end*.999,interp.animVectorVal(light.AttenuationStart,0)*size));
            const direct=lightRgb(renderer,light.Color,interp.animVectorVal(light.Intensity,1)*visibility);
            const ambient=lightRgb(renderer,light.AmbColor,interp.animVectorVal(light.AmbIntensity,0)*visibility);
            if (light.LightType===2)
                for (let i=0;i<3;i++) {ambient[i]+=direct[i]; direct[i]=0;}
            const axis=light.LightType===1 && matrix
                ? unitVector([matrix[8]*cos-matrix[9]*sin,matrix[8]*sin+matrix[9]*cos,matrix[10]]) : null;
            const priority=Math.max(...direct,...ambient)/(1+Math.hypot(position[0]-cx,position[1]-cy)/end);
            // Ignore sources whose influence cannot reach this view.
            if (priority>0 && Math.hypot(position[0]-cx,position[1]-cy)<end+distance*2)
                lights.push({position,start,end,direct,ambient,axis,priority});
        }
    }
    lights.sort((a,b)=>b.priority-a.priority);
    return lights.slice(0,16);
}

function localLightAt(x,y,z) {
    const light=[0,0,0];
    for (const {position,start,end,direct,ambient,axis} of localLights) {
        const delta=[position[0]-x,position[1]-y,position[2]-z];
        const distance=Math.hypot(...delta);
        if (distance>=end) continue;
        const t=Math.max(0,(distance-start)/(end-start));
        const fade=1-t*t*(3-2*t);
        // Average directional response at the model center.
        const factor=.42+.38*Math.max(0,axis ? axis[2] : delta[2]/Math.max(distance,.001));
        for (let i=0;i<3;i++) light[i]+=(ambient[i]+direct[i]*factor)*fade;
    }
    const peak=1+Math.max(...light);
    return light.map(v=>v/peak);
}

function idleSequence(sequences, tags) {
    const words = value => value.toLowerCase().match(/[a-z]+|[0-9]+/g) || [];
    const required = words(tags);
    const candidates = sequences.map((sequence, index) => ({index, tokens:words(sequence.Name || "")}));
    if (required.length) {
        const matches = candidates.filter(({tokens})=>required.every(token=>tokens.includes(token)));
        matches.sort((a,b) => Number(b.tokens.includes("stand"))-Number(a.tokens.includes("stand"))
            || a.tokens.length-b.tokens.length);
        if (matches.length) return matches[0].index;
    }
    return candidates.find(({tokens})=>tokens[0]==="stand" && tokens.slice(1).every(t=>/^\d+$/.test(t)))?.index
        ?? candidates.find(({tokens})=>tokens[0]==="stand")?.index ?? 0;
}

const decalTextures = new Map();
let decalProgram;

function uploadDecal(path, encoded) {
    const image = new Image();
    image.onload = ()=>{
        const texture = gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D,texture);
        gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,image);
        gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR);
        gl.generateMipmap(gl.TEXTURE_2D);
        decalTextures.set(path,texture);
        schedule();
    };
    image.src="data:image/png;base64,"+encoded;
}

function drawGroundDecals() {
    if (!decalTextures.size || (grid.paths && !layers.player)) return;
    if (!decalProgram) decalProgram = program(`#version 300 es
        layout(location=0) in vec3 point;
        uniform mat4 view, projection;
        uniform vec3 footprint;
        out vec2 uv;
        void main() {
            uv = (point.xy-footprint.xy)/(2.*footprint.z)+.5;
            gl_Position = projection*view*vec4(point,1.);
        }`, `#version 300 es
        precision highp float;
        uniform sampler2D decal;
        in vec2 uv;
        out vec4 pixel;
        void main() {
            if (any(lessThan(uv,vec2(0))) || any(greaterThan(uv,vec2(1)))) discard;
            pixel=texture(decal,vec2(uv.x,1.-uv.y));
        }`,["view","projection","footprint","decal"]);
    const u=decalProgram.uniforms;
    gl.useProgram(decalProgram.program);
    gl.uniformMatrix4fv(u.view,false,viewMatrix());
    gl.uniformMatrix4fv(u.projection,false,camera.projection);
    gl.activeTexture(gl.TEXTURE0);
    gl.uniform1i(u.decal,0);
    gl.bindVertexArray(floor.ground.vao);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
    gl.enable(gl.POLYGON_OFFSET_FILL);
    gl.polygonOffset(-1,-1);
    gl.depthMask(false);
    for (const entry of places) {
        if (!entry[18] || !visibleObject(entry)) continue;
        const [path,radius]=entry[18], texture=decalTextures.get(path);
        if (!texture) continue;
        const x=entry[0]-grid.x, y=entry[1]-grid.y;
        const left=Math.max(0,Math.floor(x-radius)), right=Math.min(grid.w-1,Math.ceil(x+radius));
        if (right<=left) continue;
        gl.bindTexture(gl.TEXTURE_2D,texture);
        gl.uniform3f(u.footprint,entry[0],entry[1],radius);
        const top=Math.min(grid.h-1,Math.ceil(y+radius));
        for (let row=Math.max(0,Math.floor(y-radius));row<top;row++)
            gl.drawElements(gl.TRIANGLES,(right-left)*6,gl.UNSIGNED_INT,(row*(grid.w-1)+left)*24);
    }
    gl.depthMask(true);
    gl.disable(gl.POLYGON_OFFSET_FILL);
    gl.disable(gl.BLEND);
    gl.bindVertexArray(null);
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
    gl.uniform1i(u.showBlight,layers.blight !== false);
    gl.uniform1i(u.showBoundary,layers.boundary !== false);
    gl.uniform1i(u.showRamps,!!layers.ramps);
    gl.uniform4f(u.playable,...grid.playable);
    gl.uniform1i(u.wideAtlases,floor.wideAtlases);
    gl.uniform1i(u.missingAtlases,floor.missingAtlases);
    gl.uniform2f(u.pointer,...(hover || [-1000,-1000]));
    const editable = hover && !["pan","select","move","place","mark","start"].includes(mode);
    gl.uniform1f(u.radius,editable ? brushSize-.5 : 0);
    gl.uniform1i(u.square,square);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D_ARRAY,floor.art);
    gl.uniform1i(u.art,0);
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D,floor.tiles);
    gl.uniform1i(u.tileData,1);
    gl.activeTexture(gl.TEXTURE2);
    gl.bindTexture(gl.TEXTURE_2D,floor.waterArt);
    gl.uniform1i(u.waterArt,2);
    gl.activeTexture(gl.TEXTURE3);
    gl.bindTexture(gl.TEXTURE_2D,floor.paths);
    gl.uniform1i(u.pathData,3);
    gl.uniform1i(u.showPaths,!!grid.paths && !layers.player);
    gl.uniform3fv(u.sceneTint,sceneLight.tint);
    gl.uniform3fv(u.sunDirection,sceneLight.direction);
    gl.uniform1f(u.daylight,sceneLight.exposure);
    gl.uniform1i(u.hasLightProfile,!!sceneLight.ambient);
    gl.uniform3fv(u.skyAmbient,sceneLight.ambient || [0,0,0]);
    gl.uniform3fv(u.skySun,sceneLight.sun || [0,0,0]);
    gl.uniform1i(u.lightCount,localLights.length);
    if (localLights.length) {
        gl.uniform4fv(u.lightPosition,localLights.flatMap(l=>[...l.position,l.end]));
        gl.uniform4fv(u.lightColor,localLights.flatMap(l=>[...l.direct,l.start]));
        gl.uniform4fv(u.lightAmbient,localLights.flatMap(l=>[...l.ambient,0]));
        gl.uniform4fv(u.lightDirection,localLights.flatMap(l=>l.axis ? [...l.axis,1] : [0,0,0,0]));
    }
    gl.uniform1i(u.hasWaterArt,floor.hasWaterArt);
    const mesh=waterLayer ? floor.water : floor.ground;
    gl.bindVertexArray(mesh.vao);
    if (waterLayer) gl.drawArrays(gl.TRIANGLES,0,mesh.count);
    else gl.drawElements(gl.TRIANGLES,mesh.count,gl.UNSIGNED_INT,0);
    gl.bindVertexArray(null);
}

function hasModelAnimation(model, sequence) {
    if (model.ParticleEmitters2?.length || model.Ribbons?.length) return true;
    const [start,end] = model.Sequences[sequence]?.Interval || [0,0];
    if (end <= start) return false;
    const owners = [...model.Nodes, ...model.GeosetAnims, ...(model.TextureAnims || []),
        ...model.Materials.flatMap(material=>material.Layers)];
    return owners.some(owner=>owner && Object.values(owner).some(track=>{
        const keys=track?.Keys;
        if (!keys || keys.length<2) return false;
        if (typeof track.GlobalSeqId==="number")
            return model.GlobalSequences[track.GlobalSeqId]>0;
        return keys[0].Frame<=end && keys[keys.length-1].Frame>=start &&
            keys.some(key=>key.Frame>=start && key.Frame<=end);
    }));
}

function loadModel(key,encoded,replacementId,replacementPath) {
    try {
        unavailableModels.delete(key);
        const model = parseModel(from64(encoded));
        bindStaticGeometry(model);
        applyModelTextures(model,replacementId,replacementPath);
        ensurePreviewSequence(model);
        const index = model.Sequences.findIndex(item => /^stand(?:\s+\d+)?$/i.test(item.Name.trim()));
        const renderer = new war3model.ModelRenderer(model);
        renderer.initGL(gl);
        renderer.setSequence(Math.max(0,index));
        renderer.update(0);
        const bounds = modelBounds(model);
        const lightDistance = Math.max(1, bounds.radius) * 3;
        renderer.setLightPosition([bounds.center[0]+lightDistance, bounds.center[1]-lightDistance, bounds.center[2]+lightDistance*2]);
        const paths=[...new Set(model.Textures.map(texture=>texture.Image).filter(Boolean))];
        const instance={renderer,bounds,cost:modelCost(model,paths.length),blockMesh:constructionBlock(model,bounds),loading:new Set(paths),readySent:false,sequenceTags:""};
        heatCache=null;
        models.set(key,instance);
        if (paths.length) bridge.texturesNeeded(key,paths);
        else markModelReady(key,instance);
    } catch (error) {
        unavailableModels.add(key);
        console.warn(error.stack || String(error));
        bridge.modelFailed(key, String(error));
    }
    schedule();
}

function retireModels(keys) {
    for (const key of keys) {
        unavailableModels.delete(key);
        const model = models.get(key);
        if (!model) continue;
        heatCache=null;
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
    function finish(upload, failure) {
        if (models.get(key)!==model) return;
        try {
            upload?.();
        } catch (error) {
            failure=String(error);
            bridge.textureUploadFailed(path,failure);
        }
        if (failure) model.textureFailed=true;
        model.loading.delete(path);
        markModelReady(key,model);
        schedule();
    }
    if (!encoded) {
        finish(null,"Нет текстуры");
        return;
    }
    const image=new Image();
    image.onload=()=>finish(()=>model.renderer.setTextureImage(path,image));
    image.onerror=()=>{
        if (models.get(key)!==model) return;
        const reason="PNG не декодируется";
        bridge.textureUploadFailed(path,reason);
        finish(null,reason);
    };
    image.src="data:image/png;base64,"+encoded;
}

function projectionPoint(x,y,z) {
    const relative=[x-camera.eye[0],y-camera.eye[1],z-camera.eye[2]];
    const depth=-dot(relative,camera.back);
    if (depth<.06) return;
    return [dot(relative,camera.right)*camera.f/(depth*camera.aspect),
        dot(relative,camera.up)*camera.f/depth,depth];
}

function transformOffset([u,v,w],[x,y,z]) {
    return [0,1,2].map(i=>u[i]*x+v[i]*y+w[i]*z);
}

function multiplyQuaternion([x,y,z,w],[a,b,c,d]) {
    return [w*a+x*d+y*c-z*b, w*b-x*c+y*d+z*a, w*c+x*b-y*a+z*d, w*d-x*a-y*b-z*c];
}

// Construction blocks are authored as square prisms with world-aligned
// dimensions. Detect their actual corner mesh instead of map-specific IDs.
function constructionBlock(model,bounds) {
    const {min,max}=bounds;
    const width=max[0]-min[0],depth=max[1]-min[1];
    if (width<=0 || Math.abs(width-depth)>.001*width || max[2]<=min[2]) return false;
    let corners=0;
    for (const {Vertices:v} of model.Geosets) {
        for (let i=0;i<v.length;i+=3) {
            let mask=0;
            for (let j=0;j<3;j++) {
                if (Math.abs(v[i+j]-max[j])<.001*width) mask|=1<<j;
                else if (Math.abs(v[i+j]-min[j])>.001*width) return false;
            }
            corners|=1<<mask;
        }
    }
    return corners===255;
}

function placementShape(entry, model) {
    const bounds=model?.bounds, angle=entry[7];
    const cached=entry[13];
    if (cached && cached.bounds===bounds && cached.angle===angle && cached.sourceScale===entry[8]) return cached;
    const scale=Array.isArray(entry[8]) ? entry[8].map(value=>value/128) : [1/128,1/128,1/128];
    const yaw=angle*Math.PI/180, cos=Math.cos(yaw), sin=Math.sin(yaw);
    // Fixed angles are stored as negative magnitudes. Apply them around the
    // model's axes before the facing rotation.
    const pitch=-(entry[20]?.[0] || 0), roll=-(entry[20]?.[1] || 0);
    const cp=Math.cos(pitch), sp=Math.sin(pitch), cr=Math.cos(roll), sr=Math.sin(roll);
    const basis=[
        [cos*cp,sin*cp,-sp],
        [cos*sp*sr-sin*cr,sin*sp*sr+cos*cr,cp*sr],
        [cos*sp*cr+sin*sr,sin*sp*cr-cos*sr,cp*cr],
    ];
    const worldScaled=entry[21] || (entry[10]==="doodad" && model?.blockMesh && !pitch && !roll);
    const axes=basis.map((axis,i)=>axis.map((value,j)=>value*scale[worldScaled ? j : i]));
    const inverseAxes=basis.map((axis,i)=>axis.map((value,j)=>value/(scale[worldScaled ? j : i] || 1e-8)));
    let inverseRotation;
    if (pitch || roll) {
        inverseRotation=multiplyQuaternion(
            multiplyQuaternion([-Math.sin(roll/2),0,0,Math.cos(roll/2)],
                [0,-Math.sin(pitch/2),0,Math.cos(pitch/2)]),
            [0,0,-Math.sin(yaw/2),Math.cos(yaw/2)]);
    }
    let x=0,y=0,z=.1,radius=.2,top=.3;
    if (bounds) {
        [x,y,z]=transformOffset(axes,bounds.center);
        radius=bounds.radius*Math.max(...scale.map(Math.abs));
        top=axes.reduce((sum,axis,i)=>sum+Math.max(axis[2]*bounds.min[i],axis[2]*bounds.max[i]),0);
    }
    const shape={bounds,angle,scale,axes,inverseAxes,inverseRotation,sourceScale:entry[8],x,y,z,radius,top};
    entry[13]=shape;
    return shape;
}

function editorBlockKind(entry, model) {
    if (entry[12] || entry[10]==="mark" || entry[10]==="region") return null;
    if (entry[19]==="blocker" || entry[19]==="platform") return "blocker";
    if (entry[3]<0 || unavailableModels.has(entry[3]) || model?.textureFailed || model?.renderIssue)
        return "error";
    return null;
}

function editorBlockShape(entry, kind) {
    const [x,y,z]=entry;
    const base=kind==="blocker" ? [.58,.58,.72] : [.63,.63,.63];
    const size=base.map((value,i)=>value*Math.max(.55,Math.min(3,Math.abs(entry[8]?.[i] || 1))));
    const angle=entry[7]*Math.PI/180;
    const ground=layers.terrain ? groundHeight(x,y) : undefined;
    return {x,y,z:Math.max(z,ground ?? z)+.025,size,cos:Math.cos(angle),sin:Math.sin(angle)};
}

function addEditorBlock(instances, entry, kind) {
    const {x,y,z,size,cos,sin}=editorBlockShape(entry,kind);
    instances.push(x,y,z,...size,cos,sin,Number(kind==="error"));
}

function recordModelRenderFailure(key,model,error) {
    model.retryAfter=performance.now()+650;
    if (!model.renderIssue) {
        model.renderIssue=true;
        bridge.modelRenderIssue(key,String(error));
        setTimeout(schedule,675);
    }
}

let placementPreview, toolPreview;

function drawObjects(interacting) {
    const markers=[];
    const blocks=[], helpers=[];
    const visible = [];
    const now=performance.now();
    const halfX=camera.aspect/camera.f, halfY=1/camera.f;
    const boundX=Math.hypot(1,halfX), boundY=Math.hypot(1,halfY);
    const preview = mode==="place" && hover && placementPreview;
    for (const entry of preview ? [...places, preview] : places) {
        const [x,y,z,key,,,,,,selected]=entry;
        if (entry!==preview && !visibleObject(entry)) continue;
        const model=models.get(key), shape=placementShape(entry,model);
        const block=editorBlockKind(entry,model);
        const proxy=block && editorBlockShape(entry,block);
        const radius=entry[12] ? startRadius : proxy ? Math.hypot(...proxy.size)/2 : shape.radius;
        const dx=x+(proxy ? 0 : shape.x)-camera.eye[0], dy=y+(proxy ? 0 : shape.y)-camera.eye[1];
        const dz=(proxy ? proxy.z+proxy.size[2]/2 : z+shape.z)-camera.eye[2];
        const depth=-(dx*camera.back[0]+dy*camera.back[1]+dz*camera.back[2]);
        if (depth+radius<.06 || depth-radius>clipDistance) continue;
        const horizontal=dx*camera.right[0]+dy*camera.right[1]+dz*camera.right[2];
        const vertical=dx*camera.up[0]+dy*camera.up[1]+dz*camera.up[2];
        if (Math.abs(horizontal)>depth*halfX+radius*boundX ||
            Math.abs(vertical)>depth*halfY+radius*boundY) continue;
        visible.push([entry,depth,entry===preview || selected,model,shape]);
        // A translucent town hall is only a preview. It never enters places,
        // the picking list, or the saved unit file.
        if (entry[12]) {
            const hall=models.get(entry[24]);
            if (hall?.readySent && !hall.textureFailed && !hall.renderIssue) {
                const ghost=[x,y,z,entry[24],null,"",entry[6],270,[.72,.72,.72],false,"startHall"];
                visible.push([ghost,depth+.01,false,hall,placementShape(ghost,hall)]);
            }
        }
    }
    visible.sort((a,b)=>a[1]-b[1]);
    if (layers.shadows && layers.terrain && !(interacting && layers.windows)) {
        const shadows=[];
        for (const [entry,depth,,model,shape] of visible) {
            const [x,y]=entry;
            if (entry[12] || entry[10]==="startHall" || !model?.readySent || editorBlockKind(entry,model) || depth<=0) continue;
            const radius=Math.min(2.7,shape.radius);
            const sx=x-radius*.45*sceneLight.direction[0], sy=y-radius*.45*sceneLight.direction[1];
            const height=groundHeight(sx,sy);
            if (height!==undefined) {
                const diameter=Math.min(94,radius*camera.f*renderCanvas.height/depth);
                shadows.push(sx,sy,height+.035,0,0,0,diameter);
            }
        }
        drawPoints(shadows,true);
    }
    // Blend far models before near ones.
    const animationTargets = new Map();
    for (const [entry,,selected,model] of visible) {
        if (!model?.readySent || model.textureFailed || model.retryAfter>now) continue;
        const previous = animationTargets.get(model);
        if (!previous || (selected && !previous.selected))
            animationTargets.set(model, {key:entry[3],tags:String(entry[25] || entry[15] || ""),elapsed:entry[26],selected});
    }
    const animationNow = performance.now();
    const delta = lastAnimationUpdate ? Math.min(50, animationNow-lastAnimationUpdate) : 16;
    lastAnimationUpdate = animationNow;
    needsAnimationFrame = false;
    for (const [model, {key,tags,selected,elapsed}] of animationTargets) {
        try {
            const sequences = model.renderer.model.Sequences;
            let changed = false;
            if (model.sequence === undefined || model.sequenceTags !== tags) {
                const sequence = idleSequence(sequences, tags);
                if (model.sequence !== sequence) model.renderer.setSequence(sequence);
                model.sequence = sequence;
                model.sequenceTags = tags;
                model.animated = hasModelAnimation(model.renderer.model,sequence);
                changed = true;
            }
            if (Number.isFinite(elapsed) && sequences[model.sequence]) {
                const [first,last] = sequences[model.sequence].Interval;
                model.renderer.setFrame(first + elapsed % Math.max(1,last-first));
                model.renderer.update(0);
                continue;
            }
            // Keep unselected meshes still while the camera is moving.
            const animate = model.animated && (!interacting || selected);
            if (changed || animate) model.renderer.update(animate ? delta : 0);
            needsAnimationFrame ||= animate;
        } catch (error) {
            model.sequence=undefined;
            recordModelRenderFailure(key,model,error);
        }
    }
    for (let index=visible.length-1; index>=0; index--) {
        const [entry,,,model,shape] = visible[index];
        const [x,y,z,key,,,owner,,,selected,kind,rgb,startLocation] = entry;
        const color=rgb || teamColors[entry[17] ?? owner] || [.75,.77,.71];
        if (startLocation && (!model?.readySent || model.renderIssue)) {
            const diameter=Math.max(34, startRadius*camera.f*renderCanvas.height/visible[index][1]);
            markers.push(x,y,z+.15,...color,-diameter);
            continue;
        }
        if (kind==="mark" || kind==="region") {
            continue;
        }
        const block=editorBlockKind(entry,model);
        if (block && (!model?.renderIssue || model.textureFailed || model.retryAfter>now)) {
            addEditorBlock(block==="blocker" ? helpers : blocks,entry,block);
            continue;
        }
        if (!model || model.loading.size || (model.retryAfter || 0)>now) {
            markers.push(x,y,z+.12,...(selected?[1,.77,.24]:color),selected?10:5);
            continue;
        }
        const {renderer}=model;
        try {
            const {scale,inverseAxes,axes,inverseRotation}=shape;
            const cameraOffset=[camera.eye[0]-x,camera.eye[1]-y,camera.eye[2]-z];
            renderer.setTeamColor(color);
            renderer.setCamera(inverseAxes.map(axis=>dot(axis,cameraOffset)),
                inverseRotation ? multiplyQuaternion(inverseRotation,camera.quaternion) : camera.quaternion);
            const direction=unitVector(inverseAxes.map(axis=>dot(axis,unitLight.direction)));
            const local=localLightAt(x+(inverseRotation ? shape.x : 0),
                y+(inverseRotation ? shape.y : 0),z+shape.z);
            const tint=(entry[16] || [1,1,1]).map((v,i)=>v*unitLight.tint[i]*unitLight.exposure);
            const nearby=local.some(v=>v>0);
            const ambient=unitLight.ambient?.map((v,i)=>v+local[i])
                || (nearby ? local.map(v=>v+.66) : null);
            const sun=unitLight.sun || (nearby ? [.34,.34,.34] : null);
            renderer.setLightPosition(direction.map((v,i)=>v*1800+model.bounds.center[i]));
            renderer.setLightColor(tint.map((v,i)=>v*(unitLight.sun ? unitLight.sun[i]+local[i] : 1+local[i])));
            const mirrored=scale[0]*scale[1]*scale[2]<0;
            if (mirrored) gl.frontFace(gl.CW);
            try {
                renderer.render(viewMatrix(x,y,z,axes),camera.projection,
                    {previewTint:tint, previewDirection:direction, previewDiffuse:unitLight.diffuse, previewGlow:.35,
                        previewOpacity:kind==="startHall" ? .38 : 1,
                        previewAmbient:ambient, previewSun:sun});
            } finally {
                if (mirrored) gl.frontFace(gl.CCW);
            }
            if (model.renderIssue) {
                model.renderIssue=false;
                bridge.modelRenderRecovered(key);
            }
        } catch (error) {
            recordModelRenderFailure(key,model,error);
            if (!startLocation && kind!=="startHall") addEditorBlock(blocks,entry,"error");
        }
    }
    if (!layers.player) {
        drawEditorBlocks(blocks);
        drawEditorBlocks(helpers,true);
        drawPoints(markers);
    }
    return visible.filter(([entry])=>entry[9] && !["mark","region"].includes(entry[10]));
}

const ringVertices=Array.from({length:33},(_,step)=>{
    const phase=step*Math.PI/16;
    return [Math.cos(phase),Math.sin(phase)];
});

function drawPlacementBounds(entry,shape,width,height) {
    const [x,y,z]=entry;
    const {bounds,axes}=shape;
    const screen=[];
    for (let i=0;i<8;i++) {
        const corner=[0,1,2].map(axis=>(i&(1<<axis) ? bounds.max : bounds.min)[axis]);
        const [dx,dy,dz]=transformOffset(axes,corner);
        screen.push(projectionPoint(x+dx,y+dy,z+dz));
    }
    display.beginPath();
    for (let i=0;i<8;i++) {
        const a=screen[i];
        if (!a) continue;
        for (const bit of [1,2,4]) {
            if (i&bit) continue;
            const b=screen[i|bit];
            if (!b) continue;
            display.moveTo((1+a[0])*width/2,(1-a[1])*height/2);
            display.lineTo((1+b[0])*width/2,(1-b[1])*height/2);
        }
    }
    display.strokeStyle="#252017";
    display.lineWidth=3.5*width/canvas.clientWidth;
    display.stroke();
    display.strokeStyle="#ffd34e";
    display.lineWidth=1.6*width/canvas.clientWidth;
    display.stroke();
}

function drawSelectionRings(selected) {
    const width=canvas.width, height=canvas.height;
    display.save();
    display.lineJoin="round";
    display.lineCap="round";
    for (const [entry] of selected) {
        const [x,y,z,key,,,,,scales,,kind]=entry;
        const model=models.get(key);
        const block=editorBlockKind(entry,model);
        const proxy=block && editorBlockShape(entry,block);
        const bounds=model?.bounds;
        if (!proxy && bounds && (kind==="doodad" || kind==="destructable")) {
            drawPlacementBounds(entry, placementShape(entry,model), width, height);
            continue;
        }
        const unit=kind==="unit";
        const modelRadius=bounds ? footprint(bounds,scales) : .45;
        // Weapon and effect geometry can extend far beyond a unit's base.
        const radius=entry[12] ? startRadius+.2 : proxy ? Math.hypot(proxy.size[0],proxy.size[1])*.72
            : unit ? Math.max(.38,Math.min(1.25,modelRadius*.45)) : modelRadius;
        // Warcraft anchors the selectable footprint at the placement point.
        // Model bounds may have an asymmetric visual center (e.g. gates and
        // towers); applying that offset here made the ring drift away from the
        // object's map coordinates after moving or rotating it.
        const cx=x, cy=y;
        display.beginPath();
        let started=false, clipped=false;
        for (const [dx,dy] of ringVertices) {
            const px=cx+radius*dx, py=cy+radius*dy;
            const base=groundHeight(px,py) ?? z;
            const point=projectionPoint(px,py,(proxy ? Math.max(proxy.z,base) : base)+.06);
            if (!point) { started=false; clipped=true; continue; }
            const sx=(1+point[0])*width/2, sy=(1-point[1])*height/2;
            if (started) display.lineTo(sx,sy);
            else display.moveTo(sx,sy);
            started=true;
        }
        if (!clipped) display.closePath();
        display.lineWidth=5*width/canvas.clientWidth;
        display.strokeStyle="#262017";
        display.stroke();
        display.lineWidth=2.4*width/canvas.clientWidth;
        display.strokeStyle=proxy ? "#58ff40" : "#ffd34e";
        display.stroke();
    }
    display.restore();
}

// Relative cost per 8x8 terrain tiles in the streamed region. Never a frame-time estimate.
function modelCost(model, textures) {
    const triangles=model.Geosets.reduce((n,g)=>n+(g.Faces?.length || 0)/3,0);
    const effects=["ParticleEmitters","ParticleEmitters2","Ribbons"].reduce(
        (n,key)=>n+(model[key]?.length || 0),0);
    return {triangles,textures,effects,lights:model.Lights?.length || 0};
}

let heatCache;
function heatCells() {
    if (heatCache) return heatCache;
    const cells=new Map();
    for (const entry of places) {
        if (entry[12] || entry[19] || ["region","mark"].includes(entry[10]) || !visibleObject(entry)) continue;
        const x=Math.floor(entry[0]/8)*8, y=Math.floor(entry[1]/8)*8;
        const key=x+","+y;
        if (!cells.has(key)) cells.set(key,{x,y,count:0,triangles:0,textures:0,effects:0,lights:0,missing:0});
        const cell=cells.get(key), cost=models.get(entry[3])?.cost;
        cell.count++;
        if (!cost) cell.missing++;
        else for (const metric of Object.keys(cost)) cell[metric]+=cost[metric];
    }
    heatCache=cells;
    return cells;
}

function drawHeatmap() {
    const colors=["#46d79a","#f7d64e","#ff892e","#fa454f"];
    let detail;
    display.save();
    for (const cell of heatCells().values()) {
        const {x,y,count,triangles,textures,effects,lights}=cell;
        const score=count+triangles/1200+textures*.2+effects*3+lights*5;
        const color=colors[score>=80 ? 3 : score>=40 ? 2 : score>=16 ? 1 : 0];
        const polygon=regionScreenPolygon({14:[x,y,Math.min(x+8,grid.bounds[0]),Math.min(y+8,grid.bounds[1])],2:0});
        if (!polygon) continue;
        display.beginPath();
        for (const [px,py] of polygon) display.lineTo(px,py);
        display.closePath();
        display.fillStyle=color+"64";
        display.strokeStyle=color;
        display.fill();
        display.stroke();
        if (hover && hover[0]>=x && hover[0]<x+8 && hover[1]>=y && hover[1]<y+8) detail=cell;
    }
    const ratio=canvas.width/Math.max(canvas.clientWidth,1);
    display.scale(ratio,ratio);
    display.fillStyle="#11151df0";
    display.fillRect(10,10,343,detail ? 87 : 49);
    display.font="12px sans-serif";
    display.fillStyle="white";
    display.fillText("Оценка нагрузки · 8 × 8 клеток · без измерения FPS",20,28);
    for (const [i,label] of ["Низкая","Средняя","Высокая","Пиковая"].entries()) {
        display.fillStyle=colors[i];
        display.fillText("■ "+label,20+82*i,48);
    }
    if (detail) {
        const {count,triangles,textures,effects,lights,missing}=detail;
        display.fillStyle="white";
        display.fillText(`Объекты ${count} · треугольники ${Math.round(triangles)} · текстуры ${textures}`,20,68);
        display.fillText(`Эмиттеры ${effects} · свет ${lights} · без модели ${missing}`,20,87);
    }
    display.restore();
}

function setViewLayers(next) {
    if (next.player && !savedCamera) {
        savedCamera={azimuth,elevation,distance,clipDistance};
        azimuth=-Math.PI/2;
        elevation=56*Math.PI/180;
        distance=1650/128;
        clipDistance=5000/128;
    } else if (!next.player && savedCamera) {
        ({azimuth,elevation,distance,clipDistance}=savedCamera);
        savedCamera=null;
    }
    heatCache=null;
    layers=next.player ? {...next,grid:false,marks:false,regions:false,boundary:false,
        ramps:false,units:true,doodads:true,terrain:true,water:true,lighting:true} : next;
}

function regionScreenPolygon(entry) {
    const bounds=entry[14];
    if (!Array.isArray(bounds) || bounds.length!==4) return null;
    const [x0,y0,x1,y1]=bounds;
    const points=[[x0,y0],[x1,y0],[x1,y1],[x0,y1]].map(([x,y])=>{
        const z=groundHeight(x,y);
        const point=projectionPoint(x,y,(z ?? entry[2])+.05);
        return point && point[2]<=clipDistance
            ? [(1+point[0])*canvas.width/2,(1-point[1])*canvas.height/2,point[2]] : null;
    });
    return points.every(Boolean) ? points : null;
}

function drawRegionOverlays() {
    display.save();
    display.lineJoin="round";
    for (const entry of places) {
        if (entry[10]!=="region") continue;
        const polygon=regionScreenPolygon(entry);
        if (!polygon) continue;
        const color=entry[11] || [.5,.5,1];
        display.beginPath();
        polygon.forEach(([x,y],i)=>i ? display.lineTo(x,y) : display.moveTo(x,y));
        display.closePath();
        display.fillStyle=`rgba(${Math.round(color[0]*255)},${Math.round(color[1]*255)},${Math.round(color[2]*255)},.19)`;
        display.fill();
        display.lineWidth=(entry[9]?3:1.8)*canvas.width/canvas.clientWidth;
        display.strokeStyle=entry[9] ? "#fff0a6" : `rgb(${Math.round(color[0]*255)},${Math.round(color[1]*255)},${Math.round(color[2]*255)})`;
        display.stroke();
        const ratio=canvas.width/Math.max(1,canvas.clientWidth);
        const xs=polygon.map(p=>p[0]), ys=polygon.map(p=>p[1]);
        const span=Math.max(...xs)-Math.min(...xs);
        if (entry[5] && span>45*ratio) {
            display.save();
            display.font='bold '+Math.round(12*ratio)+'px "Segoe UI",sans-serif';
            display.textAlign="center";
            display.textBaseline="middle";
            const x=(Math.min(...xs)+Math.max(...xs))/2, y=Math.min(...ys)+11*ratio;
            const w=Math.min(200*ratio, Math.max(76*ratio,span), display.measureText(entry[5]).width+14*ratio);
            display.fillStyle="rgba(9,16,25,.85)";
            display.fillRect(x-w/2,y-9*ratio,w,18*ratio);
            display.fillStyle=entry[9] ? "#ffe697" : "#ebfaff";
            display.fillText(entry[5],x,y,w-8*ratio);
            display.restore();
        }
    }
    display.restore();
}

// Camera bodies and targets use the same coordinates and lens as cameraFor.
let rigs=[], rigPins=[], rigName="";
function rigPoints(r) {
    const [name,x,y,z,rotation,attack,range]=r;
    const yaw=(rotation-180)*Math.PI/180, pitch=(360-attack)*Math.PI/180;
    const target=[x,y,(groundHeight(x,y)??0)+z/128];
    return [target.map((v,i)=>v+range/128*[Math.cos(yaw)*Math.cos(pitch),
        Math.sin(yaw)*Math.cos(pitch),Math.sin(pitch)][i]),target];
}
function drawRigs(){
    rigPins=[];
    if(!rigs.length)return;
    const scale=canvas.width/canvas.clientWidth;
    const project=p=>{
        const q=projectionPoint(...p);
        return q && [(1+q[0])*canvas.width/2,(1-q[1])*canvas.height/2];
    };
    display.save();
    display.lineJoin="round";
    display.lineCap="round";
    display.font="bold "+(12*scale)+"px sans-serif";
    function line(a,b){
        if(!a || !b)return;
        display.beginPath();display.moveTo(...a);display.lineTo(...b);display.stroke();
    }
    function face(vertices,fill) {
        const points=vertices.map(project);
        if(points.some(p=>!p))return;
        display.beginPath();points.forEach(p=>display.lineTo(...p));display.closePath();
        display.fillStyle=fill;display.fill();display.stroke();
    }
    for(const r of rigs){
        const [eye,target]=rigPoints(r), selected=r[0]===rigName;
        const body=project(eye), aim=project(target), color=selected?"#ffce72":"#a5deee";
        const yaw=(r[4]-180)*Math.PI/180, pitch=(360-r[5])*Math.PI/180;
        const right=[-Math.sin(yaw),Math.cos(yaw),0], up=[-Math.sin(pitch)*Math.cos(yaw),-Math.sin(pitch)*Math.sin(yaw),Math.cos(pitch)];
        const roll=r[7]*Math.PI/180, c=Math.cos(roll),s=Math.sin(roll);
        const range=Math.max(0.01,r[6]/128);
        const axis=target.map((q,i)=>(q-eye[i])/range);
        const local=(d,u,v)=>eye.map((q,i)=>q+d*axis[i]+(u*c-v*s)*right[i]+(v*c+u*s)*up[i]);
        const rectangle=(d,w,h)=>[local(d,-w,-h),local(d,w,-h),local(d,w,h),local(d,-w,h)];
        const units=2*Math.max(.05,projectionPoint(...eye)?.[2]??1)/(camera.f*canvas.clientHeight);
        const size=units*(selected?16:8);
        display.lineWidth=(selected?1.7:1.2)*scale;
        display.strokeStyle=color;
        display.globalAlpha=selected?1:.54;
        if(selected){
            const d=Math.min(range*.76,Math.max(4*size,.44*range));
            const width=d*Math.tan(Math.min(160,r[8])*Math.PI/360);
            const box=rectangle(d,width,width/camera.aspect);
            face(box,"#ffc46419");
            box.forEach(p=>line(body,project(p)));
            const h=width/camera.aspect;
            face([local(d,-width*.25,h),local(d,width*.25,h),local(d,0,h+width*.22)],"#ffcf75");
            display.setLineDash([5*scale,4*scale]);
            line(body,aim);line(body,project([eye[0],eye[1],groundHeight(eye[0],eye[1])??0]));
            display.setLineDash([]);
            if(aim){
                const [x,y]=aim;
                display.strokeStyle="#95f4ff";
                display.beginPath();display.arc(x,y,10*scale,0,2*Math.PI);display.stroke();
                line([x-15*scale,y],[x+15*scale,y]);line([x,y-15*scale],[x,y+15*scale]);
                rigPins.push({r,x,y,target:true});
            }
        }
        if(!body)continue;
        const [x,y]=body;
        // Actual 3D camera mesh in local lens coordinates. The gizmo stays readable when zoomed.
        const surfaces=[];
        function prism(a,b,colors){
            surfaces.push([a,colors[0]],[b,colors[1]]);
            a.forEach((q,i)=>{
                const j=(i+1)%a.length;
                surfaces.push([[q,a[j],b[j],b[i]],colors[2+i%4]]);
            });
        }
        prism(rectangle(-1.15*size,.65*size,.72*size),rectangle(.6*size,.65*size,.72*size),
            ["#556a80","#243845","#233547","#365371","#819aac","#496783"]);
        prism(rectangle(.61*size,.32*size,.33*size),rectangle(1.42*size,.81*size,.55*size),
            ["#2a3c54","#112033","#283443","#425976","#7496b5","#355975"]);
        display.strokeStyle=color;display.lineWidth=1.2*scale;
        const depth=surface=>surface[0].reduce((n,p)=>n+dot(p,camera.back),0)/surface[0].length;
        surfaces.sort((a,b)=>depth(a)-depth(b)).forEach(([v,f])=>face(v,f));
        rigPins.push({r,x,y,target:false,radius:selected?24:12});
        if(!selected)continue;
        display.globalAlpha=1;
        // Project each world axis to a handle. Store the screen tangent in CSS pixels.
        let minY=y-34*scale;
        for(let k=0;k<3;k++){
            const end=project(eye.map((a,i)=>i===k?a+units*70:a));
            if(!end)continue;
            const dx=(end[0]-x)/scale,dy=(end[1]-y)/scale,len=Math.hypot(dx,dy);
            if(len<12)continue;
            const u=dx/len,v=dy/len;
            const px=x+u*72*scale,py=y+v*72*scale;
            minY=Math.min(minY,py-17*scale);
            display.strokeStyle=["#ff6068","#7fdf85","#63b7ff"][k];
            display.lineWidth=2.5*scale;
            line([x+u*14*scale,y+v*14*scale],[px,py]);
            display.fillStyle=display.strokeStyle;
            display.beginPath();display.arc(px,py,10*scale,0,2*Math.PI);display.fill();
            display.fillStyle="#101b27";
            display.fillText("XYZ"[k],px-4*scale,py+4*scale);
            for(let offset=0;offset<=38;offset+=9)
                rigPins.push({r,x:px-offset*u*scale,y:py-offset*v*scale,axis:k,u,v,factor:units*70/len,radius:10});
        }
        const w=display.measureText(r[0]).width+14*scale;
        const l=Math.max(0,Math.min(canvas.width-w,x-w/2)),top=Math.max(4*scale,minY-25*scale);
        display.fillStyle="#0b192def";display.fillRect(l,top,w,21*scale);
        display.fillStyle=color;display.fillText(r[0],l+7*scale,top+15*scale);
    }
    display.restore();
}

function rigStart(event){
    if(!rigPins.length || event.button || event.shiftKey || sceneTool)return false;
    const k=canvas.width/canvas.clientWidth;
    const pin=rigPins.slice().reverse().find(p=>Math.hypot(event.offsetX*k-p.x,event.offsetY*k-p.y)<(p.radius||14)*k);
    if(!pin)return false;
    const [eye,target]=rigPoints(pin.r);
    canvas.setPointerCapture(event.pointerId);
    rigName=pin.r[0];
    pointer={id:event.pointerId,rig:pin,eye,target,original:pin.r.slice(),x:event.clientX,y:event.clientY};
    schedule();return true;
}
function rigMove(event,p){
    const {r,target}=p.rig, e=p.eye.slice(), t=p.target.slice(), obj=target?t:e;
    const dx=event.clientX-p.x,dy=event.clientY-p.y;
    const units=2*Math.max(.05,projectionPoint(...obj)?.[2]??1)/(camera.f*canvas.clientHeight);
    if(p.rig.axis!==undefined){
        const a=p.rig,delta=(dx*a.u+dy*a.v)*a.factor;
        e[a.axis]+=delta;
        if(!event.altKey)t[a.axis]+=delta;
    } else if(event.ctrlKey) obj[2]-=dy*units;
    else {
        const a=camera.right,b=camera.up,det=a[0]*b[1]-a[1]*b[0];
        if(Math.abs(det)<.02)return;
        obj[0]+=units*(dx*b[1]+dy*a[1])/det;
        obj[1]-=units*(dy*a[0]+dx*b[0])/det;
        if(!target && !event.altKey){
            t[0]+=obj[0]-p.eye[0];t[1]+=obj[1]-p.eye[1];
        }
    }
    const floor=groundHeight(t[0],t[1]);
    if(!Number.isFinite(floor))return;
    const x=e[0]-t[0],y=e[1]-t[1],z=e[2]-t[2],len=Math.hypot(x,y,z);
    if(z<=0 || len<1 || len>62.5 || Math.hypot(x,y)<.02 || Math.abs(t[2]-floor)>64)return;
    r.splice(1,6,t[0],t[1],(t[2]-floor)*128,(Math.atan2(y,x)*180/Math.PI+540)%360,360-Math.asin(z/len)*180/Math.PI,len*128);
    p.changed=true;schedule();
}


let sceneRoutes=[], scenePins=[];
function drawSceneRoutes() {
    scenePins=[];
    if (!sceneRoutes.length) return;
    const scale=canvas.width/canvas.clientWidth;
    const project=([x,y])=>{
        const z=groundHeight(x,y);
        if (z===undefined) return;
        const q=projectionPoint(x,y,z+.14);
        if(q) return [(1+q[0])*canvas.width/2,(1-q[1])*canvas.height/2];
    };
    display.save();
    display.lineCap="round";
    display.font="bold "+Math.round(11*scale)+"px sans-serif";
    display.textBaseline="middle";
    const labels=[];
    for (const [ms,role,kind,origin,end,target] of sceneRoutes) {
        const color=role ? "#72f1c2" : "#70ceff";
        const jump=kind==="place" || kind==="cut";
        const distance=Math.hypot(end[0]-origin[0],end[1]-origin[1]);
        const count=Math.max(1,Math.min(100,Math.ceil(distance*2)));
        let prev,tip;
        display.beginPath();
        for(let i=0;i<=count;i++) {
            const f=i/count;
            const point=project([origin[0]+f*(end[0]-origin[0]),origin[1]+f*(end[1]-origin[1])]);
            prev=tip; tip=point;
            if (point) {
                if(prev) display.lineTo(...point);
                else display.moveTo(...point);
            }
        }
        display.setLineDash(jump ? [5*scale,6*scale] : []);
        display.lineWidth=4*scale; display.strokeStyle="#08151dcc"; display.stroke();
        display.lineWidth=2*scale; display.strokeStyle=color; display.stroke();
        display.setLineDash([]);
        if (prev && tip && distance>.05) {
            const angle=Math.atan2(tip[1]-prev[1],tip[0]-prev[0]);
            display.beginPath();
            for(const a of [angle-.5,angle+.5]) {
                display.moveTo(...tip);
                display.lineTo(tip[0]-12*scale*Math.cos(a),tip[1]-12*scale*Math.sin(a));
            }
            display.stroke();
        }
        if (!tip || tip[0]<0 || tip[1]<0 || tip[0]>=canvas.width || tip[1]>=canvas.height) continue;
        const [x,y]=tip;
        display.fillStyle="#0a1823"; display.beginPath();display.arc(x,y,4*scale,0,2*Math.PI);display.fill();display.stroke();
        const title=(role ? role.slice(0,20) : "Камера")+" · "+(ms/1000).toFixed(2);
        const w=display.measureText(title).width+14*scale, h=19*scale;
        const left=Math.max(0,Math.min(x+8*scale,canvas.width-w));
        let top=y-(role ? 26 : -6)*scale;
        const clash=()=>labels.some(b=>left<b[0]+b[2] && left+w>b[0] && top<b[1]+h && top+h>b[1]);
        for(let i=0;i<5 && clash();i++) top+=(role ? -1 : 1)*(h+2*scale);
        if (top<0 || top+h>canvas.height || clash()) continue;
        labels.push([left,top,w,h]);
        display.fillStyle="#0b1825e6"; display.fillRect(left,top,w,h);
        display.fillStyle=color; display.fillRect(left,top,3*scale,h);
        display.fillText(title,left+8*scale,top+h/2);
        scenePins.push({left,top,w,h,ms,role});
    }
    display.restore();
}

function drawMarkOverlays() {
    const width=canvas.width, height=canvas.height;
    const sx=width/canvas.clientWidth, sy=height/canvas.clientHeight;
    display.save();
    display.lineJoin="round";
    display.lineCap="round";
    for (const entry of places) {
        if (!layers.player && grid.paths && entry[9] && entry[23]) {
            display.beginPath();
            for (let i=0; i<=48; ++i) {
                const a=i*Math.PI/24, r=entry[23];
                const p=projectionPoint(entry[0]+r*Math.cos(a),entry[1]+r*Math.sin(a),entry[2]+.04);
                if (p) display.lineTo((1+p[0])*width/2,(1-p[1])*height/2);
            }
            display.strokeStyle="#54ecff"; display.lineWidth=2*sx; display.stroke();
        }
        if (entry[9] && entry[22]) {
            const from=projectionPoint(...entry.slice(0,3)), to=projectionPoint(...entry[22]);
            if (from && to) {
                const x=(1+from[0])*width/2, y=(1-from[1])*height/2;
                const tx=(1+to[0])*width/2, ty=(1-to[1])*height/2;
                const angle=Math.atan2(ty-y,tx-x);
                display.beginPath();
                display.moveTo(x,y); display.lineTo(tx,ty);
                for (const a of [angle-.5,angle+.5]) {
                    display.moveTo(tx,ty);
                    display.lineTo(tx-14*sx*Math.cos(a),ty-14*sy*Math.sin(a));
                }
                display.strokeStyle="#54ecff"; display.lineWidth=2*sx; display.stroke();
            }
        }
        if (entry[10]!=="mark") continue;
        const x=entry[0], y=entry[1], z=entry[2], selected=entry[9];
        const rgb=entry[11], radius=entry[14];
        const color=rgb || [1,.7,.27];
        const center=projectionPoint(x,y,z);
        if (!center || center[2]>clipDistance) continue;
        const cx=(1+center[0])*width/2, cy=(1-center[1])*height/2;
        const pxRadius=10*sx;
        if (radius>0) {
            display.beginPath();
            let clipped=false, started=false;
            for (let step=0;step<=48;step++) {
                const angle=step*Math.PI*2/48;
                const px=x+Math.cos(angle)*radius, py=y+Math.sin(angle)*radius;
                const ground=groundHeight(px,py);
                const point=projectionPoint(px,py,(ground ?? z)+.045);
                if (!point) { clipped=true; started=false; continue; }
                const ax=(1+point[0])*width/2, ay=(1-point[1])*height/2;
                if (started) display.lineTo(ax,ay); else display.moveTo(ax,ay);
                started=true;
            }
            if (!clipped) display.closePath();
            display.fillStyle=`rgba(${Math.round(color[0]*255)},${Math.round(color[1]*255)},${Math.round(color[2]*255)},.16)`;
            display.fill();
            display.lineWidth=1.5*sx;
            display.strokeStyle=`rgba(${Math.round(color[0]*255)},${Math.round(color[1]*255)},${Math.round(color[2]*255)},.95)`;
            display.stroke();
        }
        display.beginPath();
        display.moveTo(cx,cy);
        display.lineTo(cx-pxRadius*.62,cy-12*sy);
        display.arc(cx,cy-17*sy,pxRadius*.62,Math.PI,2*Math.PI);
        display.closePath();
        display.fillStyle=`rgb(${Math.round(color[0]*255)},${Math.round(color[1]*255)},${Math.round(color[2]*255)})`;
        display.strokeStyle=selected ? "#fff0a6" : "#15191e";
        display.lineWidth=(selected?2.8:2)*sx;
        display.fill();
        display.stroke();
        display.beginPath();
        display.arc(cx,cy-17*sy,3.4*sx,0,Math.PI*2);
        display.fillStyle="#f4f0df";
        display.fill();
    }
    display.restore();
}

function footprint(bounds, scales) {
    return Math.max(.38, Math.hypot((bounds.max[0]-bounds.min[0])*scales[0],
                                    (bounds.max[1]-bounds.min[1])*scales[1])/256+.17);
}

function drawPoints(markers, shadows=false) {
    if (!markers.length) return;
    if (shadows) {
        gl.enable(gl.BLEND);
        gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
        gl.depthMask(false);
    } else {
        gl.disable(gl.BLEND);
        gl.depthMask(true);
    }
    gl.useProgram(points.program);
    gl.uniform1i(points.uniforms.shadows,shadows);
    gl.uniformMatrix4fv(points.uniforms.view,false,viewMatrix());
    gl.uniformMatrix4fv(points.uniforms.projection,false,camera.projection);
    gl.bindBuffer(gl.ARRAY_BUFFER,points.buffer);
    gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(markers),gl.DYNAMIC_DRAW);
    gl.bindVertexArray(points.vao);
    gl.drawArrays(gl.POINTS,0,markers.length/7);
    gl.bindVertexArray(null);
    if (shadows) {
        gl.depthMask(true);
        gl.disable(gl.BLEND);
    }
}

// Screen-sized handles use projected world directions for both paint and hit testing.
let handles=[];
function drawAxes() {
    handles=[];
    if (!layers.axis || mode!=="select" || !layers.pivot) return;
    const origin=layers.pivot;
    const p=projectionPoint(...origin);
    if (!p) return;
    const w=canvas.clientWidth,h=canvas.clientHeight;
    const x=(1+p[0])*w/2,y=(1-p[1])*h/2;
    const length=76;
    display.save();
    display.scale(canvas.width/w,canvas.height/h);
    display.lineWidth=3;
    display.shadowColor="#111";
    display.shadowBlur=4;
    for (const axis of layers.axes) {
        const color=["#ff6255","#75e17c","#60baff"][axis];
        display.strokeStyle=display.fillStyle=color;
        display.beginPath();
        if (layers.axis==="rotate") {
            display.arc(x,y,length,0,Math.PI*2);
            display.stroke();
            handles.push({axis,x,y,ring:true,length});
            display.fillText("Z",x+5,y-length-5);
            continue;
        }
        let dx=camera.right[axis],dy=-camera.up[axis];
        const projected=Math.hypot(dx,dy);
        if (projected<.04) continue;
        dx/=projected; dy/=projected;
        const endX=x+dx*length,endY=y+dy*length;
        display.moveTo(x,y);
        display.lineTo(endX,endY);
        display.stroke();
        display.beginPath();
        if (layers.axis==="scale") display.rect(endX-5,endY-5,10,10);
        else {
            display.moveTo(endX+dx*9,endY+dy*9);
            display.lineTo(endX-6*dy-3*dx,endY+6*dx-3*dy);
            display.lineTo(endX+6*dy-3*dx,endY-6*dx-3*dy);
        }
        display.fill();
        display.fillText(layers.uniform ? "XYZ" : "XYZ"[axis],endX+dx*16-3,endY+dy*16+4);
        handles.push({axis,x,y,dx,dy,length,scale:2*p[2]/(h*camera.f*projected)});
    }
    display.restore();
}
function pickAxis(event) {
    const rect=canvas.getBoundingClientRect();
    for (const handle of handles) {
        const x=event.clientX-rect.left-handle.x, y=event.clientY-rect.top-handle.y;
        const along=x*handle.dx+y*handle.dy;
        if (handle.ring ? Math.abs(Math.hypot(x,y)-handle.length)<9
            : along>=8 && along<handle.length+10 && Math.abs(x*handle.dy-y*handle.dx)<9)
            return {...handle,initialX:x,initialY:y,mode:layers.axis};
    }
}

function draw() {
    frame=0;
    if (!active) return;
    const interacting=!!pointer || performance.now()<interactiveUntil;
    const navigating=layers.windows && (performance.now()<interactiveUntil ||
        (pointer && (pointer.button===2 || pointer.orbit || mode==="pan")));
    const pixelLimit=navigating ? .75 : (layers.windows && directOutput ? 1.25 : (interacting ? 1 : 1.5));
    const ratio=Math.min(pixelLimit,window.devicePixelRatio || 1) *
        (interacting && places.length>1400 ? .72 : 1);
    const width=Math.max(1,Math.round(canvas.clientWidth*ratio));
    const height=Math.max(1,Math.round(canvas.clientHeight*ratio));
    if (canvas.width!==width) canvas.width=width;
    if (canvas.height!==height) canvas.height=height;
    if (renderCanvas.width!==width) renderCanvas.width=width;
    if (renderCanvas.height!==height) renderCanvas.height=height;
    camera=cameraFor(width/height);
    requestRegion();
    sendViewBounds();
    gl.viewport(0,0,width,height);
    gl.enable(gl.DEPTH_TEST);
    gl.depthFunc(gl.LEQUAL);
    gl.depthMask(true);
    gl.disable(gl.BLEND);
    gl.clearColor(.027,.033,.038,1);
    gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
    if (!grid) return;
    const lighting=layers.lighting!==false;
    const lightKey=(layers.minutes ?? 720)*2+Number(lighting);
    if (lightKey!==lightCacheKey) {
        sceneLight=sampleProfile(terrainProfile,layers.minutes,lighting);
        unitLight=sampleProfile(unitProfile,layers.minutes,lighting);
        lightCacheKey=lightKey;
    }
    localLights=lighting && layers.localLights!==false && !navigating ? collectLocalLights() : [];
    if (layers.terrain) {
        drawTerrain(false);
        if (!navigating) drawGroundDecals();
    }
    const selected=drawObjects(interacting);
    if (!layers.player && toolPreview?.[0].length) {
        const [points,r,g,b,line]=toolPreview, dots=[];
        for (const [x,y] of points) dots.push(x,y,groundHeight(x,y)+.22,r,g,b,line?5:14);
        gl.disable(gl.DEPTH_TEST);
        drawPoints(dots);
        gl.enable(gl.DEPTH_TEST);
    }
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
    gl.depthMask(false);
    if (layers.water) drawTerrain(true);
    gl.depthMask(true);
    gl.disable(gl.BLEND);
    if (directOutput) display.clearRect(0,0,width,height);
    else display.drawImage(renderCanvas,0,0);
    if (!layers.player) {
        if (layers.heat) drawHeatmap();
        if (toolPreview?.[4]) {
            const [points,r,g,b]=toolPreview;
            display.save();
            display.beginPath();
            display.strokeStyle=`rgb(${255*r},${255*g},${255*b})`;
            display.lineWidth=2;
            for (const [x,y] of points) {
                const pos=projectionPoint(x,y,(groundHeight(x,y) ?? 0)+.22);
                if (pos) display.lineTo((1+pos[0])*width/2,(1-pos[1])*height/2);
            }
            display.stroke();
            display.restore();
        }
        drawRegionOverlays();
        drawMarkOverlays();
        drawSceneRoutes();
        drawRigs();
        if (selected.length) drawSelectionRings(selected);
        drawAxes();
    }
    if (needsAnimationFrame) scheduleAnimation();
    if (initialRenderRequested) {
        initialRenderRequested=false;
        initialFrameComplete=true;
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
    const max=Math.min(clipDistance, distance+maxRegionRadius*1.5);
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
    const now=performance.now();
    if (signature===lastViewSignature || ((pointer || now<interactiveUntil) && now-lastBoundsUpdate<90)) return;
    lastBoundsUpdate=now;
    lastViewSignature=signature;
    const points=[[-1,-1],[1,-1],[1,1],[-1,1]]
        .map(([x,y])=>pickGroundNdc(x,y)).filter(Boolean);
    if (points.length<3) {
        bridge.viewBounds("null");
        return;
    }
    bridge.viewBounds(JSON.stringify(points));
}

function visibleObject(entry) {
    if ((cinematicViewport || layers.player) && (entry[12] || entry[19])) return false;
    if (entry[10]==="mark") return !!layers.marks;
    if (entry[10]==="region") return !!layers.regions;
    return layers[entry[4].startsWith("d") ? "doodads" : "units"];
}

function selectableObject(entry) {
    return visibleObject(entry) && (entry[10]===layers.selectionKind ||
        (layers.mixed && !["mark","region"].includes(entry[10]) &&
            !["mark","region"].includes(layers.selectionKind)));
}

function pointInPolygon(x,y,polygon) {
    let inside=false;
    for (let i=0,j=polygon.length-1;i<polygon.length;j=i++) {
        const [xi,yi]=polygon[i], [xj,yj]=polygon[j];
        if (((yi>y)!==(yj>y)) && x<(xj-xi)*(y-yi)/(yj-yi)+xi) inside=!inside;
    }
    return inside;
}

function rayBoxDepth(origin, direction, min, max) {
    let near=0, far=Infinity;
    for (let axis=0;axis<3;axis++) {
        if (Math.abs(direction[axis])<1e-8) {
            if (origin[axis]<min[axis] || origin[axis]>max[axis]) return Infinity;
            continue;
        }
        const a=(min[axis]-origin[axis])/direction[axis];
        const b=(max[axis]-origin[axis])/direction[axis];
        near=Math.max(near,Math.min(a,b));
        far=Math.min(far,Math.max(a,b));
        if (near>far) return Infinity;
    }
    return near;
}

function pickObject(event, sample=false) {
    const [nx,ny]=ndc(event);
    const ray=camera.back.map((value,i)=>
        -value+camera.right[i]*nx*camera.aspect/camera.f+camera.up[i]*ny/camera.f);
    let best,bestDepth=Infinity;
    for (const entry of places) {
        const [x,y,z,id,,,,,scales,selected,kind,,startLocation]=entry;
        if (sample ? !visibleObject(entry) || ["region","mark"].includes(kind) : !selectableObject(entry)) continue;
        if (kind==="region") {
            const polygon=regionScreenPolygon(entry);
            const rect=canvas.getBoundingClientRect();
            const sx=(event.clientX-rect.left)*canvas.width/canvas.clientWidth;
            const sy=(event.clientY-rect.top)*canvas.height/canvas.clientHeight;
            if (polygon && pointInPolygon(sx,sy,polygon)) {
                const depth=Math.min(...polygon.map(point=>point[2]));
                if (depth<bestDepth) { best=entry; bestDepth=depth; }
            }
            continue;
        }
        const model=models.get(id);
        const block=editorBlockKind(entry,model);
        if (block) {
            const proxy=editorBlockShape(entry,block);
            const pivot=projectionPoint(x,y,proxy.z+proxy.size[2]/2);
            if (!pivot || pivot[2]>clipDistance) continue;
            const {cos:c,sin:s,size}=proxy;
            const dx=camera.eye[0]-x, dy=camera.eye[1]-y;
            const depth=rayBoxDepth([dx*c+dy*s,dy*c-dx*s,camera.eye[2]-proxy.z],
                [ray[0]*c+ray[1]*s,ray[1]*c-ray[0]*s,ray[2]],
                [-size[0]/2,-size[1]/2,0], [size[0]/2,size[1]/2,size[2]]);
            if (depth<bestDepth) { best=entry; bestDepth=depth; }
            continue;
        }
        const shape=placementShape(entry,model);
        const {bounds,inverseAxes}=shape;
        const pivot=shape.inverseRotation
            ? projectionPoint(x+shape.x,y+shape.y,z+shape.z) : projectionPoint(x,y,z);
        if (!pivot || pivot[2]>clipDistance) continue;
        let depth=Infinity;
        if (bounds) {
            const offset=[camera.eye[0]-x,camera.eye[1]-y,camera.eye[2]-z];
            const origin=inverseAxes.map(axis=>dot(axis,offset));
            const direction=inverseAxes.map(axis=>dot(axis,ray));
            const pad=Math.max(.09,6*pivot[2]/(canvas.clientHeight*camera.f));
            const margin=inverseAxes.map(axis=>pad*Math.hypot(...axis));
            depth=rayBoxDepth(origin,direction,
                bounds.min.map((value,i)=>value-margin[i]),
                bounds.max.map((value,i)=>value+margin[i]));
        }
        if (!bounds || ((startLocation || selected || entry[19]) && !Number.isFinite(depth))) {
            // Selected footprints and editor markers are interaction targets too.
            const gx=x+shape.x, gy=y+shape.y;
            const floor=(groundHeight(gx,gy) ?? z)+.06;
            const t=(floor-camera.eye[2])/ray[2];
            const radius=startLocation ? startRadius : bounds ? footprint(bounds,scales) : .35;
            if (t>0 && Math.hypot(camera.eye[0]+ray[0]*t-gx,camera.eye[1]+ray[1]*t-gy)<=radius) {
                depth=t;
            } else if (!bounds && kind==="mark") {
                const dx=(nx-pivot[0])*canvas.clientWidth*camera.aspect/2;
                const dy=(ny-pivot[1])*canvas.clientHeight/2;
                if (Math.abs(dx)<=13 && dy>=-4 && dy<=31) depth=pivot[2];
            } else if ((!bounds || entry[19]) && Math.hypot((nx-pivot[0])*camera.aspect,ny-pivot[1])
                       <= 17/canvas.clientHeight) {
                depth=pivot[2];
            }
        }
        const under=groundHeight(x,y);
        if (depth<bestDepth && (under===undefined || z+shape.top>=under)) {
            best=entry;
            bestDepth=depth;
        }
    }
    return best;
}

function cameraRegionRadius() {
    // At low elevation the upper corners can see much farther than zoom alone suggests.
    const maxDepth=Math.min(clipDistance,distance+maxRegionRadius);
    const height=Math.max(0,camera.eye[2]-cz)+3;
    let extent=0;
    for (const nx of [-1,1]) {
        for (const ny of [-1,1]) {
            const ray=camera.back.map((value,i)=>
                -value+camera.right[i]*nx*camera.aspect/camera.f+camera.up[i]*ny/camera.f);
            const depth=ray[2]<0 ? Math.min(maxDepth,height/-ray[2]) : maxDepth;
            extent=Math.max(extent,Math.abs(camera.eye[0]+ray[0]*depth-cx),
                            Math.abs(camera.eye[1]+ray[1]*depth-cy));
        }
    }
    return Math.min(maxRegionRadius,Math.max(baseRegionRadius,Math.ceil((extent+14)/32)*32));
}

function requestRegion() {
    if (!grid || !camera || requestTimer) return;
    const half=cameraRegionRadius();
    if (requested) {
        const surplus=requested[2]-half;
        const margin=Math.min(24,10+Math.max(0,surplus));
        const nearby=Math.abs(requested[0]-cx)<margin && Math.abs(requested[1]-cy)<margin;
        if (nearby && surplus>=0 && (surplus<64 || pointer || performance.now()<interactiveUntil)) return;
    }
    requestTimer=setTimeout(()=>{
        requestTimer=null;
        if (!active) return;
        requested=[cx,cy,cameraRegionRadius()];
        bridge.region(...requested);
    },55);
}

function zoomCamera(factor, event) {
    if (layers.player) return;
    const anchor = event && pickGround(event);
    extendInteraction();
    const next = Math.max(4, Math.min(112, distance * factor));
    if (next === distance) return;
    distance = next;
    clipDistance = Math.max(clipDistance, distance + 4);
    if (anchor) {
        camera = cameraFor(camera.aspect);
        const hit = pickGround(event);
        if (hit) {
            cx += anchor[0] - hit[0];
            cy += anchor[1] - hit[1];
            camera = cameraFor(camera.aspect);
        }
    }
    schedule();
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
    if (pointer.orbit && !layers.player) {
        azimuth-=dx*.008;
        elevation=Math.max(.31,Math.min(1.50,elevation+dy*.008));
    } else {
        const step=distance*.96/Math.max(1,canvas.clientHeight);
        panCamera(-dx*step, -dy*step/Math.sin(elevation));
    }
}

function extendInteraction() {
    interactiveUntil=performance.now()+160;
    clearTimeout(settleTimer);
    settleTimer=setTimeout(schedule,170);
}

function panCamera(right, forward) {
    if (!pointer) extendInteraction();
    cx+=right*camera.right[0]+forward*Math.cos(azimuth);
    cy+=right*camera.right[1]+forward*Math.sin(azimuth);
    if (grid) {
        cx=Math.max(.01,Math.min(grid.bounds[0]-.01,cx));
        cy=Math.max(.01,Math.min(grid.bounds[1]-.01,cy));
        cz=groundHeight(cx,cy) ?? cz;
    }
    schedule();
}

canvas.tabIndex=0;
canvas.addEventListener("keydown",event=>{
    if (!active || !camera) return;
    if (layers.player && !event.key.startsWith("Arrow")) return;
    if (event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey && event.code==="KeyG") {
        event.preventDefault();
        bridge.objectShortcut("Alt+G");
        return;
    }
    if (!event.altKey && !event.metaKey && !event.shiftKey) {
        const keypad=event.code.startsWith("Numpad");
        const suffix=event.code.slice(6);
        const letter=/^Key[A-Z]$/.test(event.code) ? event.code.slice(3).toLowerCase() : event.key;
        const key=keypad
            ? ({Add:"+", Subtract:"-", Multiply:"*", Divide:"/"}[suffix] || suffix)
            : ({PageUp:"PgUp", PageDown:"PgDown"}[letter] || letter);
        const forwarded=keypad
            ? key.length===1 && (event.ctrlKey ? "+-*/" : "12346789+-*/").includes(key)
            : (event.ctrlKey ? ["a","c","v","x","p","F1","PgUp","PgDown"] : ["Home","End","PgUp","PgDown","d","t","u","F1"]).includes(key);
        if (forwarded) {
            event.preventDefault();
            bridge.objectShortcut((event.ctrlKey ? "Ctrl+" : "")+(keypad ? "Num+" : "")+
                                  (key.length===1 ? key.toUpperCase() : key));
            return;
        }
    }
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
        if (layers.player) return;
        event.preventDefault();
        azimuth=-Math.PI/2;
        elevation=.92;
        schedule();
        return;
    }
    if(rigStart(event))return;
    if (!sceneTool && event.button===0 && !event.shiftKey && scenePins.length) {
        const x=event.offsetX*canvas.width/canvas.clientWidth,y=event.offsetY*canvas.height/canvas.clientHeight;
        const pin=scenePins.find(p=>x>=p.left && x<=p.left+p.w && y>=p.top && y<=p.top+p.h);
        if(pin) {bridge.jumpScene(pin.ms,pin.role);return;}
    }
    if (sceneTool && event.button===0 && !event.shiftKey) {
        const hit=sceneTool==="pick" ? pickObject(event) : null;
        const point=pickGround(event);
        if (hit || point) bridge.pickScene(hit?.[4] || "",point?.[0] || 0,point?.[1] || 0);
        return;
    }
    canvas.setPointerCapture(event.pointerId);
    pointer={id:event.pointerId,button:event.button,
        orbit:(event.button===2 && event.ctrlKey) || (event.button===0 && event.shiftKey && mode!=="select"),
        x:event.clientX,y:event.clientY,startX:event.clientX,startY:event.clientY,
        additive:event.shiftKey,selectRect:false,started:false};
    lastCell="";
    if (event.button!==0 || (event.shiftKey && mode!=="select") || mode==="pan") return;
    if (mode==="select") {
        pointer.handle=pickAxis(event);
        if (pointer.handle) {
            pointer.gesture="axis";
            pointer.lastUpdate=-Infinity;
            bridge.beginObjectGesture("",pointer.handle.mode==="rotate");
            return;
        }
        const hit=pickObject(event);
        pointer.hit=hit?.[4];
        if (["mark","region"].includes(hit?.[10]) && !event.shiftKey && hit[9]) {
            pointer.gesture="mapFeatureMove";
            pointer.ground=pickGround(event);
            pointer.lastUpdate=-Infinity;
            bridge.beginMapFeatureGesture(hit[4]);
        } else if (hit?.[10]!=="mark" && hit?.[10]!=="region" &&
                   (event.ctrlKey || (!event.shiftKey && hit?.[9]))) {
            pointer.gesture=event.ctrlKey ? "rotate" : "move";
            pointer.ground=pickGround(event);
            pointer.lastUpdate=-Infinity;
            bridge.beginObjectGesture(hit?.[4] || "", event.ctrlKey);
        }
    } else {
        applyBrush(event,true);
    }
    schedule();
});
canvas.addEventListener("pointermove",event=>{
    if (!camera || !active) return;
    if (pointer && event.pointerId===pointer.id) {
        if(pointer.rig){rigMove(event,pointer);return;}
        if (mode==="select" && pointer.button===0 && !pointer.orbit) {
            const dx=event.clientX-pointer.startX, dy=event.clientY-pointer.startY;
            if (pointer.gesture) {
                if (Math.hypot(dx,dy)>4 || pointer.dragged) {
                    pointer.dragged=true;
                    updateGesture(event, pointer);
                }
            } else if (Math.hypot(dx,dy)>4) {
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
        } else if (!["select","place","move","mark","start"].includes(mode)) {
            applyBrush(event,false);
        }
    } else if (!pointer) {
        const now=performance.now();
        const brush=!["pan","select","place","move","mark","start"].includes(mode);
        if (brush || now-lastHoverUpdate>70) {
            hover=pickGround(event);
            if (now-lastHoverUpdate>70) {
                if (hover) bridge.hoverTerrain(...hover);
                const entry=pickObject(event);
                bridge.hoverObject(pickObject(event,true)?.[4] || "");
                canvas.title=mode==="select" || entry?.[10]==="mark" || entry?.[12] ? (entry?.[5] || "") : "";
                if (mode==="select") canvas.style.cursor=entry ? "pointer" : "crosshair";
                lastHoverUpdate=now;
            }
        }
        if (!brush && !layers.heat) return;
    }
    schedule();
});
function updateGesture(event, state, force=false) {
    const now=performance.now();
    if (!force && now-state.lastUpdate<28) return;
    state.lastUpdate=now;
    if (state.handle) {
        const a=state.handle;
        const dx=event.clientX-state.startX, dy=event.clientY-state.startY;
        const distance=dx*a.dx+dy*a.dy;
        const amount=a.ring ? (Math.atan2(a.initialY,a.initialX)-
            Math.atan2(a.initialY+dy,a.initialX+dx))*180/Math.PI :
            distance*(a.mode==="scale" ? .01 : a.scale);
        bridge.updateAxis(a.axis,amount);
        return;
    }
    if (state.gesture==="mapFeatureMove") {
        const ground=pickGround(event);
        if (ground && state.ground) {
            bridge.updateMapFeatureGesture(ground[0]-state.ground[0],ground[1]-state.ground[1]);
            state.ground=ground;
        }
        return;
    }
    if (state.gesture==="rotate") {
        bridge.updateObjectGesture(0,0,(event.clientX-state.startX)*.75);
    } else {
        const ground=pickGround(event);
        if (ground && state.ground) {
            bridge.updateObjectGesture(ground[0]-state.ground[0],ground[1]-state.ground[1],0);
        }
    }
}

function release(event, canceled=false) {
    if (pointer?.id!==event.pointerId) return;
    const current=pointer;
    if(current.rig){
        pointer=null;
        if(canceled)current.rig.r.splice(0,current.original.length,...current.original);
        else bridge.commitRig(JSON.stringify(current.rig.r),!!current.changed);
        schedule();return;
    }
    if (mode==="workshop" && current.started && !canceled) bridge.finishStroke();
    if (current.gesture) {
        if (!canceled && current.dragged) updateGesture(event,current,true);
        if (current.gesture==="mapFeatureMove") bridge.endMapFeatureGesture();
        const facing=!canceled && !current.dragged && current.gesture==="rotate" && pickGround(event);
        if (current.gesture!=="mapFeatureMove") bridge.endObjectGesture(...(facing || [0,0]),!!facing);
        if (!canceled && !current.dragged && current.gesture==="move" && current.hit)
            bridge.selectObjects(JSON.stringify([current.hit]),false);
    } else if (!canceled && mode==="select" && current.button===0 && !current.orbit) {
        const additive=current.additive;
        if (current.selectRect) {
            const a=ndc({clientX:current.startX,clientY:current.startY});
            const b=ndc({clientX:event.clientX,clientY:event.clientY});
            const x0=Math.min(a[0],b[0]), x1=Math.max(a[0],b[0]);
            const y0=Math.min(a[1],b[1]), y1=Math.max(a[1],b[1]);
            const keys=[];
            for (const entry of places) {
                const [x,y,z,,key]=entry;
                if (!selectableObject(entry)) continue;
                const model=models.get(entry[3]);
                const block=editorBlockKind(entry,model);
                const proxy=block && editorBlockShape(entry,block);
                const shape=!proxy && entry[20] && placementShape(entry,model);
                const p=proxy ? projectionPoint(x,y,proxy.z+proxy.size[2]/2)
                    : shape ? projectionPoint(x+shape.x,y+shape.y,z+shape.z)
                    : projectionPoint(x,y,z+.1);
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
    schedule();
}
canvas.addEventListener("pointerup",event=>release(event));
canvas.addEventListener("pointercancel",event=>release(event,true));
canvas.addEventListener("lostpointercapture",event=>release(event,true));
canvas.addEventListener("dblclick",event=>{
    if (!active || mode!=="select" || pickAxis(event)) return;
    const entry=pickObject(event);
    if (entry) bridge.editObject(entry[4]);
});
canvas.addEventListener("pointerleave",()=>{
    if (!pointer) {
        hover=undefined;
        if (mode==="select") canvas.style.cursor="crosshair";
        schedule();
    }
});
canvas.addEventListener("wheel",event=>{
    if (!active || !camera) return;
    event.preventDefault();
    if (layers.player) return;
    if (event.ctrlKey && layers.selectionKind==="mark") {
        bridge.scaleMarkWheel(event.deltaY);
    } else if (event.ctrlKey) {
        extendInteraction();
        clipDistance=Math.max(distance+4,Math.min(900,clipDistance*Math.exp(event.deltaY*.002)));
    } else {
        zoomCamera(Math.exp(event.deltaY*.001), event);
    }
    schedule();
},{passive:false});
new ResizeObserver(schedule).observe(canvas);
renderCanvas.addEventListener("webglcontextlost",event=>{
    event.preventDefault();
    active=false;
    bridge?.engineError("Контекст WebGL потерян.");
});
new QWebChannel(qt.webChannelTransport,channel=>{
    bridge=channel.objects.preview;
    try {
        gl=renderCanvas.getContext("webgl2",{alpha:false,antialias:true});
        if (!gl) throw new Error("Требуется WebGL 2.");
        floor=initGround();
        points=initPoints();
        editorBlocks=initEditorBlocks();
        bridge.lightProfiles.connect((terrain,units)=>{
            lightCacheKey=undefined;
            try { terrainProfile=openLightProfile(terrain); }
            catch (error) { console.warn("Terrain lighting profile",error); }
            try { unitProfile=openLightProfile(units); }
            catch (error) { console.warn("Unit lighting profile",error); }
            schedule();
        });
        bridge.showRigs.connect((data,name)=>{
            if(pointer?.rig)return;
            rigs=JSON.parse(data);rigName=name;schedule();
        });
        bridge.captureLens.connect(()=>{
            const aspect=canvas.width/Math.max(1,canvas.height);
            const fov=sceneFov || (layers.player ? 70*Math.PI/180 : 2*Math.atan(aspect*Math.tan(Math.PI/7)));
            bridge.lensFrame(cx,cy,sceneHeight*128,(azimuth*180/Math.PI+540)%360,
                360-elevation*180/Math.PI,distance*128,sceneRoll*180/Math.PI,fov*180/Math.PI,
                sceneFar ? sceneFar*128 : 6000);
        });
        bridge.captureScene.connect(()=>{
            bridge.cameraFrame(cx,cy,distance*128,elevation*180/Math.PI,azimuth*180/Math.PI+180);
        });
        bridge.sceneRoutes.connect(encoded=>{
            sceneRoutes=JSON.parse(encoded);
            schedule();
        });
        bridge.sceneTool.connect(tool=>{
            // Cast uses a private viewport. Start locations and their ghost halls are editor helpers.
            cinematicViewport=true;
            sceneTool=tool;
            schedule();
            canvas.style.cursor=tool ? "crosshair" : "grab";
        });
        bridge.sceneLens.connect((range,pitch,rotation,z,roll,fov,far)=>{
            sceneHeight=z/128;
            sceneRoll=roll*Math.PI/180;
            sceneFov=fov>0 && fov<179 ? fov*Math.PI/180 : 0;
            sceneFar=far>128 ? far/128 : 0;
            distance=Math.max(1, range/128);
            elevation=pitch*Math.PI/180;
            azimuth=(rotation-180)*Math.PI/180;
            schedule();
        });
        bridge.camera.connect((x,y,z,resetZoom)=>{
            cx=x; cy=y; cz=z; hover=undefined;
            if (!resetZoom) {
                extendInteraction();
                // Present the camera immediately and stream the final region after a minimap drag.
                clearTimeout(requestTimer);
                requestTimer=setTimeout(()=>{
                    requestTimer=null;
                    schedule();
                },90);
            }
            if (resetZoom && !layers.player) {
                clearTimeout(requestTimer);
                requestTimer=null;
                distance=35;
                requested=[x,y,baseRegionRadius];
            }
            schedule();
        });
        bridge.grid.connect(loadGrid);
        bridge.gridPatch.connect(loadGridPatch);
        bridge.renderInitial.connect(()=>{initialRenderRequested=true;schedule();});
        bridge.zoom.connect(factor=>zoomCamera(factor));
        bridge.layers.connect(value=>{
            setViewLayers(JSON.parse(value));
            const direct=!!layers.windows && !layers.compatible3d;
            if (direct!==directOutput) {
                directOutput=direct;
                if (direct) canvas.before(renderCanvas);
                else renderCanvas.remove();
            }
            schedule();
        });
        bridge.tile.connect(uploadTile);
        bridge.groundDecal.connect(uploadDecal);
        bridge.waterArt.connect(uploadWater);
        bridge.placements.connect(json=>{
            heatCache=null;
            places=JSON.parse(json);
            placesByKey=new Map(places.map(entry=>[entry[4],entry]));
            schedule();
        });
        bridge.placementTransforms.connect(json=>{
            for (const [key,x,y,z,angle,scale,animation,elapsed] of JSON.parse(json)) {
                const entry=placesByKey.get(key);
                if (!entry) continue;
                heatCache=null;
                entry[0]=x; entry[1]=y; entry[2]=z; entry[7]=angle;
                if (scale) entry[8]=scale;
                if (animation) {entry[25]=animation; entry[26]=elapsed;}
                entry[13]=null;
            }
            schedule();
        });
        bridge.toolPreview.connect(json=>{toolPreview=JSON.parse(json);schedule();});
        bridge.placementPreview.connect(json=>{placementPreview=JSON.parse(json);schedule();});
        bridge.controls.connect((tool,radius,isSquare)=>{
            if (mode!==tool) placementPreview=null;
            mode=tool; brushSize=radius; square=isSquare;
            canvas.style.cursor=mode==="pan" ? "grab" : "crosshair";
            schedule();
        });
        bridge.visible.connect(value=>{active=value;schedule();});
        window.addEventListener("resize",schedule);
        bridge.model.connect(loadModel);
        bridge.unavailableModel.connect(key=>{unavailableModels.add(key); schedule();});
        bridge.retire.connect(raw=>retireModels(JSON.parse(raw)));
        bridge.texture.connect(loadTexture);
        bridge.pageReady();
    } catch (error) {
        bridge.engineError(String(error));
    }
});
