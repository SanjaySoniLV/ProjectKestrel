import sys,os,csv,json
a,b=sys.argv[1:3]
R=lambda d:{r["filename"]:r for r in csv.DictReader(open(d+"/kestrel_database.csv"))}
A,B=R(a),R(b); dc=[]; m={}
for f in A:
    for k in A[f]:
        if A[f][k]!=B[f].get(k): dc.append((f,k))
n=0;same=0;mq=0;me=0;mb=0
for f in A:
    x,y=json.loads(A[f]["crops_json"]),json.loads(B[f]["crops_json"])
    if len(x)!=len(y): print("count",f,len(x),len(y)); continue
    for p,q in zip(x,y):
        n+=1; same+=p==q; mq=max(mq,abs(p["quality"]-q["quality"])); me=max(me,abs(p["exposure_correction"]-q["exposure_correction"])); mb=max(mb,*[abs(p["bbox"][k]-q["bbox"][k]) for k in("x_min","x_max","y_min","y_max")])
jp=[os.path.join(s,f) for s in("crop","export") for f in os.listdir(a+"/"+s)]
d=[f for f in jp if not os.path.exists(b+"/"+f) or open(a+"/"+f,"rb").read()!=open(b+"/"+f,"rb").read()]
print("rows",len(A),"csv cells differing",len(dc),sorted({k for _,k in dc}),"crops same",same,"/",n,"max dq",mq,"dexp",me,"dbox",mb,"jpeg differ",len(d),"/",len(jp))
