"""Build GPU-friendly copies of Kestrel's ONNX models, without changing any weight.

    python tools/graph_lab/build_graphs.py --out DIR [--only sam_enc,sam_dec,quality,detector]

Writes ``<name>.onnx`` (float32) and ``<name>_fp16.onnx`` (float16 inside, float32 inputs and
outputs). Needs ``onnx``, ``onnxsim`` and ``onnxruntime`` (development only, never in the app).

What changes in every graph: the input size is fixed, so shape arithmetic folds away.
SAM-HQ encoder: MatMul + Add instead of flatten/Gemm pairs, window partitions in 5 dimensions
instead of 6 (Core ML stops at 5), LayerNorm as one node.
SAM-HQ decoder: only the inputs Kestrel varies are left (the prompt is always one box and there is
never a previous mask), and it stops at the 256 x 256 mask. The caller enlarges the mask, because
doing it in the graph makes the output size depend on the photo.
"""
from __future__ import annotations

import argparse
import collections
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper
from onnx import numpy_helper as nh

MODELS = Path(__file__).resolve().parents[2] / "analyzer" / "models"
SAM_CONSTANTS = {
    "point_labels": np.array([[2, 3]], np.float32),  # top-left and bottom-right box corners
    "mask_input": np.zeros((1, 1, 256, 256), np.float32),
    "has_mask_input": np.zeros((1,), np.float32),
}


def attr(node, key, default=None):
    for a in node.attribute:
        if a.name == key:
            return helper.get_attribute_value(a)
    return default


def maps(g):
    producer = {o: n for n in g.node for o in n.output}
    consumers = collections.defaultdict(list)
    for n in g.node:
        for i in n.input:
            consumers[i].append(n)
    return producer, consumers, {i.name: i for i in g.initializer}


def shapes(m):
    r = onnx.shape_inference.infer_shapes(m)
    return {v.name: [d.dim_value for d in v.type.tensor_type.shape.dim]
            for v in [*r.graph.value_info, *r.graph.input, *r.graph.output]}


def drop_dead(m):
    g = m.graph
    while True:
        used = {i for n in g.node for i in n.input} | {o.name for o in g.output}
        dead = [n for n in g.node if not any(o in used for o in n.output)]
        if not dead:
            break
        for n in dead:
            g.node.remove(n)
    keep = [i for i in g.initializer if i.name in used]
    del g.initializer[:]
    g.initializer.extend(keep)


def fix_input(m, name, dims):
    for i in m.graph.input:
        if i.name == name:
            for d, v in zip(i.type.tensor_type.shape.dim, dims, strict=True):
                d.ClearField("dim_param")
                d.dim_value = v


def simplify(m):
    import onnxsim
    r, ok = onnxsim.simplify(m, attention_fusion_backend="none")
    if not ok:
        raise RuntimeError("onnxsim could not verify the simplified graph")
    return lift_constants(r)


def fold_only(m):
    """Constant folding by ONNX Runtime, with no operator fusion."""
    import tempfile

    import onnxruntime as ort
    with tempfile.TemporaryDirectory() as tmp:
        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
        so.optimized_model_filepath = str(Path(tmp) / "folded.onnx")
        ort.InferenceSession(m.SerializeToString(), so, providers=["CPUExecutionProvider"],
                             disabled_optimizers=["MatMulAddFusion"])
        return lift_constants(onnx.load(so.optimized_model_filepath))


def lift_constants(r):
    g = r.graph
    nodes = []
    for n in g.node:
        if n.op_type == "Constant" and n.attribute[0].name == "value":
            t = onnx.TensorProto()
            t.CopyFrom(n.attribute[0].t)
            t.name = n.output[0]
            g.initializer.append(t)
        else:
            nodes.append(n)
    del g.node[:]
    g.node.extend(nodes)
    return r


def gemm_to_matmul(m):
    g, v = m.graph, shapes(m)
    producer, _, ini = maps(g)
    nodes = []
    for n in g.node:
        if n.op_type == "Gemm" and n.input[1] in ini and not attr(n, "transA", 0) and not attr(n, "transB", 0):
            x = n.input[0]
            p = producer.get(x)
            if p is not None and p.op_type == "Reshape" and len(v[x]) == 2 and v[p.input[0]][-1] == v[x][-1]:
                x = p.input[0]
            mm = n.output[0] + "_mm"
            nodes += [helper.make_node("MatMul", [x, n.input[1]], [mm], name=n.name + "_mm"),
                      helper.make_node("Add", [mm, n.input[2]], [n.output[0]], name=n.name + "_add")]
        else:
            nodes.append(n)
    del g.node[:]
    g.node.extend(nodes)
    del g.value_info[:]


