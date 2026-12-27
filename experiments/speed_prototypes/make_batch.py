"""Rewrite a batch-1 image graph for a fixed batch of B, by scaling the batch entry of its constant shapes.
usage: make_batch.py MODELS_DIR B   -> writes *_bB.onnx beside each original (external weights stay shared)"""
import sys,onnx,numpy as np
from onnx import numpy_helper as nh
M,B=sys.argv[1],int(sys.argv[2])
def bio(v):
    if v==[257,1024]: return [257*B,1024]
    if v==[1,257,1,3,1024]: return [1,257,B,3,1024]
    if v[0]==257: return [257,B]+v[2:]
    return [B]+v[1:] if v[0]==1 else v
def sig(v):
    if v==[196,3072]: return [196*B,3072]
    return [B]+v[1:] if v[0]==1 else v
def qual(v): return [B]+v[1:] if v[0]==1 and len(v)==4 else v
for f,fn in (("bioclip/bioclip2_image_wdq16",bio),("siglip/siglip2_b16_image_wdq16",sig),("quality/model_fp16",qual)):
    m=onnx.load(f"{M}/{f}.onnx",load_external_data=False); g=m.graph; init={i.name:i for i in g.initializer}; new={}
    for n in g.node:
        if n.op_type in("Reshape","Resize"):
            k=1 if n.op_type=="Reshape" else 3
            t=init.get(n.input[k]) if len(n.input)>k else None
            if t is not None:
                v=nh.to_array(t).tolist(); w=fn(v)
                if w!=v:
                    nm=n.input[k]+f"_b{B}"
                    if nm not in new: new[nm]=nh.from_array(np.array(w,np.int64),nm)
                    n.input[k]=nm
        elif n.op_type=="Concat":
            for j,i in enumerate(n.input):
                if i in init and list(init[i].dims)==[1,1,1024]:
                    nm=i+f"_b{B}"; new[nm]=nh.from_array(np.repeat(nh.to_array(init[i]),B,0),nm); n.input[j]=nm
    g.initializer.extend(new.values()); del g.value_info[:]
    for io in list(g.input)+list(g.output): io.type.tensor_type.shape.dim[0].dim_value=B
    onnx.save(m,f"{M}/{f}_b{B}.onnx"); print(f,len(new))
