"""Build the graphs Kestrel runs on a Windows GPU, plus the detector and SAM-HQ mask decoder used everywhere.

    python tools/build_gpu_graphs.py --sam-decoder UPSTREAM.onnx --mdv5a UPSTREAM.onnx [--only sam_enc]

Reads the shipped float32 models and writes, beside them, a ``*_fp16.onnx`` copy: float16 inside,
float32 inputs and outputs, input size fixed so nothing is worked out at run time. The weights are the
same ones, rounded to float16. Needs ``onnx``, ``onnxsim`` and ``onnxruntime`` (development only).

``sam_dec`` also rewrites ``sam_hq_vit_tiny_decoder.onnx`` itself. ``--sam-decoder`` is the full
upstream export it starts from, which is the file of that name in release v7.7.0 and earlier. The
rewritten decoder takes only what Kestrel varies (the prompt is always one box, never with an earlier
mask) and stops at the 256 x 256 mask. ``ml/sam_mask.py`` enlarges it, because doing that in the graph
makes the output size depend on the photo, which GPU runtimes cannot compile ahead.

``detector`` also rewrites ``mdv5a.onnx``: still float32 maths, but it reads the float16 weights of the
GPU copy, so the largest file in the app is stored once. ``--mdv5a`` is the float32 export it starts
from (with its ``.data`` beside it), which is the file of that name in release v7.7.0 and earlier.
"""
from __future__ import annotations

import argparse
import collections
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper
from onnx import numpy_helper as nh

MODELS = Path(__file__).resolve().parents[1] / "analyzer" / "models"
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
    # Folded without onnxsim: its operator fusions make this encoder slower on DirectML and OpenVINO.
    m = onnx.load(MODELS / "speciesnet" / "sam_hq_vit_tiny_encoder.onnx")
    fix_input(m, "input_image", [1, 3, 683, 1024])
    m = fold_only(m)
    fuse_channel_layernorm(m)
    return finish(m)


def sam_dec(source: Path):
    m = onnx.load(source)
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


def detector(source: Path):
    # Not simplified: DirectML refuses to load the onnxsim version of this graph (80070057).
    m = onnx.load(source)
    fix_input(m, "images", [1, 3, 1280, 1280])
    del m.graph.value_info[:]
    return m


def share_weights(source: Path, half: Path, out: Path):
    """Write ``source`` to ``out`` with its large weights read from the data file of ``half``, through a
    Cast that ONNX Runtime folds when it loads the model."""
    m = onnx.load(source)
    stored = {i.name: i for i in onnx.load(half, load_external_data=False).graph.initializer
              if i.data_location == TensorProto.EXTERNAL}
    values = {i.name: i.raw_data for i in onnx.load(half).graph.initializer if i.name in stored}
    casts = []
    for i in m.graph.initializer:
        if i.data_type != TensorProto.FLOAT or i.name not in stored:
            continue
        name = i.name
        # The converter lifts tiny weights to 1e-7, hence the tolerance.
        if not np.allclose(nh.to_array(i), np.frombuffer(values[name], np.float16).reshape(i.dims), rtol=1e-3, atol=2e-7):
            raise RuntimeError(f"{name}: the float16 copy holds other values")
        i.CopyFrom(stored[name])
        i.name = name + "_f16"
        casts.append(helper.make_node("Cast", [i.name], [name], name=name + "_cast", to=TensorProto.FLOAT))
    nodes = casts + list(m.graph.node)
    del m.graph.node[:]
    m.graph.node.extend(nodes)
    out.write_bytes(m.SerializeToString())
    onnx.checker.check_model(str(out))
    print(f"{out.name}: {len(casts)} weights shared, {out.stat().st_size / 1e6:.1f} MB", flush=True)


OUTPUTS = {
    "detector": MODELS / "speciesnet" / "mdv5a_fp16.onnx",
    "sam_enc": MODELS / "speciesnet" / "sam_hq_vit_tiny_encoder_fp16.onnx",
    "sam_dec": MODELS / "speciesnet" / "sam_hq_vit_tiny_decoder_fp16.onnx",
    "quality": MODELS / "quality" / "model_fp16.onnx",
}


def save(m, path: Path):
    big = sum(len(i.raw_data) for i in m.graph.initializer) > 100_000_000
    data = path.with_name(path.name + ".data")
    data.unlink(missing_ok=True)  # onnx.save appends to an existing data file
    onnx.save(m, path, **({"save_as_external_data": True, "location": data.name} if big else {}))
    size = path.stat().st_size + (data.stat().st_size if data.exists() else 0)
    print(f"{path.name}: {len(m.graph.node)} nodes, {size / 1e6:.0f} MB", flush=True)


def main():
    from onnxruntime.transformers.float16 import convert_float_to_float16
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default=",".join(OUTPUTS))
    ap.add_argument("--sam-decoder", type=Path, help="the full upstream decoder export (needed for sam_dec)")
    ap.add_argument("--mdv5a", type=Path, help="the float32 MegaDetector v5a export (needed for detector)")
    a = ap.parse_args()
    for name in a.only.split(","):
        if name == "sam_dec":
            if a.sam_decoder is None:
                ap.error("sam_dec needs --sam-decoder")
            m = sam_dec(a.sam_decoder)
            save(m, MODELS / "speciesnet" / "sam_hq_vit_tiny_decoder.onnx")
        elif name == "detector":
            if a.mdv5a is None:
                ap.error("detector needs --mdv5a")
            m = detector(a.mdv5a)
        else:
            m = {"sam_enc": sam_enc, "quality": quality}[name]()
        save(convert_float_to_float16(m, keep_io_types=True, op_block_list=[]), OUTPUTS[name])
        if name == "detector":
            share_weights(a.mdv5a, OUTPUTS[name], MODELS / "speciesnet" / "mdv5a.onnx")


if __name__ == "__main__":
    main()