def windows_to_5d(m):
    g, v = m.graph, shapes(m)
    producer, consumers, _ = maps(g)
    for t in [n for n in g.node if n.op_type == "Transpose" and len(v[n.input[0]]) == 6]:
        src, perm = producer[t.input[0]], list(attr(t, "perm"))
        if not (src.op_type == "Reshape" and perm[0] == 0 and v[t.input[0]][0] == 1
                and len(consumers[src.output[0]]) == 1
                and all(c.op_type == "Reshape" for c in consumers[t.output[0]])):
            raise RuntimeError(f"unexpected window pattern at {t.name}")
        name = t.name + "_shape5"
        g.initializer.append(nh.from_array(np.array(v[t.input[0]][1:], np.int64), name))
        src.input[1] = name
        t.attribute[0].ints[:] = [p - 1 for p in perm[1:]]
    del g.value_info[:]


def fuse_channel_layernorm(m):
    """LayerNorm over channels, exported as nine small nodes, to Transpose/LayerNormalization/Transpose.

    In float16 the small nodes overflow (they square the activations); one node does not."""
    g = m.graph
    producer, consumers, ini = maps(g)
    for k, n in enumerate([n for n in g.node if n.op_type == "Sqrt"]):
        add = producer[n.input[0]]
        mean = producer[next(i for i in add.input if i not in ini)]
        if "LayerNormalization__decomp" in n.name:
            continue  # last-axis LayerNorm, written out in the shipped file; safe in float16
        square = producer[mean.input[0]]
        sub = producer[square.input[0]]
        div = consumers[n.output[0]][0]
        mul = consumers[div.output[0]][0]
        out = consumers[mul.output[0]][0]
        ops = [x.op_type for x in (add, mean, square, sub, div, mul, out)]
        if ops != ["Add", "ReduceMean", "Pow", "Sub", "Div", "Mul", "Add"]:
            raise RuntimeError(f"unexpected LayerNorm pattern at {n.name}: {ops}")
        eps = float(nh.to_array(ini[next(i for i in add.input if i in ini)]).ravel()[0])
        p = f"ln2d_{k}"
        for node, suffix in ((mul, "_scale"), (out, "_bias")):
            w = nh.to_array(ini[next(i for i in node.input if i in ini)]).ravel().copy()
            g.initializer.append(nh.from_array(w, p + suffix))
        new = [helper.make_node("Transpose", [sub.input[0]], [p + "_t"], name=p + "_t", perm=[0, 2, 3, 1]),
               helper.make_node("LayerNormalization", [p + "_t", p + "_scale", p + "_bias"], [p + "_n"],
                                name=p, axis=-1, epsilon=eps),
               helper.make_node("Transpose", [p + "_n"], [out.output[0]], name=p + "_b", perm=[0, 3, 1, 2])]
        at = list(g.node).index(out)
        g.node.remove(out)
        for x in reversed(new):
            g.node.insert(at, x)


def plain_coordinate_scaling(m):
    """The prompt encoder divides x and y by 1024 through two ScatterND updates; one Div does it."""
    g = m.graph
    producer, _, ini = maps(g)
    s = [n for n in g.node if n.op_type == "ScatterND"]
    if len(s) != 2:
        raise RuntimeError(f"expected 2 ScatterND, found {len(s)}")
    for n in s:
        div = producer[producer[n.input[2]].input[0]]
        if float(nh.to_array(ini[div.input[1]])) != 1024.0:
            raise RuntimeError("prompt coordinates are not divided by 1024")
    g.initializer.append(nh.from_array(np.array(1024, np.float32), "coord_div"))
    at = list(g.node).index(s[1])
    g.node.insert(at, helper.make_node("Div", [s[0].input[0], "coord_div"], [s[1].output[0]], name="coord_norm"))
    g.node.remove(s[1])


def finish(m):
    drop_dead(m)
    del m.graph.value_info[:]
    onnx.checker.check_model(m)
    return onnx.shape_inference.infer_shapes(m)


