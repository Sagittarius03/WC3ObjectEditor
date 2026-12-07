"use strict";

const CELL = 3.3;
const MODEL_RADIUS = 1.25;
const MODEL_GAP = 0.45;
const FRAME_MS = 1000 / 30;
let canvas = document.querySelector("canvas");
let bridge, gl, floor;
let generation, instances = [];
let models = new Map();
let active = false, playing = true;
let azimuth = 0.63, elevation = 0.85, zoom = 1, target = [0, 0, 0];
let footprint = [1, 1], sceneHeight = 0, frame = 0, lastTime, camera, hover;
let terrainId = -1, terrainImage, terrainColor = [0.16, 0.22, 0.27];

function schedule() {
    if (active && gl && !frame) frame = requestAnimationFrame(draw);
}

function fit() {
    target = [0, 0, sceneHeight / 2];
    azimuth = 0.63;
    elevation = 0.85;
    zoom = 1;
    schedule();
}

function renameInstances(json) {
    const labels = JSON.parse(json);
    let scaleChanged = false;
    for (const instance of instances) {
        const entry = labels[instance.row];
        if (!entry) continue;
        instance.label = entry.label;
        if (entry.scale !== instance.scale) {
            instance.scale = entry.scale;
            scaleChanged = true;
        }
    }
    if (scaleChanged) placeInstances();
    canvas.title = hover?.label || "";
    schedule();
}

function placeInstances() {
    const columns = Math.max(1, Math.ceil(Math.sqrt(instances.length)));
    const widths = Array(columns).fill(0);
    const heights = Array(Math.ceil(instances.length / columns)).fill(0);
    const previousHeight = sceneHeight;
    sceneHeight = 0;
    for (const [index, instance] of instances.entries()) {
        const scale = Number.isFinite(instance.scale) && instance.scale > 0 ? instance.scale : 1;
        instance.radius = MODEL_RADIUS * scale;
        const size = 2 * instance.radius + MODEL_GAP;
        const col = index % columns, row = Math.floor(index / columns);
        widths[col] = Math.max(widths[col], size);
        heights[row] = Math.max(heights[row], size);
        sceneHeight = Math.max(sceneHeight, 2 * instance.radius);
    }
    footprint = [widths, heights].map(sizes =>
        Math.max(1, sizes.reduce((sum, size) => sum + size, 0) / 2 + MODEL_GAP));
    const centers = [widths, heights].map((sizes, axis) => {
        let edge = MODEL_GAP - footprint[axis];
        return sizes.map(size => {
            const center = edge + size / 2;
            edge += size;
            return center;
        });
    });
    for (const [index, instance] of instances.entries()) {
        instance.x = centers[0][index % columns];
        instance.y = centers[1][Math.floor(index / columns)];
    }
    target[2] += (sceneHeight - previousHeight) / 2;
}

function shader(type, source) {
    const item = gl.createShader(type);
    gl.shaderSource(item, source);
    gl.compileShader(item);
    if (!gl.getShaderParameter(item, gl.COMPILE_STATUS)) {
        throw new Error(gl.getShaderInfoLog(item));
    }
    return item;
}

function makeFloor() {
    const program = gl.createProgram();
    const vertex = shader(gl.VERTEX_SHADER, `#version 300 es
        layout(location=0) in vec2 coordinate;
        uniform mat4 projection, view;
        uniform vec2 extent;
        out vec2 world;
        void main() {
            world = coordinate * extent;
            gl_Position = projection * view * vec4(world, -0.035, 1.0);
        }`);
    const fragment = shader(gl.FRAGMENT_SHADER, `#version 300 es
        precision highp float;
        in vec2 world;
        out vec4 color;
        uniform sampler2D tile;
        uniform vec3 tint;
        uniform bool textured;
        void main() {
            vec3 ground = textured ? texture(tile, world / 2.4).rgb * 0.72 : tint;
            vec2 p = world / ${CELL.toFixed(2)} + 0.5;
            vec2 edge = abs(fract(p - 0.5) - 0.5) / max(fwidth(p), vec2(0.001));
            float line = 1.0 - smoothstep(0.25, 1.3, min(edge.x, edge.y));
            color = vec4(mix(ground, vec3(0.69, 0.75, 0.81), line * (textured ? 0.16 : 0.28)), 1.0);
        }`);
    gl.attachShader(program, vertex);
    gl.attachShader(program, fragment);
    gl.linkProgram(program);
    gl.deleteShader(vertex);
    gl.deleteShader(fragment);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    gl.bindVertexArray(null);
    const uniforms = Object.fromEntries(["projection", "view", "extent", "tint", "textured", "tile"]
        .map(key => [key, gl.getUniformLocation(program, key)]));
    const texture = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE,
                  new Uint8Array([255, 255, 255, 255]));
    return { program, vao, uniforms, texture };
}

