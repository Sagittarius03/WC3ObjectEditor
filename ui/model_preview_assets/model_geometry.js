"use strict";

function modelBounds(model, geosets = model.Geosets) {
    const min = [Infinity, Infinity, Infinity];
    const max = [-Infinity, -Infinity, -Infinity];
    for (const { Vertices: vertices } of geosets) {
        for (let i = 0; i + 2 < vertices.length; i += 3) {
            for (let axis = 0; axis < 3; axis++) {
                const value = vertices[i + axis];
                if (!Number.isFinite(value)) continue;
                min[axis] = Math.min(min[axis], value);
                max[axis] = Math.max(max[axis], value);
            }
        }
    }
    if (min.every(Number.isFinite)) {
        const center = min.map((value, axis) => (value + max[axis]) / 2);
        const radius = Math.max(0.01, Math.hypot(...max.map((value, axis) => value - min[axis])) / 2);
        return { center, radius, floor: min[2], min, max };
    }
    // Emitter-only effects can have no geosets. Frame their declared extent.
    const low = Array.from(model.Info.MinimumExtent || [0, 0, 0]);
    const high = Array.from(model.Info.MaximumExtent || [0, 0, 0]);
    let center = low.map((value, axis) => (value + high[axis]) / 2);
    if (!center.every(Number.isFinite)) center = [0, 0, 0];
    const extent = Math.hypot(...high.map((value, axis) => value - low[axis])) / 2;
    const radius = Math.max(extent || 0, model.Info.BoundsRadius || 0) || 32;
    return { center, radius, floor: Number.isFinite(low[2]) ? low[2] : 0,
        min: center.map(value=>value-radius*.5), max: center.map(value=>value+radius*.5) };
}

function dot(a, b) {
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

function parseModel(bytes) {
    if (bytes[0] === 77 && bytes[1] === 68 && bytes[2] === 76 && bytes[3] === 88) {
        return war3model.parseMDX(bytes.buffer);
    }
    let text;
    try {
        text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
    } catch {
        text = new TextDecoder("windows-1251").decode(bytes);
    }
    return war3model.parseMDL(text);
}

function ensurePreviewSequence(model) {
    if (model.Sequences.length) return;
    // Some static imports retain visibility keys from an exported timeline.
    // Only move off frame zero if every mesh is hidden there.
    const tracks = new Map(model.GeosetAnims.map(anim => [anim.GeosetId, anim.Alpha]));
    let firstVisible = Infinity;
    for (let i = 0; i < model.Geosets.length; i++) {
        const alpha = tracks.get(i);
        if (alpha === 0) continue;
        if (alpha?.GlobalSeqId != null || alpha?.Keys?.[0]?.Frame !== 0 ||
                alpha.Keys[0].Vector[0] > 0) {
            firstVisible = 0;
            break;
        }
        const key = alpha.Keys.find(key => key.Vector[0] > 0);
        if (key) firstVisible = Math.min(firstVisible, key.Frame);
    }
    const start = Number.isFinite(firstVisible) ? firstVisible : 0;
    model.Sequences.push({Name:"", Interval:[start,start+1]});
}

function bindStaticGeometry(model) {
    // Classic models can store static meshes with an empty matrix table.
    // The renderer expects a matrix group for every vertex in these meshes.
    if (model.Geosets.some(geoset => geoset.SkinWeights?.length)) return;
    const meshes = [];
    for (const geoset of model.Geosets) {
        if (!geoset.Vertices.length) continue;
        const fallback = geoset.Groups?.findIndex(group => group.length) ?? -1;
        if (fallback < 0) {
            meshes.push(geoset);
            continue;
        }
        const count = geoset.Vertices.length / 3;
        const groups = new Uint8Array(count);
        for (let i = 0; i < count; i++) {
            const index = geoset.VertexGroup?.[i];
            groups[i] = geoset.Groups[index]?.length ? index : fallback;
        }
        geoset.VertexGroup = groups;
    }
    if (!meshes.length) return;

    const unused = model.Nodes.findIndex(node => !node);
    const id = unused < 0 ? model.Nodes.length : unused;
    // war3-model 4.0.1 reserves index 254 as the unused matrix sentinel.
    if (id >= 254) throw new Error("No free matrix slot for static model geometry");
    model.Nodes[id] = { ObjectId: id, Parent: null, Flags: 0, PivotPoint: [0, 0, 0] };
    for (const mesh of meshes) {
        mesh.VertexGroup = new Uint8Array(mesh.Vertices.length / 3);
        mesh.Groups = [[id]];
    }
}



// Classic tree models select their bitmap by material slot and object data.
function applyModelTextures(model, replacementId = 0, replacementPath = "") {
    const defaults = {
        31: "ReplaceableTextures/LordaeronTree/LordaeronSummerTree.blp",
        32: "ReplaceableTextures/AshenvaleTree/AshenTree.blp",
        33: "ReplaceableTextures/BarrensTree/BarrensTree.blp",
        34: "ReplaceableTextures/NorthrendTree/NorthTree.blp"
    };
    for (const texture of model.Textures) {
        const id = texture.ReplaceableId;
        const path = id === replacementId && replacementPath ? replacementPath :
            (!texture.Image && id > 2 ? defaults[id] : "");
        if (path) {
            texture.Image = path;
            texture.ReplaceableId = 0;
        }
    }
}