def sam_enc():
    m = onnx.load(MODELS / "speciesnet" / "sam_hq_vit_tiny_encoder.onnx")
    fix_input(m, "input_image", [1, 3, 683, 1024])
    m = simplify(m)
    gemm_to_matmul(m)
    drop_dead(m)
    windows_to_5d(m)
    fuse_channel_layernorm(m)
    return finish(m)


def sam_dec():
    m = onnx.load(MODELS / "speciesnet" / "sam_hq_vit_tiny_decoder.onnx")
    g = m.graph
    fix_input(m, "point_coords", [1, 2, 2])
    producer, _, _ = maps(g)
    need, todo = set(), ["iou_predictions", "low_res_masks"]
    while todo:
        n = producer.get(todo.pop())
        if n is None or id(n) in need:
            continue
        need.add(id(n))
        todo += [i for i in n.input if i]
    nodes = [n for n in g.node if id(n) in need]
    del g.node[:]
    g.node.extend(nodes)
    for name, value in SAM_CONSTANTS.items():
        g.initializer.append(nh.from_array(value, name))
    inputs = [i for i in g.input if i.name in ("image_embeddings", "interm_embeddings", "point_coords")]
    del g.input[:]
    g.input.extend(inputs)
    del g.output[:]
    g.output.extend([helper.make_tensor_value_info("low_res_masks", TensorProto.FLOAT, [1, 1, 256, 256]),
                     helper.make_tensor_value_info("iou_predictions", TensorProto.FLOAT, [1, 1])])
    del g.value_info[:]
    m = simplify(m)
    plain_coordinate_scaling(m)
    drop_dead(m)
    fuse_channel_layernorm(m)
    return finish(m)


def quality():
    return finish(simplify(onnx.load(MODELS / "quality" / "model.onnx")))


def detector():
    m = onnx.load(MODELS / "speciesnet" / "mdv5a.onnx")
    fix_input(m, "images", [1, 3, 1280, 1280])
    return finish(simplify(m))


def enc_variant(kind):
    m = onnx.load(MODELS / "speciesnet" / "sam_hq_vit_tiny_encoder.onnx")
    if kind == "dynamic":
        m = lift_constants(m)
    else:
        fix_input(m, "input_image", [1, 3, 683, 1024])
        m = simplify(m) if kind == "gemm6d" else fold_only(m)
    if kind == "plainln5d":
        windows_to_5d(m)
    fuse_channel_layernorm(m)
    return finish(m)


def det_variant(kind):
    m = onnx.load(MODELS / "speciesnet" / "mdv5a.onnx")
    if kind == "static":
        fix_input(m, "images", [1, 3, 1280, 1280])
        del m.graph.value_info[:]
    return m


VARIANTS = {"sam_enc_dynamic": lambda: enc_variant("dynamic"), "sam_enc_gemm6d": lambda: enc_variant("gemm6d"),
            "sam_enc_plainln": lambda: enc_variant("plainln"), "sam_enc_plainln5d": lambda: enc_variant("plainln5d"),
            "detector_dynamic": lambda: det_variant("dynamic"), "detector_static": lambda: det_variant("static")}
BUILDERS = {"sam_enc": sam_enc, "sam_dec": sam_dec, "quality": quality, "detector": detector, **VARIANTS}


def save(m, path: Path):
    big = sum(len(i.raw_data) for i in m.graph.initializer) > 200_000_000
    data = path.with_suffix(".data")
    data.unlink(missing_ok=True)
    onnx.save(m, path, **({"save_as_external_data": True, "location": data.name} if big else {}))
    size = path.stat().st_size + (data.stat().st_size if data.exists() else 0)
    print(f"{path.name}: {len(m.graph.node)} nodes, {size / 1e6:.0f} MB", flush=True)


def main():
    from onnxruntime.transformers.float16 import convert_float_to_float16
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--only", default="sam_enc,sam_dec,quality,detector")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    for name in a.only.split(","):
        m = BUILDERS[name]()
        half = convert_float_to_float16(m, keep_io_types=True, op_block_list=[])
        save(half, a.out / f"{name}_fp16.onnx")
        # The converter edits its input, so the float32 graph is built again.
        save(BUILDERS[name](), a.out / f"{name}.onnx")


if __name__ == "__main__":
    main()