function uploadGround() {
    if (!gl || !terrainImage) return;
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, floor.texture);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, terrainImage);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.bindTexture(gl.TEXTURE_2D, null);
}

function changeGround(id, color, encoded) {
    terrainId = id;
    terrainColor = [1, 3, 5].map(offset => parseInt(color.slice(offset, offset + 2), 16) / 255);
    if (!encoded) {
        terrainImage = undefined;
        schedule();
        return;
    }
    const image = new Image();
    image.onload = () => {
        if (terrainId !== id) return;
        terrainImage = image;
        uploadGround();
        schedule();
    };
    image.src = "data:image/png;base64," + encoded;
}

function arrange(id, json, preserveCamera) {
    generation = id;
    models = new Map();
    hover = undefined;
    if (gl) {
        const previous = canvas;
        canvas = canvas.cloneNode();
        previous.replaceWith(canvas);
        gl.getExtension("WEBGL_lose_context")?.loseContext();
    }
    gl = canvas.getContext("webgl2");
    if (!gl) {
        bridge.sceneError();
        return;
    }
    canvas.addEventListener("webglcontextlost", event => {
        if (event.target !== canvas) return;
        gl = undefined;
        bridge.sceneError();
    });
    try {
        floor = makeFloor();
        uploadGround();
    } catch (error) {
        console.error(error.stack || String(error));
        bridge.sceneError();
        gl = undefined;
        return;
    }
    instances = JSON.parse(json);
    placeInstances();
    lastTime = undefined;
    if (!preserveCamera) fit();
    schedule();
}

function chooseSequence(animations, required) {
    const names = animations.map(sequence =>
        new Set(String(sequence.Name || "").toLowerCase().match(/[a-z0-9]+/g) || []));
    const scores = names.map((tags, i) => ({
        i, stand: tags.has("stand"), match: required.every(word => tags.has(word)),
        extras: [...tags].filter(tag => tag !== "stand" && !required.includes(tag)).length
    }));
    if (required.length) {
        const candidates = scores.filter(item => item.match)
            .sort((a, b) => Number(b.stand) - Number(a.stand) || a.extras - b.extras || a.i - b.i);
        if (candidates.length) return candidates[0].i;
    }
    return scores.filter(item => item.stand)
        .sort((a, b) => names[a.i].size - names[b.i].size || a.i - b.i)[0]?.i || 0;
}

function loadModel(id, key, encoded, tags) {
    if (id !== generation || !gl) return;
    try {
        const model = parseModel(Uint8Array.from(atob(encoded), char => char.charCodeAt(0)));
        bindStaticGeometry(model);
        const index = chooseSequence(model.Sequences, JSON.parse(tags));
        if (!model.Sequences.length) model.Sequences.push({ Name: "", Interval: [0, 1] });
        const renderer = new war3model.ModelRenderer(model);
        renderer.initGL(gl);
        renderer.setSequence(index);
        renderer.setTeamColor([0.27, 0.55, 0.92]);
        renderer.update(0);
        const visible = model.Geosets.filter((_, i) => renderer.findAlpha(i) > 0);
        const bounds = modelBounds(model, visible.length ? visible : model.Geosets);
        renderer.setLightPosition(bounds.center.map((value, axis) => value + bounds.radius * [2, 2, 4][axis]));
        models.set(key, { renderer, bounds });
        const paths = [...new Set(model.Textures.map(texture => texture.Image).filter(Boolean))];
        if (paths.length) bridge.texturesNeeded(id, key, paths);
        bridge.modelFinished(id, key, true);
        schedule();
    } catch (error) {
        console.error(error.stack || String(error));
        bridge.modelFinished(id, key, false);
    }
}

function loadTexture(id, key, path, encoded) {
    const entry = models.get(key);
    if (id !== generation || !entry) return;
    function placeholder() {
        if (id !== generation || !gl) return;
        const image = new ImageData(new Uint8ClampedArray([171, 182, 200, 255]), 1, 1);
        entry.renderer.setTextureImageData(path, [image]);
        schedule();
    }
    if (!encoded) {
        placeholder();
        return;
    }
    const image = new Image();
    image.onload = () => {
        if (id !== generation || !gl) return;
        entry.renderer.setTextureImage(path, image);
        schedule();
    };
    image.onerror = placeholder;
    image.src = "data:image/png;base64," + encoded;
}

