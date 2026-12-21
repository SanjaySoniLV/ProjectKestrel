"""Generate the optional direct Mac graphs from the checkout's stock weights."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import onnx
import onnxruntime as ort
from onnx import helper, numpy_helper

from ep_probe import F16_KEEP32, _dce, _fold_constants, _to_f16, make_variant

MODELS = Path(__file__).resolve().parents[1] / "analyzer" / "models"


def tower(source, variant, temp):
    # Core ML can store pretransposed weights as binary data instead of MIL literals.
    path = temp / "float.onnx"
    make_variant(str(MODELS / source), str(path), variant)
    model = onnx.load(path)
    weights = {w.name: w for w in model.graph.initializer}
    for node in model.graph.node:
        if node.op_type != "Gemm" or any(a.name == "transB" and a.i for a in node.attribute):
            continue
        weight = weights.pop(node.input[1])
        weight.CopyFrom(numpy_helper.from_array(numpy_helper.to_array(weight).T.copy(), weight.name))
        attrs = [a for a in node.attribute if a.name != "transB"]
        del node.attribute[:]
        node.attribute.extend(attrs)
        node.attribute.append(helper.make_attribute("transB", 1))
    _to_f16(model)
    _dce(model)
    return model


def quality():
    model = onnx.load(MODELS / "quality/model.onnx")
    for value in [*model.graph.input, *model.graph.output]:
        value.type.tensor_type.shape.dim[0].dim_value = 1
    _fold_constants(model)
    _dce(model)
    _to_f16(model, F16_KEEP32 | {"Resize", "Clip"})
    _dce(model)
    return model


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory outside the bundled models tree")
    output = parser.parse_args().output.resolve()
    if output.is_relative_to(MODELS.resolve()) or output.exists():
        parser.error("Use a new directory outside analyzer/models")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        temp = Path(tmp)
        ready = temp / "apple"
        ready.mkdir()
        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
        opts.add_free_dimension_override_by_name("batch", 1)
        opts.optimized_model_filepath = str(ready / "sam-encoder.onnx")
        ort.InferenceSession(str(MODELS / "speciesnet/sam_hq_vit_tiny_encoder.onnx"), opts,
                             providers=["CPUExecutionProvider"])
        onnx.save(tower("bioclip/bioclip2_image_int8.onnx", "sf32", temp), ready / "fp16.onnx")
        onnx.save(tower("siglip/siglip2_b16_image_int8.onnx", "f32", temp), ready / "siglip.onnx")
        onnx.save(quality(), ready / "quality.onnx")
        for path in ready.glob("*.onnx"):
            onnx.checker.check_model(str(path))
        (ready / "parallel-sam.enabled").touch()
        ready.rename(output)


if __name__ == "__main__":
    main()
