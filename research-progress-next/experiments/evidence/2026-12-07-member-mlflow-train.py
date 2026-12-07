import argparse
import json
import os
import random
from pathlib import Path

import mlflow

parser = argparse.ArgumentParser()
parser.add_argument("--seed", type=int, required=True)
parser.add_argument("--epochs", type=int, required=True)
parser.add_argument("--fail-after", type=int, default=0)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
args.output.mkdir(exist_ok=True)
with (args.output / "starts").open("a") as starts:
    starts.write("started\n")
data = [(x, 2.0*x+1.0) for x in [-1.0,-0.75,-0.5,-0.25,0.25,0.5,0.75,1.0]]
train, valid = data[1:-1], [data[0],data[-1]]
weight = random.Random(args.seed).uniform(-0.1,0.1)
bias = 0.0
mlflow.log_params({"train_items":len(train), "validation_items":len(valid),"checkpoint_retention":1})
mlflow.set_tags({"research.data_version":"fixed-linear-v1","research.data_split":"6 inner / 2 held-out",
                 "research.evaluation_protocol":"held-out MSE"})
with (args.output / "train.log").open("w",encoding="utf-8") as log:
    for epoch in range(1,args.epochs+1):
        errors = [(x,weight*x+bias-y) for x,y in train]
        weight -= 0.15*2*sum(x*error for x,error in errors)/len(train)
        bias -= 0.15*2*sum(error for _,error in errors)/len(train)
        train_loss = sum((weight*x+bias-y)**2 for x,y in train)/len(train)
        val_loss = sum((weight*x+bias-y)**2 for x,y in valid)/len(valid)
        row=json.dumps({"epoch":epoch,"train_mse":train_loss,"validation_mse":val_loss})
        print(row,flush=True)
        log.write(row+"\n");log.flush()
        mlflow.log_metrics({"train_mse":train_loss,"validation_mse":val_loss},step=epoch)
        tmp=args.output/"last.tmp"
        tmp.write_text(json.dumps({"epoch":epoch,"weight":weight,"bias":bias}))
        os.replace(tmp,args.output/"last.json")
        if args.fail_after==epoch:
            raise SystemExit(7)
mlflow.log_artifact(str(args.output/"train.log"),artifact_path="logs")