function cameraProjection(aspect) {
    const ca = Math.cos(azimuth), sa = Math.sin(azimuth);
    const ce = Math.cos(elevation), se = Math.sin(elevation);
    const right = [-sa, ca, 0];
    const up = [-se * ca, -se * sa, ce];
    const back = [ce * ca, ce * sa, se];
    const horizontal = Math.abs(right[0]) * footprint[0] + Math.abs(right[1]) * footprint[1];
    const vertical = Math.abs(up[0]) * footprint[0] + Math.abs(up[1]) * footprint[1]
        + Math.abs(up[2]) * sceneHeight / 2;
    const halfHeight = Math.max(horizontal / aspect, vertical) * zoom * 1.04;
    const halfWidth = halfHeight * aspect;
    const depth = Math.max(50, 8 * (Math.hypot(...footprint) + sceneHeight));
    const eye = target.map((value, axis) => value + back[axis] * depth / 2);
    const projection = new Float32Array([
        1 / halfWidth, 0, 0, 0, 0, 1 / halfHeight, 0, 0,
        0, 0, -2 / depth, 0, 0, 0, -1, 1
    ]);
    const sh = Math.sin(azimuth / 2), ch = Math.cos(azimuth / 2);
    const sv = Math.sin(elevation / 2), cv = Math.cos(elevation / 2);
    return { right, up, back, eye, halfHeight, halfWidth, projection,
        quaternion: [sh * sv, -ch * sv, sh * cv, ch * cv] };
}

function worldView(position, scale) {
    const { right, up, back, eye } = camera;
    const relative = position.map((value, axis) => value - eye[axis]);
    return new Float32Array([
        scale * right[0], scale * up[0], scale * back[0], 0,
        scale * right[1], scale * up[1], scale * back[1], 0,
        scale * right[2], scale * up[2], scale * back[2], 0,
        dot(right, relative), dot(up, relative), dot(back, relative), 1
    ]);
}

function drawFloor() {
    gl.disable(gl.CULL_FACE);
    gl.disable(gl.BLEND);
    gl.depthMask(true);
    gl.useProgram(floor.program);
    gl.uniformMatrix4fv(floor.uniforms.projection, false, camera.projection);
    gl.uniformMatrix4fv(floor.uniforms.view, false, worldView([0, 0, 0], 1));
    gl.uniform2fv(floor.uniforms.extent, footprint);
    gl.uniform3fv(floor.uniforms.tint, terrainColor);
    gl.uniform1i(floor.uniforms.textured, Boolean(terrainImage));
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, floor.texture);
    gl.uniform1i(floor.uniforms.tile, 0);
    gl.bindVertexArray(floor.vao);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    gl.bindVertexArray(null);
}

function centerFor(instance, model) {
    const height = (model.bounds.center[2] - model.bounds.floor) * instance.radius / model.bounds.radius;
    return [instance.x, instance.y, height];
}

