"use strict";

let canvas = document.querySelector("canvas");
let bridge;
let gl;
let renderer;
let generation = 0;
let frame = 0;
let lastTime;
let playing = true;
let center = [0, 0, 0];
let radius = 1;
let azimuth;
let elevation;
let zoom;
let textureUploads = [];
let objectScale = 1;
let objectTint = [1, 1, 1];
let characterView = false;

function setAppearance(scale, tint) {
    characterView = true;
    document.body.classList.add("character");
    objectScale = Number.isFinite(scale) && scale > 0 ? scale : 1;
    objectTint = tint;
    schedule();
}

const equipment = new Map();

function changeAccessory(id, key, node, encoded) {
    if (id !== generation || !renderer) return;
    if (!encoded) {
        const item = equipment.get(key);
        equipment.delete(key);
        item?.object.destroy();
        schedule();
        return;
    }
    try {
        const model = parseModel(Uint8Array.from(atob(encoded), ch => ch.charCodeAt(0)));
        bindStaticGeometry(model);
        applyModelTextures(model);
        ensurePreviewSequence(model);
        const object = new war3model.ModelRenderer(model);
        equipment.set(key, {object, node});
        object.initGL(gl);
        object.setLightPosition([radius * 2, radius * 2, radius * 4]);
        object.setLightColor([1, 1, 1]);
        object.setTeamColor([0.25, 0.52, 0.92]);
        object.setSequence(Math.max(0, model.Sequences.findIndex(s => /^stand\b/i.test(s.Name))));
        bridge.accessoryReady(key, [...new Set(model.Textures.map(t => t.Image).filter(Boolean))]);
        schedule();
    } catch (error) {
        console.error(error);
        bridge.accessoryError(key);
    }
}

// A Warcraft node matrix already includes its parents. Its pivot is in bind space.
function attachmentView(view, matrix, pivot) {
    const result = new Float32Array(16);
    for (let column = 0; column < 4; ++column)
        for (let row = 0; row < 4; ++row)
            for (let k = 0; k < 4; ++k)
                result[column*4+row] += view[k*4+row] * matrix[column*4+k];
    for (let row = 0; row < 4; ++row)
        for (let k = 0; k < 3; ++k)
            result[12+row] += result[k*4+row] * pivot[k];
    return result;
}

function renderEquipment(view, projection, eye, rotation, delta) {
    for (const [key, {object, node}] of equipment) {
        try {
            const parent = renderer.rendererData.nodes[node];
            const local = attachmentView(view, parent.matrix, parent.node.PivotPoint);
            object.setCamera(eye, rotation);
            object.update(delta);
            object.render(local, projection, {});
        } catch (error) {
            console.error(error);
            equipment.delete(key);
            bridge.accessoryError(key);
        }
    }
}

function resetCamera() {
    azimuth = 0.65;
    elevation = 0.28;
    zoom = 1;
    schedule();
}

function clear() {
    cancelAnimationFrame(frame);
    frame = 0;
    equipment.clear();
    renderer = undefined;
    if (gl) {
        // The upstream renderer only deletes some resources on destroy().
        // Retiring the context releases the full set of a model's GPU objects.
        const oldCanvas = canvas;
        canvas = canvas.cloneNode();
        oldCanvas.replaceWith(canvas);
        gl.getExtension("WEBGL_lose_context")?.loseContext();
        gl = undefined;
    }
}

function schedule() {
    if (renderer && !frame) frame = requestAnimationFrame(draw);
}

function draw(time, snapshot = false) {
    frame = 0;
    if (!renderer) return;
    try {
        const ratio = Math.min(2, window.devicePixelRatio || 1);
        const width = snapshot ? 240 : Math.max(1, Math.round(canvas.clientWidth * ratio));
        const height = snapshot ? 168 : Math.max(1, Math.round(canvas.clientHeight * ratio));
        if (canvas.width !== width) canvas.width = width;
        if (canvas.height !== height) canvas.height = height;

        if (window.orbitPreview && lastTime !== undefined) azimuth += Math.min(60,time-lastTime)*.0007;
        const cosA = Math.cos(azimuth), sinA = Math.sin(azimuth);
        const cosE = Math.cos(elevation), sinE = Math.sin(elevation);
        const right = [-sinA, cosA, 0];
        const up = [-sinE * cosA, -sinE * sinA, cosE];
        const back = [cosE * cosA, cosE * sinA, sinE];
        const aspect = width / height;
        const distance = radius * 3.2 * zoom / Math.min(aspect, 1);
        const eye = center.map((value, axis) => value + distance * back[axis]);
        const view = new Float32Array([
            right[0], up[0], back[0], 0,
            right[1], up[1], back[1], 0,
            right[2], up[2], back[2], 0,
            -dot(right, eye), -dot(up, eye), -dot(back, eye), 1
        ]);
        const near = Math.max(radius * 0.002, distance - radius * 2.5);
        const far = distance + radius * 8;
        const f = (characterView ? 1.5 : 1) * objectScale / Math.tan(Math.PI / 8);
        const projection = new Float32Array([
            f / aspect, 0, 0, 0, 0, f, 0, 0,
            0, 0, (far + near) / (near - far), -1,
            0, 0, 2 * far * near / (near - far), 0
        ]);
        // Orbit orientation relative to the model's +X forward axis.
        const sa = Math.sin(azimuth / 2), ca = Math.cos(azimuth / 2);
        const se = Math.sin(elevation / 2), ce = Math.cos(elevation / 2);
        const rotation = [sa * se, -ca * se, sa * ce, ca * ce];
        renderer.setCamera(eye, rotation);
        const delta = playing && lastTime !== undefined ? Math.min(50, time - lastTime) : 0;
        if (playing || lastTime === undefined) {
            renderer.update(delta);
        }
        lastTime = time;
        gl.viewport(0, 0, width, height);
        gl.depthMask(true);
        gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
        renderer.render(view, projection, characterView ? {previewTint:objectTint} : {});
        renderEquipment(view, projection, eye, rotation, delta);
        if (playing || window.orbitPreview) schedule();
    } catch (error) {
        console.error(error.stack || String(error));
        clear();
        bridge.modelError(generation);
    }
}