function draw(time) {
    frame = 0;
    if (!gl || !active) return;
    if (playing && lastTime !== undefined && time - lastTime < FRAME_MS - 2) {
        schedule();
        return;
    }
    const ratio = Math.min(2, window.devicePixelRatio || 1);
    const width = Math.max(1, Math.round(canvas.clientWidth * ratio));
    const height = Math.max(1, Math.round(canvas.clientHeight * ratio));
    if (canvas.width !== width) canvas.width = width;
    if (canvas.height !== height) canvas.height = height;
    camera = cameraProjection(width / height);
    const delta = playing && lastTime !== undefined ? Math.min(60, time - lastTime) : 0;
    lastTime = time;
    gl.viewport(0, 0, width, height);
    gl.enable(gl.DEPTH_TEST);
    gl.depthFunc(gl.LEQUAL);
    gl.depthMask(true);
    gl.clearColor(20 / 255, 26 / 255, 37 / 255, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    drawFloor();
    const updated = new Set();
    for (const instance of instances) {
        const model = models.get(instance.key);
        if (!model) continue;
        const { renderer, bounds } = model;
        const scale = instance.radius / bounds.radius;
        const center = centerFor(instance, model);
        const offset = center.map((v, axis) => v - target[axis]);
        if (Math.abs(dot(offset, camera.right)) > camera.halfWidth + instance.radius ||
            Math.abs(dot(offset, camera.up)) > camera.halfHeight + instance.radius) continue;
        const origin = center.map((value, axis) => value - bounds.center[axis] * scale);
        try {
            renderer.setCamera(camera.eye.map((value, axis) => (value - origin[axis]) / scale),
                               camera.quaternion);
            if (!updated.has(model)) {
                renderer.update(delta);
                updated.add(model);
            }
            renderer.setLightColor(instance === hover ? [1.18, 1.18, 1.18] : [1, 1, 1]);
            renderer.render(worldView(origin, scale), camera.projection, {});
        } catch (error) {
            console.error(error.stack || String(error));
            models.delete(instance.key);
        }
    }
    if (playing) schedule();
}

function pick(event) {
    if (!camera || !canvas.clientWidth || !canvas.clientHeight) return undefined;
    const rect = canvas.getBoundingClientRect();
    const x = ((event.clientX - rect.left) / rect.width * 2 - 1) * camera.halfWidth;
    const y = (1 - (event.clientY - rect.top) / rect.height * 2) * camera.halfHeight;
    let nearest, depth = -Infinity;
    for (const instance of instances) {
        const model = models.get(instance.key);
        if (!model) continue;
        const offset = centerFor(instance, model).map((value, axis) => value - target[axis]);
        const distance = (dot(offset, camera.right) - x) ** 2 + (dot(offset, camera.up) - y) ** 2;
        const radiusSquared = instance.radius ** 2;
        if (distance > radiusSquared) continue;
        const surface = dot(offset, camera.back) + Math.sqrt(radiusSquared - distance);
        if (surface > depth) {
            depth = surface;
            nearest = instance;
        }
    }
    return nearest;
}

document.addEventListener("pointerdown", event => {
    if (event.target === canvas) canvas.setPointerCapture(event.pointerId);
});
document.addEventListener("pointermove", event => {
    if (event.target !== canvas || !camera) return;
    if (event.buttons) {
        if (event.buttons & 6 || event.shiftKey) {
            const step = 2 * camera.halfHeight / Math.max(1, canvas.clientHeight);
            const forward = [Math.cos(azimuth), Math.sin(azimuth)];
            for (let axis = 0; axis < 2; axis++) {
                target[axis] -= event.movementX * step * camera.right[axis]
                    + event.movementY * step * forward[axis] / Math.sin(elevation);
            }
        } else {
            azimuth -= event.movementX * 0.008;
            elevation = Math.max(0.16, Math.min(1.53, elevation + event.movementY * 0.008));
        }
        hover = undefined;
    } else {
        hover = pick(event);
        canvas.title = hover?.label || "";
    }
    schedule();
});
document.addEventListener("contextmenu", event => {
    if (event.target === canvas) event.preventDefault();
});
document.addEventListener("wheel", event => {
    if (event.target !== canvas) return;
    event.preventDefault();
    const next = Math.max(0.06, Math.min(5, zoom * Math.exp(event.deltaY * 0.001)));
    if (camera) {
        const rect = canvas.getBoundingClientRect();
        const x = ((event.clientX - rect.left) / rect.width * 2 - 1) * camera.halfWidth;
        const y = (1 - (event.clientY - rect.top) / rect.height * 2) * camera.halfHeight;
        const factor = 1 - next / zoom;
        const forward = [Math.cos(azimuth), Math.sin(azimuth)];
        for (let axis = 0; axis < 2; axis++) {
            target[axis] += factor * (x * camera.right[axis] - y * forward[axis] / Math.sin(elevation));
        }
    }
    zoom = next;
    schedule();
}, { passive: false });
document.addEventListener("dblclick", event => {
    if (event.target !== canvas) return;
    const instance = pick(event);
    if (instance) bridge.editObject(instance.row);
});
window.addEventListener("resize", schedule);

new QWebChannel(qt.webChannelTransport, channel => {
    bridge = channel.objects.preview;
    bridge.layout.connect(arrange);
    bridge.model.connect(loadModel);
    bridge.texture.connect(loadTexture);
    bridge.ground.connect(changeGround);
    bridge.fit.connect(fit);
    bridge.active.connect(value => { active = value; lastTime = undefined; schedule(); });
    bridge.playing.connect(value => { playing = value; lastTime = undefined; schedule(); });
    bridge.labels.connect(renameInstances);
    bridge.pageReady();
});