function loadModel(id, encoded) {
    generation = id;
    textureUploads = [];
    clear();
    if (!encoded) return;
    try {
        gl = canvas.getContext("webgl2") || canvas.getContext("webgl");
        if (!gl) throw new Error("WebGL is unavailable");
        canvas.addEventListener("webglcontextlost", contextLost);
        if (characterView) gl.clearColor(0, 0, 0, 0);
        else gl.clearColor(20 / 255, 26 / 255, 37 / 255, 1);
        gl.enable(gl.DEPTH_TEST);
        gl.depthFunc(gl.LEQUAL);

        const bytes = Uint8Array.from(atob(encoded), char => char.charCodeAt(0));
        const model = parseModel(bytes);
        bindStaticGeometry(model);
        applyModelTextures(model);
        ({ center, radius } = modelBounds(model));
        const animations = model.Sequences.map(sequence => String(sequence.Name || ""));
        ensurePreviewSequence(model);
        const paths = [...new Set(model.Textures.map(texture => texture.Image).filter(Boolean))];
        renderer = new war3model.ModelRenderer(model);
        renderer.initGL(gl);
        renderer.setLightPosition(center.map((value, axis) => value + radius * [2, 2, 4][axis]));
        renderer.setLightColor([1, 1, 1]);
        renderer.setTeamColor([0.25, 0.52, 0.92]);
        renderer.setSequence(0);
        lastTime = undefined;
        playing = true;
        resetCamera();
        bridge.modelReady(id, animations, paths);
        bridge.socketsReady(id, [...model.Attachments, ...model.Bones]
            .filter(n => n && n.PivotPoint)
            .map(n => ({id: n.ObjectId, name: n.Name || "#" + n.ObjectId})));
    } catch (error) {
        console.error(error.stack || String(error));
        clear();
        bridge.modelError(id);
    }
}

function loadTexture(id, path, encoded, key = null) {
    const target = key === null ? renderer : equipment.get(key)?.object;
    const active = () => id === generation && target &&
        (key === null ? target === renderer : target === equipment.get(key)?.object);
    if (!active()) return;
    function placeholder() {
        if (!active()) return;
        const blank = new ImageData(new Uint8ClampedArray([171, 182, 200, 255]), 1, 1);
        target.setTextureImageData(path, [blank]);
        schedule();
    }
    if (!encoded) {
        placeholder();
        return;
    }
    const image = new Image();
    textureUploads.push(new Promise(resolve => {
        image.onload = () => {
            try {
                if (active()) {
                    target.setTextureImage(path, image);
                    schedule();
                }
            } finally {
                resolve();
            }
        };
        image.onerror = () => {
            placeholder();
            resolve();
        };
    }));
    image.src = "data:image/png;base64," + encoded;
}

async function capture(id) {
    await Promise.all(textureUploads);
    if (id !== generation || !renderer) return;
    cancelAnimationFrame(frame);
    renderer.update(1);
    draw(performance.now(), true);
    if (renderer) bridge.snapshotReady(id, canvas.toDataURL("image/png").split(",")[1] || "");
}

document.addEventListener("pointerdown", event => {
    if (event.target === canvas && renderer && event.button === 0) {
        canvas.setPointerCapture(event.pointerId);
    }
});
document.addEventListener("pointermove", event => {
    if (event.target !== canvas || !renderer || !canvas.hasPointerCapture(event.pointerId)) return;
    azimuth -= event.movementX * 0.009;
    elevation = Math.max(-1.45, Math.min(1.45, elevation + event.movementY * 0.009));
    schedule();
});
document.addEventListener("wheel", event => {
    if (event.target !== canvas || !renderer) return;
    event.preventDefault();
    zoom = Math.max(0.25, Math.min(8, zoom * Math.exp(event.deltaY * 0.001)));
    schedule();
}, { passive: false });
function contextLost(event) {
    if (event.target !== canvas) return;
    clear();
    bridge.modelError(generation);
}
window.addEventListener("resize", schedule);

new QWebChannel(qt.webChannelTransport, channel => {
    bridge = channel.objects.preview;
    bridge.appearance.connect(setAppearance);
    bridge.model.connect(loadModel);
    bridge.texture.connect(loadTexture);
    bridge.accessory.connect(changeAccessory);
    bridge.accessory_texture.connect((key, path, encoded) => loadTexture(generation, path, encoded, key));
    bridge.animation.connect(index => {
        if (renderer) {
            renderer.setSequence(index);
            const sequences = renderer.model.Sequences;
            const sequence = sequences[index];
            if (sequences.length === 1 && String(sequence?.Name || "").trim().toLowerCase() === "birth") {
                renderer.setFrame(Math.max(sequence.Interval[0], sequence.Interval[1] - 1));
            }
            renderer.update(0);
            schedule();
        }
    });
    bridge.playing.connect(value => {
        playing = value;
        lastTime = undefined;
        schedule();
    });
    bridge.reset.connect(resetCamera);
    bridge.capture.connect(capture);
    bridge.pageReady();
});
